#include "ipc.hpp"
#include "sink.hpp"
#include <deque>
#include <iostream>
#include <random>
using namespace player;
using namespace audio;
using namespace std::chrono_literals;
struct Controller {
  Runtime rt;
  std::unique_ptr<Program> active;
  J config;
  std::mt19937_64 random{std::random_device{}()};
  uint64_t instance = random(), counter = 0;
  Snapshot current{};
  std::array<std::shared_ptr<Source>, 64> pins;
  std::deque<Event> history;
  struct Entry {
    std::string key, body;
    J reply;
    Clock::time_point time;
  };
  std::deque<Entry> cache;
  std::atomic<uint64_t> processing = 0, late = 0, xruns = 0, drops = 0;
  std::atomic<bool> healthy = true;
  bool live = false, fallback = false;
  std::string source = "internal", uuid;
  bool diagnostic = false, readOnly = false;
  bool locked() {
    if (!live)
      return true;
    std::ifstream f("transport/ptp.lock");
    long long stamp = 0;
    f >> stamp;
    auto age = std::time(nullptr) - stamp;
    return stamp > 0 && age >= 0 && age < 4;
  }
  void drain() {
    Event e;
    while (rt.events.pop(e)) {
      history.push_back(e);
      if (history.size() > 2048)
        history.pop_front();
    }
    while (rt.images.pop(current)) {
    }
  }
  void swap(Program *p) {
    auto previous = rt.program;
    p->mapping.fill(-1);
    for (int i = 0; i < p->blocks.size(); ++i)
      for (int j = 0; j < rt.program->blocks.size(); ++j) {
        auto &a = p->blocks[i];
        auto &b = rt.program->blocks[j];
        if (a.id == b.id && a.speech == b.speech &&
            std::equal(a.tracks.begin(), a.tracks.end(), b.tracks.begin(),
                       b.tracks.end(),
                       [](auto &x, auto &y) { return x.id == y.id; }))
          p->mapping[i] = j;
      }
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
          next[i] = pins[j].get() == v.pinned
                        ? pins[j]
                        : previous->blocks[j].tracks[v.track].source;
        }
        pins = std::move(next);
        return;
      }
      std::this_thread::sleep_for(1ms);
    }
  }
  J saved;
  bool checkpointError = false;
  bool bootPending = true;
  Clock::time_point nextCheck{};
  void savePlayback() {
    if (current.revision != active->revision || !current.revision)
      return;
    J playing = J::array(), levels = J::array();
    for (int i = 0; i < active->blocks.size(); ++i) {
      auto &v = current.voices[i];
      if (!active->blocks[i].speech && v.playing && !v.paused)
        playing.push_back(active->blocks[i].id);
    }
    for (auto &l : current.levels)
      levels.push_back({l.gain, l.mute});
    J doc = {{"revision", current.revision},
             {"playing", playing},
             {"levels", levels}};
    if (saved == doc)
      return;
    stage(doc, "playback.tmp");
    fs::rename("playback.tmp", "playback");
    saved = doc;
  }
  void tick() {
    drain();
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
          if (!current.voices[i].playing)
            handle({{"op", "command"},
                    {"revision", active->revision},
                    {"action", policy == "random" ? "random" : "play"},
                    {"block", b.id}});
        }
      }
      return;
    }
    try {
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
      if (b.tracks.empty()) {
        blocks[b.id] = {{"status", "error"}, {"gainDb", 0}, {"mute", true}};
        continue;
      }
      auto &t = b.tracks.at(v.track);
      uint64_t start = 0, total = 0;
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
      outputs.push_back(j);
    }
    const char *types[] = {"applied",     "rejected", "ignored",
                           "started",     "finished", "stopped",
                           "interrupted", "failed",   "cancelled"};
    for (auto &e : history)
      if (e.seq > since)
        events.push_back({{"seq", e.seq},
                          {"frame", e.frame},
                          {"commandId", e.id},
                          {"slot", e.slot},
                          {"track", e.track},
                          {"type", types[e.type]}});
    return {{"engine", std::to_string(instance)},
            {"revision", current.revision},
            {"frame", current.frame},
            {"blocks", blocks},
            {"outputs", outputs},
            {"seq", current.seq},
            {"events", events},
            {"ready", !diagnostic && locked() && healthy},
            {"configSource", source},
            {"configReadOnly", readOnly},
            {"ptp", live ? (locked() ? "locked" : "unknown") : "disabled"},
            {"generator",
             current.generator.frames ? current.generator.channel + 1 : 0},
            {"degraded", active->degraded},
            {"checkpointError", checkpointError},
            {"fallback", fallback},
            {"renderUs", processing.load()},
            {"wakeUs", late.load()},
            {"xruns", xruns.load()},
            {"drops", drops.load()}};
  }
  J handle(J j) {
    drain();
    auto op = j.at("op").get<std::string>();
    if (op == "status")
      return status(j.value("since", current.seq));
    if (op == "stopAll") {
      rt.emergency = true;
      bootPending = false;
      return {{"status", "accepted"}};
    }
    require(!diagnostic, "DIAGNOSTIC");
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
      require(rt.commands.push({0, active->revision, ++counter, g}), "FULL");
      return {{"status", "accepted"}};
    }
    if (op == "apply") {
      require(!readOnly, "CONFIG_READ_ONLY");
      auto candidate = j.at("config");
      require(candidate.at("revision") > active->revision, "STALE");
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
        swap(active.get());
        throw;
      }
      if (source == "usb") {
        try {
          commit(!fallback);
        } catch (...) {
          checkpointError = true;
        }
      }
      active = std::move(p);
      config = candidate;
      bootPending = false;
      fallback = false;
      history.clear();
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
      if (action != Stop && action != Pause && action != Gain && action != Mute)
        require(locked() && healthy, "TRANSPORT");
      Command cmd{0, action};
      if (j.contains("output")) {
        int o = j.at("output");
        require(o >= 1 && o <= 8 && (action == Gain || action == Mute));
        cmd.slot = 63 + o;
      } else {
        auto &blocks = active->blocks;
        auto it = std::find_if(blocks.begin(), blocks.end(), [&](auto &b) {
          return b.id == j.at("block").get<std::string>();
        });
        require(it != blocks.end(), "BLOCK");
        require(!it->tracks.empty(), "UNAVAILABLE");
        cmd.slot = it - blocks.begin();
        if (it->speech && action == Play) {
          auto t =
              std::find_if(it->tracks.begin(), it->tracks.end(),
                           [&](auto &a) { return a.id == j.at("message"); });
          require(t != it->tracks.end(), "MESSAGE_NOT_ASSIGNED");
          cmd.track = t - it->tracks.begin();
        } else if (action == Random || action == Shuffle || action == Seek) {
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
      auto &items = j.at("batch");
      require(items.is_array() && items.size() && items.size() <= 16, "BATCH");
      Batch batch;
      std::set<int> slots;
      for (auto &item : items) {
        auto cmd = parseCommand(item);
        require(cmd.slot < 64 && slots.insert(cmd.slot).second, "BATCH");
        batch.commands[batch.count++] = cmd;
      }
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
    Server server;
    auto c = std::make_unique<Controller>();
    Sink sink(argc > 1 ? argv[1] : "null", 240);
    c->live = sink.live;
    c->restore();
    std::thread render([&]() {
      auto tick = Clock::now();
      for (;;) {
        auto start = Clock::now();
        c->rt.render(240);
        c->processing = std::chrono::duration_cast<std::chrono::microseconds>(
                            Clock::now() - start)
                            .count();
        c->late = std::max<int64_t>(
            0,
            std::chrono::duration_cast<std::chrono::microseconds>(start - tick)
                .count());
        if (!c->healthy)
          std::fill_n(c->rt.engine.pcm.data(), 240 * 24, 0);
        auto before = sink.xruns;
        bool ok = sink.send(c->rt.engine.pcm.data()) && sink.xruns == before;
        if (!ok) {
          auto now = Clock::now();
          auto lag =
              std::chrono::duration_cast<std::chrono::microseconds>(now - tick)
                  .count();
          c->rt.discontinuity(std::max<int64_t>(0, lag) * 48 / 1000);
          tick = now;
        }
        c->healthy = ok;
        c->xruns = sink.xruns;
        c->drops = sink.drops;
        tick += 5ms;
        if (!sink.live || !ok)
          std::this_thread::sleep_until(tick);
      }
    });
    server.serve([&](J j) { return c->handle(j); }, [&] { c->tick(); });
  } catch (...) {
    std::cerr << "Ошибка запуска Runtime\n";
    return 1;
  }
}
