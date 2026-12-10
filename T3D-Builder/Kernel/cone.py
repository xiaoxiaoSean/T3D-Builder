"""Exact cone/frustum primitives and standalone presentation tessellation.

``make`` returns a primitive, ready for ``{'primitives': [p]}``. Classification
and mass properties use geometry.contains and geometry.measure. Bounds use the
same constant/factor/sqrt radical convention as ellipsoid, with explicit
``{'type': 'Min' | 'Max', 'args': (bottom, top)}`` for unresolved extrema.
Mesh indices are flat, matching presentation.mesh. The integration caller may
route apex-bearing frusta here without changing their analytic representation.
"""
import math

from sketch import BASE, Q, ModelError, add, cross, dot, framespec, mul, number, sub


MAX_CIRCLE_SEGMENTS = 65536
MAX_MESH_TRIANGLES = 262144


def make(spec, params):
    """Build on placement.origin along placement.normal, defaulting to XY."""
    if not isinstance(spec, dict) or not {'bottomRadius', 'height'} <= spec.keys():
        raise ModelError('INVALID_PARAMETER', 'Supply bottomRadius and height.')
    bottom = number(spec['bottomRadius'], params)
    top = number(spec.get('topRadius', 0), params)
    height = number(spec['height'], params)
    if bottom < 0 or top < 0 or bottom == top == 0 or height <= 0:
        raise ModelError('INVALID_PARAMETER', 'Radii must be nonnegative with at least one positive radius, and height must be positive.')
    frame = framespec(spec['placement'], params) if 'placement' in spec else BASE['XY']
    return {'type': 'cylinder' if bottom == top else 'frustum',
            'start': frame['origin'], 'end': add(frame['origin'], mul(frame['normal'], height)),
            'radius': bottom, 'endRadius': top, 'innerRadius': Q(0), 'height': height,
            'axis': frame['normal'], 'xAxis': frame['xAxis'], 'yAxis': frame['yAxis']}


def _disk_bound(center, radius, squared, sign):
    value = radius * radius * squared
    numerator, denominator = math.isqrt(value.numerator), math.isqrt(value.denominator)
    if numerator * numerator == value.numerator and denominator * denominator == value.denominator:
        return center + sign * Q(numerator, denominator)
    return {'constant': center, 'factor': Q(sign), 'sqrt': value}


def bounds(p):
    """Return the true world AABB using the convex hull of the two end disks.

    For coordinate i each end contributes c_i +/- r*sqrt(1-axis_i**2).
    Min/Max deliberately remain symbolic when a radical comparison is needed.
    """
    result = {}
    for name, sign, extremum in (('min', -1, min), ('max', 1, max)):
        coordinates = []
        for i in range(3):
            squared = 1 - p['axis'][i]**2
            values = tuple(_disk_bound(p[end][i], p.get(radius,p['radius']), squared, sign)
                           for end, radius in (('start', 'radius'), ('end', 'endRadius')))
            if all(isinstance(value, Q) for value in values):
                coordinates.append(extremum(values))
            else:
                coordinates.append({'type': name.capitalize(), 'args': values})
        result[name] = tuple(coordinates)
    return result


def mesh(p, deviation):
    """Tessellate with circular sagitta <= deviation and explicit size budgets.

    Both rings use the same segment count as presentation's cylinder/frustum
    path. Every positive end gets one ring and a cap center. A zero end gets
    exactly one apex and no cap. All triangles face outward.
    """
    try:
        if isinstance(deviation, bool):
            raise ValueError('boolean deviation')
        limit = Q(deviation)
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        raise ModelError('INVALID_PARAMETER', 'Mesh deviation must be finite and positive.') from None
    if limit <= 0:
        raise ModelError('INVALID_PARAMETER', 'Mesh deviation must be finite and positive.')
    radius = max(p['radius'], p['endRadius'])
    angle = 2 * math.asin(math.sqrt(float(min(Q(1), limit / (2 * radius)))))
    if angle == 0 or math.pi / angle > MAX_CIRCLE_SEGMENTS:
        raise ModelError('MESH_TOO_LARGE', 'Mesh deviation exceeds the circle segment budget.')
    segments = max(12, math.ceil(math.pi / angle))
    triangle_count = segments * (4 if p['radius'] and p['endRadius'] else 2)
    if segments > MAX_CIRCLE_SEGMENTS or triangle_count > MAX_MESH_TRIANGLES:
        raise ModelError('MESH_TOO_LARGE', 'Mesh deviation exceeds the triangle budget.')

    vertices, triangles, rings, centers = [], [], [], []
    for end, key in (('start', 'radius'), ('end', 'endRadius')):
        center = tuple(map(float, p[end]))
        rad = float(p[key])
        ring = []
        if rad:
            for j in range(segments):
                theta = math.tau * j / segments
                ring.append(len(vertices))
                vertices.append(tuple(center[i] + rad * (float(p['xAxis'][i]) * math.cos(theta)
                                                        + float(p['yAxis'][i]) * math.sin(theta))
                                      for i in range(3)))
        centers.append(len(vertices))
        vertices.append(center)
        rings.append(ring)
    bottom, top = rings
    for j in range(segments):
        nxt = (j + 1) % segments
        if bottom:
            triangles.extend((centers[0], bottom[nxt], bottom[j]))
        if top:
            triangles.extend((centers[1], top[j], top[nxt]))
        if bottom and top:
            triangles.extend((bottom[j], bottom[nxt], top[nxt], bottom[j], top[nxt], top[j]))
        elif bottom:
            triangles.extend((bottom[j], bottom[nxt], centers[1]))
        else:
            triangles.extend((centers[0], top[nxt], top[j]))

    interior = tuple(float(value) for value in add(p['start'], mul(p['axis'], p['height'] / 2)))
    for offset in range(0, len(triangles), 3):
        a, b, c = (vertices[index] for index in triangles[offset:offset + 3])
        normal = cross(sub(b, a), sub(c, a))
        if not all(math.isfinite(value) for value in normal) or dot(normal, sub(a, interior)) <= 0:
            raise ModelError('MODEL_LIMIT', 'Mesh triangles collapse at floating point coordinate resolution.')
    return {'vertices': vertices, 'triangles': triangles, 'circleSegments': segments}
