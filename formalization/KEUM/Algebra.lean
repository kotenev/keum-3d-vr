import Mathlib.NumberTheory.Real.GoldenRatio
import Mathlib.Analysis.SpecialFunctions.Trigonometric.Inverse
import Mathlib.Analysis.SpecificLimits.Basic
import Mathlib.LinearAlgebra.FiniteDimensional.Lemmas
import Mathlib.Tactic

noncomputable section
namespace KEUM
open scoped goldenRatio
open Filter Topology

/-- The registered all-natural-number Binet identity, over exact real numbers. -/
theorem fib_binet (n : ℕ) : (Nat.fib n : ℝ) = (φ ^ n - ψ ^ n) / Real.sqrt 5 :=
  Real.coe_fib_eq n

theorem fib_ratio_error (n : ℕ) (hn : 1 ≤ n) :
    (Nat.fib (n + 1) : ℝ) / Nat.fib n - φ = ψ ^ n / Nat.fib n := by
  have hf : (Nat.fib n : ℝ) ≠ 0 := by
    exact_mod_cast (Nat.ne_of_gt (Nat.fib_pos.mpr (by omega)))
  calc
    _ = ((Nat.fib (n + 1) : ℝ) - φ * Nat.fib n) / Nat.fib n := by
      rw [sub_div, mul_div_cancel_right₀ _ hf]
    _ = _ := by rw [Real.fib_succ_sub_goldenRatio_mul_fib]

theorem fib_ratio_ne_golden (n : ℕ) (hn : 1 ≤ n) :
    (Nat.fib (n + 1) : ℝ) / Nat.fib n ≠ φ := by
  have he := fib_ratio_error n hn
  have hp := pow_ne_zero n Real.goldenConj_ne_zero
  have hf : (Nat.fib n : ℝ) ≠ 0 := by
    exact_mod_cast (Nat.ne_of_gt (Nat.fib_pos.mpr (by omega)))
  intro h
  rw [h, sub_self] at he
  exact (div_ne_zero hp hf) he.symm

theorem fib_ratio_error_signed (n : ℕ) (hn : 1 ≤ n) :
    (Nat.fib (n + 1) : ℝ) / Nat.fib n - φ = (-1 : ℝ) ^ n / (φ ^ n * Nat.fib n) := by
  rw [fib_ratio_error n hn]
  have hh : ψ = (-1 : ℝ) / φ := by
    rw [div_eq_mul_inv, Real.inv_goldenRatio]
    ring
  rw [hh, div_pow, div_div]

theorem fib_ratio_limit :
    Tendsto (fun n : ℕ => (Nat.fib (n + 1) : ℝ) / Nat.fib n) atTop (𝓝 φ) := by
  apply tendsto_sub_nhds_zero_iff.mp
  apply (tendsto_zero_iff_abs_tendsto_zero _).mpr
  change Tendsto (fun n : ℕ => |(Nat.fib (n + 1) : ℝ) / Nat.fib n - φ|) atTop (𝓝 0)
  apply squeeze_zero' (g := fun n : ℕ => |ψ| ^ n) (Eventually.of_forall (fun n => abs_nonneg _))
  · apply eventually_atTop.mpr
    refine ⟨1, ?_⟩
    intro n hn
    have hfn : (1 : ℝ) ≤ Nat.fib n := by
      exact_mod_cast (Nat.fib_pos.mpr (by omega : 0 < n))
    have hp : (0 : ℝ) < Nat.fib n := lt_of_lt_of_le zero_lt_one hfn
    rw [fib_ratio_error n hn, abs_div, abs_pow, abs_of_pos hp]
    exact div_le_self (pow_nonneg (abs_nonneg _) _) hfn
  · apply tendsto_pow_atTop_nhds_zero_of_lt_one (abs_nonneg ψ)
    rw [abs_of_neg Real.goldenConj_neg]
    linarith [Real.neg_one_lt_goldenConj]

theorem fib_ratio_even_above (n : ℕ) (hn : 1 ≤ n) (he : Even n) :
    φ < (Nat.fib (n + 1) : ℝ) / Nat.fib n := by
  have hfn : (0 : ℝ) < Nat.fib n := by
    exact_mod_cast (Nat.fib_pos.mpr (by omega : 0 < n))
  have hp : 0 < ψ ^ n :=
    lt_of_le_of_ne (he.pow_nonneg ψ) (Ne.symm (pow_ne_zero n Real.goldenConj_ne_zero))
  have hdiv := div_pos hp hfn
  rw [← fib_ratio_error n hn] at hdiv
  linarith

theorem fib_ratio_odd_below (n : ℕ) (hn : 1 ≤ n) (ho : Odd n) :
    (Nat.fib (n + 1) : ℝ) / Nat.fib n < φ := by
  have hfn : (0 : ℝ) < Nat.fib n := by
    exact_mod_cast (Nat.fib_pos.mpr (by omega : 0 < n))
  have hdiv := div_neg_of_neg_of_pos (ho.pow_neg Real.goldenConj_neg) hfn
  rw [← fib_ratio_error n hn] at hdiv
  linarith

/-- Exact smaller-arc fraction, with no floating-point substitution. -/
def goldenFraction : ℝ := 2 - φ

theorem golden_fraction_formula : goldenFraction = (3 - Real.sqrt 5) / 2 := by
  unfold goldenFraction Real.goldenRatio
  ring

theorem golden_fraction_inverse : goldenFraction = 1 / φ ^ 2 := by
  have hφ := Real.goldenRatio_sq
  have hne := Real.goldenRatio_ne_zero
  apply (eq_div_iff (pow_ne_zero 2 hne)).mpr
  unfold goldenFraction
  rw [hφ]
  nlinarith [hφ]

theorem golden_division_fraction (a b : ℝ) (hb : 0 < b) (hab : b < a)
    (h : (a + b) / a = a / b) : b / (a + b) = goldenFraction := by
  have ha : 0 < a := lt_trans hb hab
  have hsum : 0 < a + b := add_pos ha hb
  have he : a ^ 2 = a * b + b ^ 2 := by
    field_simp at h
    nlinarith
  have hφ := Real.goldenRatio_sq
  have hφpos := Real.goldenRatio_pos
  have hφgt := Real.one_lt_goldenRatio
  have hr : a = φ * b := by
    have hprod : (a - φ * b) * (a + (φ - 1) * b) = 0 := by
      nlinarith [mul_self_nonneg b]
    have hp : 0 < a + (φ - 1) * b :=
      add_pos ha (mul_pos (sub_pos.mpr hφgt) hb)
    rcases mul_eq_zero.mp hprod with hh | hh
    · linarith
    · exact False.elim ((ne_of_gt hp) hh)
  rw [hr]
  have hden : φ * b + b ≠ 0 := ne_of_gt (add_pos (mul_pos hφpos hb) hb)
  apply (div_eq_iff hden).mpr
  unfold goldenFraction
  nlinarith [congrArg (· * b) hφ]

theorem golden_angle_formula :
    2 * Real.pi * goldenFraction = 2 * Real.pi / φ ^ 2 ∧
    2 * Real.pi * goldenFraction = Real.pi * (3 - Real.sqrt 5) := by
  constructor
  · rw [golden_fraction_inverse]
    ring
  · rw [golden_fraction_formula]
    ring

theorem golden_fraction_irrational : Irrational goldenFraction := by
  exact Real.goldenRatio_irrational.intCast_sub 2

theorem golden_rotation_ne_whole_turn (m k : ℤ) (hm : m ≠ 0) :
    (m : ℝ) * (2 * Real.pi * goldenFraction) ≠ 2 * Real.pi * (k : ℝ) := by
  intro h
  have hp := Real.pi_pos
  have he : (m : ℝ) * goldenFraction = k := by nlinarith
  exact (golden_fraction_irrational.intCast_mul hm).ne_int k he

/-- Two positive scales give distinct charges while retaining label 45. -/
theorem charge_nonidentifiability :
    ∃ a b : ℝ, 0 < a ∧ 0 < b ∧ a * 45 ≠ b * 45 := by
  refine ⟨1, 1 / 1000000, by norm_num, by norm_num, by norm_num⟩

/-- Rescaling all positive quantities preserves every relative ratio. -/
theorem common_scale_preserves_ratio (a b c : ℝ) (hc : 0 < c) :
    (c * a) / (c * b) = a / b := by
  field_simp

/-- Ordered words are functions from their finite set of positions. -/
theorem word_cardinality (k n : ℕ) :
    Fintype.card (Fin n → Fin k) = k ^ n := by simp

theorem triplet_cardinality : Fintype.card (Fin 3 → Fin 4) = 64 := by decide

/-- Pinned NCBI AAs rows, in the source's TCAG ordering. -/
def standardAAs : String := "FFLLSSSSYY**CC*WLLLLPPPPHHQQRRRRIIIMTTTTNNKKSSRRVVVVAAAADDEEGGGG"
def mitochondrialAAs : String := "FFLLSSSSYY**CCWWLLLLPPPPHHQQRRRRIIMMTTTTNNKKSS**VVVVAAAADDEEGGGG"
def codeTable1 (i : Fin 64) : Char := standardAAs.toList[i.val]!
def codeTable2 (i : Fin 64) : Char := mitochondrialAAs.toList[i.val]!
def tcagTripletIndex (a b c : Fin 4) : Fin 64 :=
  ⟨16 * a.val + 4 * b.val + c.val, by omega⟩

def encodeTriplet (x : Fin 3 → Fin 4) : Fin 64 := tcagTripletIndex (x 0) (x 1) (x 2)

theorem triplet_encoding_injective : Function.Injective encodeTriplet := by
  intro x y he
  have hv := congrArg Fin.val he
  dsimp [encodeTriplet, tcagTripletIndex] at hv
  have h0 := (x 0).isLt
  have h1 := (x 1).isLt
  have h2 := (x 2).isLt
  have k0 := (y 0).isLt
  have k1 := (y 1).isLt
  have k2 := (y 2).isLt
  funext i
  apply Fin.ext
  fin_cases i <;> dsimp <;> omega

theorem triplet_encoding_surjective : Function.Surjective encodeTriplet := by
  apply (Fintype.bijective_iff_injective_and_card _).mpr
    ⟨triplet_encoding_injective, by simp⟩ |>.surjective

theorem tga_index : tcagTripletIndex 0 3 2 = 14 := by decide

theorem standard_tga : codeTable1 14 = '*' := by decide

theorem mitochondrial_tga : codeTable2 14 = 'W' := by decide

theorem code_nonuniqueness : codeTable1 ≠ codeTable2 := by
  intro h
  have hc := congrFun h 14
  rw [standard_tga, mitochondrial_tga] at hc
  contradiction

/-- The mass constraint is unchanged because only the rates are rescaled. -/
theorem pin1_scale_equilibrium (k₁ k₂ f p q α : ℝ)
    (h : k₁ * f * p = k₂ * q) :
    (α * k₁) * f * p = (α * k₂) * q := by nlinarith [congrArg (α * ·) h]

theorem pin1_scale_equilibrium_iff (k₁ k₂ f p q α : ℝ) (hα : 0 < α) :
    (α * k₁) * f * p = (α * k₂) * q ↔ k₁ * f * p = k₂ * q := by
  constructor
  · intro h
    have h' : α * (k₁ * f * p) = α * (k₂ * q) := by nlinarith
    exact mul_left_cancel₀ (ne_of_gt hα) h'
  · exact pin1_scale_equilibrium k₁ k₂ f p q α

theorem pin1_distinct_positive_rates (k₁ k₂ : ℝ) (h₁ : 0 < k₁) (h₂ : 0 < k₂) :
    0 < 2 * k₁ ∧ 0 < 2 * k₂ ∧ (2 * k₁, 2 * k₂) ≠ (k₁, k₂) := by
  refine ⟨by positivity, by positivity, ?_⟩
  intro h
  have := congrArg Prod.fst h
  linarith

/-- Finite-dimensional rank-nullity for the registered 15-to-3 projection. -/
theorem projection_kernel_dimension (P : (Fin 15 → ℝ) →ₗ[ℝ] (Fin 3 → ℝ)) :
    12 ≤ Module.finrank ℝ (LinearMap.ker P) := by
  have hr := P.finrank_range_add_finrank_ker
  have hb := (LinearMap.range P).finrank_le
  simp only [Module.finrank_fin_fun] at hr hb
  omega

theorem projection_not_injective (P : (Fin 15 → ℝ) →ₗ[ℝ] (Fin 3 → ℝ)) :
    ¬Function.Injective P := by
  intro hinj
  have hk := LinearMap.ker_eq_bot.mpr hinj
  have hd := projection_kernel_dimension P
  rw [hk] at hd
  simp at hd

theorem kernel_line_indistinguishable {n m : ℕ}
    (P : (Fin n → ℝ) →ₗ[ℝ] (Fin m → ℝ))
    (v : Fin n → ℝ) (hv : P v = 0) (x : Fin n → ℝ) (t : ℝ) :
    P (x + t • v) = P x := by simp [hv]

/-- Exact observations determine all initial states iff their linear map has full rank. -/
theorem observation_full_rank_iff {n m : ℕ}
    (O : (Fin n → ℝ) →ₗ[ℝ] (Fin m → ℝ)) :
    Function.Injective O ↔ Module.finrank ℝ (LinearMap.range O) = n := by
  constructor
  · intro h
    simpa using O.finrank_range_of_inj h
  · intro h
    apply LinearMap.ker_eq_bot.mp
    apply Submodule.finrank_eq_zero.mp
    have hr := O.finrank_range_add_finrank_ker
    simp only [Module.finrank_fin_fun] at hr
    omega

def linearState {n : ℕ} (A : (Fin n → ℝ) →ₗ[ℝ] (Fin n → ℝ))
    (x : Fin n → ℝ) : ℕ → (Fin n → ℝ)
  | 0 => x
  | k + 1 => A (linearState A x k)

theorem linearState_eq_power {n : ℕ} (A : (Fin n → ℝ) →ₗ[ℝ] (Fin n → ℝ))
    (x : Fin n → ℝ) (k : ℕ) : linearState A x k = (A ^ k) x := by
  induction k with
  | zero => simp [linearState]
  | succ k ih => simp [linearState, pow_succ', Module.End.mul_apply, ih]

def observationMap {n p : ℕ} (A : (Fin n → ℝ) →ₗ[ℝ] (Fin n → ℝ))
    (C : (Fin n → ℝ) →ₗ[ℝ] (Fin p → ℝ)) (m : ℕ) :
    (Fin n → ℝ) →ₗ[ℝ] (Fin m → Fin p → ℝ) :=
  LinearMap.pi (fun k : Fin m => C.comp (A ^ k.val))

theorem observationMap_apply {n p : ℕ}
    (A : (Fin n → ℝ) →ₗ[ℝ] (Fin n → ℝ))
    (C : (Fin n → ℝ) →ₗ[ℝ] (Fin p → ℝ)) (m : ℕ)
    (x : Fin n → ℝ) (k : Fin m) :
    observationMap A C m x k = C (linearState A x k.val) := by
  simp [observationMap, linearState_eq_power]

theorem dynamic_observation_rank {n p : ℕ}
    (A : (Fin n → ℝ) →ₗ[ℝ] (Fin n → ℝ))
    (C : (Fin n → ℝ) →ₗ[ℝ] (Fin p → ℝ)) (m : ℕ) :
    (∀ x y : Fin n → ℝ,
      (∀ k : Fin m, C (linearState A x k.val) = C (linearState A y k.val)) → x = y) ↔
    Module.finrank ℝ (LinearMap.range (observationMap A C m)) = n := by
  have hi : (∀ x y : Fin n → ℝ,
      (∀ k : Fin m, C (linearState A x k.val) = C (linearState A y k.val)) → x = y) ↔
      Function.Injective (observationMap A C m) := by
    constructor
    · intro h x y he
      apply h x y
      intro k
      simpa only [observationMap_apply] using congrFun he k
    · intro h x y he
      apply h
      funext k
      simpa only [observationMap_apply] using he k
  rw [hi]
  constructor
  · intro h
    simpa using (observationMap A C m).finrank_range_of_inj h
  · intro h
    apply LinearMap.ker_eq_bot.mp
    apply Submodule.finrank_eq_zero.mp
    have hr := (observationMap A C m).finrank_range_add_finrank_ker
    simp only [Module.finrank_fin_fun] at hr
    omega

theorem static_three_views_bound (m : ℕ)
    (O : (Fin 15 → ℝ) →ₗ[ℝ] (Fin (3 * m) → ℝ))
    (h : Function.Injective O) : 5 ≤ m := by
  have hr := (observation_full_rank_iff O).mp h
  have hb := (LinearMap.range O).finrank_le
  simp only [Module.finrank_fin_fun] at hb
  omega

end KEUM
