"""Exact minimum set distance between finite unions of planar solid cells.

Public entry point: distance(first_shape, second_shape). Each argument is a
kernel primitive or {'primitives': [...]}, using box, prism and polyhedron.
Inputs accept Fraction, int and exact numeric strings, through sketch.number.
Float coordinates, empty solids, curved solids and affine wrappers are rejected.
Polyhedron leaves follow polyhedron.make's closed convex-cell contract. Concave
simple prism profiles are decomposed by polyhedron.from_primitive.

The JSON-ready result contains minimumDistanceMm, squaredDistanceMm2,
closestPoints={'first': [x,y,z], 'second': [x,y,z]}, and status. Rational scalars
use sketch.json_exact (integers or exact strings). A nonsquare distance is
{'sqrt': squaredDistanceMm2}. Closest points are always rational. 'overlapping'
means positive-volume intersection, 'touching' means nonempty intersection with
zero volume, and 'separated' means positive set distance. For either zero case,
the two closest points coincide. An overlap witness may be in the solid interior.

A finite union's distance is the minimum over its cell pairs. Internal cell
interfaces cannot lower this below the set distance, since every candidate is
in its respective solid. Consequently this query needs no union-boundary mesh,
including for overlapping, duplicate, nested and face-sharing cells. Any
positive-volume intersection of finite full-dimensional cell unions includes a
positive-volume cell-pair intersection. All contact pairs must therefore be
checked before reporting touching. Crossing and containment use exact convex
half-space predicates, independently of surface-distance feature candidates.

Integration: import planar_distance and call distance with built shape objects.
This module provides no worker registration or body-ID lookup. No tessellation,
float conversion, approximate tolerance, optional dependency or model mutation is
used. Limits match the convex converter (256 cells per input, 4096 cell pairs,
and its face/vertex/contact-axis limits), with an additional two-million-feature
work limit. Very complex exact inputs can raise ModelError('MODEL_LIMIT', ...).
"""

from math import isqrt

import polyhedron
import prism
from sketch import Q, ModelError, add, sub, mul, dot, number, json_exact, unsupported


__all__ = ['distance']
_MAX_PAIRS = 4096
_MAX_FEATURE_WORK = 2000000


def _invalid(message):
    raise ModelError('INVALID_SOLID', message)


def _point(raw, dimension=3):
    if not isinstance(raw, (list, tuple)) or len(raw) != dimension:
        _invalid(f'Expected {dimension} exact coordinates.')
    return tuple(number(coordinate, {}) for coordinate in raw)


def _sequence(raw, minimum, maximum, description):
    if not isinstance(raw, (list, tuple)) or not minimum <= len(raw) <= maximum:
        _invalid(f'{description} needs {minimum}..{maximum} entries.')
    return raw


def _primitive(raw):
    """Normalize fresh data before invoking the existing convex-cell converter."""
    if not isinstance(raw, dict):
        _invalid('Expected a planar solid primitive.')
    kind = raw.get('type')
    if kind not in ('box', 'prism', 'polyhedron'):
        unsupported('Exact planar distance accepts box, prism and convex polyhedron cells.')
    try:
        if kind == 'box':
            lo, hi = _point(raw['min']), _point(raw['max'])
            if any(a >= b for a, b in zip(lo, hi)):
                _invalid('Box extents must be strictly positive.')
            return {'type': kind, 'min': lo, 'max': hi}
        if kind == 'polyhedron':
            faces = _sequence(raw['faces'], 4, 512, 'A convex solid')
            faces = [[_point(point) for point in
                      _sequence(face, 3, 512, 'A planar face')] for face in faces]
            # Reject invalid shells and normalize outward orientation. In particular,
            # half-space intersection must never silently convexify a concave shell.
            return polyhedron.make(faces)
        frame = raw['frame']
        if not isinstance(frame, dict):
            _invalid('A prism needs an exact orthonormal frame.')
        frame = {key: _point(frame[key]) for key in ('origin', 'xAxis', 'yAxis', 'normal')}
        axes = [frame[key] for key in ('xAxis', 'yAxis', 'normal')]
        if any(dot(axis, axis) != 1 for axis in axes):
            _invalid('Prism frame axes must be exact unit vectors.')
        if any(dot(axes[i], axes[j]) for i, j in ((0, 1), (0, 2), (1, 2))):
            _invalid('Prism frame axes must be exactly perpendicular.')
        height = number(raw['height'], {})
        if height <= 0:
            _invalid('Prism height must be positive.')
        polygon = [_point(point, 2) for point in
                   _sequence(raw['polygon'], 3, 512, 'A prism profile')]
        # profile_polygon validates simplicity and returns the CCW ordering needed
        # by the converter's ear clipping, including for legacy clockwise input.
        polygon = prism.profile_polygon([
            {'type': 'line', 'start': a, 'end': b} for a, b in prism.pairs(polygon)
        ])
        return {'type': kind, 'frame': frame, 'height': height, 'polygon': polygon}
    except KeyError as error:
        _invalid(f'Missing {kind} geometry field {error.args[0]!r}.')


def _cells(shape):
    if not isinstance(shape, dict):
        _invalid('Expected a primitive or a shape containing primitives.')
    parts = shape.get('primitives') if 'primitives' in shape else [shape]
    parts = _sequence(parts, 1, polyhedron.MAX_CELLS, 'A planar cell union')
    cells = []
    for part in parts:
        cells.extend(polyhedron.from_primitive(_primitive(part)))
        if len(cells) > polyhedron.MAX_CELLS:
            raise ModelError('MODEL_LIMIT', 'Planar distance exceeds 256 cells per solid.')
    return [_features(cell) for cell in cells]


def _features(cell):
    faces = cell['faces']
    vertices = polyhedron.vertices(faces)
    edges = sorted({tuple(sorted((a, b))) for face in faces
                    for a, b in zip(face, face[1:] + face[:1])})
    return {'solid': cell, 'vertices': vertices, 'edges': edges,
            'faces': [(face, *polyhedron.plane(face)) for face in faces],
            'bounds': (tuple(map(min, zip(*vertices))), tuple(map(max, zip(*vertices))))}


def _bounds_separate(first, second):
    lo, hi = first['bounds']
    other_lo, other_hi = second['bounds']
    return any(hi[k] < other_lo[k] or other_hi[k] < lo[k] for k in range(3))


def _clip_segment(a, b, faces):
    """Closed exact segment/convex-cell intersection, retaining isolated contacts."""
    lower, upper = Q(0), Q(1)
    direction = sub(b, a)
    for _, normal, offset in faces:
        value = dot(normal, a) - offset
        slope = dot(normal, direction)
        if not slope:
            if value > 0:
                return None
            continue
        parameter = -value / slope
        if slope > 0:
            upper = min(upper, parameter)
        else:
            lower = max(lower, parameter)
        if lower > upper:
            return None
    return add(a, mul(direction, lower))


def _touch_point(first, second):
    # Even a face-interior crossing with no contained input vertex produces an
    # endpoint of a clipped edge. Both directions cover containment and coplanarity.
    for source, target in ((first, second), (second, first)):
        for a, b in source['edges']:
            point = _clip_segment(a, b, target['faces'])
            if point is not None:
                return point
    raise ModelError('INVALID_SOLID', 'Contact classification has no exact intersection witness.')


def _overlap_point(first, second):
    intersection = polyhedron.intersect(first['solid'], second['solid'])
    if intersection is None:
        raise ModelError('INVALID_SOLID', 'Overlap classification has no positive-volume intersection.')
    vertices = polyhedron.vertices(intersection['faces'])
    # A positive-weight average of every vertex lies in a bounded convex solid's
    # strict interior, supplying a common rational point even under containment.
    return mul(tuple(sum(point[k] for point in vertices) for k in range(3)),
               Q(1, len(vertices)))


def _in_face(point, face, normal):
    """Closed simple-polygon membership after exact dominant-axis projection.

    Ray parity handles concave planar boundaries without a convex-fan assumption.
    Current converter cells have convex faces, including triangulated concave
    prism caps. Keeping this predicate polygon-correct also handles collinear
    boundary subdivisions without introducing artificial triangle diagonals.
    """
    drop = max(range(3), key=lambda k: abs(normal[k]))
    axes = [k for k in range(3) if k != drop]
    x, y = (point[k] for k in axes)
    inside = False
    for a, b in zip(face, face[1:] + face[:1]):
        ax, ay = (a[k] for k in axes)
        bx, by = (b[k] for k in axes)
        turn = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
        if not turn and min(ax, bx) <= x <= max(ax, bx) and min(ay, by) <= y <= max(ay, by):
            return True
        if (ay > y) != (by > y):
            hit = ax + (y - ay) * (bx - ax) / (by - ay)
            if hit > x:
                inside = not inside
    return inside


def _point_segment(point, a, b):
    direction = sub(b, a)
    parameter = dot(sub(point, a), direction) / dot(direction, direction)
    return add(a, mul(direction, max(Q(0), min(Q(1), parameter))))


def _edge_candidates(a, b, c, d):
    """All constrained quadratic minimizers for two nondegenerate segments."""
    yield a, _point_segment(a, c, d)
    yield b, _point_segment(b, c, d)
    yield _point_segment(c, a, b), c
    yield _point_segment(d, a, b), d
    u, v, w = sub(b, a), sub(d, c), sub(a, c)
    uu, uv, vv = dot(u, u), dot(u, v), dot(v, v)
    uw, vw = dot(u, w), dot(v, w)
    determinant = uu * vv - uv * uv
    # Parallel segments attain a minimum on one parameter-square boundary, which
    # the four endpoint projections already cover, including collinear overlaps.
    if determinant:
        s = (uv * vw - vv * uw) / determinant
        t = (uu * vw - uv * uw) / determinant
        if 0 <= s <= 1 and 0 <= t <= 1:
            yield add(a, mul(u, s)), add(c, mul(v, t))


def _candidate(first, second):
    delta = sub(first, second)
    return dot(delta, delta), first, second


def _separated_candidates(first, second):
    # For disjoint polyhedra, closest boundary features reduce to a vertex/face
    # projection or an edge/edge minimum. Parallel edge/face and face/face minima
    # have an equally close representative in one of these feature combinations.
    for source, target, reverse in ((first, second, False), (second, first, True)):
        for vertex in source['vertices']:
            for face, normal, offset in target['faces']:
                scale = (dot(normal, vertex) - offset) / dot(normal, normal)
                projected = sub(vertex, mul(normal, scale))
                if _in_face(projected, face, normal):
                    a, b = (projected, vertex) if reverse else (vertex, projected)
                    yield _candidate(a, b)
    for a, b in first['edges']:
        for c, d in second['edges']:
            for point, other in _edge_candidates(a, b, c, d):
                yield _candidate(point, other)


def _work(first, second):
    # Include polygon membership costs and SAT projections, rather than counting
    # only one unit per face regardless of its boundary size.
    av, bv = len(first['vertices']), len(second['vertices'])
    ae, be = len(first['edges']), len(second['edges'])
    af = sum(len(face) for face, _, _ in first['faces'])
    bf = sum(len(face) for face, _, _ in second['faces'])
    return av * bf + bv * af + ae * be * (av + bv + 5)


def _result(squared, first, second, status):
    numerator, denominator = isqrt(squared.numerator), isqrt(squared.denominator)
    if numerator * numerator == squared.numerator and denominator * denominator == squared.denominator:
        minimum = Q(numerator, denominator)
    else:
        minimum = {'sqrt': squared}
    return json_exact({'minimumDistanceMm': minimum, 'squaredDistanceMm2': squared,
                       'closestPoints': {'first': first, 'second': second}, 'status': status})


def distance(first_shape, second_shape):
    """Return exact minimum solid-set distance and rational closest-point witnesses.

    Inputs are copied/normalized locally. Unsupported geometry and invalid/empty
    solids raise ModelError. Existing converter limits and the feature-work limit
    fail explicitly, without returning an approximate or partial distance.
    """
    first_cells, second_cells = _cells(first_shape), _cells(second_shape)
    if len(first_cells) * len(second_cells) > _MAX_PAIRS:
        raise ModelError('MODEL_LIMIT', 'Planar distance exceeds 4096 cell pairs.')
    separated = []
    touching = None
    work = 0
    for first in first_cells:
        for second in second_cells:
            work += _work(first, second)
            if work > _MAX_FEATURE_WORK:
                raise ModelError('MODEL_LIMIT', 'Planar distance exceeds the exact feature-work limit.')
            relation = ('separate' if _bounds_separate(first, second)
                        else polyhedron.contact(first['solid'], second['solid']))
            if relation == 'overlap':
                point = _overlap_point(first, second)
                return _result(Q(0), point, point, 'overlapping')
            if relation == 'touching':
                if touching is None:
                    touching = _touch_point(first, second)
            else:
                separated.append((first, second))
    if touching is not None:
        return _result(Q(0), touching, touching, 'touching')
    best = None
    for first, second in separated:
        for candidate in _separated_candidates(first, second):
            # Lexicographic rational ties make repeated identical queries stable.
            if best is None or candidate < best:
                best = candidate
    if best is None or best[0] <= 0:
        raise ModelError('INVALID_SOLID', 'Separated solids have no positive exact distance witness.')
    return _result(*best, 'separated')
