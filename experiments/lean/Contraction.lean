import Std

/-! Supplemental rational proofs. The energy gap is an explicit hypothesis.
No use of floating point, an external oracle or a claimed physical model. -/
namespace KEUM.Experiment

theorem energyLimit (E : Nat → Rat) (δ : Rat)
    (pos : 0 < δ) (nn : ∀ n, 0 ≤ E n)
    (gap : ∀ n, E (n+1) ≤ E n - δ * E n) :
    ∀ ε : Rat, 0 < ε → ∃ N : Nat, ∀ n ≥ N, E n < ε := by
  intro ε hp
  have rate := Rat.mul_pos pos hp
  have bound (n : Nat) : E n < ε ∨ E n + (n : Rat) * (δ*ε) ≤ E 0 := by
    induction n with
    | zero => right; simp; grind
    | succ n ih =>
      have dec := gap n
      have drop := Rat.mul_nonneg (Rat.le_of_lt pos) (nn n)
      by_cases small : E n < ε
      · left; grind
      have extra := Rat.mul_le_mul_of_nonneg_left (show ε ≤ E n by grind) (Rat.le_of_lt pos)
      right
      rw [Rat.natCast_add, Rat.add_mul]
      grind
  let a := E 0 / (δ*ε)
  refine ⟨a.floor.toNat + 1, ?_⟩
  intro n hn
  have high : a.floor < (n : Int) := by omega
  have beyond : a < (n : Rat) := Rat.floor_lt_iff.mp high
  have scaled := Rat.mul_lt_mul_of_pos_right beyond rate
  unfold a at scaled
  rw [Rat.div_mul_cancel (by grind)] at scaled
  specialize bound n
  have := nn n
  grind

/-- Two vertices connected by an edge, h is step times edge weight. -/
theorem pairConsensus (x y : Nat → Rat) (h : Rat) (h0 : 0 < h) (h1 : h < 1)
    (left : ∀ n, x (n+1) = x n + h*(y n-x n))
    (right : ∀ n, y (n+1) = y n + h*(x n-y n)) :
    ∀ ε : Rat, 0 < ε → ∃ N : Nat, ∀ n ≥ N,
      (2*x n-(x 0+y 0))^2 < ε ∧ (2*y n-(x 0+y 0))^2 < ε := by
  have mass (n : Nat) : x n + y n = x 0 + y 0 := by
    induction n with
    | zero => rfl
    | succ n ih => rw [left n, right n]; grind
  let E := fun n => (x n-y n)^2
  have pos : 0 < 4*h*(1-h) :=
    Rat.mul_pos (Rat.mul_pos (by decide) h0) (by grind)
  have nn (n : Nat) : 0 ≤ E n := by
    unfold E
    by_cases hxy : 0 ≤ x n-y n
    · have := Rat.mul_nonneg hxy hxy; grind
    · have rev : 0 ≤ y n-x n := by grind
      have := Rat.mul_nonneg rev rev
      grind
  have gap (n : Nat) : E (n+1) ≤ E n - 4*h*(1-h)*E n := by
    suffices E (n+1) = E n - 4*h*(1-h)*E n by rw [this]; exact Rat.le_refl
    unfold E
    rw [left n, right n]
    grind
  intro ε hp
  obtain ⟨N, near⟩ := energyLimit E _ pos nn gap ε hp
  refine ⟨N, ?_⟩
  intro n hn
  have hx : 2*x n-(x 0+y 0) = x n-y n := by have := mass n; grind
  have hy : 2*y n-(x 0+y 0) = -(x n-y n) := by have := mass n; grind
  rw [hx, hy, show (-(x n-y n))^2 = (x n-y n)^2 by grind]
  exact ⟨near n hn, near n hn⟩

/-- Algebra for a symmetric stencil on a mode with first and second
neighbour sums 2c and 4c²-2 times the central value. -/
theorem stencil (d a c v s₁ s₂ : Rat) (h₁ : s₁ = 2*c*v)
    (h₂ : s₂ = (4*c*c-2)*v) :
    (-8*d-2*a)*v + (4*d+2*a)*s₁ - a*s₂ =
    4*((1-c)*(a*c-2*d))*v := by grind

#print axioms energyLimit
#print axioms pairConsensus
#print axioms stencil
end KEUM.Experiment
