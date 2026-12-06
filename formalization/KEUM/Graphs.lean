import KEUM.Algebra

noncomputable section
namespace KEUM
open Finset

/-- Weighted undirected Laplacian action, including zero-weight nonedges. -/
def laplace {n : ℕ} (w : Fin n → Fin n → ℝ) (x : Fin n → ℝ) (i : Fin n) : ℝ :=
  ∑ j, w i j * (x i - x j)

def degree {n : ℕ} (w : Fin n → Fin n → ℝ) (i : Fin n) : ℝ := ∑ j, w i j

theorem laplace_mass_zero {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) (x : Fin n → ℝ) :
    ∑ i, laplace w x i = 0 := by
  unfold laplace
  simp_rw [mul_sub, sum_sub_distrib]
  have he : (∑ i, ∑ j, w i j * x j) = ∑ i, ∑ j, w i j * x i := by
    rw [sum_comm]
    apply sum_congr rfl
    intro i hi
    apply sum_congr rfl
    intro j hj
    rw [hs j i]
  rw [he, sub_self]

/-- Exact Dirichlet identity for arbitrary finite real symmetric weights. -/
theorem laplace_energy_identity {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) (x : Fin n → ℝ) :
    2 * (∑ i, x i * laplace w x i) =
      ∑ i, ∑ j, w i j * (x i - x j) ^ 2 := by
  have swap : (∑ i, ∑ j, w i j * (x j * (x j - x i))) =
      ∑ i, ∑ j, w i j * (x i * (x i - x j)) := by
    rw [sum_comm]
    apply sum_congr rfl
    intro i hi
    apply sum_congr rfl
    intro j hj
    rw [hs j i]
  have split : (∑ i, ∑ j, w i j * (x i - x j) ^ 2) =
      (∑ i, ∑ j, w i j * (x i * (x i - x j))) +
      (∑ i, ∑ j, w i j * (x j * (x j - x i))) := by
    rw [← sum_add_distrib]
    apply sum_congr rfl
    intro i hi
    rw [← sum_add_distrib]
    apply sum_congr rfl
    intro j hj
    ring
  have he : (∑ i, x i * laplace w x i) =
      ∑ i, ∑ j, w i j * (x i * (x i - x j)) := by
    unfold laplace
    simp_rw [mul_sum]
    apply sum_congr rfl
    intro i hi
    apply sum_congr rfl
    intro j hj
    ring
  rw [split, swap, he]
  ring

theorem laplace_energy_nonnegative {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) (hw : ∀ i j, 0 ≤ w i j) (x : Fin n → ℝ) :
    0 ≤ ∑ i, x i * laplace w x i := by
  have h := laplace_energy_identity w hs x
  have hnn : 0 ≤ ∑ i, ∑ j, w i j * (x i - x j) ^ 2 := by
    apply sum_nonneg
    intro i hi
    apply sum_nonneg
    intro j hj
    exact mul_nonneg (hw i j) (sq_nonneg _)
  linarith

/-- The nonnegative-row condition in explicit Euler is necessary and sufficient. -/
def euler {n : ℕ} (w : Fin n → Fin n → ℝ) (h : ℝ) (x : Fin n → ℝ) (i : Fin n) : ℝ :=
  x i - h * laplace w x i

theorem euler_convex_form {n : ℕ} (w : Fin n → Fin n → ℝ)
    (h : ℝ) (x : Fin n → ℝ) (i : Fin n) :
    euler w h x i = (1 - h * degree w i) * x i + ∑ j, h * w i j * x j := by
  unfold euler laplace degree
  simp_rw [mul_sub, sum_sub_distrib]
  rw [← sum_mul]
  have he : (∑ j, h * w i j * x j) = h * ∑ j, w i j * x j := by
    rw [mul_sum]
    apply sum_congr rfl
    intro j hj
    ring
  rw [he]
  ring

theorem euler_nonnegative_sufficient {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hw : ∀ i j, 0 ≤ w i j) (h : ℝ) (hh : 0 ≤ h)
    (hd : ∀ i, h * degree w i ≤ 1) (x : Fin n → ℝ) (hx : ∀ i, 0 ≤ x i) :
    ∀ i, 0 ≤ euler w h x i := by
  intro i
  rw [euler_convex_form]
  apply add_nonneg
  · exact mul_nonneg (sub_nonneg.mpr (hd i)) (hx i)
  · apply sum_nonneg
    intro j hj
    exact mul_nonneg (mul_nonneg hh (hw i j)) (hx j)

theorem euler_nonnegative_iff {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hw : ∀ i j, 0 ≤ w i j) (hdiag : ∀ i, w i i = 0) (h : ℝ) (hh : 0 ≤ h) :
    (∀ x : Fin n → ℝ, (∀ i, 0 ≤ x i) → ∀ i, 0 ≤ euler w h x i) ↔
      ∀ i, h * degree w i ≤ 1 := by
  constructor
  · intro hp i
    let x : Fin n → ℝ := fun j => if j = i then 1 else 0
    have hx : ∀ j, (0 : ℝ) ≤ x j := by intro j; dsimp [x]; split_ifs <;> norm_num
    have he := hp x hx i
    rw [euler_convex_form] at he
    simp [x, hdiag] at he
    linarith
  · intro hd
    exact euler_nonnegative_sufficient w hw h hh hd

theorem euler_bound_iff {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hw : ∀ i j, 0 ≤ w i j) (hdiag : ∀ i, w i i = 0)
    (h dmax : ℝ) (hh : 0 ≤ h) (hdmax : 0 < dmax)
    (hupper : ∀ i, degree w i ≤ dmax) (hattained : ∃ i, degree w i = dmax) :
    (∀ x : Fin n → ℝ, (∀ i, 0 ≤ x i) → ∀ i, 0 ≤ euler w h x i) ↔
      h ≤ 1 / dmax := by
  rw [euler_nonnegative_iff w hw hdiag h hh]
  constructor
  · intro hp
    obtain ⟨i, hi⟩ := hattained
    have hpd := hp i
    rw [hi] at hpd
    exact (le_div_iff₀ hdmax).mpr hpd
  · intro hp i
    have hpd := (le_div_iff₀ hdmax).mp hp
    nlinarith [mul_le_mul_of_nonneg_left (hupper i) hh]

theorem euler_mass_conservation {n : ℕ} (w : Fin n → Fin n → ℝ)
    (hs : ∀ i j, w i j = w j i) (h : ℝ) (x : Fin n → ℝ) :
    (∑ i, euler w h x i) = ∑ i, x i := by
  simp only [euler, sum_sub_distrib, ← mul_sum, laplace_mass_zero w hs x, mul_zero, sub_zero]

end KEUM
