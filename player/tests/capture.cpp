#include "audio.hpp"
#include "sink.hpp"
#include <cassert>
#include <fstream>
static void transferErrors() {
  audio::SinkStats stats;
  uint8_t pcm[240 * 24]{};
  auto send = [&](std::initializer_list<int> writes, int waited, int recovered,
                  bool silence = false) {
    int offset = 0;
    auto result = writes.begin();
    bool ok = stats.transfer(
        pcm, 240, silence,
        [&](const uint8_t *data, int n) {
          assert(result != writes.end());
          assert(data == pcm + offset * 24 && n == 240 - offset);
          int k = *result++;
          offset += std::max(0, k);
          return k;
        },
        [&] { return waited; },
        [&](int err) {
          assert(err == -EPIPE || err == -EIO);
          return recovered;
        });
    assert(result == writes.end());
    return ok;
  };
  assert(!send({96, -EAGAIN}, 0, 0));
  assert(stats.waitTimeouts == 1 && stats.lostFrames == 144 &&
         stats.writtenFrames == 96 && !stats.xruns);
  assert(send({96, -EAGAIN, 144}, -EPIPE, 0, true));
  assert(stats.waitErrors == 1 && stats.recoveries == 1 && stats.xruns == 1);
  assert(stats.writtenFrames == 336 && stats.lostFrames == 144 &&
         stats.forcedSilenceFrames == 240);
  assert(!send({96, 0}, 0, 0));
  assert(stats.writeErrors == 1 && stats.lostFrames == 288);
  assert(!send({96, -EIO}, 0, -EIO));
  assert(stats.recoveryFailures == 1 && stats.xruns == 1 &&
         stats.writeErrors == 2 && stats.lostFrames == 432);
  assert(send({96, -EAGAIN, 72, -EPIPE, 72}, 1, 0));
  assert(stats.xruns == 2 && stats.recoveries == 2 && stats.writeErrors == 3);
  assert(stats.writtenFrames + stats.lostFrames == 5 * 240);
  assert(!send({96, -EAGAIN, -EPIPE}, -EPIPE, 0, true));
  assert(stats.lostFrames == 576 && stats.forcedSilenceFrames == 336);
}

int main() {
  transferErrors();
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
