"""Exact minimum distance between two triangulated mesh surfaces."""
from sketch import ModelError, Q, add, cross, dot, mul, sub, json_exact

_MAX_TRIANGLE_PAIRS = 1_000_000


def _point(vertices, index):
    return vertices[index]


def _bounds(triangle):
    return tuple(map(min, zip(*triangle))), tuple(map(max, zip(*triangle)))


def _bounds_distance_squared(first, second):
    lo, hi = first
    other_lo, other_hi = second
    delta = tuple(max(Q(0), other_lo[i]-hi[i], lo[i]-other_hi[i]) for i in range(3))
    return dot(delta, delta)


def _normal(triangle):
    a, b, c = triangle
    return cross(sub(b, a), sub(c, a))


def _inside_triangle(point, triangle, normal):
    if not any(normal) or dot(normal, sub(point, triangle[0])):
        return False
    signs = [dot(cross(sub(b, a), sub(point, a)), normal)
             for a, b in zip(triangle, triangle[1:] + triangle[:1])]
    return all(value >= 0 for value in signs) or all(value <= 0 for value in signs)


def _point_segment(point, first, second):
    direction = sub(second, first)
    squared = dot(direction, direction)
    if not squared:
        return first
    parameter = max(Q(0), min(Q(1), dot(sub(point, first), direction)/squared))
    return add(first, mul(direction, parameter))


def _point_triangle(point, triangle):
    normal = _normal(triangle)
    squared = dot(normal, normal)
    if squared:
        projection = sub(point, mul(normal, dot(normal, sub(point, triangle[0]))/squared))
        if _inside_triangle(projection, triangle, normal):
            return point, projection
    candidates = [(point, _point_segment(point, a, b))
                  for a, b in zip(triangle, triangle[1:] + triangle[:1])]
    return min(candidates, key=lambda pair: (dot(sub(pair[0], pair[1]), sub(pair[0], pair[1])), pair))


def _segment_segment(a, b, c, d):
    u, v, w = sub(b, a), sub(d, c), sub(a, c)
    uu, uv, vv = dot(u, u), dot(u, v), dot(v, v)
    uw, vw = dot(u, w), dot(v, w)
    candidates = [(point, _point_segment(point, c, d)) for point in (a, b)]
    candidates.extend((_point_segment(point, a, b), point) for point in (c, d))
    denominator = uu*vv-uv*uv
    if denominator:
        first_parameter = (uv*vw-vv*uw)/denominator
        second_parameter = (uu*vw-uv*uw)/denominator
        if 0 <= first_parameter <= 1 and 0 <= second_parameter <= 1:
            candidates.append((add(a, mul(u, first_parameter)),
                               add(c, mul(v, second_parameter))))
    return min(candidates, key=lambda pair: (dot(sub(pair[0], pair[1]), sub(pair[0], pair[1])), pair))


def _segment_triangle(first, second, triangle):
    normal = _normal(triangle)
    if not any(normal):
        return None
    start_side = dot(normal, sub(first, triangle[0]))
    end_side = dot(normal, sub(second, triangle[0]))
    if start_side == 0 and _inside_triangle(first, triangle, normal):
        return first
    if end_side == 0 and _inside_triangle(second, triangle, normal):
        return second
    if (start_side < 0 < end_side) or (end_side < 0 < start_side):
        parameter = start_side/(start_side-end_side)
        if 0 <= parameter <= 1:
            point = add(first, mul(sub(second, first), parameter))
            if _inside_triangle(point, triangle, normal):
                return point
    return None


def _triangle_distance(first, second):
    for a, b in zip(first, first[1:] + first[:1]):
        point = _segment_triangle(a, b, second)
        if point is not None:
            return Q(0), point, point
    for a, b in zip(second, second[1:] + second[:1]):
        point = _segment_triangle(a, b, first)
        if point is not None:
            return Q(0), point, point

    candidates = [_point_triangle(point, second) for point in first]
    candidates.extend((other, point) for point, other in
                      (_point_triangle(vertex, first) for vertex in second))
    candidates.extend(_segment_segment(a, b, c, d)
                      for a, b in zip(first, first[1:] + first[:1])
                      for c, d in zip(second, second[1:] + second[:1]))
    first_point, second_point = min(
        candidates,
        key=lambda pair: (dot(sub(pair[0], pair[1]), sub(pair[0], pair[1])), pair))
    delta = sub(first_point, second_point)
    return dot(delta, delta), first_point, second_point


def _mesh(mesh):
    if not isinstance(mesh, dict) or mesh.get('sourceKind') != 'mesh':
        raise ModelError('INVALID_REFERENCE', 'Select an imported triangulated mesh.')
    vertices, faces = mesh.get('vertices'), mesh.get('faces')
    if not isinstance(vertices, list) or not isinstance(faces, list) or not faces:
        raise ModelError('INVALID_MESH', 'A distance query needs a nonempty triangle mesh.')
    triangles = []
    for face_index, face in enumerate(faces):
        if not isinstance(face, (list, tuple)) or len(face) != 3:
            raise ModelError('INVALID_MESH', 'Every mesh face must contain three vertex indices.', faceIndex=face_index)
        if any(type(index) is not int or not 0 <= index < len(vertices) for index in face):
            raise ModelError('INVALID_MESH', 'Mesh face index is out of range.', faceIndex=face_index)
        triangle = tuple(vertices[index] for index in face)
        if any(not isinstance(point, (list, tuple)) or len(point) != 3 for point in triangle):
            raise ModelError('INVALID_MESH', 'Mesh vertices must contain three coordinates.', faceIndex=face_index)
        triangles.append((triangle, _bounds(triangle)))
    return triangles


def distance(first_mesh, second_mesh):
    """Return exact surface distance and rational closest-point witnesses."""
    first, second = _mesh(first_mesh), _mesh(second_mesh)
    work = 0
    best = None
    for first_triangle, first_bounds in first:
        for second_triangle, second_bounds in second:
            lower_bound = _bounds_distance_squared(first_bounds, second_bounds)
            if best is not None and lower_bound > best[0]:
                continue
            work += 1
            if work > _MAX_TRIANGLE_PAIRS:
                raise ModelError('MODEL_LIMIT', 'Mesh minimum distance exceeds one million exact triangle pairs.')
            candidate = _triangle_distance(first_triangle, second_triangle)
            if best is None or (candidate[0], candidate[1], candidate[2]) < best:
                best = candidate
                if best[0] == 0:
                    break
        if best is not None and best[0] == 0:
            break
    if best is None:
        raise ModelError('INVALID_MESH', 'Meshes contain no measurable triangles.')
    squared, first_point, second_point = best
    numerator = __import__('math').isqrt(squared.numerator)
    denominator = __import__('math').isqrt(squared.denominator)
    minimum = Q(numerator, denominator) if numerator*numerator == squared.numerator and denominator*denominator == squared.denominator else {'sqrt': squared}
    return json_exact({'sourceKind': 'mesh_pair', 'status': 'contact' if not squared else 'separated',
                       'contactSemantics': 'surface_intersection_or_touching' if not squared else None,
                       'minimumDistanceMm': minimum, 'squaredDistanceMm2': squared,
                       'closestPoints': {'first': first_point, 'second': second_point},
                       'metric': 'triangle_surface_set_distance'})


def distance_to_planar_solid(mesh, shape):
    """Return exact mesh-surface distance to a planar-cell solid union."""
    import polyhedron

    triangles = _mesh(mesh)
    parts = shape.get('primitives') if isinstance(shape, dict) else None
    if not isinstance(parts, list) or not parts:
        raise ModelError('INVALID_SOLID', 'Select a planar-cell solid shape.')
    cells = [cell for part in parts for cell in polyhedron.from_primitive(part)]
    if not cells:
        raise ModelError('INVALID_SOLID', 'The planar solid has no convex cells.')

    mesh_vertices = sorted({point for triangle, _ in triangles for point in triangle})
    for point in mesh_vertices:
        if any(polyhedron.contains(cell, point) != 'outside' for cell in cells):
            return json_exact({'sourceKind': 'mesh_solid_pair', 'status': 'contact',
                               'contactSemantics': 'mesh_surface_intersects_or_enters_solid',
                               'minimumDistanceMm': Q(0), 'squaredDistanceMm2': Q(0),
                               'closestPoints': {'first': point, 'second': point},
                               'metric': 'mesh_surface_to_solid_set_distance'})

    boundary_faces = polyhedron.boundary(cells)
    boundary_vertices = []
    boundary_indices = {}
    boundary_triangles = []
    for face in boundary_faces:
        for index in range(1, len(face)-1):
            triangle = (face[0], face[index], face[index+1])
            indices = []
            for point in triangle:
                if point not in boundary_indices:
                    boundary_indices[point] = len(boundary_vertices)
                    boundary_vertices.append(point)
                indices.append(boundary_indices[point])
            boundary_triangles.append(indices)
    if not boundary_triangles:
        raise ModelError('INVALID_SOLID', 'The planar solid has no exact exterior boundary.')
    boundary_mesh = {'sourceKind': 'mesh', 'vertices': boundary_vertices,
                     'faces': boundary_triangles}
    result = distance(mesh, boundary_mesh)
    return {**result, 'sourceKind': 'mesh_solid_pair',
            'metric': 'mesh_surface_to_solid_set_distance'}


def triangulate_planar_surface(shape):
    """Convert exact affine-planar trims and polygonal shell faces to exact triangles."""
    import surface_ops
    import surface
    import prism
    import polyhedron

    parts = shape.get('primitives') if isinstance(shape, dict) else None
    if not isinstance(parts, list) or not parts or any(
            part.get('type') not in ('exact_surface', 'surface_shell') for part in parts):
        raise ModelError('INVALID_SURFACE', 'Select planar patches or a polygonal surface shell.')
    vertices = []
    indices = {}
    faces = []

    def add_triangle(points):
        face = []
        for point in points:
            if point not in indices:
                indices[point] = len(vertices)
                vertices.append(point)
            face.append(indices[point])
        faces.append(face)
        if len(faces) > 24000:
            raise ModelError('MODEL_LIMIT', 'Surface distance exceeds 24,000 exact triangles.')

    def triangulate_face(loop):
        normal, _ = polyhedron.plane(loop)
        drop = max(range(3), key=lambda axis: abs(normal[axis]))
        axes = [axis for axis in range(3) if axis != drop]
        flat = [tuple(point[axis] for axis in axes) for point in loop]
        area = sum(a[0]*b[1]-a[1]*b[0] for a,b in zip(flat,flat[1:]+flat[:1]))
        if not area:
            raise ModelError('INVALID_SURFACE', 'A surface boundary loop has zero area.')
        if area < 0:
            loop = list(reversed(loop))
            flat = list(reversed(flat))
        for triangle in prism.triangulate(flat):
            add_triangle([loop[index] for index in triangle])

    for part in parts:
        if part['type'] == 'exact_surface':
            surface_ops.affine(part['surface'])
            loop = surface_ops.uv_polygon(part)
            triangles = prism.triangulate(loop)
            patch_points = [surface.evaluate_surface(part['surface'], *uv) for uv in loop]
            for triangle in triangles:
                add_triangle([patch_points[index] for index in triangle])
        else:
            for loop in part['faces']:
                triangulate_face(loop)
    if not faces:
        raise ModelError('INVALID_SURFACE', 'The selected planar surface has no triangles.')
    return {'sourceKind': 'mesh', 'vertices': vertices, 'faces': faces}


def distance_to_planar_surface(mesh, shape):
    """Return exact mesh-surface distance to affine-planar trims or polygon shells."""
    patch_mesh = triangulate_planar_surface(shape)
    result = distance(mesh, patch_mesh)
    return {**result, 'sourceKind': 'mesh_surface_pair',
            'metric': 'mesh_surface_to_exact_planar_patch_or_shell_distance'}

