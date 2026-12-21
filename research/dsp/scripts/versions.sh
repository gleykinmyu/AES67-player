#!/bin/bash
set -eu
mkdir -p results
{
 uname -smr
 g++ --version | head -1
 cmake --version | head -1
 ffmpeg -version | head -1
 for lib in libavcodec libavutil libswresample libavformat alsa sqlite3;do echo "$lib $(pkg-config --modversion "$lib")";done
 python3 -c 'import sys,numpy;print(sys.version.split()[0],"numpy",numpy.__version__)'
 python3 -c 'import scipy,matplotlib;print("scipy",scipy.__version__,"matplotlib",matplotlib.__version__)' 2>/dev/null || :
 espeak-ng --version|cut -d" " -f1-5|sed "s/ *$//"
} >results/versions.txt
