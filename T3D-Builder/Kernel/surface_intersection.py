"""Exact intersection of closed affine-planar ``exact_surface`` patches.

Integration: register WORKER_OPERATION in the worker and delegate to
query(spec, built), with firstSurfaceId and secondSurfaceId selecting active
shapes. Pass the returned value through sketch.json_exact at the wire boundary.
Coordinates remain Fraction values internally. Lines use geometry.line's
{type, start, end} representation with three-dimensional endpoints.

status is 'exact' or 'unsupported'. Exact results contain segments, isolated
points, and coincidentAreas. Each coincident area has a rational plane equation
normal dot X = offset and closed polygon cells in 3D (implicit closing edge).
The union of the cells is the area intersection. Cell interiors are disjoint,
and internal triangulation edges have no boundary significance. Separate
segments/points describe contacts outside that area union. Empty lists mean an
empty intersection. Boundaries are included throughout.

Supported surfaces follow surface_ops.affine's certificate: constant-weight
polynomial B-splines with exact Greville affine coefficient identities. Rectangular
parameter ranges and simple, possibly concave uvLoop trims are supported.
Curved and unequal-weight surfaces return structured unsupported.
Invalid references and degenerate/invalid geometry raise kernel ModelError.
This module performs no build, registration, model execution or mutation.
"""
from sketch import Q, ModelError, add, sub, mul, dot, cross, unsupported
from geometry import line
from prism import location, on, orient, pairs, profile_polygon, triangulate
import surface_ops
import surface


WORKER_OPERATION = 'intersect_surfaces'


def _project(point, axes):
    return tuple(Q(point[i]) for i in axes)


def _polygon(patch):
    surface = patch['surface']
    if surface['uDegree'] < 1 or surface['vDegree'] < 1:
        raise ModelError('DEGENERATE_GEOMETRY', 'The patch has zero planar area.')
    _, _, _, normal = surface_ops.affine(surface)
    # Evaluation honors non-unit knot domains and the current trim ranges.
    points = [tuple(Q(x) for x in p) for p in surface_ops.planar_polygon(patch)]
    drop = max(range(3), key=lambda i: abs(normal[i]))
    axes = [i for i in range(3) if i != drop]
    projected = [_project(p, axes) for p in points]
    profile_polygon([{'start': a, 'end': b} for a, b in pairs(projected)])
    return points, tuple(Q(x) for x in normal)


def _merge_intervals(intervals):
    result = []
    for lo, hi in sorted(intervals):
        if result and lo <= result[-1][1]:
            result[-1] = (result[-1][0], max(hi, result[-1][1]))
        else:
            result.append((lo, hi))
    return result


def _line_intervals(points, normal, origin, direction):
    """Intersect a full supporting line with a closed simple polygon."""
    drop = max(range(3), key=lambda i: abs(normal[i]))
    axes = [i for i in range(3) if i != drop]
    polygon = [_project(p, axes) for p in points]
    base, delta = _project(origin, axes), _project(direction, axes)
    axis = next(i for i in range(2) if delta[i])
    cuts = set()
    for a, b in pairs(polygon):
        edge = sub(b, a)
        determinant = delta[0] * edge[1] - delta[1] * edge[0]
        offset = sub(a, base)
        if determinant:
            t = (offset[0] * edge[1] - offset[1] * edge[0]) / determinant
            u = (offset[0] * delta[1] - offset[1] * delta[0]) / determinant
            if 0 <= u <= 1:
                cuts.add(t)
        elif offset[0] * delta[1] == offset[1] * delta[0]:
            cuts.update((p[axis] - base[axis]) / delta[axis] for p in (a, b))
    values = sorted(cuts)
    intervals = [(t, t) for t in values]
    for lo, hi in zip(values, values[1:]):
        if location(polygon, add(base, mul(delta, (lo + hi) / 2))) != 'outside':
            intervals.append((lo, hi))
    return _merge_intervals(intervals)


def _segment_contact(a, b, c, d):
    """Return zero, one or two endpoints for a closed 2D edge intersection."""
    edge, other, offset = sub(b, a), sub(d, c), sub(c, a)
    determinant = edge[0] * other[1] - edge[1] * other[0]
    if determinant:
        t = (offset[0] * other[1] - offset[1] * other[0]) / determinant
        u = (offset[0] * edge[1] - offset[1] * edge[0]) / determinant
        return [add(a, mul(edge, t))] if 0 <= t <= 1 and 0 <= u <= 1 else []
    if orient(a, b, c):
        return []
    shared = sorted({p for p in (a, b, c, d) if on(a, b, p) and on(c, d, p)})
    return shared if len(shared) < 2 else [shared[0], shared[-1]]


def _clean_polygon(points):
    result = []
    for point in points:
        if not result or point != result[-1]:
            result.append(point)
    if len(result) > 1 and result[0] == result[-1]:
        result.pop()
    while len(result) >= 3:
        reduced = [p for i, p in enumerate(result)
                   if not on(result[i - 1], result[(i + 1) % len(result)], p)]
        if len(reduced) == len(result):
            break
        result = reduced
    return result


def _triangle_clip(subject, clip):
    """Convex half-plane clipping, preserving exact edge intersections."""
    polygon = list(subject)
    for a, b in pairs(clip):
        output = []
        for p, q in pairs(polygon):
            x, y = orient(a, b, p), orient(a, b, q)
            if x >= 0:
                output.append(p)
            if x * y < 0:
                output.append(add(p, mul(sub(q, p), x / (x - y))))
        polygon = _clean_polygon(output)
        if len(polygon) < 3:
            return []
    return polygon


def _triangles(polygon):
    ordered = profile_polygon([{'start': a, 'end': b} for a, b in pairs(polygon)])
    return [tuple(ordered[i] for i in indices) for indices in triangulate(ordered)]


def _merge_segments(segments):
    """Join collinear closed contacts, including overlaps and shared endpoints."""
    pending = sorted({tuple(sorted(segment)) for segment in segments})
    result = []
    while pending:
        a, b = pending.pop(0)
        index = 0
        while index < len(pending):
            c, d = pending[index]
            if not orient(a, b, c) and not orient(a, b, d) and c <= b and a <= d:
                a, b = min(a, c), max(b, d)
                pending.pop(index)
                index = 0
            else:
                index += 1
        result.append((a, b))
    return sorted(result)


def _outside_area_segments(segments, cells):
    result = []
    for a, b in segments:
        delta = sub(b, a)
        axis = next(i for i in range(2) if delta[i])
        cuts = {Q(0), Q(1)}
        for cell in cells:
            for c, d in pairs(cell):
                for p in _segment_contact(a, b, c, d):
                    cuts.add((p[axis] - a[axis]) / delta[axis])
        values = sorted(cuts)
        for lo, hi in zip(values, values[1:]):
            middle = add(a, mul(delta, (lo + hi) / 2))
            if all(location(cell, middle) == 'outside' for cell in cells):
                result.append((add(a, mul(delta, lo)), add(a, mul(delta, hi))))
    return _merge_segments(result)


def _coplanar(first, second, normal):
    drop = max(range(3), key=lambda i: abs(normal[i]))
    axes = [i for i in range(3) if i != drop]
    offset = dot(normal, first[0])
    a, b = ([_project(p, axes) for p in polygon] for polygon in (first, second))

    def lift(point):
        xyz = [Q(0)] * 3
        for axis, value in zip(axes, point):
            xyz[axis] = value
        xyz[drop] = (offset - sum(normal[i] * xyz[i] for i in axes)) / normal[drop]
        return tuple(xyz)

    # Triangulating each input makes concave/disconnected intersections exact.
    cells = []
    second_triangles = _triangles(b)
    for triangle in _triangles(a):
        for other in second_triangles:
            cell = _triangle_clip(triangle, other)
            if cell:
                cells.append(cell)
    contacts, segments = set(), []
    for p, q in pairs(a):
        for r, s in pairs(b):
            shared = _segment_contact(p, q, r, s)
            contacts.update(shared)
            if len(shared) == 2:
                segments.append(tuple(shared))
    segments = _outside_area_segments(segments, cells)
    contacts = sorted(p for p in contacts
                      if all(location(cell, p) == 'outside' for cell in cells)
                      and not any(on(x, y, p) for x, y in segments))
    areas = []
    if cells:
        areas.append({'type': 'coincident_planar_area',
                      'plane': {'normal': normal, 'offset': offset},
                      'cells': [[lift(p) for p in cell] for cell in cells]})
    return {'status': 'exact', 'segments': [line(lift(p), lift(q)) for p, q in segments],
            'points': [lift(p) for p in contacts], 'coincidentAreas': areas}


def _intersect(first, second):
    a, n = _polygon(first)
    b, m = _polygon(second)
    direction = cross(n, m)
    empty = {'status': 'exact', 'segments': [], 'points': [], 'coincidentAreas': []}
    if not any(direction):
        return _coplanar(a, b, n) if dot(n, sub(b[0], a[0])) == 0 else empty
    # Intersection of n.X = c and m.X = d without normalizing either normal.
    c, d = dot(n, a[0]), dot(m, b[0])
    origin = mul(add(mul(cross(m, direction), c), mul(cross(direction, n), d)),
                 Q(1) / dot(direction, direction))
    left = _line_intervals(a, n, origin, direction)
    right = _line_intervals(b, m, origin, direction)
    overlaps = _merge_intervals([(max(x, u), min(y, v))
                                 for x, y in left for u, v in right
                                 if max(x, u) <= min(y, v)])
    segments, points = [], []
    for lo, hi in overlaps:
        start = add(origin, mul(direction, lo))
        if lo == hi:
            points.append(start)
        else:
            segments.append(line(start, add(origin, mul(direction, hi))))
    return {**empty, 'segments': segments, 'points': points}


def query(spec, built):
    """Resolve active surface IDs and return an exact, non-mutating query result."""
    if not isinstance(spec, dict) or not isinstance(built, dict):
        raise ModelError('INVALID_PARAMETER', 'Expected query arguments and worker build state.')
    ids = {}
    patches = []
    for key in ('firstSurfaceId', 'secondSurfaceId'):
        ident = spec.get(key)
        if not isinstance(ident, str) or ident not in built.get('active', {}):
            raise ModelError('INVALID_REFERENCE', 'Select two active exact surface patches.', field=key)
        ids[key] = ident
        patches.append(surface_ops.patch(built['active'][ident]))
    try:
        result = _intersect(*patches)
    except ModelError as error:
        if error.code != 'UNSUPPORTED_EXACT_OPERATION':
            raise
        return {**ids, 'status': 'unsupported',
                'reason': {'code': error.code, 'message': str(error), **error.details}}
    return {**ids, **result}


def _distance2(a,b):
    delta=sub(a,b)
    return dot(delta,delta)


def _point_segment(point,a,b):
    direction=sub(b,a); squared=dot(direction,direction)
    if not squared: return (a,a,_distance2(point,a))
    parameter=max(Q(0),min(Q(1),dot(sub(point,a),direction)/squared))
    closest=add(a,mul(direction,parameter))
    return point,closest,_distance2(point,closest)


def _segment_pair(a,b,c,d):
    u,v=sub(b,a),sub(d,c); w=sub(a,c)
    aa,bb,cc=dot(u,u),dot(u,v),dot(v,v)
    dd,ee=dot(u,w),dot(v,w)
    candidates=[_point_segment(a,c,d),_point_segment(b,c,d),
                tuple(reversed(_point_segment(c,a,b))),tuple(reversed(_point_segment(d,a,b)))]
    denominator=aa*cc-bb*bb
    if denominator:
        first=(bb*ee-cc*dd)/denominator
        second=(aa*ee-bb*dd)/denominator
        if 0<=first<=1 and 0<=second<=1:
            left=add(a,mul(u,first)); right=add(c,mul(v,second))
            candidates.append((left,right,_distance2(left,right)))
    return min(candidates,key=lambda item:item[2])


def _projection(point,polygon,normal):
    offset=dot(normal,sub(point,polygon[0]))/dot(normal,normal)
    projected=sub(point,mul(normal,offset))
    drop=max(range(3),key=lambda index:abs(normal[index]))
    axes=[index for index in range(3) if index!=drop]
    flat=[_project(vertex,axes) for vertex in polygon]
    target=_project(projected,axes)
    return (projected if location(flat,target)!='outside' else None)


def distance(first_shape,second_shape):
    """Exact minimum separation between two affine-planar trimmed patches."""
    first_patch,second_patch=surface_ops.patch(first_shape),surface_ops.patch(second_shape)
    first,normal_a=_polygon(first_patch); second,normal_b=_polygon(second_patch)
    contact=_intersect(first_patch,second_patch)
    if contact['segments'] or contact['points'] or contact['coincidentAreas']:
        if contact['segments']: point=contact['segments'][0]['start']
        elif contact['points']: point=contact['points'][0]
        else: point=contact['coincidentAreas'][0]['cells'][0][0]
        return {'state':'intersecting','minimumDistanceMm':Q(0),'squaredDistanceMm2':Q(0),
                'closestPoints':{'first':point,'second':point},'contact':contact}
    candidates=[]
    for point in first:
        projected=_projection(point,second,normal_b)
        if projected is not None: candidates.append((point,projected,_distance2(point,projected)))
    for point in second:
        projected=_projection(point,first,normal_a)
        if projected is not None: candidates.append((projected,point,_distance2(point,projected)))
    for a,b in pairs(first):
        for c,d in pairs(second): candidates.append(_segment_pair(a,b,c,d))
    left,right,squared=min(candidates,key=lambda item:item[2])
    n,d=__import__('math').isqrt(squared.numerator),__import__('math').isqrt(squared.denominator)
    distance_value=Q(n,d) if n*n==squared.numerator and d*d==squared.denominator else {'sqrt':squared}
    return {'state':'separated','minimumDistanceMm':distance_value,'squaredDistanceMm2':squared,
            'closestPoints':{'first':left,'second':right},'contact':contact}


def _inside_polygon(point,polygon,normal):
    if dot(normal,sub(point,polygon[0])): return False
    drop=max(range(3),key=lambda index:abs(normal[index])); axes=[index for index in range(3) if index!=drop]
    flat=[_project(vertex,axes) for vertex in polygon]
    return location(flat,_project(point,axes))!='outside'


def _project_to_face(point,polygon):
    normal,_=__import__('polyhedron').plane(polygon)
    projected=sub(point,mul(normal,dot(normal,sub(point,polygon[0]))/dot(normal,normal)))
    return (projected if _inside_polygon(projected,polygon,normal) else None)


def _clip_surface_polygon(poly,cell):
    result=list(poly)
    for face in cell['faces']:
        normal,offset=__import__('polyhedron').plane(face)
        output=[]
        for a,b in pairs(result):
            da=dot(normal,a)-offset; db=dot(normal,b)-offset
            if da<=0: output.append(a)
            if da*db<0: output.append(add(a,mul(sub(b,a),da/(da-db))))
        clean=[]
        for point in output:
            if not clean or point!=clean[-1]: clean.append(point)
        if len(clean)>1 and clean[0]==clean[-1]: clean.pop()
        result=clean
        if not result:return []
    return result


def distance_to_planar_solid(surface_shape,solid_shape):
    """Exact distance from an affine-planar trimmed surface to a planar solid."""
    import polyhedron
    import prism
    first=surface_ops.patch(surface_shape)
    polygon,normal=_polygon(first)
    surface_data=first['surface']; uv_loop=surface_ops.uv_polygon(first)
    triangles=prism.triangulate(uv_loop)
    surface_cells=[[surface.evaluate_surface(surface_data,*uv_loop[index]) for index in triangle]
                   for triangle in triangles]
    parts=solid_shape.get('primitives',[])
    if not parts or any(part.get('type') not in ('box','prism','polyhedron') for part in parts):
        unsupported('Mixed surface/solid distance currently requires planar cell solids.')
    cells=[cell for part in parts for cell in polyhedron.from_primitive(part)]
    if len(cells)>polyhedron.MAX_CELLS:
        raise ModelError('MODEL_LIMIT','Mixed surface distance exceeds the planar cell limit.')
    touching_witness=None; overlap_witness=None; candidates=[]
    for cell in cells:
        for triangle in surface_cells:
            clipped=_clip_surface_polygon(triangle,cell)
            if len(clipped)>=3:
                center=tuple(sum(point[axis] for point in clipped)/len(clipped) for axis in range(3))
                area_vector=(Q(0),Q(0),Q(0))
                for a,b in pairs(clipped): area_vector=add(area_vector,cross(a,b))
                if dot(area_vector,normal):
                    if polyhedron.contains(cell,center)=='inside': overlap_witness=center
                    else: touching_witness=clipped[0]
        # Face and edge collections retain their exact native coordinates.
        faces=polyhedron.boundary([cell])
        vertices=sorted({tuple(point) for face in faces for point in face})
        edges=sorted({tuple(sorted((tuple(a),tuple(b)))) for face in faces for a,b in pairs(face)})
        for point in polygon:
            state=polyhedron.contains(cell,point)
            if state=='inside': overlap_witness=point
            elif state=='boundary': touching_witness=point
            for face in faces:
                projected=_project_to_face(point,face)
                if projected is not None: candidates.append((point,projected,_distance2(point,projected)))
        for point in vertices:
            if _inside_polygon(point,polygon,normal): candidates.append((point,point,_distance2(point,point)))
            projected=_projection(point,polygon,normal)
            if projected is not None: candidates.append((projected,point,_distance2(projected,point)))
        for a,b in pairs(polygon):
            for c,d in edges: candidates.append(_segment_pair(a,b,c,d))
    if overlap_witness is not None:
        return {'state':'overlapping','minimumDistanceMm':Q(0),'squaredDistanceMm2':Q(0),
                'closestPoints':{'surface':overlap_witness,'solid':overlap_witness}}
    if touching_witness is not None:
        return {'state':'touching','minimumDistanceMm':Q(0),'squaredDistanceMm2':Q(0),
                'closestPoints':{'surface':touching_witness,'solid':touching_witness}}
    if not candidates: raise ModelError('INVALID_SOLID','Could not construct closest-point candidates for the planar solid.')
    left,right,squared=min(candidates,key=lambda item:item[2])
    numerator,denominator=__import__('math').isqrt(squared.numerator),__import__('math').isqrt(squared.denominator)
    exact=Q(numerator,denominator) if numerator*numerator==squared.numerator and denominator*denominator==squared.denominator else {'sqrt':squared}
    return {'state':'separated','minimumDistanceMm':exact,'squaredDistanceMm2':squared,
            'closestPoints':{'surface':left,'solid':right}}


def ray_query(spec,built):
    """Intersect a nonnegative ray with one finite affine-planar patch."""
    from sketch import v,json_exact
    ident=spec.get('bodyId'); shape=built.get('active',{}).get(ident)
    if shape is None: raise ModelError('INVALID_REFERENCE','Select an active exact surface patch.')
    p=surface_ops.patch(shape); polygon,normal=_polygon(p)
    origin=v(spec.get('origin'),3,{}); direction=v(spec.get('direction'),3,{})
    if not any(direction): raise ModelError('INVALID_DIRECTION','Ray direction must be nonzero.')
    denominator=dot(normal,direction); offset=dot(normal,sub(polygon[0],origin))
    result={'bodyId':ident,'ray':{'origin':origin,'direction':direction,'parameterDomain':{'start':Q(0),'end':None}},
            'geometryKind':'surface','normalConvention':'orientedSurfaceNormal','hits':[],'overlaps':[]}
    if denominator:
        parameter=offset/denominator
        if parameter>=0:
            point=add(origin,mul(direction,parameter))
            if _inside_polygon(point,polygon,normal):
                result['hits']=[{'parameter':parameter,'point':point,'classification':'surfaceContact','normal':normal}]
        result['originState']='boundary' if any(hit['parameter']==0 for hit in result['hits']) else 'outside'
        return json_exact(result)
    if offset:
        result['originState']='outside'
        return json_exact(result)
    intervals=_line_intervals(polygon,normal,origin,direction)
    visible=[(max(lo,Q(0)),hi) for lo,hi in intervals if hi>=0]
    visible=[(lo,hi) for lo,hi in visible if lo<=hi]
    hits=[]
    for lo,hi in visible:
        for parameter in (lo,hi):
            point=add(origin,mul(direction,parameter))
            hits.append({'parameter':parameter,'point':point,'classification':'surfaceBoundaryContact','normal':normal})
        if lo<hi:
            result['overlaps'].append({'start':lo,'end':hi,'normal':normal})
    result['hits']=hits
    result['originState']='boundary' if intervals and any(lo<=0<=hi for lo,hi in intervals) else 'outside'
    return json_exact(result)
