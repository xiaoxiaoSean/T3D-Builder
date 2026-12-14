"""Exact 3D rational curves, independent of worker and presentation state.

``domain`` trims the native knot domain (Bezier uses [0, 1]). Tangents are
unnormalized dC/dt, right-sided at interior knots and left-sided at the upper
native endpoint, matching surface.de_boor. At a discontinuity they describe
that selected branch, not a two-sided derivative. bounds describes the tight
axis-aligned box of the curve's closure, including both limits at jumps.
Only sample converts coordinates to float, exclusively for display.
"""
from copy import deepcopy
from math import isqrt

from sketch import Q, ModelError, number, v, dot, sub
import surface


def make(spec, params):
    """Validate a Bezier/NURBS specification and return exact rational data."""
    if not isinstance(spec, dict):
        raise ModelError('INVALID_CURVE', 'Curve specification must be an object.')
    kind = spec.get('type', 'bezier')
    if kind not in ('bezier', 'nurbs'):
        raise ModelError('INVALID_CURVE', 'Curve type must be bezier or nurbs.')
    raw_points = spec.get('controlPoints')
    if not isinstance(raw_points, list) or not 2 <= len(raw_points) <= 16:
        raise ModelError('INVALID_CURVE', 'Use 2..16 three-dimensional control points.')
    points = [v(point, 3, params) for point in raw_points]
    count = len(points)
    degree = spec.get('degree', count - 1 if kind == 'bezier' else None)
    surface.validate_degree(degree, count)
    if kind == 'bezier' and degree != count - 1:
        raise ModelError('INVALID_SPLINE', 'Bezier degree must equal control-point count minus one.')
    raw_weights = spec.get('weights', [1] * count)
    if not isinstance(raw_weights, list) or len(raw_weights) != count:
        raise ModelError('INVALID_SPLINE', 'Weights must match the control-point count.')
    weights = [number(weight, params) for weight in raw_weights]
    if any(weight <= 0 for weight in weights):
        raise ModelError('INVALID_SPLINE', 'Rational weights must be positive.')
    raw_knots = spec.get('knots', surface.clamped_knots(degree, count))
    if not isinstance(raw_knots, list):
        raise ModelError('INVALID_SPLINE', 'Knots must be a list.')
    knots = [number(knot, params) for knot in raw_knots]
    surface.validate(degree, count, knots)
    if kind == 'bezier' and knots != surface.clamped_knots(degree, count):
        raise ModelError('INVALID_SPLINE', 'Bezier knots must be clamped to [0, 1].')
    native = [knots[degree], knots[count]]
    raw_domain = spec.get('domain', native)
    if not isinstance(raw_domain, (list, tuple)) or len(raw_domain) != 2:
        raise ModelError('INVALID_PARAMETER', 'Domain must contain two exact parameters.')
    domain = [number(value, params) for value in raw_domain]
    if not native[0] <= domain[0] < domain[1] <= native[1]:
        raise ModelError('INVALID_PARAMETER', 'Domain must be a nonempty subinterval of the native knot domain.')
    result = dict(type=kind, degree=degree, controlPoints=points,
                  weights=weights, knots=knots, domain=domain)
    if 'id' in spec:
        result['id'] = spec['id']
    result['start'] = evaluate(result, domain[0])['point']
    result['end'] = evaluate(result, domain[1])['point']
    return result


def evaluate(curve, t):
    """Return exact point and tangent dC/dt using surface's branch convention."""
    t = number(t, {})
    if not curve['domain'][0] <= t <= curve['domain'][1]:
        raise ModelError('INVALID_PARAMETER', 'Curve parameter is outside its domain.')
    args = (curve['degree'], curve['controlPoints'], curve['weights'], curve['knots'], t)
    return {'point': surface.rational_eval(*args),
            'tangent': surface.spline_derivative(*args)}


def transform(curve, spec, params):
    """Apply matrix * point + translation exactly. Singular matrices are valid.

    spec accepts a rational 3x3 ``matrix`` (identity by default) and a 3D
    ``translation`` (zero by default). No normalization or angle conversion.
    """
    if not isinstance(spec, dict):
        raise ModelError('INVALID_PARAMETER', 'Transform specification must be an object.')
    raw_matrix = spec.get('matrix', [[1, 0, 0], [0, 1, 0], [0, 0, 1]])
    if not isinstance(raw_matrix, list) or len(raw_matrix) != 3:
        raise ModelError('INVALID_PARAMETER', 'Matrix must have three rows of three rational values.')
    matrix = [v(row, 3, params) for row in raw_matrix]
    translation = v(spec.get('translation', [0, 0, 0]), 3, params)
    result = deepcopy(curve)
    result['controlPoints'] = [
        tuple(sum(row[j] * point[j] for j in range(3)) + offset
              for row, offset in zip(matrix, translation))
        for point in curve['controlPoints']]
    result['start'] = evaluate(result, result['domain'][0])['point']
    result['end'] = evaluate(result, result['domain'][1])['point']
    return result


def _trim(coefficients):
    while len(coefficients) > 1 and coefficients[-1] == 0:
        coefficients.pop()
    return coefficients


def _add(a, b, scale=Q(1)):
    result = list(a) + [Q(0)] * max(0, len(b) - len(a))
    for i, value in enumerate(b):
        result[i] += scale * value
    return _trim(result)


def _multiply(a, b):
    result = [Q(0)] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            result[i + j] += x * y
    return _trim(result)


def _value(coefficients, t):
    value = Q(0)
    for coefficient in reversed(coefficients):
        value = value * t + coefficient
    return value


def _derivative(coefficients):
    return [i * coefficients[i] for i in range(1, len(coefficients))] or [Q(0)]


def _span_polynomials(curve, lo, hi):
    """Interpolate degree+1 interior homogeneous samples exactly in s=(t-lo)/(hi-lo).

    Each nonempty knot span is a polynomial of degree <= degree. Interior
    nodes avoid surface's right-branch choice at repeated span endpoints.
    """
    degree = curve['degree']
    points = [tuple(x * weight for x in point) + (weight,)
              for point, weight in zip(curve['controlPoints'], curve['weights'])]
    nodes = [Q(i + 1, degree + 2) for i in range(degree + 1)]
    values = [surface.de_boor(degree, points, curve['knots'], lo + (hi - lo) * s)
              for s in nodes]
    polynomials = [[Q(0)] for _ in range(4)]
    basis = [Q(1)]
    for index, s in enumerate(nodes):
        divisor = _value(basis, s)
        for axis in range(4):
            coefficient = (values[index][axis] - _value(polynomials[axis], s)) / divisor
            polynomials[axis] = _add(polynomials[axis], [coefficient * x for x in basis])
        basis = _multiply(basis, [-s, Q(1)])
    return polynomials


def _rational_roots(coefficients):
    """Return all roots for certified rational linear/quadratic cases, else None."""
    if len(coefficients) <= 1:
        return []
    if len(coefficients) == 2:
        return [-coefficients[0] / coefficients[1]]
    if len(coefficients) != 3:
        return None
    c, b, a = coefficients
    discriminant = b * b - 4 * a * c
    if discriminant < 0:
        return []
    numerator = isqrt(discriminant.numerator)
    denominator = isqrt(discriminant.denominator)
    if numerator ** 2 != discriminant.numerator or denominator ** 2 != discriminant.denominator:
        return None
    root = Q(numerator, denominator)
    return [(-b - root) / (2 * a), (-b + root) / (2 * a)]


def bounds(curve):
    """Return certified rational extrema or an exact symbolic candidate set.

    ``kind=exact`` gives tight min/max coordinates of the closure. Otherwise
    ``kind=symbolic_stationary_set`` gives homogeneous polynomials X,Y,Z,W
    in ascending powers of s on each span and stationarity polynomials
    X'W-XW', etc. Real roots with 0<s<1, plus both endpoints of every span
    and the selected domain endpoint values, define all extrema candidates.
    A zero stationarity polynomial denotes the whole open span. W is positive.
    ``control_hull`` is only a conservative control-point bounding box.
    """
    points = curve['controlPoints']
    hull = {'kind': 'control_hull',
            'min': tuple(min(p[k] for p in points) for k in range(3)),
            'max': tuple(max(p[k] for p in points) for k in range(3))}
    lo, hi = curve['domain']
    breaks = sorted({lo, hi} | {k for k in curve['knots'] if lo < k < hi})
    candidates = [[evaluate(curve, t)['point'][axis] for t in (lo, hi)]
                  for axis in range(3)]
    spans = []
    certified = True
    for left, right in zip(breaks, breaks[1:]):
        polynomials = _span_polynomials(curve, left, right)
        weight = polynomials[3]
        weight_derivative = _derivative(weight)
        stationary = []
        for axis in range(3):
            coordinate = polynomials[axis]
            numerator = _add(_multiply(_derivative(coordinate), weight),
                             _multiply(coordinate, weight_derivative), -1)
            stationary.append({'axis': axis, 'coefficients': numerator,
                               'set': 'whole_open_span' if numerator == [0] else 'real_roots_in_open_unit_interval'})
            roots = _rational_roots(numerator)
            if roots is None:
                certified = False
                roots = []
            parameters = [Q(0), Q(1)] + [s for s in roots if 0 < s < 1]
            candidates[axis].extend(_value(coordinate, s) / _value(weight, s) for s in parameters)
        spans.append({'interval': [left, right],
                      'homogeneousPowerCoefficients': polynomials,
                      'stationary': stationary})
    common = {'domain': list(curve['domain']), 'control_hull': hull,
              'semantics': 'axis_aligned_bounds_of_curve_closure'}
    if certified:
        return dict(common, kind='exact', min=tuple(map(min, candidates)),
                    max=tuple(map(max, candidates)))
    return dict(common, kind='symbolic_stationary_set', variable='s',
                parameterMap='t = interval[0] + (interval[1] - interval[0]) * s',
                coefficientOrder='ascending', endpointCandidates='both_limits_of_each_span_and_selected_domain_endpoints',
                spans=spans)


def _length_term(first, second):
    delta=sub(second,first); squared=dot(delta,delta)
    if not squared: return None
    numerator,denominator=isqrt(squared.numerator),isqrt(squared.denominator)
    length=(Q(numerator,denominator) if numerator*numerator==squared.numerator
            and denominator*denominator==squared.denominator else {'sqrt':squared})
    return {'start':first,'end':second,'lengthSquaredMm2':squared,'lengthMm':length}


def measure_length(curve):
    """Exact length for piecewise-linear curves; exact bounds for nonlinear arcs.

    Degree-1 rational NURBS are straight on every knot span, so their length is
    an exact sum of rational or single-radical segment lengths.  For higher
    degrees the arc length is generally not an elementary/rational quantity:
    the exact chord is a lower bound and the control-polygon length an upper
    bound (positive weights place each span inside its control hull).
    """
    u0,u1=curve['domain']
    if curve['degree']==1:
        breaks=sorted({u0,u1}|{knot for knot in curve['knots'] if u0<knot<u1})
        points=[evaluate(curve,parameter)['point'] for parameter in breaks]
        terms=[term for first,second in zip(points,points[1:]) if (term:=_length_term(first,second)) is not None]
        result={'lengthStatus':'exact_piecewise_linear','segmentCount':len(terms),'lengthTermsMm':terms}
        if all(isinstance(term['lengthMm'],Q) for term in terms):
            result['lengthMm']=sum((term['lengthMm'] for term in terms),Q(0))
            result['lengthStatus']='exact_rational'
        else:
            result['lengthStatus']='exact_sum_of_radicals'
        return result
    start=evaluate(curve,u0)['point']; end=evaluate(curve,u1)['point']
    chord=_length_term(start,end)
    controls=list(curve['controlPoints'])
    control_terms=[term for first,second in zip(controls,controls[1:])
                   if (term:=_length_term(first,second)) is not None]
    result={'lengthStatus':'bounded_arc_length','segmentCount':len(control_terms),
            'chordLengthMm':chord['lengthMm'] if chord else Q(0),
            'chordLengthSquaredMm2':chord['lengthSquaredMm2'] if chord else Q(0),
            'controlPolygonLengthTermsMm':control_terms,
            'note':'Nonlinear rational arc length is generally not rational; chordLengthMm is an exact lower '
                   'bound and the control-polygon term sum an exact upper bound.'}
    if all(isinstance(term['lengthMm'],Q) for term in control_terms):
        result['controlPolygonLengthMm']=sum((term['lengthMm'] for term in control_terms),Q(0))
    return result


def sample(curve):
    """Return display-only float polylines, split at every knot.

    Each span uses 32 equal parameter steps. Separate polylines preserve
    discontinuities and never connect jumps with a fabricated curve segment.
    Sampling carries no extrema or geometric error guarantee.
    """
    lo, hi = curve['domain']
    breaks = sorted({lo, hi} | {k for k in curve['knots'] if lo < k < hi})
    polylines = []
    for left, right in zip(breaks, breaks[1:]):
        polynomials = _span_polynomials(curve, left, right)
        line = []
        for index in range(33):
            s = Q(index, 32)
            weight = _value(polynomials[3], s)
            line.append(tuple(float(_value(axis, s) / weight) for axis in polynomials[:3]))
        polylines.append(line)
    # A trim ending at a jump selects the right-hand endpoint in evaluate.
    endpoint = tuple(float(x) for x in evaluate(curve, hi)['point'])
    if polylines[-1][-1] != endpoint:
        polylines.append([endpoint])
    return {'kind': 'display_sample', 'polylines': polylines}
