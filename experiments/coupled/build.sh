#!/bin/sh
set -eu
mkdir -p build
if [ "$(uname)" = Darwin ]; then
    omp=$(brew --prefix libomp)
    set -- -Xpreprocessor -fopenmp "-I$omp/include" "-L$omp/lib" "-Wl,-rpath,$omp/lib" -lomp
else
    set -- -fopenmp
fi
"${CXX:-c++}" -std=c++17 -O3 -ffp-contract=fast -shared -fPIC experiments/coupled/adding.cpp "$@" -o build/coupled-adding.so
"${CXX:-c++}" -std=c++17 -O3 -shared -fPIC experiments/coupled/transport.cpp -o build/coupled-transport.so
sed 's/constexpr int M = 12;/constexpr int M = 16;/' experiments/coupled/adding.cpp >build/coupled-large.cpp
"${CXX:-c++}" -std=c++17 -O3 -ffp-contract=fast -shared -fPIC build/coupled-large.cpp "$@" -o build/coupled-large.so
