"""UI-022. Run with python -m player.tests.load_rc_tabs --runtime PATH --output DIR.

Requires Playwright with Chrome, psutil, OpenSSL and the project test environment.
For a separate Linux host, use --serve PORT --sources N with a temporary
PLAYER_PASSWORD. Forward the same loopback port to the browser host and run
with --url https://127.0.0.1:PORT --sources N and the same password.
Only the isolated local Null instance is seeded. --url never modifies the setup.
"""

import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import statistics
import struct
import subprocess
import sys
import tempfile
import time
import wave
from contextlib import contextmanager
from urllib.parse import urlsplit


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def seed(root, count):
    from common.diagnostics import Monitor
    from player.control_v2 import Control, Order
    from player.ipc import call, Error
    from player.model_v2 import Installation

    for _ in range(100):
        try:
            call("status")
            break
        except Error:
            time.sleep(0.05)
    c = Control(root)
    c.monitor = Monitor(root)
    try:
        c.state()
        draft = c.draft()
        data = io.BytesIO()
        with wave.open(data, "wb") as wav:
            wav.setparams((1, 2, 48000, 0, "NONE", ""))
            wav.writeframes(b"\x00\x04" * 144000)
        digest = hashlib.sha256(data.getvalue()).hexdigest()
        track = dict(id=1, file=digest)
        (root / "media" / digest).write_bytes(data.getvalue())
        c.db.execute(
            "INSERT INTO files VALUES(?,?,?,?)",
            (digest, "media", "RC.wav", (root / "media" / digest).stat().st_size),
        )
        doc = draft["document"]
        ids = range(1, count + 1)
        doc.update(
            players=[
                dict(
                    id=i,
                    name=f"Оркестр · партия {i}",
                    role="music",
                    mode="playlist",
                    loop=True,
                    tracks=[track],
                )
                for i in ids
            ],
            routes=[dict(player=i, output=(i - 1) % 8 + 1) for i in ids],
        )
        d = c.save(c.rev, draft["version"], Installation.model_validate(doc))
        c.apply(c.rev, d["version"])
        c.command(Order(action="play", players=[1, 2, 3, 4], revision=c.rev))
    finally:
        c.db.close()
        c.monitor.db.close()


@contextmanager
def local(args, count, password):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "media").mkdir()
        key, cert = root / "key.pem", root / "cert.pem"
        if args.cert and args.key:
            key, cert = args.key, args.cert
        else:
            openssl = (
                shutil.which("openssl") or "C:/Program Files/Git/usr/bin/openssl.exe"
            )
            subprocess.run(
                [
                    openssl,
                    "req",
                    "-x509",
                    "-newkey",
                    "rsa:2048",
                    "-nodes",
                    "-keyout",
                    key,
                    "-out",
                    cert,
                    "-days",
                    "1",
                    "-subj",
                    "/CN=localhost",
                ],
                check=True,
                stderr=subprocess.DEVNULL,
            )
        port = args.serve or free_port()
        url = f"https://127.0.0.1:{port}"
        os.environ.update(
            PLAYER_HOME=folder,
            PLAYER_PORT=str(free_port()),
            PLAYER_KEY=secrets.token_hex(24),
            PLAYER_DEMO="1",
            PLAYER_ORIGIN=url,
            PLAYER_PASSWORD=password,
        )
        engine = subprocess.Popen([args.runtime.resolve(), "null"], cwd=root)
        backend = None
        try:
            seed(root, count)
            backend = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "player.web:create",
                    "--factory",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--ssl-keyfile",
                    key,
                    "--ssl-certfile",
                    cert,
                    "--no-access-log",
                    "--no-proxy-headers",
                ]
            )
            yield url, backend.pid
        finally:
            for process in (backend, engine):
                if process and process.poll() is None:
                    process.terminate()
                    process.wait(timeout=5)


def resources(pid):
    if sys.platform == "linux":
        data = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        cpu = (int(data[11]) + int(data[12])) / os.sysconf("SC_CLK_TCK")
        rss = int(data[21]) * os.sysconf("SC_PAGESIZE")
    else:
        import psutil

        proc = psutil.Process(pid)
        # The Windows venv launcher itself never handles HTTP requests.
        workers = proc.children()
        if workers:
            proc = workers[0]
        times = proc.cpu_times()
        cpu = times.user + times.system
        rss = proc.memory_info().rss
    return dict(unix=time.time(), cpuSec=cpu, rssMiB=round(rss / 2**20, 2))


def serve(args, process, count):
    deadline = time.monotonic() + args.serve_seconds
    with (args.output / f"control-{count}.jsonl").open("w") as out:
        while time.monotonic() < deadline:
            print(json.dumps(resources(process)), file=out, flush=True)
            time.sleep(1)


class Tab:
    def __init__(self, context, url, password, count):
        page = self.page = context.new_page()
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.cdp = context.new_cdp_session(page)
        self.cdp.send("Network.enable")
        self.cdp.send("Performance.enable")
        self.frames = self.size = 0
        self.cdp.on("Network.webSocketFrameReceived", self.frame)
        for _ in range(80):
            try:
                page.goto(url)
                break
            except Exception:
                time.sleep(0.1)
        if password:
            page.locator("#login input").fill(password)
            page.get_by_role("button", name="Войти", exact=True).click()
        page.locator("#engine.good").wait_for()
        page.wait_for_function(
            "n => document.querySelectorAll('[data-voice]').length === n", arg=count
        )
        page.wait_for_function(
            """() => Array.from(document.querySelectorAll('[data-voice] .status'))
            .filter(e => e.textContent === 'Играет').length === 4"""
        )

    def frame(self, event):
        self.frames += 1
        self.size += len(event["response"]["payloadData"].encode())

    def metrics(self):
        m = self.cdp.send("Performance.getMetrics")
        return {v["name"]: v["value"] for v in m["metrics"]}

    def start(self):
        self.before = self.metrics()
        self.frames = self.size = 0

    def report(self, elapsed):
        after = self.metrics()
        if self.errors or not self.frames:
            raise RuntimeError(self.errors or "Нет WebSocket")
        return dict(
            hz=round(self.frames / elapsed, 2),
            bytesPerSec=round(self.size / elapsed),
            mainThreadPct=round(
                (after["TaskDuration"] - self.before["TaskDuration"]) * 100 / elapsed, 2
            ),
            heapMiB=round(after["JSHeapUsedSize"] / 2**20, 2),
            nodes=after["Nodes"],
            visibility=self.page.evaluate("document.visibilityState"),
        )


def measure(tabs, seconds, process):
    page = tabs[-1].page
    page.bring_to_front()
    page.wait_for_timeout(1000)
    for t in tabs:
        t.start()
    initial = resources(process) if process else None
    unix = time.time()
    start = time.monotonic()
    samples = []
    # Toggle a local disclosure, never a transport or level command.
    while time.monotonic() - start < seconds:
        samples.append(page.evaluate("""async () => {
            const button = document.querySelector('.batchMenu summary')
            const start = performance.now()
            button.click()
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
            return performance.now() - start
        }"""))
        page.wait_for_timeout(200)
    elapsed = time.monotonic() - start
    final = resources(process) if process else None
    if len(samples) % 2:
        page.locator(".batchMenu summary").click()
    result = dict(
        startUnix=unix,
        seconds=round(elapsed, 3),
        tabs=[t.report(elapsed) for t in tabs],
        menuMedianMs=round(statistics.median(samples), 2),
        menuMaxMs=round(max(samples), 2),
        menuSamples=len(samples),
    )
    if initial:
        result.update(
            controlCPUOneCorePct=round(
                (final["cpuSec"] - initial["cpuSec"]) * 100 / elapsed, 2
            ),
            controlRssMiB=final["rssMiB"],
        )
    return result


def screens(tab, folder, count):
    page = tab.page
    page.bring_to_front()
    for width, height in [
        (1920, 1080),
        (1366, 768),
        (1280, 800),
        (1024, 768),
        (768, 1024),
        (390, 844),
    ]:
        for pct in [100, 125, 150]:
            # Equivalent CSS viewport and DPR, not OS zoom or physical touch.
            tab.cdp.send(
                "Emulation.setDeviceMetricsOverride",
                dict(
                    width=round(width * 100 / pct),
                    height=round(height * 100 / pct),
                    deviceScaleFactor=pct / 100,
                    mobile=False,
                ),
            )
            page.wait_for_timeout(150)
            png = base64.b64decode(tab.cdp.send("Page.captureScreenshot")["data"])
            w, h = struct.unpack_from(">II", png, 16)
            assert abs(w - width) <= 1 and abs(h - height) <= 1, (w, h)
            (folder / f"{count}-{width}x{height}-{pct}.png").write_bytes(png)


def probe(args, url, password, count, process=None):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.getenv("BROWSER", "chrome"))
        context = browser.new_context(
            ignore_https_errors=True, viewport=dict(width=1366, height=768)
        )
        tabs = []
        for n in (1, 2):
            tabs.append(Tab(context, url, password if n == 1 else None, count))
            result = measure(tabs, args.seconds, process)
            body = context.request.get(url + "/panel.js")
            assert body.ok
            result.update(
                sources=count,
                chrome=browser.version,
                bundle=hashlib.sha256(body.body()).hexdigest(),
            )
            print(json.dumps(result), flush=True)
            (args.output / f"{count}-{n}.json").write_text(json.dumps(result, indent=2))
        if args.screens:
            screens(tabs[-1], args.output, count)
        browser.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--serve", type=int)
    mode.add_argument("--url")
    p.add_argument("--runtime", type=Path)
    p.add_argument("--cert", type=Path)
    p.add_argument("--key", type=Path)
    p.add_argument("--sources", type=int, choices=(4, 16, 32, 64))
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--seconds", type=int, default=8)
    p.add_argument("--serve-seconds", type=int, default=120)
    p.add_argument("--screens", action="store_true")
    args = p.parse_args()
    if not args.url and not args.runtime:
        p.error("--runtime")
    if args.url and (
        urlsplit(args.url).hostname != "127.0.0.1"
        or urlsplit(args.url).scheme != "https"
    ):
        p.error("Только локальный проброс HTTPS")
    if args.url or args.serve:
        if not args.sources or not os.getenv("PLAYER_PASSWORD"):
            p.error("Укажите --sources и временный PLAYER_PASSWORD")
        password = os.environ["PLAYER_PASSWORD"]
    else:
        password = secrets.token_urlsafe(24)
    args.output.mkdir(parents=True, exist_ok=True)
    for count in [args.sources] if args.sources else [4, 16, 32, 64]:
        if args.url:
            probe(args, args.url.rstrip("/"), password, count)
        else:
            with local(args, count, password) as (url, process):
                if args.serve:
                    serve(args, process, count)
                else:
                    probe(args, url, password, count, process)


if __name__ == "__main__":
    main()
