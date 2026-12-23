#include "runtime.hpp"
#include "sink.hpp"
#include <cassert>
#include <iostream>
using namespace player;
static void localDrift() {
  using namespace std::chrono;
  for (int seconds : {60, 86400})
    for (int ppm : {-50, -10, 0, 10, 50}) {
      auto rt = std::make_unique<Runtime>();
      Program p;
      auto music = std::make_shared<Source>();
      music->samples.resize(4800);
      music->samples[2880] = .25f;
      Block block;
      block.tracks.push_back({1, music, 4800});
      block.loop = true;
      block.in = 0;
      p.blocks.push_back(block);
      block.speech = true;
      p.blocks.push_back(block);
      p.links.push_back({0, 0});
      p.outputs[0].bypass = true;
      rt->configure(&p);
      const uint64_t initial = uint64_t(seconds) * 48000;
      rt->state.frame = initial;
      audio::OutputClock clock{};
      // Advance directly to the last good transfer, with 40 ms queued.
      auto good = audio::Clock::time_point{} +
                  microseconds(int64_t(seconds) * (1000000 + ppm));
      assert(!clock.advance(good, 1920, 240, false));
      assert(rt->commands.push({initial, 0, 1, Command{0, Play}}));
      assert(rt->commands.push({initial, 0, 2, Command{1, Play}}));
      rt->render(240);
      // 96 accepted, 144 lost. During 100 ms the old queue drains too.
      auto gap = clock.advance(good + 100ms, 0, 240, true);
      assert(gap == 4800 - 1920 - 96 - 144);
      rt->discontinuity(gap);
      assert(rt->state.frame == initial + 2880);
      assert(rt->state.voices[0].pos == 2880 && !rt->state.voices[1].playing);
      rt->render(241);
      assert(rt->engine.outputs[0].wet[240] == .25f);
      assert(!clock.advance(good + 105ms, 0, 240, true));
      assert(!clock.advance(good + 110ms, 240, 240, false));
      // Recovery accepted the 144-frame suffix after a second stall.
      assert(clock.advance(good + 210ms, 144, 240, true) == 4800 - 240 - 96);
    }
}
static void groupCommands() {
  auto rt = std::make_unique<Runtime>();
  auto source = std::make_shared<Source>();
  source->samples.resize(4800, .125f);
  Program p;
  p.revision = 8;
  for (int i = 0; i < 64; ++i) {
    Block block;
    block.playerId = i + 1;
    block.speech = i >= 24;
    block.out = 5;
    block.tracks.push_back({1, source, 4800});
    p.blocks.push_back(block);
  }
  rt->configure(&p);
  uint64_t id = 0;
  auto apply = [&](const Batch &batch, int revision = 8) {
    assert(rt->commands.push({0, uint64_t(revision), ++id, batch}));
    rt->render(10);
  };
  for (int count : {16, 17, 32, 64}) {
    Batch batch;
    assert(batch.commands.size() >= count);
    batch.count = count;
    for (int i = 0; i < count; ++i)
      batch.commands[i] = {i, Play};
    apply(batch);
    for (int i = 0; i < 64; ++i)
      assert(rt->state.voices[i].playing == (count <= 32 && i < count));
    if (count == 64) {
      assert(rt->commands.push({0, 8, ++id, Command{63, Play}}));
      rt->render(10);
    }
    for (int i = 0; i < count; ++i)
      batch.commands[i] = {i, Mute};
    apply(batch, 7);
    auto valid = batch;
    batch.commands[count - 1].slot = 0;
    apply(batch);
    for (int i = 0; i < 64; ++i)
      assert(!rt->state.levels[i].mute);
    if (count == 64)
      assert(rt->commands.push({0, 8, ++id, Command{64, Mute}}));
    apply(valid);
    if (count == 64) {
      assert(rt->state.levels[64].mute && !rt->state.levels[63].mute);
      rt->render(10);
    }
    for (int i = 0; i < 64; ++i)
      assert(rt->state.levels[i].mute == (i < count));
    for (int i = 0; i < count; ++i)
      valid.commands[i].level = 0;
    apply(valid);
    for (int i = 0; i < count; ++i)
      valid.commands[i] = {i, Stop};
    apply(valid);
    for (auto &voice : rt->state.voices)
      assert(!voice.playing);
  }
}
int main() {
  localDrift();
  groupCommands();
  auto source = std::make_shared<Source>();
  source->samples.resize(4800, .125f);
  Program p;
  p.revision = 8;
  Block b;
  b.id = "music";
  b.in = 0;
  b.out = 5;
  b.loop = true;
  b.tracks = {{1, source, 4800}, {2, source, 4800}};
  p.blocks.push_back(b);
  b.id = "speech";
  b.speech = true;
  b.wait = 20;
  p.blocks.push_back(b);
  p.links = {{0, 0, 2, .1f, 1, false, 20, 10, 30}, {0, 1}, {1, 0}};
  auto ptr = std::make_unique<Runtime>();
  auto &r = *ptr;
  r.configure(&p);
  int id = 0;
  auto run = [&](Command cmd, int n = 10, int delay = 0) {
    assert(r.commands.push({r.state.frame + delay, 8, uint64_t(++id), cmd}));
    r.render(n);
  };
  run({1, Play}, 10, 24000);
  run({1, Play}, 10, 97000);
  r.discontinuity(96000);
  r.render(10);
  assert(!r.state.voices[1].playing && r.used == 1);
  Event cancelled{};
  assert(r.events.pop(cancelled) && cancelled.type == Cancelled && cancelled.id == 1);
  r.render(240);
  r.emergency = true;
  r.render(10);
  run({0, Play}, 10, 4);
  assert(r.state.voices[0].pos == 6);
  run({1, Play}, 20);
  assert(r.engine.routes[0].duck.value == .1f &&
         r.engine.routes[1].duck.value == 1);
  assert(r.state.voices[1].pos == 0);
  run({1, Play});
  assert(r.state.voices[1].pos == 10);
  for (int k = 0; k < 1000; k++) {
    int t = (k + 1) % 2;
    run({1, Play, t});
    auto &v = r.state.voices[1];
    assert(v.track == t && v.pos == 5 && r.engine.routes[0].duck.value == .1f);
    Event e;
    while (r.events.pop(e)) {
    }
  }
  run({1, Stop}, 100);
  assert(r.engine.routes[0].duck.value == 1);
  run({1, Play}, 60);
  auto musicPosition = r.state.voices[0].pos;
  auto musicTrack = r.state.voices[0].track;
  r.state.generator.frames = 48000;
  r.discontinuity(9607);
  assert(!r.state.generator.frames && !r.state.voices[1].playing);
  assert(r.state.voices[0].pos == (musicPosition + 7) % 4800);
  assert(r.state.voices[0].track ==
         (musicTrack + (musicPosition + 7) / 4800) % 2);
  Event evt;
  bool interrupted = false;
  while (r.events.pop(evt))
    interrupted |= evt.type == Interrupted && evt.id == id;
  assert(interrupted);
  r.render(100);
  assert(r.engine.routes[0].duck.value == 1);
  for (auto op : {Play, Random, Pause, Resume, Stop, Restart, Shuffle})
    for (int from = 0; from < 3; from++) {
      auto &v = r.state.voices[0];
      v = {};
      v.playing = from != 0;
      v.paused = from == 1;
      v.pos = 123;
      run({0, op, 0, uint64_t(op == Random || op == Shuffle ? 300 : 0)});
      if (op == Stop || (!from && (op == Resume || op == Pause)))
        assert(!v.playing);
      else if (op == Pause)
        assert(v.paused);
      else {
        assert(v.playing && !v.paused);
        if (op == Resume && from == 1)
          assert(v.pos == 133);
        if (op == Play && from == 1)
          assert(v.pos == 10);
        if (op == Random && from != 2)
          assert(v.pos == 310);
      }
    }
  run({0, Seek, 0, 4799}, 7);
  assert(r.state.voices[0].track == 1 && r.state.voices[0].pos == 1);
  assert(r.commands.push({0, 7, 99, Command{0, Stop}}));
  r.render(10);
  assert(r.state.voices[0].playing);
  for (int i = 0; i < 1024; i++)
    assert(r.commands.push({999999, 8, 1, Command{1, Play}}));
  assert(!r.commands.push({}));
  r.emergency = true;
  r.render(240);
  assert(!r.used && !r.state.voices[0].playing && !r.commands.size());
  for (int kind = 0; kind < 3; kind++) {
    assert(r.commands.push({0, 8, 123, Generator{4, kind, 450, 4800, .03f}}));
    for (int i = 0; i < 20; ++i)
      r.render(240);
    assert(!r.state.generator.frames && r.state.post[4].peak > 0 &&
           r.state.post[0].peak == 0);
    r.render(240);
    r.render(240);
    assert(!r.state.post[4].peak);
  }
  Batch batch;
  batch.count = 2;
  batch.commands[0] = {0, Play};
  batch.commands[1] = {1, Play};
  p.blocks[1].wait = 0;
  assert(r.commands.push({r.state.frame + 13, 8, 1100, batch}));
  r.render(240);
  assert(r.state.voices[0].pos == 227 && r.state.voices[1].pos == 227);
  batch.commands[0] = {0, Stop};
  batch.commands[1] = {42, Play};
  assert(r.commands.push({0, 8, 1101, batch}));
  r.render(240);
  assert(r.state.voices[0].playing);
  Program changed = p;
  changed.mapping[0] = 0;
  changed.mapping[1] = 1;
  changed.revision++;
  changed.links.erase(changed.links.begin() + 1);
  r.nextProgram = &changed;
  r.render(240);
  assert(r.state.revision == 8);
  auto &sum = r.engine.outputs[1].sum;
  assert(sum[0] > .12f && sum[120] > .06f && sum[120] < .064f && sum[239] == 0);
  r.render(240);
  assert(r.state.revision == 9 && r.state.voices[0].pos == 947);
  std::cout << "PASS commands, timing, duck, replacement, overflow\n";
}
