#![allow(dead_code, unexpected_cfgs)]

// Keep the dependency boundary explicit: no daemon runtime, network or control modules.
#[path="src/packages/netaudio-core/src/bytes.rs"] mod bytes;
#[path="src/packages/netaudio-core/src/heartbeat.rs"] mod heartbeat;
#[path="src/packages/netaudio-core/src/heartbeat_clock.rs"] mod heartbeat_clock;
#[path="src/packages/netaudio-core/src/heartbeat_interface_traffic.rs"] mod heartbeat_interface_traffic;
#[path="src/packages/netaudio-core/src/heartbeat_connection_health.rs"] mod heartbeat_connection_health;
#[path="src/packages/netaudio-core/src/observation.rs"] mod observation;
#[path="src/packages/netaudio-core/src/sap.rs"] mod sap;
#[path="src/packages/netaudio-core/src/sdp.rs"] mod sdp;
#[path="src/packages/netaudio-core/src/subscription_status.rs"] mod subscription_status;
#[path="src/packages/netaudio-daemon/src/sap/correlation.rs"] mod correlation;
extern crate self as netaudio_core;
#[path="diag/mod.rs"] mod diagnostics;

mod multicast {
    pub struct ReceivedPacket {
        pub source: std::net::SocketAddr,
        pub received_at: chrono::DateTime<chrono::Utc>,
        pub received_monotonic: tokio::time::Instant,
        pub payload: std::sync::Arc<[u8]>,
    }
}
mod devices {
    pub mod registry {
        pub struct DiagnosticOptions {
            pub points: bool,
            pub receiver_history: bool,
            pub include_clock: bool,
            pub clock_history: bool,
        }
    }
}

use anyhow::{Result, anyhow, bail, ensure};
use diagnostics::Diagnostics;
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::io::{self, BufRead, Write};
use std::net::Ipv4Addr;
use tokio::time::Instant;

fn payload(req: &Value) -> Result<Vec<u8>> {
    let s = req["hex"].as_str().ok_or_else(|| anyhow!("missing_hex"))?;
    ensure!(s.len() <= 65535 * 2 && s.len() % 2 == 0 && s.is_ascii(), "bad_hex");
    (0..s.len()).step_by(2).map(|i| {
        u8::from_str_radix(&s[i..i+2], 16).map_err(|_| anyhow!("bad_hex"))
    }).collect()
}

fn announcement(req: &Value) -> Result<Value> {
    let pkt = sap::parse(&payload(req)?).map_err(|_| anyhow!("bad_sap"))?;
    let doc = sdp::parse(&pkt.raw_sdp).map_err(|_| anyhow!("bad_sdp"))?;
    let audio = doc.routable_audio.as_ref();
    Ok(json!({
        "ok":true, "delete":pkt.delete, "message_hash":pkt.message_hash,
        "source_ipv4":doc.origin_address, "session_id":doc.session_id.to_string(),
        "name":doc.session_name, "routable":doc.routable,
        "primary_destination":audio.map(|a| json!({
            "address":a.primary_destination_address, "port":a.destination_port
        })),
        "secondary_destination":audio.and_then(|a| a.secondary_destination_address.as_ref()
            .map(|addr| json!({"address":addr,"port":a.destination_port}))),
        "sample_rate":audio.map(|a| a.sample_rate),
        "channel_count":audio.map(|a| a.channel_count),
        "encoding":audio.map(|a| &a.encoding),
        "dante_origin":audio.map(|a| a.dante_origin),
        "packet_time_microseconds":audio.and_then(|a| a.packet_time_microseconds)
    }))
}

#[derive(Default)]
struct Device {
    id: usize,
    diag: Diagnostics,
}

impl Device {
    fn snapshot(&mut self, origin: Instant, now: Instant) -> Result<Value> {
        // Refresh even when only some record types are still arriving.
        self.diag.refresh(now, origin, false, None)?;
        let fields = self.diag.fields()?;
        let clock = &fields["clock_observations"];
        let traffic = &fields["network_interface_traffic"];
        let rx = &fields["receiver_flow_connection_health"];
        let diagnostics: Vec<_> = [clock,rx].into_iter()
            .filter_map(|v| v["diagnostics"].as_array())
            .flatten().filter_map(|v| v["kind"].as_str()).collect();
        let paths: Vec<_> = rx["paths"].as_array().into_iter().flatten().map(|p| {
            let late = &p["late_packets"];
            let lat = &p["latency"];
            json!({
                "index":p["telemetry_index"], "flow":p["global_flow_id"],
                "interface":p["network_interface_index"], "status":p["attribution_status"],
                "latency_us":lat["current"]["latency_microseconds"], "latency_fresh":lat["fresh"],
                "budget_ns":p["evidence"]["configured_latency_nanoseconds"],
                "late":late["current"]["raw"], "late_delta":late["delta"],
                "late_increase":late["increase_since_baseline"], "late_fresh":late["fresh"],
                "late_sequence":late["current"]["sequence"],
                "latency_sequence":lat["current"]["sequence"]
            })
        }).collect();
        Ok(json!({
            "ok":true, "id":self.id,
            "clock_ppb":clock["heartbeat"]["current"]["raw"],
            "clock_fresh":clock["heartbeat"]["fresh"],
            "rx_errors":traffic["total_receive_error_count"],
            "tx_errors":traffic["total_transmit_error_count"],
            "traffic_fresh":traffic["fresh"], "rx_fresh":rx["fresh"],
            "diagnostics":diagnostics, "paths":paths
        }))
    }
}

struct Monitor {
    origin: Instant,
    devices: BTreeMap<String,Device>,
}

impl Monitor {
    fn process(&mut self, req: &Value) -> Result<Value> {
        let now = Instant::now();
        match req["kind"].as_str() {
            Some("heartbeat") => {
                let bytes = payload(req)?;
                let identity = heartbeat::parse_heartbeat_device_extended_unique_identifier(&bytes)
                    .ok_or_else(|| anyhow!("bad_heartbeat"))?;
                let topology = if req["topology"].is_null() {
                    heartbeat_connection_health::Topology::default()
                } else {
                    serde_json::from_value(req["topology"].clone())
                        .map_err(|_| anyhow!("bad_topology"))?
                };
                let ip: Ipv4Addr = req["source"].as_str().unwrap_or("0.0.0.0")
                    .parse().map_err(|_| anyhow!("bad_source"))?;
                let packet = multicast::ReceivedPacket {
                    source: (ip,0).into(), received_at:chrono::Utc::now(),
                    received_monotonic:now, payload:bytes.into()
                };
                let id = self.devices.len()+1;
                ensure!(id <= 128 || self.devices.contains_key(&identity), "device_limit");
                let device = self.devices.entry(identity.clone())
                    .or_insert_with(|| Device {id,..Device::default()});
                device.diag.heartbeat(&packet,&identity,self.origin,topology)?;
                device.snapshot(self.origin,now)
            }
            Some("refresh") => {
                let devices = self.devices.values_mut().map(|d| d.snapshot(self.origin,now))
                    .collect::<Result<Vec<_>>>()?;
                Ok(json!({"ok":true,"devices":devices}))
            }
            Some("sap") => announcement(req),
            Some("status") => {
                let number = |v: &Value| v.as_u64().and_then(|n| u16::try_from(n).ok())
                    .ok_or_else(|| anyhow!("bad_status"));
                let code = number(&req["code"])?;
                let rx = if req["rx"].is_null() { None } else { Some(number(&req["rx"])?) };
                Ok(json!({"ok":true, "status":subscription_status::decode(code,rx)}))
            }
            Some("match") => {
                let result = correlation::announced_session(
                    &req["flows"], &req["source"], &req["session"], &req["endpoints"]
                );
                Ok(json!({"ok":true, "session_id":result.as_ref().map(|v| &v.0),
                          "basis":result.as_ref().map(|v| v.1)}))
            }
            _ => bail!("bad_kind")
        }
    }
}

fn main() -> io::Result<()> {
    let mut monitor = Monitor {origin:Instant::now(),devices:BTreeMap::new()};
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().lines() {
        let answer = serde_json::from_str::<Value>(&line?)
            .map_err(|_| anyhow!("bad_json"))
            .and_then(|req| monitor.process(&req))
            .unwrap_or_else(|e| json!({"ok":false,"error":e.to_string()}));
        writeln!(out,"{answer}")?;
        out.flush()?;
    }
    Ok(())
}
