#include "media.hpp"
#include <cassert>
#include <iostream>
int main(int argc, char **argv) {
  std::vector<float> pcm;
  player::decode(argv[1], "mix", [&](auto p, int n) {
    pcm.insert(pcm.end(), p, p + n);
    return true;
  });
  assert(pcm.size() == 144000);
  player::Stream stream(argv[1], "mix");
  for (int i = 0; i < pcm.size(); i++) {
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
