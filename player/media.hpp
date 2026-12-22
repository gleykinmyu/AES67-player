#pragma once
#include "audio.hpp"
#include "queue.hpp"
#include <atomic>
#include <memory>
#include <chrono>
#include <functional>
#include <string>
#include <thread>
namespace player {
using SampleSink = std::function<bool(const float *, int)>;
void decode(const std::string &, const std::string &, const SampleSink &, uint64_t start = 0);
using Reader = std::function<void(uint64_t, const SampleSink &)>;
struct Source {
  std::string path;
  std::vector<float> samples;
  virtual bool read(uint64_t i, float &v) {
    if (i >= samples.size())
      return false;
    v = samples[i];
    return true;
  }
  virtual uint64_t buffered(uint64_t) const { return UINT64_MAX; }
  // A negative result rejects the replacement without interrupting the voice.
  virtual void prefetch() {}
  virtual int prime(uint64_t) { return 1; }
  virtual void activate(uint64_t) {}
  virtual ~Source() = default;
};
struct Stream : Source {
  struct Chunk {
    uint64_t epoch, start;
    int count;
    float data[480];
  };
  struct Worker {
    std::atomic<uint64_t> decoded = 0;
    audio::Queue<Chunk> ring{200};
    std::vector<float> prefix;
    std::atomic<bool> ready = false, stop = false, failed = false, eof = false,
                      done = false;
    std::atomic<uint64_t> requested = 0, epoch = 0, available = 0;
    void pump(const Reader &decodeNext);
  };
  std::shared_ptr<Worker> w = std::make_shared<Worker>();
  Chunk current{};
  std::thread worker;
  Stream() = default;
  static int count();
  explicit Stream(std::string path, std::string mode);
  explicit Stream(std::function<void(const SampleSink &)> reader,
                  std::chrono::milliseconds deadline);
  Stream(Reader reader, std::chrono::milliseconds deadline);
  bool read(uint64_t i, float &v) override;
  uint64_t buffered(uint64_t i) const override {
    if (w->eof)
      return UINT64_MAX;
    auto limit = std::max<uint64_t>(samples.size(), w->available.load());
    return i >= limit ? 0 : limit - i;
  }
  void cancel();
  ~Stream() { cancel(); }
};
// Only the audio thread selects slots and consumes PCM. The scheduler
// controls worker lifetime without acquiring a lock from render.
struct StreamCatalog {
  struct Item { std::string path, mode; };
  struct Lane {
    Stream stream;
    std::atomic<size_t> selected = SIZE_MAX;
    std::atomic<unsigned> demand = 0;
    std::atomic<uint64_t> badEpoch = UINT64_MAX;
    uint64_t start = UINT64_MAX;
    bool speech;
    unsigned observed = 0;
    std::chrono::steady_clock::time_point last{};
    void select(size_t index, uint64_t position);
  };
  std::shared_ptr<std::vector<Item>> entries;
  std::shared_ptr<Lane> lanes[2];
  int active = 0;
  StreamCatalog(size_t count, bool speech);
};
struct PlaylistStream : Source {
  std::shared_ptr<StreamCatalog> catalog;
  size_t index;
  PlaylistStream(std::shared_ptr<StreamCatalog>, size_t, const std::string &,
                 const std::string &, const std::vector<float> *prefix);
  void prefetch() override;
  int prime(uint64_t i) override;
  void activate(uint64_t i) override;
  bool read(uint64_t i, float &v) override;
  uint64_t buffered(uint64_t i) const override;
};
} // namespace player
