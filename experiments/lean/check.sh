#!/bin/sh
set -eu
mkdir -p build/lean-experiment
cd experiments/lean
export LEAN_PATH="../../build/lean-experiment"
lean --version | grep 'version 4.28.0,'
lean -o "$LEAN_PATH/Contraction.olean" Contraction.lean
lean Euler.lean
