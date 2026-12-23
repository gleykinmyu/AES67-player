#include "runtime.hpp"
#include <cassert>
#include <numbers>

using namespace player;

int main() {
  constexpr int channels = 13;
  using Profile = RuntimeFor<channels>;
  auto rt = std::make_unique<Profile>();
  Profile::Program p;
  p.revision = 1;
  for (int hz : {400, 1000}) {
    auto source = std::make_shared<Source>();
    for (int i = 0; i < 240; ++i)
      source->samples.push_back(
          .125 * std::sin(2 * std::numbers::pi * hz * i / 48000));
    Block b;
    b.in = 0;
    b.loop = true;
    b.tracks = {{1, source, 240}};
    p.blocks.push_back(b);
  }
  p.links = {{0, 0}, {0, 12}, {1, 12}, {1, 8}, {1, 9}};
  p.links[1].gain = .5f;
  p.links[4].mute = true;
  p.outputs[12].gain = .5f;
  rt->configure(&p);
  for (int i = 0; i < 2; ++i)
    assert(rt->commands.push({0, 1, uint64_t(i + 1), Command{i, Play}}));
  auto check = [&](bool muted) {
    for (int i = 0; i < 240; ++i) {
      float a = p.blocks[0].tracks[0].source->samples[i];
      float b = p.blocks[1].tracks[0].source->samples[i];
      for (int c = 0; c < channels; ++c) {
        auto ptr = rt->engine.pcm.data() + 3 * (i * channels + c);
        int x = ptr[0] | (ptr[1] << 8) | (ptr[2] << 16);
        if (x & 0x800000)
          x -= 0x1000000;
        float expected = c == 0              ? a
                         : c == 8            ? b
                         : c == 12 && !muted ? .5f * (.5f * a + b)
                                             : 0;
        assert(std::abs(x / 8388607.f - expected) < 1e-6f);
        if (expected == 0)
          assert(x == 0);
      }
    }
  };
  rt->render(240);
  rt->render(240);
  check(false);
  assert(rt->commands.push({0, 1, 3, Command{64 + 12, Mute}}));
  for (int i = 0; i < 3; ++i)
    rt->render(240);
  check(true);
  assert(rt->state.post[12].peak == 0 && rt->state.pre[12].peak > .1f);
}
