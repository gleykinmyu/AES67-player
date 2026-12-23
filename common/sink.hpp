#pragma once
#include "audio.hpp"
#include "queue.hpp"
#include <atomic>
#include <cerrno>
#include <chrono>
#include <fstream>
#include <thread>
#ifdef __linux__
#include <alsa/asoundlib.h>
#endif
namespace audio {
using Clock = std::chrono::steady_clock;
// Re-anchor after every transfer. The position already includes the entire
// rendered block, including its unwritten suffix. Count only additional time
// uncovered by the previous queue or the accepted part of the current block.
struct OutputClock {
  Clock::time_point previous;
  int queued = 0;
  uint64_t advance(Clock::time_point now, int depth, int rendered, bool failed) {
    using Frames = std::chrono::duration<int64_t, std::ratio<1, 48000>>;
    auto elapsed = std::chrono::duration_cast<Frames>(now - previous).count();
    auto gap = elapsed - queued + depth - rendered;
    previous = now;
    queued = depth;
    return failed && gap > 0 ? gap : 0;
  }
};
struct Packet {
  uint8_t bytes[Max * 24];
};
struct SinkStats {
  std::atomic<uint64_t> xruns{}, drops{}, writtenFrames{}, lostFrames{},
      waitTimeouts{}, waitErrors{}, writeErrors{}, recoveries{},
      recoveryFailures{}, forcedSilenceFrames{}, skippedFrames{};

  // The device is nonblocking. Retry only the unwritten suffix, and bound
  // retries even when wait() repeatedly reports readiness without progress.
  template <typename Write, typename Wait, typename Recover>
  bool transfer(const uint8_t *data, int frames, bool silence, Write write,
                Wait wait, Recover recover) {
    int offset = 0, stalls = 0;
    bool recovered = false;
    while (offset < frames) {
      int result = write(data + offset * 24, frames - offset);
      if (result > 0) {
        offset += result;
        stalls = 0;
        continue;
      }
      if (result == -EAGAIN) {
        result = wait();
        if (result > 0 && ++stalls <= 8)
          continue;
        if (result >= 0) {
          if (result == 0)
            ++waitTimeouts;
          else
            ++writeErrors;
          break;
        }
        ++waitErrors;
      } else {
        ++writeErrors;
        if (result == 0)
          break;
      }
      if (result == -EPIPE)
        ++xruns;
      if (recovered)
        break;
      if (recover(result) < 0) {
        ++recoveryFailures;
        break;
      }
      ++recoveries;
      recovered = true;
    }
    writtenFrames += offset;
    if (silence)
      forcedSilenceFrames += offset;
    if (offset == frames)
      return true;
    lostFrames += frames - offset;
    return false;
  }
};

class Sink : public SinkStats {
  Queue<Packet> fifo{128};
  std::atomic<bool> done = false;
  std::atomic<bool> writeFailed = false;
  std::ofstream file;
  std::thread writer;
#ifdef __linux__
  snd_pcm_t *device = nullptr;
#endif
public:
  int frames;
  bool live = false;
  Sink(std::string name, int n) : frames(n) {
    if (n <= 0 || n > Max)
      throw std::invalid_argument("frames");
    if (name == "null")
      return;
    if (name.starts_with("alsa:")) {
#ifdef __linux__
      if (snd_pcm_open(&device, name.substr(5).c_str(), SND_PCM_STREAM_PLAYBACK,
                       SND_PCM_NONBLOCK) < 0)
        throw std::runtime_error("ALSA open");
      snd_pcm_hw_params_t *p;
      snd_pcm_hw_params_alloca(&p);
      snd_pcm_access_t access;
      snd_pcm_format_t format;
      unsigned channels, rate;
      snd_pcm_uframes_t period, buffer;
      if (snd_pcm_hw_params_any(device, p) < 0 ||
          snd_pcm_hw_params_set_access(device, p,
                                       SND_PCM_ACCESS_RW_INTERLEAVED) < 0 ||
          snd_pcm_hw_params_set_format(device, p, SND_PCM_FORMAT_S24_3LE) < 0 ||
          snd_pcm_hw_params_set_channels(device, p, 8) < 0 ||
          snd_pcm_hw_params_set_rate(device, p, 48000, 0) < 0 ||
          snd_pcm_hw_params_set_period_size(device, p, 48, 0) < 0 ||
          snd_pcm_hw_params_set_buffer_size(device, p, 1920) < 0 ||
          snd_pcm_hw_params(device, p) < 0 ||
          snd_pcm_hw_params_current(device, p) < 0 ||
          snd_pcm_hw_params_get_access(p, &access) < 0 ||
          access != SND_PCM_ACCESS_RW_INTERLEAVED ||
          snd_pcm_hw_params_get_format(p, &format) < 0 ||
          format != SND_PCM_FORMAT_S24_3LE ||
          snd_pcm_hw_params_get_channels(p, &channels) < 0 || channels != 8 ||
          snd_pcm_hw_params_get_rate(p, &rate, nullptr) < 0 || rate != 48000 ||
          snd_pcm_hw_params_get_period_size(p, &period, nullptr) < 0 || period != 48 ||
          snd_pcm_hw_params_get_buffer_size(p, &buffer) < 0 || buffer != 1920) {
        snd_pcm_close(device);
        throw std::runtime_error("ALSA format");
      }
      live = true;
      return;
#else
      throw std::runtime_error("ALSA unavailable");
#endif
    }
    if (!name.starts_with("file:"))
      throw std::invalid_argument("sink");
    file.open(name.substr(5), std::ios::binary);
    if (!file)
      throw std::runtime_error("capture");
    writer = std::thread([this] {
      Packet p;
      while (!done || fifo.size()) {
        if (fifo.pop(p)) {
          if (!file.write((char *)p.bytes, frames * 24)) {
            writeFailed = true;
            return;
          }
        } else
          std::this_thread::sleep_for(std::chrono::milliseconds(1));
      }
    });
  }
  int queuedFrames() const {
#ifdef __linux__
    snd_pcm_sframes_t delay;
    if (device && snd_pcm_delay(device, &delay) == 0)
      return std::clamp<snd_pcm_sframes_t>(delay, 0, 1920);
#endif
    return 0;
  }
  bool send(const uint8_t *data, bool silence = false) {
#ifdef __linux__
    if (device)
      return transfer(data, frames, silence,
                      [&](auto p, int n) { return snd_pcm_writei(device, p, n); },
                      [&] { return snd_pcm_wait(device, 100); },
                      [&](int err) { return snd_pcm_recover(device, err, 1); });
#endif
    if (writer.joinable()) {
      Packet packet;
      std::memcpy(packet.bytes, data, 24 * frames);
      if (writeFailed || !fifo.push(packet)) {
        ++drops;
        lostFrames += frames;
        return false;
      }
    }
    // For File this is FIFO acceptance, not durable storage.
    writtenFrames += frames;
    if (silence)
      forcedSilenceFrames += frames;
    return true;
  }
  ~Sink() {
    done = true;
    if (writer.joinable())
      writer.join();
#ifdef __linux__
    if (device)
      snd_pcm_close(device);
#endif
  }
};
} // namespace audio
