"""Exact box Minkowski-summed with an ellipsoid, with display-only meshing."""
import math
from itertools import combinations, product
from sketch import Q, ModelError, number, v, framespec, BASE, add, sub, dot

AXES = ('xAxis', 'yAxis', 'normal')


def make(spec, params):
    size = v(spec['size'], 3, params)
    radii = v(spec['radii'], 3, params)
    if any(length <= 0 or radius <= 0 or 2*radius > length for length, radius in zip(size, radii)):
        raise ModelError('INVALID_PARAMETER', 'Each size must be positive and each rounding radius in (0,size/2].')
    frame = framespec(spec['placement'], params) if 'placement' in spec else dict(BASE['XY'])
    local = v(spec.get('center', [0, 0, 0]), 3, params)
    center = tuple(frame['origin'][i] + sum(frame[key][i]*local[j] for j, key in enumerate(AXES)) for i in range(3))
    return {'type': 'elliptic_rounded_box', 'center': center, 'frame': frame,
            'core': tuple(length/2-radius for length, radius in zip(size, radii)), 'radii': radii}


def contains(primitive, point):
    delta = sub(point, primitive['center'])
    local = [dot(delta, primitive['frame'][key]) for key in AXES]
    value = sum((max(abs(coordinate)-core, Q(0))/radius)**2
                for coordinate, core, radius in zip(local, primitive['core'], primitive['radii']))
    return 'boundary' if value == 1 else 'inside' if value < 1 else 'outside'


def bounds(primitive):
    axes = [primitive['frame'][key] for key in AXES]
    result = {'min': [], 'max': []}
    for index in range(3):
        linear = sum(abs(axes[j][index])*primitive['core'][j] for j in range(3))
        squared = sum((axes[j][index]*primitive['radii'][j])**2 for j in range(3))
        numerator, denominator = math.isqrt(squared.numerator), math.isqrt(squared.denominator)
        for key, sign in (('min', -1), ('max', 1)):
            center = primitive['center'][index]+sign*linear
            result[key].append(center+sign*Q(numerator, denominator) if numerator*numerator == squared.numerator and denominator*denominator == squared.denominator
                               else {'constant': center, 'factor': sign, 'sqrt': squared})
    return result


def measure(primitive):
    """Integrate the core, face slabs, elliptic edge sectors and octants."""
    from exact_expr import add as scalar_add, multiply
    from mass_properties import from_local_moments

    core=primitive['core']; radii=primitive['radii']
    a,b,c=core; x,y,z=radii
    constant=8*a*b*c+8*(b*c*x+a*c*y+a*b*z)
    pi_factor=2*(a*y*z+b*x*z+c*x*y)+Q(4,3)*x*y*z
    volume={'constant':constant,'piFactor':pi_factor}
    # Volume, first-coordinate and squared-coordinate integrals over the
    # positive orthant of each unit k-ball. Reflection cancels mixed moments.
    orthants=((Q(1),Q(0),Q(0)),
              (Q(1),Q(1,2),Q(1,3)),
              ({'piFactor':Q(1,4)},Q(1,3),{'piFactor':Q(1,16)}),
              ({'piFactor':Q(1,6)},{'piFactor':Q(1,16)},{'piFactor':Q(1,30)}))
    diagonal=[Q(0)]*3
    for count in range(4):
        unit_volume,unit_first,unit_second=orthants[count]
        for rounded_axes in combinations(range(3),count):
            scale=Q(2**count)
            for axis in range(3):
                scale*=radii[axis] if axis in rounded_axes else 2*core[axis]
            if not scale:
                continue
            for axis in range(3):
                moment=(scalar_add(multiply(core[axis]**2,unit_volume),
                                   multiply(2*core[axis]*radii[axis],unit_first),
                                   multiply(radii[axis]**2,unit_second))
                        if axis in rounded_axes else
                        multiply(core[axis]**2/Q(3),unit_volume))
                diagonal[axis]=scalar_add(diagonal[axis],multiply(scale,moment))
    second=[[diagonal[i] if i==j else Q(0) for j in range(3)] for i in range(3)]
    tensors=from_local_moments(primitive['center'],
                              [primitive['frame'][key] for key in AXES],
                              volume,[Q(0)]*3,second)
    if x==y==z:
        area={'constant':8*(a*b+a*c+b*c),'piFactor':4*x*(a+b+c)+4*x*x}
        representation='exact_spherical_parallel_body_formula'
    else:
        domain={'kind':'normal_fan_partition','faces':'six axis normal points',
                'edges':'twelve quarter great-circle arcs of the dual ellipsoid normal sphere',
                'corners':'eight ellipsoid octants','source':primitive}
        area={'type':'definiteBoundaryIntegral','domain':domain,'integrand':'dA'}
        representation='exact_ellipsoidal_parallel_body_formula'
    return {**tensors,'volumeMm3':volume,'areaMm2':area,
            'bounds':bounds(primitive),'solidRepresentation':representation,
            'geometryKind':'solid','massPropertyRepresentation':'exact_closed_form'}


def mesh(primitive, deviation='0.02'):
    """Construct six faces, twelve quarter-cylinder patches and eight octants."""
    try:
        if isinstance(deviation,bool): raise ValueError()
        limit=Q(deviation)
    except (ValueError,TypeError,ZeroDivisionError,OverflowError):
        raise ModelError('INVALID_PARAMETER','Display deviation must be positive and finite.') from None
    if limit<=0: raise ModelError('INVALID_PARAMETER','Display deviation must be positive and finite.')
    radii = tuple(map(float, primitive['radii']))
    core = tuple(map(float, primitive['core']))
    # For each octant, linear interpolation of the spherical parameters has
    # error <=R*(delta_u+delta_v)^2/2. Reserve half the budget for rounding.
    required=max(primitive['radii'])*Q(355,113)**2/limit
    count=math.isqrt(required.numerator//required.denominator)
    if count*count<required: count+=1
    count=max(2,count)
    scale=max(abs(float(value)) for value in primitive['center'])+sum(core)+max(radii)
    if Q.from_float(256*math.ulp(scale))>limit/2:
        raise ModelError('DISPLAY_PRECISION_LOSS','Requested display precision is below world-coordinate floating resolution.')
    if 16*count*count+48*count+12 > 262144:
        raise ModelError('MODEL_LIMIT', 'Rounded-box display mesh exceeds triangle budget.')
    trig = [(1.0, 0.0) if i == 0 else (0.0, 1.0) if i == count else
            (math.cos(math.pi*i/(2*count)), math.sin(math.pi*i/(2*count))) for i in range(count+1)]
    vertices, triangles, mapping = [], [], {}
    axes = [tuple(map(float, primitive['frame'][key])) for key in AXES]
    center = tuple(map(float, primitive['center']))

    def vertex(point):
        if point not in mapping:
            mapping[point] = len(vertices)
            vertices.append(tuple(center[i]+sum(axes[j][i]*point[j] for j in range(3)) for i in range(3)))
        return mapping[point]

    def face(points):
        indices = [vertex(point) for point in points]
        for i in range(1, len(indices)-1):
            ids = [indices[0], indices[i], indices[i+1]]
            if len(set(ids)) != 3:
                continue
            p, q, r = [points[j] for j in (0, i, i+1)]
            u, w = [q[k]-p[k] for k in range(3)], [r[k]-p[k] for k in range(3)]
            normal = (u[1]*w[2]-u[2]*w[1], u[2]*w[0]-u[0]*w[2], u[0]*w[1]-u[1]*w[0])
            if not any(normal):
                continue
            local_center = [(p[k]+q[k]+r[k])/3 for k in range(3)]
            if sum(normal[k]*local_center[k] for k in range(3)) < 0:
                ids.reverse()
            triangles.extend(ids)

    for axis in range(3):
        other = [i for i in range(3) if i != axis]
        for sign in (-1, 1):
            points = []
            for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                point = [0.0]*3
                point[axis] = sign*(core[axis]+radii[axis])
                point[other[0]], point[other[1]] = s*core[other[0]], t*core[other[1]]
                points.append(tuple(point))
            face(points)
        for signs in product((-1, 1), repeat=2):
            rings = []
            for cosine, sine in trig:
                ring = []
                for side in (-1, 1):
                    point = [0.0]*3
                    point[axis] = side*core[axis]
                    point[other[0]] = signs[0]*(core[other[0]]+radii[other[0]]*cosine)
                    point[other[1]] = signs[1]*(core[other[1]]+radii[other[1]]*sine)
                    ring.append(tuple(point))
                rings.append(ring)
            for low, high in zip(rings, rings[1:]):
                face([low[0], low[1], high[1], high[0]])
    for signs in product((-1, 1), repeat=3):
        grid = [[tuple(signs[k]*(core[k]+radii[k]*offset) for k, offset in enumerate((cv*cu, cv*su, sv)))
                 for cu, su in trig] for cv, sv in trig]
        for i in range(count):
            for j in range(count):
                face([grid[i][j], grid[i][j+1], grid[i+1][j+1], grid[i+1][j]])
    return {'vertices': vertices, 'triangles': triangles}
