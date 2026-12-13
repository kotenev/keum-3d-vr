"""Physical limiting cases for the standalone browser atmosphere kernel.

The assertions use independent analytic limits or relations, not snapshots of
the implementation. Node runs the same pure ES module loaded by the browser.
"""

import json
import math
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("node"), "Node.js is required for the browser numerical kernel")
class ConcavePhysicsTests(unittest.TestCase):
    def run_kernel(self, source):
        script = "import * as p from './demos/concave-physics.mjs';\n" + source
        result = subprocess.run(
            ["node", "--input-type=module", "-e", script], cwd=ROOT,
            text=True, capture_output=True, check=True, timeout=30,
        )
        return json.loads(result.stdout)

    def test_vacuum_and_zero_solar_source(self):
        result = self.run_kernel("""
const vacuum={rayleighScale:0,aerosolScale:0,cloudOpticalDepth:0,airglowRayleigh:0};
const ctx=p.createModelContext(vacuum);
const optical=p.segmentOpticalDepth(ctx.observer,[0,1,0],120,ctx,32);
const sky=p.sampleSky([1,1,0],ctx);
const dark=p.sampleSky([0,1,0],{sunEnabled:false,airglowRayleigh:300,cloudOpticalDepth:8});
console.log(JSON.stringify({optical,sky,dark}));
""")
        self.assertEqual(result["optical"]["transmittance"], [1, 1, 1])
        self.assertEqual(result["sky"]["rgb"], [0, 0, 0])
        self.assertEqual(result["dark"]["direct"], [0, 0, 0])
        self.assertEqual(result["dark"]["scattered"], [0, 0, 0])
        self.assertGreater(sum(result["dark"]["emission"]), 0)

    def test_vertical_exponential_atmosphere_and_path_composition(self):
        result = self.run_kernel("""
const ctx=p.createModelContext({aerosolScale:0,cloudOpticalDepth:0,airglowRayleigh:0});
const a=ctx.observer,b=[0,a[1]+4,0],d=[0,1,0];
const ab=p.segmentOpticalDepth(a,d,4,ctx,96);
const bc=p.segmentOpticalDepth(b,d,116,ctx,96);
const ac=p.segmentOpticalDepth(a,d,120,ctx,96);
console.log(JSON.stringify({ab,bc,ac,h:ctx.parameters.observerAltitudeKm}));
""")
        h = result["h"]
        column = 8 * (math.exp(-h / 8) - math.exp(-120 / 8))
        expected = math.exp(-0.01355776244792022 * column)
        self.assertAlmostEqual(result["ac"]["transmittance"][1], expected, delta=0.00005)
        for a, b, whole in zip(result["ab"]["transmittance"], result["bc"]["transmittance"], result["ac"]["transmittance"]):
            self.assertAlmostEqual(a * b, whole, delta=0.0001)

    def test_phase_functions_normalize_and_hg_has_forward_peak(self):
        result = self.run_kernel("""
function integral(fn,weighted=false){let s=0;const n=12000;
for(let i=0;i<=n;i++){const u=-1+2*i/n;const w=(i===0||i===n)?1:(i%2?4:2);s+=w*fn(u)*(weighted?u:1)}
return s*2/n/3*2*Math.PI}
console.log(JSON.stringify({rayleigh:integral(p.rayleighPhase),hg:integral(u=>p.hgPhase(u,.76)),
 mean:integral(u=>p.hgPhase(u,.76),true),iso:p.hgPhase(.37,0),
 forward:p.hgPhase(1,.76),back:p.hgPhase(-1,.76)}));
""")
        self.assertAlmostEqual(result["rayleigh"], 1, places=8)
        self.assertAlmostEqual(result["hg"], 1, places=7)
        self.assertAlmostEqual(result["mean"], 0.76, places=7)
        self.assertAlmostEqual(result["iso"], 1 / (4 * math.pi), places=14)
        self.assertGreater(result["forward"], result["back"])

    def test_cloud_direct_diffuse_and_conservative_budget(self):
        result = self.run_kernel("""
console.log(JSON.stringify({clear:p.cloudTransmission(0,1,.85),thick:p.cloudTransmission(10,1,.85),
 night:p.cloudTransmission(10,-.1,.85),grid:[0,.01,1,10,40].flatMap(t=>[.05,.5,1].map(mu=>p.cloudTransmission(t,mu,.85)))}));
""")
        self.assertEqual(result["clear"]["direct"], 1)
        self.assertEqual(result["clear"]["diffuse"], 0)
        thick = result["thick"]
        self.assertAlmostEqual(thick["direct"], math.exp(-10), places=13)
        self.assertAlmostEqual(thick["total"], 1 / 1.75, places=13)
        self.assertGreater(thick["diffuse"], 0.57)
        self.assertFalse(result["night"]["applicable"])
        for item in result["grid"]:
            self.assertGreaterEqual(item["diffuse"], 0)
            self.assertAlmostEqual(item["direct"] + item["diffuse"] + item["reflected"], 1, places=13)

    def test_day_night_and_lit_upper_atmosphere_at_twilight(self):
        result = self.run_kernel("""
const base={cloudOpticalDepth:0,airglowRayleigh:0};
const cases=[20,-4,-18].map(h=>p.evaluateModel({...base,sunElevationDeg:h}));
console.log(JSON.stringify(cases.map(m=>({sun:m.sun,direct:m.illumination.directRGB,scatter:m.illumination.diffuseRGB}))));
""")
        day, twilight, night = result
        self.assertTrue(day["sun"]["visible"])
        self.assertGreater(sum(day["direct"]), 0)
        self.assertEqual(twilight["direct"], [0, 0, 0])
        self.assertGreater(sum(twilight["scatter"]), 0)
        self.assertEqual(night["direct"], [0, 0, 0])
        self.assertLess(sum(night["scatter"]), sum(twilight["scatter"]))

    def test_long_path_removes_blue_from_direct_sunlight(self):
        result = self.run_kernel("""
console.log(JSON.stringify([80,1].map(h=>p.evaluateModel({sunElevationDeg:h,cloudOpticalDepth:0,airglowRayleigh:0}).illumination.directRGB)));
""")
        noon, low = result
        self.assertLess(low[2] / low[0], noon[2] / noon[0])

    def test_concave_source_never_crosses_tangent_horizon(self):
        result = self.run_kernel("""
console.log(JSON.stringify(Array.from({length:73},(_,i)=>p.sourceGeometry({geometry:'concave',orbitalPhaseDeg:i*5}))));
""")
        for sun in result:
            self.assertGreater(sun["direction"][1], 0)
            self.assertAlmostEqual(math.hypot(*sun["position"]), 6371 * 23 / 29)
            self.assertAlmostEqual(sun["diskRadiusKm"], 37.7883067403)
            self.assertAlmostEqual(math.sin(sun["angularRadiusRad"]) * sun["distanceKm"],
                                   sun["diskRadiusKm"])
            self.assertGreaterEqual(sun["elevationDeg"], math.degrees(math.acos(6371 * 23 / 29 / 6370.998)))
            self.assertTrue(sun["aboveHorizon"])

    def test_orbit_diagnostics_and_vacuum_irradiance(self):
        cases = self.run_kernel("""
console.log(JSON.stringify([0,90,270].map(orbitalPhaseDeg=>p.evaluateModel({
  geometry:'concave', orbitalPhaseDeg, earthRadiusKm:5000, observerAltitudeKm:3,
  rayleighScale:0, aerosolScale:0, cloudOpticalDepth:0, airglowRayleigh:0
}))));
""")
        a = 5000 * 23 / 29
        for phase, case in zip((0, 90, 270), cases):
            d2 = 4997**2 + a**2 - 2*4997*a*math.sin(math.radians(phase))*math.sin(.08)
            self.assertAlmostEqual(case["sun"]["distanceKm"], math.sqrt(d2))
            self.assertAlmostEqual(case["illumination"]["directBeamMean"], (5000**2+a**2)/d2)
            self.assertAlmostEqual(case["diagnostics"]["concaveSunMinimumElevationDeg"],
                                   math.degrees(math.acos(a / 4997)))

    def test_fixed_disk_changes_limb_and_normalization(self):
        cases = self.run_kernel("""
const angles = [90, 270].map(orbitalPhaseDeg => {
  const ctx = p.createModelContext({geometry:'concave', orbitalPhaseDeg,
    rayleighScale:0, aerosolScale:0, cloudOpticalDepth:0, airglowRayleigh:0});
  const [x,y,z] = ctx.source.direction;
  const offset = .00465;
  const edge = [Math.sin(offset), y*Math.cos(offset), z*Math.cos(offset)];
  return {limb:p.sampleSky(edge,ctx).direct[0], center:p.sampleSky([x,y,z],ctx).direct[0],
    angle:ctx.source.angularRadiusRad, beam:p.solarTransmittance(ctx.observer,ctx).rgb[0]};
});
console.log(JSON.stringify(angles));
""")
        self.assertGreater(cases[0]["limb"], 0)
        self.assertEqual(cases[1]["limb"], 0)
        for case in cases:
            omega = 2 * math.pi * (1 - math.cos(case["angle"]))
            self.assertAlmostEqual(case["center"] * omega, case["beam"], places=9)

    def test_explicit_occultor_changes_each_source_ray(self):
        result = self.run_kernel("""
const ctx=p.createModelContext({geometry:'concave',occultor:true,occultorPhaseDeg:0,occultorWidthDeg:100,occultorTransmission:0});
const covered=ctx.observer,other=[0,-ctx.observer[1],0];
console.log(JSON.stringify({covered:p.occultorFactorAt(covered,ctx),other:p.occultorFactorAt(other,ctx),
 blocked:p.solarTransmittance(covered,ctx).rgb,
 unmasked:p.occultorFactorAt(covered,{geometry:'exterior',occultor:true})}));
""")
        self.assertEqual(result["covered"], 0)
        self.assertEqual(result["other"], 1)
        self.assertEqual(result["blocked"], [0, 0, 0])
        self.assertEqual(result["unmasked"], 1)

    def test_inversion_preserves_optical_results_and_is_an_involution(self):
        result = self.run_kernel("""
const base={sunElevationDeg:-4,cloudOpticalDepth:2,cloudCoverage:.4};
const directions=[[0,1,0],[1,.1,1],[0,.01,1]];
const views=directions.map(d=>[p.sampleSky(d,{...base,geometry:'exterior'}),p.sampleSky(d,{...base,geometry:'inversion'})]);
const R=6371,x=[12000,4000,3000],y=p.sphereInversion(x,R),back=p.sphereInversion(y,R);
const eps=.001,v=[.3,.4,.5],x2=x.map((q,i)=>q+eps*v[i]),y2=p.sphereInversion(x2,R);
const physical=Math.hypot(...y2.map((q,i)=>q-y[i]))*p.inverseMetricScale(Math.hypot(...y),R);
let singular=false;try{p.sphereInversion([0,0,0],R)}catch{singular=true}
console.log(JSON.stringify({views,x,back,physical,expected:eps*Math.hypot(...v),singular}));
""")
        for exterior, inversion in result["views"]:
            self.assertEqual(exterior, inversion)
        for expected, actual in zip(result["x"], result["back"]):
            self.assertAlmostEqual(expected, actual, places=9)
        self.assertAlmostEqual(result["physical"], result["expected"], delta=1e-10)
        self.assertTrue(result["singular"])

    def test_emission_units_decay_and_quenching_do_not_create_photons(self):
        result = self.run_kernel("""
console.log(JSON.stringify({line:p.emissionLine(1e10,1,557.7),decay:p.excitationEvolution(10,0,2,2),
 equilibrium:p.excitationEvolution(0,5,2,100),zeroRate:p.excitationEvolution(10,3,Infinity,4),
 quenching:p.excitationWithQuenching(0,100,1,9,10),radiative:p.excitationWithQuenching(0,100,1,0,100),
 noRate:p.excitationWithQuenching(3,2,0,0,4)}));
""")
        line = result["line"]
        self.assertEqual(line["rayleigh"], 1)
        self.assertAlmostEqual(line["photonRadiance"], 1e10 / (4 * math.pi), places=6)
        self.assertAlmostEqual(line["radianceWm2Sr"], 1e10 / (4 * math.pi) * 6.62607015e-34 * 299792458 / 557.7e-9, delta=1e-24)
        self.assertAlmostEqual(result["decay"], 10 / math.e, places=12)
        self.assertAlmostEqual(result["equilibrium"], 10, places=12)
        self.assertEqual(result["zeroRate"], 22)
        self.assertAlmostEqual(result["quenching"]["photonsPerSecond"], 10, places=10)
        self.assertAlmostEqual(result["radiative"]["photonsPerSecond"], 100, places=10)
        self.assertEqual(result["noRate"]["population"], 11)
        self.assertEqual(result["noRate"]["photonsPerSecond"], 0)

    def test_no_loss_branch_validates_population_production_time_and_rates(self):
        result = self.run_kernel("""
const invalid=[
 [-1,3,0,0,5],[7,-1,0,0,5],[7,3,0,0,-1],
 [NaN,3,0,0,5],[7,Infinity,0,0,5],[7,3,0,0,Infinity],
 [7,3,0,Infinity,5],[7,3,0,NaN,5],[7,3,0,-1,5],[7,3,Infinity,0,5]
];
console.log(JSON.stringify({noLoss:p.excitationWithQuenching(7,3,0,0,5),
 unchanged:p.excitationWithQuenching(7,0,0,0,100),
 rejected:invalid.map(args=>{try{p.excitationWithQuenching(...args);return false}catch(e){return e instanceof RangeError}})}));
""")
        self.assertEqual(result["noLoss"]["population"], 22)
        self.assertEqual(result["noLoss"]["photonsPerSecond"], 0)
        self.assertEqual(result["noLoss"]["quenchedPerSecond"], 0)
        self.assertIsNone(result["noLoss"]["equilibriumPopulation"])
        self.assertEqual(result["unchanged"]["population"], 7)
        self.assertEqual(result["rejected"], [True] * 10)

    def test_shell_gravity_and_rotation_axis_limits(self):
        result = self.run_kernel("""
console.log(JSON.stringify({inside:[0,100,6000,6370].map(r=>p.shellGravity(r)),outside:p.shellGravity(7000),
 equator:p.centrifugalAcceleration(0),pole:p.centrifugalAcceleration(90)}));
""")
        self.assertEqual(result["inside"], [0, 0, 0, 0])
        expected = -6.67430e-11 * 5.9722e24 / 7000000**2
        self.assertAlmostEqual(result["outside"], expected, places=12)
        self.assertAlmostEqual(result["equator"]["magnitudeMps2"], 0.03387767688722461, places=12)
        self.assertLess(result["pole"]["magnitudeMps2"], 1e-14)

    def test_display_exposure_does_not_change_physics_and_finite_results(self):
        result = self.run_kernel("""
const a=p.sampleSky([0,.1,1],{exposure:1});
const b=p.sampleSky([0,.1,1],{exposure:300});
const cases=['exterior','concave','inversion'].flatMap(geometry=>[-18,0,85].map(sunElevationDeg=>
 p.sampleSky([.2,.001,1],{geometry,sunElevationDeg,cloudOpticalDepth:40,aerosolScale:10,airglowRayleigh:1000})));
console.log(JSON.stringify({a,b,valid:cases.every(x=>['rgb','direct','scattered','emission'].every(k=>x[k].every(v=>Number.isFinite(v)&&v>=0)))}));
""")
        self.assertEqual(result["a"], result["b"])
        self.assertTrue(result["valid"])


if __name__ == "__main__":
    unittest.main()
