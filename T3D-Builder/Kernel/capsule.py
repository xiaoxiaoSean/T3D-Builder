"""Exact capsules with hemispherical ends and display-only tessellation.

The host can dispatch capsule primitives to contains/measure/mesh. ``make``
returns one primitive for a shape's ``primitives`` list. A local center is
transformed by the existing placement frame, whose normal is the capsule axis.
Flat ends produce the existing cylinder representation. Analytic operations
use rational arithmetic and piFactor values, independently of mesh deviation.
"""
import math

from sketch import BASE, Q, ModelError, add, cross, dot, framespec, mul, number, sub


MAX_MESH_TRIANGLES = 262144
_PI_UPPER = Q(22, 7)


def _vector(value, params):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ModelError('INVALID_VECTOR', 'Expected three exact coordinates.')
    return tuple(number(coordinate, params) for coordinate in value)


def make(spec, params):
    """Build from radius, totalLength, optional ends, center and placement.

    ``ends`` is ``hemispherical`` by default, or ``flat``. Total length includes
    both hemispheres. A length of twice the radius gives a sphere represented
    by a capsule with segmentHalfLength zero.
    """
    if not isinstance(spec, dict) or not {'radius', 'totalLength'} <= spec.keys():
        raise ModelError('INVALID_PARAMETER', 'Supply radius and totalLength.')
    radius = number(spec['radius'], params)
    length = number(spec['totalLength'], params)
    ends = spec.get('ends', 'hemispherical')
    if ends not in ('hemispherical', 'flat'):
        raise ModelError('INVALID_PARAMETER', 'Capsule ends must be hemispherical or flat.')
    if radius <= 0 or length <= 0:
        raise ModelError('INVALID_PARAMETER', 'Radius and totalLength must be positive.')
    if ends == 'hemispherical' and length < 2 * radius:
        raise ModelError('INVALID_PARAMETER', 'Hemispherical totalLength must be at least twice radius.')
    frame = framespec(spec['placement'], params) if 'placement' in spec else BASE['XY']
    local = _vector(spec.get('center', (0, 0, 0)), params)
    center = tuple(frame['origin'][i] + frame['xAxis'][i] * local[0]
                   + frame['yAxis'][i] * local[1] + frame['normal'][i] * local[2]
                   for i in range(3))
    axis = frame['normal']
    if ends == 'flat':
        offset = mul(axis, length / 2)
        return {'type': 'cylinder', 'start': sub(center, offset),
                'end': add(center, offset), 'radius': radius,
                'endRadius': radius, 'innerRadius': Q(0), 'height': length,
                'axis': axis, 'xAxis': frame['xAxis'], 'yAxis': frame['yAxis']}
    return {'type': 'capsule', 'center': center, 'axis': axis,
            'xAxis': frame['xAxis'], 'yAxis': frame['yAxis'],
            'radius': radius, 'segmentHalfLength': length / 2 - radius}


def contains(p, point):
    """Classify a world point by its exact squared distance to the segment."""
    point = _vector(point, {})
    if p['type'] == 'cylinder':
        delta = sub(point, p['start'])
        height = dot(delta, p['axis'])
        radial = sub(delta, mul(p['axis'], height))
        squared = dot(radial, radial)
        if height < 0 or height > p['height'] or squared > p['radius']**2:
            return 'outside'
        if height == 0 or height == p['height'] or squared == p['radius']**2:
            return 'boundary'
        return 'inside'
    delta = sub(point, p['center'])
    half = p['segmentHalfLength']
    projection = max(-half, min(half, dot(delta, p['axis'])))
    residual = sub(delta, mul(p['axis'], projection))
    squared = dot(residual, residual)
    radius_squared = p['radius']**2
    if squared == radius_squared:
        return 'boundary'
    return 'inside' if squared < radius_squared else 'outside'


def bounds(p):
    """True world AABB from the segment support plus the radius of the ball."""
    if p['type'] == 'cylinder':
        from cone import bounds as cylinder_bounds
        return cylinder_bounds(p)
    center, half, radius = p['center'], p['segmentHalfLength'], p['radius']
    extent = tuple(abs(component) * half + radius for component in p['axis'])
    return {'min': sub(center, extent), 'max': add(center, extent)}


def measure(p):
    """Exact volume, exposed area, centroid and bounds at unit density."""
    radius = p['radius']
    if p['type'] == 'cylinder':
        length = p['height']
        volume = radius**2 * length
        area = 2 * radius * length + 2 * radius**2
        center = mul(add(p['start'], p['end']), Q(1, 2))
        representation = 'exact_analytic_cylinder'
    else:
        length = 2 * p['segmentHalfLength']
        volume = radius**2 * length + Q(4, 3) * radius**3
        area = 2 * radius * length + 4 * radius**2
        center = p['center']
        representation = 'exact_analytic_capsule'
    import mass_properties
    half=length/2
    radial=radius**4*length/4
    axial_moment=radius**2*length**3/12
    if p['type']!='cylinder':
        radial+=Q(4,15)*radius**5
        axial_moment+=Q(4,15)*radius**5+half*radius**4+Q(4,3)*half**2*radius**3
    tensors=mass_properties.axial(center,p['axis'],volume,radial,axial_moment)
    return {**tensors,'volumeMm3': {'piFactor': volume}, 'areaMm2': {'piFactor': area},
            'centroid': center, 'bounds': bounds(p), 'geometryKind': 'solid',
            'solidRepresentation': representation}


def _ceil_sqrt(value):
    result = math.isqrt(value.numerator // value.denominator)
    return result + 1 if result * result < value else result


def mesh(p, deviation):
    """Return a welded, outward display mesh within explicit resource budgets.

    Each hemisphere uses n meridian intervals and m longitude intervals, chosen
    separately using exact upper bounds. For a spherical parameter triangle,
    the interpolation error is at most r*(delta_theta+delta_phi)^2/2, hence at
    most r*(delta_theta^2+delta_phi^2). Each squared-angle term receives one
    quarter of deviation. This also bounds the circular sagittas separately.
    Cylinder axial interpolation is linear and only adds longitude error.
    Parameter-matched interpolation bounds both directions of Hausdorff error,
    including pole fans with coincident corners welded to a single vertex.

    Half of deviation is reserved for floating coordinate roundoff. The poles
    and equators are constructed explicitly. Each equator is shared with the
    cylinder, and a sphere has exactly one equator ring. Indices are flat, as
    in presentation.mesh. Float data is confined to this display operation.
    """
    try:
        if isinstance(deviation, bool):
            raise ValueError('boolean deviation')
        limit = Q(deviation)
    except (ValueError, TypeError, OverflowError, ZeroDivisionError):
        raise ModelError('INVALID_PARAMETER', 'Mesh deviation must be finite and positive.') from None
    if limit <= 0:
        raise ModelError('INVALID_PARAMETER', 'Mesh deviation must be finite and positive.')
    if p['type'] == 'cylinder':
        from cone import mesh as cylinder_mesh
        return cylinder_mesh(p, limit)

    radius, half = p['radius'], p['segmentHalfLength']
    required = radius * _PI_UPPER**2 / limit
    meridian = max(2, _ceil_sqrt(required))
    longitude = max(12, _ceil_sqrt(16 * required))
    ring_count = 2 * meridian if half else 2 * meridian - 1
    triangle_count = 2 * longitude * ring_count
    if triangle_count > MAX_MESH_TRIANGLES:
        raise ModelError('MESH_TOO_LARGE', 'Mesh deviation exceeds the capsule triangle budget.',
                         requiredTriangles=triangle_count, maxTriangles=MAX_MESH_TRIANGLES)

    scale = float(max(abs(value) for value in p['center']) + half + radius)
    if not math.isfinite(scale):
        raise ModelError('MODEL_LIMIT', 'Capsule exceeds finite display coordinate range.')
    roundoff = Q.from_float(256 * math.ulp(scale))
    if roundoff > limit / 2:
        raise ModelError('MODEL_LIMIT', 'Mesh deviation is below world-coordinate floating point resolution.')
    axis = tuple(map(float, p['axis']))
    x_axis = tuple(map(float, p['xAxis']))
    y_axis = tuple(map(float, p['yAxis']))
    rad = float(radius)
    north_center = add(p['center'], mul(p['axis'], half))
    south_center = sub(p['center'], mul(p['axis'], half))
    vertices = [tuple(map(float, add(north_center, mul(p['axis'], radius))))]
    rings = []
    directions = [(math.cos(math.tau * j / longitude), math.sin(math.tau * j / longitude))
                  for j in range(longitude)]

    def ring(center, axial, radial):
        base = tuple(map(float, center))
        start = len(vertices)
        for cosine, sine in directions:
            vertices.append(tuple(base[i] + axis[i] * axial
                                  + radial * (x_axis[i] * cosine + y_axis[i] * sine)
                                  for i in range(3)))
        rings.append(start)

    for k in range(1, meridian):
        theta = math.pi * k / (2 * meridian)
        ring(north_center, rad * math.cos(theta), rad * math.sin(theta))
    ring(north_center, 0.0, rad)
    if half:
        ring(south_center, 0.0, rad)
    for k in range(1, meridian):
        theta = math.pi * k / (2 * meridian)
        ring(south_center, -rad * math.sin(theta), rad * math.cos(theta))
    south = len(vertices)
    vertices.append(tuple(map(float, sub(south_center, mul(p['axis'], radius)))))
    triangles = []
    first = rings[0]
    for j in range(longitude):
        nxt = (j + 1) % longitude
        triangles.extend((0, first + j, first + nxt))
    for upper, lower in zip(rings, rings[1:]):
        for j in range(longitude):
            nxt = (j + 1) % longitude
            triangles.extend((upper + j, lower + j, lower + nxt,
                              upper + j, lower + nxt, upper + nxt))
    last = rings[-1]
    for j in range(longitude):
        triangles.extend((south, last + (j + 1) % longitude, last + j))

    # Reject coordinate collapse instead of returning a degenerate display mesh.
    interior = tuple(map(float, p['center']))
    for offset in range(0, len(triangles), 3):
        a, b, c = (vertices[index] for index in triangles[offset:offset + 3])
        normal = cross(sub(b, a), sub(c, a))
        orientation = dot(normal, sub(a, interior))
        if not math.isfinite(orientation) or orientation <= 0:
            raise ModelError('MODEL_LIMIT', 'Mesh triangles collapse at floating point coordinate resolution.')
    return {'vertices': vertices, 'triangles': triangles,
            'meridianSegments': meridian, 'longitudeSegments': longitude,
            'deviationBound': {'constant': roundoff,
                               'plus': radius * ((_PI_UPPER / (2 * meridian))**2
                                                 + (2 * _PI_UPPER / longitude)**2)}}
