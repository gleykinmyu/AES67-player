#!/bin/bash
set -eu
ffmpeg -v error -y -stream_loop 449 -i inputs/music0.flac -c:a flac inputs/musicHour.flac
