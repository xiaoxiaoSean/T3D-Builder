"""Exact loft between parallel convex polygon sections with planar side faces.

The sections are closed straight-sided polygon profiles lying in parallel planes
with the same normal direction.  Corresponding vertices (same index in each
profile) are connected by quad side faces.  Every side face must be exactly
planar and the resulting closed solid must be convex; the result is then a
native exact ``polyhedron`` primitive with the kernel's exact classification,
volume, bounds and Boolean support.  Twisted or non-planar side faces,
different vertex counts, non-parallel planes and non-convex results fail closed
with a structured error rather than being approximated.
"""
from sketch import Q, ModelError, add, sub, mul, dot, cross, world, unsupported
import polyhedron as ph


def _signed_area_vector(points):
    total = (Q(0), Q(0), Q(0))
    for index, point in enumerate(points):
        following = points[(index + 1) % len(points)]
        total = add(total, cross(point, following))
    return total


def _quad_planar(quad):
    """True when four points are exactly coplanar (including degenerate cases)."""
    base = quad[0]
    normal = None
    for index in range(1, len(quad) - 1):
        candidate = cross(sub(quad[index], base), sub(quad[index + 1], base))
        if candidate != (Q(0), Q(0), Q(0)):
            normal = candidate
            break
    if normal is None:
        return True
    return all(dot(normal, sub(point, base)) == 0 for point in quad[1:])


def make(sections):
    """Build one convex polyhedron primitive from ``[(frame, polygon2d), ...]``."""
    if not isinstance(sections, list) or not 2 <= len(sections) <= 64:
        raise ModelError('INVALID_LOFT', 'Polygon loft requires 2..64 sections.', path='sections')
    normal = sections[0][0]['normal']
    if any(cross(normal, frame['normal']) != (Q(0), Q(0), Q(0)) for frame, _ in sections):
        unsupported('Polygon loft currently requires every section plane to be parallel.')
    if any(dot(normal, frame['normal']) <= 0 for frame, _ in sections):
        unsupported('Polygon loft requires every section plane normal to point in the same direction.')
    offsets = []
    for frame, polygon in sections:
        if not isinstance(polygon, list) or len(polygon) < 3:
            raise ModelError('INVALID_LOFT', 'Each polygon section needs at least three vertices.', path='sections')
        offsets.append(dot(normal, frame['origin']))
    if len(set(offsets)) != len(offsets):
        raise ModelError('INVALID_LOFT', 'Polygon loft section planes must have distinct heights.', path='sections')
    order = sorted(range(len(sections)), key=lambda index: offsets[index])
    counts = {len(sections[index][1]) for index in order}
    if len(counts) != 1:
        raise ModelError('INVALID_LOFT', 'Polygon loft sections must have the same vertex count for one-to-one correspondence.',
                         path='sections')
    count = counts.pop()
    world_polygons = []
    for index in order:
        frame, polygon = sections[index]
        points = [world(frame, (Q(point[0]), Q(point[1]))) for point in polygon]
        if dot(_signed_area_vector(points), normal) <= 0:
            unsupported('Each polygon section must be ordered counter-clockwise about its outward plane normal.')
        world_polygons.append(points)
    faces = [list(world_polygons[0]), list(world_polygons[-1])]
    for lower, upper in zip(world_polygons, world_polygons[1:]):
        for index in range(count):
            following = (index + 1) % count
            quad = [lower[index], lower[following], upper[following], upper[index]]
            if not _quad_planar(quad):
                unsupported('Polygon loft side faces must be exactly planar; twisted or non-planar side faces need a '
                            'general B-rep loft solver.')
            faces.append(quad)
    try:
        cell = ph.make(faces)
    except ModelError as error:
        if error.code == 'UNSUPPORTED_EXACT_OPERATION':
            unsupported('Polygon loft currently requires a convex solid with associative one-to-one vertices: ' + str(error))
        raise
    return cell
