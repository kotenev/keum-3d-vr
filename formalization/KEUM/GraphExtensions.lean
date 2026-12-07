import KEUM.Graphs
import Mathlib.Combinatorics.SimpleGraph.LapMatrix

noncomputable section
namespace KEUM
open Finset
attribute [local instance] Classical.propDecidable

theorem laplace_zero_iff_edge_constant {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) (hw : ∀ i j, 0 ≤ w i j) (x : Fin n → ℝ) :
    (∀ i, laplace w x i = 0) ↔ ∀ i j, 0 < w i j → x i = x j := by
  constructor
  · intro hzero
    have hsum : (∑ i, ∑ j, w i j * (x i - x j) ^ 2) = 0 := by
      rw [← laplace_energy_identity w hs x]
      simp [hzero]
    have houter := (sum_eq_zero_iff_of_nonneg (fun i (_ : i ∈ (univ : Finset (Fin n))) =>
      sum_nonneg (fun j _ => mul_nonneg (hw i j) (sq_nonneg _)))).mp hsum
    intro i j hij
    have hinner := (sum_eq_zero_iff_of_nonneg (fun k (_ : k ∈ (univ : Finset (Fin n))) =>
      mul_nonneg (hw i k) (sq_nonneg _))).mp (houter i (mem_univ i))
    have hz := hinner j (mem_univ j)
    have hd : (x i - x j) ^ 2 = 0 := (mul_eq_zero.mp hz).resolve_left (ne_of_gt hij)
    exact sub_eq_zero.mp (sq_eq_zero_iff.mp hd)
  · intro hedge i
    unfold laplace
    apply sum_eq_zero
    intro j hj
    by_cases hz : w i j = 0
    · simp [hz]
    · have he := hedge i j (lt_of_le_of_ne (hw i j) (Ne.symm hz))
      simp [he]

theorem laplace_component_mass_zero {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) (S : Finset (Fin n))
    (hclosed : ∀ i ∈ S, ∀ j, j ∉ S → w i j = 0) (x : Fin n → ℝ) :
    ∑ i ∈ S, laplace w x i = 0 := by
  have restrict : ∀ i ∈ S, laplace w x i = ∑ j ∈ S, w i j * (x i - x j) := by
    intro i hi
    unfold laplace
    symm
    apply sum_subset (subset_univ S)
    intro j hj hnot
    rw [hclosed i hi j hnot, zero_mul]
  simp_rw [sum_congr rfl restrict]
  simp_rw [mul_sub, sum_sub_distrib]
  have he : (∑ i ∈ S, ∑ j ∈ S, w i j * x j) = ∑ i ∈ S, ∑ j ∈ S, w i j * x i := by
    rw [sum_comm]
    apply sum_congr rfl
    intro i hi
    apply sum_congr rfl
    intro j hj
    rw [hs j i]
  rw [he, sub_self]

/-- The actual weighted Laplacian as a real linear transformation. -/
def laplaceLinear {n : ℕ} (w : Fin n → Fin n → ℝ) :
    (Fin n → ℝ) →ₗ[ℝ] (Fin n → ℝ) where
  toFun := laplace w
  map_add' x y := by
    funext i
    simp only [laplace, Pi.add_apply]
    rw [← sum_add_distrib]
    apply sum_congr rfl
    intro j hj
    ring
  map_smul' c x := by
    funext i
    simp only [laplace, Pi.smul_apply, smul_eq_mul, RingHom.id_apply]
    rw [mul_sum]
    apply sum_congr rfl
    intro j hj
    ring

/-- The support graph has precisely the distinct pairs of positive weight. -/
def weightSupport {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) : SimpleGraph (Fin n) where
  Adj i j := i ≠ j ∧ 0 < w i j
  symm := by
    intro i j h
    exact ⟨Ne.symm h.1, by rw [hs]; exact h.2⟩
  loopless := ⟨fun i h => h.1 rfl⟩

theorem laplace_kernel_eq_support {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) (hw : ∀ i j, 0 ≤ w i j) :
    LinearMap.ker (laplaceLinear w) =
      LinearMap.ker (Matrix.toLin' ((weightSupport w hs).lapMatrix ℝ)) := by
  classical
  ext x
  rw [LinearMap.mem_ker, LinearMap.mem_ker, Matrix.toLin'_apply,
    SimpleGraph.lapMatrix_mulVec_eq_zero_iff_forall_adj]
  change laplace w x = 0 ↔ _
  rw [funext_iff]
  simp only [Pi.zero_apply]
  rw [laplace_zero_iff_edge_constant w hs hw x]
  constructor
  · intro h i j hij
    exact h i j hij.2
  · intro h i j hij
    by_cases he : i = j
    · rw [he]
    · exact h i j ⟨he, hij⟩

theorem laplace_kernel_dimension {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) (hw : ∀ i j, 0 ≤ w i j) :
    Module.finrank ℝ (LinearMap.ker (laplaceLinear w)) =
      Fintype.card (weightSupport w hs).ConnectedComponent := by
  classical
  rw [laplace_kernel_eq_support w hs hw]
  exact (SimpleGraph.card_connectedComponent_eq_finrank_ker_toLin'_lapMatrix
    (weightSupport w hs)).symm

theorem laplace_rank_dimension {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) (hw : ∀ i j, 0 ≤ w i j) :
    Module.finrank ℝ (LinearMap.range (laplaceLinear w)) =
      n - Fintype.card (weightSupport w hs).ConnectedComponent := by
  have hr := (laplaceLinear w).finrank_range_add_finrank_ker
  rw [laplace_kernel_dimension w hs hw] at hr
  simp only [Module.finrank_pi, Fintype.card_fin] at hr
  omega

/-- Each connected component of the positive support is closed under nonzero weights. -/
theorem laplace_connected_component_mass_zero {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) (hw : ∀ i j, 0 ≤ w i j)
    (c : (weightSupport w hs).ConnectedComponent) (x : Fin n → ℝ) :
    ∑ i ∈ (univ.filter (fun i => (weightSupport w hs).connectedComponentMk i = c)),
      laplace w x i = 0 := by
  apply laplace_component_mass_zero w hs
  intro i hi j hj
  have hci := (mem_filter.mp hi).2
  by_contra hn
  have hp : 0 < w i j := lt_of_le_of_ne (hw i j) (Ne.symm hn)
  have hne : i ≠ j := by
    intro he
    subst j
    exact hj hi
  have ha : (weightSupport w hs).Adj i j := ⟨hne, hp⟩
  have heq : (weightSupport w hs).connectedComponentMk i =
      (weightSupport w hs).connectedComponentMk j :=
    SimpleGraph.ConnectedComponent.eq.mpr ha.reachable
  apply hj
  exact mem_filter.mpr ⟨mem_univ _, heq.symm.trans hci⟩

/-- Conservation for every differentiable solution; this does not assert ODE existence. -/
theorem diffusion_component_mass_constant {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) (S : Finset (Fin n))
    (hclosed : ∀ i ∈ S, ∀ j, j ∉ S → w i j = 0)
    (q : ℝ → Fin n → ℝ)
    (hq : ∀ t i, HasDerivAt (fun s => q s i) (-laplace w (q t) i) t)
    (a b : ℝ) : (∑ i ∈ S, q a i) = ∑ i ∈ S, q b i := by
  have hm : ∀ t, HasDerivAt (fun s => ∑ i ∈ S, q s i) 0 t := by
    intro t
    have hd := HasDerivAt.fun_sum (fun i (_ : i ∈ S) => hq t i)
    simpa only [sum_neg_distrib, laplace_component_mass_zero w hs S hclosed, neg_zero] using hd
  exact is_const_of_deriv_eq_zero (fun t => (hm t).differentiableAt) (fun t => (hm t).deriv) a b

/-- Squared distance to any kernel state dissipates along every exact diffusion solution. -/
theorem diffusion_energy_derivative {n : ℕ} (w : Fin n → Fin n → ℝ)
    (c : Fin n → ℝ) (hc : ∀ i, laplace w c i = 0)
    (q : ℝ → Fin n → ℝ)
    (hq : ∀ t i, HasDerivAt (fun s => q s i) (-laplace w (q t) i) t)
    (t : ℝ) :
    HasDerivAt (fun s => ∑ i, (q s i - c i)^2)
      (-2 * ∑ i, (q t i - c i) * laplace w (fun j => q t j - c j) i) t := by
  have heq : ∀ i, laplace w (fun j => q t j - c j) i = laplace w (q t) i := by
    intro i
    change (laplaceLinear w (q t - c)) i = _
    rw [map_sub]
    change laplace w (q t) i - laplace w c i = _
    rw [hc i, sub_zero]
  have hd := HasDerivAt.fun_sum (fun i (_ : i ∈ (univ : Finset (Fin n))) =>
    ((hq t i).sub_const (c i)).pow 2)
  have he : (∑ i, 2 * (q t i - c i) ^ (2 - 1) * -laplace w (q t) i) =
      -2 * ∑ i, (q t i - c i) * laplace w (fun j => q t j - c j) i := by
    rw [mul_sum]
    apply sum_congr rfl
    intro i hi
    rw [heq i]
    norm_num
    ring
  simpa only [Pi.pow_apply, Nat.cast_ofNat, he] using hd

theorem diffusion_energy_antitone {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) (hw : ∀ i j, 0 ≤ w i j)
    (c : Fin n → ℝ) (hc : ∀ i, laplace w c i = 0)
    (q : ℝ → Fin n → ℝ)
    (hq : ∀ t i, HasDerivAt (fun s => q s i) (-laplace w (q t) i) t) :
    Antitone (fun s => ∑ i, (q s i - c i)^2) := by
  apply antitone_of_deriv_nonpos (fun t => (diffusion_energy_derivative w c hc q hq t).differentiableAt)
  intro t
  rw [(diffusion_energy_derivative w c hc q hq t).deriv]
  have hn := laplace_energy_nonnegative w hs hw (fun i => q t i - c i)
  linarith

/-- Iteration uses the registered weighted Euler update, with no numerical approximation. -/
def eulerState {n : ℕ} (w : Fin n → Fin n → ℝ) (h : ℝ) (x : Fin n → ℝ) :
    ℕ → (Fin n → ℝ)
  | 0 => x
  | k + 1 => euler w h (eulerState w h x k)

theorem euler_nonnegative_all_times {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hw : ∀ i j, 0 ≤ w i j) (h : ℝ) (hh : 0 ≤ h)
    (hd : ∀ i, h * degree w i ≤ 1) (x : Fin n → ℝ) (hx : ∀ i, 0 ≤ x i)
    (k : ℕ) : ∀ i, 0 ≤ eulerState w h x k i := by
  induction k with
  | zero => exact hx
  | succ k ih => exact euler_nonnegative_sufficient w hw h hh hd _ ih

theorem euler_component_mass_all_times {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) (S : Finset (Fin n))
    (hclosed : ∀ i ∈ S, ∀ j, j ∉ S → w i j = 0)
    (h : ℝ) (x : Fin n → ℝ) (k : ℕ) :
    ∑ i ∈ S, eulerState w h x k i = ∑ i ∈ S, x i := by
  induction k with
  | zero => rfl
  | succ k ih =>
    simp only [eulerState, euler, sum_sub_distrib, ← mul_sum,
      laplace_component_mass_zero w hs S hclosed, mul_zero, sub_zero, ih]

theorem euler_zero_graph_all_times {n : ℕ} (h : ℝ) (x : Fin n → ℝ) (k : ℕ) :
    eulerState (fun _ _ => 0) h x k = x := by
  induction k with
  | zero => rfl
  | succ k ih =>
    funext i
    simp [eulerState, ih, euler, laplace]

def unitEdge (i j : Fin 2) : ℝ := if i = j then 0 else 1

def swapTwo (x : Fin 2 → ℝ) : Fin 2 → ℝ := ![x 1, x 0]

theorem euler_boundary_unit_edge (x : Fin 2 → ℝ) :
    euler unitEdge 1 x = swapTwo x := by
  funext i
  fin_cases i <;> simp [euler, laplace, unitEdge, swapTwo, Fin.sum_univ_two]

theorem euler_boundary_even (x : Fin 2 → ℝ) (k : ℕ) :
    eulerState unitEdge 1 x (2 * k) = x := by
  induction k with
  | zero => rfl
  | succ k ih =>
    rw [show 2 * (k + 1) = (2 * k + 1) + 1 by omega]
    simp only [eulerState, ih, euler_boundary_unit_edge]
    funext i
    fin_cases i <;> rfl

theorem euler_boundary_odd (x : Fin 2 → ℝ) (k : ℕ) :
    eulerState unitEdge 1 x (2 * k + 1) = swapTwo x := by
  simp only [eulerState, euler_boundary_even, euler_boundary_unit_edge]

/-- The nonnegative two-node boundary trajectory has two distinct constant subsequences. -/
theorem euler_boundary_two_distinct_subsequences (k : ℕ) :
    eulerState unitEdge 1 (![1, 0] : Fin 2 → ℝ) (2 * k) 0 = 1 ∧
    eulerState unitEdge 1 (![1, 0] : Fin 2 → ℝ) (2 * k + 1) 0 = 0 := by
  rw [euler_boundary_even, euler_boundary_odd]
  norm_num [swapTwo]

theorem euler_boundary_has_no_limit (l : ℝ) :
    ¬ Filter.Tendsto (fun k : ℕ => eulerState unitEdge 1 (![1, 0] : Fin 2 → ℝ) k 0)
        Filter.atTop (nhds l) := by
  intro h
  have heven : Filter.Tendsto (fun k : ℕ => 2 * k) Filter.atTop Filter.atTop :=
    Filter.tendsto_atTop_mono (fun k => by change k ≤ 2 * k; omega) Filter.tendsto_id
  have hodd : Filter.Tendsto (fun k : ℕ => 2 * k + 1) Filter.atTop Filter.atTop :=
    Filter.tendsto_atTop_mono (fun k => by change k ≤ 2 * k + 1; omega) Filter.tendsto_id
  have h1 : Filter.Tendsto (fun _ : ℕ => (1 : ℝ)) Filter.atTop (nhds l) := by
    simpa only [Function.comp_def, euler_boundary_even, Matrix.cons_val_zero] using h.comp heven
  have h0 : Filter.Tendsto (fun _ : ℕ => (0 : ℝ)) Filter.atTop (nhds l) := by
    simpa [Function.comp_def, euler_boundary_odd, swapTwo] using h.comp hodd
  have hl1 : l = 1 := tendsto_nhds_unique h1 tendsto_const_nhds
  have hl0 : l = 0 := tendsto_nhds_unique h0 tendsto_const_nhds
  linarith

/-- The four-node star from the registered norm-stability/positivity comparison. -/
def starFour (i j : Fin 4) : ℝ :=
  if i = 0 then (if j = 0 then 0 else 1) else (if j = 0 then 1 else 0)

theorem euler_star_norm_energy_identity (x : Fin 4 → ℝ) :
    (∑ i, x i ^ 2) - ∑ i, (euler starFour (2 / 5) x i) ^ 2 =
      (4 / 25) * ((x 0 - x 1)^2 + (x 0 - x 2)^2 + (x 0 - x 3)^2 +
        (x 1 - x 2)^2 + (x 1 - x 3)^2 + (x 2 - x 3)^2) := by
  norm_num [euler, laplace, starFour, Fin.sum_univ_succ]
  simp only [show (Fin.succ (2 : Fin 3)) = (3 : Fin 4) from rfl]
  ring

theorem euler_star_norm_stable (x : Fin 4 → ℝ) :
    (∑ i, (euler starFour (2 / 5) x i) ^ 2) ≤ ∑ i, x i ^ 2 := by
  have h := euler_star_norm_energy_identity x
  have hn : (0 : ℝ) ≤ (4 / 25) * ((x 0 - x 1)^2 + (x 0 - x 2)^2 + (x 0 - x 3)^2 +
        (x 1 - x 2)^2 + (x 1 - x 3)^2 + (x 2 - x 3)^2) := by positivity
  linarith

theorem euler_star_not_positive :
    (∀ i, (0 : ℝ) ≤ (![1, 0, 0, 0] : Fin 4 → ℝ) i) ∧
      euler starFour (2 / 5) (![1, 0, 0, 0] : Fin 4 → ℝ) 0 = -(1 / 5) := by
  constructor
  · intro i; fin_cases i <;> norm_num
  · norm_num [euler, laplace, starFour, Fin.sum_univ_succ]

end KEUM
