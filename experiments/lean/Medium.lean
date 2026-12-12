import Std

namespace KEUM.Medium

/- Central optical medium. Squared cosine is 1 - s² for a sine s.
   The conservation of the impact parameter is a physical premise.
   eta is the product of radius ratio and index ratio at the light source. -/
theorem endpointExclusion (s high eta sourceSineSquared : Rat)
    (invariant : 1 - s*s = eta*eta*sourceSineSquared)
    (leOne : sourceSineSquared ≤ 1) (within : s*s ≤ high*high)
    (gap : eta*eta < 1 - high*high) : False := by
  have sq : 0 ≤ eta*eta := by
    by_cases h : 0 ≤ eta
    · exact Rat.mul_nonneg h h
    · have h' : 0 ≤ -eta := by grind
      have hh := Rat.mul_nonneg h' h'
      have eq : (-eta)*(-eta) = eta*eta := by grind
      grind
  have upper := Rat.mul_le_mul_of_nonneg_left leOne sq
  grind

/-- At k=1 a literal inverse-square index must increase on moving inward. -/
theorem gradient (r₁ r₂ n₁ n₂ : Rat)
    (inside : 0 < r₂) (order : r₂ < r₁) (positive : 0 < n₁)
    (metric : n₁*(r₁*r₁) = n₂*(r₂*r₂)) : n₁ < n₂ := by
  have p : 0 < r₁ := by grind
  have left := Rat.mul_lt_mul_of_pos_left order inside
  have right := Rat.mul_lt_mul_of_pos_right order p
  have step : r₂*r₂ < r₁*r₁ := by grind
  have lt := Rat.mul_lt_mul_of_pos_left step positive
  have sq := Rat.mul_pos inside inside
  by_cases h : n₁ < n₂
  · exact h
  · have le : n₂ ≤ n₁ := by grind
    have mul := Rat.mul_le_mul_of_nonneg_right le (Rat.le_of_lt sq)
    grind

#print axioms endpointExclusion
#print axioms gradient
end KEUM.Medium
