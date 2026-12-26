#include "ipc.hpp"
#include "render_prefault.hpp"
#include "render_probe.hpp"
#include "sink.hpp"
#include <charconv>
#include <cerrno>
#include <cstdlib>
#include <deque>
#include <iostream>
#include <mutex>
#include <random>
#include <string_view>
#ifdef __linux__
#include <sched.h>
#include <sys/resource.h>
#include <time.h>
#endif
using namespace player;
using namespace audio;
using namespace std::chrono_literals;

// Split only this process's existing CPU mask, before creating any decoders.
// All workers inherit the smaller set. No scheduler or host settings change.
static int splitWorkers() {
#ifdef __linux__
  cpu_set_t mask;
  if (sched_getaffinity(0, sizeof mask, &mask) || CPU_COUNT(&mask) < 4)
    return -1;
  for (int i = CPU_SETSIZE - 1; i >= 0; --i) {
    if (!CPU_ISSET(i, &mask))
      continue;
    CPU_CLR(i, &mask);
    return sched_setaffinity(0, sizeof mask, &mask) == 0 ? i : -1;
  }
#endif
  return -1;
}
static int placeRenderer(int cpu) {
#ifdef __linux__
  if (cpu >= 0) {
    cpu_set_t mask;
    CPU_ZERO(&mask);
    CPU_SET(cpu, &mask);
    if (!sched_setaffinity(0, sizeof mask, &mask))
      return cpu;
  }
#endif
  return -1;
}

// Only a process explicitly launched with a sufficient RLIMIT_NICE can opt in.
// SCHED_OTHER with a nice boost is also the fallback for the opt-in profile.
static int renderPriority() {
#ifdef __linux__
  rlimit limit{};
  int current = getpriority(PRIO_PROCESS, 0);
  if (current > -8 && getrlimit(RLIMIT_NICE, &limit) == 0 &&
      limit.rlim_cur >= 28 && setpriority(PRIO_PROCESS, 0, -8) == 0)
    return -8;
  return current;
#else
  return 0;
#endif
}

// Elevate only the pinned output thread. Require a finite kernel-enforced
// budget for uninterrupted RT work. No capabilities or host changes needed.
static int selectRenderPolicy(int cpu) {
  const char *requested = std::getenv("PLAYER_RENDER_RR");
  if (!requested || std::string_view(requested) != "1")
    return 0;
#ifdef __linux__
  rlimit priority{}, budget{};
  if (cpu < 0)
    return -EINVAL;
  if (getrlimit(RLIMIT_RTPRIO, &priority) || getrlimit(RLIMIT_RTTIME, &budget))
    return -errno;
  if (priority.rlim_cur != 1 || priority.rlim_max != 1 ||
      budget.rlim_cur != 50000 || budget.rlim_max != 50000)
    return -EPERM;
  sched_param param{};
  param.sched_priority = 1;
  if (sched_setscheduler(0, SCHED_RR | SCHED_RESET_ON_FORK, &param))
    return -errno;
  return 1;
#else
  return -EINVAL;
#endif
}

// Read only the boot-relative signal in the isolated PTP profile. A stale
// or malformed sample must never fall back to the legacy wall clock.
static bool freshBootLock(std::istream &in, uint64_t nowCs) {
  char buf[48];
  in.read(buf, sizeof buf);
  const auto len = in.gcount();
  if (in.bad() || !in.eof() || len < 4 || buf[len - 1] != '\n')
    return false;
  const char *end = buf + len - 1;
  uint64_t stamp = 0, seq = 0;
  const auto first = std::from_chars(buf, end, stamp);
  if (first.ec != std::errc{} || first.ptr == end || *first.ptr != ' ')
    return false;
  const auto second = std::from_chars(first.ptr + 1, end, seq);
  return second.ec == std::errc{} && second.ptr == end && seq > 0 &&
         stamp > 0 && stamp <= nowCs && nowCs - stamp <= 200;
}

struct Controller {
  Runtime rt;
  std::unique_ptr<Program> active;
  J config;
  std::mt19937_64 random{std::random_device{}()};
  uint64_t instance = random(), counter = 0;
  Snapshot current{};
  RenderTimings timings;
#ifdef __linux__
  RenderPrefault prefault;
  std::atomic<bool> prefaultReady = false;
#endif
  std::array<std::shared_ptr<Source>, 64> pins;
  std::deque<Event> history;
  struct Entry {
    std::string key, body;
    J reply;
    Clock::time_point time;
  };
  std::deque<Entry> cache;
  std::atomic<uint64_t> processing = 0, late = 0;
  const SinkStats &sink;
  explicit Controller(const SinkStats &stats) : sink(stats) {}
  std::atomic<bool> healthy = true;
  bool live = false, fallback = false;
  std::string source = "internal", uuid;
  bool diagnostic = false, readOnly = false;
  const bool ptpOnly = [] {
    const char *value = std::getenv("PLAYER_PTP_ONLY");
    return value && std::string_view(value) == "1";
  }();
  std::mutex lockReader;
  bool locked() {
    if (!live)
      return true;
    // Serialize the monitor and synchronous admission checks, never render.
    std::lock_guard guard(lockReader);
    if (ptpOnly) {
#ifdef __linux__
      std::ifstream f("transport/ptp.boot");
      timespec now{};
      return rt.synchronized = clock_gettime(CLOCK_BOOTTIME, &now) == 0 &&
          freshBootLock(f, uint64_t(now.tv_sec) * 100 + now.tv_nsec / 10000000);
#else
      return rt.synchronized = false;
#endif
    }
    std::ifstream f("transport/ptp.lock");
    long long stamp = 0;
    f >> stamp;
    auto age = std::time(nullptr) - stamp;
    return rt.synchronized = stamp > 0 && age >= 0 && age < 4;
  }
  void drain() {
    timings.drain();
    Event e;
    while (rt.events.pop(e)) {
      history.push_back(e);
      if (history.size() > 2048)
        history.pop_front();
    }
    while (rt.images.pop(current)) {
    }
  }
  void swap(Program *p, bool rollback = false) {
    auto previous = rt.program;
    p->mapping.fill(-1);
    for (int i = 0; i < p->blocks.size(); ++i) {
      auto &a = p->blocks[i];
      a.remap.clear();
      if (p->installation != previous->installation)
        continue;
      for (int j = 0; j < rt.program->blocks.size(); ++j) {
        auto &b = rt.program->blocks[j];
        if (a.id != b.id || a.speech != b.speech)
          continue;
        if (a.playerId) {
          // Precompute index changes here, never search or allocate in
          // render().
          std::map<int, int> byId;
          for (int k = 0; k < a.tracks.size(); ++k)
            byId[a.tracks[k].id] = k;
          for (auto &prior : b.tracks)
            a.remap.push_back(byId.contains(prior.id) ? byId.at(prior.id) : -1);
        } else if (!std::equal(a.tracks.begin(), a.tracks.end(),
                               b.tracks.begin(), b.tracks.end(),
                               [](auto &x, auto &y) { return x.id == y.id; }))
          continue;
        p->mapping[i] = j;
        break;
      }
    }
    const auto deadline = Clock::now() + 1s;
    rt.nextProgram.store(p);
    for (;;) {
      drain();
      if (current.revision == p->revision) {
        std::array<std::shared_ptr<Source>, 64> next;
        for (int i = 0; i < p->blocks.size(); i++) {
          auto &v = current.voices[i];
          if (!v.pinned)
            continue;
          int j = p->mapping[i];
          if (pins[j].get() == v.pinned)
            next[i] = pins[j];
          else
            for (auto &track : previous->blocks[j].tracks)
              if (track.source.get() == v.pinned) {
                next[i] = track.source;
                break;
              }
        }
        pins = std::move(next);
        return;
      }
      if (!rollback && Clock::now() >= deadline) {
        // Never reclaim a graph already consumed by configure(). Only the
        // owner of the mailbox can withdraw the candidate or its fade.
        Program *expected = p;
        if (rt.nextProgram.compare_exchange_strong(expected, nullptr))
          throw std::runtime_error("OUTPUT_STALLED");
        expected = p;
        if (rt.transition.compare_exchange_strong(expected, previous))
          throw std::runtime_error("OUTPUT_STALLED");
      }
      std::this_thread::sleep_for(1ms);
    }
  }
  J saved;
  bool checkpointError = false;
  bool bootPending = true;
  Clock::time_point nextCheck{};
  Clock::time_point nextPosition{};
  void savePlayback(bool stopped = false) {
    if (current.revision != active->revision || !current.revision)
      return;
    J playing = J::array(), levels = J::array(), positions = J::object();
    for (int i = 0; i < active->blocks.size(); ++i) {
      auto &v = current.voices[i];
      auto &b = active->blocks[i];
      if (v.track >= 0 && !stopped && !b.speech && v.playing && !v.paused) {
        playing.push_back(b.id);
        if (b.playerId && config.at("blocks").at(b.id).value(
                              "startup", "stop") == "restore") {
          auto &t = b.tracks[v.track];
          positions[b.id] = {{"track", t.id}, {"frame", v.pinned ? 0 : v.pos}};
          if (Clock::now() < nextPosition && saved.contains("positions") &&
              saved.at("positions").contains(b.id) &&
              saved.at("positions").at(b.id).at("track") == t.id)
            positions[b.id] = saved.at("positions").at(b.id);
        }
      }
    }
    for (auto &l : current.levels)
      levels.push_back({l.gain, l.mute});
    J doc = {{"revision", current.revision},
             {"playing", playing},
             {"levels", levels}};
    if (!active->installation.empty()) {
      doc["positions"] = positions;
      doc["installationId"] = active->installation;
    }
    if (saved == doc)
      return;
    stage(doc, "playback.tmp");
    fs::rename("playback.tmp", "playback");
    saved = doc;
    if (!positions.empty() && Clock::now() >= nextPosition)
      nextPosition = Clock::now() + 10s;
  }
  std::atomic<uint64_t> checkpointEpoch = 0;
  void tick() {
    drain();
    if (rt.stopEpoch.load() != checkpointEpoch.load()) {
      bootPending = false;
      if (current.epoch != rt.stopEpoch.load())
        return;
      try {
        if (!active->installation.empty())
          savePlayback(true);
        checkpointEpoch = current.epoch;
      } catch (...) {
        checkpointError = true;
      }
      return;
    }
    if (!active->revision || current.revision != active->revision ||
        Clock::now() < nextCheck)
      return;
    nextCheck = Clock::now() + 500ms;
    for (size_t i = 0; i < pins.size(); ++i)
      if (!current.voices[i].pinned)
        pins[i].reset();
    if (bootPending) {
      if (!locked() || !healthy)
        return;
      bootPending = false;
      for (int i = 0; i < active->blocks.size(); ++i) {
        auto &b = active->blocks[i];
        if (b.speech || b.tracks.empty())
          continue;
        auto policy = config.at("blocks").at(b.id).value("startup", "stop");
        bool was = saved.contains("playing") &&
                   std::find(saved["playing"].begin(), saved["playing"].end(),
                             b.id) != saved["playing"].end();
        if (policy == "always" ||
            (was && (policy == "restore" || policy == "random"))) {
          if (current.voices[i].playing)
            continue;
          J order = {{"op", "command"},
                     {"revision", active->revision},
                     {"action", policy == "random" ? "random" : "play"}};
          if (b.playerId) {
            order["player"] = b.playerId;
            if (policy == "restore" && saved.contains("positions") &&
                saved.at("positions").contains(b.id)) {
              auto &point = saved.at("positions").at(b.id);
              for (auto &t : b.tracks)
                if (point.contains("track") && point.at("track") == t.id &&
                    point.contains("frame") &&
                    point.at("frame").is_number_unsigned() &&
                    point.at("frame") < t.length) {
                  order["action"] = "seek";
                  order["track"] = t.id;
                  order["position"] = point.at("frame");
                  break;
                }
            }
          } else
            order["block"] = b.id;
          try {
            handle(order, true);
          } catch (const std::exception &) {
            checkpointError = true;
          }
        }
      }
      return;
    }
    try {
      if (!rt.emergency.load())
        savePlayback();
      checkpointError = false;
    } catch (...) {
      checkpointError = true;
    }
  }
  bool loadGraph(bool usb) {
    for (auto path : {usb ? "config-volume/active" : "active",
                      usb ? "config-volume/previous" : "previous"}) {
      try {
        auto j = readConfig(path);
        active = prepare(j, nullptr, true);
        config = j;
        return true;
      } catch (...) {
        fallback = true;
      }
    }
    return false;
  }
  void restore() {
    if (fs::exists("bootstrap.json")) {
      try {
        std::ifstream f("bootstrap.json");
        auto boot = J::parse(f);
        require(boot.at("schemaVersion") == 1);
        uuid = boot.at("uuid");
        source = "usb";
        if (!mountedConfig(uuid) || !loadGraph(true)) {
          readOnly = fallback = true;
          source = "internal-backup";
          if (boot.at("missing") == "backup")
            loadGraph(false);
        }
      } catch (...) {
        fallback = true;
      }
      if (!active) {
        diagnostic = readOnly = true;
        source = "diagnostic";
      }
    } else if (fs::exists("active") || fs::exists("previous"))
      loadGraph(false);
    if (!active) {
      active = std::make_unique<Program>();
      config = {{"revision", 0},
                {"schemaVersion", 1},
                {"blocks", J::object()},
                {"links", J::array()}};
    }
    rt.configure(active.get());
    try {
      if (fs::exists("playback")) {
        auto snapshot = readConfig("playback");
        if (snapshot.at("revision") == active->revision &&
            snapshot.value("installationId", "") == active->installation &&
            snapshot.at("levels").size() == 72) {
          saved = snapshot;
          for (int i = 0; i < 72; ++i) {
            const auto &v = saved.at("levels").at(i);
            float gain = v.at(0);
            bool mute = v.at(1);
            if (!(gain > 0 && gain <= (i < 64 ? 4 : 1)))
              continue;
            auto &l = rt.state.levels[i];
            l.gain = gain;
            l.mute = mute;
            (i < 64 ? rt.engine.buses[i].gain : rt.engine.outputs[i - 64].gain)
                .set(mute ? 0 : gain, 0);
          }
        }
      }
    } catch (...) {
      checkpointError = true;
      saved = nullptr;
    }
  }
  J status(uint64_t since) {
    drain();
    auto previous = current.frame;
    for (int n = 0; n < 30 && current.frame == previous; n++) {
      std::this_thread::sleep_for(1ms);
      drain();
    }
    J blocks = J::object(), outputs = J::array(), events = J::array();
    auto level = [](Level l) {
      return J{{"gainDb", 20 * std::log10(l.gain)}, {"mute", l.mute}};
    };
    auto meter = [](Meter m) {
      return J{{"peak", m.peak}, {"rms", m.rms}, {"hold", m.hold}};
    };
    for (int i = 0; i < active->blocks.size(); i++) {
      auto &b = active->blocks[i];
      auto v = current.voices[i];
      if (b.tracks.empty() && !v.playing) {
        blocks[b.id] = {
            {"status", b.playerId && b.signature == "[]" ? "empty" : "error"},
            {"gainDb", 0},
            {"mute", true}};
        continue;
      }
      const Track detached{v.detachedId, {}, v.length};
      const auto &t = v.track < 0 ? detached : b.tracks.at(v.track);
      uint64_t start = 0, total = v.track < 0 ? v.length : 0;
      for (int j = 0; j < b.tracks.size(); ++j) {
        if (j == v.track)
          start = total;
        total += j == v.track && v.pinned ? v.length : b.tracks[j].length;
      }
      auto j = level(current.levels[i]);
      j.update({{"status", !v.playing ? "stopped"
                           : v.paused ? "paused"
                                      : "playing"},
                {"track", v.playing ? t.id : 0},
                {"position", v.pos / 48000.},
                {"playlistPosition", (start + v.pos) / 48000.},
                {"playlistDuration", total / 48000.},
                {"duration", (v.pinned ? v.length : t.length) / 48000.},
                {"pendingReplacement", v.pinned != nullptr},
                {"previousMedia", v.pinned ? v.pinned->path : ""},
                {"playbackId", v.id},
                {"meter", meter(current.buses[i])}});
      blocks[b.id] = j;
    }
    for (int i = 0; i < 8; i++) {
      auto j = level(current.levels[64 + i]);
      j.update({{"pre", meter(current.pre[i])},
                {"post", meter(current.post[i])},
                {"guard", current.guards[i]},
                {"reduction", current.reduction[i]}});
      if (!active->installation.empty())
        j["preLimiterPeak"] = current.preLimiterPeak[i];
      outputs.push_back(j);
    }
    const char *types[] = {"applied",     "rejected", "ignored",
                           "started",     "finished", "stopped",
                           "interrupted", "failed",   "cancelled"};
    for (auto &e : history)
      if (e.seq > since) {
        events.push_back({{"seq", e.seq},
                          {"frame", e.frame},
                          {"commandId", e.id},
                          {"slot", e.slot},
                          {"track", e.track},
                          {"type", types[e.type]}});
        if (e.missed) events.back()["reason"] = "MISSED_FRAME";
        if (e.playerId) {
          events.back()["player"] = e.playerId;
          if (e.trackId)
            events.back()["track"] = e.trackId;
        }
      }
    bool v2 = !active->installation.empty();
    if (v2)
      for (auto &b : active->blocks) {
        auto &entry = blocks[b.id];
        entry["id"] = b.playerId;
        entry["role"] = b.speech ? "messages" : "music";
        entry["mode"] = b.single ? "single" : "playlist";
      }
    const bool ptp = locked();
    J result = {{"engine", std::to_string(instance)},
                {"revision", current.revision},
                {"frame", current.frame},
                {"stopEpoch", current.epoch},
                {"supportsIssuedNs", true},
                {v2 ? "players" : "blocks", blocks},
                {"outputs", outputs},
                {"seq", current.seq},
                {"events", events},
                {"ready", !diagnostic && ptp && healthy},
                {"configSource", source},
                {"configReadOnly", readOnly},
                {"ptp", live ? (ptp ? "locked" : "unknown") : "disabled"},
                {"generator",
                 current.generator.frames ? current.generator.channel + 1 : 0},
                {"degraded", active->degraded},
                {"checkpointError", checkpointError},
                {"fallback", fallback},
                {"timing", timings.timing()},
                {"streamWorkers", Stream::count()},
                {"renderUs", processing.load()},
                {"wakeUs", late.load()},
                {"xruns", sink.xruns.load()},
                {"drops", sink.drops.load()},
                {"writtenFrames", sink.writtenFrames.load()},
                {"lostFrames", sink.lostFrames.load()},
                {"waitTimeouts", sink.waitTimeouts.load()},
                {"waitErrors", sink.waitErrors.load()},
                {"writeErrors", sink.writeErrors.load()},
                {"recoveries", sink.recoveries.load()},
                {"recoveryFailures", sink.recoveryFailures.load()},
                {"forcedSilenceFrames", sink.forcedSilenceFrames.load()},
                {"skippedFrames", sink.skippedFrames.load()}};
#ifdef __linux__
    if (prefaultReady.load(std::memory_order_acquire))
      result["timing"]["renderPrefault"] = {
          {"pageSize", prefault.pageSize}, {"requestedBytes", prefault.requestedBytes},
          {"imageBytes", prefault.imageBytes}, {"stackBytes", prefault.stackBytes},
          {"errors", prefault.errors}, {"limited", prefault.limited},
          {"majorFaults", prefault.majorFaults}, {"minorFaults", prefault.minorFaults},
          {"elapsedUs", prefault.elapsedUs}};
#endif
    if (v2) {
      result["installationId"] = active->installation;
      result["routes"] = J::array();
      for (int i = 0; i < active->links.size(); ++i) {
        auto &r = active->links[i];
        result["routes"].push_back(
            {{"player", active->blocks[r.bus].playerId},
             {"output", r.out + 1},
             {"attenuationDb",
              20 * std::log10(std::max(0.0001f, current.routeLevel[i]))}});
      }
    }
    return result;
  }
  std::atomic<int64_t> stoppedAt = 0;
  static int64_t nanos(Clock::time_point t) {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(t.time_since_epoch()).count();
  }
  uint64_t stopAll() {
    auto now = nanos(Clock::now());
    auto prior = stoppedAt.load();
    while (prior < now && !stoppedAt.compare_exchange_weak(prior, now)) {}
    return ++rt.stopEpoch;
  }
  J handle(J j, bool boot = false, Clock::time_point accepted = Clock::now()) {
    auto epoch = boot ? uint64_t(0) : rt.stopEpoch.load();
    drain();
    auto op = j.at("op").get<std::string>();
    if (op == "status")
      return status(j.value("since", current.seq));
    if (op == "stopAll") {
      stopAll();
      bootPending = false;
      if (!active->installation.empty()) {
        // Publish the stop first; checkpoint I/O belongs to the control thread.
        try {
          savePlayback(true);
          nextCheck = Clock::now() + 500ms;
        } catch (...) {
          checkpointError = true;
        }
      }
      return {{"status", "accepted"}};
    }
    require(!diagnostic, "DIAGNOSTIC");
    if (!boot && (op == "command" || op == "generator")) {
      // Same-host IPC uses CLOCK_MONOTONIC (Linux) or QPC (Windows).
      const auto issued = j.value("issuedNs", nanos(accepted));
      j.erase("issuedNs");
      require(std::min(issued, nanos(accepted)) > stoppedAt.load(), "STALE");
    }
    if (op == "generator") {
      Generator g;
      if (!j.value("stop", false)) {
        require(locked() && healthy, "TRANSPORT");
        int c = j.at("channel"), seconds = j.at("seconds");
        g.hz = j.at("hz");
        g.kind = j.at("kind");
        require(c > 0 && c <= 8 && seconds >= 1 && seconds <= 60 &&
                g.kind >= 0 && g.kind < 3 && g.hz >= 20 && g.hz <= 20000);
        g.level = db(j.at("gainDb"), -12);
        g.channel = c - 1;
        g.frames = seconds * 48000;
      }
      require(rt.commands.push({0, active->revision, ++counter, g, epoch}), "FULL");
      return {{"status", "accepted"}};
    }
    if (op == "apply") {
      require(!readOnly, "CONFIG_READ_ONLY");
      auto candidate = j.at("config");
      require(candidate.at("revision") > active->revision, "STALE");
#ifdef TEST_SLOW_PREPARE
      if (active->revision && !fs::exists("stall-output"))
        std::this_thread::sleep_for(5s);
#endif
      auto p = prepare(candidate, active.get());
      stage(candidate);
      if (source == "usb") {
        require(mountedConfig(uuid), "CONFIG_VOLUME");
        stage(candidate, "config-volume/candidate");
      }
      swap(p.get());
      try {
        if (source == "usb")
          commit(!fallback, "config-volume");
        else
          commit(!fallback);
      } catch (...) {
        swap(active.get(), true);
        throw;
      }
      if (source == "usb") {
        try {
          commit(!fallback);
        } catch (...) {
          checkpointError = true;
        }
      }
      if (active->installation.empty() || active->installation != p->installation)
        history.clear();
      active = std::move(p);
      config = candidate;
      bootPending = false;
      fallback = false;
      return {{"revision", active->revision}};
    }
    require(op == "command", "OP");
    auto key = j.value("requestId", "");
    auto body = j.dump();
    while (!cache.empty() &&
           (Clock::now() - cache.front().time > 60s || cache.size() > 1024))
      cache.pop_front();
    if (!key.empty())
      for (auto &e : cache)
        if (e.key == key) {
          require(e.body == body, "CONFLICT");
          return e.reply;
        }
    require(j.at("revision") == active->revision, "STALE");
    auto parseCommand = [this](const J &j) {
      static const std::map<std::string, Action> actions = {
          {"play", Play},         {"random", Random}, {"pause", Pause},
          {"resume", Resume},     {"stop", Stop},     {"restart", Restart},
          {"reshuffle", Shuffle}, {"seek", Seek},     {"gainDb", Gain},
          {"mute", Mute}};
      auto action = actions.at(j.at("action").get<std::string>());
      if (Runtime::needsTransport(action))
        require(locked() && healthy, "TRANSPORT");
      Command cmd{0, action};
      bool v2 = !active->installation.empty();
      require(j.count("output") + j.count("player") + j.count("block") == 1 &&
                  !j.contains("group") && (!v2 || !j.contains("message")) &&
                  (!j.contains("track") ||
                   (v2 && j.contains("player") &&
                    (action == Play || action == Restart || action == Seek))),
              "TARGET");
      if (j.contains("output")) {
        require(j.at("output").is_number_unsigned() && j.at("output") <= 8);
        int o = j.at("output");
        require(o >= 1 && o <= 8 && (action == Gain || action == Mute));
        cmd.slot = 63 + o;
      } else {
        if (v2)
          require(j.contains("player") && j.at("player").is_number_integer() &&
                      j.at("player") > 0 && j.at("player") <= 65535,
                  "PLAYER");
        else
          require(j.contains("block"), "BLOCK");
        auto &blocks = active->blocks;
        auto it = std::find_if(blocks.begin(), blocks.end(), [&](auto &b) {
          return v2 ? b.playerId == j.at("player")
                    : b.id == j.at("block").get<std::string>();
        });
        require(it != blocks.end(), v2 ? "PLAYER" : "BLOCK");
        require(!it->tracks.empty() || (v2 && (action == Stop || action == Pause ||
                action == Resume || action == Gain || action == Mute)), "UNAVAILABLE");
        cmd.slot = it - blocks.begin();
        if (v2 && j.contains("track")) {
          auto &id = j.at("track");
          require(id.is_number_integer() && id > 0 && id <= 65535, "TRACK");
          auto t = std::find_if(it->tracks.begin(), it->tracks.end(),
                                [&](auto &a) { return a.id == id; });
          require(t != it->tracks.end(), "TRACK");
          cmd.targeted = true;
          cmd.track = t - it->tracks.begin();
          if (action == Seek) {
            auto &pos = j.at("position");
            require(pos.is_number_unsigned() && pos < t->length, "POSITION");
            cmd.position = pos.get<uint64_t>();
          }
        } else if (!v2 && it->speech && action == Play) {
          auto t =
              std::find_if(it->tracks.begin(), it->tracks.end(),
                           [&](auto &a) { return a.id == j.at("message"); });
          require(t != it->tracks.end(), "MESSAGE_NOT_ASSIGNED");
          cmd.track = t - it->tracks.begin();
        } else if (action == Random || action == Shuffle || action == Seek) {
          if (action == Seek)
            require(j.at("position").is_number_unsigned(), "POSITION");
          uint64_t total = 0;
          for (auto &t : it->tracks)
            total += t.length;
          auto pos = action == Seek ? j.at("position").get<uint64_t>()
                                    : std::uniform_int_distribution<uint64_t>(
                                          0, total - 1)(random);
          require(pos < total, "POSITION");
          while (pos >= it->tracks[cmd.track].length)
            pos -= it->tracks[cmd.track++].length;
          cmd.position = pos;
        }
      }
      if (action == Gain)
        cmd.level = db(j.at("value"), cmd.slot >= 64 ? 0 : 12);
      if (action == Mute)
        cmd.level = j.at("value").get<bool>();
      return cmd;
    };
    Task task{};
    if (j.contains("batch")) {
      require(!j.contains("action") && !j.contains("player") &&
                  !j.contains("block") && !j.contains("output"),
              "BATCH");
      auto &items = j.at("batch");
      Batch batch;
      require(items.is_array() && items.size() && items.size() <= batch.commands.size(), "BATCH");
      std::set<int> slots;
      for (auto &item : items) {
        auto cmd = parseCommand(item);
        require(cmd.slot < 64 && slots.insert(cmd.slot).second, "BATCH");
        batch.commands[batch.count++] = cmd;
      }
      // Provide an immediate reason. Render rechecks at the actual frame.
      require(Runtime::validBatch(batch, active.get(), current, true), "RESOURCES");
      task.payload = batch;
    } else
      task.payload = parseCommand(j);
    require(!(j.contains("relative") && j.contains("frame")), "TIME");
    if (j.contains("relative"))
      require(j.at("relative").is_number_unsigned() &&
                  j.at("relative") <= 48000ULL * 86400,
              "TIME");
    if (j.contains("frame"))
      require(j.at("frame").is_number_unsigned(), "TIME");
    auto frame =
        j.value("frame", current.frame + j.value("relative", uint64_t(0)));
    auto id = ++counter;
    task.frame = frame;
    task.revision = active->revision;
    task.id = id;
    task.epoch = epoch;
    require(rt.commands.push(task), "FULL");
    J reply = {{"status", "accepted"},
               {"commandId", id},
               {"engine", std::to_string(instance)}};
    if (!key.empty())
      cache.push_back({key, body, reply, Clock::now()});
    return reply;
  }
};
int main(int argc, char **argv) {
  try {
    const int renderCpu = splitWorkers();
    Server server, stop(true);
    Sink sink(argc > 1 ? argv[1] : "null", 240);
    auto c = std::make_unique<Controller>(sink);
    c->live = sink.live;
    c->restore();
    std::thread monitor;
    if (sink.live) {
      c->locked();
      monitor = std::thread([&] {
        for (;;) {
          std::this_thread::sleep_for(50ms);
          c->locked();
        }
      });
    }
    std::thread render([&]() {
      c->timings.renderCpu = placeRenderer(renderCpu);
#ifdef __linux__
      c->prefault = RenderPrefault::run();
      c->prefaultReady.store(true, std::memory_order_release);
#endif
      c->timings.renderNice = renderPriority();
      c->timings.renderRR = selectRenderPolicy(c->timings.renderCpu.load());
      auto tick = Clock::now();
      OutputClock outputClock{tick};
      auto previous = tick - 5ms;
      int previousDepth = -1;
      for (;;) {
        const auto frame = c->rt.state.frame;
        const auto seq = c->rt.state.seq;
        RenderProbe probe;
        auto start = Clock::now();
        c->rt.outputReady = c->healthy.load();
        c->rt.render(240);
        const auto elapsed = Clock::now() - start;
        const auto renderUs = std::chrono::duration_cast<std::chrono::microseconds>(elapsed).count();
        RenderTimings::Period sample{};
        if (renderUs > 5000) {
          auto &e = sample.evidence;
          probe.finish(e, elapsed);
          e.monotonicUs = std::chrono::duration_cast<std::chrono::microseconds>(
                              start.time_since_epoch()).count();
          e.frame = frame;
          e.revision = c->rt.state.revision;
          e.eventDelta = c->rt.state.seq - seq;
          e.periodErrorUs = std::chrono::duration_cast<std::chrono::microseconds>(
                                start - previous - 5ms).count();
          e.queuedBeforeFrames = previousDepth;
        }
        c->processing = renderUs;
        c->late = std::max<int64_t>(
            0,
            std::chrono::duration_cast<std::chrono::microseconds>(start - tick)
                .count());
        bool silence = !c->rt.outputReady;
        if (silence)
          std::fill_n(c->rt.engine.pcm.data(), 240 * 24, 0);
        auto io = Clock::now();
        auto before = sink.xruns.load();
        bool ok = sink.send(c->rt.engine.pcm.data(), silence) && sink.xruns == before;
#ifdef TEST_SLOW_PREPARE
        // Removing the test flag can briefly deny stat() on Windows.
        std::error_code flagError;
        if (fs::exists("stall-output", flagError)) {
          std::ofstream("output-blocked").put('1');
          while (fs::exists("stall-output", flagError))
            std::this_thread::sleep_for(5ms);
          tick = Clock::now();
        }
#endif
        auto depth = sink.queuedFrames();
        auto done = Clock::now();
        // Use the existing post-transfer reading, including for the next
        // block's input estimate. No new device operation in this probe.
        if (sink.live)
          sample.evidence.queuedAfterFrames = previousDepth = depth;
        auto skipped = outputClock.advance(done, depth, sink.frames, !ok);
        auto micros = [](auto duration) -> uint64_t {
          return std::abs(std::chrono::duration_cast<std::chrono::microseconds>(duration).count());
        };
        // Blocking ALSA drives its own clock. No timer wake is measured there.
        sample.times = {sink.live ? 0 : c->late.load(), uint64_t(renderUs),
                        micros(done - io), micros(start - previous - 5ms)};
        c->timings.push(sample);
        previous = start;
        if (!ok) {
          sink.skippedFrames += skipped;
          c->rt.discontinuity(skipped);
          tick = done;
        }
        c->healthy = ok;
        tick += 5ms;
        if (!sink.live || !ok)
          std::this_thread::sleep_until(tick);
      }
    });
    std::thread priority([&]() {
      stop.serve([&](J j, auto) {
        require(j.at("op") == "stopAll", "PROTOCOL");
        auto epoch = c->stopAll();
        auto deadline = Clock::now() + 60ms;
        while (c->checkpointEpoch.load() < epoch && Clock::now() < deadline)
          std::this_thread::sleep_for(1ms);
        return J{{"status", "accepted"}, {"stopEpoch", epoch},
                 {"checkpointed", c->checkpointEpoch.load() >= epoch}};
      }, [] {});
    });
    // Runtime publishes the first snapshot after prefault and render, before
    // the first potentially stalled sink transfer. Keep StopAll independent.
    while (!c->rt.images.pop(c->current))
      std::this_thread::sleep_for(1ms);
    server.serve([&](J j, auto accepted) { return c->handle(j, false, accepted); }, [&] { c->tick(); });
  } catch (...) {
    std::cerr << "Ошибка запуска Runtime\n";
    return 1;
  }
}
