import Std

namespace KEUM.Hydrostatic

/-- 633 nm index for 101.325 kPa, 20 C, RH 50 using the specified B1 approximation. -/
def wall : Rat := 1 + (786/1000000) * (101325/1000) / 293 - (15/1000000000000) * 50 * 560

def lorentz (n : Rat) : Rat := (n*n - 1) / (n*n + 2)

def density (height : Rat) : Rat :=
  let n := wall * 6370998^2 / (6370998 - height)^2
  lorentz n / lorentz wall

theorem densityAtOneKm : (2157/1000 : Rat) < density 1000 := by decide +kernel

/-- At one km, even allowing zero hydrostatic pressure drop, the ideal-gas
    relation with fixed composition rules out T >= 136 K. -/
theorem cold (p t : Rat) (pressureRatio : p ≤ 1)
    (gas : density 1000 * t = p * (29315/100)) : t < 136 := by
  by_cases h : t < 136
  · exact h
  · have lower : 136 ≤ t := by grind
    have pos : 0 < t := by grind
    have a := Rat.mul_lt_mul_of_pos_right densityAtOneKm pos
    have b := Rat.mul_le_mul_of_nonneg_left lower (by decide +kernel : (0 : Rat) ≤ 2157/1000)
    have c := Rat.mul_le_mul_of_nonneg_right pressureRatio (by decide +kernel : (0 : Rat) ≤ 29315/100)
    grind

/-- Lower rectangles, in metres of gas at wall density. The premise relating
    each layer mean to its bottom value is separate from arithmetic. -/
def lowerColumn : Rat :=
  ((List.range 16).map (fun i : Nat => 200 * density (200 * (i : Rat)))).sum

set_option maxRecDepth 8192 in
set_option maxHeartbeats 2000000 in
theorem tooHeavy : (287 : Rat) * (29315/100) < (980665/100000) * lowerColumn := by
  decide +kernel

/-- A nonnegative pressure ratio at 3.2 km contradicts the integrated
    hydrostatic equation when the 16 lower rectangles bound the column. -/
theorem noSupport (column p : Rat) (lower : lowerColumn ≤ column)
    (balance : p * (287 * (29315/100)) + (980665/100000) * column = 287 * (29315/100))
    (nonnegative : 0 ≤ p) : False := by
  have load := Rat.mul_le_mul_of_nonneg_left lower (by decide +kernel : (0 : Rat) ≤ 980665/100000)
  have rest := Rat.mul_nonneg nonnegative (by decide +kernel : (0 : Rat) ≤ 287 * (29315/100))
  have gap := tooHeavy
  grind

#print axioms cold
#print axioms noSupport
end KEUM.Hydrostatic
