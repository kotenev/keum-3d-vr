"""Numerically verify both calculations against the frozen supplemental tables."""
from pathlib import Path
import math
import sys
from analyse import BASE, read, require

def check(dest):
    for name in ['extra_predictions.csv','centre.csv']:
        reference=read(BASE/name)
        result=read(dest/name)
        require(len(reference)==len(result) and bool(result),name)
        for a,b in zip(reference,result,strict=True):
            require(a.keys()==b.keys(),'Schema')
            for k,v in a.items():
                if v==b[k]:
                    continue
                require(k not in ['uid','utc','station','target','subset','flag','observed_s'],k)
                limit=2e-12 if k.endswith('_s') else 2e-3 if k.endswith('_m') else 2e-5
                require(math.isclose(float(v),float(b[k]),abs_tol=limit,rel_tol=0),
                        f"{name} {a['uid']} {k}")
        print('OK',name,len(result))
    for name in ['sessions.csv','duplicates.json']:
        require((dest/name).read_bytes()==(BASE/name).read_bytes(),name)
        print('OK',name)

if __name__=='__main__':
    check(Path(sys.argv[1]))
