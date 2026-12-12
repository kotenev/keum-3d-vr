#!/bin/sh
set -eu
sh experiments/persistent/build.sh
if [ "$(uname)" = Darwin ]; then
    omp=$(brew --prefix libomp)
    set -- -Xpreprocessor -fopenmp "-I$omp/include" "-L$omp/lib" "-Wl,-rpath,$omp/lib" -lomp
else
    set -- -fopenmp
fi
"${CXX:-c++}" -std=c++17 -O3 -ffp-contract=off -shared -fPIC experiments/trajectory/transfer.cpp "$@" -o "build/trajectory-$$.so"
mv "build/trajectory-$$.so" build/trajectory.so
