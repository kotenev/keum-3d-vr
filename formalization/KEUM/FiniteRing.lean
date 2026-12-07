import KEUM.Dynamics

noncomputable section
namespace KEUM

/-- The first admissible angle bounds cosine at every nonzero ring angle. -/
theorem cosine_le_of_between_first_and_reflection (θ p : ℝ)
    (hθ : 0 ≤ θ)
    (hlo : θ ≤ p) (hhi : p ≤ 2 * Real.pi - θ) :
    Real.cos p ≤ Real.cos θ := by
  by_cases hp : p ≤ Real.pi
  · exact Real.cos_le_cos_of_nonneg_of_le_pi hθ hp hlo
  · have hq : 2 * Real.pi - p ≤ Real.pi := by linarith
    have hl : θ ≤ 2 * Real.pi - p := by linarith
    have hh := Real.cos_le_cos_of_nonneg_of_le_pi hθ hq hl
    simpa only [Real.cos_two_pi_sub] using hh

def ringModeAngle (N k : ℕ) : ℝ := 2 * Real.pi * k / N

theorem ring_mode_cosine_max (N k : ℕ) (hN : 2 ≤ N) (hk : 1 ≤ k) (hkN : k < N) :
    Real.cos (ringModeAngle N k) ≤ Real.cos (ringModeAngle N 1) := by
  have hNp : (0 : ℝ) < N := by exact_mod_cast (by omega : 0 < N)
  have hkc : (1 : ℝ) ≤ k := by exact_mod_cast hk
  have hkNc : (k : ℝ) + 1 ≤ N := by exact_mod_cast (by omega : k + 1 ≤ N)
  have hπ := Real.pi_pos
  unfold ringModeAngle
  simp only [Nat.cast_one, mul_one]
  apply cosine_le_of_between_first_and_reflection
  · positivity
  · apply div_le_div_of_nonneg_right _ (le_of_lt hNp)
    nlinarith
  · rw [le_sub_iff_add_le, ← add_div]
    apply (div_le_iff₀ hNp).mpr
    nlinarith

theorem ring_mode_cosine_lt_one (N k : ℕ) (hN : 2 ≤ N) (hk : 1 ≤ k) (hkN : k < N) :
    Real.cos (ringModeAngle N k) < 1 := by
  have hNp : (0 : ℝ) < N := by exact_mod_cast (by omega : 0 < N)
  have hNc : (2 : ℝ) ≤ N := by exact_mod_cast hN
  have hπ := Real.pi_pos
  have ha : 0 < ringModeAngle N 1 := by unfold ringModeAngle; positivity
  have hb : ringModeAngle N 1 ≤ Real.pi := by
    unfold ringModeAngle
    simp only [Nat.cast_one, mul_one]
    apply (div_le_iff₀ hNp).mpr
    nlinarith
  have hc := Real.cos_lt_cos_of_nonneg_of_le_pi (le_refl (0 : ℝ)) hb ha
  rw [Real.cos_zero] at hc
  exact lt_of_le_of_lt (ring_mode_cosine_max N k hN hk hkN) hc

/-- Exact threshold for equation (25) evaluated on all admissible nonconstant ring modes. -/
theorem phyllotaxis_finite_mode_threshold (N : ℕ) (hN : 5 ≤ N) (D T P : ℝ)
    (hT : 0 < T) (hP : 0 < P) :
    (∃ k : ℕ, 1 ≤ k ∧ k < N ∧
      0 < (1 - Real.cos (ringModeAngle N k)) *
        (T * P * Real.cos (ringModeAngle N k) - 2 * D)) ↔
    D / (T * P) < Real.cos (2 * Real.pi / N) / 2 := by
  have hN2 : 2 ≤ N := by omega
  constructor
  · rintro ⟨k, hk, hkN, hg⟩
    have he := (phyllotaxis_growth_iff (Real.cos (ringModeAngle N k)) D T P
      (ring_mode_cosine_lt_one N k hN2 hk hkN) hT hP).mp hg
    have hm := ring_mode_cosine_max N k hN2 hk hkN
    simp only [ringModeAngle, Nat.cast_one, mul_one] at hm
    dsimp only [ringModeAngle] at he
    linarith
  · intro h
    refine ⟨1, le_refl _, by omega, ?_⟩
    apply (phyllotaxis_growth_iff (Real.cos (ringModeAngle N 1)) D T P
      (ring_mode_cosine_lt_one N 1 hN2 (le_refl _) (by omega)) hT hP).mpr
    simpa only [ringModeAngle, Nat.cast_one, mul_one] using h

theorem phyllotaxis_ring_threshold_limit :
    Filter.Tendsto (fun N : ℕ => Real.cos (2 * Real.pi / N) / 2)
      Filter.atTop (nhds (1 / 2)) := by
  have h := (Real.continuous_cos.tendsto 0).comp (tendsto_const_div_atTop_nhds_zero_nat (2 * Real.pi))
  simpa only [Real.cos_zero, Function.comp_def] using h.div_const 2

theorem phyllotaxis_ring_zero_mode (N : ℕ) (D T P : ℝ) :
    (1 - Real.cos (ringModeAngle N 0)) *
      (T * P * Real.cos (ringModeAngle N 0) - 2 * D) = 0 := by
  simp [ringModeAngle]

/-- Equation (25) is strictly negative at every nonzero N=6 frequency for ratio 3/10. -/
theorem phyllotaxis_six_cell_all_values_negative (k : ℕ) (hk : 1 ≤ k) (hk6 : k < 6) :
    (1 - Real.cos (ringModeAngle 6 k)) *
      (Real.cos (ringModeAngle 6 k) - 2 * (3 / 10)) < 0 := by
  have hc := ring_mode_cosine_lt_one 6 k (by norm_num) hk hk6
  have hm := ring_mode_cosine_max 6 k (by norm_num) hk hk6
  have he : ringModeAngle 6 1 = Real.pi / 3 := by unfold ringModeAngle; norm_num; ring
  rw [he, Real.cos_pi_div_three] at hm
  exact mul_neg_of_pos_of_neg (sub_pos.mpr hc) (by linarith)

end KEUM
