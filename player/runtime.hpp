#pragma once
#include "media.hpp"
#include <string>
#include <variant>
namespace player {
struct Track {
  int id;
  std::shared_ptr<Source> source;
  uint64_t length;
  float gain = 1;
};
struct Block {
  std::string id, signature;
  int playerId = 0;
  bool single = false;
  std::vector<int> remap;
  bool speech = false, loop = false;
  int in = 480, out = 4800, wait = 0;
  std::vector<Track> tracks;
  float gain = 1;
  bool mute = false;
};
struct Link {
  int bus, out;
  uint64_t triggers = 0;
  float depth = .1f, gain = 1;
  bool mute = false;
  int attack = 9600, hold = 14400, release = 72000;
};
struct Level {
  float gain = 1;
  bool mute = false, bypass = false;
  float ceiling = .89125094f;
};
template <int Channels> struct ProgramFor {
  std::string installation;
  std::vector<Block> blocks;
  std::vector<Link> links;
  std::array<Level, Channels> outputs;
  uint64_t revision = 0;
  bool degraded = false;
  std::array<int, 64> mapping{};
};
enum Action {
  Play,
  Random,
  Pause,
  Resume,
  Stop,
  Restart,
  Shuffle,
  Seek,
  Gain,
  Mute
};
struct Command {
  int slot;
  Action op;
  int track = 0;
  uint64_t position = 0;
  float level = 1;
  bool targeted = false;
};
struct Generator {
  int channel = -1, kind = 0, hz = 400, frames = 0;
  float level = 0;
};
struct Batch {
  std::array<Command, 64> commands{};
  int count = 0;
};
struct Task {
  uint64_t frame, revision, id;
  std::variant<Command, Generator, Batch> payload;
  uint64_t epoch = 0;
};
enum EventType {
  Applied,
  Rejected,
  Ignored,
  Started,
  Finished,
  Stopped,
  Interrupted,
  Failed,
  Cancelled
};
struct Event {
  uint64_t frame, id;
  int slot, track;
  EventType type;
  uint64_t seq;
  bool missed = false;
  int playerId = 0, trackId = 0;
};
struct Voice {
  bool playing = false, paused = false;
  int track = 0, delay = 0;
  uint64_t pos = 0, id = 0;
  audio::Ramp fade, supply;
  bool started = false, changing = false;
  Command next{};
  uint64_t nextId = 0;
  int missing = 0, preparing = 0;
  // Control retains the playing version until the next track boundary.
  Source *pinned = nullptr;
  int detachedId = 0;
  uint64_t length = 0;
  float gain = 1;
};
template <int Channels> struct SnapshotFor {
  uint64_t epoch = 0;
  Generator generator{};
  uint64_t frame = 0, revision = 0, seq = 0;
  std::array<Voice, 64> voices;
  std::array<Level, 64 + Channels> levels;
  std::array<audio::Meter, 64> buses;
  std::array<audio::Meter, Channels> pre, post;
  std::array<float, Channels> reduction, preLimiterPeak{};
  std::array<float, 256> routeLevel{};
  std::array<uint64_t, Channels> guards;
};
template <int Channels> struct RuntimeFor {
  static_assert(Channels > 0);
  using Program = ProgramFor<Channels>;
  using Snapshot = SnapshotFor<Channels>;
  audio::Engine engine{65, Channels, 257};
  ma_waveform wave{};
  ma_noise white{}, pink{};
  RuntimeFor() {
    auto tone = ma_waveform_config_init(ma_format_f32, 1, 48000,
                                        ma_waveform_type_sine, 1, 400);
    auto w = ma_noise_config_init(ma_format_f32, 1, ma_noise_type_white, 77, 1);
    auto p = ma_noise_config_init(ma_format_f32, 1, ma_noise_type_pink, 99, 1);
    if (ma_waveform_init(&tone, &wave) || ma_noise_init(&w, nullptr, &white) ||
        ma_noise_init(&p, nullptr, &pink))
      throw std::runtime_error("GENERATOR");
  }
  ~RuntimeFor() {
    ma_noise_uninit(&white, nullptr);
    ma_noise_uninit(&pink, nullptr);
    ma_waveform_uninit(&wave);
  }
  void generate(int n) {
    auto &g = state.generator;
    auto data = engine.buses[64].data.data();
    int take = std::min(n, g.frames);
    if (!g.kind)
      ma_waveform_read_pcm_frames(&wave, data, take, nullptr);
    else
      ma_noise_read_pcm_frames(g.kind == 1 ? &white : &pink, data, take,
                               nullptr);
    for (int i = 0; i < take; ++i)
      data[i] *= g.level * std::min(1.f, (g.frames - i) / 240.f);
    g.frames -= take;
    duck[engine.routes.size()].fill(1);
    engine.routes.push_back({64, g.channel});
  }
  audio::Queue<Task> commands{1024};
  audio::Queue<Event> events{2048};
  audio::Queue<Snapshot> images{16};
  std::atomic<uint64_t> stopEpoch = 0;
  std::atomic<bool> emergency = false;
  // Producer updates PTP independently of IPC. Render snapshots it once so
  // the members of a batch always see the same transport state.
  std::atomic<bool> synchronized = true;
  bool outputReady = true, allowStarts = true;
  std::atomic<Program *> nextProgram = nullptr;
  void discontinuity(uint64_t skipped) {
    state.generator = {};
    for (int i = 0; program && i < program->blocks.size(); ++i) {
      auto &v = state.voices[i];
      auto &b = program->blocks[i];
      if (!v.playing)
        continue;
      if (b.speech) {
        emit(Interrupted, v.id, i, v.track);
        if (v.changing)
          emit(Cancelled, v.nextId, i, v.next.track);
        v = {};
      } else if (skipped && !v.paused && !v.changing) {
        uint64_t offset = v.pos + skipped;
        if (b.single) {
          if (offset >= (v.pinned ? v.length : b.tracks[v.track].length)) {
            emit(Finished, v.id, i, v.track);
            v = {};
          } else
            v.pos = offset;
          continue;
        }
        uint64_t total = 0;
        for (auto &t : b.tracks)
          total += t.length;
        if (v.pinned && offset < v.length) {
          v.pos = offset;
          continue;
        }
        if (v.pinned) {
          offset -= v.length;
          if (v.track < 0) {
            if (b.tracks.empty()) {
              emit(Finished, v.id, i);
              v = {};
              continue;
            }
            v.track = 0;
          } else
            offset += b.tracks[v.track].length;
          v.pinned = nullptr;
        }
        if (b.loop)
          offset %= total;
        while (offset >= b.tracks[v.track].length) {
          offset -= b.tracks[v.track].length;
          if (++v.track == b.tracks.size()) {
            if (!b.loop) {
              emit(Finished, v.id, i, v.track - 1);
              v = {};
              break;
            }
            v.track = 0;
          }
        }
        if (v.playing)
          v.pos = offset;
      }
    }
    state.frame += skipped;
    if (skipped) resumeFrame = state.frame;
  }
  Program *program = nullptr;
  Snapshot state{};
  std::array<int, 256> hold{};
  std::array<Task, 1024> pending{};
  size_t used = 0;
  uint64_t resumeFrame = 0;
  void emit(EventType type, uint64_t id, int slot = -1, int track = -1) {
    Event e{state.frame, id, slot, track, type, ++state.seq};
    // Resolve IDs against the graph that owns the event, before any swap.
    if (program && slot >= 0 && slot < int(program->blocks.size())) {
      const auto &block = program->blocks[slot];
      e.playerId = block.playerId;
      if (track >= 0 && track < int(block.tracks.size()))
        e.trackId = block.tracks[track].id;
      else if (track < 0 && state.voices[slot].id == id &&
               state.voices[slot].pinned)
        e.trackId = state.voices[slot].detachedId;
    }
    events.push(e);
  }
  void configure(Program *p) {
    state.generator = {};
    auto old = state.voices;
    auto prev = state.levels;
    state.voices = {};
    auto oldHold = hold;
    hold = {};
    auto routes = std::array<audio::Route, 256>{};
    std::copy(engine.routes.begin(), engine.routes.end(), routes.begin());
    engine.routes.clear();
    std::array<int, 64> mapping;
    mapping.fill(-1);
    for (int i = 0; i < p->blocks.size(); i++) {
      auto &b = p->blocks[i];
      state.levels[i] = {b.gain, b.mute};
      if (program && p->mapping[i] >= 0) {
        int j = p->mapping[i];
        auto &a = program->blocks[j];
        {
          mapping[i] = j;
          state.voices[i] = old[j];
          auto &v = state.voices[i];
          if (v.changing)
            v.next.slot = i;
          int priorTrack = v.track;
          if (v.playing && !b.remap.empty()) {
            if (priorTrack >= 0) {
              v.track = b.remap[priorTrack];
              if (v.track < 0)
                v.detachedId = a.tracks[priorTrack].id;
            }
            if (v.changing && v.next.op != Stop && v.next.op != Pause) {
              int target = b.remap[v.next.track];
              if (target < 0 || v.next.position >= b.tracks[target].length) {
                emit(Cancelled, v.nextId, j, v.next.track);
                v.changing = false;
                v.preparing = 0;
                v.fade.set(1, b.in);
              } else
                v.next.track = target;
            }
          }
          if (v.playing && !v.pinned) {
            const auto &track = a.tracks[priorTrack];
            if (v.track < 0 || track.source.get() != b.tracks[v.track].source.get()) {
              v.pinned = track.source.get();
              v.length = track.length;
              v.gain = track.gain;
            }
          }
          if (a.gain == b.gain && a.mute == b.mute)
            state.levels[i] = prev[j];
        }
      }
      auto &l = state.levels[i];
      engine.buses[i].gain.set(l.mute ? 0 : l.gain, program ? 240 : 0);
    }
    for (auto &r : p->links) {
      audio::Route link{r.bus, r.out};
      link.gain.set(0, 0);
      if (program)
        for (int j = 0; j < program->links.size(); j++)
          if (routes[j].bus == mapping[r.bus] && routes[j].out == r.out) {
            link.gain = routes[j].gain;
            link.duck = routes[j].duck;
            hold[engine.routes.size()] = oldHold[j];
            break;
          }
      link.gain.set(r.mute ? 0 : r.gain, program ? 240 : 0);
      engine.routes.push_back(link);
    }
    for (int c = 0; c < Channels; c++) {
      auto l = p->outputs[c];
      if (program && program->outputs[c].gain == l.gain &&
          program->outputs[c].mute == l.mute) {
        l.gain = prev[64 + c].gain;
        l.mute = prev[64 + c].mute;
      }
      auto &o = engine.outputs[c];
      state.levels[c + 64] = l;
      o.gain.set(l.mute ? 0 : l.gain, program ? 240 : 0);
      o.ceiling = l.ceiling;
      o.bypass = l.bypass;
    }
    program = p;
    state.revision = p->revision;
  }
  void launch(Command cmd, uint64_t id) {
    int i = cmd.slot;
    auto &v = state.voices[i];
    auto &b = program->blocks[i];
    if (cmd.op == Stop) {
      v = {};
      return;
    }
    if (cmd.op == Pause) {
      v.paused = true;
      v.changing = false;
      return;
    }
    b.tracks[cmd.track].source->activate(cmd.position);
    // Replacements share the same duck attack, including its remaining wait.
    int delay = v.playing && !v.paused ? v.delay : b.wait;
    v = {};
    v.playing = true;
    v.track = cmd.track;
    v.pos = cmd.position;
    v.id = id;
    v.delay = delay;
    v.fade.set(0, 0);
    v.fade.set(1, b.in);
  }
  static bool needsTransport(Action op) {
    return op != Stop && op != Pause && op != Gain && op != Mute;
  }
  static bool validBatch(const Batch &batch, const Program *program,
                         const Snapshot &state, bool allowStarts) {
    if (!program || batch.count < 1 || batch.count > batch.commands.size())
      return false;
    uint64_t slots = 0;
    int voices = 0, music = 0;
    for (size_t i = 0; i < program->blocks.size(); ++i)
      if (state.voices[i].playing) {
        ++voices;
        if (!program->blocks[i].speech)
          ++music;
      }
    for (int i = 0; i < batch.count; ++i) {
      auto &cmd = batch.commands[i];
      if (!allowStarts && needsTransport(cmd.op))
        return false;
      if (cmd.slot < 0 || cmd.slot >= program->blocks.size() || cmd.track < 0)
        return false;
      auto mask = uint64_t(1) << cmd.slot;
      if (slots & mask)
        return false;
      slots |= mask;
      auto &b = program->blocks[cmd.slot];
      if (needsTransport(cmd.op) && cmd.op != Resume &&
          (cmd.track >= b.tracks.size() || cmd.position >= b.tracks[cmd.track].length))
        return false;
      if (!state.voices[cmd.slot].playing &&
          (cmd.op == Play || cmd.op == Random || cmd.op == Restart ||
           cmd.op == Shuffle || cmd.op == Seek)) {
        ++voices;
        if (!b.speech)
          ++music;
      }
    }
    return voices <= 32 && music <= 24;
  }
  void apply(const Task &t) {
    if (auto batch = std::get_if<Batch>(&t.payload)) {
      if (t.revision != state.revision ||
          !validBatch(*batch, program, state, allowStarts)) {
        emit(Rejected, t.id);
        return;
      }
      for (int i = 0; i < batch->count; ++i)
        apply({t.frame, t.revision, t.id, batch->commands[i]});
      return;
    }
    if (auto g = std::get_if<Generator>(&t.payload)) {
      if (g->frames && (!allowStarts || t.revision != state.revision)) {
        emit(Rejected, t.id);
        return;
      }
      state.generator = *g;
      ma_waveform_set_frequency(&wave, g->hz);
      emit(Applied, t.id);
      return;
    }
    auto cmd = std::get<Command>(t.payload);
    int i = cmd.slot;
    if (!program || t.revision != state.revision || i < 0 || i >= 64 + Channels ||
        (i >= program->blocks.size() && i < 64)) {
      emit(Rejected, t.id);
      return;
    }
    if (cmd.op == Gain || cmd.op == Mute) {
      auto &l = state.levels[i];
      if (cmd.op == Gain)
        l.gain = cmd.level;
      else
        l.mute = cmd.level;
      (i >= 64 ? engine.outputs[i - 64].gain : engine.buses[i].gain)
          .set(l.mute ? 0 : l.gain, 240);
      emit(Applied, t.id, i);
      return;
    }
    if (i >= 64) {
      emit(Rejected, t.id);
      return;
    }
    if (!allowStarts && needsTransport(cmd.op)) {
      emit(Rejected, t.id, i, cmd.track);
      return;
    }
    auto &v = state.voices[i];
    auto &b = program->blocks[i];
    if (cmd.op != Stop && cmd.op != Pause && cmd.op != Resume &&
        (cmd.track < 0 || cmd.track >= b.tracks.size() ||
         cmd.position >= b.tracks[cmd.track].length)) {
      emit(Rejected, t.id, i);
      return;
    }
    const bool targeted = cmd.targeted || (b.speech && !b.playerId);
    if (cmd.op == Play && targeted && v.playing && !v.paused && v.changing &&
        v.track == cmd.track && v.next.op == Play && v.next.track != v.track) {
      // A -> B -> A while fading A: keep the original position and playback ID.
      emit(Cancelled, v.nextId, i, v.next.track);
      v.changing = false;
      v.preparing = 0;
      v.fade.set(1, b.in);
      emit(Ignored, t.id, i, cmd.track);
      return;
    }
    bool pausing = v.changing && v.next.op == Pause;
    if ((cmd.op == Pause && (!v.playing || v.paused)) ||
        (cmd.op == Resume && !v.paused && !pausing) ||
        (cmd.op == Stop && !v.playing) ||
        ((cmd.op == Play || cmd.op == Random) && v.playing && !v.paused &&
         (!targeted || (!v.changing ? v.track == cmd.track :
                        v.next.op == Play && v.next.track == cmd.track)))) {
      emit(Ignored, t.id, i);
      return;
    }
    if (!v.playing) {
      int all = 0, music = 0;
      for (int j = 0; j < program->blocks.size(); ++j)
        if (state.voices[j].playing) {
          all++;
          music += !program->blocks[j].speech;
        }
      if (all >= 32 || (!b.speech && music >= 24)) {
        emit(Rejected, t.id, i);
        return;
      }
    }
    if (cmd.op == Resume && pausing) {
      emit(Cancelled, v.nextId, i, v.track);
      v.changing = false;
    }
    emit(Applied, t.id, i);
    if (cmd.op == Resume) {
      v.paused = false;
      // A zero attack on Play must not turn a pause reversal into a step.
      v.fade.set(1, b.in ? b.in : b.out);
      return;
    }
    if (v.playing && !v.paused) {
      if (v.changing)
        emit(Cancelled, v.nextId, i, v.next.op == Stop || v.next.op == Pause
                                            ? v.track : v.next.track);
      v.next = cmd;
      v.nextId = t.id;
      v.changing = true;
      v.preparing = 0;
      if (cmd.op != Stop && cmd.op != Pause &&
          b.tracks[cmd.track].source->prime(cmd.position) <= 0) {
        v.preparing = 1;
        v.fade.set(1, b.in);
      } else
        v.fade.set(0, b.out);
    } else {
      if (v.paused)
        emit(cmd.op == Stop ? Stopped : Interrupted, v.id, i, v.track);
      launch(cmd, t.id);
    }
  }
  std::array<int, 256> dynamicRoutes{};
  int dynamicCount = 0;
  void sample(int f, int n) {
    uint64_t triggers = 0;
    for (int i = 0; i < program->blocks.size(); i++) {
      auto &b = program->blocks[i];
      auto &v = state.voices[i];
      auto &x = engine.buses[i].data[f];
      x = 0;
      if (v.changing && v.preparing && !f) {
        int ready = b.tracks[v.next.track].source->prime(v.next.position);
        if (ready < 0 || (v.preparing += n) > 5 * 48000) {
          emit(Failed, v.nextId, i, v.next.track);
          v.changing = false;
          v.preparing = 0;
        } else if (ready) {
          v.preparing = 0;
          v.fade.set(0, b.out);
        }
      }
      if (v.changing && !v.preparing && (!v.fade.left || v.delay || v.missing)) {
        if (v.next.op != Pause)
          emit(v.next.op == Stop ? Stopped : Interrupted, v.id, i, v.track);
        launch(v.next, v.nextId);
      }
      if (!v.playing || v.paused)
        continue;
      if (b.speech)
        triggers |= uint64_t(1) << i;
      if (v.delay) {
        --v.delay;
        continue;
      }
      const Track *t = v.pinned ? nullptr : &b.tracks[v.track];
      auto source = v.pinned ? v.pinned : t->source.get();
      auto length = v.pinned ? v.length : t->length;
      if (!f && !v.changing && !b.single && length - v.pos <= 12000 &&
          !b.tracks.empty() && (v.track + 1 < b.tracks.size() || b.loop))
        b.tracks[(v.track + 1) % b.tracks.size()].source->prefetch();
      if (v.pos >= length) {
        if (!v.preparing) {
          emit(Finished, v.id, i, v.track);
          v = {};
        }
        continue;
      }
      if (!b.speech) {
        auto remaining = source->buffered(v.pos);
        if (remaining <= 480 && v.pos + remaining < length)
          v.supply.set(0, static_cast<int>(remaining));
        else if (remaining > 480 || v.pos + remaining >= length)
          v.supply.set(1, 480);
      }
      if (!source->read(v.pos, x)) {
        if (++v.missing >= 96000) {
          emit(Failed, v.id, i, v.track);
          v = {};
        }
        continue;
      }
      v.missing = 0;
      if (v.id && !v.started && !v.changing) {
        emit(Started, v.id, i, v.track);
        v.started = true;
      }
      x = audio::clean(x * (v.pinned ? v.gain : t->gain) * v.fade.next() *
                       v.supply.next());
      if (++v.pos == length) {
        if (v.changing) {
          v.fade.set(0, 0);
          if (v.next.op == Pause)
            v.pos = length - 1;
          continue;
        }
        if (!b.single && !b.tracks.empty() && (v.track + 1 < b.tracks.size() || b.loop)) {
          v.track = (v.track + 1) % b.tracks.size();
          b.tracks[v.track].source->activate(0);
          v.pinned = nullptr;
          v.pos = 0;
          if (b.playerId)
            v.started = false;
        } else {
          emit(Finished, v.id, i, v.track);
          v = {};
        }
      }
    }
    for (int k = 0; k < dynamicCount; ++k) {
      int j = dynamicRoutes[k];
      auto &r = program->links[j];
      auto &a = engine.routes[j];
      if (r.triggers & triggers) {
        a.duck.set(r.depth, r.attack);
        hold[j] = r.hold;
      } else if (hold[j])
        --hold[j];
      else
        a.duck.set(1, r.release);
      duck[j][f] = a.duck.next();
    }
  }
  std::atomic<Program *> transition = nullptr;
  void cancelStarts() {
    for (int i = 0; program && i < program->blocks.size(); ++i) {
      auto &v = state.voices[i];
      if (!v.playing || v.paused)
        continue;
      if (v.changing && needsTransport(v.next.op)) {
        emit(Cancelled, v.nextId, i, v.next.track);
        v.changing = false;
        v.preparing = 0;
        v.fade.set(1, program->blocks[i].in);
      }
      if (!v.started && program->blocks[i].speech) {
        emit(Cancelled, v.id, i, v.track);
        v = {};
      }
    }
  }
  void render(int n) {
    // A committed graph must survive command saturation and emergency stops.
    if (auto *p = transition.exchange(nullptr)) {
      if (p != program)
        configure(p);
      else {
        // Control withdrew a graph while the sink held the fade-out block.
        for (size_t j = 0; j < program->links.size(); ++j) {
          const auto &r = program->links[j];
          engine.routes[j].gain.set(r.mute ? 0 : r.gain, n);
        }
      }
    } else if (auto *p = nextProgram.exchange(nullptr)) {
      bool fade = false;
      for (auto &route : engine.routes) {
        bool keep = false;
        for (const auto &r : p->links)
          if (p->mapping[r.bus] == route.bus && r.out == route.out) {
            keep = true;
            break;
          }
        if (!keep) {
          route.gain.set(0, n);
          fade = true;
        }
      }
      if (fade)
        transition.store(p);
      else
        configure(p);
    }
    allowStarts = synchronized.load() && outputReady;
    if (!allowStarts)
      cancelStarts();
    Task task;
    // A producer may enqueue the new epoch while we process the old one.
    // Limit this pass to commands already published before sampling stopEpoch.
    auto queued = commands.size();
    auto epoch = stopEpoch.load();
    bool flush = emergency.exchange(false);
    if (flush || state.epoch != epoch) {
      state.epoch = epoch;
      for (size_t i = 0; i < used; i++)
        emit(Cancelled, pending[i].id);
      used = 0;
      state.voices = {};
      state.generator = {};
    }
    for (unsigned i = 0; i < queued && (flush || i < 64) && commands.pop(task); i++) {
      if (flush || task.epoch != epoch) {
        emit(Cancelled, task.id);
        continue;
      }
      if (used == pending.size()) {
        emit(Rejected, task.id);
        continue;
      }
      pending[used++] = task;
      std::push_heap(pending.begin(), pending.begin() + used, later);
    }
    // Do not touch a per-frame envelope for static routes. Preserve release
    // ramps inherited across a graph swap even after the trigger is removed.
    dynamicCount = 0;
    for (int j = 0; program && j < program->links.size(); ++j) {
      auto &r = engine.routes[j];
      r.dynamicDuck = program->links[j].triggers || hold[j] || r.duck.left ||
                      r.duck.value != 1 || r.duck.target != 1;
      if (r.dynamicDuck)
        dynamicRoutes[dynamicCount++] = j;
    }
    int ops = 0;
    for (auto &b : engine.buses)
      std::fill_n(b.data.data(), n, 0);
    for (int f = 0; f < n; f++, state.frame++) {
      while (used && pending[0].frame <= state.frame && ops < 64) {
        // Keep a large group intact for the next block if this one is busy.
        auto group = std::get_if<Batch>(&pending[0].payload);
        if (ops && group && ops + group->count > 32) {
          ops = 64;
          break;
        }
        std::pop_heap(pending.begin(), pending.begin() + used, later);
        auto &t = pending[--used];
        auto batch = std::get_if<Batch>(&t.payload);
        ops += batch ? batch->count : 1;
        if (t.frame && t.frame < resumeFrame)
          events.push({state.frame, t.id, -1, -1, Cancelled, ++state.seq, true});
        // One large atomic group may consume the entire block budget.
        else if (ops > 32 && !(batch && ops == batch->count))
          emit(Rejected, t.id);
        else
          apply(t);
      }
      if (program) {
        sample(f, n);
        for (int i = 0; i < program->blocks.size(); ++i)
          engine.buses[i].data[f] *= engine.buses[i].gain.next();
        for (int i = 0; i < Channels; ++i)
          outGain[i][f] = engine.outputs[i].gain.next();
      }
    }
    bool test = state.generator.frames > 0;
    if (test)
      generate(n);
    engine.mix(n, duck.data(), program ? outGain.data() : nullptr);
    if (program)
      for (int j = 0; j < program->links.size(); ++j)
        state.routeLevel[j] = engine.routes[j].duck.value;
    if (test)
      engine.routes.pop_back();
    for (int j = 0; j < Channels; j++) {
      auto &o = engine.outputs[j];
      state.pre[j] = o.pre;
      state.post[j] = o.post;
      state.guards[j] = o.guard;
      state.reduction[j] = o.reduction;
      state.preLimiterPeak[j] = o.preLimiterPeak;
    }
    for (int j = 0; j < 64; j++)
      state.buses[j] = engine.buses[j].meter;
    images.push(state);
  }
  std::vector<std::array<float, audio::Max>> duck{257}, outGain{Channels};
  static bool later(const Task &a, const Task &b) {
    return a.frame == b.frame ? a.id > b.id : a.frame > b.frame;
  }
};
// Only this profile is exposed by the IPC server and the AES67 sink.
using Runtime = RuntimeFor<8>;
using Program = Runtime::Program;
using Snapshot = Runtime::Snapshot;
} // namespace player
