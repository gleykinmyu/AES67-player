#!/bin/bash
set -eu
ulimit -c 0
export OPENBLAS_NUM_THREADS=1
bash scripts/build.sh
bash scripts/versions.sh
python3 generators/files.py --long
bash scripts/hour.sh
release/test >results/tests.json
release/probe >results/control.json
python3 analyzers/files.py
python3 analyzers/dsp.py
python3 analyzers/automation.py
bash benchmarks/load.sh 12
bash benchmarks/suite.sh release 2000
bash scripts/build.sh debug Debug
bash benchmarks/suite.sh debug 500
bash scripts/instrument.sh
python3 tests/verify.py results
