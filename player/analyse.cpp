#include "media.hpp"
#include <ebur128.h>
#include <iostream>
#include <nlohmann/json.hpp>
int main(int argc, char **argv) {
  if (argc != 3)
    return 2;
  auto state =
      ebur128_init(1, 48000,
                   EBUR128_MODE_I | EBUR128_MODE_LRA | EBUR128_MODE_TRUE_PEAK |
                       EBUR128_MODE_HISTOGRAM);
  if (!state)
    return 1;
  try {
    uint64_t frames = 0;
    player::decode(argv[1], argv[2], [&](auto p, int n) {
      if (ebur128_add_frames_float(state, p, n))
        throw std::runtime_error("analysis");
      frames += n;
      return true;
    });
    double lufs, lra, peak, truth;
    if (!frames || ebur128_loudness_global(state, &lufs) ||
        ebur128_loudness_range(state, &lra) ||
        ebur128_sample_peak(state, 0, &peak) ||
        ebur128_true_peak(state, 0, &truth))
      throw std::runtime_error("analysis");
    std::cout << nlohmann::json{{"frames", frames},
                                {"lufs", lufs},
                                {"lra", lra},
                                {"peak", peak},
                                {"truePeak", truth}}
                     .dump()
              << std::endl;
  } catch (...) {
    ebur128_destroy(&state);
    return 1;
  }
  ebur128_destroy(&state);
}
