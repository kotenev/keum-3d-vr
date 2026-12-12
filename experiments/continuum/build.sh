#!/bin/sh
set -eu
mkdir -p build
if [ "$(uname)" = Darwin ]; then
    omp=$(brew --prefix libomp)
    set -- -Xpreprocessor -fopenmp "-I$omp/include" "-L$omp/lib" "-Wl,-rpath,$omp/lib" -lomp
else
    set -- -fopenmp
fi
"${CXX:-c++}" -std=c++17 -O3 -ffp-contract=fast -shared -fPIC experiments/continuum/sweep.cpp "$@" -o build/column-sweep.so
