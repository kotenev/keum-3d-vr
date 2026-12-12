import Contraction

namespace KEUM.Experiment

/-- For an Euler trajectory let E = ‖u - P u‖², D = ⟨u,Lu⟩ and Q = ‖Lu‖².
The graph-dependent energy identity, degree estimate and Poincaré inequality
are hypotheses. The conclusion is an epsilon statement for all later times. -/
theorem eulerWithGap (E D Q : Nat → Rat) (h d g : Rat) (step : 0 < h)
    (strict : h*d < 1) (gap : 0 < g) (nonneg : ∀ n, 0 ≤ E n)
    (identity : ∀ n, E (n+1) = E n - 2*h*D n + h*h*Q n)
    (degree : ∀ n, Q n ≤ 2*d*D n) (poincare : ∀ n, g*E n ≤ D n) :
    ∀ ε : Rat, 0 < ε → ∃ N : Nat, ∀ n ≥ N, E n < ε := by
  let c := 2*h*(1-h*d)
  have hc : 0 < c := Rat.mul_pos (Rat.mul_pos (by decide) step) (by grind)
  apply energyLimit E (c*g) (Rat.mul_pos hc gap) nonneg
  intro n
  have b := Rat.mul_le_mul_of_nonneg_left (degree n)
    (Rat.le_of_lt (Rat.mul_pos step step))
  have p := Rat.mul_le_mul_of_nonneg_left (poincare n) (Rat.le_of_lt hc)
  have combined : h*h*Q n + c*(g*E n) ≤ h*h*(2*d*D n) + c*D n := by grind
  have eq : h*h*(2*d*D n) + c*D n = 2*h*D n := by unfold c; grind
  rw [eq, ← Rat.mul_assoc c g] at combined
  rw [identity n]
  grind

/-- Splitting the azimuthal sum into two basis functions is exact before
normalization. A shared scattering fraction is required for every sample. -/
theorem phaseBasis (f : Rat) (samples : List (Rat × Rat)) :
    (samples.map (fun p => (1-f)*p.1+f*p.2)).sum =
    (1-f)*(samples.map Prod.fst).sum + f*(samples.map Prod.snd).sum := by
  induction samples with
  | nil => simp; grind
  | cons p tail ih =>
    simp only [List.map_cons, List.sum_cons]
    rw [ih]
    grind

#print axioms eulerWithGap
#print axioms phaseBasis
end KEUM.Experiment
