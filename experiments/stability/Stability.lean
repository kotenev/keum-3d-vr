import Std
namespace Stability

-- The two log-gain errors have a difference b + d*t at each epoch.
theorem cancel_affine (a b c d t u v w offset rate : Rat)
    (symmetry : t + w = u + v) :
    (a + (offset + rate*t)) + (b - (offset + rate*u)) +
    (c - (offset + rate*v)) + (d + (offset + rate*w)) =
    a+b+c+d := by
  have h := congrArg (fun z => rate*z) symmetry
  grind

theorem internal_face (x y flux : Rat) : (x-flux)+(y+flux)=x+y := by grind

theorem sediment_budget (x y ax ay : Rat) :
    (x - ax + ay) + (y - ay) + ax = x + y := by grind

theorem differential_ambiguity (x y zero : Rat) :
    (x+zero)-(y+zero)=x-y := by grind

#print axioms cancel_affine
#print axioms internal_face
#print axioms sediment_budget
#print axioms differential_ambiguity
end Stability
