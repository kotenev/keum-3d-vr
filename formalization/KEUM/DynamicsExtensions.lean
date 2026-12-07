import KEUM.Dynamics
import Mathlib.Analysis.SpecialFunctions.Trigonometric.Deriv

noncomputable section
namespace KEUM

def kuramotoField (ω K δ : ℝ) : ℝ := ω - K * Real.sin δ

theorem kuramoto_field_derivative (ω K δ : ℝ) :
    HasDerivAt (kuramotoField ω K) (-(K * Real.cos δ)) δ := by
  exact ((Real.hasDerivAt_sin δ).const_mul K).const_sub ω

/-- The strict-locking principal branch has a negative derivative, precisely inside the lock range. -/
theorem kuramoto_principal_slope_negative_iff (ω K : ℝ) (hK : 0 < K) :
    -(K * Real.cos (Real.arcsin (ω / K))) < 0 ↔ |ω| < K := by
  rw [neg_lt_zero, mul_pos_iff_of_pos_left hK, Real.cos_arcsin, Real.sqrt_pos,
    sub_pos, sq_lt_one_iff_abs_lt_one, abs_div, abs_of_pos hK, div_lt_iff₀ hK, one_mul]

/-- The second branch has the opposite nonzero slope inside the lock range. -/
theorem kuramoto_secondary_slope_positive (ω K : ℝ) (hK : 0 < K) (hω : |ω| < K) :
    0 < -(K * Real.cos (Real.pi - Real.arcsin (ω / K))) := by
  have hn := (kuramoto_principal_slope_negative_iff ω K hK).mpr hω
  rw [Real.cos_pi_sub]
  nlinarith

theorem kuramoto_boundary_slopes (K : ℝ) :
    -(K * Real.cos (Real.pi / 2)) = 0 ∧ -(K * Real.cos (-(Real.pi / 2))) = 0 := by
  simp

/-- At zero coupling the affine phase is an exact solution, for every real time. -/
theorem kuramoto_zero_coupling_solution (ω δ₀ t : ℝ) :
    HasDerivAt (fun s => δ₀ + ω * s) (kuramotoField ω 0 (δ₀ + ω * t)) t := by
  simpa [kuramotoField] using ((hasDerivAt_id t).const_mul ω).const_add δ₀

/-- Every differentiable zero-coupling solution is this affine flow. -/
theorem kuramoto_zero_coupling_unique (ω : ℝ) (δ : ℝ → ℝ)
    (hδ : ∀ t, HasDerivAt δ (kuramotoField ω 0 (δ t)) t) (t : ℝ) :
    δ t = δ 0 + ω * t := by
  have he : ∀ s, HasDerivAt (fun s => δ s - ω * s) 0 s := by
    intro s
    simpa [kuramotoField] using (hδ s).sub ((hasDerivAt_id s).const_mul ω)
  have hc := is_const_of_deriv_eq_zero (fun s => (he s).differentiableAt)
    (fun s => (he s).deriv) t 0
  simp only [mul_zero, sub_zero] at hc
  linarith

/-- A common phase shift changes neither relative dynamics nor the coupling terms. -/
theorem kuramoto_common_phase_invariance (ω₁ ω₂ K θ₁ θ₂ c : ℝ) :
    (ω₁ + (K / 2) * Real.sin ((θ₂ + c) - (θ₁ + c)),
     ω₂ + (K / 2) * Real.sin ((θ₁ + c) - (θ₂ + c))) =
    (ω₁ + (K / 2) * Real.sin (θ₂ - θ₁),
     ω₂ + (K / 2) * Real.sin (θ₁ - θ₂)) := by
  simp only [add_sub_add_right_eq_sub]

end KEUM
