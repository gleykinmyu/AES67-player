#pragma once
#include "runtime.hpp"
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <map>
#include <nlohmann/json.hpp>
#include <set>
#ifdef __linux__
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#else
#include <io.h>
#endif
namespace player {
using J = nlohmann::json;
namespace fs = std::filesystem;
inline void require(bool ok, const char *code = "INVALID_CONFIG") {
  if (!ok)
    throw std::runtime_error(code);
}
inline float db(double n, double max = 12) {
  require(std::isfinite(n) && n >= -80 && n <= max, "GAIN");
  return std::pow(10., n / 20);
}
inline int timing(const J &j, const char *key, int fallback) {
  auto n = j.value(key, fallback);
  require(n >= 0 && n <= 60000);
  return n * 48;
}
inline bool usbVolumeReady() {
#ifdef __linux__
  auto uuid = std::getenv("PLAYER_USB_UUID");
  struct stat mount{}, parent{}, marker{};
  if (!uuid || !*uuid || lstat("usb", &parent) || !S_ISDIR(parent.st_mode) ||
      lstat("usb/volume", &mount) || !S_ISDIR(mount.st_mode) ||
      mount.st_dev == parent.st_dev || lstat("usb/device.json", &marker) ||
      !S_ISREG(marker.st_mode) || marker.st_size > 256)
    return false;
  std::ifstream input("usb/device.json");
  auto data = J::parse(input, nullptr, false);
  return data.is_object() && data.contains("uuid") && data["uuid"] == uuid &&
         data.contains("dev") && data["dev"].is_number_unsigned() &&
         data["dev"] == mount.st_dev;
#else
  return false;
#endif
}
inline std::unique_ptr<Program>
prepare(const J &j, const Program *existing = nullptr, bool partial = false) {
  auto p = std::make_unique<Program>();
  bool v2 = j.at("schemaVersion") == 2;
  require((v2 || j.at("schemaVersion") == 1) && j.at("blocks").is_object() &&
          j.at("links").is_array() && j.at("blocks").size() <= 64 &&
          j.at("links").size() <= 256);
  if (v2) {
    p->installation = j.at("installationId").get<std::string>();
    require(!p->installation.empty() && p->installation.size() <= 40);
  }
  require(j.at("revision").is_number_unsigned());
  p->revision = j.at("revision").get<uint64_t>();
  require(p->revision > 0);
  size_t remaining = 256 * 1024 * 1024 / 4;
  std::map<std::string, std::shared_ptr<Source>> prefixes;
  std::map<std::string, std::shared_ptr<Source>> cache;
  std::map<std::string, int> ids;
  for (auto &[key, d] : j.at("blocks").items()) {
    require(!key.empty() && key.size() <= 96 && d.at("tracks").is_array() &&
            (v2 || !d.at("tracks").empty()));
    Block b;
    b.id = key;
    ids[key] = p->blocks.size();
    b.speech = d.at("kind") == "messages";
    require(b.speech || d.at("kind") == "music");
    b.single = b.speech;
    if (v2) {
      require(key.size() <= 5 && key.front() != '0' &&
                  key.find_first_not_of("0123456789") == std::string::npos,
              "PLAYER");
      b.playerId = std::stoi(key);
      require(b.playerId <= 65535, "PLAYER");
      require(d.at("mode") == "playlist" || d.at("mode") == "single");
      b.single = d.at("mode") == "single";
      auto startup = d.value("startup", "stop");
      require(startup == "stop" ||
              (!b.speech && (startup == "restore" || startup == "always" ||
                             startup == "random")));
      require(d.at("tracks").size() <= 4096);
    }
    b.loop = d.value("loop", false);
    b.gain = db(d.value("gainDb", 0.));
    b.mute = d.value("mute", false);
    b.in = timing(d, "inMs", b.speech ? 10 : 2000);
    b.out = timing(d, "outMs", b.speech ? 100 : 3000);
    b.signature = d.at("tracks").dump();
    const Block *same = nullptr;
    if (existing)
      for (auto &prior : existing->blocks)
        if (prior.id == b.id && prior.speech == b.speech &&
            prior.signature == b.signature) {
          same = &prior;
          break;
        }
    std::set<int> seen;
    std::shared_ptr<StreamCatalog> catalog;
    std::map<std::string, std::shared_ptr<Source>> entries;
    for (auto &a : d.at("tracks")) {
      std::string file = a.at("file"), mode = a.value("mode", "mix");
      require(file.size() == 64 && file.find_first_not_of("0123456789abcdef") ==
                                       std::string::npos,
              "FILE");
      require(mode == "mix" || mode == "left" || mode == "right" ||
              mode == "equal");
      auto storage = a.value("storage", "media");
      require(storage == "media" || storage == "ram" || storage == "usb");
      auto late = std::getenv("PLAYER_USB_LATE");
      bool removable = storage == "usb" && late && std::string(late) == "1";
      auto path = storage + (removable ? "/volume/" : "/") + file;
      require(a.at("id").is_number_integer() && a.at("id") > 0 &&
              a.at("id") <= 65535);
      int id = a.at("id");
      require(id > 0 && id <= 65535 && seen.insert(id).second);
      auto available = remaining;
      try {
        if (removable && (!same || a.value("stream", false)))
          require(usbVolumeReady(), "UNAVAILABLE");
        if (!same || (removable && a.value("stream", false)))
          require(!fs::is_symlink(storage) && !fs::is_symlink(path) &&
                      fs::is_regular_file(path),
                  "UNAVAILABLE");
        std::shared_ptr<Source> source;
        uint64_t length = 0;
        if (same && b.tracks.size() < same->tracks.size() &&
            same->tracks[b.tracks.size()].id == id) {
          auto &prior = same->tracks[b.tracks.size()];
          length = prior.length;
          source = prior.source;
          if (a.value("stream", false)) {
            if (entries.emplace(path + mode, source).second) {
              require(source->samples.size() <= remaining, "CACHE_LIMIT");
              remaining -= source->samples.size();
            }
          } else if (!cache.contains(path + mode)) {
            require(length <= remaining, "CACHE_LIMIT");
            remaining -= length;
            cache[path + mode] = source;
          }
        } else if (a.value("stream", false)) {
          length = a.at("frames");
          require(length && length <= uint64_t(48000) * 86400 * 30, "DURATION");
          if (entries.contains(path + mode))
            source = entries.at(path + mode);
          else {
            if (!catalog)
              catalog = std::make_shared<StreamCatalog>(d.at("tracks").size(), b.speech);
            auto &cached = prefixes[path + mode];
            auto item = std::make_shared<PlaylistStream>(
                catalog, b.tracks.size(), path, mode, cached ? &cached->samples : nullptr);
            require(!item->samples.empty(), "DECODE");
            require(item->samples.size() <= remaining, "CACHE_LIMIT");
            remaining -= item->samples.size();
            cached = item;
            source = entries[path + mode] = item;
          }
        } else {
          auto &cached = cache[path + mode];
          if (!cached) {
            cached = std::make_shared<Source>();
            decode(path, mode, [&](const float *data, int n) {
              require(n <= remaining, "CACHE_LIMIT");
              remaining -= n;
              cached->samples.insert(cached->samples.end(), data, data + n);
              return true;
            });
          }
          source = cached;
          length = source->samples.size();
          require(length > 0, "EMPTY");
        }
        float gain = db(a.value("gainDb", 0.));
        if (d.value("normalize", false) && a.contains("lufs") &&
            a["lufs"].is_number() && a.value("truePeak", 0.) > 0) {
          double correction = std::min(
              {12., (b.speech ? -18. : -23.) - a.at("lufs").get<double>(),
               -2. - 20 * std::log10(a.at("truePeak").get<double>())});
          gain *= db(std::max(-24., correction));
        }
        if (source->path.empty())
          source->path = path;
        b.tracks.push_back({id, source, length, gain});
      } catch (const std::runtime_error &) {
        if (!partial)
          throw;
        cache.erase(path + mode);
        remaining = available;
        p->degraded = true;
      }
    }
    if (b.tracks.size() != d.at("tracks").size())
      b.signature.clear();
    p->blocks.push_back(std::move(b));
  }
  std::set<std::pair<int, int>> unique;
  for (auto &a : j.at("links")) {
    int i = ids.at(a.at("block").get<std::string>());
    int c = a.at("output");
    require(c >= 1 && c <= 8 && unique.emplace(i, c).second);
    Link r{i, c - 1};
    r.gain = db(a.value("gainDb", 0.));
    r.mute = a.value("mute", false);
    auto effect = a.value("effect", "OFF");
    if (effect != "OFF") {
      require(!p->blocks[i].speech && (effect == "MUTE" || effect == "DUCK"));
      r.depth = effect == "MUTE" ? 0 : db(a.value("depthDb", -20.), 0);
      r.attack = timing(a, "attackMs", 200);
      r.release = timing(a, "releaseMs", 1500);
      r.hold = timing(a, "holdMs", 300);
      auto add = [&](int s) {
        auto &b = p->blocks[s];
        require(b.speech);
        if (b.tracks.empty())
          return;
        r.triggers |= uint64_t(1) << s;
        if (a.value("before", true))
          b.wait = std::max(b.wait, r.attack);
      };
      if (a.value("trigger", "AUTO") == "MANUAL") {
        for (auto &key : a.at("sources"))
          add(ids.at(key.get<std::string>()));
      } else
        for (auto &other : j.at("links")) {
          int s = ids.at(other.at("block").get<std::string>());
          if (other.at("output") == c && p->blocks[s].speech)
            add(s);
        }
    }
    p->links.push_back(r);
  }
  if (j.contains("outputs")) {
    require(j.at("outputs").size() == 8);
    for (int i = 0; i < 8; i++) {
      auto &a = j.at("outputs").at(i);
      double ceiling = a.value("ceiling", -1.);
      require(ceiling >= -24);
      p->outputs[i] = {db(a.value("gainDb", 0.), 0), a.value("mute", false),
                       a.value("bypass", false), db(ceiling, 0)};
    }
  }
  return p;
}
inline uint32_t crc(const std::string &s) {
  uint32_t v = ~0u;
  for (unsigned char c : s) {
    v ^= c;
    for (int i = 0; i < 8; i++)
      v = (v >> 1) ^ ((v & 1) ? 0xedb88320u : 0u);
  }
  return ~v;
}
inline bool mountedConfig(const std::string &uuid) {
#ifdef __linux__
  auto id = std::getenv("PLAYER_USB_UUID"), dev = std::getenv("PLAYER_USB_DEV");
  struct stat mount{}, local{};
  return id && dev && !uuid.empty() && uuid == id &&
         !lstat("config-volume", &mount) && S_ISDIR(mount.st_mode) &&
         !stat(".", &local) && local.st_dev != mount.st_dev &&
         std::to_string(mount.st_dev) == dev;
#else
  return false;
#endif
}
inline void stage(const J &j, const char *name = "candidate") {
  auto text = J{{"config", j}, {"crc", crc(j.dump())}}.dump();
#ifdef __linux__
  int fd =
      open(name, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW | O_NONBLOCK, 0600);
  auto f = fd < 0 ? nullptr : fdopen(fd, "wb");
  if (!f && fd >= 0)
    close(fd);
#else
  auto f = fopen(name, "wb");
#endif
  require(f, "WRITE");
  bool ok = fwrite(text.data(), 1, text.size(), f) == text.size() && !fflush(f);
#ifdef __linux__
  ok = ok && !fsync(fileno(f));
#else
  ok = ok && !_commit(_fileno(f));
#endif
  require(!fclose(f) && ok, "WRITE");
}
inline void commit(bool retain = true, fs::path dir = ".") {
  if (retain && fs::exists(dir / "active")) {
    require(fs::is_regular_file(fs::symlink_status(dir / "active")), "WRITE");
    fs::remove(dir / "backup.tmp");
    fs::copy_file(dir / "active", dir / "backup.tmp");
    fs::rename(dir / "backup.tmp", dir / "previous");
  }
  fs::rename(dir / "candidate", dir / "active");
#ifdef __linux__
  int fd = open(dir.c_str(), O_DIRECTORY | O_RDONLY);
  if (fd >= 0) {
    fsync(fd);
    close(fd);
  }
#endif
}
inline J readConfig(const char *path) {
  require(fs::is_regular_file(fs::symlink_status(path)) &&
          fs::file_size(path) <= 4194304);
  std::ifstream f(path);
  auto doc = J::parse(f);
  auto j = doc.at("config");
  require(doc.at("crc") == crc(j.dump()), "CRC");
  return j;
}
} // namespace player
