#pragma once
#ifdef _WIN32
#define NOMINMAX
#include <winsock2.h>
#include <ws2tcpip.h>
using Socket = SOCKET;
#else
#include <fcntl.h>
#include <signal.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>
using Socket = int;
#define closesocket close
#endif
#include "config.hpp"
namespace player {
struct Server {
  Socket fd;
  std::string key;
  explicit Server(bool stop = false) {
#ifdef _WIN32
    WSADATA data;
    require(WSAStartup(MAKEWORD(2, 2), &data) == 0);
    require(getenv("PLAYER_KEY") && getenv("PLAYER_PORT"), "TEST_ENDPOINT");
    key = getenv("PLAYER_KEY");
    require(key.size() >= 24);
    sockaddr_in a{};
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    a.sin_port = stop ? 0 : htons(std::stoi(getenv("PLAYER_PORT")));
    fd = socket(AF_INET, SOCK_STREAM, 0);
#else
    signal(SIGPIPE, SIG_IGN);
    umask(0077);
    int guard = open(stop ? "stop.lock" : "runtime.lock", O_CREAT | O_RDWR, 0600);
    require(guard >= 0 && flock(guard, LOCK_EX | LOCK_NB) == 0,
            "ALREADY_RUNNING");
    sockaddr_un a{};
    a.sun_family = AF_UNIX;
    strcpy(a.sun_path, stop ? "stop.sock" : "runtime.sock");
    unlink(a.sun_path);
    fd = socket(AF_UNIX, SOCK_STREAM, 0);
#endif
    require(::bind(fd, (sockaddr *)&a, sizeof(a)) == 0 && listen(fd, 16) == 0,
            "BIND");
#ifdef _WIN32
    if (stop) {
      int size = sizeof(a);
      require(getsockname(fd, (sockaddr *)&a, &size) == 0);
      std::ofstream port("stop.port");
      port << ntohs(a.sin_port);
      require(port.good());
    }
#endif
  }
  template <class F, class Idle> void serve(F fn, Idle idle) {
    for (;;) {
      idle();
      fd_set inputSet;
      FD_ZERO(&inputSet);
      FD_SET(fd, &inputSet);
      timeval interval{0, 20000};
      if (select(static_cast<int>(fd) + 1, &inputSet, nullptr, nullptr,
                 &interval) <= 0)
        continue;
      auto peer = accept(fd, nullptr, nullptr);
      const auto accepted = std::chrono::steady_clock::now();
      if (peer == Socket(-1))
        continue;
#ifdef _WIN32
      DWORD timeout = 2000;
#else
      timeval timeout{2, 0};
#endif
      for (int op : {SO_RCVTIMEO, SO_SNDTIMEO})
        setsockopt(peer, SOL_SOCKET, op, (char *)&timeout, sizeof(timeout));
      std::string input;
      char buf[8192];
      J result;
      try {
        while (input.size() < 2 * 1024 * 1024) {
          int n = recv(peer, buf, sizeof(buf), 0);
          require(n > 0, "READ");
          input.append(buf, n);
          if (input.back() == '\n')
            break;
        }
        require(input.size() <= 2 * 1024 * 1024, "SIZE");
        auto j = J::parse(input);
        require(j.at("version") == 1 && j.value("key", "") == key, "PROTOCOL");
        result = fn(j, accepted);
        result["version"] = 1;
      } catch (const J::exception &) {
        result = {{"error", "SCHEMA"}};
      } catch (const std::runtime_error &e) {
        std::string msg = e.what();
        result = {
            {"error", msg.find_first_not_of("ABCDEFGHIJKLMNOPQRSTUVWXYZ_") ==
                              std::string::npos
                          ? msg
                          : "IO"}};
      } catch (...) {
        result = {{"error", "INVALID"}};
      }
      auto out = result.dump() + "\n";
      for (size_t i = 0; i < out.size();) {
        int n = send(peer, out.data() + i, out.size() - i, 0);
        if (n <= 0)
          break;
        i += n;
      }
      closesocket(peer);
    }
  }
};
} // namespace player
