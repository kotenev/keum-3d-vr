import Std
namespace Closure

-- Local angular response under the two geometric assumptions.
theorem degeneracy (g : Rat) : g + 1 = (g + 2) - 1 := by grind
theorem distinct (g : Rat) : g - 1 ≠ g + 1 := by grind
theorem resolved (a b l u : Rat)
    (narrow : b - a + (u - l) < 2)
    (outside : a + 1 ≤ u) (inside : l ≤ b - 1) : False := by grind

-- Gas O3, gas O2 and O stored on the surface.
theorem conserved (x y z d : Rat) :
    3 * (x - d) + 2 * (y + d) + (z + d) = 3*x + 2*y + z := by grind

#print axioms degeneracy
#print axioms distinct
#print axioms resolved
#print axioms conserved
end Closure
