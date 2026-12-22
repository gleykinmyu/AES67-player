#include "media.hpp"
#include <cassert>
#include <iostream>
#include <fstream>
int main(int argc, char **argv) {
  if (argc >= 3 && std::string_view(argv[2]) == "long") {
    float reference[120];
    if (argc == 4) {
      std::ifstream file(argv[3]);
      for (auto &value : reference)
        assert(file >> value);
    } else {
      for (int i = 0; i < 120; ++i)
        reference[i] = (i + 1) / 256.f;
    }
    player::Stream stream(argv[1], "mix");
    for (int minute : {0, 110, 1, 119, 60, 0}) {
      auto start = std::chrono::steady_clock::now();
      float x = 0;
      while (!stream.read(uint64_t(minute) * 60 * 48000 + 12000, x)) {
        assert(std::chrono::steady_clock::now() - start < std::chrono::seconds(2));
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
      }
      std::cerr << minute << ' ' << stream.w->decoded << std::endl;
      assert(stream.w->decoded < 20 * 48000);
      std::cerr << x << ' ' << reference[minute] << std::endl;
      assert(std::abs(x - reference[minute]) < .0001f);
    }
    return 0;
  }
  std::vector<float> pcm;
  player::decode(argv[1], "mix", [&](auto p, int n) {
    pcm.insert(pcm.end(), p, p + n);
    return true;
  });
  assert(pcm.size() == (argc > 2 ? std::stoull(argv[2]) : 144000));
  player::Stream stream(argv[1], "mix");
  for (int start : {0, 17000, 0})
    for (int i = start; i < pcm.size(); i++) {
      float x;
      int tries = 0;
      while (!stream.read(i, x)) {
        assert(++tries < 500);
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
      }
      assert(x == pcm[i]);
    }
  std::cout << "PASS stream boundary " << pcm.size() << " frames\n";
}
