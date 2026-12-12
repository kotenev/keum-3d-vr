#!/bin/sh
set -eu
dest=build/profile-lean
mkdir -p "$dest"
export LEAN_PATH="$dest"
lean --version | grep 'version 4.28.0,' > "$dest/proof.log"
lean -o "$dest/Profile.olean" experiments/lean/Profile.lean >> "$dest/proof.log"
lean experiments/lean/Score.lean >> "$dest/proof.log"
if grep -q 'sorryAx' "$dest/proof.log"; then exit 1; fi
lean --run experiments/lean/Score.lean "${1:-data/ozone_profiles_2026-12-12/models/predictions.txt}" > "$dest/score.log"
grep '^bu' "$dest/score.log" > "$dest/flights.txt"
