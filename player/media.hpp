#pragma once
#include "audio.hpp"
#include "queue.hpp"
#include <atomic>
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
// One sequential reader per player. Each entry owns its short attack cache.
// The worker captures the catalog, never a pointer into a retired graph.
struct StreamCatalog {
  struct Item { std::string path, mode; };
  std::vector<Item> entries;
  std::atomic<size_t> selected = 0;
  explicit StreamCatalog(size_t count) : entries(count) {}
};
struct PlaylistStream : Source {
  std::shared_ptr<StreamCatalog> catalog;
  std::shared_ptr<Stream> stream;
  size_t index;
  PlaylistStream(std::shared_ptr<StreamCatalog>, std::shared_ptr<Stream>,
                 size_t, const std::string &, const std::string &);
  bool read(uint64_t i, float &v) override;
  uint64_t buffered(uint64_t i) const override;
};
} // namespace player
