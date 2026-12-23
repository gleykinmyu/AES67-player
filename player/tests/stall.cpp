#include "runtime.hpp"
#include <cassert>
#include <chrono>
#include <future>
using namespace player;
using namespace std::chrono_literals;
int main() {
  std::promise<void> release, finished;
  auto gate = release.get_future().share();
  auto exit = finished.get_future();
  auto stalled = [gate, &finished](const SampleSink &send) {
    std::vector<float> samples(24000, .25f);
    send(samples.data(), samples.size());
    gate.wait();
    finished.set_value();
  };
  {
    Program p;
    p.revision = 1;
    auto stream = std::make_shared<Stream>(stalled, 2s);
    auto backup = std::make_shared<Source>();
    backup->samples.resize(96000, .125f);
    Block b;
    b.in = 0;
    b.tracks = {{1, stream, 96000}};
    p.blocks.push_back(b);
    b.tracks = {{1, backup, 96000}};
    p.blocks.push_back(b);
    p.links = {{0, 0}, {1, 1}};
    auto rt = std::make_unique<Runtime>();
    rt->configure(&p);
    assert(rt->commands.push({0, 1, 1, Command{0, Play}}));
    assert(rt->commands.push({0, 1, 2, Command{1, Play}}));
    for (int i = 0; i < 100; i++)
      rt->render(240);
    const auto &x = rt->engine.buses[0].data;
    assert(x[0] > .12f && x[239] == 0);
    rt->render(240);
    assert(rt->state.voices[0].pos == 24000 &&
           rt->state.voices[0].missing == 240);
    assert(rt->state.voices[1].pos == 24240 &&
           rt->engine.buses[1].meter.peak == .125f);
    rt->emergency = true;
    rt->render(240);
    assert(!rt->state.voices[0].playing);
  }
  release.set_value();
  assert(exit.wait_for(2s) == std::future_status::ready);
  std::promise<void> ready;
  auto blocked = ready.get_future().share();
  bool timedOut = false;
  try {
    Stream s([blocked](const SampleSink &) { blocked.wait(); }, 100ms);
  } catch (const std::runtime_error &e) {
    timedOut = std::string(e.what()) == "READ_TIMEOUT";
  }
  ready.set_value();
  assert(timedOut);
  auto idle = [] {
    auto deadline = std::chrono::steady_clock::now() + 2s;
    while (Stream::count()) {
      assert(std::chrono::steady_clock::now() < deadline);
      std::this_thread::sleep_for(2ms);
    }
  };
  idle();
  // Saturate the pool with unresponsive readers after their prefixes.
  // Cancellation must not free a slot until its worker actually returns.
  std::promise<void> unplugged;
  auto unplug = unplugged.get_future().share();
  auto freeze = [unplug](const SampleSink &send) {
    std::vector<float> prefix(24000, .125f);
    send(prefix.data(), prefix.size());
    unplug.wait();
  };
  std::vector<std::unique_ptr<Stream>> hung;
  for (int n = 0; n < 64; ++n)
    hung.push_back(std::make_unique<Stream>(freeze, 2s));
  assert(Stream::count() == 64);
  bool refused = false;
  try {
    Stream extra(freeze, 2s);
  } catch (const std::runtime_error &error) {
    refused = std::string(error.what()) == "STREAM_LIMIT";
  }
  assert(refused && Stream::count() == 64);
  Program p;
  p.revision = 1;
  Block voice;
  voice.in = 0;
  voice.speech = true;
  auto cached = std::make_shared<Source>();
  cached->samples.resize(4800, .125f);
  voice.tracks = {{1, cached, cached->samples.size()}};
  p.blocks.push_back(voice);
  p.links = {{0, 0}};
  auto rt = std::make_unique<Runtime>();
  rt->configure(&p);
  assert(rt->commands.push({0, 1, 1, Command{0, Play}}));
  rt->render(240);
  rt->render(240);
  assert(rt->state.post[0].peak == .125f);
  ++rt->stopEpoch;
  rt->render(240);
  rt->render(240);
  assert(rt->state.epoch == 1 && !rt->state.post[0].peak);
  hung.clear();
  assert(Stream::count() == 64);
  unplugged.set_value();
  idle();
  Stream recovered(freeze, 2s);
  assert(recovered.samples.size() == 24000);
}
