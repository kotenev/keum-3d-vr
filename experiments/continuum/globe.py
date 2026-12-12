"""Rotating thin shell, hydrostatic dry primitive-equation experiment in pressure layers."""
from pathlib import Path
import json
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import factorized
from . import ROOT, sha, save
from .medium import FIT

R = 6370998.
DAY = 86400.
CP = 1004.
G = 9.80665
RD = 287.
CASES = {"exterior":("outside",16,300.),"interior":("inside",16,300.),
         "inverse":("inverse",16,300.),"inverse_fine":("inverse",24,150.),
         "inverse_step":("inverse",16,150.)}


class Shell:
    def __init__(self,n):
        self.n = n
        self.d = np.pi/n
        self.lat = ((np.arange(n)+.5)*self.d-np.pi/2)[:,None]
        self.lon = ((np.arange(2*n)+.5)*self.d-np.pi)[None,:]
        self.dx = R*self.d*np.cos(self.lat)
        self.dy = R*self.d
        self.east = self.dy
        self.north = R*self.d*np.cos(self.lat+self.d/2)
        self.north[-1]=0.
        self.area = R*R*self.d*(np.sin(self.lat+self.d/2)-np.sin(self.lat-self.d/2))
        self.f = 2*7.292115e-5*np.sin(self.lat)
        self.q = json.loads(FIT.read_bytes())["kq"][1]
        ids = np.arange(2*n*n).reshape(n,2*n)
        left,right,value = [],[],[]
        for axis,weight in ((1,self.east/self.dx),(0,self.north/self.dy)):
            a,b = ids.ravel(),np.roll(ids,-1,axis).ravel()
            k = np.broadcast_to(weight,ids.shape).ravel()
            left.extend([a,a,b,b])
            right.extend([a,b,a,b])
            value.extend([k,-k,-k,k])
        lap = coo_matrix((np.concatenate(value),(np.concatenate(left),np.concatenate(right)))).tocsc()
        self.poisson = factorized(lap[1:,1:])

    def mean(self,x):
        return np.sum(x*self.area,axis=(-2,-1))/(4*np.pi*R*R)

    def gradient(self,x):
        north = (np.roll(x,-1,-2)-x)/self.dy
        north[...,-1,:]=0.
        return (np.roll(x,-1,-1)-x)/self.dx,north

    def divergence(self,e,n):
        return (e-np.roll(e,1,-1)+n-np.roll(n,1,-2))/self.area

    def project(self,u,v):
        v[:,-1]=0.
        d = self.divergence(u.mean(0)*self.east,v.mean(0)*self.north)
        pressure = np.zeros_like(d)
        pressure.flat[1:] = self.poisson((-d*self.area).ravel()[1:])
        x,y = self.gradient(pressure)
        return u-x,v-y

    def sun(self,seconds,kind):
        mu = np.cos(self.lat)*np.cos(self.lon+2*np.pi*seconds/DAY)
        if kind=="outside":
            raw = np.maximum(0.,mu)
        elif kind=="inside":
            q = .57*17/29
            raw = (1-q*mu)/(1+q*q-2*q*mu)**1.5
        elif kind=="inverse":
            q = self.q
            raw = np.maximum(0.,mu-q)/(1+q*q-2*q*mu)**1.5
        else:
            raise ValueError(kind)
        return 1361./4*raw/self.mean(raw)

    def transport(self,x,u,v,w):
        def donor(value,axis):
            return value*np.where(value>0,x,np.roll(x,-1,axis))
        fx,fy = donor(u*self.east,-1),donor(v*self.north,-2)
        fz = donor(w,0)
        return -self.divergence(fx,fy)-fz+np.roll(fz,1,0)


def simulate(kind,n,dt):
    grid = Shell(n)
    layers = n//2
    edges = np.linspace(100000.,20000.,layers+1)
    dp = edges[0]-edges[1]
    pressure = .5*(edges[:-1]+edges[1:])[:,None,None]
    exner = (pressure/1e5)**(RD/CP)
    ref = 288.*(pressure/1e5)**.175
    thickness = np.log(edges[:-1]/edges[1:])[:,None,None]
    heating = np.exp(-(1.e5-pressure)/16000.)
    heating /= heating.sum()
    zero = np.zeros((layers,n,2*n))
    theta,u,v = ref/exner+zero,zero.copy(),zero.copy()
    history,frames = [],[]
    maximum=0.
    leakage=0.
    def rhs(state,now):
        nonlocal maximum,leakage
        theta,u,v = state
        temp = theta*exner
        div = grid.divergence(u*grid.east,v*grid.north)
        # w is the upward mass flux divided by the equal mass of one layer.
        w = -np.cumsum(div,axis=0)
        leakage=max(leakage,float(abs(w[-1]).max()))
        w[-1]=0.
        cfl = dt*((np.maximum(u,0)+np.maximum(-np.roll(u,1,-1),0))*grid.east/grid.area
                 +(np.maximum(v,0)*grid.north+np.maximum(-np.roll(v*grid.north,1,-2),0))/grid.area
                 +np.maximum(w,0)+np.maximum(-np.roll(w,1,0),0))
        maximum=max(maximum,float(cfl.max()))
        if not maximum<.8:
            raise ArithmeticError(("advective CFL",maximum))
        us = .5*(u+np.roll(u,1,-1))
        vs = .5*(v+np.roll(v,1,-2))
        rotation = grid.f+us*np.tan(grid.lat)/R
        du = grid.transport(us,u,v,w)+rotation*vs
        dv = grid.transport(vs,u,v,w)-rotation*us
        dz = RD*(temp-ref)*thickness
        px,py = grid.gradient(np.cumsum(dz,axis=0)-.5*dz)
        drag = 1/(5*DAY)+heating/DAY
        du = .5*(du+np.roll(du,-1,-1))-px-drag*u
        dv = .5*(dv+np.roll(dv,-1,-2))-py-drag*v
        du,dv = grid.project(du,dv)
        net = .7*(grid.sun(now,kind)-1361./4)
        thermal = heating*net*G/(CP*dp)-(temp-ref)/(4*DAY)
        return (grid.transport(theta,u,v,w)+thermal/exner,du,dv),w
    for step in range(round(2*DAY/dt)+1):
        now=dt*step
        state=(theta,u,v)
        a,w = rhs(state,now)
        if now%10800==0:
            wind = np.hypot(u,v)
            history.append(dict(time_s=now,peak_wind=float(wind.max()),
                 rms_wind=float(np.sqrt(grid.mean(wind**2).mean())),
                 peak_omega_Pa_s=float(abs(w*dp).max()),temp_range_K=float(np.ptp(theta[0]*exner[0])),
                 night_fraction=float(grid.mean(grid.sun(now,kind)==0))))
            frames.append(np.array([theta*exner,u,v,-dp*w],dtype=np.float32))
        if now==2*DAY:
            break
        trial = tuple(x+dt*y for x,y in zip(state,a))
        b,_ = rhs(trial,now+dt)
        theta,u,v = [x+.5*dt*(y+z) for x,y,z in zip(state,a,b)]
    if not (leakage<1.e-12 and np.isfinite(theta).all() and (theta*exner).min()>100):
        raise ArithmeticError("Lid leakage or invalid temperature")
    return dict(model=kind,dt=dt,n=n,history=history,max_cfl=maximum,
                lid_residual_s1=leakage,pressure_Pa=pressure.ravel().tolist()),frames


if __name__=="__main__":
    folder=ROOT/"globe"
    folder.mkdir(exist_ok=True,parents=True)
    for name,args in CASES.items():
        result,frames=simulate(*args)
        path=folder/(name+".npz")
        with path.open("xb") as f:
            np.savez_compressed(f,frames=frames,fields=["T","u","v","omega"])
        save(folder/(name+".json"),dict(result,fields_sha256=sha(path.read_bytes()),
             code=sha(Path(__file__).read_bytes())))
        print(name,result["history"][-1],flush=True)
