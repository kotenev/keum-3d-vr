"""Physical costs of an inverse-square radial phase index, without refitting radiometry."""
import json
from pathlib import Path
import numpy as np
from scipy.constants import c, e, m_e, epsilon_0
from scipy.optimize import brentq
from experiments.concavity.refraction import index
from experiments.concavity.trajectory import bent
from . import ROOT, sha, save

FIT = Path("data/concavity_2026-12-12/holdout/fit.json")
R = 6370998.
RED = 633.
N0 = index(101.325,20.,50.)


def dielectric(x, wavelength, resonance, damping=0.):
    """x=r/r_observer. Relative damping is gamma/omega0, lengths in nm."""
    strength = ((N0/x**2)**2-1)*(1-(resonance/RED)**2)
    y = resonance/wavelength
    return 1+strength/(1-y*y-1j*damping*y)


def shoot(q,theta,wavelength,resonance,nodes=192):
    """Monotone branch. Integrate the Bouguer ray in log radius."""
    points, weights = np.polynomial.legendre.leggauss(nodes)
    x = q**((1-points)/2)
    weights *= -.5*np.log(q)
    phase = np.sqrt(dielectric(x,wavelength,resonance).real)
    wall = np.sqrt(dielectric(1.,wavelength,resonance).real)
    def angle(b):
        return weights@(b/np.sqrt((phase*x)**2-b*b))
    b = brentq(lambda p: angle(p)-theta,0.,wall*(1-1.e-12),xtol=1.e-14)
    ds = R*x*weights/np.sqrt(1-(b/(phase*x))**2)
    elevation = np.rad2deg(np.arccos(b/wall))
    # First derivative of Im(n) at zero damping.
    y = resonance/wavelength
    derivative = (phase**2-1)*y/(2*phase*(1-y*y))
    limit = wavelength*1.e-9/(4*np.pi*(ds@derivative))
    index_complex = np.sqrt(dielectric(x,wavelength,resonance,limit))
    optical_depth = 4*np.pi*(ds@index_complex.imag)/(wavelength*1.e-9)
    group = phase+(phase**2-1)*y*y/(phase*(1-y*y))
    return dict(angle_deg=float(elevation),length_km=ds.sum()/1000,phase_path_km=ds@phase/1000,
                group_time_s=ds@group/c,damping_at_unit_depth=limit,depth_check=optical_depth)


def lorentz_lorenz(n):
    return (n*n-1)/(n*n+2)


def required_electrons(q,wave_nm):
    # Hold the source index at unity, changing only the common normalization.
    omega = 2*np.pi*c/(wave_nm*1.e-9)
    return (1-q**4)*m_e*epsilon_0*omega**2/e**2


def run():
    k,q = json.loads(FIT.read_bytes())["kq"]
    if abs(k-1)>1.e-10:
        raise ValueError("Inverse-square assumption changed")
    by_height = []
    for km in (0.,.1,1.,10.,120.,1000.,R*(1-q)/1000):
        n = N0/(1-1000*km/R)**2
        by_height.append(dict(km=km,n=n,epsilon=n**2,
                         density_factor=lorentz_lorenz(n)/lorentz_lorenz(N0)))
    rays = []
    for resonance in (80.,150.,250.):
        for center in (20.,55.,75.):
            theta = np.deg2rad(center)
            colors = {str(w):shoot(q,theta,w,resonance) for w in (450,550,633,700)}
            red = colors["633"]
            target = np.rad2deg(np.arcsin(bent(np.cos(theta),1.,q)))
            expected = N0*R*np.hypot(np.cos(theta)-1/q,np.sin(theta))/1000
            error=abs(target-red["angle_deg"])
            if error>1.e-7 or abs(expected-red["phase_path_km"])>1.e-5:
                raise ArithmeticError("Inversion identity")
            rays.append(dict(resonance_nm=resonance,central_deg=center,colors=colors,
                    separation_arcmin=60*(colors["450"]["angle_deg"]-colors["700"]["angle_deg"]),
                    red_error_deg=error))
    measured = json.loads((ROOT/"plasma/secondary.json").read_bytes())
    peak = max(measured["species"]["e"])
    needed = required_electrons(q,633.)
    return dict(fit=sha(FIT.read_bytes()),q=q,wall_index=N0,gradient_per_km=2000*N0/R,
                profiles=by_height,rays=rays,plasma_required_m3=needed,model_peak_m3=peak,
                plasma_ratio=needed/peak,plasma_cutoff_nm=633./np.sqrt(1-q**4))


if __name__=="__main__":
    save(ROOT/"medium.json",run())
