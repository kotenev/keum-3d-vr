"""Independent numerical/observational acceptance utilities; no model fitting."""
import math
import statistics
import hashlib
from pathlib import Path

def convergence(h, q, tolerance=0.01):
    """Three equally refined grids, ordered coarse to fine. GCI is conditional."""
    if len(h)!=3 or len(q)!=3 or not all(math.isfinite(x) for x in (*h,*q,tolerance)):
        raise ValueError("three finite grids and values required")
    if not h[0]>h[1]>h[2]>0 or not 0<tolerance<1:
        raise ValueError("invalid grids or tolerance")
    r=h[0]/h[1]
    if not math.isclose(r,h[1]/h[2],rel_tol=1e-8):
        raise ValueError("equal refinement ratio required")
    a,b=q[0]-q[1],q[1]-q[2]
    result={"accepted":False,"order":None,"gci":None,"extrapolated":None}
    if not a or not b or a*b<=0 or abs(a)<=abs(b) or q[2]==0:
        return dict(result,status="insufficient_or_nonmonotonic")
    p=math.log(abs(a/b))/math.log(r)
    denom=math.expm1(p*math.log(r))
    gci=1.25*abs(b/q[2])/denom
    return dict(result,status="conditional_estimate",order=p,gci=gci,
                extrapolated=q[2]-b/denom,accepted=gci<=tolerance)

def metrics(pairs):
    """Paired observations and predictions, same units/time/response by caller."""
    rows=list(pairs)
    if not rows or any(not all(math.isfinite(x) for x in row) or len(row)!=2 for row in rows):
        raise ValueError("nonempty finite observation/prediction pairs required")
    errors=[p-o for o,p in rows]
    return {"n":len(rows),"bias":statistics.mean(errors),
            "mae":statistics.mean(map(abs,errors)),
            "rmse":math.sqrt(statistics.mean(e*e for e in errors)),
            "observational_validation":False}

def clear_candidate(dni,dhi,ghi,zenith_deg,qc_ok,*,min_ghi,max_diffuse,max_closure):
    """Predeclared screening thresholds; not a claim of cloud-free conditions."""
    values=(dni,dhi,ghi,zenith_deg,min_ghi,max_diffuse,max_closure)
    if not all(math.isfinite(x) for x in values):
        return False
    if not (min_ghi>0 and 0<=max_diffuse<=1 and 0<=max_closure<=1):
        raise ValueError("invalid screening thresholds")
    if not qc_ok or min(dni,dhi,ghi)<0 or ghi<min_ghi or not 0<=zenith_deg<90:
        return False
    direct=dni*math.cos(math.radians(zenith_deg))
    total=direct+dhi
    return total>0 and dhi/total<=max_diffuse and abs(total-ghi)/ghi<=max_closure

def verify_sha256(path, expected):
    digest=hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b""):
            digest.update(chunk)
    return digest.hexdigest()==expected.lower()

def energy_residual(incoming, reflected, transmitted, absorbed):
    values=(incoming,reflected,transmitted,absorbed)
    if not all(math.isfinite(x) and x>=0 for x in values) or incoming==0:
        raise ValueError("nonnegative finite fluxes and positive input required")
    return (incoming-reflected-transmitted-absorbed)/incoming
