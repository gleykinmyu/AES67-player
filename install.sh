#!/bin/bash
set -eu
cd "$(dirname "$0")"
./audioctl check
exec ./audioctl install
