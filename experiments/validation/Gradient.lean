import Std

/- Rational endpoint conditions. r0 denotes the larger radius below,
   r1 the smaller radius above. No assumptions about measured data here. -/
namespace Gradient

theorem inverse_increases (r0 r1 n0 n1 : Rat)
    (r : 0 < r1) (h : r1 < r0) (n : 0 < n0)
    (law : n1 * r1^2 = n0 * r0^2) : n0 < n1 := by
  have a := Rat.mul_lt_mul_of_pos_left h r
  have b := Rat.mul_lt_mul_of_pos_right h (show 0 < r0 by grind)
  have c := Rat.mul_lt_mul_of_pos_left (show r1^2 < r0^2 by grind) n
  by_cases k : n0 < n1
  · exact k
  have d := Rat.mul_le_mul_of_nonneg_right (show n1 ≤ n0 by grind)
              (show 0 ≤ r1^2 by have := Rat.mul_pos r r; grind)
  grind

theorem separated (r0 r1 n0 n1 low high : Rat)
    (r : 0 < r1) (h : r1 < r0) (n : 0 < n0)
    (a : low ≤ n0) (b : n1 ≤ high) (gap : high < low) :
    n1 * r1^2 ≠ n0 * r0^2 := by
  intro law
  have := inverse_increases r0 r1 n0 n1 r h n law
  grind

theorem common_scale (r0 r1 n0 n1 k : Rat) (pos : 0 < k) :
    (k*n1*r1^2 = k*n0*r0^2) ↔ (n1*r1^2 = n0*r0^2) := by
  constructor
  · intro h
    have hh : k*(n1*r1^2-n0*r0^2) = 0 := by grind
    by_cases q : n1*r1^2 < n0*r0^2
    · have := Rat.mul_lt_mul_of_pos_left q pos
      grind
    by_cases q' : n0*r0^2 < n1*r1^2
    · have := Rat.mul_lt_mul_of_pos_left q' pos
      grind
    grind
  · intro h
    grind

#print axioms inverse_increases
#print axioms separated
#print axioms common_scale
end Gradient
