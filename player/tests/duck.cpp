#include "runtime.hpp"
#include <cassert>
using namespace player;
int main() {
  auto data = std::make_shared<Source>();
  data->samples.resize(4800, .1f);
  auto rt = std::make_unique<Runtime>();
  Program p;
  p.revision = 1;
  for (int i = 0; i < 3; i++) {
    Block b;
    b.id = std::to_string(i);
    b.in = 0;
    b.out = 0;
    b.speech = i > 0;
    b.tracks = {{1, data, 4800}};
    p.blocks.push_back(b);
  }
  p.links = {{0, 0, 6, .1f, 1, false, 24, 48, 96},
             {0, 1, 2, 0, 1, false, 24, 10, 12},
             {0, 2}};
  rt->configure(&p);
  uint64_t id = 0;
  auto post = [&](int slot, Action op) {
    assert(rt->commands.push({0, 1, ++id, Command{slot, op}}));
  };
  auto &r = rt->engine.routes;
  post(0, Play);
  post(1, Play);
  rt->render(24);
  assert(r[0].duck.value == .1f && r[1].duck.value == 0 &&
         r[2].duck.value == 1);
  post(2, Play);
  post(1, Stop);
  rt->render(144);
  assert(r[0].duck.value == .1f && r[1].duck.value == 1);
  post(2, Stop);
  rt->render(48);
  assert(r[0].duck.value == .1f);
  rt->render(95);
  assert(r[0].duck.value < 1);
  rt->render(1);
  assert(r[0].duck.value == 1 && rt->state.voices[0].pos == 312);
}
