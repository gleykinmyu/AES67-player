#include "render_prefault.hpp"
#include "render_probe.hpp"
#include <cassert>
#include <thread>

int main() {
  using namespace player;
  using namespace std::chrono_literals;
  RenderTimings timings;
  assert(timings.timing()["lastRenderOverrun"].is_null());
  RenderTimings::Period good{{0, 5000, 4500, 0}, {}};
  RenderTimings::Period late{{0, 6176, 0, 1220}, {}};
  auto &e = late.evidence;
  e.threadCpuUs = 136;
  e.periodErrorUs = -1220;
  e.frame = 12345;
  e.involuntarySwitches = 2;
  e.queuedBeforeFrames = 1920;
  e.queuedAfterFrames = 1872;
  timings.push(late);
  for (int i = 0; i < 2002; ++i)
    timings.push(good);
  timings.drain();
  auto s = timings.timing();
  auto j = s["lastRenderOverrun"];
  assert(s["samples"] == 2000 && s["renderUs"]["max"] == 5000);
  assert(s["lost"] == 0 && s["renderOverruns"] == 1);
  assert(j["renderUs"] == 6176 && j["periodErrorUs"] == -1220);
  assert(j["frame"] == 12345 && j["threadCpuUs"] == 136);
  assert(j["minorFaults"].is_null() && j["involuntarySwitches"] == 2);
  assert(j["queuedBeforeFrames"] == 1920 && j["queuedAfterFrames"] == 1872);
  e.frame = 12346;
  timings.push(late);
  timings.drain();
  s = timings.timing();
  assert(s["renderOverruns"] == 2 && s["lastRenderOverrun"]["frame"] == 12346);

  // Exercise the OS counters without relying on a precise scheduler latency.
  RenderEvidence samples;
  RenderProbe probe;
  auto start = RenderProbe::Clock::now();
  std::this_thread::sleep_for(8ms);
  probe.finish(samples, RenderProbe::Clock::now() - start);
#ifdef __linux__
  assert(RenderPrefault::wanted(""));
  assert(RenderPrefault::wanted("/lib/aarch64-linux-gnu/libm.so.6"));
  assert(!RenderPrefault::wanted("libavcodec.so.59"));
  assert(!RenderPrefault::wanted("libc.so.60"));
  RenderPrefault prefault;
  std::thread output([&] { prefault = RenderPrefault::run(); });
  output.join();
  assert(prefault.requestedBytes <= RenderPrefault::imageLimit);
  assert(prefault.imageBytes <= prefault.requestedBytes);
  assert(prefault.stackBytes <= RenderPrefault::stackLimit);
  assert(prefault.errors || (prefault.imageBytes && prefault.stackBytes));
  assert(samples.threadCpuUs >= 0 && samples.probeMarginUs >= 0);
  assert(samples.voluntarySwitches >= 1 && samples.involuntarySwitches >= 0);
  assert(samples.minorFaults >= 0 && samples.majorFaults >= 0);
#else
  assert(samples.threadCpuUs == -1 && samples.voluntarySwitches == -1);
#endif
}
