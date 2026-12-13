# Lunar reference data

- [Colmenares, N., Battat, J. B. R., Gonzales, D. P., Murphy, T. W. Jr., & Sabhlok, S. (2023), APOLLO, Zenodo](https://doi.org/10.5281/zenodo.7818557), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
  [APOLLO_2006_2020.np](https://zenodo.org/records/7818557/files/APOLLO_2006_2020.np) is unchanged. MD5 d8923c930f93aea9dfc9eabeb928295a.
  [UCSD field definitions](https://tmurphy.physics.ucsd.edu/apollo/norm_pts.html).
- [NASA’s Scientific Visualization Studio, Ernie Wright, Moon Phase and Libration, 2020](https://svs.gsfc.nasa.gov/4768/).
  [Hourly ephemeris](https://svs.gsfc.nasa.gov/vis/a000000/a004700/a004768/mooninfo_2020.txt) compressed with gzip. The terminal 2021 timestamp is excluded from the mean.

Run `python3 -m labs.concave.lunar_check --check` to verify the uncompressed SHA-256 digests and reproduce the derived summary in `demos/lunar-data.mjs`.
