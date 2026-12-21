#pragma once
#include <cstring>
#include <miniaudio.h>
#include <new>
#include <type_traits>
namespace audio {
template <class T> class Queue {
  static_assert(std::is_trivially_copyable_v<T>);
  ma_rb ring{};

public:
  explicit Queue(size_t n) {
    if (ma_rb_init(n * sizeof(T), nullptr, nullptr, &ring) != MA_SUCCESS)
      throw std::bad_alloc();
  }
  Queue(const Queue &) = delete;
  ~Queue() { ma_rb_uninit(&ring); }
  bool push(const T &x) {
    size_t n = sizeof x;
    void *p = nullptr;
    if (ma_rb_acquire_write(&ring, &n, &p) != MA_SUCCESS || n != sizeof x)
      return false;
    std::memcpy(p, &x, n);
    ma_rb_commit_write(&ring, n);
    return true;
  }
  bool pop(T &x) {
    size_t n = sizeof x;
    void *p = nullptr;
    if (ma_rb_acquire_read(&ring, &n, &p) != MA_SUCCESS || n != sizeof x)
      return false;
    std::memcpy(&x, p, n);
    ma_rb_commit_read(&ring, n);
    return true;
  }
  unsigned size() { return ma_rb_available_read(&ring) / sizeof(T); }
};
} // namespace audio
