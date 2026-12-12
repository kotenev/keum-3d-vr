import Std
namespace Contrast

theorem allocation (ii oo io oi : Rat) :
    ((ii-io)+(oi-oo))/2 + ((ii-oi)+(io-oo))/2 = ii-oo := by grind

theorem triangle_gap (a b y u v : Rat)
    (hu : (u = a-y ∨ u = y-a) ∧ 0 ≤ u)
    (hv : (v = b-y ∨ v = y-b) ∧ 0 ≤ v) :
    (u-v ≤ a-b ∨ u-v ≤ b-a) := by grind

theorem radius_order (a b q d e : Rat) (ha : b < a) (hb : 0 ≤ b)
    (hq : 0 < q) (hd : 0 < d) (he : 0 < e)
    (f : d*d+2*q*a*d+q*q = 1) (g : e*e+2*q*b*e+q*q = 1) :
    d < e := by
  apply Classical.byContradiction
  intro h
  have le : e ≤ d := by grind
  have p := Rat.mul_le_mul_of_nonneg_left le (show 0 ≤ e by grind)
  have r := Rat.mul_le_mul_of_nonneg_right le (show 0 ≤ d by grind)
  have t := Rat.mul_le_mul_of_nonneg_left le hb
  have u := Rat.mul_lt_mul_of_pos_right ha hd
  have v := Rat.mul_lt_mul_of_pos_left (show b*e < a*d by grind) (show 0 < 2*q by grind)
  grind

theorem bias_floor (reading model bound shift : Rat)
    (h : reading+shift=model) (upper : shift ≤ bound) :
    model-reading ≤ bound := by grind

#print axioms allocation
#print axioms triangle_gap
#print axioms radius_order
#print axioms bias_floor
end Contrast
