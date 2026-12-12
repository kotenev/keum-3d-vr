"""Explore horizontal and time truncation after an ice-path change at 24 cells."""
from . import weather, ROOT
from experiments.ozone.adaptive import bind

CASES = {"horizontal32":(32,2.,120,True),"horizontal48":(48,2.,120,True),
         "step24":(24,2.,120,True),"exchange24":(24,2.,60,True)}

if __name__=="__main__":
    for key in CASES:
        bind(weather.run,CASES=CASES)(ROOT/"weather",key)
