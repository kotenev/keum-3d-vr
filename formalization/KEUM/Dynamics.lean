import KEUM.Algebra

noncomputable section
namespace KEUM

/-- The factor 1/2 is retained from the registered two-oscillator model. -/
theorem kuramoto_relative_equation (ω₁ ω₂ K θ₁ θ₂ : ℝ) :
    (ω₂ + (K / 2) * Real.sin (θ₁ - θ₂)) -
      (ω₁ + (K / 2) * Real.sin (θ₂ - θ₁)) =
        (ω₂ - ω₁) - K * Real.sin (θ₂ - θ₁) := by
  have hs : Real.sin (θ₁ - θ₂) = -Real.sin (θ₂ - θ₁) := by
    rw [← Real.sin_neg]
    congr 1
    ring
  rw [hs]
  ring

theorem kuramoto_mean_equation (ω₁ ω₂ K θ₁ θ₂ : ℝ) :
    ((ω₂ + (K / 2) * Real.sin (θ₁ - θ₂)) +
      (ω₁ + (K / 2) * Real.sin (θ₂ - θ₁))) / 2 = (ω₁ + ω₂) / 2 := by
  have hs : Real.sin (θ₁ - θ₂) = -Real.sin (θ₂ - θ₁) := by
    rw [← Real.sin_neg]
    congr 1
    ring
  rw [hs]
  ring

theorem kuramoto_equilibrium_iff (ω K : ℝ) (hK : 0 < K) :
    (∃ δ : ℝ, ω - K * Real.sin δ = 0) ↔ |ω| ≤ K := by
  constructor
  · rintro ⟨δ, hδ⟩
    rw [abs_le]
    constructor
    · nlinarith [Real.neg_one_le_sin δ]
    · nlinarith [Real.sin_le_one δ]
  · intro hω
    have hl : -1 ≤ ω / K := (le_div_iff₀ hK).mpr (by linarith [(abs_le.mp hω).1])
    have hu : ω / K ≤ 1 := (div_le_iff₀ hK).mpr (by linarith [(abs_le.mp hω).2])
    refine ⟨Real.arcsin (ω / K), ?_⟩
    rw [Real.sin_arcsin hl hu]
    field_simp
    ring

/-- Algebraic sign test for each linearized mode. Cosine ordering is separate. -/
theorem phyllotaxis_growth_iff (c D T P : ℝ)
    (hc : c < 1) (hT : 0 < T) (hP : 0 < P) :
    0 < (1 - c) * (T * P * c - 2 * D) ↔ D / (T * P) < c / 2 := by
  have hTP : 0 < T * P := mul_pos hT hP
  rw [mul_pos_iff_of_pos_left (sub_pos.mpr hc)]
  rw [div_lt_div_iff₀ hTP (by norm_num : (0 : ℝ) < 2)]
  constructor <;> intro h <;> nlinarith

/-- The N=6 mode values give a strict-decay counterexample at D/(TP)=3/10. -/
theorem phyllotaxis_six_cell_counterexample :
    (0 : ℝ) < (3 / 10) ∧ (3 / 10 : ℝ) < 1 / 2 ∧
    ∀ c ∈ ({(1 / 2 : ℝ), -(1 / 2), -1} : Finset ℝ),
      (1 - c) * (c - 2 * (3 / 10)) < 0 := by
  norm_num

/-- Three-node unit-path Euler step, h=1/4, over arbitrary exact real states. -/
def pathStep (x : Fin 3 → ℝ) : Fin 3 → ℝ :=
  ![(3 * x 0 + x 1) / 4, (x 0 + 2 * x 1 + x 2) / 4, (x 1 + 3 * x 2) / 4]

def reflectPath (x : Fin 3 → ℝ) : Fin 3 → ℝ := ![x 2, x 1, x 0]

def pathState (x : Fin 3 → ℝ) : ℕ → (Fin 3 → ℝ)
  | 0 => x
  | n + 1 => pathStep (pathState x n)

theorem path_reflection_commutes (x : Fin 3 → ℝ) :
    pathStep (reflectPath x) = reflectPath (pathStep x) := by
  funext i
  fin_cases i <;> simp [pathStep, reflectPath] <;> ring

theorem path_reflection_all_times (x : Fin 3 → ℝ) (n : ℕ) :
    pathState (reflectPath x) n = reflectPath (pathState x n) := by
  induction n with
  | zero => rfl
  | succ n ih =>
    simp only [pathState, ih, path_reflection_commutes]

theorem path_hidden_mode_all_times (n : ℕ) :
    pathState ![2, 1, 0] n 1 = pathState ![0, 1, 2] n 1 := by
  have h := congrFun (path_reflection_all_times (![2, 1, 0] : Fin 3 → ℝ) n) 1
  simpa [reflectPath] using h.symm

theorem path_initial_states_distinct :
    (![2, 1, 0] : Fin 3 → ℝ) ≠ ![0, 1, 2] := by
  intro h
  have h0 := congrFun h 0
  norm_num at h0

theorem path_initial_states_nonnegative :
    (∀ i, (0 : ℝ) ≤ (![2, 1, 0] : Fin 3 → ℝ) i) ∧
    (∀ i, (0 : ℝ) ≤ (![0, 1, 2] : Fin 3 → ℝ) i) := by
  constructor <;> intro i <;> fin_cases i <;> norm_num

/-- Three endpoint observations determine the full initial real vector. -/
theorem path_endpoint_observable (x y : Fin 3 → ℝ)
    (h0 : pathState x 0 0 = pathState y 0 0)
    (h1 : pathState x 1 0 = pathState y 1 0)
    (h2 : pathState x 2 0 = pathState y 2 0) : x = y := by
  simp [pathState, pathStep] at h0 h1 h2
  funext i
  fin_cases i <;> simp <;> linarith

end KEUM
