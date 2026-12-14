"""Exact ray contacts for rational analytic solids.

intersect(shape, origin, direction, params=None) uses p(t) = origin + t*direction,
with t >= 0 and unnormalized direction. A primitive or a shape containing
``primitives`` is accepted. Worker callers can use query(args, built).

The returned object is JSON-ready (also compatible with sketch.json_exact).
Rationals use the kernel's integer / "numerator/denominator" encoding. A
quadratic number is {type: "quadratic", constant: a, factor: b, sqrt: r},
meaning a + b*sqrt(r), with rational a,b,r and r > 0. Points and normals are
three-element arrays of those scalars. Normals are outward, unnormalized.
At an edge, ``normals`` gives all nonzero active constraint gradients and
``normal`` selects the first. ``singularSurfaces`` identifies zero gradients
(e.g. a cone apex, where the cap supplies an outward supporting normal).

Hits are sorted and deduplicated exactly, including unrelated quadratic
fields. Classification uses strict solid interior on either side along the
full supporting line, including at t=0. Entry/exit mean outside-to-interior /
interior-to-outside; remaining boundary contacts are tangent. Boundary-only
ray segments have tangent endpoints and additionally appear in ``overlaps``.
An overlap is the closed [start,end] interval, clipped at zero, with null end
meaning +infinity. Its normalAlongRay entries mean constant + t*linear.
Overlap endpoints appear in hits, including a boundary origin at t=0.

For several primitive leaves, status="unsupported" and hits=[] explicitly
mean UNION BOUNDARY extraction is unsupported; hits is unavailable in this mode.
``perPrimitive`` retains complete independent queries. ``primitiveContacts``
is the exactly sorted/deduplicated collection of their hits, with individual
classification and normals in ``contributors``. It can contain internal
interfaces. Union queries must inspect the unsupported status. Affine wrappers preserve t and map gradients by inverse transpose.
Capsules use a trimmed cylinder and two hemispheres as one primitive leaf.
Full ring tori use their native quartic constraint and cubic gradient. Supported
lines pass through the torus center or are parallel to its (possibly nonunit)
axis, provided every real root reduces to a rational or a single quadratic
radical. Center-line biquadratics and axis-parallel quadratic factors are solved
completely, including repeated roots and negative parameters before ray clipping.
Degree-four nested radicals and other unreduced quartics explicitly raise
UNSUPPORTED_EXACT_OPERATION. No numerical root approximation is used. Regular
ring geometry requires majorRadiusSquared > minorRadius**2 > 0. Torus sectors
remain unsupported. Existing affine wrappers preserve these local-line bounds.
General curved surfaces and nonconvex polyhedra raise ModelError.

Integration hook: WORKER_OPERATION="query_ray"; query(args, built) accepts
{bodyId, origin, direction}, resolves built['active'], and returns bodyId plus
intersect's result. Registration in worker.py / host tools belongs to the
caller. The adapter follows the existing worker build-state contract.
"""
from functools import cmp_to_key
from math import isqrt

from sketch import Q, ModelError, add, cross, dot, sub, number, parameters, json_exact, unsupported


WORKER_OPERATION = 'query_ray'
_IDENTITY = tuple(tuple(Q(i == j) for j in range(3)) for i in range(3))
_ZERO = (Q(0), Q(0), Q(0))


def _sign(value):
    return (value > 0) - (value < 0)


def _single_sign(a, b, r):
    """Sign of a+b*sqrt(r), using one exact squared inequality."""
    if not b or not r:
        return _sign(a)
    if not a:
        return _sign(b)
    if _sign(a) == _sign(b):
        return _sign(a)
    return _sign(a) * _sign(a*a - b*b*r)


class _Quadratic:
    """Arithmetic stays in one quadratic field; comparison works across fields."""

    def __init__(self, constant=0, factor=0, radicand=0):
        self.a, self.b, self.r = Q(constant), Q(factor), Q(radicand)
        if self.r < 0:
            raise ModelError('INVALID_PARAMETER', 'A real radical needs a nonnegative radicand.')
        if not self.b or not self.r:
            self.b, self.r = Q(0), Q(0)
        else:
            n, d = isqrt(self.r.numerator), isqrt(self.r.denominator)
            if n*n == self.r.numerator and d*d == self.r.denominator:
                self.a += self.b * Q(n, d)
                self.b, self.r = Q(0), Q(0)

    def sign(self):
        return _single_sign(self.a, self.b, self.r)

    def compare(self, other):
        other = _as_quadratic(other)
        # Difference is u+v, u=a+b*sqrt(r), v=c*sqrt(s). With
        # opposite signs, sign(u+v)=sign(u)*sign(u*u-v*v).
        a, b, r = self.a-other.a, self.b, self.r
        c, s = -other.b, other.r
        u, v = _single_sign(a, b, r), _sign(c)
        if not u:
            return v
        if not v or u == v:
            return u
        squared = _single_sign(a*a+b*b*r-c*c*s, 2*a*b, r)
        return u * squared

    def __add__(self, other):
        other = _as_quadratic(other)
        r = self._field(other)
        return _Quadratic(self.a+other.a, self.b+other.b, r)

    __radd__ = __add__

    def __neg__(self):
        return _Quadratic(-self.a, -self.b, self.r)

    def __sub__(self, other):
        return self + (-_as_quadratic(other))

    def __rsub__(self, other):
        return _as_quadratic(other) + (-self)

    def __mul__(self, other):
        other = _as_quadratic(other)
        r = self._field(other)
        return _Quadratic(self.a*other.a+self.b*other.b*r,
                          self.a*other.b+self.b*other.a, r)

    __rmul__ = __mul__

    def _field(self, other):
        if self.b and other.b and self.r != other.r:
            raise ModelError('UNSUPPORTED_EXACT_OPERATION',
                             'Arithmetic across unrelated quadratic fields is unsupported.')
        return self.r if self.b else other.r

    def symbolic(self):
        if not self.b:
            return self.a
        return {'type': 'quadratic', 'constant': self.a,
                'factor': self.b, 'sqrt': self.r}


def _as_quadratic(value):
    return value if isinstance(value, _Quadratic) else _Quadratic(value)


def _decode(value, params):
    if isinstance(value, dict):
        if value.get('type') != 'quadratic' or not {'constant', 'factor', 'sqrt'} <= value.keys():
            raise ModelError('INVALID_PARAMETER', 'Expected a rational or a quadratic scalar node.')
        return _Quadratic(*(number(value[key], params) for key in ('constant', 'factor', 'sqrt')))
    return _Quadratic(number(value, params))


def compare_exact(left, right, params=None):
    """Return -1/0/+1 for two rational or symbolic quadratic scalars."""
    params = parameters({} if params is None else params)
    return _decode(left, params).compare(_decode(right, params))


def _roots(a, b, c):
    if not a:
        return [_Quadratic(-c/b)] if b else []
    discriminant = b*b - 4*a*c
    if discriminant < 0:
        return []
    root = _Quadratic(-b/(2*a), Q(1)/(2*a), discriminant)
    if not discriminant:
        return [root]
    return _ordered([root, _Quadratic(-b/(2*a), -Q(1)/(2*a), discriminant)])


def quadratic_roots(a, b, c, params=None):
    """Sorted real roots of a*t*t+b*t+c=0; an identically zero polynomial fails."""
    params = parameters({} if params is None else params)
    a, b, c = (number(value, params) for value in (a, b, c))
    if not a and not b and not c:
        raise ModelError('NON_DISCRETE_INTERSECTION', 'The zero polynomial has every real number as a root.')
    return json_exact([root.symbolic() for root in _roots(a, b, c)])


def _ordered(values):
    ordered = sorted(values, key=cmp_to_key(lambda a, b: a.compare(b)))
    result = []
    for value in ordered:
        if not result or value.compare(result[-1]):
            result.append(value)
    return result


def _vector(value, params):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ModelError('INVALID_VECTOR', 'Expected three finite exact coordinates.')
    return tuple(number(item, params) for item in value)


def _apply(matrix, vector):
    return tuple(sum((row[j]*vector[j] for j in range(3)), Q(0)) for row in matrix)


def _transpose(matrix):
    return tuple(zip(*matrix))


class _Surface:
    """Quadratic constraint and gradient, active within optional closed domains."""

    def __init__(self, coefficients, normal_constant, normal_linear, label, domains=()):
        self.a, self.b, self.c = coefficients
        self.n0, self.n1, self.label = normal_constant, normal_linear, label
        self.domains = domains

    def value(self, t):
        if any(domain.value(t).sign() > 0 for domain in self.domains):
            return _Quadratic(-1)
        return (t*self.a+self.b)*t+self.c

    def side(self, t, side):
        if any(domain.side(t, side) > 0 for domain in self.domains):
            return -1
        value = self.value(t).sign()
        if value:
            return value
        derivative = (t*(2*self.a)+self.b).sign()
        return derivative*side if derivative else _sign(self.a)

    def normal(self, t):
        return tuple(t*self.n1[i]+self.n0[i] for i in range(3))

    def roots(self):
        return _roots(self.a, self.b, self.c)

    def coincident(self):
        return not (self.a or self.b or self.c)

    def transform_normal(self, matrix):
        self.n0 = _apply(matrix, self.n0)
        self.n1 = _apply(matrix, self.n1)


def _surface(anchor, matrix, linear, constant, origin, direction, label, domains=()):
    delta = sub(origin, anchor)
    md, mo = _apply(matrix, direction), _apply(matrix, delta)
    coefficients = (dot(direction, md), 2*dot(direction, mo)+dot(linear, direction),
                    dot(delta, mo)+dot(linear, delta)+constant)
    return _Surface(coefficients, tuple(2*mo[i]+linear[i] for i in range(3)),
                    tuple(2*md[i] for i in range(3)), label, domains)


def _plane(normal, offset, origin, direction, label):
    return _Surface((Q(0), dot(normal, direction), dot(normal, origin)-offset),
                    normal, _ZERO, label)


def _axes(frame, params):
    if not isinstance(frame, dict) or not all(key in frame for key in ('xAxis', 'yAxis', 'normal')):
        raise ModelError('INVALID_SOLID', 'An ellipsoid needs a rational orthonormal frame.')
    axes = [_vector(frame[key], params) for key in ('xAxis', 'yAxis', 'normal')]
    if any(dot(a, b) != Q(i == j) for i, a in enumerate(axes) for j, b in enumerate(axes)):
        raise ModelError('INVALID_SOLID', 'Frame axes must be rational orthonormal unit vectors.')
    return axes


def _ellipsoid(p, origin, direction, params):
    center = _vector(p['center'], params)
    if p['type'] == 'sphere':
        radii = (number(p['radius'], params),)*3
        axes = _IDENTITY
    else:
        radii = _vector(p['radii'], params)
        axes = _axes(p['frame'], params)
    if any(radius <= 0 for radius in radii):
        raise ModelError('INVALID_SOLID', 'Semiaxes must be positive.')
    matrix = tuple(tuple(sum(axes[k][i]*axes[k][j]/radii[k]**2 for k in range(3))
                         for j in range(3)) for i in range(3))
    return [_surface(center, matrix, _ZERO, Q(-1), origin, direction, 'outer')]


def _cylinder(p, origin, direction, params):
    start, axis = (_vector(p[key], params) for key in ('start', 'axis'))
    height, radius = (number(p[key], params) for key in ('height', 'radius'))
    end_radius = number(p.get('endRadius', radius), params) if p['type'] == 'frustum' else radius
    inner = number(p.get('innerRadius', 0), params)
    if dot(axis, axis) != 1 or height <= 0 or min(radius, end_radius, inner) < 0 or max(radius, end_radius) == 0:
        raise ModelError('INVALID_SOLID', 'Expected a unit axis, positive height and nonnegative nonzero outer radii.')
    if inner and inner >= max(radius, end_radius):
        raise ModelError('INVALID_SOLID', 'A constant bore must leave positive solid volume.')
    if 'end' in p and _vector(p['end'], params) != tuple(start[i]+height*axis[i] for i in range(3)):
        raise ModelError('INVALID_SOLID', 'End must equal start + height*axis.')
    slope = (end_radius-radius)/height
    radial = tuple(tuple(_IDENTITY[i][j]-axis[i]*axis[j] for j in range(3)) for i in range(3))
    outer = tuple(tuple(radial[i][j]-slope*slope*axis[i]*axis[j] for j in range(3)) for i in range(3))
    surfaces = [_surface(start, outer, tuple(-2*radius*slope*x for x in axis),
                         -radius*radius, origin, direction, 'outer')]
    if inner:
        surfaces.append(_surface(start, tuple(tuple(-x for x in row) for row in radial),
                                 _ZERO, inner*inner, origin, direction, 'inner'))
    surfaces.extend([
        _plane(tuple(-x for x in axis), -dot(axis, start), origin, direction, 'startCap'),
        _plane(axis, dot(axis, start)+height, origin, direction, 'endCap')])
    return surfaces


def _capsule(p, origin, direction, params):
    center, axis = (_vector(p[key], params) for key in ('center', 'axis'))
    radius, half = (number(p[key], params) for key in ('radius', 'segmentHalfLength'))
    if dot(axis, axis) != 1 or radius <= 0 or half < 0:
        raise ModelError('INVALID_SOLID', 'Expected a unit axis, positive radius and nonnegative segment half-length.')
    # A zero-length segment is exactly a sphere, with a single smooth surface.
    if not half:
        return [_surface(center, _IDENTITY, _ZERO, -radius*radius,
                         origin, direction, 'outer')]
    projection = dot(axis, center)
    negative_axis = tuple(-x for x in axis)
    below_start = _plane(axis, projection-half, origin, direction, 'belowStart')
    above_start = _plane(negative_axis, half-projection, origin, direction, 'aboveStart')
    below_end = _plane(axis, projection+half, origin, direction, 'belowEnd')
    above_end = _plane(negative_axis, -projection-half, origin, direction, 'aboveEnd')
    radial = tuple(tuple(_IDENTITY[i][j]-axis[i]*axis[j] for j in range(3)) for i in range(3))
    start = tuple(center[i]-half*axis[i] for i in range(3))
    end = tuple(center[i]+half*axis[i] for i in range(3))
    # Trimming planes select patches only. They never contribute cap hits or
    # normals, and all three patches share the same gradient at their seams.
    return [
        _surface(center, radial, _ZERO, -radius*radius, origin, direction,
                 'outer', (above_start, below_end)),
        _surface(start, _IDENTITY, _ZERO, -radius*radius, origin, direction,
                 'startHemisphere', (below_start,)),
        _surface(end, _IDENTITY, _ZERO, -radius*radius, origin, direction,
                 'endHemisphere', (above_end,))]



def _rational_sqrt(value):
    """Return the nonnegative rational square root, or None."""
    if value < 0:
        return None
    numerator, denominator = isqrt(value.numerator), isqrt(value.denominator)
    if numerator*numerator == value.numerator and denominator*denominator == value.denominator:
        return Q(numerator, denominator)
    return None


def _quadratic_sqrt(value):
    """Nonnegative sqrt in Q or the input quadratic field, with exact certification."""
    if value.sign() < 0:
        raise ModelError('INVALID_PARAMETER', 'A real square root needs a nonnegative argument.')
    if not value.b:
        return _Quadratic(0, 1, value.a)
    # (x+y*sqrt(r))**2=a+b*sqrt(r) implies x**2=(a +/- sqrt(a*a-b*b*r))/2.
    norm_root = _rational_sqrt(value.a*value.a-value.b*value.b*value.r)
    if norm_root is not None:
        for signed_norm in (norm_root, -norm_root):
            x = _rational_sqrt((value.a+signed_norm)/2)
            if x:
                root = _Quadratic(x, value.b/(2*x), value.r)
                if not (root*root).compare(value):
                    return root if root.sign() >= 0 else -root
    raise ModelError('UNSUPPORTED_EXACT_OPERATION',
                     'Torus roots require a degree-four nested radical outside the quadratic representation.')


def _polynomial_value(coefficients, t):
    value = _Quadratic(0)
    for coefficient in reversed(coefficients):
        value = value*t+coefficient
    return value


class _TorusSurface:
    """Native F<=0 ring solid, with quartic side signs and cubic gradient."""

    def __init__(self, coefficients, normals, roots):
        self.coefficients = coefficients
        self.normals = normals
        self._roots = roots
        self.label = 'outer'

    def roots(self):
        return self._roots

    def coincident(self):
        # A nonzero straight line cannot lie on a bounded regular ring torus.
        return False

    def value(self, t):
        return _polynomial_value(self.coefficients, t)

    def side(self, t, side):
        coefficients = self.coefficients
        order = 0
        while coefficients:
            sign = _polynomial_value(coefficients, t).sign()
            if sign:
                return sign * (side if order % 2 else 1)
            coefficients = tuple(i*coefficients[i] for i in range(1, len(coefficients)))
            order += 1
        return 0

    def normal(self, t):
        return tuple(_polynomial_value(tuple(vector[i] for vector in self.normals), t)
                     for i in range(3))

    def transform_normal(self, matrix):
        self.normals = tuple(_apply(matrix, vector) for vector in self.normals)


def _torus(p, origin, direction, params):
    center, axis, radial = (_vector(p[key], params)
                            for key in ('center', 'axisDirection', 'radialDirection'))
    major = number(p['majorRadiusSquared'], params)
    radius = number(p['minorRadius'], params)
    axis_squared = dot(axis, axis)
    if (not axis_squared or radius <= 0 or major <= radius*radius or
            dot(axis, radial) or dot(radial, radial) != major):
        raise ModelError('INVALID_SOLID',
                         'Expected a regular ring torus with a nonzero perpendicular axis and radial direction.')
    delta = sub(origin, center)
    speed = dot(direction, direction)
    axial_origin, axial_direction = dot(delta, axis), dot(direction, axis)
    radial_origin = tuple(delta[i]-axis[i]*axial_origin/axis_squared for i in range(3))
    radial_direction = tuple(direction[i]-axis[i]*axial_direction/axis_squared for i in range(3))
    # F=(q.q+R**2-r**2)**2 - 4*R**2*(q.q-(q.axis)**2/axis.axis).
    g0 = dot(delta, delta)+major-radius*radius
    g1 = 2*dot(delta, direction)
    g2 = speed
    coefficients = (g0*g0-4*major*dot(radial_origin, radial_origin),
                    2*g0*g1-8*major*dot(radial_origin, radial_direction),
                    g1*g1+2*g0*g2-4*major*dot(radial_direction, radial_direction),
                    2*g1*g2, g2*g2)
    # grad(F)=4*g*q-8*R**2*radial(q), evaluated in world coordinates.
    normals = (
        tuple(4*g0*delta[i]-8*major*radial_origin[i] for i in range(3)),
        tuple(4*(g0*direction[i]+g1*delta[i])-8*major*radial_direction[i] for i in range(3)),
        tuple(4*(g1*direction[i]+g2*delta[i]) for i in range(3)),
        tuple(4*g2*direction[i] for i in range(3)))
    shift = -dot(delta, direction)/speed
    through_center = all(delta[i]+shift*direction[i] == 0 for i in range(3))
    roots = []
    if through_center:
        radial_speed = dot(radial_direction, radial_direction)
        squared_roots = _roots(speed*speed,
                               2*speed*(major-radius*radius)-4*major*radial_speed,
                               (major-radius*radius)**2)
    elif not any(cross(direction, axis)):
        # At the closest axial parameter the remaining offset is purely radial.
        # The two factors give speed*u**2 = r**2-R**2-rho**2 +/- 2*sqrt(R**2*rho**2).
        rho_squared = dot(radial_origin, radial_origin)
        constant = (radius*radius-major-rho_squared)/speed
        factor = Q(2)/speed
        radicand = major*rho_squared
        squared_roots = [_Quadratic(constant, factor, radicand),
                         _Quadratic(constant, -factor, radicand)]
    else:
        raise ModelError('UNSUPPORTED_EXACT_OPERATION',
                         'Exact torus rays currently require a center-crossing or axis-parallel supporting line.')
    for squared in squared_roots:
        if squared.sign() < 0:
            continue
        root = _quadratic_sqrt(squared)
        roots.extend((root+shift, -root+shift))
    roots = _ordered(roots)
    # Certify against the native implicit polynomial before contact classification.
    if any(_polynomial_value(coefficients, root).sign() for root in roots):
        raise ModelError('INVALID_SOLID', 'Torus reduction failed exact root certification.')
    return [_TorusSurface(coefficients, normals, roots)]


def _box(p, origin, direction, params):
    lo, hi = (_vector(p[key], params) for key in ('min', 'max'))
    if any(a >= b for a, b in zip(lo, hi)):
        raise ModelError('INVALID_SOLID', 'Box bounds must enclose positive volume.')
    surfaces = []
    # Each linear half-space is a slab endpoint. Parallel slabs are handled
    # by their constant polynomial, including boundary-coincident rays.
    for i, axis in enumerate(_IDENTITY):
        surfaces.append(_plane(tuple(-x for x in axis), -lo[i], origin, direction, f'min{i}'))
        surfaces.append(_plane(axis, hi[i], origin, direction, f'max{i}'))
    return surfaces


def _polyhedron(p, origin, direction, params):
    import polyhedron
    faces = p['faces']
    if not isinstance(faces, (list, tuple)) or not 4 <= len(faces) <= 512:
        raise ModelError('INVALID_SOLID', 'Expected 4..512 closed convex planar faces.')
    parsed = []
    for face in faces:
        if not isinstance(face, (list, tuple)) or not 3 <= len(face) <= 512:
            raise ModelError('INVALID_SOLID', 'Each planar face needs 3..512 vertices.')
        parsed.append([_vector(point, params) for point in face])
    solid = polyhedron.make(parsed)
    surfaces = []
    for i, face in enumerate(solid['faces']):
        normal, offset = polyhedron.plane(face)
        surfaces.append(_plane(normal, offset, origin, direction, f'face{i}'))
    return surfaces


def _parts(shape):
    if not isinstance(shape, dict):
        raise ModelError('INVALID_SOLID', 'Expected a primitive or a shape object.')
    if 'primitives' not in shape:
        if 'type' not in shape:
            raise ModelError('INVALID_SOLID', 'Expected a type or primitives field.')
        return [shape]
    parts = shape['primitives']
    if not isinstance(parts, list):
        raise ModelError('INVALID_SOLID', 'Primitives must be an array.')
    if len(parts) > 256:
        raise ModelError('MODEL_LIMIT', 'Ray query exceeds 256 primitives.')
    return parts


def _leaves(p, origin, direction, params, path, depth=0):
    if depth > 32:
        raise ModelError('MODEL_LIMIT', 'Affine nesting exceeds 32 levels.')
    if not isinstance(p, dict):
        raise ModelError('INVALID_SOLID', 'A primitive must be an object.')
    kind = p.get('type')
    if not isinstance(kind, str):
        raise ModelError('INVALID_SOLID', 'A primitive type must be a string.')
    if kind == 'affine_solid':
        import affine
        _, inverse, translation, _ = affine._transform(
            {'matrix': p['matrix'], 'translation': p['translation']}, params)
        # Use the affine interface to recompute/validate the inverse, so a
        # stale cached inverse cannot change t or the geometry being queried.
        local_origin = _apply(inverse, sub(origin, translation))
        local_direction = _apply(inverse, direction)
        result = []
        for i, child in enumerate(_parts(p['source'])):
            result.extend(_leaves(child, local_origin, local_direction, params, path+[i], depth+1))
            if len(result) > 256:
                raise ModelError('MODEL_LIMIT', 'Ray query exceeds 256 primitive leaves.')
        normal_map = _transpose(inverse)
        for _, surfaces in result:
            for surface in surfaces:
                surface.transform_normal(normal_map)
        return result
    builders = {'sphere': _ellipsoid, 'ellipsoid': _ellipsoid,
                'cylinder': _cylinder, 'frustum': _cylinder, 'capsule': _capsule,
                'box': _box, 'polyhedron': _polyhedron, 'torus': _torus}
    if kind not in builders:
        raise ModelError('UNSUPPORTED_EXACT_OPERATION', f'Exact ray intersection does not support {kind!r}.')
    return [(path, builders[kind](p, origin, direction, params))]


def _point(origin, direction, t):
    return [t*direction[i]+origin[i] for i in range(3)]


def _contact(surfaces, t, origin, direction):
    values = [surface.value(t).sign() for surface in surfaces]
    if any(value > 0 for value in values) or all(value < 0 for value in values):
        return None
    before = all(surface.side(t, -1) < 0 for surface in surfaces)
    after = all(surface.side(t, 1) < 0 for surface in surfaces)
    classification = 'tangent'
    if after and not before:
        classification = 'entry'
    elif before and not after:
        classification = 'exit'
    normals, labels, singular = [], [], []
    for surface, value in zip(surfaces, values):
        if value:
            continue
        labels.append(surface.label)
        normal = surface.normal(t)
        if any(x.sign() for x in normal):
            normals.append(list(normal))
        else:
            singular.append(surface.label)
    return {'parameter': t, 'point': _point(origin, direction, t),
            'normal': normals[0] if normals else None, 'normals': normals,
            'normalSemantics': 'outwardUnnormalizedConstraintGradient',
            'surfaces': labels, 'singularSurfaces': singular,
            'classification': classification}


def _intersect_leaf(surfaces, origin, direction):
    zero = _Quadratic(0)
    candidates = _ordered([zero]+[root for surface in surfaces
                                  for root in surface.roots()
                                  if root.sign() >= 0])
    hits = []
    for t in candidates:
        hit = _contact(surfaces, t, origin, direction)
        if hit is not None:
            hits.append(hit)
    coincident = [surface for surface in surfaces if surface.coincident()]
    overlaps = []
    if coincident:
        endpoints = _ordered([zero]+candidates)
        for i, start in enumerate(endpoints):
            end = endpoints[i+1] if i+1 < len(endpoints) else None
            active = [surface for surface in coincident if surface.side(start, 1) == 0]
            if not active or any(surface.side(start, 1) > 0 for surface in surfaces):
                continue
            if overlaps and overlaps[-1]['end'] is not None and not overlaps[-1]['end'].compare(start):
                overlaps[-1]['end'] = end
            else:
                overlaps.append({'start': start, 'end': end,
                                 'surfaces': [surface.label for surface in active],
                                 'normalAlongRay': [{'surface': surface.label,
                                                     'constant': list(surface.n0),
                                                     'linear': list(surface.n1)} for surface in active]})
        # A non-discrete boundary interval reports only its endpoints as
        # hits. Roots of inactive faces inside an overlap are not new hits.
        hits = [hit for hit in hits if not any(
            hit['parameter'].compare(overlap['start']) > 0 and
            (overlap['end'] is None or hit['parameter'].compare(overlap['end']) < 0)
            for overlap in overlaps)]
    return {'status': 'ok', 'hits': hits, 'overlaps': overlaps,
            'originState': _location(surfaces, zero)}


def _location(surfaces, t):
    signs = [surface.value(t).sign() for surface in surfaces]
    if any(sign > 0 for sign in signs):
        return 'outside'
    return 'boundary' if 0 in signs else 'inside'


def _encode(value):
    if isinstance(value, _Quadratic):
        return value.symbolic()
    if isinstance(value, dict):
        return {key: _encode(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [_encode(child) for child in value]
    return value


def _graph_solid_ray(p, origin, direction, params):
    """Exact vertical (world Z) ray contacts for a certified graph solid.

    The solid is {z between f(x,y) and f(x,y)+displacement} over a certified
    affine XY parameterization.  Horizontal rays would require polynomial roots
    and remain unsupported.  Hit normals are outward gradients of the lower and
    upper graph level sets, computed from exact surface partial derivatives.
    """
    if direction[0] or direction[1]:
        unsupported('Graph-solid ray intersection currently supports vertical rays along world Z only.')
    import surface
    import surface_ops
    patch = p['patch']
    a, du, dv, det = surface_ops.certify_graph(patch)
    u, v = surface_ops.graph_parameters(patch, origin)
    s = patch['surface']
    (u0, u1), (v0, v1) = surface_ops.domains(patch)
    def boundary(z, normal):
        t = (z - origin[2]) / direction[2]
        if t < 0:
            return None
        point = (origin[0], origin[1], z)
        sign = dot(normal, direction)
        classification = 'entry' if sign < 0 else 'exit' if sign > 0 else 'tangent'
        return {'parameter': t, 'point': point, 'normal': normal, 'normals': [normal],
                'normalSemantics': 'outwardUnnormalizedGraphGradient', 'surfaces': [],
                'singularSurfaces': [], 'classification': classification}
    if not (u0 <= u <= u1 and v0 <= v <= v1):
        return {'status': 'ok', 'hits': [], 'overlaps': [], 'originState': 'outside',
                'comparison': 'exactPolynomialGraphLevelSets', 'representation': 'graph_solid_vertical_ray'}
    z0 = surface.evaluate_surface(s, u, v)[2]
    z1 = z0 + p['displacement']
    partial_u = surface._partial(s, u, v, 'u')
    partial_v = surface._partial(s, u, v, 'v')
    fu = partial_u[2] * (u1 - u0)
    fv = partial_v[2] * (v1 - v0)
    fx = (fu * dv[1] - fv * du[1]) / det
    fy = (-fu * dv[0] + fv * du[0]) / det
    lower_normal = (fx, fy, Q(-1))
    upper_normal = (-fx, -fy, Q(1))
    lower, upper = (z0, z1) if z0 <= z1 else (z1, z0)
    hits = [hit for z, normal in ((lower, lower_normal), (upper, upper_normal))
            if (hit := boundary(z, normal)) is not None]
    hits.sort(key=lambda hit: hit['parameter'])
    if lower <= origin[2] <= upper:
        origin_state = 'boundary' if origin[2] in (lower, upper) else 'inside'
    else:
        origin_state = 'outside'
    return {'status': 'ok', 'hits': hits, 'overlaps': [], 'originState': origin_state,
            'comparison': 'exactPolynomialGraphLevelSets', 'representation': 'graph_solid_vertical_ray'}


def _planar_union(parts, origin, direction):
    """Exact fixed-hit ray query for prism solids and planar cell unions.

    Boundary faces come from the exact convex-cell decomposition plus interior
    face removal/subdivision (``polyhedron.boundary``).  Each boundary polygon
    intersects the rational ray in at most one rational parameter; hits are
    grouped at shared edges/vertices.  Unlike the analytic box/polyhedron
    builder this path is intentionally discrete (no coplanar overlap intervals):
    a ray lying in a boundary face plane fails closed when it reaches that face.
    """
    import polyhedron
    from prism import location
    cells=[cell for part in parts for cell in polyhedron.from_primitive(part)]
    boundary=polyhedron.boundary(cells)
    contacts={}
    for face_index, polygon in enumerate(boundary):
        base=polygon[0]
        normal=(Q(0),Q(0),Q(0))
        for point, following in zip(polygon, polygon[1:]+polygon[:1]):
            normal=add(normal, cross(point, following))
        if normal==(Q(0),Q(0),Q(0)):
            raise ModelError('INVALID_SOLID','Ray query boundary face is degenerate.')
        offset=dot(normal,base)
        numerator=offset-dot(normal,origin)
        denominator=dot(normal,direction)
        if denominator==0:
            if numerator==0:
                raise ModelError('UNSUPPORTED_EXACT_OPERATION',
                                 'A ray coplanar with a planar union boundary face is not returned as discrete hits.',
                                 faceIndex=face_index)
            continue
        parameter=numerator/denominator
        if parameter<0:
            continue
        hit=tuple(origin[axis]+parameter*direction[axis] for axis in range(3))
        drop=max(range(3),key=lambda axis: abs(normal[axis]))
        axes=[axis for axis in range(3) if axis!=drop]
        flat=[(point[axes[0]],point[axes[1]]) for point in polygon]
        if location(flat,(hit[axes[0]],hit[axes[1]]))=='outside':
            continue
        contact=contacts.get(parameter)
        if contact is None:
            contact={'parameter':parameter,'point':hit,'normals':[],'surfaces':[]}
            contacts[parameter]=contact
        if normal not in contact['normals']:
            contact['normals'].append(normal)
        contact['surfaces'].append('face'+str(face_index))
    hits=[]
    for parameter in sorted(contacts):
        contact=contacts[parameter]
        signs=[dot(normal,direction) for normal in contact['normals']]
        entries=[sign<0 for sign in signs]; exits=[sign>0 for sign in signs]
        if any(entries) and not any(exits):
            classification='entry'
        elif any(exits) and not any(entries):
            classification='exit'
        else:
            classification='tangent'
        hits.append({'parameter':contact['parameter'],'point':contact['point'],
                     'normal':contact['normals'][0],'normals':contact['normals'],
                     'normalSemantics':'outwardUnnormalizedBoundaryFace',
                     'surfaces':contact['surfaces'],'singularSurfaces':[],
                     'classification':classification})
    states=set()
    for cell in cells:
        boundary_hit=False; outside=False
        for face in cell['faces']:
            n,w=polyhedron.plane(face)
            value=dot(n,origin)-w
            if value>0:
                outside=True; break
            if value==0:
                boundary_hit=True
        states.add('outside' if outside else 'boundary' if boundary_hit else 'inside')
    origin_state='inside' if 'inside' in states else 'boundary' if 'boundary' in states else 'outside'
    return {'status':'ok','hits':hits,'overlaps':[],'originState':origin_state,
            'representation':'planar_cell_union','faceCount':len(boundary)}


def intersect(shape, origin, direction, params=None):
    """Return exact nonnegative contacts; see module docstring for result semantics."""
    params = {} if params is None else params
    if not isinstance(params, dict):
        raise ModelError('INVALID_PARAMETER', 'Parameters must be an exact-number mapping.')
    params = parameters(params)
    origin, direction = _vector(origin, params), _vector(direction, params)
    if not any(direction):
        raise ModelError('INVALID_DIRECTION', 'Ray direction must be nonzero.')
    parts = _parts(shape)
    if len(parts) == 1 and parts[0].get('type') == 'graph_solid':
        return _graph_solid_ray(parts[0], origin, direction, params)
    if parts and all(part.get('type') in ('box', 'polyhedron', 'prism') for part in parts) \
            and (len(parts) > 1 or any(part.get('type') == 'prism' for part in parts)):
        return _planar_union(parts, origin, direction)
    leaves = []
    try:
        for i, primitive in enumerate(parts):
            leaves.extend(_leaves(primitive, origin, direction, params, [i]))
            if len(leaves) > 256:
                raise ModelError('MODEL_LIMIT', 'Ray query exceeds 256 primitive leaves.')
        queries = [{'primitivePath': path, **_intersect_leaf(surfaces, origin, direction)}
                   for path, surfaces in leaves]
    except KeyError as error:
        raise ModelError('INVALID_SOLID', f'Missing primitive field {error.args[0]!r}.') from error
    result = {'ray': {'origin': origin, 'direction': direction,
                      'parameterDomain': {'start': Q(0), 'end': None}},
              'normalConvention': 'outwardUnnormalized', 'comparison': 'exactQuadraticSquaredInequalities'}
    if not queries:
        result.update(status='ok', hits=[], overlaps=[], originState='outside')
    elif len(queries) == 1:
        result.update(queries[0])
    else:
        contacts = [(hit, query['primitivePath']) for query in queries for hit in query['hits']]
        contacts.sort(key=cmp_to_key(lambda a, b: a[0]['parameter'].compare(b[0]['parameter'])))
        groups = []
        for hit, path in contacts:
            contribution = {'primitivePath': path, **hit}
            if groups and not groups[-1]['parameter'].compare(hit['parameter']):
                groups[-1]['contributors'].append(contribution)
            else:
                groups.append({'parameter': hit['parameter'], 'point': hit['point'],
                               'contributors': [contribution]})
        result.update(status='unsupported', code='UNSUPPORTED_EXACT_OPERATION', hits=[], overlaps=[],
                      semantics='perPrimitive', unionBoundary='unsupported',
                      message='Union boundary filtering is unsupported. Read perPrimitive and primitiveContacts as independent boundaries.',
                      perPrimitive=queries, primitiveContacts=groups)
    return json_exact(_encode(result))




def _coplanar_ray_meets_polygon(origin, direction, polygon, normal):
    from prism import location

    drop = max(range(3), key=lambda axis: abs(normal[axis]))
    axes = [axis for axis in range(3) if axis != drop]
    point2 = tuple(origin[axis] for axis in axes)
    direction2 = tuple(direction[axis] for axis in axes)
    flat = [tuple(point[axis] for axis in axes) for point in polygon]
    if location(flat, point2) != 'outside':
        return True

    def cross2(a, b):
        return a[0]*b[1]-a[1]*b[0]

    squared = dot(direction2, direction2)
    for first, second in zip(flat, flat[1:] + flat[:1]):
        edge = sub(second, first)
        offset = sub(first, point2)
        determinant = cross2(direction2, edge)
        if determinant:
            parameter = cross2(offset, edge) / determinant
            along_edge = cross2(offset, direction2) / determinant
            if parameter >= 0 and 0 <= along_edge <= 1:
                return True
        elif not cross2(offset, direction2):
            first_parameter = dot(sub(first, point2), direction2) / squared
            second_parameter = dot(sub(second, point2), direction2) / squared
            if max(first_parameter, second_parameter) >= 0:
                return True
    return False


def intersect_planar_surface(shape, origin, direction):
    """Intersect a ray with exact planar patches, shell faces, or mesh facets."""
    from point_query import _on_polygon
    import surface_ops

    origin, direction = _vector(origin, {}), _vector(direction, {})
    if not any(direction):
        raise ModelError('INVALID_DIRECTION', 'Ray direction must be nonzero.')
    contacts = {}
    origin_on_surface = False
    polygons = []
    mesh_source = shape.get('sourceKind') == 'mesh'
    if mesh_source:
        if len(shape['faces']) > 24000:
            raise ModelError('MODEL_LIMIT', 'Mesh ray query exceeds 24,000 triangles.')
        polygons = [(index, [shape['vertices'][vertex] for vertex in face])
                    for index, face in enumerate(shape['faces'])]
        query_kind = 'mesh_facets'
    else:
        query_kind = 'planar_surface'
        for part in _parts(shape):
            if part.get('type') == 'exact_surface':
                polygons.append((len(polygons), surface_ops.planar_polygon(part)))
            elif part.get('type') == 'surface_shell':
                polygons.extend((len(polygons) + index, face)
                                for index, face in enumerate(part['faces']))
            else:
                raise ModelError('UNSUPPORTED_EXACT_OPERATION',
                                 'Planar ray queries accept only patches and polygonal shell faces.')
    if len(polygons) > 24000:
        raise ModelError('MODEL_LIMIT', 'Planar ray query exceeds 24,000 faces.')

    for face_index, polygon in polygons:
        if len(polygon) < 3:
            raise ModelError('INVALID_SOLID', 'A planar boundary needs at least three vertices.')
        base = polygon[0]
        normal = next((tuple(cross(sub(polygon[i], base), sub(polygon[j], base)))
                       for i in range(1, len(polygon))
                       for j in range(i + 1, len(polygon))
                       if any(cross(sub(polygon[i], base), sub(polygon[j], base)))), None)
        if normal is None:
            if mesh_source:
                continue
            raise ModelError('INVALID_SOLID', 'A planar boundary is degenerate.')
        if any(dot(normal, sub(point, base)) for point in polygon):
            raise ModelError('INVALID_SOLID', 'A queried boundary face is non-planar.')
        numerator = dot(normal, sub(base, origin))
        denominator = dot(normal, direction)
        if not denominator:
            if not numerator and _coplanar_ray_meets_polygon(origin, direction, polygon, normal):
                raise ModelError('UNSUPPORTED_EXACT_OPERATION',
                                 'Coplanar ray intersections are not returned as discrete hits.',
                                 faceIndex=face_index)
            continue
        parameter = numerator / denominator
        if parameter < 0:
            continue
        hit = tuple(origin[axis] + parameter * direction[axis] for axis in range(3))
        if parameter == 0:
            origin_on_surface = origin_on_surface or _on_polygon(polygon, origin)
        if not _on_polygon(polygon, hit):
            continue
        key = parameter, hit
        contact = contacts.setdefault(key, {'parameter': parameter, 'point': hit,
                                             'normals': [], 'faceIndices': []})
        if normal not in contact['normals']:
            contact['normals'].append(normal)
        contact['faceIndices'].append(face_index)

    hits = []
    for contact in sorted(contacts.values(), key=lambda item: item['parameter']):
        normals = contact['normals']
        hits.append({**contact, 'normal': normals[0], 'classification': 'boundary'})
    return json_exact({'queryKind': query_kind,
                       'ray': {'origin': origin, 'direction': direction,
                               'parameterDomain': {'start': Q(0), 'end': None}},
                       'normalConvention': 'windingDerivedUnnormalized',
                       'status': 'ok', 'hits': hits, 'overlaps': [],
                       'originState': 'boundary' if origin_on_surface else 'outside'})


def query(args, built):
    """Worker adapter for query_ray({bodyId, origin, direction})."""
    if not isinstance(args, dict) or not isinstance(built, dict):
        raise ModelError('INVALID_PARAMETER', 'Expected query arguments and worker build state.')
    body_id = args.get('bodyId')
    shapes = built.get('active', {}) | built.get('meshes', {})
    if not isinstance(body_id, str) or body_id not in shapes:
        raise ModelError('INVALID_REFERENCE', 'Select active native geometry or an imported mesh.')
    if not {'origin', 'direction'} <= args.keys():
        raise ModelError('INVALID_PARAMETER', 'Supply origin and nonzero direction.')
    shape = shapes[body_id]
    if shape.get('sourceKind') == 'mesh':
        result = intersect_planar_surface(shape, args['origin'], args['direction'])
    else:
        parts = _parts(shape)
        if parts and all(part.get('type') in ('exact_surface', 'surface_shell') for part in parts):
            result = intersect_planar_surface(shape, args['origin'], args['direction'])
        else:
            result = intersect(shape, args['origin'], args['direction'], built.get('parameters', {}))
    return {'bodyId': body_id, **result}
