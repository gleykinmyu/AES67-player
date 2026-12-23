#include "audio.hpp"
#include "sink.hpp"
#include <cassert>
#include <fstream>
int main() {
  audio::Engine e(16, 8);
  for (int b = 0; b < 16; b++)
    for (int c = 0; c < 8; c++)
      e.routes.push_back({b, c});
  std::ofstream f("capture.raw", std::ios::binary);
  for (int k = 0; k < 100; k++) {
    for (auto &b : e.buses)
      b.data.fill(k < 2 ? 0 : .125f);
    if (k == 30)
      e.routes[0].gain.set(0, 48);
    e.mix(240);
    assert(e.outputs[7].pre.peak == (k < 2 ? 0 : 2));
    f.write((char *)e.pcm.data(), 240 * 24);
  }
  e.buses[0].data.fill(NAN);
  e.mix(240);
  assert(std::isfinite(e.outputs[1].post.peak));
#ifdef __linux__
  // A failed write must invalidate the capture even when the FIFO isn't full.
  audio::Sink full("file:/dev/full", 240);
  for (int n = 0; !full.drops && n < 100; ++n) {
    full.send(e.pcm.data());
    std::this_thread::sleep_for(std::chrono::milliseconds(2));
  }
  assert(full.drops && !full.send(e.pcm.data()));
#endif
}
