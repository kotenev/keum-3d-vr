"""One more height doubling and a paired time refinement of the surface intervention."""

from concurrent.futures import ProcessPoolExecutor

from . import ROOT, cloud, fast, surface

FOLDER = ROOT / "half_step"
EXTRA = (4, 320, 900, 24)


def half(task):
    kind, case = task

    class Trial(surface.Uptake):
        def transfer(self, mu, cloudy):
            self.before_chemistry = self.ozone()
            return fast.transfer(self, mu, cloudy)

    surface.run((kind, case, 7, 450, FOLDER), Trial)


if __name__ == "__main__":
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(cloud.run, [(EXTRA, k) for k in surface.KINDS]))
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(half, [(k, c) for c in surface.CASES for k in surface.KINDS]))
