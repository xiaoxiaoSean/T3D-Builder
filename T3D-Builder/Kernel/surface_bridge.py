"""Exact polynomial Bezier bridges between first.uMax and second.uMin.

``bridge(first_shape, second_shape, spec, params)`` returns a shape containing
one exact_surface primitive. The caller resolves firstSurfaceId/secondSurfaceId.
Spec accepts continuity (G0 by default), positive rational firstScale/secondScale
(both default to 1), reverseSecondV (False), and allowCollapse (False). Optional
firstEdge/secondEdge must be uMax/uMin. IDs, when supplied, are copied to metadata.

Both inputs must contain one untrimmed polynomial tensor-product Bezier patch,
with matching U/V degrees and V domains/knots. Each patch may have its own
positive constant weight and U domain. Bridge U is [0, 1], with degree 1/3/5.
The original V domain and knot vector are retained. Reversal means evaluating
the second surface at vMin + vMax - v, without reversing its U derivatives.

The primitive's continuity metadata contains exact coefficient-wise boundary
jet identities in the common V basis. Differentiation in V also proves the
corresponding tangential/mixed identities. This certifies scaled parametric
jets, without certifying immersion, injectivity, or absence of singularities.
For G0, identical boundary curves require allowCollapse=True. Partial/local
collapse and other degeneracies are not classified.
"""

from sketch import Q, ModelError, number
import surface


_ORDERS = {'G0': 0, 'G1': 1, 'G2': 2}
_JET_NAMES = ('position', 'u', 'uu')


def _invalid(message):
    raise ModelError('INVALID_BRIDGE', message)


def _unsupported(message):
    raise ModelError('UNSUPPORTED_EXACT_OPERATION', message)


def _source(shape, label):
    """Normalize resolved kernel data through the existing surface validator."""
    parts = shape.get('primitives') if isinstance(shape, dict) else None
    if (not isinstance(parts, list) or len(parts) != 1
            or not isinstance(parts[0], dict)
            or parts[0].get('type') != 'exact_surface'):
        raise ModelError('INVALID_REFERENCE',
                         f'{label} must contain exactly one exact_surface patch.')
    patch = parts[0]
    raw = patch.get('surface')
    required = ('uDegree', 'vDegree', 'controlNet', 'weights', 'uKnots',
                'vKnots', 'uDomain', 'vDomain')
    if (not isinstance(raw, dict) or raw.get('type') != 'nurbs_surface'
            or any(key not in raw for key in required)):
        _invalid(f'{label} has incomplete resolved surface data.')
    net = raw['controlNet']
    if (not isinstance(net, list) or not 2 <= len(net) <= 16
            or any(not isinstance(row, list) or not 2 <= len(row) <= 16
                   for row in net)):
        _invalid(f'{label} needs a rectangular 2..16 by 2..16 control net.')
    if any(not isinstance(point, (list, tuple)) or len(point) != 3
           for row in net for point in row):
        _invalid(f'{label} control points need three exact coordinates.')
    # Kernel points are tuples, whereas surface.surface's public input is lists.
    normalized = surface.surface({
        'uDegree': raw['uDegree'],
        'vDegree': raw['vDegree'],
        'controlNet': [[list(point) for point in row] for row in net],
        'weights': raw['weights'],
        'uKnots': raw['uKnots'],
        'vKnots': raw['vKnots'],
    }, {})
    for axis in ('u', 'v'):
        key = axis + 'Domain'
        domain = raw[key]
        if (not isinstance(domain, (list, tuple)) or len(domain) != 2
                or [number(value, {}) for value in domain] != normalized[key]):
            _invalid(f'{label} {key} does not match its knots.')
        range_key = axis + 'Range'
        if range_key in patch:
            interval = patch[range_key]
            if (not isinstance(interval, (list, tuple)) or len(interval) != 2
                    or [number(value, {}) for value in interval] != normalized[key]):
                _unsupported(f'{label} must use its complete {axis.upper()} domain.')
        degree = normalized[axis + 'Degree']
        count = len(net) if axis == 'u' else len(net[0])
        lo, hi = normalized[key]
        expected_knots = [lo] * (degree + 1) + [hi] * (degree + 1)
        if count != degree + 1 or normalized[axis + 'Knots'] != expected_knots:
            _unsupported(f'{label} must be single-span clamped Bezier in {axis.upper()}.')
    if 'uvLoop' in patch:
        _unsupported(f'{label} UV-loop trims are unsupported.')
    weight = normalized['weights'][0][0]
    if any(value != weight for row in normalized['weights'] for value in row):
        _unsupported(f'{label} requires equal positive weights across the entire net.')
    return normalized


def _endpoint_jets(data, at_end):
    """Return V-basis coefficients of position, d/du and d2/du2."""
    net = data['controlNet']
    degree = data['uDegree']
    width = data['uDomain'][1] - data['uDomain'][0]
    position = net[-1] if at_end else net[0]
    low, high = (net[-2], net[-1]) if at_end else (net[0], net[1])
    first = [[degree * (b - a) / width for a, b in zip(left, right)]
             for left, right in zip(low, high)]
    second = [[Q(0)] * 3 for _ in position]
    if degree >= 2:
        rows = net[-3:] if at_end else net[:3]
        second = [[degree * (degree - 1) * (c - 2 * b + a) / width ** 2
                   for a, b, c in zip(left, middle, right)]
                  for left, middle, right in zip(*rows)]
    return {'position': [list(point) for point in position],
            'u': first, 'uu': second}


def _scaled_jets(jets, scale, order):
    return {name: [[coordinate * scale ** derivative for coordinate in point]
                   for point in jets[name]]
            for derivative, name in enumerate(_JET_NAMES[:order + 1])}


def _endpoint_controls(jets, degree, direction, order):
    """Build rows progressing inward from one endpoint (direction = +1/-1)."""
    position = jets['position']
    rows = [[list(point) for point in position]]
    if order >= 1:
        rows.append([[x + direction * tangent / degree
                      for x, tangent in zip(point, derivative)]
                     for point, derivative in zip(position, jets['u'])])
    if order >= 2:
        rows.append([[2 * neighbor - x + curvature / (degree * (degree - 1))
                      for neighbor, x, curvature in zip(adjacent, point, derivative)]
                     for adjacent, point, derivative in zip(rows[1], position, jets['uu'])])
    return rows


def _proof(source_jets, scale, target_jets, actual_jets, order):
    identities = {name: actual_jets[name] == target_jets[name]
                  for name in _JET_NAMES[:order + 1]}
    if not all(identities.values()):
        raise ModelError('BRIDGE_CONSTRUCTION_FAILED',
                         'Bridge endpoint jet coefficients do not match the constraints.')
    return {'scale': scale, 'sourceJets': source_jets,
            'requiredJets': target_jets, 'bridgeJets': actual_jets,
            'coefficientIdentities': identities}


def bridge(first_shape, second_shape, spec, params):
    """Construct a bridge and exact boundary-jet certificate without mutation.

    Source derivatives use each source's original U parameter. At bridge U=0/1,
    dBridge/dU = scale*dSource/du, and d2Bridge/dU2 = scale**2*d2Source/du2.
    G0 constrains positions only. G1 also constrains first derivatives, and G2
    additionally constrains second derivatives. No approximation is performed.
    """
    if not isinstance(spec, dict):
        _invalid('Bridge spec must be an object.')
    continuity = spec.get('continuity', 'G0')
    if not isinstance(continuity, str) or continuity not in _ORDERS:
        _invalid('continuity must be G0, G1, or G2.')
    order = _ORDERS[continuity]
    for key, expected in (('firstEdge', 'uMax'), ('secondEdge', 'uMin')):
        if spec.get(key, expected) != expected:
            _unsupported('Bridge currently supports only first.uMax to second.uMin.')
    reverse = spec.get('reverseSecondV', False)
    allow_collapse = spec.get('allowCollapse', False)
    if type(reverse) is not bool or type(allow_collapse) is not bool:
        _invalid('reverseSecondV and allowCollapse must be boolean.')
    for key in ('firstSurfaceId', 'secondSurfaceId'):
        if key in spec and (not isinstance(spec[key], str) or not spec[key]):
            _invalid(f'{key} must be a nonempty string when supplied.')
    first_scale = number(spec.get('firstScale', 1), params)
    second_scale = number(spec.get('secondScale', 1), params)
    if first_scale <= 0 or second_scale <= 0:
        _invalid('firstScale and secondScale must be positive rational values.')

    first = _source(first_shape, 'First surface')
    second = _source(second_shape, 'Second surface')
    if any(first[key] != second[key] for key in ('uDegree', 'vDegree')):
        _unsupported('Source surfaces must have identical U and V degrees.')
    if first['vDomain'] != second['vDomain']:
        _unsupported('Source surfaces must have identical V parameter domains.')
    if reverse:
        lo, hi = second['vDomain']
        second['controlNet'] = [list(reversed(row)) for row in second['controlNet']]
        second['vKnots'] = [lo + hi - knot for knot in reversed(second['vKnots'])]
    if first['vKnots'] != second['vKnots']:
        _unsupported('Source V knots must agree after the optional second V reversal.')

    first_jets = _endpoint_jets(first, True)
    second_jets = _endpoint_jets(second, False)
    coincident_boundaries = first_jets['position'] == second_jets['position']
    if order == 0 and coincident_boundaries and not allow_collapse:
        _invalid('G0 boundary curves coincide, collapsing the whole bridge in U. '
                 'Set allowCollapse=true to explicitly allow this degeneration.')
    degree = 2 * order + 1
    first_target = _scaled_jets(first_jets, first_scale, order)
    second_target = _scaled_jets(second_jets, second_scale, order)
    control_net = (_endpoint_controls(first_target, degree, 1, order)
                   + list(reversed(_endpoint_controls(second_target, degree, -1, order))))
    result = surface.surface({
        'uDegree': degree,
        'vDegree': first['vDegree'],
        'controlNet': control_net,
        'weights': [[Q(1)] * len(row) for row in control_net],
        'uKnots': [Q(0)] * (degree + 1) + [Q(1)] * (degree + 1),
        'vKnots': list(first['vKnots']),
    }, {})
    metadata = {
        'requested': continuity,
        'order': order,
        'proof': 'exact_boundary_jet_control_coefficients',
        'basis': {'degree': first['vDegree'], 'knots': list(first['vKnots']),
                  'domain': list(first['vDomain'])},
        'firstEdge': 'uMax',
        'secondEdge': 'uMin',
        'reverseSecondV': reverse,
        'secondVMap': {'factor': Q(-1) if reverse else Q(1),
                       'offset': sum(second['vDomain']) if reverse else Q(0)},
        'first': _proof(first_jets, first_scale, first_target,
                        _endpoint_jets(result, False), order),
        'second': _proof(second_jets, second_scale, second_target,
                         _endpoint_jets(result, True), order),
        'coincidentBoundaryCurves': coincident_boundaries,
        'collapsedInU': order == 0 and coincident_boundaries,
        'allowCollapse': allow_collapse,
        'regularity': 'not_certified',
    }
    for key in ('firstSurfaceId', 'secondSurfaceId'):
        if key in spec:
            metadata[key] = spec[key]
    return {'primitives': [{'type': 'exact_surface', 'surface': result,
                            'continuity': metadata}]}
