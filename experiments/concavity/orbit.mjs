import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { sourceGeometry } from "../../demos/concave-physics.mjs";

const plan = JSON.parse(readFileSync("data/concavity_2026-12-12/design.json"));
const r = plan.radius_km - plan.observer_km;
const floor = Math.acos(plan.orbit_ratio * plan.radius_km / r) * 180 / Math.PI;
let low = 90, high = -90;
for (let i = 0; i <= 36000; i++) {
  const g = sourceGeometry({ geometry: "concave", orbitalPhaseDeg: i / 100 });
  assert.equal(g.observer[1], r);
  assert.ok(Math.abs(g.orbitRadiusKm / plan.radius_km - plan.orbit_ratio) < 1e-14);
  assert.ok(g.elevationDeg >= floor - 1e-10);
  low = Math.min(low, g.elevationDeg);
  high = Math.max(high, g.elevationDeg);
}
console.log(JSON.stringify({ samples: 36001, floor, low, high }));
