#include "audio.hpp"
namespace audio {
void Meter::update(const float *p, int n) {
  peak = 0;
  double power = 0;
  for (int i = 0; i < n; ++i) {
    peak = std::max(peak, std::abs(p[i]));
    power += double(p[i]) * p[i];
  }
  rms = std::sqrt(power / n);
  ticks -= n;
  if (peak >= hold || ticks <= 0) {
    hold = peak;
    ticks = 96000;
  }
}
Output::Output() {
  limiter.attackMs = 5;
  limiter.holdMs = 5;
  limiter.releaseMs = 100;
  limiter.outputLimit = ceiling;
  if (!limiter.configure(48000, Max, 1) || limiter.latencySamples() != 240)
    throw std::runtime_error("latency");
  float *in = sum.data(), *out = wet.data();
  limiter.process(&in, &out, Max);
}
void Output::finish(int n, const float *curve) {
  pre.update(sum.data(), n);
  preLimiterPeak = 0;
  for (int i = 0; i < n; i++) {
    sum[i] = clean(sum[i] * (curve ? curve[i] : gain.next()));
    preLimiterPeak = std::max(preLimiterPeak, std::abs(sum[i]));
  }
  float *in = sum.data(), *out = wet.data();
  limiter.outputLimit = ceiling;
  limiter.process(&in, &out, n);
  reduction = 0;
  for (int i = 0; i < n; i++) {
    float delayed = dry[cursor];
    dry[cursor] = sum[i];
    cursor = (cursor + 1) % dry.size();
    float sample = bypass ? delayed : clean(wet[i]);
    float cap = bypass ? 1 : ceiling;
    if (std::abs(sample) > cap) {
      ++guard;
      sample = std::copysign(cap, sample);
    }
    if (std::abs(delayed) > 1e-5f)
      reduction = std::max(reduction, 1 - std::abs(sample / delayed));
    wet[i] = sample;
  }
  post.update(wet.data(), n);
}
void Engine::mix(int n, const std::array<float, Max> *duck,
                 const std::array<float, Max> *outGain) {
  for (auto &o : outputs)
    std::fill_n(o.sum.data(), n, 0);
  for (auto &b : buses) {
    for (int i = 0; i < n; i++)
      b.data[i] = clean(b.data[i] * (outGain ? 1 : b.gain.next()));
    b.meter.update(b.data.data(), n);
  }
  for (auto &r : routes) {
    auto &sum = outputs[r.out].sum;
    const auto &data = buses[r.bus].data;
    if (duck && !r.dynamicDuck) {
      if (r.gain.left) {
        for (int i = 0; i < n; ++i)
          sum[i] += data[i] * r.gain.next();
      } else {
        const float gain = r.gain.value;
        for (int i = 0; i < n; ++i)
          sum[i] += data[i] * gain;
      }
      continue;
    }
    for (int i = 0; i < n; i++)
      sum[i] += data[i] * r.gain.next() *
                (duck ? duck[&r - routes.data()][i] : r.duck.next());
  }
  for (size_t c = 0; c < outputs.size(); c++) {
    auto &o = outputs[c];
    o.finish(n, outGain ? outGain[c].data() : nullptr);
    for (int i = 0; i < n; i++) {
      auto p = pcm.data() + 3 * (i * outputs.size() + c);
      int x = std::lround(o.wet[i] * 8388607);
      p[0] = x;
      p[1] = x >> 8;
      p[2] = x >> 16;
    }
  }
}
} // namespace audio
