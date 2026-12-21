#!/bin/bash
set -eu
mkdir -p work
if [ ! -s work/miniaudio.h ]; then
  curl -fLsS https://raw.githubusercontent.com/mackron/miniaudio/0.11.23/miniaudio.h -o work/miniaudio.h
fi
echo '7e4f3f13c8fe66df2080ac3dd12a89193e3c2463cb7f067c798abd7331cd8ee6  work/miniaudio.h' | sha256sum -c
if [ ! -f work/ma.o ]; then
  gcc -O2 -DMA_IMPLEMENTATION -x c -c work/miniaudio.h -o work/ma.o
fi
g++ -O2 -std=c++17 -Iwork miniaudio/main.cpp work/ma.o -lm -ldl -pthread -o work/ma
g++ -O2 -std=c++17 gstreamer/main.cpp $(pkg-config --cflags --libs gstreamer-app-1.0) -o work/gst
g++ -O2 common/null.cpp -lasound -o work/null
