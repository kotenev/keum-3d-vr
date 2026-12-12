import Std
namespace ReturnMap

-- Sufficient local estimate for implicit relaxation to the same reference.
theorem relaxation (before after forcing bound gain rate : Rat)
    (step : (1+rate)*after = before+forcing)
    (hr : 0 ≤ rate) (hb : before ≤ bound)
    (hf : forcing ≤ gain) (sink : gain ≤ rate*bound) : after ≤ bound := by
  by_cases h : after ≤ bound
  · exact h
  have gt : 0 ≤ after-bound := by grind
  have a := Rat.mul_nonneg hr gt
  grind

theorem permanent (d f : Nat → Rat) (r b g : Rat) (hr : 0 ≤ r)
    (init : d 0 ≤ b) (balance : ∀ i, (1+r)*d (i+1) = d i + f i)
    (force : ∀ i, f i ≤ g) (limit : g ≤ r*b) : ∀ i, d i ≤ b := by
  intro i
  induction i with
  | zero => exact init
  | succ i ih => exact relaxation _ _ _ _ _ _ (balance i) hr ih (force i) limit

-- An observed amplification rules out monotone decay for the measured norm.
theorem transient (d : Nat → Rat) (k : Nat) (growth : d 0 < d k) :
    ¬ (∀ i, d (i+1) ≤ d i) := by
  intro decay
  have aux : ∀ i, d i ≤ d 0 := by
    intro i
    induction i with
    | zero => grind
    | succ i ih => have a := decay i; grind
  have a := aux k
  grind

-- Three equally spaced probes can reject every affine profile within a given bound.
theorem curvature (a b c x y z e : Rat) (ha : a-e ≤ x) (hb : y ≤ b+e)
    (hc : c-e ≤ z) (signal : 4*e < a+c-2*b) : x+z ≠ 2*y := by grind

#print axioms relaxation
#print axioms permanent
#print axioms transient
#print axioms curvature
end ReturnMap
