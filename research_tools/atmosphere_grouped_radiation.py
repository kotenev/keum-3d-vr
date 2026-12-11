"""Memory-bounded exact spherical paths, grouped across spectral ordinates.

Uses the unchanged v2.2 equations and phase quadrature. Wavelengths sharing an
optical subgrid use one shell geometry calculation and a matrix multiplication.
Geometry is evaluated in blocks of at most 512 points, avoiding quadratic-sized
simultaneous work arrays. No extinction, source, angle or tolerance is truncated.
"""
from __future__ import annotations

from collections import defaultdict
import hashlib
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from numpy.polynomial.legendre import leggauss
from labs.concave.advanced import coupled, radiation
from . import atmosphere_batched_radiation as batched

ResearchExperiment = batched.ResearchExperiment
POINT_BLOCK_SIZE = 512
MAX_PHASE_CACHE_BYTES = 64*1024*1024


def _paths(points, edges, zenith, radius):
    """Original positive-ray interval equations, evaluated on a bounded block."""
    mu0=math.cos(math.radians(zenith));radii=radius+edges
    r=radius+points[:,None]
    impact=r*r*(1-mu0*mu0)
    root=np.sqrt(np.maximum(0.,radii[None,:]**2-impact))
    if mu0 >= 0:
        # For upward rays, lower intersections are zero; all shell outer
        # intersections lie before the top endpoint. This is the exact reduced
        # form of the original interval intersection, with the same subtraction.
        upper=np.maximum(0.,-r*mu0+root)
        lengths=upper[:,1:]-upper[:,:-1]
        shadow=np.zeros(len(points),dtype=bool)
    else:
        end=-r*mu0+np.sqrt(np.maximum(0.,radii[-1]*radii[-1]-impact))
        disc=radii[None,:]**2-impact
        lower=np.where(disc>0,np.maximum(0.,-r*mu0-root),0.)
        upper=np.where(disc>0,np.minimum(end,-r*mu0+root),0.)
        a,b=lower[:,1:],upper[:,1:];c,d=lower[:,:-1],upper[:,:-1]
        lengths=np.maximum(0.,b-a)-np.maximum(0.,np.minimum(b,d)-np.maximum(a,c))
        shadow=(impact[:,0]<radii[0]*radii[0])
    return lengths,shadow


def spherical_direct_transmittance(z_m,z_edges_m,extinction_m_inv,solar_zenith_deg,
                                   earth_radius_m=6371000.):
    edges=np.asarray(z_edges_m,float);points=np.atleast_1d(np.asarray(z_m,float));beta=np.asarray(extinction_m_inv,float)
    radii=earth_radius_m+edges
    if (edges.ndim!=1 or len(edges)<2 or not np.isfinite(edges).all() or np.any(np.diff(edges)<=0)
        or beta.ndim<1 or beta.shape[0]!=len(edges)-1 or not np.isfinite(beta).all() or np.any(beta<0)
        or not math.isfinite(earth_radius_m) or earth_radius_m<=0 or not np.isfinite(radii).all()
        or np.any(radii<=0) or points.ndim!=1 or not np.isfinite(points).all()
        or not 0<=solar_zenith_deg<=180 or np.any(points<edges[0]) or np.any(points>edges[-1])):
        # Use the original error contract, including finite-radius overflow.
        return radiation.spherical_direct_transmittance(z_m,z_edges_m,extinction_m_inv,solar_zenith_deg,earth_radius_m)
    result=np.empty((len(points),)+beta.shape[1:])
    for start in range(0,len(points),POINT_BLOCK_SIZE):
        lengths,shadow=_paths(points[start:start+POINT_BLOCK_SIZE],edges,solar_zenith_deg,earth_radius_m)
        values=np.exp(-np.tensordot(lengths,beta,axes=1));values[shadow]=0.
        result[start:start+len(values)]=values
    return result


def _redistribution(mu,weights,mu0,phase,g,moments=None,phase_function=None):
    if phase_function is not None and getattr(phase_function,'__closure__',None):
        cached=next((c.cell_contents for c in phase_function.__closure__
            if isinstance(c.cell_contents,batched._PhaseCache)),None)
        if cached is not None:
            estimate=cached.layers*cached.waves*(len(mu)**2+len(mu)+1)*8
            if estimate>MAX_PHASE_CACHE_BYTES:
                return radiation._redistribution(mu,weights,mu0,phase,g,moments,phase_function)
            if len(cached.quadratures)>1:
                newest=next(reversed(cached.quadratures))
                cached.quadratures={newest:cached.quadratures[newest]}
    return batched._redistribution(mu,weights,mu0,phase,g,moments,phase_function)


_kernel=batched._bind(batched._solve_wavelength,_redistribution=_redistribution)


def solve_column(**kwargs):
    if kwargs.get('direct_geometry','plane_parallel')!='spherical':
        return batched._bind(radiation.solve_column,_solve_wavelength=_kernel)(**kwargs)
    edges=np.asarray(kwargs['z_edges_m'],float);waves=np.asarray(kwargs['wavelengths_nm'],float)
    nz,nw=len(edges)-1,len(waves)
    absorption=radiation._array(kwargs['absorption_m_inv'],(nz,nw),'absorption_m_inv')
    scattering=radiation._array(kwargs['scattering_m_inv'],(nz,nw),'scattering_m_inv')
    extinction=absorption+scattering;dz=np.diff(edges)
    zenith=kwargs['solar_zenith_deg'];radius=kwargs.get('earth_radius_m',6371000.)
    maximum=kwargs.get('max_layer_optical_depth',.5);submax=kwargs.get('max_subdivisions',64)
    if (not np.isfinite(edges).all() or np.any(dz<=0) or not np.isfinite(radius+edges).all()
        or not 0<=zenith<=180 or not np.isfinite(maximum) or maximum<=0
        or int(submax)!=submax or not 1<=submax<=512):
        return radiation.solve_column(**kwargs)
    divisions=np.maximum(1,np.minimum(submax,np.ceil(extinction*dz[:,None]/maximum))).astype(int)
    groups=defaultdict(list)
    for wave in range(nw):groups[tuple(divisions[:,wave])].append(wave)
    nodes,_=leggauss(8)
    mu0=math.cos(math.radians(zenith))
    shadow_height=None
    if mu0<0 and abs(mu0)<1:
        shadow_height=(radius+edges[0])/math.sqrt(1-mu0*mu0)-radius
    lookup={}
    for subdivision,indices in groups.items():
        parts=[]
        for i,count in enumerate(subdivision):
            points=np.linspace(edges[i],edges[i+1],count+1)
            if shadow_height is not None and edges[i]<shadow_height<edges[i+1]:
                points=np.unique(np.r_[points,shadow_height])
            parts.append(points[:-1])
        subedges=np.concatenate(parts+[edges[-1:]])
        subdz=np.diff(subedges)
        positions=((subedges[:-1,None]+subedges[1:,None])/2+subdz[:,None]*nodes[None,:]/2).ravel()
        values=spherical_direct_transmittance(positions,edges,extinction[:,indices],zenith,radius)
        boundaries=spherical_direct_transmittance(subedges,edges,extinction[:,indices],zenith,radius)
        position_key=positions.tobytes();boundary_key=subedges.tobytes()
        for j,wave in enumerate(indices):
            beta_key=extinction[:,wave].tobytes()
            lookup[(position_key,beta_key)]=values[:,j]
            lookup[(boundary_key,beta_key)]=boundaries[:,j]
    def direct(points,grid,beta,angle,earth_radius_m=6371000.):
        key=(np.asarray(points,float).tobytes(),np.asarray(beta,float).tobytes())
        if angle==zenith and earth_radius_m==radius and np.array_equal(grid,edges) and key in lookup:
            return lookup[key].copy()
        return spherical_direct_transmittance(points,grid,beta,angle,earth_radius_m)
    solver=batched._bind(radiation.solve_column,_solve_wavelength=_kernel,
                        spherical_direct_transmittance=direct)
    return solver(**kwargs)


def _radiation_state(*args,**kwargs):
    return batched._bind(coupled._radiation_state,build_optics=batched.build_optics,
        radiation=SimpleNamespace(solve_column=solve_column))(*args,**kwargs)


def run_experiment(value,*,progress=None):
    config=value if isinstance(value,ResearchExperiment) else ResearchExperiment.from_dict(value)
    result=batched._bind(coupled.run_experiment,_radiation_state=_radiation_state)(config,progress=progress)
    result['execution_backend']={'name':'grouped_spectral_paths.v1','source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'batched_kernel_sha256':hashlib.sha256(Path(batched.__file__).read_bytes()).hexdigest(),
        'physical_algorithm_changed':False,'independent_physical_validation':False,
        'maximum_geometry_points_per_block':POINT_BLOCK_SIZE,'phase_quadrature_cache_bytes_per_key':MAX_PHASE_CACHE_BYTES}
    return result
