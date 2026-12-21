#!/bin/bash
set -eu
cd /tmp/lab
if [ ! -d work/miniaudio ]; then
 tar -C /tmp/src --exclude=.git -cf - work | tar xf -
fi
tar -C /tmp/src --exclude=work --exclude=results --exclude=__pycache__ -cf - . | tar xf -
mkdir -p results inputs
if [ -e /tmp/src/work/matplotlibrc ];then export MATPLOTLIBRC=/tmp/src/work;fi
