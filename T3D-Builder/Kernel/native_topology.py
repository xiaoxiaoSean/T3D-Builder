"""Exact native boundary topology, independent of presentation tessellation.

``describe(shape, body_id)`` returns bodyId/faces/edges/vertices. Every entity
has an owning bodyId and a body-scoped id. Geometry is typed by ``geometry.type``.
Edges also expose the legacy ``key``, ``unique`` and ``curve`` selection fields.
Face edgeIds/vertexIds and edge/vertex adjacency contain entity IDs, never keys.
Full circles have no artificial seam vertices. Cone apices are real vertices.

Box face suffixes x-min/x-max/y-min/y-max/z-min/z-max are semantic and stable.
Other IDs are geometry hashes, not persistent names across geometric edits.
Planar cell boundaries retain exact coplanar partitions from ph.boundary, but
internal cell faces are removed. General curved Booleans and trimmed surfaces
are explicitly unsupported. Results retain rationals for sketch.json_exact.
"""

import hashlib

import geometry as g
import polyhedron as ph
import prism
from sketch import ModelError, Q, add, cross, dot, json_exact, mul, number, sub, unsupported


_PLANAR = {'box', 'polyhedron', 'prism'}
_AXES = ('xAxis', 'yAxis', 'normal')


def _invalid(message):
    raise ModelError('INVALID_TOPOLOGY', message)


def _hash(value):
    # Keep the precise legacy geometry.topology serialization, including order.
    return hashlib.sha256(repr(json_exact(value)).encode()).hexdigest()[:24]


def _scalar(value):
    return number(value, {})


def _point(value, dimension=3):
    if not isinstance(value, (list, tuple)) or len(value) != dimension:
        _invalid(f'Expected {dimension} exact coordinates.')
    return tuple(_scalar(coordinate) for coordinate in value)


def _frame(value):
    if not isinstance(value, dict) or not {'origin', *_AXES} <= value.keys():
        _invalid('Expected an origin and three orthonormal frame axes.')
    result = {key: _point(value[key]) for key in ('origin', *_AXES)}
    axes = [result[key] for key in _AXES]
    if any(dot(axis, axis) != 1 for axis in axes):
        _invalid('Frame axes must be exact unit vectors.')
    if any(dot(axes[i], axes[j]) for i, j in ((0, 1), (0, 2), (1, 2))):
        _invalid('Frame axes must be exactly perpendicular.')
    # Mirrored primitives in existing models can have left-handed frames.
    return result


def _polygon(value):
    if not isinstance(value, (list, tuple)) or not 3 <= len(value) <= 512:
        _invalid('A planar boundary needs 3..512 vertices.')
    points = [_point(point) for point in value]
    if len(set(points)) != len(points):
        _invalid('A face must not repeat vertices or contain zero-length edges.')
    normal, _ = ph.plane(points)
    drop = max(range(3), key=lambda index: abs(normal[index]))
    axes = [index for index in range(3) if index != drop]
    flat = [tuple(point[index] for index in axes) for point in points]
    count = len(points)
    for index, point in enumerate(points):
        incoming = sub(point, points[index - 1])
        outgoing = sub(points[(index + 1) % count], point)
        if not any(cross(incoming, outgoing)) and dot(incoming, outgoing) <= 0:
            _invalid('A face boundary doubles back on itself.')
    segments = list(prism.pairs(flat))
    for i, (a, b) in enumerate(segments):
        for j in range(i + 2, count):
            if i == 0 and j == count - 1:
                continue
            if prism.intersects(a, b, *segments[j]):
                _invalid('A face boundary crosses or touches itself.')
    return points


def _polygons(value):
    if not isinstance(value, (list, tuple)) or not 1 <= len(value) <= 512:
        _invalid('Expected 1..512 planar faces.')
    return [_polygon(face) for face in value]


def _primitive(raw):
    """Validate and normalize supported kernel primitive representations."""
    if not isinstance(raw, dict) or not isinstance(raw.get('type'), str):
        _invalid('Each primitive must have a type.')
    kind = raw['type']
    required = {
        'box': ('min', 'max'),
        'polyhedron': ('faces',),
        'surface_shell': ('faces',),
        'prism': ('frame', 'height', 'polygon'),
        'cylinder': ('start', 'end', 'axis', 'xAxis', 'yAxis', 'height', 'radius'),
        'frustum': ('start', 'end', 'axis', 'xAxis', 'yAxis', 'height', 'radius', 'endRadius'),
        'cone': ('start', 'end', 'axis', 'xAxis', 'yAxis', 'height', 'radius'),
        'ellipsoid': ('center', 'radii', 'frame'),
        'torus': ('center', 'axisDirection', 'radialDirection', 'majorRadiusSquared', 'minorRadius'),
    }
    if kind not in required:
        unsupported(f'Native topology does not support primitive {kind!r}.')
    if any(key not in raw for key in required[kind]):
        _invalid(f'Missing required {kind} geometry fields.')
    p = {'type': kind}
    if kind == 'box':
        p.update(min=_point(raw['min']), max=_point(raw['max']))
        if any(a >= b for a, b in zip(p['min'], p['max'])):
            _invalid('Box extents must be strictly positive.')
    elif kind in ('polyhedron', 'surface_shell'):
        p['faces'] = _polygons(raw['faces'])
        if kind == 'polyhedron':
            # Validate the convex cell while retaining collinear legacy edges.
            ph.make(p['faces'])
            points = ph.vertices(p['faces'])
            center = mul(tuple(sum(point[k] for point in points) for k in range(3)),
                         _scalar(1) / len(points))
            for face in p['faces']:
                normal, offset = ph.plane(face)
                if dot(normal, center) > offset:
                    face.reverse()
    elif kind == 'prism':
        p.update(frame=_frame(raw['frame']), height=_scalar(raw['height']))
        polygon = raw['polygon']
        if not isinstance(polygon, (list, tuple)) or not 3 <= len(polygon) <= 512:
            _invalid('A prism needs 3..512 profile vertices.')
        p['polygon'] = [_point(point, 2) for point in polygon]
        segments = [g.line(a, b) for a, b in prism.pairs(p['polygon'])]
        # Validate simplicity without changing the orientation used by legacy keys.
        prism.profile_polygon(segments)
        if p['height'] <= 0:
            _invalid('Prism height must be positive.')
    elif kind in ('cylinder', 'frustum', 'cone'):
        frame = _frame({'origin': raw['start'], 'normal': raw['axis'],
                        'xAxis': raw['xAxis'], 'yAxis': raw['yAxis']})
        p.update(start=frame['origin'], end=_point(raw['end']), axis=frame['normal'],
                 xAxis=frame['xAxis'], yAxis=frame['yAxis'], height=_scalar(raw['height']),
                 radius=_scalar(raw['radius']), innerRadius=_scalar(raw.get('innerRadius', 0)))
        p['endRadius'] = _scalar(raw.get('endRadius', 0 if kind == 'cone' else p['radius']))
        if p['height'] <= 0 or p['end'] != add(p['start'], mul(p['axis'], p['height'])):
            _invalid('Axial endpoints must agree with the positive height and unit axis.')
        bottom, top, inner = p['radius'], p['endRadius'], p['innerRadius']
        if min(bottom, top, inner) < 0 or max(bottom, top) == 0:
            _invalid('Axial radii must be nonnegative with a positive outer radius.')
        if inner and inner >= min(bottom, top):
            _invalid('Inner radius must be smaller than both outer radii.')
        if kind == 'cylinder' and bottom != top:
            _invalid('Cylinder cap radii must agree.')
        if kind == 'cone' and bottom != 0 and top != 0:
            _invalid('A cone must have exactly one apex.')
        if kind != 'cylinder' and inner:
            unsupported('Native hollow frustum/cone topology is not implemented.')
    elif kind == 'ellipsoid':
        p.update(center=_point(raw['center']), radii=_point(raw['radii']), frame=_frame(raw['frame']))
        if any(radius <= 0 for radius in p['radii']):
            _invalid('Ellipsoid semiaxes must be positive.')
    else:
        p.update(center=_point(raw['center']), axisDirection=_point(raw['axisDirection']),
                 radialDirection=_point(raw['radialDirection']),
                 majorRadiusSquared=_scalar(raw['majorRadiusSquared']),
                 minorRadius=_scalar(raw['minorRadius']))
        if not any(p['axisDirection']) or dot(p['axisDirection'], p['radialDirection']):
            _invalid('Torus axis must be nonzero and perpendicular to its radial direction.')
        if p['minorRadius'] <= 0 or p['majorRadiusSquared'] <= p['minorRadius'] ** 2:
            _invalid('Native torus topology requires a regular ring torus.')
        if dot(p['radialDirection'], p['radialDirection']) != p['majorRadiusSquared']:
            _invalid('Torus radial direction must encode the exact major radius.')
    return p


class _Boundary:
    def __init__(self, body_id):
        self.body_id = body_id
        self.faces = {}
        self.edges = {}
        self.vertices = {}

    def _entity(self, kind, token, geometry):
        return {'id': f'{self.body_id}:{kind}:{token}', 'bodyId': self.body_id,
                'type': kind, 'geometry': geometry}

    def vertex(self, point):
        token = _hash(point)
        ident = f'{self.body_id}:vertex:{token}'
        if ident not in self.vertices:
            self.vertices[ident] = {**self._entity('vertex', token, {'type': 'point', 'point': point}),
                                    'point': point, 'edgeIds': [], 'faceIds': []}
        elif self.vertices[ident]['point'] != point:
            _invalid('Vertex identifier collision.')
        return ident

    def edge(self, curve):
        key = _hash(curve)
        ident = f'{self.body_id}:edge:{key}'
        if ident not in self.edges:
            vertices = [self.vertex(curve[name]) for name in ('start', 'end')] if curve['type'] == 'line' else []
            self.edges[ident] = {**self._entity('edge', key, curve), 'key': key,
                                 'unique': True, 'curve': curve, 'vertexIds': vertices, 'faceIds': []}
            for vertex_id in vertices:
                self.vertices[vertex_id]['edgeIds'].append(ident)
        elif self.edges[ident]['curve'] != curve:
            _invalid('Edge identifier collision.')
        return ident

    def face(self, surface, edge_ids=(), vertex_ids=(), token=None):
        edge_ids = list(edge_ids)
        vertex_ids = list(dict.fromkeys([*vertex_ids, *(vertex_id for edge_id in edge_ids
                                                       for vertex_id in self.edges[edge_id]['vertexIds'])]))
        if len(set(edge_ids)) != len(edge_ids):
            _invalid('A face repeats a boundary edge.')
        if token is None:
            token = _hash((surface, sorted(edge_ids), sorted(vertex_ids)))
        face = {**self._entity('face', token, surface), 'edgeIds': edge_ids, 'vertexIds': vertex_ids}
        ident = face['id']
        if ident in self.faces:
            _invalid('Duplicate face or face identifier collision.')
        self.faces[ident] = face
        for edge_id in edge_ids:
            self.edges[edge_id]['faceIds'].append(ident)
        for vertex_id in vertex_ids:
            self.vertices[vertex_id]['faceIds'].append(ident)
        return ident

    def finish(self, closed):
        # Construction creates both directions together. Check every incidence
        # before returning so an invalid native boundary cannot escape to callers.
        for face in self.faces.values():
            for edge_id in face['edgeIds']:
                if face['id'] not in self.edges[edge_id]['faceIds']:
                    _invalid('Face/edge adjacency is not reciprocal.')
            for vertex_id in face['vertexIds']:
                if face['id'] not in self.vertices[vertex_id]['faceIds']:
                    _invalid('Face/vertex adjacency is not reciprocal.')
        for edge in self.edges.values():
            if len(edge['faceIds']) not in ((2,) if closed else (1, 2)):
                _invalid('Boundary is open or non-manifold for its geometry kind.')
            for face_id in edge['faceIds']:
                if edge['id'] not in self.faces[face_id]['edgeIds']:
                    _invalid('Edge/face adjacency is not reciprocal.')
            for vertex_id in edge['vertexIds']:
                if edge['id'] not in self.vertices[vertex_id]['edgeIds']:
                    _invalid('Edge/vertex adjacency is not reciprocal.')
        for vertex in self.vertices.values():
            # Two closed components touching only at a vertex have paired edges
            # but a disconnected face fan, so edge incidence alone is insufficient.
            if vertex['edgeIds']:
                remaining = set(vertex['faceIds'])
                pending = [remaining.pop()]
                while pending:
                    face_id = pending.pop()
                    for edge_id in self.faces[face_id]['edgeIds']:
                        edge = self.edges[edge_id]
                        if vertex['id'] in edge['vertexIds']:
                            neighbors = remaining.intersection(edge['faceIds'])
                            remaining.difference_update(neighbors)
                            pending.extend(neighbors)
                if remaining:
                    _invalid('A boundary vertex has a disconnected, non-manifold face fan.')
            for edge_id in vertex['edgeIds']:
                if vertex['id'] not in self.edges[edge_id]['vertexIds']:
                    _invalid('Vertex/edge adjacency is not reciprocal.')
            for face_id in vertex['faceIds']:
                if vertex['id'] not in self.faces[face_id]['vertexIds']:
                    _invalid('Vertex/face adjacency is not reciprocal.')
        return {'bodyId': self.body_id, 'faces': list(self.faces.values()),
                'edges': list(self.edges.values()), 'vertices': list(self.vertices.values())}


def _planar(boundary, parts):
    p = parts[0]
    preferred = {}
    semantics = False
    closed = p['type'] != 'surface_shell'
    if len(parts) > 1:
        cells = []
        for part in parts:
            if part['type'] == 'prism':
                polygon = part['polygon']
                area = sum(a[0] * b[1] - a[1] * b[0] for a, b in prism.pairs(polygon))
                if area < 0:
                    part = {**part, 'polygon': list(reversed(polygon))}
            cells.extend(ph.from_primitive(part))
            if len(cells) > ph.MAX_CELLS:
                raise ModelError('MODEL_LIMIT', 'Native topology exceeds the planar cell limit.')
        bounds = [g.point_minmax(ph.vertices(cell['faces'])) for cell in cells]
        for i, cell in enumerate(cells):
            for j in range(i + 1, len(cells)):
                lo, hi = bounds[i]
                other_lo, other_hi = bounds[j]
                if any(min(hi[k], other_hi[k]) <= max(lo[k], other_lo[k]) for k in range(3)):
                    continue
                if ph.contact(cell, cells[j]) == 'overlap':
                    unsupported('Native topology requires non-overlapping planar cells from exact Boolean decomposition.')
        faces = ph.boundary(cells)
    elif p['type'] == 'box':
        faces = [list(face) for face, _ in g.exterior_box_faces([p])]
        preferred = {tuple(sorted((a, b))): g.line(a, b) for a, b in g.box_edges(p)}
        semantics = True
    elif p['type'] == 'prism':
        bottom, top = prism.vertices(p)
        faces = [list(reversed(bottom)), top]
        faces.extend([bottom[i], bottom[(i + 1) % len(bottom)], top[(i + 1) % len(top)], top[i]]
                     for i in range(len(bottom)))
        preferred = {tuple(sorted((a, b))): g.line(a, b)
                     for a, b in [*prism.pairs(bottom), *prism.pairs(top), *zip(bottom, top)]}
        if ph.volume({'faces': faces}) < 0:
            faces = [list(reversed(face)) for face in faces]
    else:
        faces = ph.subdivide_edges(p['faces'])
    if not faces:
        _invalid('The native boundary is empty.')
    face_keys = set()
    directed_edges = {}
    for polygon in faces:
        canonical = tuple(sorted(polygon))
        if canonical in face_keys:
            _invalid('Duplicate coincident boundary faces.')
        face_keys.add(canonical)
        normal, offset = ph.plane(polygon)
        # Rational plane coefficients need no inexact normal normalization.
        scale = next(value for value in normal if value)
        plane_normal = tuple(value / abs(scale) for value in normal)
        surface = {'type': 'plane', 'normal': plane_normal, 'offset': offset / abs(scale),
                   'boundary': polygon}
        edge_ids = []
        for a, b in prism.pairs(polygon):
            pair = tuple(sorted((a, b)))
            edge_ids.append(boundary.edge(preferred.get(pair, g.line(*pair))))
            directed_edges.setdefault(pair, []).append((a, b))
        token = None
        if semantics:
            for axis, name in enumerate(('x', 'y', 'z')):
                for side in ('min', 'max'):
                    if all(point[axis] == p[side][axis] for point in polygon):
                        token = f'{name}-{side}'
        boundary.face(surface, edge_ids, token=token)
    if closed:
        for uses in directed_edges.values():
            if len(uses) != 2 or uses[0] != tuple(reversed(uses[1])):
                _invalid('Solid boundary edges must have two opposite face uses.')
    return boundary.finish(closed)


def _affine_primitives(part):
    """Expand one properly rotated affine solid into plain native primitives.

    Rigid orthonormal placements keep exact analytic representations: planar
    cells stay planar polyhedra, prisms keep their profile polygon, and
    cylinders/frusta/cones, ellipsoids and tori keep their analytic parameters
    while points translate and directions rotate. Scaling, shear, reflections and
    other source families fail closed because they need a general B-rep.
    """
    matrix = part.get('matrix')
    translation = part.get('translation')
    source = part.get('source')
    if (not isinstance(matrix, (list, tuple)) or len(matrix) != 3
            or not isinstance(translation, (list, tuple)) or len(translation) != 3
            or not isinstance(source, dict) or not isinstance(source.get('primitives'), list)
            or not source['primitives']):
        _invalid('An affine solid needs a 3x3 matrix, a translation and nonempty source primitives.')
    rows = [_point(row, 3) for row in matrix]
    offset = _point(translation, 3)
    for i in range(3):
        for j in range(3):
            if dot(rows[i], rows[j]) != (Q(1) if i == j else Q(0)):
                unsupported('Native topology of a scaled or sheared affine solid requires a general B-rep.')
    if part.get('determinant') != 1:
        unsupported('Native topology currently requires a proper rotation affine solid with determinant +1.')

    def point(value):
        return add(tuple(dot(row, value) for row in rows), offset)

    def vector(value):
        return tuple(dot(row, value) for row in rows)

    def frame(value):
        return {'origin': point(value['origin']),
                **{key: vector(value[key]) for key in ('xAxis', 'yAxis', 'normal')}}

    mapped = []
    for source_part in source['primitives']:
        kind = source_part.get('type') if isinstance(source_part, dict) else None
        if kind in ('box', 'polyhedron'):
            for cell in ph.from_primitive(_primitive(source_part)):
                mapped.append({'type': 'polyhedron',
                               'faces': [[point(vertex) for vertex in face] for face in cell['faces']]})
        elif kind == 'prism':
            native = _primitive(source_part)
            mapped.append({'type': 'prism', 'frame': frame(native['frame']),
                           'polygon': native['polygon'], 'height': native['height']})
        elif kind in ('cylinder', 'frustum', 'cone'):
            native = _primitive(source_part)
            mapped.append({**native, 'start': point(native['start']), 'end': point(native['end']),
                           **{key: vector(native[key]) for key in ('axis', 'xAxis', 'yAxis')}})
        elif kind == 'ellipsoid':
            native = _primitive(source_part)
            mapped.append({**native, 'center': point(native['center']), 'frame': frame(native['frame'])})
        elif kind == 'torus':
            native = _primitive(source_part)
            mapped.append({**native, 'center': point(native['center']),
                           'axisDirection': vector(native['axisDirection']),
                           'radialDirection': vector(native['radialDirection'])})
        else:
            unsupported(f'Native topology of a rigidly transformed {kind!r} primitive is not implemented.')
    return mapped


def _axial(boundary, p):
    rings = [[], []]
    for index, (center, outer) in enumerate(((p['start'], p['radius']), (p['end'], p['endRadius']))):
        for radius in (outer, p['innerRadius']):
            if radius:
                curve = {'type': 'circle', 'center': center, 'radius': radius,
                         'xAxis': p['xAxis'], 'yAxis': p['yAxis'], 'normal': p['axis']}
                rings[index].append(boundary.edge(curve))
        if outer:
            normal = mul(p['axis'], -1 if index == 0 else 1)
            surface = {'type': 'plane', 'origin': center, 'normal': normal,
                       'offset': dot(normal, center), 'xAxis': p['xAxis'], 'yAxis': p['yAxis'],
                       'outerRadius': outer, 'innerRadius': p['innerRadius']}
            boundary.face(surface, rings[index])
    apices = [boundary.vertex(center) for center, radius in
              ((p['start'], p['radius']), (p['end'], p['endRadius'])) if radius == 0]
    outer_edges = [ring[0] for ring in rings if ring]
    side = {key: p[key] for key in ('start', 'end', 'axis', 'xAxis', 'yAxis', 'height', 'radius', 'endRadius')}
    side['type'] = 'cylinder' if p['radius'] == p['endRadius'] else 'cone'
    side['orientation'] = 'outward'
    boundary.face(side, outer_edges, apices)
    if p['innerRadius']:
        inner_side = {**side, 'radius': p['innerRadius'], 'endRadius': p['innerRadius'],
                      'orientation': 'inward'}
        boundary.face(inner_side, [ring[1] for ring in rings])
    return boundary.finish(closed=True)


def describe(shape, body_id):
    """Describe one owning body's exact boundary or raise ModelError.

    ``shape`` is the kernel's {'primitives': [...]} representation. Multiple
    non-overlapping cells may combine box/polyhedron/prism primitives. Multiple analytic solids
    or mixed solid/shell representations require a general B-rep and fail with
    UNSUPPORTED_EXACT_OPERATION. Shell edges may have one incident face.
    Fractions/integers/exact numeric strings are accepted, floats are rejected.
    No caller input is mutated. Empty bodies and invalid incidence fail closed.
    """
    if not isinstance(body_id, str) or not body_id.strip():
        raise ModelError('INVALID_REFERENCE', 'Native topology requires a nonempty owning body ID.')
    if not isinstance(shape, dict):
        _invalid('Expected a kernel shape object.')
    raw_parts = shape.get('primitives')
    if not isinstance(raw_parts, (list, tuple)) or not raw_parts:
        _invalid('Expected a nonempty list of shape primitives.')
    if len(raw_parts) > ph.MAX_CELLS:
        raise ModelError('MODEL_LIMIT', 'Native topology exceeds the primitive limit.')
    if any(isinstance(part, dict) and part.get('type') == 'affine_solid' for part in raw_parts):
        if not all(isinstance(part, dict) and part.get('type') == 'affine_solid' for part in raw_parts):
            unsupported('Native topology does not mix affine solids with direct native primitives.')
        expanded = []
        for part in raw_parts:
            expanded.extend(_affine_primitives(part))
        raw_parts = expanded
        if len(raw_parts) > ph.MAX_CELLS:
            raise ModelError('MODEL_LIMIT', 'Native topology exceeds the primitive limit.')
    if len(raw_parts)==1 and isinstance(raw_parts[0],dict) and raw_parts[0].get('type')=='polygon_revolve':
        import polygon_revolve
        return polygon_revolve.topology(raw_parts[0],body_id)
    if len(raw_parts)==1 and isinstance(raw_parts[0],dict) and raw_parts[0].get('type')=='torus_sector':
        import torus_sector
        return torus_sector.topology(raw_parts[0],body_id)
    if len(raw_parts)==1 and isinstance(raw_parts[0],dict) and raw_parts[0].get('type')=='parallel_loft':
        import parallel_loft
        return parallel_loft.topology(raw_parts[0],body_id)
    if len(raw_parts)==1 and isinstance(raw_parts[0],dict) and raw_parts[0].get('type')=='capsule':
        p=raw_parts[0]; center=_point(p['center']); radius=_scalar(p['radius']); half=_scalar(p['segmentHalfLength'])
        axis=_point(p['axis']); x=_point(p['xAxis']); y=_point(p['yAxis'])
        _frame({'origin':center,'normal':axis,'xAxis':x,'yAxis':y})
        if radius<=0 or half<0: _invalid('Capsule radius must be positive and its segment half-length nonnegative.')
        boundary=_Boundary(body_id)
        if not half:
            boundary.face({'type':'sphere','center':center,'radius':radius,'closed':True})
            return boundary.finish(closed=True)
        low=sub(center,mul(axis,half)); high=add(center,mul(axis,half))
        rings=[boundary.edge({'type':'circle','center':point,'radius':radius,'xAxis':x,'yAxis':y,'normal':axis}) for point in (low,high)]
        boundary.face({'type':'cylinder','start':low,'end':high,'axis':axis,'radius':radius,'orientation':'outward'},rings)
        boundary.face({'type':'hemisphere','center':low,'radius':radius,'axis':mul(axis,-1),'orientation':'outward'},[rings[0]])
        boundary.face({'type':'hemisphere','center':high,'radius':radius,'axis':axis,'orientation':'outward'},[rings[1]])
        return boundary.finish(closed=True)
    parts = [_primitive(part) for part in raw_parts]
    if len(parts) > 1 and any(part['type'] not in _PLANAR for part in parts):
        unsupported('Combined analytic or shell topology requires a general exact B-rep.')
    boundary = _Boundary(body_id)
    p = parts[0]
    if p['type'] in _PLANAR or p['type'] == 'surface_shell':
        return _planar(boundary, parts)
    if p['type'] in ('cylinder', 'frustum', 'cone'):
        return _axial(boundary, p)
    # A regular ellipsoid or ring torus is one closed analytic surface. Native
    # geometry has no tessellation seams, polygonal edges or mesh vertices.
    boundary.face({**p, 'closed': True})
    return boundary.finish(closed=True)
