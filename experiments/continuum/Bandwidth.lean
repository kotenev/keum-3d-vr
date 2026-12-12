import Std

namespace KEUM.Bandwidth

/-- p is the detuning ω₀²−ωᵣ², f is the oscillator strength and a is the
    susceptibility at red. The resonance is outside [ωᵣ², ωᵣ² + gap]. -/
structure Pole (gap : Rat) where
  p : Rat
  f : Rat
  a : Rat
  positive : 0 < f
  red : p * a = f
  transparent : p < 0 ∨ gap < p

theorem single {gap : Rat} (wide : 0 < gap) (r : Pole gap) :
    gap * r.a < r.f := by
  have pos := r.positive
  have eq := r.red
  rcases r.transparent with h | h
  · have neg : r.a < 0 := by
      by_cases k : r.a < 0
      · exact k
      · have ge : 0 ≤ r.a := by grind
        have le := Rat.mul_le_mul_of_nonneg_right (Rat.le_of_lt h) ge
        grind
    have lt := Rat.mul_lt_mul_of_pos_left neg wide
    grind
  · have pa : 0 < r.a := by
      by_cases k : 0 < r.a
      · exact k
      · have le : r.a ≤ 0 := by grind
        have pp : 0 ≤ r.p := by grind
        have bound := Rat.mul_le_mul_of_nonneg_left le pp
        grind
    have lt := Rat.mul_lt_mul_of_pos_right h pa
    grind

theorem finiteSpectrum {gap : Rat} (wide : 0 < gap) (r : Pole gap)
    (rs : List (Pole gap)) :
    gap * (r.a + (rs.map Pole.a).sum) < r.f + (rs.map Pole.f).sum := by
  induction rs with
  | nil =>
    have lt := single wide r
    simp only [List.map_nil, List.sum_nil]
    grind
  | cons s ss ih =>
    simp only [List.map_cons, List.sum_cons]
    have lt := single wide s
    grind

#print axioms finiteSpectrum
end KEUM.Bandwidth
