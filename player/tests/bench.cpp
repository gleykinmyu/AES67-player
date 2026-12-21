#include "sink.hpp"
#include <cassert>
#include <cstdlib>
#include <iostream>
static thread_local bool rendering = false;
void *operator new(std::size_t n) {
  if (rendering)
    std::abort();
  if (auto p = std::malloc(n))
    return p;
  throw std::bad_alloc();
}
void operator delete(void *p) noexcept {
  if (rendering)
    std::abort();
  std::free(p);
}
int main(int argc, char **argv) {
  using namespace audio;
  using namespace std::chrono;
  int ms = argc > 1 ? std::stoi(argv[1]) : 5,
      seconds = argc > 2 ? std::stoi(argv[2]) : 1;
  Engine e(16, 8);
  Sink sink(argc > 3 ? argv[3] : "null", 48 * ms);
  for (int b = 0; b < 16; b++)
    for (int c = 0; c < 8; c++)
      e.routes.push_back({b, c});
  std::vector<int> wake, render;
  int count = seconds * 1000 / ms;
  wake.reserve(count);
  render.reserve(count);
  auto t = Clock::now();
  int over = 0;
  for (int k = 0; k < count; k++) {
    if (!sink.live)
      std::this_thread::sleep_until(t);
    auto start = Clock::now();
    rendering = true;
    for (auto &b : e.buses)
      std::fill_n(b.data.data(), 48 * ms, .125f);
    e.mix(48 * ms);
    rendering = false;
    auto end = Clock::now();
    assert(sink.send(e.pcm.data()));
    wake.push_back(duration_cast<microseconds>(start - t).count());
    render.push_back(duration_cast<microseconds>(end - start).count());
    over += end - start > milliseconds(ms);
    t += milliseconds(ms);
  }
  std::cout << ms << "ms blocks=" << count << " render_over=" << over
            << " xruns=" << sink.xruns;
  for (auto v : {&wake, &render}) {
    std::sort(v->begin(), v->end());
    std::cout << (v == &wake ? " wake" : " render")
              << "_us p99=" << (*v)[count * 99 / 100] << " max=" << v->back();
  }
  std::cout << std::endl;
}
