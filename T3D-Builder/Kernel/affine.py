"""Exact affine solids and parameter-preserving surface transforms.

Public API: make(shape, spec, params), transform_surface(source, spec, params),
contains(primitive, point), measure(primitive), bounds(primitive).
The effective matrix is M = matrix * diag(scale), world = M*p + translation.
Inputs use sketch.number expressions. Singular maps and non-solid sources fail.

Bounds contain rational numbers, {constant, factor, sqrt} radicals, min/max
expression nodes, or polynomialExtremum nodes. The latter mean the extrema
of the listed power-basis polynomials on [0,1], evaluated at endpoints and
all real derivative roots in that interval. No control hull is reported as
an extremum. Unsupported source bounds are omitted.

Area uses the exposed union boundary once. General maps return the exact
surface integral of abs(det(M))*||M^-T n|| dA, with source outward unit n.
Similarities scale an available base area by s^2. Symbolic products are
{type: product, factors: [...]}, with their usual arithmetic meaning.
Curved multi-primitive union mass properties and nested affine sources need
kernel integration and are explicitly unsupported here.
"""
from copy import deepcopy
from itertools import product
from math import isqrt

from sketch import Q, ModelError, add, sub, dot, number, unit_direction, unsupported, world


IDENTITY = ((Q(1), Q(0), Q(0)), (Q(0), Q(1), Q(0)), (Q(0), Q(0), Q(1)))
SOLIDS = {'box', 'polyhedron', 'prism', 'curve_prism', 'sphere', 'ellipsoid',
          'cylinder', 'frustum', 'torus', 'rounded_box', 'graph_solid','capsule','elliptic_rounded_box','parallel_loft','torus_sector','polygon_revolve','csg'}
PLANAR = {'box', 'polyhedron', 'prism'}


def _vector(value, params):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ModelError('INVALID_VECTOR', 'Expected three exact coordinates.')
    return tuple(number(x, params) for x in value)


def _apply(matrix, point):
    return tuple(dot(row, point) for row in matrix)


def _transform(spec, params):
    if not isinstance(spec, dict):
        raise ModelError('INVALID_PARAMETER', 'Affine specification must be an object.')
    raw = spec.get('matrix', IDENTITY)
    if not isinstance(raw, (list, tuple)) or len(raw) != 3:
        raise ModelError('INVALID_MATRIX', 'Expected a rational 3 by 3 matrix.')
    rows = tuple(_vector(row, params) for row in raw)
    scale = spec.get('scale', 1)
    scale = _vector(scale, params) if isinstance(scale, (list, tuple)) else (number(scale, params),) * 3
    matrix = tuple(tuple(row[j] * scale[j] for j in range(3)) for row in rows)
    if 'rotation' in spec:
        rotation = spec['rotation']
        if not isinstance(rotation, dict):
            raise ModelError('INVALID_ROTATION', 'rotation must be an object.', path='rotation')
        if 'quaternion' in rotation:
            raw_quaternion = rotation['quaternion']
            if not isinstance(raw_quaternion, (list, tuple)) or len(raw_quaternion) != 4:
                raise ModelError('INVALID_ROTATION', 'quaternion must contain w,x,y,z.', path='rotation.quaternion')
            w, x, y, z = (number(value, params) for value in raw_quaternion)
            norm = w*w + x*x + y*y + z*z
            if not norm:
                raise ModelError('INVALID_ROTATION', 'Quaternion must be nonzero.', path='rotation.quaternion')
            turn = ((1-2*(y*y+z*z)/norm, 2*(x*y-z*w)/norm, 2*(x*z+y*w)/norm),
                    (2*(x*y+z*w)/norm, 1-2*(x*x+z*z)/norm, 2*(y*z-x*w)/norm),
                    (2*(x*z-y*w)/norm, 2*(y*z+x*w)/norm, 1-2*(x*x+y*y)/norm))
        elif 'cosHalfAngle' in rotation or 'sinHalfAngle' in rotation:
            cosine=number(rotation.get('cosHalfAngle'),params)
            sine=number(rotation.get('sinHalfAngle'),params)
            if cosine*cosine+sine*sine!=1:
                raise ModelError('INVALID_ROTATION','cosHalfAngle and sinHalfAngle must lie exactly on the rational unit circle.')
            axis=_vector(rotation.get('axis'),params)
            if not any(axis): raise ModelError('INVALID_ROTATION','Axis must be nonzero.',path='rotation.axis')
            axis=unit_direction(axis,path='rotation.axis')
            cosine,sine=cosine*cosine-sine*sine,2*cosine*sine
            x,y,z=axis
            skew=((0,-z,y),(z,0,-x),(-y,x,0))
            turn=tuple(tuple(cosine*int(i==j)+(1-cosine)*axis[i]*axis[j]+sine*skew[i][j]
                             for j in range(3)) for i in range(3))
        else:
            axis = _vector(rotation.get('axis'), params)
            if not any(axis):
                raise ModelError('INVALID_ROTATION', 'Axis must be nonzero.', path='rotation.axis')
            axis = unit_direction(axis, path='rotation.axis')
            angle = number(rotation.get('angleDeg', 0), params) % 360
            turns = {Q(0): (Q(1), Q(0)), Q(90): (Q(0), Q(1)),
                     Q(180): (Q(-1), Q(0)), Q(270): (Q(0), Q(-1))}
            if angle not in turns:
                unsupported('Axis-angle rotations currently require quarter turns. Supply a rational quaternion for other rational rotation matrices.')
            cosine, sine = turns[angle]
            x, y, z = axis
            skew = ((0, -z, y), (z, 0, -x), (-y, x, 0))
            turn = tuple(tuple(cosine*int(i==j)+(1-cosine)*axis[i]*axis[j]+sine*skew[i][j]
                               for j in range(3)) for i in range(3))
        pivot = _vector(rotation.get('origin', (0, 0, 0)), params)
        matrix = tuple(tuple(sum(turn[i][k]*matrix[k][j] for k in range(3)) for j in range(3)) for i in range(3))
    else:
        pivot = (Q(0), Q(0), Q(0))
        turn = IDENTITY
    a, b, c = matrix
    determinant = (a[0] * (b[1]*c[2] - b[2]*c[1])
                   - a[1] * (b[0]*c[2] - b[2]*c[0])
                   + a[2] * (b[0]*c[1] - b[1]*c[0]))
    if not determinant:
        raise ModelError('SINGULAR_TRANSFORM', 'Affine matrix must have nonzero determinant.')
    cofactors = ((b[1]*c[2]-b[2]*c[1], b[2]*c[0]-b[0]*c[2], b[0]*c[1]-b[1]*c[0]),
                 (c[1]*a[2]-c[2]*a[1], c[2]*a[0]-c[0]*a[2], c[0]*a[1]-c[1]*a[0]),
                 (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]))
    inverse = tuple(tuple(cofactors[j][i] / determinant for j in range(3)) for i in range(3))
    translation = add(_vector(spec.get('translation', (0, 0, 0)), params), sub(pivot, _apply(turn, pivot)))
    return matrix, inverse, translation, determinant


def resolve_spec(spec, nodes, params):
    """Resolve an associated curve location before applying an affine map."""
    if 'curvePlacement' not in spec:
        return spec
    import spatial_curve
    placement = spec['curvePlacement']
    if not isinstance(placement, dict):
        raise ModelError('INVALID_PARAMETER', 'curvePlacement must be an object.')
    curve = nodes.get(placement.get('curveId'), {}).get('curve')
    if curve is None:
        raise ModelError('INVALID_REFERENCE', 'curvePlacement.curveId must select a spatial curve.')
    parameter = number(placement.get('parameter'), params)
    location = spatial_curve.evaluate(curve, parameter)['point']
    anchor = _vector(placement.get('anchor', (0, 0, 0)), params)
    translation = add(_vector(spec.get('translation', (0, 0, 0)), params), sub(location, anchor))
    return {**spec, 'translation': translation}


def make(shape, spec, params):
    """Wrap one nonempty solid shape, keeping an independent source snapshot."""
    parts = shape.get('primitives') if isinstance(shape, dict) else None
    if not isinstance(parts, list) or not parts:
        raise ModelError('INVALID_SOLID', 'Select a nonempty solid shape.')
    if len(parts)==1 and parts[0].get('type')=='affine_solid':
        prior=parts[0]
        matrix,inverse,translation,determinant=_transform(spec,params)
        composed=tuple(tuple(sum(matrix[i][k]*prior['matrix'][k][j] for k in range(3)) for j in range(3)) for i in range(3))
        return make(prior['source'],{'matrix':composed,'translation':add(_apply(matrix,prior['translation']),translation)}, {})
    if any(not isinstance(p, dict) or p.get('type') not in SOLIDS for p in parts):
        raise ModelError('INVALID_SOLID', 'Affine solids require solid primitives. Use transform_surface for patches.')
    matrix, inverse, translation, determinant = _transform(spec, params)
    if all(part['type'] in PLANAR for part in parts):
        import polyhedron
        cells=[cell for part in parts for cell in polyhedron.from_primitive(part)]
        return {'primitives':[polyhedron.make([[add(_apply(matrix,point),translation) for point in face] for face in cell['faces']]) for cell in cells]}
    return {'primitives': [{'type': 'affine_solid', 'source': deepcopy(shape),
                            'matrix': matrix, 'inverse': inverse,
                            'translation': translation, 'determinant': determinant}]}


def transform_surface(source, spec, params):
    """Transform exact_surface shapes or a single exact_surface primitive.

    Preserve weights, knots, trim and UV direction verbatim. The evaluated
    normal remains du cross dv, hence becomes det(M)*M^-T*n. A reflection
    reverses its sign relative to M^-T*n. There is no implicit outward-normal
    repair or UV reversal. The return value has the same envelope as source.
    """
    parts = source.get('primitives') if isinstance(source, dict) else None
    wrapped = parts is not None
    if not wrapped:
        parts = [source]
    if not isinstance(parts, list) or not parts or any(
            not isinstance(p, dict) or p.get('type') != 'exact_surface' for p in parts):
        raise ModelError('INVALID_SURFACE', 'Select exact_surface patches.')
    matrix, _, translation, determinant = _transform(spec, params)
    result = deepcopy(source)
    patches = result['primitives'] if wrapped else [result]
    for patch in patches:
        patch['surface']['controlNet'] = [
            [add(_apply(matrix, _vector(point, params)), translation) for point in row]
            for row in patch['surface']['controlNet']]
        patch['normalSemantics'] = 'du_cross_dv'
        patch['normalOrientation'] = 'reversed' if determinant < 0 else 'preserved'
        # A previous axis-aligned cache is invalid after a general affine map.
        patch.pop('bounds', None)
    return result


def _geometry_source(source):
    """Adapt standalone sphere fixtures to the kernel's analytic ellipsoid."""
    from ellipsoid import make as ellipsoid_make
    parts = [ellipsoid_make({'radius': p['radius'], 'center': p['center']}, {})
             if p['type'] == 'sphere' else p for p in source['primitives']]
    return {'primitives': parts}


def contains(primitive, point):
    """Classify by the exact inverse map, including orientation reversals."""
    import geometry
    local = _apply(primitive['inverse'], sub(_vector(point, {}), primitive['translation']))
    return geometry.union_box_point(_geometry_source(primitive['source'])['primitives'], local)


def _scaled(value, factor):
    if factor == 0: return Q(0)
    if factor == 1:
        return deepcopy(value)
    if isinstance(value, (int, Q)):
        return value * factor
    if isinstance(value, dict) and 'type' not in value:
        result = deepcopy(value)
        for key in ('constant', 'factor', 'piFactor'):
            if key in result:
                result[key] *= factor
        if 'terms' in result:
            result['terms'] = [_scaled(term, factor) for term in result['terms']]
        if 'plus' in result:
            result['plus'] = _scaled(result['plus'], factor)
        if any(key in value for key in ('constant', 'factor', 'piFactor', 'terms', 'plus')):
            return result
    return {'type': 'product', 'factors': [factor, deepcopy(value)]}


def _sum_values(values):
    values=[value for value in values if value!=0]
    if not values: return Q(0)
    if all(isinstance(value,(int,Q)) for value in values): return sum(values)
    if all(isinstance(value,dict) and set(value)=={'piFactor'} for value in values):
        return {'piFactor':sum(value['piFactor'] for value in values)}
    if len(values)==1: return values[0]
    return {'type':'sum','terms':values}


def _moment_transform(base,primitive,result):
    from exact_expr import multiply

    if 'centralSecondMoment' not in base or 'centroid' not in result: return
    matrix=primitive['matrix']; determinant=abs(primitive['determinant'])
    central=[[_sum_values([_scaled(base['centralSecondMoment'][a][b],determinant*matrix[i][a]*matrix[j][b])
                          for a in range(3) for b in range(3)]) for j in range(3)] for i in range(3)]
    centroid=result['centroid']
    if not isinstance(centroid, (list, tuple)):
        centroid = [{'type': 'pointCoordinate', 'point': deepcopy(centroid), 'index': i}
                    for i in range(3)]
    moment=[[_sum_values([central[i][j],multiply(result['volumeMm3'],centroid[i],centroid[j])])
             for j in range(3)] for i in range(3)]
    def inertia(tensor):
        return [[_sum_values([tensor[k][k] for k in range(3) if k!=i]) if i==j
                 else _scaled(tensor[i][j],Q(-1)) for j in range(3)] for i in range(3)]
    result.update(secondMoment=moment,centralSecondMoment=central,inertiaTensor=inertia(moment),
                  centralInertiaTensor=inertia(central),momentUnits='mm^5')


def _base_measure(source):
    import geometry
    import polyhedron
    source = _geometry_source(source)
    parts = source['primitives']
    if len(parts) > 1:
        if all(p['type'] == 'box' for p in parts):
            source = {'primitives': geometry.boolean_boxes('union', parts, [])}
        elif all(p['type'] in PLANAR for p in parts):
            cells = [cell for p in parts for cell in polyhedron.from_primitive(p)]
            source = {'primitives': polyhedron.boolean('union', [], cells)}
        elif all(part['type']=='graph_solid' for part in parts):
            from surface_ops import graph_boolean
            merged=[parts[0]]
            for part in parts[1:]: merged=graph_boolean('union',merged,[part])
            source={'primitives':merged}
        else:
            unsupported('Exact mass properties of curved unions require an exposed-boundary union implementation.')
    result = geometry.measure(source)
    # A planar union's area must exclude internal partition faces.
    if len(parts) > 1 and all(p['type'] in PLANAR for p in parts) and 'areaMm2' not in result:
        faces = polyhedron.boundary(source['primitives'])
        result['areaMm2'] = polyhedron.measure({'faces': faces})['areaMm2']
    return result


def _area_integral(primitive):
    return {'type': 'surfaceIntegral',
            'domain': {'type': 'boundary', 'source': deepcopy(primitive['source']),
                       'multiplicity': 'exposed union boundary once'},
            'integrand': 'abs(det(M))*norm(transpose(inverse(M))*n)',
            'measure': 'dA', 'normal': 'source outward unit normal, almost everywhere',
            'matrix': primitive['matrix'], 'inverse': primitive['inverse'],
            'determinant': primitive['determinant']}


def measure(primitive):
    """Exact volume/centroid, true bounds where supported, and defined area."""
    base = _base_measure(primitive['source'])
    result = {'volumeMm3': _scaled(base['volumeMm3'], abs(primitive['determinant']))}
    if 'centroid' in base:
        if isinstance(base['centroid'],(list,tuple)):
            from exact_expr import add as scalar_add, multiply

            result['centroid'] = tuple(
                scalar_add(primitive['translation'][i],
                           *(multiply(primitive['matrix'][i][j], base['centroid'][j])
                             for j in range(3)))
                for i in range(3))
        else:
            result['centroid']={'type':'affinePoint','sourceCentroid':base['centroid'],
                                'matrix':primitive['matrix'],'translation':primitive['translation']}
    _moment_transform(base,primitive,result)
    matrix = primitive['matrix']
    gram = tuple(tuple(sum(matrix[k][i] * matrix[k][j] for k in range(3))
                       for j in range(3)) for i in range(3))
    squared_scale = gram[0][0]
    similarity = all(gram[i][j] == (squared_scale if i == j else 0)
                     for i in range(3) for j in range(3))
    result['areaMm2'] = (_scaled(base['areaMm2'], squared_scale)
                        if similarity and 'areaMm2' in base else _area_integral(primitive))
    extent = bounds(primitive)
    if extent is not None:
        result['bounds'] = extent
    return result


def _offset_root(constant, factor, squared):
    squared = Q(squared)
    numerator, denominator = isqrt(squared.numerator), isqrt(squared.denominator)
    if numerator*numerator == squared.numerator and denominator*denominator == squared.denominator:
        return constant + factor * Q(numerator, denominator)
    return {'constant': constant, 'factor': factor, 'sqrt': squared}


def _extremum(operation, arguments):
    if all(isinstance(x, (int, Q)) for x in arguments):
        return (min if operation == 'min' else max)(arguments)
    if all(x == arguments[0] for x in arguments):
        return arguments[0]
    return {'type': operation, 'arguments': arguments}


def _curve_bounds(p, matrix, translation):
    from curve_solid import power
    frame = p['frame']
    polynomials = [[] for _ in range(3)]
    for curve, height in product((p['lower'], p['upper']), (Q(0), p['height'])):
        points = [add(_apply(matrix, add(world(frame, xy),
                      tuple(height*x for x in frame['normal']))), translation) for xy in curve]
        for i in range(3):
            coefficients = power([point[i] for point in points])
            while len(coefficients) > 1 and coefficients[-1] == 0:
                coefficients.pop()
            polynomials[i].append(coefficients)
    result = {}
    for operation in ('min', 'max'):
        values = []
        for polys in polynomials:
            if all(len(poly) <= 2 for poly in polys):
                values.append(_extremum(operation, [value for poly in polys for value in (poly[0], sum(poly))]))
            else:
                values.append({'type': 'polynomialExtremum', 'operation': operation,
                               'polynomials': polys, 'interval': (Q(0), Q(1)),
                               'candidates': 'endpoints and all real derivative roots in interval'})
        result[operation] = tuple(values)
    return result


def _primitive_bounds(p, matrix, translation):
    kind = p['type']
    if kind in PLANAR:
        if kind == 'box':
            points = list(product(*zip(p['min'], p['max'])))
        elif kind == 'polyhedron':
            points = [point for face in p['faces'] for point in face]
        else:
            from prism import vertices
            lower, upper = vertices(p)
            points = lower + upper
        transformed = [add(_apply(matrix, point), translation) for point in points]
        return {operation: tuple((min if operation == 'min' else max)(point[i] for point in transformed)
                                 for i in range(3)) for operation in ('min', 'max')}
    if kind == 'curve_prism':
        return _curve_bounds(p, matrix, translation)
    if kind=='polygon_revolve':
        import polygon_revolve
        return polygon_revolve.bounds(p,matrix,translation)
    if kind=='torus':
        center=add(_apply(matrix,p['center']),translation)
        axis=p['axisDirection']; axis_squared=dot(axis,axis)
        # A ring torus is the Minkowski sum of its major circle and a ball.
        # Linear support functions therefore add exactly, including shear.
        circle_squared=[p['majorRadiusSquared']*(dot(row,row)-dot(row,axis)**2/axis_squared)
                        for row in matrix]
        tube_squared=[p['minorRadius']**2*dot(row,row) for row in matrix]
        return {operation:tuple(_sum_values([
                    _offset_root(center[i],sign,circle_squared[i]),
                    _offset_root(Q(0),sign,tube_squared[i])]) for i in range(3))
                for operation,sign in (('min',-1),('max',1))}
    if kind=='torus_sector':
        import torus_sector
        return torus_sector.bounds(p,matrix,translation)
    if kind=='parallel_loft':
        import parallel_loft
        return parallel_loft.bounds(p,matrix,translation)
    if kind=='elliptic_rounded_box':
        center=add(_apply(matrix,p['center']),translation)
        axes=[p['frame'][key] for key in ('xAxis','yAxis','normal')]
        linear=[sum(abs(dot(row,axes[j]))*p['core'][j] for j in range(3)) for row in matrix]
        squared=[sum((dot(row,axes[j])*p['radii'][j])**2 for j in range(3)) for row in matrix]
        return {operation:tuple(_offset_root(center[i]+sign*linear[i],sign,squared[i]) for i in range(3))
                for operation,sign in (('min',-1),('max',1))}
    if kind=='capsule':
        center=add(_apply(matrix,p['center']),translation)
        extent=[(abs(dot(row,p['axis']))*p['segmentHalfLength'],p['radius']**2*dot(row,row)) for row in matrix]
        return {operation:tuple(_offset_root(center[i]+sign*extent[i][0],sign,extent[i][1]) for i in range(3))
                for operation,sign in (('min',-1),('max',1))}
    if kind in ('sphere', 'ellipsoid'):
        if kind == 'sphere':
            axes, radii = IDENTITY, (p['radius'],) * 3
        else:
            axes = [p['frame'][key] for key in ('xAxis', 'yAxis', 'normal')]
            radii = p['radii']
        center = add(_apply(matrix, p['center']), translation)
        squared = [sum((dot(row, axis)*radius)**2 for axis, radius in zip(axes, radii)) for row in matrix]
        return {operation: tuple(_offset_root(center[i], sign, squared[i]) for i in range(3))
                for operation, sign in (('min', -1), ('max', 1))}
    if kind in ('cylinder', 'frustum'):
        axis = p['axis']
        if dot(axis, axis) != 1:
            raise ModelError('INVALID_SOLID', 'Cylinder/frustum bounds require the source unit axis.')
        start = p['start']
        end = p.get('end', add(start, tuple(x*p['height'] for x in axis)))
        centers = [add(_apply(matrix, point), translation) for point in (start, end)]
        radii = (p['radius'], p['radius'] if kind == 'cylinder' else p['endRadius'])
        squared = [dot(row, row) - dot(row, axis)**2 for row in matrix]
        return {operation: tuple(_extremum(operation, [
                    _offset_root(center[i], sign*radius, squared[i])
                    for center, radius in zip(centers, radii)]) for i in range(3))
                for operation, sign in (('min', -1), ('max', 1))}
    return None


def bounds(primitive):
    """Return exact world AABB, or None when any source extent is unsupported."""
    extents = [_primitive_bounds(p, primitive['matrix'], primitive['translation'])
               for p in primitive['source']['primitives']]
    if any(extent is None for extent in extents):
        return None
    return {operation: tuple(_extremum(operation, [extent[operation][i] for extent in extents])
                             for i in range(3)) for operation in ('min', 'max')}


