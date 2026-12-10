"""Exact rational ellipsoids, with presentation-only floating point tessellation.

``center`` is expressed in placement coordinates. The stored center is world
space, including placement.origin. Section matrices use homogeneous coordinates
(u, v, 1) in the returned plane frame, whose axes may be non-unit rational
vectors. Every second-moment entry is integral(x_i*x_j dV), at unit density.
Inertia tensors use trace(secondMoment)*I - secondMoment.
"""
import math

from sketch import BASE, Q, ModelError, add, sub, mul, dot, cross, framespec, number


MAX_MESH_TRIANGLES = 262144
_AXIS_KEYS = ('xAxis', 'yAxis', 'normal')


def _vector(value, params):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ModelError('INVALID_VECTOR', 'Expected three exact coordinates.')
    return tuple(number(x, params) for x in value)


def make(spec, params):
    """Construct a solid with positive semiaxes, using existing framespec rules."""
    if not isinstance(spec, dict) or ('radius' in spec) == ('radii' in spec):
        raise ModelError('INVALID_PARAMETER', 'Supply exactly one of radius or radii.')
    if 'radius' in spec:
        radii = (number(spec['radius'], params),) * 3
    else:
        radii = _vector(spec['radii'], params)
    if any(r <= 0 for r in radii):
        raise ModelError('INVALID_PARAMETER', 'Ellipsoid semiaxes must be positive.')
    frame = framespec(spec['placement'], params) if 'placement' in spec else dict(BASE['XY'])
    local = _vector(spec.get('center', [0, 0, 0]), params)
    center = tuple(frame['origin'][i] + sum(frame[key][i] * local[j]
                   for j, key in enumerate(_AXIS_KEYS)) for i in range(3))
    return {'type': 'ellipsoid', 'center': center, 'radii': radii, 'frame': frame}


def _quadratic(p):
    axes = [p['frame'][key] for key in _AXIS_KEYS]
    return tuple(tuple(sum(axes[k][i] * axes[k][j] / p['radii'][k]**2
                           for k in range(3)) for j in range(3)) for i in range(3))


def _form(matrix, a, b):
    return sum(a[i] * matrix[i][j] * b[j] for i in range(len(a)) for j in range(len(b)))


def contains(p, point):
    """Classify a world point without tolerance or tessellation."""
    delta = sub(_vector(point, {}), p['center'])
    value = _form(_quadratic(p), delta, delta)
    if value == 1:
        return 'boundary'
    return 'inside' if value < 1 else 'outside'


def _offset_root(constant, factor, squared):
    numerator = math.isqrt(squared.numerator)
    denominator = math.isqrt(squared.denominator)
    if numerator**2 == squared.numerator and denominator**2 == squared.denominator:
        return constant + factor * Q(numerator, denominator)
    return {'constant': constant, 'factor': factor, 'sqrt': squared}


def _pi_matrix(matrix):
    return [[{'piFactor': value} for value in row] for row in matrix]


def _inertia(moment):
    trace = sum(moment[i][i] for i in range(3))
    return [[(trace if i == j else 0) - moment[i][j] for j in range(3)] for i in range(3)]


def measure(p):
    """Return exact mass properties and support-function world AABB.

    General surface area is the defined parameter integral over the full sphere,
    with theta in [0, pi] and phi in [0, 2*pi]. It is deliberately unevaluated.
    Tensor keys without ``central`` refer to the world origin, in world axes.
    """
    a, b, c = p['radii']
    factor = Q(4, 3) * a * b * c
    center = p['center']
    axes = [p['frame'][key] for key in _AXIS_KEYS]
    support_squared = [sum((axes[k][i] * p['radii'][k])**2 for k in range(3)) for i in range(3)]
    central = [[factor * sum(axes[k][i] * axes[k][j] * p['radii'][k]**2
                            for k in range(3)) / 5 for j in range(3)] for i in range(3)]
    moment = [[central[i][j] + factor * center[i] * center[j] for j in range(3)] for i in range(3)]
    if a == b == c:
        area = {'piFactor': 4 * a**2}
    else:
        area = {
            'type': 'definiteIntegral',
            'variables': [{'name': 'theta', 'lower': Q(0), 'upper': {'piFactor': Q(1)}},
                          {'name': 'phi', 'lower': Q(0), 'upper': {'piFactor': Q(2)}}],
            'integrand': 'sin(theta)*sqrt(b^2*c^2*sin(theta)^2*cos(phi)^2 + '
                         'a^2*c^2*sin(theta)^2*sin(phi)^2 + a^2*b^2*cos(theta)^2)',
            'parameters': {'a': a, 'b': b, 'c': c},
        }
    return {
        'volumeMm3': {'piFactor': factor}, 'areaMm2': area, 'centroid': center,
        'bounds': {
            'min': tuple(_offset_root(center[i], -1, support_squared[i]) for i in range(3)),
            'max': tuple(_offset_root(center[i], 1, support_squared[i]) for i in range(3)),
        },
        'secondMoment': _pi_matrix(moment), 'centralSecondMoment': _pi_matrix(central),
        'inertiaTensor': _pi_matrix(_inertia(moment)),
        'centralInertiaTensor': _pi_matrix(_inertia(central)),
        'density': Q(1), 'momentUnits': 'mm^5',
        'geometryKind': 'solid', 'solidRepresentation': 'exact_analytic_ellipsoid',
    }


def _plane_frame(plane):
    if not isinstance(plane, dict) or 'origin' not in plane or 'normal' not in plane:
        raise ModelError('INVALID_PLANE', 'A plane needs origin and nonzero normal.')
    origin = _vector(plane['origin'], {})
    normal = _vector(plane['normal'], {})
    if not dot(normal, normal):
        raise ModelError('INVALID_PLANE', 'Plane normal must be nonzero.')
    if 'xAxis' in plane:
        x = _vector(plane['xAxis'], {})
    else:
        # Crossing the least-aligned coordinate axis avoids irrational normalization.
        index = min(range(3), key=lambda i: abs(normal[i]))
        seed = tuple(Q(i == index) for i in range(3))
        x = cross(seed, normal)
    y = _vector(plane['yAxis'], {}) if 'yAxis' in plane else cross(normal, x)
    if not dot(x, x) or not dot(y, y) or dot(normal, x) or dot(normal, y) or not any(cross(x, y)):
        raise ModelError('INVALID_PLANE', 'Plane axes must be independent and perpendicular to normal.')
    return {'origin': origin, 'normal': normal, 'xAxis': x, 'yAxis': y}


def section(p, plane):
    """Restrict the world quadric to any rational plane, including non-unit normals.

    matrix represents [u,v,1] * matrix * [u,v,1]^T = 0, where
    world = frame.origin + u*frame.xAxis + v*frame.yAxis.
    radiusLevel is rho in (uv-center)^T quadratic (uv-center) = rho.
    """
    frame = _plane_frame(plane)
    quadratic = _quadratic(p)
    x, y = frame['xAxis'], frame['yAxis']
    delta = sub(frame['origin'], p['center'])
    aa, ab, bb = _form(quadratic, x, x), _form(quadratic, x, y), _form(quadratic, y, y)
    d, e = _form(quadratic, x, delta), _form(quadratic, y, delta)
    f = _form(quadratic, delta, delta) - 1
    determinant = aa * bb - ab**2
    center = ((ab * e - bb * d) / determinant, (ab * d - aa * e) / determinant)
    level = -f - d * center[0] - e * center[1]
    world_center = add(frame['origin'], add(mul(x, center[0]), mul(y, center[1])))
    matrix = ((aa, ab, d), (ab, bb, e), (d, e, f))
    conic = {'type': 'ellipse', 'matrix': matrix, 'quadratic': ((aa, ab), (ab, bb)),
             'center': center, 'worldCenter': world_center, 'radiusLevel': level, 'frame': frame}
    state = 'empty' if level < 0 else 'tangent' if level == 0 else 'ellipse'
    return {'classification': state, 'matrix': matrix, 'frame': frame,
            'radiusLevel': level, 'center': center, 'worldCenter': world_center,
            'curves': [conic] if level > 0 else [], 'coplanar': [],
            'points': [center] if level == 0 else []}


def mesh(p, deviation):
    """Return indexed, outward-oriented, welded triangles for display/export.

    For F(theta,phi)=center+R*diag(r)*sphere(theta,phi), every second
    directional derivative has norm <= max(r)*(|dtheta|+|dphi|)^2.
    Barycentric Taylor remainder on each parameter triangle is therefore at
    most max(r)*(delta_theta+delta_phi)^2/2. The polar fans use the same
    interpolation with their two coincident pole corners welded to one index.
    This bounds both directions of the surface/mesh Hausdorff distance.
    Half the requested error is reserved for floating point coordinate error.
    """
    try:
        if isinstance(deviation, bool):
            raise ValueError('boolean deviation')
        limit = Q(deviation)
    except (ValueError, TypeError, OverflowError, ZeroDivisionError):
        raise ModelError('INVALID_PARAMETER', 'Mesh deviation must be finite and positive.') from None
    if limit <= 0:
        raise ModelError('INVALID_PARAMETER', 'Mesh deviation must be finite and positive.')
    radius = max(p['radii'])
    scale = float(max(abs(value) for value in p['center']) + radius)
    roundoff = Q.from_float(256 * math.ulp(scale))
    if roundoff > limit / 2:
        raise ModelError('MODEL_LIMIT', 'Mesh deviation is below the world-coordinate floating point resolution.')
    # 22/7 is a strict rational upper bound for pi. Avoid float decisions here.
    required = 4 * radius * Q(22, 7)**2 / limit
    n = max(4, math.isqrt(required.numerator // required.denominator))
    if n * n < required:
        n += 1
    count = 4 * n * (n - 1)
    if count > MAX_MESH_TRIANGLES:
        raise ModelError('MODEL_LIMIT', 'Mesh deviation exceeds the ellipsoid triangle budget.',
                         requiredTriangles=count, maxTriangles=MAX_MESH_TRIANGLES)
    m = 2 * n
    axes = [[float(value) for value in p['frame'][key]] for key in _AXIS_KEYS]
    radii = [float(value) for value in p['radii']]
    center = [float(value) for value in p['center']]

    def world_point(local):
        return tuple(center[i] + sum(axes[k][i] * radii[k] * local[k] for k in range(3)) for i in range(3))

    vertices = [world_point((0, 0, 1))]
    for i in range(1, n):
        theta = math.pi * i / n
        for j in range(m):
            phi = 2 * math.pi * j / m
            vertices.append(world_point((math.sin(theta) * math.cos(phi),
                                         math.sin(theta) * math.sin(phi), math.cos(theta))))
    south = len(vertices)
    vertices.append(world_point((0, 0, -1)))
    triangles = []
    for j in range(m):
        nxt = (j + 1) % m
        triangles.extend((0, 1 + j, 1 + nxt))
    for i in range(n - 2):
        start, end = 1 + i * m, 1 + (i + 1) * m
        for j in range(m):
            nxt = (j + 1) % m
            triangles.extend((start + j, end + j, end + nxt,
                              start + j, end + nxt, start + nxt))
    last = 1 + (n - 2) * m
    for j in range(m):
        triangles.extend((south, last + (j + 1) % m, last + j))
    # Reject a numerically collapsed output even when rational geometry is valid.
    for offset in range(0, len(triangles), 3):
        a, b, c = (vertices[index] for index in triangles[offset:offset + 3])
        if not any(cross(sub(b, a), sub(c, a))):
            raise ModelError('MODEL_LIMIT', 'Mesh triangles collapse at floating point coordinate resolution.')
    return {'vertices': vertices, 'triangles': triangles,
            'deviationBound': {'constant': roundoff, 'plus': 2 * radius * Q(22, 7)**2 / n**2},
            'latitudeSegments': n, 'longitudeSegments': m}


def projection(p,plane):
    """Orthographic silhouette as an exact conic in an orthonormal plane frame."""
    frame=_plane_frame(plane)
    x,y=frame['xAxis'],frame['yAxis']
    if dot(x,x)!=1 or dot(y,y)!=1 or dot(x,y)!=0:
        raise ModelError('INVALID_PLANE','Projection requires orthonormal plane axes.')
    axes=[p['frame'][key] for key in _AXIS_KEYS]
    def projected_covariance(a,b):
        return sum(dot(a,axis)*dot(b,axis)*radius**2 for axis,radius in zip(axes,p['radii']))
    aa,ab,bb=projected_covariance(x,x),projected_covariance(x,y),projected_covariance(y,y)
    determinant=aa*bb-ab*ab
    matrix=((bb/determinant,-ab/determinant),(-ab/determinant,aa/determinant))
    delta=sub(p['center'],frame['origin'])
    center=(dot(x,delta),dot(y,delta))
    d=-(matrix[0][0]*center[0]+matrix[0][1]*center[1])
    e=-(matrix[1][0]*center[0]+matrix[1][1]*center[1])
    constant=-d*center[0]-e*center[1]-1
    return {'type':'ellipse','center':center,'matrix':((matrix[0][0],matrix[0][1],d),
            (matrix[1][0],matrix[1][1],e),(d,e,constant)),
            'quadratic':matrix,'radiusLevel':Q(1),'frame':frame,'visibility':'visible'}
