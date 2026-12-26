#pragma once

#ifdef __linux__
#include <algorithm>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <link.h>
#include <pthread.h>
#include <string_view>
#include <sys/mman.h>
#include <sys/resource.h>
#include <unistd.h>

namespace player {
// Best effort, once on the output thread before selecting RT policy. Populate
// page tables without pinning RAM, touching the media or running the mixer.
struct RenderPrefault {
  static constexpr size_t imageLimit = 16 * 1024 * 1024;
  static constexpr size_t stackLimit = 128 * 1024;
  size_t pageSize{}, requestedBytes{}, imageBytes{}, stackBytes{};
  unsigned errors{};
  bool limited{};
  int64_t elapsedUs{}, majorFaults = -1, minorFaults = -1;

  static bool wanted(std::string_view path) noexcept {
    if (path.empty())
      return true; // glibc's main executable
    const auto slash = path.rfind('/');
    if (slash != path.npos)
      path.remove_prefix(slash + 1);
    return path == "libm.so.6" || path == "libc.so.6" ||
           path == "libstdc++.so.6" || path == "libgcc_s.so.1";
  }

#if defined(MADV_POPULATE_READ) && defined(MADV_POPULATE_WRITE)
  static int visit(dl_phdr_info *obj, size_t, void *context) noexcept {
    if (!obj->dlpi_name || !wanted(obj->dlpi_name))
      return 0;
    auto &r = *static_cast<RenderPrefault *>(context);
    for (unsigned i = 0; i < obj->dlpi_phnum; ++i) {
      const auto &ph = obj->dlpi_phdr[i];
      if (ph.p_type != PT_LOAD || (ph.p_flags & (PF_R | PF_W)) != PF_R ||
          !ph.p_filesz)
        continue;
      const uintptr_t start = obj->dlpi_addr + ph.p_vaddr;
      const auto offset = start % r.pageSize;
      const auto length = (offset + ph.p_filesz + r.pageSize - 1) /
                          r.pageSize * r.pageSize;
      const size_t bytes = std::min<size_t>(length, imageLimit - r.requestedBytes);
      r.requestedBytes += bytes;
      if (bytes && madvise(reinterpret_cast<void *>(start - offset), bytes,
                          MADV_POPULATE_READ) == 0)
        r.imageBytes += bytes;
      else if (bytes)
        ++r.errors;
      if (bytes < length) {
        r.limited = true;
        return 1;
      }
    }
    return 0;
  }

  bool populateStack() noexcept {
    pthread_attr_t attr;
    if (pthread_getattr_np(pthread_self(), &attr))
      return false;
    void *base = nullptr;
    size_t size = 0;
    const int rc = pthread_attr_getstack(&attr, &base, &size);
    pthread_attr_destroy(&attr);
    // Only mapped space below the current stack page, leaving a guard margin.
    auto top = reinterpret_cast<uintptr_t>(&attr);
    top -= top % pageSize;
    const auto bottom = reinterpret_cast<uintptr_t>(base);
    if (rc || top <= bottom || top - bottom > size ||
        top - bottom < stackLimit + pageSize || stackLimit % pageSize)
      return false;
    if (madvise(reinterpret_cast<void *>(top - stackLimit), stackLimit,
                MADV_POPULATE_WRITE))
      return false;
    stackBytes = stackLimit;
    return true;
  }
#endif

  static RenderPrefault run() noexcept {
    RenderPrefault r;
    const auto start = std::chrono::steady_clock::now();
    rusage before{}, after{};
    const bool valid = getrusage(RUSAGE_THREAD, &before) == 0;
#if defined(MADV_POPULATE_READ) && defined(MADV_POPULATE_WRITE)
    const long page = sysconf(_SC_PAGESIZE);
    if (page > 0 && imageLimit % page == 0) {
      r.pageSize = page;
      dl_iterate_phdr(visit, &r);
      if (!r.populateStack())
        ++r.errors;
    } else
#endif
      ++r.errors;
    if (valid && !getrusage(RUSAGE_THREAD, &after)) {
      r.majorFaults = after.ru_majflt - before.ru_majflt;
      r.minorFaults = after.ru_minflt - before.ru_minflt;
    }
    r.elapsedUs = std::chrono::duration_cast<std::chrono::microseconds>(
                      std::chrono::steady_clock::now() - start).count();
    return r;
  }
};
} // namespace player
#endif
