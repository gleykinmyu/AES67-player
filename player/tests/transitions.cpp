#include "runtime.hpp"
#include <cassert>

using namespace player;

struct WaitingSource : Source {
  int prime(uint64_t) override { return 0; }
};

struct Fixture {
  std::unique_ptr<Runtime> rt = std::make_unique<Runtime>();
  Program graph;
  uint64_t id = 0;
  Fixture() {
    graph.revision = 1;
    Block b;
    b.playerId = 31;
    b.single = b.speech = true;
    b.in = 0;
    b.out = 48;
    b.wait = 96;
    auto a = std::make_shared<Source>(), z = std::make_shared<Source>();
    a->samples.resize(480, .125f);
    z->samples.resize(480, -.125f);
    b.tracks = {{11, a, 480},
                {22, z, 480},
                {33, std::make_shared<WaitingSource>(), 480}};
    graph.blocks.push_back(b);
    graph.links.push_back({0, 0});
    rt->configure(&graph);
  }
  void run(Action op, int track, int n) {
    assert(rt->commands.push(
        {rt->state.frame, 1, ++id, Command{0, op, track, 0, 1, true}}));
    rt->render(n);
  }
  bool event(EventType type, uint64_t command, int track) {
    Event e;
    while (rt->events.pop(e))
      if (e.type == type && e.id == command && e.trackId == track &&
          e.playerId == 31)
        return true;
    return false;
  }
};

static void pauseResume(int gap, int fadeIn, bool reverse) {
  Fixture f;
  auto &b = f.graph.blocks[0];
  b.wait = 0;
  b.in = fadeIn;
  b.out = 480;
  b.speech = false;
  b.tracks[0].source->samples.resize(5000, .125f);
  b.tracks[0].length = 5000;
  f.graph.outputs[0].bypass = true;
  f.rt->configure(&f.graph);
  f.run(Play, 0, 800);
  if (reverse)
    f.run(Pause, 0, 800);
  auto begin = f.rt->state.frame;
  auto pos = f.rt->state.voices[0].pos;
  assert(f.rt->commands.push({begin, 1, 4, Command{0, reverse ? Resume : Pause}}));
  assert(f.rt->commands.push({begin + gap, 1, 5, Command{0, reverse ? Pause : Resume}}));
  f.rt->render(1300);
  auto &v = f.rt->state.voices[0];
  assert(v.playing && v.paused == reverse && !v.changing && v.id == 1);
  assert(v.pos == pos + (reverse ? gap + 480 : 1300 - std::max(0, gap - 480)));
  assert(f.event(Applied, 5, 0));
  // S24_3LE after the bypass delay. No step larger than one ramp sample.
  int last = reverse ? 0 : 1048576;
  for (int i = 0; i < 1300; ++i) {
    auto *p = f.rt->engine.pcm.data() + i * 24;
    int sample = p[0] | p[1] << 8 | p[2] << 16;
    assert(std::abs(sample - last) <= 2186);
    last = sample;
  }
  assert(last == (reverse ? 0 : 1048576));
}

int main() {
  {
    // A fresh command may arrive after StopAll but before the next render.
    Fixture f;
    assert(f.rt->commands.push({0, 1, 1, Command{0, Play}, 0}));
    ++f.rt->stopEpoch;
    assert(f.rt->commands.push({0, 1, 2, Command{0, Play}, 1}));
    f.rt->render(240);
    assert(f.rt->state.voices[0].id == 2 && f.event(Started, 2, 11));
  }
  for (int gap : {0, 1, 239, 479, 480, 481})
    for (int fadeIn : {0, 480})
      for (bool reverse : {false, true})
        pauseResume(gap, fadeIn, reverse);
  {
    // Scheduled speech that comes due without PTP cannot start after relock.
    Fixture f;
    f.run(Play, 0, 120);
    assert(f.rt->commands.push({240, 1, 2, Command{0, Restart, 1}}));
    f.rt->synchronized = false;
    f.rt->render(240);
    assert(f.event(Rejected, 2, 22));
    f.rt->synchronized = true;
    f.rt->render(48);
    assert(f.rt->state.voices[0].id == 1 && f.rt->state.voices[0].pos == 312);
  }
  {
    Fixture f;
    f.run(Play, 0, 32);
    f.rt->synchronized = false;
    f.rt->render(64);
    f.rt->synchronized = true;
    f.rt->render(240);
    assert(f.event(Cancelled, 1, 11));
    assert(!f.rt->state.voices[0].playing && !f.rt->engine.outputs[0].pre.peak);
  }
  {
    // Reject a mixed batch atomically while still allowing an individual stop.
    Fixture f;
    f.graph.blocks.push_back(f.graph.blocks[0]);
    f.run(Play, 0, 120);
    Batch batch;
    batch.count = 2;
    batch.commands[0] = {0, Stop};
    batch.commands[1] = {1, Play};
    assert(f.rt->commands.push({0, 1, 20, batch}));
    f.rt->synchronized = false;
    f.rt->render(100);
    assert(f.rt->state.voices[0].playing && !f.rt->state.voices[1].playing);
    f.run(Stop, 0, 64);
    assert(!f.rt->state.voices[0].playing);
  }
  {
    // Replacing speech during the duck attack must not skip the remaining wait.
    Fixture f;
    f.run(Play, 0, 32);
    f.run(Play, 1, 64);
    assert(!f.rt->engine.outputs[0].pre.peak);
    f.rt->render(240);
    assert(f.rt->engine.outputs[0].sum[0] == -.125f);
    assert(f.event(Started, 2, 22));
  }
  {
    Fixture f;
    f.run(Play, 1, 144);
    f.run(Pause, 0, 60);
    f.run(Stop, 0, 1);
    assert(f.event(Stopped, 1, 22));
  }
  {
    // Deleting a target during pre-roll must not suppress natural completion.
    Fixture f;
    f.run(Play, 0, 120);
    f.run(Play, 2, 480);
    auto replacement = f.graph;
    replacement.revision++;
    replacement.blocks[0].remap = {0, 1, -1};
    replacement.blocks[0].tracks.pop_back();
    f.rt->nextProgram = &replacement;
    f.rt->render(512);
    assert(f.event(Cancelled, 2, 33));
    assert(f.event(Finished, 1, 11));
  }
  {
    // Once a voice has been removed from the playlist it still owns its ID.
    Fixture f;
    f.run(Play, 1, 160);
    auto replacement = f.graph;
    replacement.revision++;
    replacement.blocks[0].remap = {0, -1, 1};
    replacement.blocks[0].tracks.erase(replacement.blocks[0].tracks.begin() +
                                       1);
    f.rt->nextProgram = &replacement;
    f.rt->render(512);
    assert(f.event(Finished, 1, 22));
  }
  {
    // Repeated commands must not let a transient target reach the output.
    Fixture f;
    f.run(Play, 0, 144);
    f.run(Play, 1, 12);
    f.run(Play, 0, 64);
    assert(f.rt->state.voices[0].id == 1);
    assert(f.rt->state.voices[0].pos == 124);
    assert(f.event(Cancelled, 2, 22));
  }
}
