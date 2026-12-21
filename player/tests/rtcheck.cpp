#include "runtime.hpp"
#include <cassert>
#include <cstdlib>
#include <iostream>
thread_local bool inRender = false;
void *operator new(size_t size) {
  if (inRender)
    std::abort();
  if (void *p = std::malloc(size))
    return p;
  throw std::bad_alloc();
}
void operator delete(void *p) noexcept {
  if (inRender)
    std::abort();
  std::free(p);
}
void operator delete(void *p, size_t) noexcept { ::operator delete(p); }
#ifdef CHECK_LOCKS
#include <pthread.h>
extern "C" {
int __real_pthread_mutex_lock(pthread_mutex_t *);
int __wrap_pthread_mutex_lock(pthread_mutex_t *p) {
  if (inRender)
    std::abort();
  return __real_pthread_mutex_lock(p);
}
void *__real_malloc(size_t);
void *__wrap_malloc(size_t n) {
  if (inRender)
    std::abort();
  return __real_malloc(n);
}
void __real_free(void *);
void __wrap_free(void *p) {
  if (inRender)
    std::abort();
  __real_free(p);
}
}
#endif
int main() {
  using namespace player;
  auto rt = std::make_unique<Runtime>();
  auto source = std::make_shared<Source>();
  source->samples.resize(4800, .0625f);
  Program p;
  p.revision = 1;
  for (int i = 0; i < 33; ++i) {
    Block b;
    b.id = std::to_string(i);
    b.loop = true;
    b.speech = i >= 25;
    b.in = 0;
    b.tracks.push_back({1, source, 4800});
    p.blocks.push_back(b);
    if (i < 32)
      for (int ch = 0; ch < 8; ch++)
        p.links.push_back({i, ch});
  }
  auto render = [&] {
    inRender = true;
    rt->render(240);
    inRender = false;
  };
  assert(rt->commands.push({0, 0, 1, Swap{&p}}));
  render();
  for (int i = 0; i < 33; i++) {
    assert(rt->commands.push({0, 1, uint64_t(2 + i), Command{i, Play}}));
    if (i == 24)
      render();
  }
  render();
  assert(!rt->state.voices[24].playing && rt->state.voices[32].playing);
  assert(rt->state.voices[0].pos == 480);
  assert(rt->commands.push({0, 1, 40, Generator{0, 2, 880, 4800, .01f}}));
  for (int i = 0; i < 1500; i++)
    render();
  assert(rt->state.voices[0].pos == 480);
  rt->emergency = true;
  render();
  render();
  for (auto &out : rt->state.post)
    assert(!out.peak);
  std::cout << "PASS render, reserve, wrap, StopAll\n";
}
