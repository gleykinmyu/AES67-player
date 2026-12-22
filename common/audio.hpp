#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <memory>
#include <miniaudio.h>
#include <signalsmith-basics/limiter.h>
#include <vector>
namespace audio {
constexpr int Max = 2048;
inline float clean(float x) { return std::isfinite(x) ? x : 0; }
struct Ramp {
  float value = 1, target = 1;
  int left = 0;
  void set(float x, int n) {
    if (x != target || !n) {
      target = x;
      left = n;
      if (!n)
        value = x;
    }
  }
  float next() {
    if (left) {
      value += (target - value) / left;
      --left;
    }
    return value;
  }
};
struct Meter {
  float peak = 0, rms = 0, hold = 0;
  int ticks = 0;
  void update(const float *p, int n);
};
struct Bus {
  std::array<float, Max> data{};
  Ramp gain;
  Meter meter;
};
struct Route {
  int bus = 0, out = 0;
  Ramp gain, duck;
  bool dynamicDuck = true;
};
struct Output {
  signalsmith::basics::LimiterFloat limiter{12};
  std::array<float, Max> sum{}, wet{};
  std::array<float, 240> dry{};
  int cursor = 0;
  Ramp gain;
  Meter pre, post;
  bool bypass = false;
  float ceiling = .89125094f, reduction = 0, preLimiterPeak = 0;
  uint64_t guard = 0;
  Output();
  void finish(int n, const float *curve = nullptr);
};
struct Engine {
  std::vector<Bus> buses;
  std::vector<Output> outputs;
  std::vector<Route> routes;
  std::vector<uint8_t> pcm;
  Engine(int sources = 64, int channels = 8, int links = 256)
      : buses(sources), outputs(channels), pcm(Max * channels * 3) {
    routes.reserve(links);
  }
  void mix(int n, const std::array<float, Max> *duck = nullptr,
           const std::array<float, Max> *outGain = nullptr);
};
} // namespace audio
