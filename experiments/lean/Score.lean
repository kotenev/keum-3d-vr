import Profile

/- Independent fixed-point reader. Emit L1 in trillionths for every flight.
The parsed input is a nonnegative integer table in units of 10^10 m^-2. -/
open KEUM.Profile

def readNat (s : String) : IO Nat := do
  match s.toNat? with
  | none => throw <| IO.userError "Invalid natural number"
  | some n => return n

def distance (a b : Nat) : Nat := a-b+(b-a)

def scale : Nat := 1000000000000

def metric (delta total : Nat) : Nat := delta*scale/total

theorem metricRange (d s : Nat) (hs : 0 < s) :
    metric d s*s ≤ d*scale ∧ d*scale < (metric d s+1)*s := bracket d s scale hs

#print axioms metricRange

def main (args : List String) : IO Unit := do
  let [path] := args | throw <| IO.userError "Supply predictions.txt"
  let lines ← IO.FS.lines path
  let mut i := 0
  let mut seen := #[]
  for _ in [:lines.size] do
    if i == lines.size then break
    let [flight, size] := lines[i]!.splitOn " " | throw <| IO.userError "Bad header"
    if seen.contains flight then throw <| IO.userError "Repeated flight"
    seen := seen.push flight
    i := i+1
    let n ← readNat size
    if n == 0 || i+n > lines.size then throw <| IO.userError "Truncated data"
    let mut total := 0
    let mut old := 0
    let mut calendar := 0
    let mut weather := 0
    for _ in [:n] do
      let [a,b,c,d] := lines[i]!.splitOn " " | throw <| IO.userError "Bad profile row"
      let y ← readNat a
      total := total+y
      old := old+distance y (← readNat b)
      calendar := calendar+distance y (← readNat c)
      weather := weather+distance y (← readNat d)
      i := i+1
    if total == 0 then throw <| IO.userError "Empty column"
    IO.println s!"{flight} {n} {metric old total} {metric calendar total} {metric weather total}"
  if seen.isEmpty then throw <| IO.userError "No flights"
