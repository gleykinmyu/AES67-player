#pragma once

#include "queue.hpp"
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <deque>
#include <nlohmann/json.hpp>
#include <cstdint>
#ifdef __linux__
#include <sys/resource.h>
#include <time.h>
#endif

namespace player {
// A negative counter means unavailable, never a measured zero.
struct RenderEvidence {
  uint64_t frame{}, revision{}, eventDelta{};
  int64_t monotonicUs{}, periodErrorUs{}, threadCpuUs = -1, probeMarginUs = -1;
  int64_t minorFaults = -1, majorFaults = -1;
  int64_t voluntarySwitches = -1, involuntarySwitches = -1;
  int queuedBeforeFrames = -1, queuedAfterFrames = -1;
};

// Sample outside the measured render interval. Do not inspect /proc or
// query ALSA here. For healthy blocks only the initial readings are needed.
struct RenderProbe {
  using Clock = std::chrono::steady_clock;
#ifdef __linux__
  static int64_t cpuNs() noexcept {
    timespec t{};
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t))
      return -1;
    return int64_t(t.tv_sec) * 1000000000 + t.tv_nsec;
  }
  Clock::time_point outerStart = Clock::now();
  rusage initial{};
  bool haveUsage = getrusage(RUSAGE_THREAD, &initial) == 0;
  int64_t initialCpu = cpuNs();
#endif

  void finish(RenderEvidence &e, Clock::duration render) const noexcept {
#ifdef __linux__
    const auto endCpu = cpuNs();
    rusage end{};
    const bool valid = getrusage(RUSAGE_THREAD, &end) == 0;
    // A preemption during either sample can contaminate the counters.
    // Report the width of both margins instead of assigning that time to DSP.
    e.probeMarginUs = std::chrono::ceil<std::chrono::microseconds>(
                          Clock::now() - outerStart - render).count();
    if (initialCpu >= 0 && endCpu >= initialCpu)
      e.threadCpuUs = (endCpu - initialCpu) / 1000;
    if (haveUsage && valid) {
      e.minorFaults = end.ru_minflt - initial.ru_minflt;
      e.majorFaults = end.ru_majflt - initial.ru_majflt;
      e.voluntarySwitches = end.ru_nvcsw - initial.ru_nvcsw;
      e.involuntarySwitches = end.ru_nivcsw - initial.ru_nivcsw;
    }
#else
    (void)e;
    (void)render;
#endif
  }
};

// Producer is the output thread. Keep window storage and serialization on
// the IPC thread, retaining the last observed fault beyond the rolling window.
struct RenderTimings {
  using J = nlohmann::json;
  using Timing = std::array<uint64_t, 4>;
  struct Period {
    Timing times;
    RenderEvidence evidence;
  };
  audio::Queue<Period> periods{2048};
  Period lastOverrun{};
  std::atomic<uint64_t> missedPeriods = 0;
  std::atomic<int> renderCpu = -1, renderNice = 0;
  std::atomic<int> renderRR = 0;
  uint64_t renderOverruns = 0;
  std::deque<Timing> window;
  J timing() const {
    constexpr std::array<uint64_t, 7> limits{50, 100, 250, 500, 1000, 2500, 5000};
    J report = {{"samples", window.size()}, {"upperUs", limits},
                {"renderCpu", renderCpu.load()},
                {"renderNice", renderNice.load()},
                {"renderRR", renderRR.load()},
                {"renderOverruns", renderOverruns},
                {"lastRenderOverrun", nullptr},
                {"lost", missedPeriods.load()}};
    if (renderOverruns) {
      auto counter = [](int64_t n) { return n < 0 ? J(nullptr) : J(n); };
      const auto &e = lastOverrun.evidence;
      report["lastRenderOverrun"] = {
          {"frame", e.frame}, {"revision", e.revision}, {"eventDelta", e.eventDelta},
          {"monotonicUs", e.monotonicUs}, {"periodErrorUs", e.periodErrorUs},
          {"renderUs", lastOverrun.times[1]}, {"sinkUs", lastOverrun.times[2]},
          {"threadCpuUs", counter(e.threadCpuUs)},
          {"probeMarginUs", counter(e.probeMarginUs)},
          {"voluntarySwitches", counter(e.voluntarySwitches)},
          {"involuntarySwitches", counter(e.involuntarySwitches)},
          {"minorFaults", counter(e.minorFaults)}, {"majorFaults", counter(e.majorFaults)},
          {"queuedBeforeFrames", counter(e.queuedBeforeFrames)},
          {"queuedAfterFrames", counter(e.queuedAfterFrames)}};
    }
    int index = 0;
    for (auto name : {"wakeUs", "renderUs", "sinkUs", "periodErrorUs"}) {
      std::array<unsigned, 8> bins{};
      uint64_t peak = 0;
      for (const auto &sample : window) {
        auto x = sample[index];
        peak = std::max(peak, x);
        ++bins[std::lower_bound(limits.begin(), limits.end(), x) - limits.begin()];
      }
      report[name] = {{"max", peak}, {"bins", bins}};
      ++index;
    }
    return report;
  }

  void push(const Period &sample) {
    if (!periods.push(sample))
      ++missedPeriods;
  }
  void drain() {
    Period sample;
    while (periods.pop(sample)) {
      if (sample.times[1] > 5000) {
        ++renderOverruns;
        lastOverrun = sample;
      }
      if (window.size() == 2000) window.pop_front();
      window.push_back(sample.times);
    }
  }
};
} // namespace player
