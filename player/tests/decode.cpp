#include "media.hpp"
#include <cassert>
#include <iostream>
int main(int argc, char **argv) {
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
