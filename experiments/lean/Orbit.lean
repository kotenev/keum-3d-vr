import Std

namespace KEUM.Orbit

/- In observer radii let a = u·p, b = p·p and d = |p-u|², with u·u = 1.
   The rational statement is homogeneous and does not rely on a square root. -/
theorem rayBound (a b d : Rat) (distance : d = 1 - 2*a + b) :
    (1-b)*d ≤ (1-a)*(1-a) := by
  have sq : 0 ≤ (a-b)*(a-b) := by
    by_cases h : 0 ≤ a-b
    · exact Rat.mul_nonneg h h
    · have h' : 0 ≤ b-a := by grind
      have hh := Rat.mul_nonneg h' h'
      have eq : (b-a)*(b-a) = (a-b)*(a-b) := by grind
      grind
  have eq : (1-a)*(1-a) = (1-b)*d + (a-b)*(a-b) := by rw [distance]; grind
  grind

theorem excluded (a b d high : Rat) (distance : d = 1 - 2*a + b)
    (positive : 0 < d) (gap : high*high < 1-b) :
    ¬ ((1-a)*(1-a) ≤ high*high*d) := by
  have h := Rat.mul_lt_mul_of_pos_right gap positive
  have lower := rayBound a b d distance
  grind

theorem defaultOrbit :
    (9425/10000 : Rat)*(9425/10000) <
    1 - (6371000*57*17/(6370998*100*29))*(6371000*57*17/(6370998*100*29)) := by grind

#print axioms rayBound
#print axioms excluded
#print axioms defaultOrbit
end KEUM.Orbit

/- Independent integer audit of the 2024 raw channel table, in tenths of W/m².
   Input is 5 successive rows per block, fields G D N plus their QC flags. -/
def readInt (s : String) : IO Int := do
  match s.toInt? with
  | none => throw <| IO.userError "Invalid integer"
  | some i => return i

def main (args : List String) : IO Unit := do
  let [path] := args | throw <| IO.userError "Expected channel table"
  let rows ← IO.FS.lines path
  if rows.size != 56*1440 then throw <| IO.userError "Incomplete corpus"
  let mut valid := 0
  let mut rejected := 0
  for i in [:rows.size/5] do
    let mut keep := true
    let mut g := 0
    let mut d := 0
    let mut n := 0
    let mut low : Int := 1000000
    let mut high : Int := 0
    for j in [:5] do
      let [a,b,c,x,y,z] := rows[5*i+j]!.splitOn " " | throw <| IO.userError "Bad row"
      let v ← readInt c
      if x != "0" || y != "0" || z != "0" || v < 3000 then keep := false
      g := g + (← readInt a)
      d := d + (← readInt b)
      n := n + v
      low := min low v
      high := max high v
    if keep && 500*(high-low) ≤ 12*n then
      valid := valid+1
      if g < 0 || d < 0 || 95*n ≤ 100000 then throw <| IO.userError "Sign assumption"
      -- The upper channel ratio is below 0.925. Reserve 0.0175 for the angular allowance.
      if 1000*(105*g-95*d+200000) < 925*(95*n-100000) then rejected := rejected+1
  IO.println s!"blocks={valid} below={rejected}"
