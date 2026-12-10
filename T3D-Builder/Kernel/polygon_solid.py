"""Exact polygonal prisms and homothetic frusta as convex polyhedron cells.

``make`` consumes rational coordinates in an existing right-handed orthonormal
frame and returns a shape with ``polyhedron`` primitives. Loops are ordered
outer first, followed by strictly disjoint holes. Each loop is triangulated
independently, and hole cells are removed through exact half-space Booleans.
The resulting cells have disjoint interiors and closed convex boundaries.
"""

import polyhedron as ph
import prism
from sketch import Q, ModelError, add, bounded, cross, dot, mul, sub, unsupported, world


Q0 = Q(0)
MAX_LOOPS = 16
MAX_VERTICES = 128
MAX_CELLS = ph.MAX_CELLS


def _scalar(value, name):
    if not isinstance(value, Q):
        raise ModelError('INVALID_PARAMETER', f'{name} must already be rational (Q).')
    return bounded(value)


def _vector(value, size, name):
    if not isinstance(value, (list, tuple)) or len(value) != size:
        raise ModelError('INVALID_VECTOR', f'{name} requires {size} rational coordinates.')
    return tuple(_scalar(coordinate, name) for coordinate in value)


def _frame(frame):
    keys = ('origin', 'xAxis', 'yAxis', 'normal')
    if not isinstance(frame, dict) or not all(key in frame for key in keys):
        raise ModelError('INVALID_PARAMETER', 'Supply origin, xAxis, yAxis and normal in frame.')
    result = {key: _vector(frame[key], 3, f'frame.{key}') for key in keys}
    x, y, normal = (result[key] for key in keys[1:])
    if (dot(x, x) != 1 or dot(y, y) != 1 or dot(normal, normal) != 1
            or dot(x, normal) != 0 or cross(normal, x) != y):
        raise ModelError('INVALID_PARAMETER', 'Frame axes must be exactly rational, orthonormal and right-handed.')
    return result


def _profiles(loops):
    if not isinstance(loops, list) or not loops:
        raise ModelError('INVALID_PROFILE', 'Supply a nonempty list of loops, outer first.')
    if len(loops) > MAX_LOOPS:
        raise ModelError('MODEL_LIMIT', 'Polygon solids accept at most 16 loops including the outer loop.')
    if any(not isinstance(loop, list) or len(loop) < 3 for loop in loops):
        raise ModelError('INVALID_PROFILE', 'Each loop must be a list with at least three vertices.')
    if sum(len(loop) for loop in loops) > MAX_VERTICES:
        raise ModelError('MODEL_LIMIT', 'Polygon solids accept at most 128 vertices in total.')
    profiles = []
    for loop_index, loop in enumerate(loops):
        points = [_vector(point, 2, f'loops[{loop_index}] vertex') for point in loop]
        edges = [{'start': a, 'end': b} for a, b in prism.pairs(points)]
        profiles.append(prism.profile_polygon(edges))
    return profiles


def _boundaries_intersect(left, right):
    return any(prism.intersects(a, b, c, d)
               for a, b in prism.pairs(left) for c, d in prism.pairs(right))


def _validate_holes(profiles):
    outer = profiles[0]
    for index, hole in enumerate(profiles[1:], start=1):
        # Inside endpoints alone do not exclude an excursion across a concavity.
        # No contact anywhere on an edge plus inside vertices proves containment
        # of every entire segment in a simple outer polygon.
        if (_boundaries_intersect(outer, hole)
                or any(prism.location(outer, point) != 'inside' for point in hole)):
            raise ModelError('INVALID_PROFILE', 'Every hole edge must lie strictly inside the outer loop.', loop=index)
        for other_index in range(1, index):
            other = profiles[other_index]
            if (_boundaries_intersect(other, hole)
                    or prism.location(other, hole[0]) != 'outside'
                    or prism.location(hole, other[0]) != 'outside'):
                raise ModelError('INVALID_PROFILE', 'Holes must not intersect, touch, overlap or contain one another.',
                                 loops=(other_index, index))


def _check_budget(count):
    if count > MAX_CELLS:
        raise ModelError('MODEL_LIMIT', f'Polygon solid exceeds {MAX_CELLS} convex cells.')


def _triangle_cell(bottom, top, triangle, apex):
    a, b, c = (bottom[index] for index in triangle)
    if apex:
        tip = top[0]
        # A collapsed top is a single vertex, so all four faces have area.
        return ph.make([[a, b, c], [a, tip, b], [b, tip, c], [c, tip, a]])
    u, v, w = (top[index] for index in triangle)
    return ph.make([[a, b, c], [u, v, w],
                    [a, b, v, u], [b, c, w, v], [c, a, u, w]])


def _twice_area(profile):
    return sum((a[0] * b[1] - a[1] * b[0] for a, b in prism.pairs(profile)), Q0)


def make(frame, loops, displacement, top_scale=Q(1), scale_origin=(Q0, Q0)):
    """Return an exact solid shape in the existing polyhedron Boolean format.

    A top vertex is ``world(frame, scale_origin + top_scale *
    (xy - scale_origin)) + displacement``. Displacement may be oblique or
    point opposite the frame normal, but its exact normal component must be
    nonzero. Nonnegative top_scale permits a solid apex when there are no
    holes. At zero scale, holes meet the outer boundary at the common apex,
    which raises NON_MANIFOLD.

    All numeric inputs, including frame coordinates, must already be Q.
    Inputs are read without mutation. Loop winding is normalized by prism.
    Limits apply to input loops, total vertices, initial triangle cells and
    every intermediate Boolean decomposition. Final cells are closed through
    ph.make, and their total volume is checked against the exact frustum law.
    """
    frame = _frame(frame)
    displacement = _vector(displacement, 3, 'displacement')
    top_scale = _scalar(top_scale, 'top_scale')
    scale_origin = _vector(scale_origin, 2, 'scale_origin')
    if top_scale < 0:
        raise ModelError('INVALID_PARAMETER', 'top_scale must be nonnegative.')
    height = dot(displacement, frame['normal'])
    if height == 0:
        raise ModelError('INVALID_PARAMETER', 'Displacement must have a nonzero exact normal component.')

    profiles = _profiles(loops)
    _validate_holes(profiles)
    apex = top_scale == 0
    if apex and len(profiles) > 1:
        raise ModelError('NON_MANIFOLD', 'At zero top_scale, hole boundaries and the outer boundary meet at the common apex.')

    triangulations = [prism.triangulate(profile) for profile in profiles]
    _check_budget(sum(len(triangles) for triangles in triangulations))
    cells = []
    for loop_index, (profile, triangles) in enumerate(zip(profiles, triangulations)):
        bottom = [world(frame, xy) for xy in profile]
        top = [add(world(frame, add(scale_origin, mul(sub(xy, scale_origin), top_scale))), displacement)
               for xy in profile]
        for triangle in triangles:
            cell = _triangle_cell(bottom, top, triangle, apex)
            if loop_index == 0:
                cells.append(cell)
            else:
                # A single cutter keeps ph.boolean's pair budget bounded even
                # when a concave hole has many triangles. The cell budget is
                # still enforced after every cutter by both layers.
                cells = ph.boolean('subtract', cells, [cell])
            _check_budget(len(cells))

    # Boolean clips can retain collinear vertices. Re-sew each convex cell
    # through the canonical constructor before handing it to existing callers.
    cells = [ph.make(cell['faces']) for cell in cells]
    area2 = _twice_area(profiles[0]) - sum((_twice_area(hole) for hole in profiles[1:]), Q0)
    expected_volume = area2 * abs(height) * (Q(1) + top_scale + top_scale * top_scale) / 6
    actual_volume = sum((ph.volume(cell) for cell in cells), Q0)
    if not cells or expected_volume <= 0 or actual_volume != expected_volume:
        raise ModelError('INVALID_SOLID', 'Polygon decomposition does not match its exact enclosed volume.',
                         expectedVolume=expected_volume, actualVolume=actual_volume)
    return {'primitives': cells}


def hollow(frame,loops,displacement,wall,top_scale=Q(1),scale_origin=(Q0,Q0)):
    """Create a constant-width, exact polygonal shell with an open top."""
    frame=_frame(frame); outer_profiles=_profiles(loops)
    if len(outer_profiles)!=1:
        unsupported('Open-top polygon shelling currently supports one concave outer loop without holes.')
    width=_scalar(wall,'wall')
    if width<=0: raise ModelError('INVALID_PARAMETER','wall must be positive.')
    direction=_vector(displacement,3,'displacement'); scale=_scalar(top_scale,'topScale')
    origin=_vector(scale_origin,2,'scaleOrigin'); profile=outer_profiles[0]
    area=_twice_area(profile)
    if area<0: profile=list(reversed(profile)); area=-area
    normals=[]
    for a,b in prism.pairs(profile):
        dx,dy=b[0]-a[0],b[1]-a[1]; squared=dx*dx+dy*dy
        numerator,denominator=__import__('math').isqrt(squared.numerator),__import__('math').isqrt(squared.denominator)
        if numerator*numerator!=squared.numerator or denominator*denominator!=squared.denominator:
            unsupported('Polygon shell offset needs algebraic in-plane unit normals for this edge.')
        normals.append((dy*Q(denominator,numerator),-dx*Q(denominator,numerator)))
    shifted=[]
    for index,point in enumerate(profile):
        previous=normals[index-1]; current=normals[index]
        determinant=previous[0]*current[1]-previous[1]*current[0]
        if not determinant: unsupported('Parallel adjacent sides need exact miter-limit handling.')
        shifted.append((point[0]+width*(previous[1]-current[1])/determinant,
                        point[1]+width*(current[0]-previous[0])/determinant))
    try:
        inner_profile=prism.profile_polygon([{'start':a,'end':b} for a,b in prism.pairs(shifted)])
    except ModelError as error:
        raise ModelError('SELF_INTERSECTING_SHELL','Inward offset profile is invalid; decrease wall.') from error
    if any(prism.location(profile,point)=='outside' for point in inner_profile):
        raise ModelError('INVALID_WALL','Wall exceeds local profile thickness.')
    for a,b in prism.pairs(inner_profile):
        direction=sub(b,a); split={Q(0),Q(1)}
        for c,d in prism.pairs(profile):
            other=sub(d,c); offset=sub(c,a); determinant=direction[0]*other[1]-direction[1]*other[0]
            if determinant:
                t=(offset[0]*other[1]-offset[1]*other[0])/determinant
                u=(offset[0]*direction[1]-offset[1]*direction[0])/determinant
                if 0<t<1 and 0<=u<=1: split.add(t)
        values=sorted(split)
        if any(prism.location(profile,add(a,mul(direction,(lo+hi)/2)))=='outside'
               for lo,hi in zip(values,values[1:])):
            raise ModelError('INVALID_WALL','Inner offset edges cross the outer profile.')
    if scale<=0: raise ModelError('INVALID_PARAMETER','topScale must be positive for a hollow loft.')
    upper=[add(world(frame,(origin[0]+scale*(point[0]-origin[0]),origin[1]+scale*(point[1]-origin[1]))),direction) for point in profile]
    inner_upper=[add(world(frame,(origin[0]+scale*(point[0]-origin[0]),origin[1]+scale*(point[1]-origin[1]))),direction) for point in inner_profile]
    outer=make(frame,[profile],direction,scale,origin)['primitives']
    inner=make(frame,[inner_profile],direction,scale,origin)['primitives']
    body=ph.boolean('subtract',outer,inner)
    if not body: raise ModelError('NO_SOLID','Shell thickness removes all material.')
    boundary=ph.boundary(body)
    top_normal=frame['normal']
    top_offset=dot(top_normal,upper[0])
    boundary=[face for face in boundary if not all(dot(point,top_normal)==top_offset for point in face)]
    boundary=ph.subdivide_edges(boundary)
    from collections import Counter
    open_edges=[edge for edge,count in Counter(tuple(sorted((a,b))) for face in boundary
                                               for a,b in prism.pairs(face)).items() if count==1]
    return {'primitives':[{'type':'surface_shell','faces':boundary,'closed':False,'openEdges':open_edges}]}
