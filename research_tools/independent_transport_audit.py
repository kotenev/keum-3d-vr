"""Finite-campaign arithmetic portability audit, without production solver calls.

Archived bytes, plan, source hashes and semantic flags stay exact. Only the
documented 1-D mass reductions and certified reference diagnostics may differ.
Bounds depend on actual operands, operation counts and eigenpair residuals;
they are not fitted to a platform discrepancy or a physical acceptance limit.
This is an arithmetic portability envelope, not a strict physical-error bound.
Unknown reference-input or non-BLAS diagnostic drift is rejected.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from decimal import Decimal, localcontext, ROUND_FLOOR, ROUND_CEILING
from fractions import Fraction
import gzip
import hashlib
import json
import math
from pathlib import Path
from unittest.mock import patch

import numpy as np

from . import atmosphere_transport_benchmarks as frozen
from .independent_time_height_audit import strict_json, safe_path

SCHEMA = "keum.independent-transport-arithmetic-audit.v2"
UNIT_ROUNDOFF = Fraction(1, 2**53)
# Exact floating reference inputs, independent of the BLAS reduction kernel.
# This deliberately rejects unreviewed exp/sin/sqrt/assembly input changes.
REFERENCE_INPUTS_SHA256 = "89bfdcc01397fe8a89075a6bcb06994aeb8ba43e9ac88cd7e623e8759ea59758"
PLAN_SHA256 = "465b8b898342ba15b354286db70008bfddcd0543721a09a508b702a46463c927"
PUBLISHED_COMMIT = "1fea9a935df171101ee9fafe16de4fb27b245c97"
MANIFEST_FILE_SHA256 = "eef09e42427b810e316f98f2e398516cda9156cc458e328d8110619aaa609a25"
REPORT_FILE_SHA256 = "4e969afc7b8eb316074bdf842b24adfe1ae2fce58af90f8427e960af98c67f40"
# Geometry, exponential arguments, invariant trigonometric values and scalar
# coefficients; exponential outputs are checked independently, not pinned.
STRATIFIED_INPUTS_SHA256 = {
    16:"7a4f7257f1055b0f50985cd1326065e5188be1fd8cf66bc709f10ddcadb70461",
    32:"381d020a5e581e1dce7406972d5d1627c3864d150eedece3fa4b137c24434123",
    64:"7cea0542a1664cf456f9c23359819bd8e0d4a039fdac195c91f128d41b6f3e60",
    128:"9fb12ab1adc8cc8eaeca02475e9e9bc2fc20f92101059433b7f77bef30ea3279",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def strict_equal(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys()==right.keys() and all(strict_equal(left[k],right[k]) for k in left)
    if isinstance(left, list):
        return len(left)==len(right) and all(strict_equal(a,b) for a,b in zip(left,right))
    return left==right


def rational(value):
    if isinstance(value, Fraction):
        return value
    require(not isinstance(value, (bool, np.bool_)), "Boolean used as numerical data")
    value = float(value)
    require(math.isfinite(value), "Nonfinite arithmetic input")
    require(value == 0 or abs(value) >= float.fromhex("0x1p-1022"), "Subnormal input outside arithmetic contract")
    return Fraction.from_float(value)


def gamma(operations):
    require(type(operations) is int and operations >= 0, "Invalid operation count")
    nu = operations * UNIT_ROUNDOFF
    require(nu < 1, "Roundoff bound is undefined")
    return nu / (1 - nu)


@dataclass(frozen=True)
class Interval:
    lo: Fraction
    hi: Fraction

    def __init__(self, lo, hi=None):
        lo = rational(lo)
        hi = lo if hi is None else rational(hi)
        require(lo <= hi, "Reversed interval")
        object.__setattr__(self, "lo", lo)
        object.__setattr__(self, "hi", hi)

    def __add__(self, other):
        other = as_interval(other)
        return Interval(self.lo + other.lo, self.hi + other.hi)

    def __sub__(self, other):
        other = as_interval(other)
        return Interval(self.lo - other.hi, self.hi - other.lo)

    def __mul__(self, other):
        other = as_interval(other)
        values = [a*b for a in (self.lo, self.hi) for b in (other.lo, other.hi)]
        return Interval(min(values), max(values))

    def __truediv__(self, other):
        other = as_interval(other)
        require(not other.lo <= 0 <= other.hi, "Interval denominator crosses zero")
        return self * Interval(1/other.hi, 1/other.lo)

    def absolute(self):
        return Interval(0 if self.lo <= 0 <= self.hi else min(abs(self.lo), abs(self.hi)),
                        max(abs(self.lo), abs(self.hi)))

    def rounded(self, operations=1):
        radius = gamma(operations) * max(abs(self.lo), abs(self.hi))
        return Interval(self.lo-radius, self.hi+radius)

    def contains(self, value):
        return self.lo <= rational(value) <= self.hi

    def json(self):
        return {"lower": math.nextafter(float(self.lo), -math.inf),
                "upper": math.nextafter(float(self.hi), math.inf)}


def as_interval(value):
    return value if isinstance(value, Interval) else Interval(value)


def unary(interval, name):
    """Monotone correctly-rounded Decimal primitive, with outward endpoints."""
    interval = as_interval(interval)
    require(name in ("sqrt", "ln", "exp"), "Unsupported elementary operation")
    require(name != "sqrt" or interval.lo >= 0, "Negative square-root interval")
    require(name != "ln" or interval.lo > 0, "Nonpositive logarithm interval")
    values = []
    with localcontext() as context:
        context.prec = 80
        for value, rounding, direction in ((interval.lo, ROUND_FLOOR, -1),
                                            (interval.hi, ROUND_CEILING, 1)):
            context.rounding = rounding
            endpoint = Decimal(value.numerator)/Decimal(value.denominator)
            result = getattr(endpoint, name)(context=context)
            if result.is_zero() and name in ("sqrt", "ln"):
                values.append(Fraction())
                continue
            result = result.next_minus(context) if direction < 0 else result.next_plus(context)
            if name == "sqrt" and result < 0:
                result = Decimal(0)
            values.append(Fraction(result))
    return Interval(*values)


def log2_interval(interval):
    return unary(interval, "ln") / unary(Interval(2), "ln")


def exact_dot(left, right):
    require(len(left) == len(right) and len(left) > 0, "Dot-product shape differs")
    return sum((rational(a)*rational(b) for a, b in zip(left, right)), Fraction())


def dot_interval(left, right):
    products = [rational(a)*rational(b) for a, b in zip(left, right)]
    require(len(left) == len(right) and bool(products), "Dot-product shape differs")
    centre = sum(products, Fraction())
    # n rounded multiplies and at most n rounded additions; any association/FMA
    # uses no more rounding operations than this conservative 2n count.
    radius = gamma(2*len(products))*sum(map(abs, products), Fraction())
    return Interval(centre-radius, centre+radius)


def sum_interval(values):
    values = [rational(v) for v in values]
    require(bool(values), "Empty reduction")
    centre = sum(values, Fraction())
    radius = gamma(len(values))*sum(map(abs, values), Fraction())
    return Interval(centre-radius, centre+radius)


def maximum(intervals):
    return Interval(max(x.lo for x in intervals), max(x.hi for x in intervals))


def sum_interval_terms(values):
    values = [as_interval(v) for v in values]
    require(bool(values), "Empty interval reduction")
    scale = sum((max(abs(v.lo),abs(v.hi)) for v in values),Fraction())
    radius = gamma(len(values))*scale
    return Interval(sum((v.lo for v in values),Fraction())-radius,
                    sum((v.hi for v in values),Fraction())+radius)


def interval_dot(left, right):
    require(len(left)==len(right) and len(left)>0, "Interval dot-product shape differs")
    return sum_interval_terms([(as_interval(a)*Interval(b)).rounded()
                               for a,b in zip(left,right)])


def budget_interval(initial, final, widths, changes, initial_enclosures=None):
    before = (dot_interval(initial,widths) if initial_enclosures is None else
              interval_dot(initial_enclosures,widths))
    after = dot_interval(final,widths)
    change = sum_interval(changes)
    numerator = ((after-before).rounded()-change).rounded()
    denominator = maximum([before.absolute(), after.absolute(), Interval(1)])
    return (numerator/denominator).rounded()


def faithful_exp(argument, observed):
    """Check this finite-input exp against its exact binary64 rounding bracket.

    This is a checked local contract, not an assumption that every NumPy/libm
    implementation is correctly rounded. Either binary64 neighbour of true
    exp(argument) is permitted; a value beyond those neighbours is rejected.
    """
    argument = rational(argument)
    ideal = Interval(1) if argument==0 else unary(Interval(argument),"exp")
    lower, upper = float(ideal.lo), float(ideal.hi)
    if rational(lower)>ideal.lo:
        lower = math.nextafter(lower,-math.inf)
    if rational(upper)<ideal.hi:
        upper = math.nextafter(upper,math.inf)
    require(lower==upper or math.nextafter(lower,math.inf)==upper,
            "Decimal exponential enclosure does not resolve adjacent binary64 values")
    bound = Interval(lower,upper)
    require(bound.contains(observed),
            f"Exponential violates checked faithful-rounding contract: argument={float(argument)!r}, "
            f"observed={observed!r}, bracket=({lower!r}, {upper!r})")
    return bound


def stratified_reference_inputs(cells):
    require(type(cells) is int and cells in (16,32,64,128), "Unknown stratified reference size")
    p = frozen.DIFFUSION
    length, height = p["length_m"],p["density_scale_height_m"]
    s = np.linspace(0,1,cells+1)
    edges = length*(s+p["grid_stretch"]*np.sin(2*np.pi*s)/(2*np.pi))
    a,k = 1/(2*height),np.pi/length
    rate = p["diffusivity_m2_s"]*(k*k+a*a)
    inputs = {"cells":cells,"edges":edges.tolist(),"widths":np.diff(edges).tolist(),
              "a":a,"k":k,"primitive_denominator":a*a+k*k,
              "background_scale":p["surface_background_m3"]*height,
              "baseline":p["baseline_mixing_ratio"],
              "normalization":p["surface_background_m3"]*p["amplitude_mixing_ratio"],
              "decay_argument":float(-rate*p["duration_s"])}
    # Keep the exact left/right slices of the frozen recipe. A vector function
    # may use a different kernel for an array tail than for its full blocks.
    for name,z in (("left",edges[:-1]),("right",edges[1:])):
        inputs[name] = {"density_arguments":(-z/height).tolist(),
                        "primitive_arguments":(-a*z).tolist(),
                        "sine":np.sin(k*z).tolist(),"cosine":np.cos(k*z).tolist()}
    return inputs


def stratified_envelope(cells):
    """Propagate faithful exp brackets before the cancelling subtractions.

    The fixed binary64 geometry, exp arguments, sine/cosine values and scalar
    coefficients define this finite reference contract. Every arithmetic
    operation after exp is enclosed in the order used by the frozen recipe.
    The same construction covers initial concentrations and final references.
    """
    inputs = stratified_reference_inputs(cells)
    digest = reference_input_digest(inputs)
    require(digest==STRATIFIED_INPUTS_SHA256[cells],
            "Unreviewed stratified reference-input drift")
    a,k = inputs["a"],inputs["k"]
    denominator = inputs["primitive_denominator"]
    widths = np.asarray(inputs["widths"])
    density,primitive,density_bounds,primitive_bounds = {},{},{},{}
    for side in ("left","right"):
        entry = inputs[side]
        density[side] = np.exp(np.asarray(entry["density_arguments"]))
        attenuation = np.exp(np.asarray(entry["primitive_arguments"]))
        density_bounds[side] = [faithful_exp(arg,value) for arg,value in
                               zip(entry["density_arguments"],density[side])]
        attenuation_bounds = [faithful_exp(arg,value) for arg,value in
                              zip(entry["primitive_arguments"],attenuation)]
        sine,cosine = np.asarray(entry["sine"]),np.asarray(entry["cosine"])
        primitive[side] = attenuation*(-a*sine-k*cosine)/denominator
        primitive_bounds[side] = []
        for exp_bound,s,c in zip(attenuation_bounds,sine,cosine):
            first = (Interval(-a)*Interval(s)).rounded()
            second = (Interval(k)*Interval(c)).rounded()
            oscillation = (first-second).rounded()
            product = (exp_bound*oscillation).rounded()
            primitive_bounds[side].append((product/Interval(denominator)).rounded())
    background = inputs["background_scale"]*(density["left"]-density["right"])/widths
    perturbation = (primitive["right"]-primitive["left"])/widths
    background_bounds,perturbation_bounds = [],[]
    for i,width in enumerate(widths):
        difference = (density_bounds["left"][i]-density_bounds["right"][i]).rounded()
        scaled = (Interval(inputs["background_scale"])*difference).rounded()
        background_bounds.append((scaled/Interval(width)).rounded())
        difference = (primitive_bounds["right"][i]-primitive_bounds["left"][i]).rounded()
        perturbation_bounds.append((difference/Interval(width)).rounded())
    values,bounds = [],[]
    for argument in (0.,inputs["decay_argument"]):
        decay = np.exp(argument)
        decay_bound = faithful_exp(argument,decay)
        values.append(inputs["baseline"]*background+inputs["normalization"]*decay*perturbation)
        state = []
        amplitude = (Interval(inputs["normalization"])*decay_bound).rounded()
        for base,perturb in zip(background_bounds,perturbation_bounds):
            baseline = (Interval(inputs["baseline"])*base).rounded()
            transient = (amplitude*perturb).rounded()
            state.append((baseline+transient).rounded())
        bounds.append(state)
    initial,expected = values
    initial_bounds,expected_bounds = bounds
    require(np.array_equal(initial,frozen.stratified_reference(cells,0.)[2]) and
            np.array_equal(expected,frozen.stratified_reference(cells,frozen.DIFFUSION["duration_s"])[2]),
            "Certified stratified execution differs from frozen recipe")
    for state,enclosures in zip(values,bounds):
        require(all(bound.contains(value) for bound,value in zip(enclosures,state)),
                "Stratified reference outside its forward-operation enclosure")
    def radius(state,enclosures):
        return max(max(abs(bound.lo-rational(value)),abs(bound.hi-rational(value)))
                   for bound,value in zip(enclosures,state))
    diagnostics = {"reference_inputs_sha256":digest,"cells":cells,
                   "checked_exponential_values":4*cells+2,
                   "elementary_contract":"observed exp must lie between the adjacent binary64 neighbours of Decimal-enclosed true exp",
                   "initial_maximum_enclosure_radius":float(radius(initial,initial_bounds)),
                   "final_maximum_enclosure_radius":float(radius(expected,expected_bounds)),
                   "initial_reference_uncertainty_propagated_to_budget":True,
                   "normalization":inputs["normalization"]}
    return initial,expected,initial_bounds,expected_bounds,diagnostics


def normalized_rms_interval(actual, expected_enclosures, weights, normalization):
    """The frozen weighted RMS recipe, with reference and reduction uncertainty."""
    require(len(actual)==len(expected_enclosures)==len(weights) and len(weights)>0 and
            all(rational(w)>0 for w in weights) and rational(normalization)>0,
            "Normalized RMS identity differs")
    terms = []
    for value,reference,weight in zip(actual,expected_enclosures,weights):
        difference = (Interval(value)-reference).rounded()
        magnitude = difference.absolute()
        square = Interval(magnitude.lo*magnitude.lo,magnitude.hi*magnitude.hi).rounded()
        terms.append((square*Interval(weight)).rounded())
    numerator = sum_interval_terms(terms)
    numerator = Interval(max(Fraction(),numerator.lo),numerator.hi)
    denominator = sum_interval(weights)
    average = (numerator/denominator).rounded()
    average = Interval(max(Fraction(),average.lo),average.hi)
    return (unary(average,"sqrt").rounded()/Interval(normalization)).rounded()


def frobenius_upper(values):
    return unary(Interval(sum((v*v for v in values), Fraction())), "sqrt").hi


def reference_inputs():
    edges, background, diffusivity, widths, resistance = frozen.heterogeneous_grid()
    count = len(widths)
    lower, upper = 1e-6, 3e-6
    flux = (lower-upper)/np.sum(resistance)
    steady = lower-flux*np.cumsum(resistance[:-1])
    centres = (edges[:-1]+edges[1:])/2
    initial = steady+2e-7*np.sin(np.pi*centres)
    capacity = background*widths
    incidence = np.zeros((count, count+1))
    incidence[np.arange(count), np.arange(count)] = 1
    incidence[np.arange(count), np.arange(1,count+1)] = -1
    laplacian = -(incidence/resistance) @ incidence.T
    transform = np.sqrt(capacity)
    raw = laplacian/transform[:,None]/transform[None,:]
    # scipy.linalg.eigh(lower=True) consumes only the lower triangle. The
    # two divisions above need not yield bitwise-symmetric opposite entries.
    matrix = np.tril(raw)+np.tril(raw,-1).T
    x = transform*(initial-steady)
    return {"raw_matrix":raw.tolist(), "matrix":matrix.tolist(),
            "background":background.tolist(), "transform":transform.tolist(),
            "steady":steady.tolist(), "x":x.tolist(), "widths":widths.tolist()}


def reference_input_digest(inputs):
    return hashlib.sha256(frozen.encoded(inputs)).hexdigest()


def negative_definite_certificate(matrix):
    """Exact LDL^T pivots of the symmetric tridiagonal matrix -A."""
    count = len(matrix)
    require(count == 9 and all(len(row) == count for row in matrix), "Unknown spectral operator size")
    pivots = []
    for i in range(count):
        for j in range(count):
            require(matrix[i][j] == matrix[j][i], "Reference operator is not symmetric")
            require(abs(i-j) <= 1 or matrix[i][j] == 0, "Reference operator is not tridiagonal")
        pivot = -rational(matrix[i][i])
        if i:
            pivot -= rational(matrix[i][i-1])**2/pivots[-1]
        require(pivot > 0, "Reference operator lacks an exact dissipativity certificate")
        pivots.append(pivot)
    return pivots


def amplification_interval(eigenvalue, elapsed, steps):
    value = rational(eigenvalue)*rational(elapsed)
    if steps is None:
        return unary(Interval(value), "exp")
    require(type(steps) is int and steps > 0, "Invalid spectral substeps")
    return Interval((1-value/steps)**(-steps))


def spectral_envelope(steps=None):
    """Independent acceptance enclosure about fixed binary64 reference inputs.

    Contractivity is certified by exact LDL^T, not inferred from computed
    eigenvalues. Duhamel gives (eta+t*rho*||V||)*||x||. For backward Euler,
    telescoping contractive resolvents gives the same s*h=t coefficient.
    The historical eigensystem is not stored, and its residual is not invented.
    We independently enclose the ideal reference using this eigensystem, then
    require both saved and regenerated diagnostics to lie in that enclosure.
    No guarantee of acceptance for every other numerical platform is made.
    """
    inputs = reference_inputs()
    require(reference_input_digest(inputs) == REFERENCE_INPUTS_SHA256,
            "Unreviewed spectral reference-input drift")
    matrix = inputs["matrix"]
    pivots = negative_definite_certificate(matrix)
    eigenvalues, vectors = frozen.eigh(np.asarray(inputs["raw_matrix"]))
    count, elapsed = 9, .4
    require(np.all(np.isfinite(eigenvalues)) and np.max(eigenvalues) < 0,
            "Spectral reference eigenvalues are not dissipative")
    residual = [exact_dot(matrix[i], vectors[:,j])-rational(vectors[i,j])*rational(eigenvalues[j])
                for i in range(count) for j in range(count)]
    orthogonal = [exact_dot(vectors[i,:], vectors[j,:])-int(i==j)
                  for i in range(count) for j in range(count)]
    rho, eta = frobenius_upper(residual), frobenius_upper(orthogonal)
    require(eta < 1, "Spectral basis is not sufficiently orthogonal")
    x, steady = np.asarray(inputs["x"]), np.asarray(inputs["steady"])
    transform, background = np.asarray(inputs["transform"]), np.asarray(inputs["background"])
    amplitude = vectors.T @ x
    factors = (np.exp(eigenvalues*elapsed) if steps is None else
               np.exp(-steps*np.log1p(-eigenvalues*elapsed/steps)))
    factor_intervals = [amplification_interval(float(value),elapsed,steps) for value in eigenvalues]
    require(np.all(np.isfinite(factors)) and np.all(factors>=0) and np.all(factors<=1),
            "Invalid spectral amplification")
    factor_errors = [max(abs(rational(factor)-bound.lo),abs(rational(factor)-bound.hi))
                     for factor,bound in zip(factors,factor_intervals)]
    norm_x = frobenius_upper([rational(v) for v in x])
    norm_v = unary(Interval(1+eta), "sqrt").hi
    representation = (eta+rational(elapsed)*rho*norm_v)*norm_x
    amplitude_bounds = [dot_interval(vectors[:,j],x) for j in range(count)]
    propagated = [amplitude_bounds[j]*factor_intervals[j] for j in range(count)]
    delta = []
    for i in range(count):
        exact = sum((rational(vectors[i,j])*rational(amplitude[j])*rational(factors[j])
                     for j in range(count)), Fraction())
        computed = Interval(0)
        for j in range(count):
            computed = computed+Interval(float(vectors[i,j]))*propagated[j]
        # The second BLAS dot has n products and n additions. Its operands
        # include the separately rounded factor*amplitude multiplication.
        products_scale = sum((abs(rational(vectors[i,j])*rational(amplitude[j])*rational(factors[j]))
                              for j in range(count)),Fraction())
        rounding = gamma(2*count+1)*products_scale
        error = max(abs(computed.lo-exact),abs(computed.hi-exact))+rounding+representation
        # Final transform division, addition of steady state, concentration
        # multiplication: three explicitly counted scalar roundings.
        scaled = error*abs(rational(background[i])/rational(transform[i]))
        final_scale = abs(rational(background[i]))*(abs(rational(steady[i]))+
                      (abs(exact)+error)/abs(rational(transform[i])))
        delta.append(scaled+gamma(3)*final_scale)
    expected = (steady+(vectors @ (amplitude*factors))/transform)*background
    require(np.array_equal(expected,frozen.spectral_reference(elapsed,steps)["final"]),
            "Certified reference execution differs from frozen recipe")
    diagnostics = {"reference_inputs_sha256":REFERENCE_INPUTS_SHA256,
                   "exact_negative_ldlt_min_pivot":float(min(pivots)),
                   "lower_triangle_used":True,
                   "eigen_residual_frobenius_upper":float(rho),
                   "orthogonality_residual_frobenius_upper":float(eta),
                   "state_representation_error_upper":float(representation),
                   "maximum_concentration_enclosure_radius":float(max(delta)),
                   "maximum_amplification_error_from_ideal":float(max(factor_errors)),
                   "steps":steps, "contractivity_certified":True}
    return expected, delta, diagnostics


def weighted_norm(values, weights):
    values, weights = [rational(v) for v in values], [rational(w) for w in weights]
    require(len(values)==len(weights) and bool(values) and all(w>0 for w in weights),
            "Weighted norm identity differs")
    total = sum((w*v*v for v,w in zip(values,weights)),Fraction())
    return unary(Interval(total/sum(weights,Fraction())), "sqrt")


def rms_interval(final, expected, weights, delta):
    differences = [rational(a)-rational(b) for a,b in zip(final,expected)]
    numerator = weighted_norm(differences,weights).rounded(2*len(weights)+8)
    denominator = weighted_norm(expected,weights).rounded(2*len(weights)+8)
    perturbation = weighted_norm(delta,weights).hi
    numerator = Interval(max(Fraction(),numerator.lo-perturbation),numerator.hi+perturbation)
    denominator = Interval(denominator.lo-perturbation,denominator.hi+perturbation)
    require(denominator.lo>0, "Spectral norm is unresolved")
    return (numerator/denominator).rounded()


def bounded_decision(interval, lower=None, upper=None):
    """Never accept a scientific criterion whose arithmetic interval straddles."""
    interval = as_interval(interval)
    lower = None if lower is None else rational(lower)
    upper = None if upper is None else rational(upper)
    if lower==0 and upper is None and interval.lo==interval.hi==0:
        return True  # Exact zero is admissible in the positivity criterion.
    if (lower is None or interval.lo>lower) and (upper is None or interval.hi<upper):
        return True
    if (lower is not None and interval.hi<lower) or (upper is not None and interval.lo>upper):
        return False
    raise ValueError("Arithmetic envelope straddles an unchanged scientific threshold")


def compare_tree(archived, current, envelopes, path="$", differences=None):
    differences = [] if differences is None else differences
    require(type(archived) is type(current), "Report type differs at "+path+
            f": archived={archived!r}, recomputed={current!r}")
    if isinstance(archived,dict):
        require(archived.keys()==current.keys(), "Report keys differ at "+path)
        for key in archived:
            if path=="$" and key=="report_sha256":
                continue  # Both independent digests are validated separately.
            compare_tree(archived[key],current[key],envelopes,path+"."+key,differences)
    elif isinstance(archived,list):
        require(len(archived)==len(current), "Report length differs at "+path)
        for i,(a,b) in enumerate(zip(archived,current)):
            compare_tree(a,b,envelopes,path+"["+str(i)+"]",differences)
    elif path in envelopes:
        bound = envelopes[path]
        require(type(archived) is float and bound.contains(archived) and bound.contains(current),
                "Derived value outside operation envelope at "+path+
                f": archived={archived!r}, recomputed={current!r}, enclosure={bound.json()}")
        if archived!=current:
            differences.append({"path":path,"archived":archived,"recomputed":current,
                                "absolute_difference":abs(archived-current),"envelope":bound.json()})
    else:
        require(archived==current, "Unexplained report difference at "+path+
                f": archived={archived!r}, recomputed={current!r}")
    return differences


def check_linkages(report):
    mappings = {
        "stratified_diffusion_joint_h_dt_path": [(f"stratified_n{n}","continuum_relative_rms") for n in (16,32,64,128)],
        "heterogeneous_diffusion_time": [(f"heterogeneous_dt_{n}","semidiscrete_time_relative_rms") for n in (4,8,16,32)],
        "three_dimensional_advection": [(f"advection_n{n}","continuum_relative_rms") for n in (16,32,64,128,256)]}
    for name,keys in mappings.items():
        values = [report["cases"][task][metric] for task,metric in keys]
        require(report["error_series"][name]==values, "Error-series copy differs: "+name)
        orders = report["observed_orders"][name]
        require(len(orders)==len(values)-1, "Observed-order length differs")
        for i,(a,b) in enumerate(zip(values,values[1:])):
            linked = log2_interval((Interval(a)/Interval(b)).rounded()).rounded(2)
            require(linked.contains(orders[i]), "Observed-order linkage differs: "+name)
    require(report["coarse_advection_order_check"]["observed_order"] ==
            report["observed_orders"]["three_dimensional_advection"][0], "Coarse-order copy differs")


def criterion_decisions(report,envelopes):
    c=frozen.CRITERIA
    def value(task,key):
        return envelopes.get("$.cases."+task+"."+key,Interval(report["cases"][task][key]))
    def orders(name):
        return [envelopes.get("$.observed_orders."+name+"["+str(i)+"]",Interval(v))
                for i,v in enumerate(report["observed_orders"][name])]
    checks={
      "finite_positive_fields":all(bounded_decision(value(t,"minimum_concentration"),lower=0) for t in report["cases"]),
      "mass_budgets":all(bounded_decision(value(t,"relative_budget_residual").absolute(),upper=c["column_budget_relative_residual_max"])
        and bounded_decision(Interval(row.get("maximum_step_relative_budget_residual",0.)),upper=c["column_budget_relative_residual_max"])
        for t,row in report["cases"].items()),
      "independent_discrete_references":all(bounded_decision(value(t,"discrete_reference_relative_rms"),upper=c["discrete_reference_relative_rms_max"])
        for t,row in report["cases"].items() if "discrete_reference_relative_rms" in row),
      "stratified_diffusion_order":all(bounded_decision(v,c["diffusion_continuum_joint_path_order_min"],c["diffusion_continuum_joint_path_order_max"])
        for v in orders("stratified_diffusion_joint_h_dt_path")),
      "stratified_diffusion_accuracy":bounded_decision(value("stratified_n128","continuum_relative_rms"),upper=c["diffusion_continuum_finest_relative_rms_max"]),
      "heterogeneous_diffusion_time_order":all(bounded_decision(v,c["diffusion_semidiscrete_time_order_min"],c["diffusion_semidiscrete_time_order_max"])
        for v in orders("heterogeneous_diffusion_time")),
      "three_dimensional_advection_resolved_four_grid_order":all(bounded_decision(v,c["advection_continuum_order_min"],c["advection_continuum_order_max"])
        for v in orders("three_dimensional_advection")[1:]),
      "three_dimensional_advection_accuracy":bounded_decision(value("advection_n256","continuum_relative_rms"),upper=c["advection_continuum_finest_relative_rms_max"]),
      "steady_flux":bounded_decision(value("heterogeneous_steady","steady_flux_relative_error"),upper=c["discrete_reference_relative_rms_max"]),
      "prescribed_flux_budget":bounded_decision(value("heterogeneous_flux","prescribed_boundary_change_relative_error"),upper=c["column_budget_relative_residual_max"])}
    require(checks==report["checks"], "Scientific check flags differ")
    require(report["component_verification_passed"] is all(checks.values()), "Component acceptance flag differs")
    coarse=bounded_decision(orders("three_dimensional_advection")[0],c["advection_continuum_order_min"],c["advection_continuum_order_max"])
    require(report["coarse_advection_order_check"]["passed"] is coarse and coarse is False,
            "Historical negative coarse-advection result changed")
    for key in ("full_atmosphere_convergence_established","observational_validation","external_radiative_transport_validation"):
        require(report[key] is False,"Physical validation flag changed: "+key)
    return checks


def verify(directory):
    directory=Path(directory)
    def read(name):
        raw=safe_path(directory,name).read_bytes()
        return strict_json(gzip.decompress(raw) if name.endswith(".gz") else raw)
    require(frozen.sha(safe_path(directory,"manifest.json").read_bytes())==MANIFEST_FILE_SHA256,
            "Published transport manifest anchor differs")
    require(frozen.sha(safe_path(directory,"report.json").read_bytes())==REPORT_FILE_SHA256,
            "Published transport report anchor differs")
    manifest=read("manifest.json")
    names={"plan.json","report.json",*(name+".json.gz" for name in frozen.tasks())}
    require(set(manifest)=={"files_sha256"} and set(manifest["files_sha256"])==names,"Transport evidence inventory differs")
    for name,digest in manifest["files_sha256"].items():
        require(frozen.sha(safe_path(directory,name).read_bytes())==digest,"Transport evidence bytes changed: "+name)
    plan,archived=read("plan.json"),read("report.json")
    require(plan["schema"]==frozen.SCHEMA and strict_equal(plan["source_files_sha256"],frozen.sources())
        and plan["plan_sha256"]==PLAN_SHA256
        and plan["plan_sha256"]==frozen.sha(frozen.encoded({k:v for k,v in plan.items() if k!="plan_sha256"}))
        and strict_equal(plan["tasks"],frozen.tasks()) and strict_equal(plan["criteria"],frozen.CRITERIA)
        and strict_equal(plan["diffusion_constants"],frozen.DIFFUSION) and strict_equal(plan["advection_constants"],frozen.ADVECTION),
        "Frozen transport plan or sources differ")
    require(archived["report_sha256"]==frozen.sha(frozen.encoded({k:v for k,v in archived.items() if k!="report_sha256"})),
            "Archived report digest differs")
    records={name:read(name+".json.gz") for name in frozen.tasks()}
    for name,task in frozen.tasks().items():
        require(strict_equal(records[name].get("task"),task),"Transport task identity differs: "+name)
    # The frozen pure references/identity checks remain the campaign recipe.
    # This separate verifier owns the arithmetic envelopes and acceptance.
    with patch.object(frozen.dynamics,"diffuse_column",side_effect=AssertionError("production solver forbidden")), \
         patch.object(frozen.dynamics,"advect_periodic",side_effect=AssertionError("production solver forbidden")):
        current=frozen.summarize(plan,records)
        envelopes,spectral,stratified={},{},{}
        for name,task in frozen.tasks().items():
            if task["kind"]=="advection":
                continue
            result=records[name]
            initial_enclosures=None
            if task["kind"]=="stratified_continuum":
                edges,_,initial,_=frozen.stratified_reference(task["cells"],0.)
                certified_initial,expected,initial_enclosures,reference_enclosures,diagnostics=stratified_envelope(task["cells"])
                require(np.array_equal(initial,certified_initial),"Stratified budget reference differs")
                stratified[name]=diagnostics
                envelopes["$.cases."+name+".continuum_relative_rms"]=normalized_rms_interval(
                    result["final"],reference_enclosures,np.diff(edges),diagnostics["normalization"])
            else:
                ref=frozen.spectral_reference(.4)
                edges,initial=ref["edges"],ref["initial"]
                if task["kind"]=="steady":initial=ref["steady"]
                if task["kind"]=="closed":initial=ref["background"]*1e-6
            envelopes["$.cases."+name+".relative_budget_residual"]=budget_interval(
                initial,result["final"],np.diff(edges),result["boundary_changes_m2"],initial_enclosures)
            if task["kind"]=="heterogeneous_spectral":
                for key,steps in (("semidiscrete_time_relative_rms",None),("discrete_reference_relative_rms",task["steps"])):
                    expected,delta,diagnostics=spectral_envelope(steps)
                    spectral[str(steps)]=diagnostics
                    envelopes["$.cases."+name+"."+key]=rms_interval(result["final"],expected,np.diff(edges),delta)
        for series,prefix,sizes,metric in (
            ("heterogeneous_diffusion_time","heterogeneous_dt_",(4,8,16,32),"semidiscrete_time_relative_rms"),
            ("stratified_diffusion_joint_h_dt_path","stratified_n",(16,32,64,128),"continuum_relative_rms")):
            sequence=[]
            for i,n in enumerate(sizes):
                bound=envelopes[f"$.cases.{prefix}{n}.{metric}"]
                envelopes[f"$.error_series.{series}[{i}]"]=bound
                sequence.append(bound)
            for i,(a,b) in enumerate(zip(sequence,sequence[1:])):
                envelopes[f"$.observed_orders.{series}[{i}]"]=log2_interval((a/b).rounded()).rounded(2)
    check_linkages(archived)
    check_linkages(current)
    differences=compare_tree(archived,current,envelopes)
    checks=criterion_decisions(archived,envelopes)
    criterion_decisions(current,envelopes)
    return {"schema":SCHEMA,"verification_passed":True,"new_production_solver_calls":0,
            "component_verification_passed":all(checks.values()),"checks":checks,
            "coarse_advection_order_check":archived["coarse_advection_order_check"],
            "full_atmosphere_convergence_established":False,"observational_validation":False,
            "external_radiative_transport_validation":False,"plan_sha256":plan["plan_sha256"],
            "archived_report_sha256":archived["report_sha256"],"recomputed_report_sha256":current["report_sha256"],
            "stored_report_file_sha256":manifest["files_sha256"]["report.json"],
            "published_anchor":{"commit":PUBLISHED_COMMIT,"manifest_file_sha256":MANIFEST_FILE_SHA256,
                                "report_file_sha256":REPORT_FILE_SHA256},
            "auditor_source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "arithmetic_policy":{"unit_roundoff":"2^-53","dot_operation_count":"2*n",
                "exact_categories":"all advection, minima, step budgets, identities, strings and flags",
                "stratified_reference":"sealed geometry/trigonometry/arguments; checked faithful exp; forward-operation intervals before cancellation",
                "unsupported_dispatch":"FMA3-disabled advection drift is rejected",
                "unknown_drift":"reject","threshold_straddles":"reject",
                "scope":"arithmetic portability only; not a strict physical-error bound"},
            "reference_diagnostics":spectral,"stratified_reference_diagnostics":stratified,
            "allowed_numeric_paths":sorted(envelopes),
            "numeric_differences":differences,"numeric_difference_count":len(differences),
            "all_original_criteria_recomputed":True,"archive_overwritten":False}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=("verify",))
    parser.add_argument("--directory",type=Path,required=True)
    args=parser.parse_args(argv)
    result=verify(args.directory)
    print(json.dumps(result,indent=2,allow_nan=False))
    return 0 if result["component_verification_passed"] else 1


if __name__=="__main__":
    raise SystemExit(main())
