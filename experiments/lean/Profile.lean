import Std

/-! Convex mixing of two profiles. Each knot is a residual crossing.
Its mass is the sample weight times the absolute difference of predictions. -/
namespace KEUM.Profile

structure Knot where
  center : Rat
  mass : Rat
  nonneg : 0 ≤ mass

def cost (k : Knot) (x : Rat) : Rat :=
  if x < k.center then k.mass*(k.center-x) else k.mass*(x-k.center)

def slope (k : Knot) (x : Rat) (right : Bool) : Rat :=
  if x > k.center ∨ (x = k.center ∧ right = true) then k.mass else -k.mass

theorem support (k : Knot) (x y : Rat) (right : Bool) :
    cost k x + slope k x right * (y-x) ≤ cost k y := by
  have p := k.nonneg
  have plus : k.mass*(y-k.center) ≤ cost k y := by
    unfold cost
    split
    · have h := Rat.mul_nonneg p (show 0 ≤ k.center-y by grind)
      grind
    · exact Rat.le_refl
  have minus : k.mass*(k.center-y) ≤ cost k y := by
    unfold cost
    split
    · exact Rat.le_refl
    · have h := Rat.mul_nonneg p (show 0 ≤ y-k.center by grind)
      grind
  unfold cost slope at *
  split <;> split <;> grind

def loss (ks : List Knot) (x : Rat) := (ks.map (fun k => cost k x)).sum
def gradient (ks : List Knot) (x : Rat) (right : Bool) :=
  (ks.map (fun k => slope k x right)).sum

theorem lower (ks : List Knot) (x y : Rat) (right : Bool) :
    loss ks x + gradient ks x right*(y-x) ≤ loss ks y := by
  induction ks with
  | nil => simp [loss, gradient]; grind
  | cons k ks ih =>
    have := support k x y right
    unfold loss gradient at *
    simp only [List.map_cons, List.sum_cons, Rat.add_mul]
    grind

/-- A clipped weighted median minimizes validation L1 over all convex blends.
No constraint on the distribution of test observations follows from this. -/
theorem optimal (ks : List Knot) (x : Rat)
    (left : x = 0 ∨ gradient ks x false ≤ 0)
    (right : x = 1 ∨ 0 ≤ gradient ks x true) :
    ∀ y : Rat, 0 ≤ y → y ≤ 1 → loss ks x ≤ loss ks y := by
  intro y lo hi
  by_cases h : x < y
  · have s : 0 ≤ gradient ks x true := by grind
    have := Rat.mul_nonneg s (show 0 ≤ y-x by grind)
    have := lower ks x y true
    grind
  · by_cases eq : x = y
    · rw [eq]; exact Rat.le_refl
    have s : 0 ≤ -gradient ks x false := by grind
    have := Rat.mul_nonneg s (show 0 ≤ x-y by grind)
    have := lower ks x y false
    grind

theorem nonnegative (a b t : Rat) (ha : 0 ≤ a) (hb : 0 ≤ b)
    (ht : 0 ≤ t) (hu : t ≤ 1) : 0 ≤ (1-t)*a+t*b := by
  have := Rat.mul_nonneg (show 0 ≤ 1-t by grind) ha
  have := Rat.mul_nonneg ht hb
  grind

/-- Integer division gives a rigorous one-unit interval for the scaled
normalized error in a nonempty flight. -/
theorem bracket (error total scale : Nat) (positive : 0 < total) :
    (error*scale / total)*total ≤ error*scale ∧
    error*scale < (error*scale / total+1)*total := by
  have := Nat.mod_add_div (error*scale) total
  have := Nat.mod_lt (error*scale) positive
  rw [Nat.add_mul, Nat.one_mul, Nat.mul_comm (error*scale/total)]
  omega

#print axioms support
#print axioms lower
#print axioms optimal
#print axioms nonnegative
#print axioms bracket
end KEUM.Profile

namespace KEUM.Profile

/-- Proportional redistribution within a layer exactly preserves the
post-step column when the initial subcolumns sum to a positive amount. -/
theorem conservative (initial : List Rat) (total : Rat) (pos : 0 < initial.sum) :
    (initial.map (fun x => x * (total/initial.sum))).sum = total := by
  have fact (xs : List Rat) (a : Rat) : (xs.map (fun x => x*a)).sum = xs.sum*a := by
    induction xs with
    | nil => simp
    | cons h t ih =>
      simp only [List.map_cons, List.sum_cons, ih, Rat.add_mul]
  rw [fact, Rat.mul_comm, Rat.div_mul_cancel (by grind)]

#print axioms conservative
end KEUM.Profile
