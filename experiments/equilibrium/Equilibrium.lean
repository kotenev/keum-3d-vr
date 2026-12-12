import Std
namespace Equilibrium

-- The perturbation is an initial condition, with conserved oxygen nuclei.
theorem pulse_oxygen (ozone oxygen delta : Rat) :
    3 * (ozone + delta) + 2 * (oxygen - 3*delta/2) =
    3*ozone + 2*oxygen := by grind

theorem two_layer_budget (low high transport uptake source sink : Rat) :
    (low+transport-uptake+source)+(high-transport-sink)+uptake =
      low+high+source-sink := by grind

-- Missing area times the assumed cap bounds its contribution.
theorem missing_bounds (known area density cap : Rat)
    (ha : 0 ≤ area) (hd : 0 ≤ density) (hc : density ≤ cap) :
    known ≤ known + area*density ∧ known + area*density ≤ known + area*cap := by
  have pos := Rat.mul_nonneg ha hd
  have upper := Rat.mul_le_mul_of_nonneg_left hc ha
  grind

-- n^2 = 1 - (fc/f)^2, with s = fc/f. For fixed wall index,
-- the fractional cutoff margin is between n^2/2 and n^2.
theorem cutoff (n s : Rat) (h : n*n+s*s=1) (lo : 0 ≤ s) (hi : s ≤ 1) :
    n*n/2 ≤ 1-s ∧ 1-s ≤ n*n := by
  have z : 0 ≤ 1-s := by grind
  have a := Rat.mul_nonneg z z
  have b := Rat.mul_nonneg z lo
  grind

#print axioms pulse_oxygen
#print axioms two_layer_budget
#print axioms missing_bounds
#print axioms cutoff
end Equilibrium
