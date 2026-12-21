#pragma once
#include "audio.hpp"
#include "queue.hpp"
#include <atomic>
#include <functional>
#include <string>
#include <thread>
namespace player {
using SampleSink = std::function<bool(const float *, int)>;
void decode(const std::string &, const std::string &, const SampleSink &);
struct Source {
  std::string path;
  std::vector<float> samples;
  virtual bool read(uint64_t i, float &v) {
    if (i >= samples.size())
      return false;
    v = samples[i];
    return true;
  }
  virtual ~Source() = default;
};
struct Stream : Source {
  struct Chunk {
    uint64_t epoch, start;
    int count;
    float data[480];
  };
  audio::Queue<Chunk> ring{200};
  std::atomic<bool> ready = false, stop = false, failed = false, eof = false;
  std::atomic<uint64_t> requested = 0, epoch = 0;
  Chunk current{};
  std::thread worker;
  explicit Stream(std::string path, std::string mode);
  bool read(uint64_t i, float &v) override;
  ~Stream() {
    stop = true;
    if (worker.joinable())
      worker.join();
  }
};
} // namespace player
