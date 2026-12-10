"""Exact rational least-squares fitting for tensor-product NURBS surfaces."""
from fractions import Fraction

from sketch import Q, ModelError, number, v
import surface


_MAX_CONTROLS = 64
_MAX_SAMPLES = 512


def _invalid(message):
    raise ModelError('INVALID_FIT', message)


def _basis(degree, knots, count, parameter):
    """Return all scalar Cox--de Boor basis values at one parameter."""
    if not knots[degree] <= parameter <= knots[count]:
        _invalid('Sample parameter is outside the exact knot domain.')
    values = [Q(1) if knots[i] <= parameter < knots[i + 1] else Q(0)
              for i in range(count + degree)]
    if parameter == knots[count]:
        last = count - 1
        while last >= 0 and knots[last] == parameter:
            last -= 1
        values = [Q(1) if i == last else Q(0) for i in range(count + degree)]
    for order in range(1, degree + 1):
        next_values = []
        for i in range(count + degree - order):
            left_den = knots[i + order] - knots[i]
            right_den = knots[i + order + 1] - knots[i + 1]
            left = ((parameter - knots[i]) / left_den * values[i]
                    if left_den else Q(0))
            right = ((knots[i + order + 1] - parameter) / right_den * values[i + 1]
                     if right_den else Q(0))
            next_values.append(left + right)
        values = next_values
    return values[:count]


def _solve(matrix, rhs, size):
    augmented = [list(row) + [value] for row, value in zip(matrix, rhs)]
    rank = 0
    for column in range(size):
        pivot = next((row for row in range(rank, size)
                      if augmented[row][column] != 0), None)
        if pivot is None:
            continue
        augmented[rank], augmented[pivot] = augmented[pivot], augmented[rank]
        divisor = augmented[rank][column]
        augmented[rank] = [value / divisor for value in augmented[rank]]
        for row in range(size):
            if row == rank or augmented[row][column] == 0:
                continue
            factor = augmented[row][column]
            augmented[row] = [a - factor * b
                              for a, b in zip(augmented[row], augmented[rank])]
        rank += 1
    if rank != size:
        _invalid('Design matrix is rank deficient. Use more independent UV samples or fewer control points.')
    return [augmented[row][-1] for row in range(size)], rank


def fit(spec, params):
    """Fit a unit-weight tensor-product NURBS control net exactly over rational samples."""
    if not isinstance(spec, dict):
        _invalid('Surface fit specification must be an object.')
    params = params if isinstance(params, dict) else {}
    raw_samples = spec.get('samples')
    if not isinstance(raw_samples, list) or not raw_samples:
        _invalid('samples must be a nonempty list.')
    if len(raw_samples) > _MAX_SAMPLES:
        _invalid('A surface fit accepts at most 512 samples.')
    u_degree = spec.get('uDegree')
    v_degree = spec.get('vDegree')
    u_count = spec.get('uCount')
    v_count = spec.get('vCount')
    if any(type(value) is not int or value < 1 for value in (u_degree, v_degree)):
        _invalid('uDegree and vDegree must be positive integers.')
    if any(type(value) is not int or not 2 <= value <= 16 for value in (u_count, v_count)):
        _invalid('uCount and vCount must be integers between two and sixteen.')
    if u_degree >= u_count or v_degree >= v_count:
        _invalid('Each degree must be less than its control count.')
    control_count = u_count * v_count
    if control_count > _MAX_CONTROLS:
        _invalid('A surface fit accepts at most 64 control points.')

    try:
        raw_u_knots = spec.get('uKnots', surface.clamped_knots(u_degree, u_count))
        raw_v_knots = spec.get('vKnots', surface.clamped_knots(v_degree, v_count))
        if not isinstance(raw_u_knots, list) or not isinstance(raw_v_knots, list):
            raise ModelError('INVALID_SPLINE', 'Knot vectors must be lists.')
        u_knots = [number(value, params) for value in raw_u_knots]
        v_knots = [number(value, params) for value in raw_v_knots]
        surface.validate(u_degree, u_count, u_knots)
        surface.validate(v_degree, v_count, v_knots)
    except ModelError as error:
        if error.code == 'INVALID_SPLINE':
            raise
        _invalid(str(error))

    size = control_count
    normal = [[Q(0) for _ in range(size)] for _ in range(size)]
    coordinates = [[Q(0) for _ in range(size)] for _ in range(3)]
    parsed_samples = []
    for sample in raw_samples:
        if not isinstance(sample, dict):
            _invalid('Each sample must be an object.')
        try:
            u = number(sample['u'], params)
            vv = number(sample['v'], params)
            point = v(sample['point'], 3, params)
            sample_weight = number(sample.get('weight', 1), params)
        except (KeyError, ModelError, TypeError, ValueError) as error:
            if isinstance(error, ModelError):
                raise
            _invalid('Each sample needs exact u, v, and three-dimensional point values.')
        if sample_weight <= 0:
            _invalid('Sample weights must be positive.')
        u_basis = _basis(u_degree, u_knots, u_count, u)
        v_basis = _basis(v_degree, v_knots, v_count, vv)
        row = [u_basis[i] * v_basis[j]
               for i in range(u_count) for j in range(v_count)]
        parsed_samples.append((row, point, sample_weight))
        for a in range(size):
            normal[a][a] += sample_weight * row[a] * row[a]
            for b in range(a):
                value = sample_weight * row[a] * row[b]
                normal[a][b] += value
                normal[b][a] += value
            for coordinate in range(3):
                coordinates[coordinate][a] += sample_weight * row[a] * point[coordinate]

    solved = []
    rank = None
    for coordinate_rhs in coordinates:
        solution, coordinate_rank = _solve(normal, coordinate_rhs, size)
        solved.append(solution)
        rank = coordinate_rank

    control_net = [[[solved[coordinate][i * v_count + j]
                          for coordinate in range(3)]
                    for j in range(v_count)]
                   for i in range(u_count)]
    surface_data = surface.surface({
        'type': 'nurbs_surface',
        'uDegree': u_degree,
        'vDegree': v_degree,
        'controlNet': control_net,
        'weights': [[Q(1)] * v_count for _ in range(u_count)],
        'uKnots': u_knots,
        'vKnots': v_knots,
    }, {})

    squared_residuals = []
    weighted_squared_residual = Q(0)
    for row, point, sample_weight in parsed_samples:
        fitted = tuple(sum(row[i] * control_net[i // v_count][i % v_count][coordinate]
                           for i in range(size))
                       for coordinate in range(3))
        squared = sum((fitted[coordinate] - point[coordinate]) ** 2
                      for coordinate in range(3))
        squared_residuals.append(squared)
        weighted_squared_residual += sample_weight * squared

    return {
        'surface': surface_data,
        'fit': {
            'sampleCount': len(parsed_samples),
            'weightedSquaredResidualMm2': weighted_squared_residual,
            'maxSquaredResidualMm2': max(squared_residuals, default=Q(0)),
            'rank': rank,
            'method': 'exact_rational_least_squares',
        },
    }
