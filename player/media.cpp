#include "media.hpp"
#include <chrono>
#include <cstdio>
#include <mutex>
#include <stdexcept>
#ifdef __linux__
extern "C" {
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libswresample/swresample.h>
}
#endif
namespace player {
using namespace std::chrono_literals;
#ifdef __linux__
struct Decoder {
  AVFormatContext *format = nullptr;
  AVCodecContext *codec = nullptr;
  SwrContext *swr = nullptr;
  AVFrame *frame = av_frame_alloc();
  AVPacket *packet = av_packet_alloc();
  ~Decoder() {
    av_frame_free(&frame);
    av_packet_free(&packet);
    swr_free(&swr);
    avcodec_free_context(&codec);
    avformat_close_input(&format);
  }
};
static void check(int code) {
  if (code < 0)
    throw std::runtime_error("DECODE");
}
void decode(const std::string &path, const std::string &mode,
            const SampleSink &send, uint64_t start) {
  Decoder d;
  AVDictionary *options = nullptr;
  av_dict_set(&options, "protocol_whitelist", "file", 0);
  av_dict_set(&options, "format_whitelist", "wav,mp3,flac,aac,mov,ogg,aiff", 0);
  int rc = avformat_open_input(&d.format, path.c_str(), nullptr, &options);
  av_dict_free(&options);
  check(rc);
  check(avformat_find_stream_info(d.format, nullptr));
  const AVCodec *decoder = nullptr;
  int index =
      av_find_best_stream(d.format, AVMEDIA_TYPE_AUDIO, -1, -1, &decoder, 0);
  check(index);
  auto c = d.codec = avcodec_alloc_context3(decoder);
  if (!c || !d.frame || !d.packet)
    throw std::bad_alloc();
  check(avcodec_parameters_to_context(c, d.format->streams[index]->codecpar));
  check(avcodec_open2(c, decoder, nullptr));
  int channels = c->ch_layout.nb_channels;
  if (channels < 1 || channels > 2 || c->sample_rate < 8000)
    throw std::runtime_error("FORMAT");
  AVChannelLayout mono = AV_CHANNEL_LAYOUT_MONO;
  check(swr_alloc_set_opts2(&d.swr, &mono, AV_SAMPLE_FMT_FLT, 48000,
                            &c->ch_layout, c->sample_fmt, c->sample_rate, 0,
                            nullptr));
  double w = mode == "equal" ? .7071067811865476 : .5;
  double matrix[] = {channels == 1 || mode == "left" ? 1.
                     : mode == "right"               ? 0.
                                                     : w,
                     mode == "right"  ? 1.
                     : mode == "left" ? 0.
                                      : w};
  check(swr_set_matrix(d.swr, matrix, channels));
  check(swr_init(d.swr));
  // MP4 edit lists describe the valid part of the final AAC packet.
  auto track = d.format->streams[index];
  int64_t limit = INT64_MAX;
  if (c->codec_id == AV_CODEC_ID_AAC && track->duration > 0 &&
      std::string_view(d.format->iformat->name).starts_with("mov"))
    limit =
        av_rescale_q(track->duration, track->time_base, AVRational{1, 48000});
  int64_t skip = 0;
  bool align = start != 0;
  auto origin = track->start_time == AV_NOPTS_VALUE ? 0 : track->start_time;
  if (align) {
    // Decode a preroll to rebuild codec history and resampler state.
    auto target = origin + av_rescale_q(std::max<int64_t>(0, int64_t(start) - 48000),
                                       AVRational{1, 48000}, track->time_base);
    if (avformat_seek_file(d.format, index, INT64_MIN, target, target, 0) < 0)
      throw std::runtime_error("SEEK");
    avcodec_flush_buffers(c);
    swr_close(d.swr);
    check(swr_init(d.swr));
  }
  std::vector<float> buffer;
  auto convert = [&](AVFrame *f) {
    if (align && f) {
      if (f->best_effort_timestamp == AV_NOPTS_VALUE)
        throw std::runtime_error("SEEK");
      auto first = av_rescale_q(f->best_effort_timestamp - origin,
                                track->time_base, AVRational{1, 48000});
      skip = int64_t(start) - first;
      if (skip < 0)
        throw std::runtime_error("SEEK");
      if (limit != INT64_MAX)
        limit = std::max<int64_t>(0, limit - first);
      align = false;
    }
    int n = f ? f->nb_samples : 0;
    int cap = swr_get_out_samples(d.swr, n);
    check(cap);
    buffer.resize(cap + 64);
    auto out = reinterpret_cast<uint8_t *>(buffer.data());
    int got = swr_convert(d.swr, &out, buffer.size(),
                          f ? (const uint8_t **)f->extended_data : nullptr, n);
    check(got);
    got = static_cast<int>(std::min<int64_t>(got, limit));
    limit -= got;
    int discard = static_cast<int>(std::min<int64_t>(skip, got));
    skip -= discard;
    return got > discard && !send(buffer.data() + discard, got - discard) ? -1 : got;
  };
  auto receive = [&](AVPacket *p) {
    check(avcodec_send_packet(c, p));
    for (;;) {
      int r = avcodec_receive_frame(c, d.frame);
      if (r == AVERROR(EAGAIN) || r == AVERROR_EOF)
        return true;
      check(r);
      if (convert(d.frame) < 0)
        return false;
      av_frame_unref(d.frame);
    }
  };
  while ((rc = av_read_frame(d.format, d.packet)) >= 0) {
    if (d.packet->stream_index == index && !receive(d.packet))
      return;
    av_packet_unref(d.packet);
  }
  if (rc != AVERROR_EOF)
    check(rc);
  if (receive(nullptr))
    while (convert(nullptr) > 0) {
    }
}
#else
void decode(const std::string &path, const std::string &mode,
            const SampleSink &send, uint64_t start) {
  if (path.find_first_not_of("0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLM"
                             "NOPQRSTUVWXYZ/_.-") != std::string::npos ||
      path.starts_with("-"))
    throw std::runtime_error("PATH");
  auto probe = "ffprobe -v error -protocol_whitelist file -format_whitelist "
               "wav,mp3,flac,aac,mov,ogg,aiff -select_streams a:0 "
               "-show_entries stream=channels -of csv=p=0 " +
               path;
  auto fp = _popen(probe.c_str(), "r");
  if (!fp)
    throw std::runtime_error("PROBE");
  int channels = 0;
  int read = std::fscanf(fp, "%d", &channels);
  if (_pclose(fp) || read != 1 || channels < 1 || channels > 2)
    throw std::runtime_error("FORMAT");
  std::string filter = channels == 1 || mode == "left" ? "c0"
                       : mode == "right"               ? "c1"
                       : mode == "equal" ? "0.70710678*c0+0.70710678*c1"
                                         : "0.5*c0+0.5*c1";
  std::string cmd = "ffmpeg -nostdin -loglevel error -protocol_whitelist file "
                    "-format_whitelist wav,mp3,flac,aac,mov,ogg,aiff -i " +
                    path + " -vn -af \"pan=mono|c0=" + filter +
                    " -ar 48000 -f f32le -";

  cmd.insert(cmd.find(" -ar"), "\"");
  if (start) {
    auto preroll = std::min<uint64_t>(48000, start);
    cmd.insert(cmd.find(" -i "), " -ss " + std::to_string((start - preroll) / 48000.0));
    cmd.insert(cmd.find("\" -ar"), ",aresample=48000,atrim=start_sample=" +
                                    std::to_string(preroll));
  }
  auto pipe = _popen(cmd.c_str(), "rb");
  if (!pipe)
    throw std::runtime_error("FFMPEG");
  float data[4096];
  bool ok = true;
  try {
    while (auto n = fread(data, 4, 4096, pipe))
      if (!send(data, n)) {
        ok = false;
        break;
      }
  } catch (...) {
    _pclose(pipe);
    throw;
  }
  if (_pclose(pipe) && ok)
    throw std::runtime_error("DECODE");
}
#endif
Stream::Stream(std::string path, std::string mode)
    : Stream([path, mode](uint64_t start, const SampleSink &sink) { decode(path, mode, sink, start); },
             5s) {}
Stream::Stream(std::function<void(const SampleSink &)> reader,
               std::chrono::milliseconds deadline)
    : Stream([reader = std::move(reader)](uint64_t, const SampleSink &send) {
        reader(send);
      }, deadline) {}
static std::atomic<int> workers{};
int Stream::count() { return workers.load(); }
Stream::Stream(Reader reader, std::chrono::milliseconds deadline) {
  if (workers.fetch_add(1) >= 64) {
    --workers;
    throw std::runtime_error("STREAM_LIMIT");
  }
  try {
    worker = std::thread([state = w, reader = std::move(reader)] {
      state->pump(reader);
      --workers;
      state->done = true;
    });
  } catch (...) {
    --workers;
    throw;
  }
  auto end = std::chrono::steady_clock::now() + deadline;
  while (!w->ready && std::chrono::steady_clock::now() < end)
    std::this_thread::sleep_for(1ms);
  if (!w->ready || w->failed) {
    cancel();
    throw std::runtime_error(w->ready ? "DECODE" : "READ_TIMEOUT");
  }
  samples = std::move(w->prefix);
}
void Stream::cancel() {
  w->stop = true;
  if (!worker.joinable())
    return;
  // The reader owns its entire state even if removable storage stops
  // responding.
  if (w->done)
    worker.join();
  else
    worker.detach();
}
void Stream::Worker::pump(
    const Reader &decodeNext) {
  try {
    prefix.reserve(24000);
    do {
      uint64_t version = epoch, offset = ready ? requested.load() : 0;
      if (offset < 24000) offset = 0;
      eof = false;
      Chunk chunk{version, 0, 0};
      auto flush = [&] {
        if (chunk.count && offset > requested && offset > 24000) {
          while (!ring.push(chunk)) {
            if (stop || epoch != version)
              return false;
            std::this_thread::sleep_for(2ms);
          }
          available = offset;
        }
        chunk.count = 0;
        return true;
      };
      decodeNext(offset, [&](const float *p, int n) {
        decoded += n;
        while (n && !stop) {
          if (!ready && prefix.size() < 24000) {
            int take = std::min<int>(n, 24000 - prefix.size());
            prefix.insert(prefix.end(), p, p + take);
            offset += take;
            p += take;
            n -= take;
            if (prefix.size() == 24000)
              ready = true;
          } else {
            if (epoch != version)
              return false;
            if (!chunk.count)
              chunk.start = offset;
            int take = std::min(n, 480 - chunk.count);
            std::copy_n(p, take, chunk.data + chunk.count);
            offset += take;
            chunk.count += take;
            if (chunk.count == 480 && !flush())
              return false;
            p += take;
            n -= take;
          }
        }
        return !stop.load();
      });
      if (!ready)
        ready = true;
      if (stop)
        return;
      if (epoch != version || !flush())
        continue;
      eof = true;
      while (!stop && epoch == version)
        std::this_thread::sleep_for(5ms);
    } while (!stop);
  } catch (...) {
    failed = true;
    ready = true;
  }
}
bool Stream::read(uint64_t i, float &v) {
  auto prior = w->requested.exchange(i);
  if (i < prior || i > prior + 96000) {
    w->available = 0;
    w->eof = false;
    ++w->epoch;
  }
  if (i < samples.size())
    return Source::read(i, v);
  for (int k = 0; k < 201; k++) {
    if (current.epoch == w->epoch && i >= current.start &&
        i < current.start + current.count) {
      v = current.data[i - current.start];
      return true;
    }
    if (!w->ring.pop(current))
      break;
  }
  return false;
}
namespace {
using Lane = StreamCatalog::Lane;
struct Pool {
  struct Slot {
    std::weak_ptr<Lane> lane;
    std::weak_ptr<std::vector<StreamCatalog::Item>> files;
  };
  std::mutex guard;
  std::vector<Slot> slots;
  std::atomic<bool> quit = false;
  std::thread supervisor;
  Pool() : supervisor([this] {
    while (!quit) {
      poll();
      std::this_thread::sleep_for(3ms);
    }
  }) {}
  ~Pool() {
    quit = true;
    supervisor.join();
  }
  void poll() {
    std::lock_guard lock(guard);
    auto now = std::chrono::steady_clock::now();
    std::erase_if(slots, [](const Slot &s) { return s.lane.expired(); });
    for (bool speech : {true, false})
      for (auto &slot : slots) {
        auto lane = slot.lane.lock();
        if (!lane || lane->speech != speech)
          continue;
        auto &w = *lane->stream.w;
        auto demand = lane->demand.load();
        if (lane->observed != demand) {
          lane->observed = demand;
          lane->last = now;
        }
        if (!demand || now - lane->last > 350ms) {
          if (!w.done)
            w.stop = true;
          continue;
        }
        if (!w.done || lane->badEpoch == w.epoch.load())
          continue;
        auto files = slot.files.lock();
        if (!files)
          continue;
        if (workers.fetch_add(1) >= 64) {
          --workers;
          continue;
        }
        w.stop = false;
        w.done = false;
        w.failed = false;
        w.available = 0;
        ++w.epoch;
        try {
          std::thread([lane, files] {
            auto &state = *lane->stream.w;
            uint64_t attempt = state.epoch;
            state.pump([&](uint64_t start, const SampleSink &sink) {
              attempt = state.epoch;
              const auto &entry = files->at(lane->selected.load());
              decode(entry.path, entry.mode, sink, start);
            });
            if (state.failed)
              lane->badEpoch = attempt;
            --workers;
            state.done = true;
          }).detach();
        } catch (...) {
          --workers;
          w.done = true;
          lane->badEpoch = w.epoch.load();
        }
      }
  }
};
} // namespace
StreamCatalog::StreamCatalog(size_t count, bool speech)
    : entries(std::make_shared<std::vector<Item>>(count)) {
  static Pool pool;
  std::lock_guard lock(pool.guard);
  for (auto &lane : lanes) {
    lane = std::make_shared<Lane>();
    lane->speech = speech;
    lane->stream.w->done = true;
    lane->stream.w->ready = true;
    pool.slots.push_back({lane, entries});
  }
}
void StreamCatalog::Lane::select(size_t index, uint64_t position) {
  auto &w = *stream.w;
  selected = index;
  start = position;
  w.requested = position;
  w.available = 0;
  w.eof = false;
  ++w.epoch;
  ++demand;
}
PlaylistStream::PlaylistStream(std::shared_ptr<StreamCatalog> files, size_t slot,
                               const std::string &file, const std::string &mode,
                               const std::vector<float> *prefix)
    : catalog(files), index(slot) {
  files->entries->at(index) = {file, mode};
  if (prefix) {
    samples = *prefix;
    return;
  }
  Stream attack([file, mode](const SampleSink &sink) {
    int left = 24000;
    decode(file, mode, [&](const float *p, int n) {
      int take = std::min(left, n);
      left -= take;
      return sink(p, take) && left > 0;
    });
  }, 5s);
  samples = std::move(attack.samples);
}
void PlaylistStream::prefetch() {
  if (samples.size() < 24000)
    return;
  auto &lane = *catalog->lanes[1 - catalog->active];
  if (lane.selected != index || lane.start != 0)
    lane.select(index, 0);
  ++lane.demand;
}
int PlaylistStream::prime(uint64_t i) {
  if (i < samples.size())
    return 1;
  auto &lane = *catalog->lanes[1 - catalog->active];
  if (lane.selected != index || lane.start != i)
    lane.select(index, i);
  ++lane.demand;
  auto &w = *lane.stream.w;
  if (lane.badEpoch == w.epoch.load()) {
    // A later command may retry the same position after media returns.
    lane.start = UINT64_MAX;
    return -1;
  }
  float value;
  return lane.stream.read(i, value) ? 1 : 0;
}
void PlaylistStream::activate(uint64_t i) {
  auto &lane = *catalog->lanes[1 - catalog->active];
  if (lane.selected == index && lane.start == i) {
    catalog->active = 1 - catalog->active;
    lane.start = UINT64_MAX;
  }
}
bool PlaylistStream::read(uint64_t i, float &v) {
  auto &lane = *catalog->lanes[catalog->active];
  auto &w = *lane.stream.w;
  if (lane.selected != index || i < w.requested)
    lane.select(index, i);
  if (i < samples.size()) {
    w.requested = i;
    if (i % 480 == 0)
      ++lane.demand;
    return Source::read(i, v);
  }
  bool ok = lane.stream.read(i, v);
  if (!ok || i % 480 == 0)
    ++lane.demand;
  return ok;
}
uint64_t PlaylistStream::buffered(uint64_t i) const {
  auto prefix = i < samples.size() ? samples.size() - i : 0;
  auto &lane = *catalog->lanes[catalog->active];
  if (lane.selected != index)
    return prefix;
  return std::max<uint64_t>(prefix, lane.stream.buffered(i));
}
} // namespace player
