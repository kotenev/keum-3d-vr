#!/bin/sh
set -eu
mkdir -p build
if [ "$(uname)" = Darwin ]; then
    omp=$(brew --prefix libomp)
    set -- -Xpreprocessor -fopenmp "-I$omp/include" "-L$omp/lib" "-Wl,-rpath,$omp/lib" -lomp
else
    set -- -fopenmp
fi
"${CXX:-c++}" -std=c++17 -O3 -ffp-contract=off -shared -fPIC experiments/persistent/neutral.cpp "$@" -o "build/persistent-$$.so"
mv "build/persistent-$$.so" build/persistent.so
