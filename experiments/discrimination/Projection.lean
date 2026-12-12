import Std

/- Rational identities. d represents a positive distance with d² = 1 - 2 q x + q².
   y is the predicted projection, p the polynomial x - q (1 - x²). -/
namespace Discrimination

theorem residual (q x d y p : Rat)
    (distance : d^2 = 1 - 2*q*x + q^2)
    (projection : d*y = x - q)
    (poly : p = x - q*(1 - x^2)) :
    (p-y)*d*(d+1-q*x) = q^2*(1-x^2)*(x*d+2*x-q) := by
  grind

theorem cutoff (q x d y : Rat) (hd : 0 < d) (projection : d*y = x - q) :
    0 < y ↔ q < x := by
  constructor
  · intro hy
    have hh := Rat.mul_pos hd hy
    grind
  · intro hx
    by_cases h : 0 < y
    · exact h
    have low : y ≤ 0 := by grind
    have hh := Rat.mul_le_mul_of_nonneg_left low (Rat.le_of_lt hd)
    grind

theorem daylight_bound (q x d y p : Rat)
    (hq : 0 ≤ q) (hx : q ≤ x) (hi : x ≤ 1) (hd : 0 < d)
    (distance : d^2 = 1 - 2*q*x + q^2)
    (projection : d*y = x - q)
    (poly : p = x - q*(1 - x^2)) : y ≤ p := by
  have zero : 0 ≤ x := by grind
  have h1 := Rat.mul_le_mul_of_nonneg_left hi zero
  have h2 := Rat.mul_le_mul_of_nonneg_right hx zero
  have h3 := Rat.mul_nonneg zero (Rat.le_of_lt hd)
  have h4 : 0 < d + 1 - q*x := by grind
  have h5 : 0 ≤ x*d + 2*x - q := by grind
  have h6 : 0 ≤ 1-x^2 := by grind
  have h7 : 0 ≤ q^2 := by
    have h := Rat.mul_nonneg hq hq
    grind
  have rhs := Rat.mul_nonneg (Rat.mul_nonneg h7 h6) h5
  have eq := residual q x d y p distance projection poly
  by_cases h : y ≤ p
  · exact h
  have neg : p-y < 0 := by grind
  have neg' := Rat.mul_lt_mul_of_pos_right neg hd
  have neg'' := Rat.mul_lt_mul_of_pos_right neg' h4
  grind

theorem partition (a b c d : Rat) :
    ((a-c)+(b-d))/2 + ((a-b)+(c-d))/2 = a-d := by
  grind

theorem opposite_sign (a b c d : Rat) (total : a > d) (u : a < b) (v : c < d) :
    ((a-c)+(b-d))/2 > a-d ∧ 0 < a-d ∧ ((a-b)+(c-d))/2 < 0 := by
  grind

#print axioms residual
#print axioms cutoff
#print axioms daylight_bound
#print axioms partition
#print axioms opposite_sign

end Discrimination
