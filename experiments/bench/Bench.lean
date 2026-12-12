import Std
namespace Bench

-- If return errors are bounded by q times the previous error plus forcing
-- and the proposed radius contains this forcing, it remains invariant.
theorem tube (d : Nat → Rat) (q b r : Rat) (hq : 0 ≤ q)
    (start : d 0 ≤ r) (step : ∀ i, d (i+1) ≤ q * d i + b)
    (closure : q*r+b ≤ r) : ∀ i, d i ≤ r := by
  intro i
  induction i with
  | zero => exact start
  | succ i ih =>
    have h := Rat.mul_le_mul_of_nonneg_left ih hq
    have hstep := step i
    grind

theorem return_error (distance defect q : Rat)
    (triangle : distance ≤ defect + q * distance) :
    (1-q)*distance ≤ defect := by grind

-- Perfectly symmetric swaps cancel constant and affine sensor offsets.
theorem swap (a b t h u v w y : Rat) :
    ((u+a+b*t)+(v-a-b*(t+h))+(w-a-b*(t+2*h))+(y+a+b*(t+3*h)))/4 =
      (u+v+w+y)/4 := by grind

theorem separated (lo hi : Rat) (width : hi-lo < 2) :
    ¬ (lo ≤ -1 ∧ 1 ≤ hi) := by grind

theorem water (total liquid frozen : Rat)
    (l : 0 ≤ liquid) (f : 0 ≤ frozen) (bound : liquid + frozen ≤ total) :
    0 ≤ total-liquid-frozen ∧ total-liquid-frozen ≤ total ∧ (total-liquid-frozen)+liquid+frozen=total := by grind

#print axioms tube
#print axioms return_error
#print axioms swap
#print axioms separated
#print axioms water
end Bench
