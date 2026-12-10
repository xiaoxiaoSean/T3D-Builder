"""Exact native structural checks with explicit geometric validation limits."""
from collections import Counter
from math import isqrt
import hashlib
import json

import geometry
import native_topology
import prism
from sketch import Q, ModelError, add, sub, dot, cross, json_exact, number


def _exact_point(value):
    if isinstance(value, (int, Q)):
        return tuple(Q(component) for component in value)
    raise ModelError('INVALID_SOLID', 'Thin-wall analysis needs exact rational coordinates.')


def _sqrt_rational(value):
    value = Q(value)
    if value < 0:
        return None
    numerator, denominator = value.numerator, value.denominator
    top, bottom = isqrt(numerator), isqrt(denominator)
    return Q(top, bottom) if top * top == numerator and bottom * bottom == denominator else None


def _face_planes(shape):
    """Convex planar faces with exact outward planes, or None when unavailable."""
    import polyhedron
    faces = []
    for part in shape.get('primitives', []):
        if not isinstance(part, dict) or part.get('type') not in ('box', 'polyhedron', 'prism'):
            return None
        try:
            cells = polyhedron.from_primitive(part)
        except ModelError:
            return None
        for cell in cells:
            for points in cell['faces']:
                face = [_exact_point(point) for point in points]
                if len(face) < 3 or len(set(face)) != len(face):
                    return None
                normal = cross(sub(face[1], face[0]), sub(face[2], face[0]))
                if normal == (0, 0, 0):
                    return None
                offset = dot(normal, face[0])
                if any(dot(normal, point) != offset for point in face):
                    return None
                for index in range(len(face)):
                    edge = sub(face[(index + 1) % len(face)], face[index])
                    following = sub(face[(index + 2) % len(face)], face[(index + 1) % len(face)])
                    if dot(cross(edge, following), normal) < 0:
                        return None
                faces.append({'points': face, 'normal': normal, 'offset': offset})
    return faces


def _overlap_2d(first, second):
    """Exact separating-axis overlap test for two convex projected polygons."""
    def axes(points):
        result = []
        for index in range(len(points)):
            edge = sub(points[(index + 1) % len(points)], points[index])
            result.append((-edge[1], edge[0]))
        return result
    for axis in axes(first) + axes(second):
        if axis == (0, 0):
            continue
        first_values = [point[0] * axis[0] + point[1] * axis[1] for point in first]
        second_values = [point[0] * axis[0] + point[1] * axis[1] for point in second]
        if max(first_values) < min(second_values) or max(second_values) < min(first_values):
            return False
    return True


def _cell_edges(cell):
    directions = []
    for face in cell['faces']:
        for index in range(len(face)):
            edge = sub(face[(index + 1) % len(face)], face[index])
            if edge != (0, 0, 0):
                directions.append(edge)
    return directions


def _extent_on_axis(cell, axis):
    values = [dot(point, axis) for face in cell['faces'] for point in face]
    return min(values), max(values)


def _planar_cells(shape):
    """Convex cells of a planar solid shape, or None when the family is unsupported."""
    import polyhedron
    cells = []
    for part in shape.get('primitives', []):
        if not isinstance(part, dict) or part.get('type') not in ('box', 'polyhedron', 'prism'):
            return None
        try:
            cells.extend(polyhedron.from_primitive(part))
        except ModelError:
            return None
    return cells


def _cells_overlap(first, second):
    """Exact convex-polytope separating-axis test; True only when interiors overlap."""
    axes = []
    for cell in (first, second):
        for face in cell['faces']:
            normal = cross(sub(face[1], face[0]), sub(face[2], face[0]))
            if normal != (0, 0, 0):
                axes.append(normal)
    for first_edge in _cell_edges(first):
        for second_edge in _cell_edges(second):
            axis = cross(first_edge, second_edge)
            if axis != (0, 0, 0):
                axes.append(axis)
    if len(axes) > 4096:
        raise ModelError('MODEL_LIMIT', 'Self-intersection analysis exceeded the separating-axis budget.',
                         axes=len(axes))
    for axis in axes:
        first_low, first_high = _extent_on_axis(first, axis)
        second_low, second_high = _extent_on_axis(second, axis)
        if first_high <= second_low or second_high <= first_low:
            return False
    return True


def _self_intersection_cells(shape, limit=64):
    """Overlapping convex cell pairs for a planar body, or None when unsupported."""
    cells = _planar_cells(shape)
    if cells is None:
        return None
    if len(cells) > limit:
        return None
    overlaps = []
    for first_index in range(len(cells)):
        for second_index in range(first_index + 1, len(cells)):
            if _cells_overlap(cells[first_index], cells[second_index]):
                overlaps.append({'firstCellIndex': first_index, 'secondCellIndex': second_index,
                                 'proof': 'no separating axis exists between the two convex cells'})
    return overlaps


def _thin_walls(shape, threshold):
    """Exact opposite-face pairs closer than ``threshold`` with overlapping projections."""
    faces = _face_planes(shape)
    if faces is None:
        return None
    walls = []
    for first_index in range(len(faces)):
        for second_index in range(first_index + 1, len(faces)):
            first, second = faces[first_index], faces[second_index]
            if cross(first['normal'], second['normal']) != (0, 0, 0):
                continue
            if dot(first['normal'], second['normal']) >= 0:
                continue
            gap_squared = (first['offset'] - second['offset']) ** 2
            if gap_squared == 0:
                continue
            norm_squared = dot(first['normal'], first['normal'])
            if gap_squared >= threshold * threshold * norm_squared:
                continue
            normal = first['normal']
            drop = max((abs(value), index) for index, value in enumerate(normal) if value != 0)[1]
            drop_coordinates = lambda points: [tuple(point[axis] for axis in range(3) if axis != drop) for point in points]
            if not _overlap_2d(drop_coordinates(first['points']), drop_coordinates(second['points'])):
                continue
            def center(face):
                return tuple(sum(point[axis] for point in face['points']) / len(face['points']) for axis in range(3))
            separation = _sqrt_rational(gap_squared / norm_squared)
            wall = {'firstFaceIndex': first_index, 'secondFaceIndex': second_index,
                    'firstFaceCenter': center(first), 'secondFaceCenter': center(second),
                    'normalSquared': norm_squared, 'separationSquared': gap_squared,
                    'thresholdMm': threshold, 'separationExact': separation is not None,
                    'proof': 'opposite parallel convex faces with overlapping projections and exact gap comparison'}
            if separation is not None:
                wall['separationMm'] = separation
            walls.append(wall)
    return walls


def _plane(points):
    if len(points) < 3:
        return None
    origin = points[0]
    # The first two vertices may coincide or lie on a collinear subdivision.
    direction = next((sub(point, origin) for point in points[1:] if point != origin), None)
    if direction is None:
        return None
    normal = next((cross(direction, sub(point, origin)) for point in points[1:]
                   if any(cross(direction, sub(point, origin)))), None)
    if normal is None or any(dot(normal, sub(point, origin)) for point in points):
        return None
    scale = next(value for value in normal if value)
    normal = tuple(value / scale for value in normal)
    return normal, dot(normal, origin)


def _loop_area(points):
    plane = _plane(points)
    if plane is None or len(set(points)) != len(points):
        return None
    normal, _ = plane
    drop = max(range(3), key=lambda index: abs(normal[index]))
    flat = [tuple(point[index] for index in range(3) if index != drop) for point in points]
    segments = list(prism.pairs(flat))
    for i, (a, b) in enumerate(segments):
        incoming = sub(points[i], points[i - 1])
        outgoing = sub(points[(i + 1) % len(points)], points[i])
        if not any(cross(incoming, outgoing)) and dot(incoming, outgoing) <= 0:
            return None
        for j in range(i + 2, len(segments)):
            if i == 0 and j == len(segments) - 1:
                continue
            if prism.intersects(a, b, *segments[j]):
                return None
    vector = (Q(0), Q(0), Q(0))
    for a, b in zip(points, points[1:] + points[:1]):
        vector = add(vector, cross(a, b))
    squared = dot(vector, vector) / 4
    if not squared:
        return None
    numerator, denominator = isqrt(squared.numerator), isqrt(squared.denominator)
    if numerator**2 == squared.numerator and denominator**2 == squared.denominator:
        return Q(numerator, denominator)
    return {'sqrt': squared}


def _open_loops(topology):
    """Localize each boundary component so one branch cannot hide other loops."""
    points = {vertex['id']: vertex['point'] for vertex in topology['vertices']}
    edges = {edge['id']: edge for edge in topology['edges'] if len(edge['faceIds']) == 1}
    adjacency = {}
    for ident, edge in edges.items():
        for vertex_id in edge['vertexIds']:
            adjacency.setdefault(vertex_id, set()).add(ident)
    unused = set(edges)
    loops, components = [], []
    while unused:
        seed = min(unused)
        pending, component = [seed], set()
        while pending:
            ident = pending.pop()
            if ident in component:
                continue
            component.add(ident)
            for vertex_id in edges[ident]['vertexIds']:
                pending.extend(adjacency[vertex_id] - component)
        unused.difference_update(component)
        vertex_ids = sorted({v for ident in component for v in edges[ident]['vertexIds']})
        item = {'edgeIds': sorted(component), 'vertexIds': vertex_ids,
                'faceIds': sorted({f for ident in component for f in edges[ident]['faceIds']})}
        if len(component) == 1 and not vertex_ids:
            edge = edges[seed]; curve=edge['geometry']
            item['geometry']=curve
            if curve['type']=='circle':
                item.update(areaMm2={'piFactor':curve['radius']**2},areaStatus='exact_analytic_disk',
                            plane={'normal':curve['normal'],'origin':curve['center']})
            elif curve['type']=='torus_sector_cap_loop':
                item.update(areaMm2={'piFactor':curve['minorRadius']**2},areaStatus='exact_analytic_disk',
                            plane={'normal':cross(curve['axisDirection'],curve['majorRadial']),
                                   'origin':curve['center']})
            else:
                item['areaStatus']='analytic_loop_area_unavailable'
            loops.append(item)
            continue
        degrees = {v: len(adjacency[v] & component) for v in vertex_ids}
        branches = [v for v, degree in degrees.items() if degree > 2]
        endpoints = [v for v, degree in degrees.items() if degree == 1]
        if branches or endpoints or any(len(edges[e]['vertexIds']) != 2 for e in component):
            item.update(status='branched_boundary' if branches else 'open_chain',
                        branchVertexIds=branches, endpointVertexIds=endpoints)
            components.append(item)
            continue
        first, current = edges[seed]['vertexIds']
        ordered_points, ordered_edges = [points[first]], [seed]
        remaining = component - {seed}
        while current != first:
            ordered_points.append(points[current])
            candidates = adjacency[current] & remaining
            if len(candidates) != 1:
                break
            ident = min(candidates)
            remaining.remove(ident)
            ordered_edges.append(ident)
            a, b = edges[ident]['vertexIds']
            current = b if current == a else a
        if remaining or current != first:
            item.update(status='open_chain')
            components.append(item)
            continue
        area = _loop_area(ordered_points)
        item.update(edgeIds=ordered_edges, points=ordered_points, areaMm2=area,
                    areaStatus='exact_planar' if area is not None else 'nonplanar_degenerate_or_self_intersecting')
        plane = _plane(ordered_points)
        if plane is not None:
            item['plane'] = {'normal': plane[0], 'offset': plane[1]}
        loops.append(item)
    return {'status': 'partial' if components else 'ok', 'loops': loops, 'components': components}


def _structural(topology):
    """Check reciprocal incidence and disk/half-disk vertex links exactly."""
    groups = {kind: {entity['id']: entity for entity in topology[kind]}
              for kind in ('faces', 'edges', 'vertices')}
    faces, edges, vertices = (groups[kind] for kind in ('faces', 'edges', 'vertices'))
    issues = []
    for kind, entities in groups.items():
        for ident, count in Counter(entity['id'] for entity in topology[kind]).items():
            if count != 1:
                issues.append({'code': 'DUPLICATE_ENTITY_ID', 'entityId': ident})
        for ident, entity in entities.items():
            if entity['bodyId'] != topology['bodyId']:
                issues.append({'code': 'WRONG_BODY_OWNER', 'entityId': ident})
    for source, field, target, reverse in (
        (faces, 'edgeIds', edges, 'faceIds'), (edges, 'faceIds', faces, 'edgeIds'),
        (faces, 'vertexIds', vertices, 'faceIds'), (vertices, 'faceIds', faces, 'vertexIds'),
        (edges, 'vertexIds', vertices, 'edgeIds'), (vertices, 'edgeIds', edges, 'vertexIds'),
    ):
        for ident, entity in source.items():
            refs = entity[field]
            if len(refs) != len(set(refs)):
                issues.append({'code': 'REPEATED_INCIDENCE', 'entityId': ident, 'field': field})
            for ref in refs:
                if ref not in target or ident not in target[ref][reverse]:
                    issues.append({'code': 'INVALID_RECIPROCAL_INCIDENCE', 'entityId': ident,
                                   'field': field, 'referenceId': ref})
    if not faces:
        issues.append({'code': 'EMPTY_BOUNDARY'})
    for ident, face in faces.items():
        surface = face['geometry']
        kind = surface['type']
        if kind not in ('plane', 'cylinder', 'cone', 'hemisphere', 'sphere', 'ellipsoid', 'torus', 'torus_sector'):
            issues.append({'code': 'UNSUPPORTED_FACE_STRUCTURE', 'faceId': ident})
        elif kind in ('sphere', 'ellipsoid', 'torus'):
            if not surface.get('closed') or face['edgeIds'] or face['vertexIds']:
                issues.append({'code': 'INVALID_CLOSED_ANALYTIC_FACE', 'faceId': ident})
        elif not face['edgeIds']:
            issues.append({'code': 'MISSING_FACE_BOUNDARY', 'faceId': ident})
        loops=surface.get('boundaryLoops')
        if loops is not None:
            if not isinstance(loops,list) or not loops or any(_loop_area(loop) is None for loop in loops):
                issues.append({'code':'INVALID_PLANAR_FACE_BOUNDARY','faceId':ident})
            else:
                expected=Counter(tuple(sorted((tuple(a),tuple(b))))
                                 for loop in loops for a,b in zip(loop,loop[1:]+loop[:1]))
                actual=Counter()
                for edge_id in face['edgeIds']:
                    if edge_id in edges:
                        curve=edges[edge_id]['geometry']
                        if curve['type']=='line':
                            key=tuple(sorted((tuple(curve['start']),tuple(curve['end']))))
                            actual[key]+=1
                if actual!=expected or {tuple(point) for loop in loops for point in loop}!={tuple(vertices[v]['point']) for v in face['vertexIds'] if v in vertices}:
                    issues.append({'code':'INCONSISTENT_FACE_BOUNDARY','faceId':ident})
        polygon = surface.get('boundary')
        if polygon is not None:
            if _loop_area(polygon) is None:
                issues.append({'code': 'INVALID_PLANAR_FACE_BOUNDARY', 'faceId': ident})
            expected = Counter(tuple(sorted((tuple(a), tuple(b))))
                               for a, b in zip(polygon, polygon[1:] + polygon[:1]))
            actual = Counter()
            for edge_id in face['edgeIds']:
                if edge_id in edges:
                    curve = edges[edge_id]['geometry']
                    if curve['type'] == 'line':
                        actual[tuple(sorted((tuple(curve['start']), tuple(curve['end']))))] += 1
            if actual != expected or {tuple(point) for point in polygon} != {
                    tuple(vertices[v]['point']) for v in face['vertexIds'] if v in vertices}:
                issues.append({'code': 'INCONSISTENT_FACE_BOUNDARY', 'faceId': ident})
    for ident, edge in edges.items():
        curve = edge['geometry']
        vertex_ids = edge['vertexIds']
        if curve['type'] == 'line':
            if (len(vertex_ids) != 2 or len(set(vertex_ids)) != 2
                    or any(v not in vertices for v in vertex_ids)):
                issues.append({'code': 'INVALID_LINE_ENDPOINTS', 'edgeId': ident})
            elif {tuple(vertices[v]['point']) for v in vertex_ids} != {tuple(curve['start']), tuple(curve['end'])}:
                issues.append({'code': 'INCONSISTENT_LINE_GEOMETRY', 'edgeId': ident})
        elif curve['type']=='circular_arc':
            endpoints=(curve['start'],curve['end'])
            if len(vertex_ids)!=2 or len(set(vertex_ids))!=2 or any(ident not in vertices for ident in vertex_ids):
                issues.append({'code':'INVALID_ARC_ENDPOINTS','edgeId':ident})
            elif {tuple(vertices[vertex]['point']) for vertex in vertex_ids}!={tuple(point) for point in endpoints}:
                issues.append({'code':'INCONSISTENT_ARC_GEOMETRY','edgeId':ident})
            axis=curve['normal']; x=curve['xAxis']; y=curve['yAxis']
            cosine,sine=curve['sweepCos'],curve['sweepSin']
            direction=curve['sweepDirection']; radius=curve['radius']
            valid=(radius>0 and dot(axis,axis)==dot(x,x)==dot(y,y)==1 and
                   dot(x,y)==dot(axis,x)==dot(axis,y)==0 and cross(x,y)==tuple(axis) and
                   cosine*cosine+sine*sine==1 and (cosine,sine)!=(1,0) and direction in (-1,1))
            expected_start=add(curve['center'],tuple(radius*value for value in x))
            expected_end=add(curve['center'],tuple(radius*(cosine*x[i]+direction*sine*y[i]) for i in range(3)))
            if not valid or tuple(endpoints[0])!=expected_start or tuple(endpoints[1])!=expected_end:
                issues.append({'code':'INCONSISTENT_ARC_GEOMETRY','edgeId':ident})
        elif curve['type'] not in ('circle','torus_sector_cap_loop') or vertex_ids:
            issues.append({'code': 'UNSUPPORTED_EDGE_STRUCTURE', 'edgeId': ident})
        if len(edge['faceIds']) not in (1, 2):
            issues.append({'code': 'NON_MANIFOLD_EDGE', 'edgeId': ident})
        for face_id in edge['faceIds']:
            if face_id in faces and not set(edge['vertexIds']) <= set(faces[face_id]['vertexIds']):
                issues.append({'code': 'MISSING_FACE_VERTEX', 'edgeId': ident, 'faceId': face_id})
    # Stop before graph traversal when a reference is invalid.
    if issues:
        return issues
    for ident, vertex in vertices.items():
        incident_faces = set(vertex['faceIds'])
        incident_edges = [edges[e] for e in vertex['edgeIds']]
        if not incident_faces:
            issues.append({'code': 'ISOLATED_VERTEX', 'vertexId': ident})
            continue
        if not incident_edges:
            # A cone apex has a disk neighborhood wholly within its side face.
            face = faces[next(iter(incident_faces))]
            surface = face['geometry']
            apex = (surface.get('start') if surface.get('radius') == 0 else surface.get('end'))
            if len(incident_faces) != 1 or surface['type'] != 'cone' or vertex['point'] != apex:
                issues.append({'code': 'UNSUPPORTED_VERTEX_LINK', 'vertexId': ident})
            continue
        boundary_count = sum(len(edge['faceIds']) == 1 for edge in incident_edges)
        face_degrees = Counter(f for edge in incident_edges for f in edge['faceIds'])
        remaining = set(incident_faces)
        pending = [remaining.pop()]
        while pending:
            face_id = pending.pop()
            for edge in incident_edges:
                if face_id in edge['faceIds']:
                    neighbors = remaining.intersection(edge['faceIds'])
                    remaining.difference_update(neighbors)
                    pending.extend(neighbors)
        if remaining or boundary_count not in (0, 2) or any(face_degrees[f] != 2 for f in incident_faces):
            issues.append({'code': 'NON_MANIFOLD_VERTEX_LINK', 'vertexId': ident,
                           'boundaryEdgeCount': boundary_count})
    return issues


def _polygon_key(points):
    """Ignore winding, loop origin and redundant straight-edge subdivisions."""
    points = [tuple(point) for point in points]
    changed = True
    while changed and len(points) > 3:
        changed = False
        for i, point in enumerate(points):
            incoming, outgoing = sub(point, points[i - 1]), sub(points[(i + 1) % len(points)], point)
            if not any(cross(incoming, outgoing)) and dot(incoming, outgoing) > 0:
                points.pop(i)
                changed = True
                break
    variants = [tuple(loop[i:] + loop[:i]) for loop in (points, list(reversed(points)))
                for i in range(len(points))]
    return min(variants)


def _axis_key(axis):
    scale = next(value for value in axis if value)
    return tuple(value / scale for value in axis)


def _face_key(face):
    """Geometric keys for the complete untrimmed native analytic vocabulary."""
    surface = face['geometry']
    kind = surface['type']
    if kind == 'plane':
        if 'boundaryLoops' in surface:
            loops=surface['boundaryLoops']
            return ('planar_loops',_polygon_key(loops[0]),tuple(sorted(_polygon_key(loop) for loop in loops[1:])))
        if 'boundary' in surface:
            return ('polygon', _polygon_key(surface['boundary']))
        if 'outerRadius' in surface:
            return ('annulus', tuple(surface['origin']), _axis_key(surface['normal']),
                    surface['outerRadius'], surface['innerRadius'])
        if 'ellipseBoundary' in surface:
            boundary=surface['ellipseBoundary']
            if boundary.get('type')=='circle':
                return ('circle',tuple(boundary['center']),_axis_key(boundary['normal']),boundary['radius'])
            vectors=(boundary['u'],boundary['v'])
            gram=tuple(tuple(sum(vector[i]*vector[j] for vector in vectors) for j in range(3)) for i in range(3))
            return ('ellipse',tuple(surface['origin']),_axis_key(surface['normal']),gram)
    if kind in ('cylinder', 'cone'):
        ends = sorted(((tuple(surface['start']), surface['radius']),
                       (tuple(surface['end']), surface.get('endRadius', surface['radius']))))
        return ('axial', tuple(ends))
    if kind == 'hemisphere':
        return (kind, tuple(surface['center']), surface['radius'], tuple(surface['axis']))
    if kind == 'sphere':
        inverse_squared = Q(1) / surface['radius']**2
        matrix = tuple(tuple(inverse_squared if i == j else Q(0) for j in range(3)) for i in range(3))
        return ('ellipsoid', tuple(surface['center']), matrix)
    if kind == 'ellipsoid':
        axes = [surface['frame'][key] for key in ('xAxis', 'yAxis', 'normal')]
        matrix = tuple(tuple(sum(axes[k][i] * axes[k][j] / surface['radii'][k]**2
                                 for k in range(3)) for j in range(3)) for i in range(3))
        return (kind, tuple(surface['center']), matrix)
    if kind == 'torus':
        return (kind, tuple(surface['center']), _axis_key(surface['axisDirection']),
                surface['majorRadiusSquared'], surface['minorRadius'])
    if kind == 'torus_sector':
        return (kind,tuple(surface['center']),tuple(surface['axisDirection']),
                tuple(surface['startRadial']),tuple(surface['endRadial']),
                surface['majorRadiusSquared'],surface['minorRadius'])
    return None


def _duplicates(topology):
    groups, unsupported_faces = {}, []
    for face in topology['faces']:
        key = _face_key(face)
        if key is None:
            unsupported_faces.append(face['id'])
        else:
            groups.setdefault(key, []).append(face['id'])
    duplicates = [ids for ids in groups.values() if len(ids) > 1]
    return {'state': 'failed' if duplicates else 'unsupported' if unsupported_faces else 'passed',
            'duplicateFaceGroups': duplicates, 'unsupportedFaceIds': unsupported_faces,
            'proof': 'exact_native_face_geometry_equality',
            'scope': 'whole_face_coincidence_only; partial_overlap_requires_intersection_solver'}


def _orientation_issues(topology):
    uses = {}
    for face in topology['faces']:
        polygon = face['geometry'].get('boundary')
        if polygon is None:
            continue
        for a, b in zip(polygon, polygon[1:] + polygon[:1]):
            uses.setdefault(tuple(sorted((tuple(a), tuple(b)))), []).append((tuple(a), tuple(b)))
    return [{'code': 'INCONSISTENT_FACE_WINDING', 'points': list(pair)}
            for pair, directions in uses.items()
            if len(directions) == 2 and directions[0] != tuple(reversed(directions[1]))]


def _volume(shape, topology, issues, duplicates):
    if topology is None:
        return {'state': 'unsupported', 'message': 'Volume validation requires supported native solid topology.'}
    if any(part.get('type') == 'surface_shell' for part in shape['primitives']):
        return {'state': 'unsupported', 'message': 'Surface shells have no declared enclosed solid volume.'}
    boundary = [edge['id'] for edge in topology['edges'] if len(edge['faceIds']) != 2]
    failures = [issue for issue in issues if not issue['code'].startswith('UNSUPPORTED_')]
    if failures or boundary or duplicates['state'] == 'failed':
        return {'state': 'failed', 'message': 'Native boundary fails the closed oriented manifold prerequisites.',
                'issues': issues, 'boundaryEdgeIds': boundary,
                'duplicateFaceGroups': duplicates['duplicateFaceGroups']}
    if issues or duplicates['state'] == 'unsupported':
        return {'state': 'unsupported', 'issues': issues,
                'message': 'Native structural or face geometry checks are incomplete.'}
    if len(shape['primitives'])==1 and shape['primitives'][0].get('type')=='polygon_revolve':
        measured=geometry.measure(shape)['volumeMm3']
        import polygon_revolve
        primitive=shape['primitives'][0]
        positive=polygon_revolve._moment(primitive['profiles'],1,0)>0
        if not polygon_revolve._full(primitive):
            positive=positive and primitive['sweepCos']**2+primitive['sweepSin']**2==1 and (primitive['sweepCos'],primitive['sweepSin'])!=(1,0)
        return {'state':'passed' if positive else 'failed',
                'volumeMm3':measured,'volumeStatus':'positive_exact_symbolic' if positive else 'nonpositive',
                'proof':'exact_meridian_radial_area_integral_times_positive_sweep_angle',
                'scope':'polygon_meridian_construction_and_native_boundary_incidence'}
    if all(part.get('type')=='torus_sector' for part in shape['primitives']):
        volumes=[part['minorRadius']**2*Q(1) for part in shape['primitives']]
        if any(value<=0 or part['majorRadiusSquared']<=part['minorRadius']**2
               or part['sweepCos']==1 and part['sweepSin']==0
               for value,part in zip(volumes,shape['primitives'])):
            return {'state':'failed','message':'Partial torus violates strict ring and positive-sweep conditions.'}
        measured=geometry.measure(shape)['volumeMm3']
        return {'state':'passed','volumeMm3':measured,'volumeStatus':'positive_exact_symbolic',
                'proof':'analytic_ring_torus_sector_positive_jacobian_and_nonzero_sweep',
                'scope':'analytic_solid_construction; self_intersection_and_inter-primitive_overlap_unverified'}
    polygons = [face['geometry'].get('boundary') for face in topology['faces']]
    if polygons and all(polygon is not None for polygon in polygons):
        volume = sum((dot(polygon[0], cross(polygon[i], polygon[i + 1]))
                      for polygon in polygons for i in range(1, len(polygon) - 1)), Q(0)) / 6
        proof = 'exact_signed_native_boundary_integral'
    else:
        try:
            volume = geometry.measure(shape)['volumeMm3']
        except ModelError as error:
            return {'state': 'unsupported' if error.code == 'UNSUPPORTED_EXACT_OPERATION' else 'failed',
                    'code': error.code, 'message': str(error), 'details': error.details}
        except (KeyError, TypeError, ValueError, ArithmeticError) as error:
            return {'state': 'unsupported', 'message': 'Exact volume measurement is unavailable for this representation.',
                    'details': {'reason': str(error)}}
        proof = 'exact_native_primitive_measurement'
    if isinstance(volume, dict):
        coefficient=None
        if set(volume)=={'piFactor'} and isinstance(volume['piFactor'],(int,Q)):
            coefficient=volume['piFactor']
        elif (set(volume)=={'piPower','factor','sqrt'} and
              type(volume['piPower']) is int and
              isinstance(volume['factor'],(int,Q)) and
              isinstance(volume['sqrt'],(int,Q)) and volume['sqrt']>0):
            coefficient=volume['factor']
        if coefficient is not None:
            positive=coefficient>0
            return {'state':'passed' if positive else 'failed','volumeMm3':volume,
                    'volumeStatus':'positive_exact_symbolic' if positive else 'nonpositive',
                    'proof':'exact_native_volume_coefficient_times_positive_pi_and_radical',
                    'scope':'signed_volume_and_structural_prerequisites; inter-primitive_overlap_unverified'}
        return {'state': 'unsupported', 'volumeMm3': volume, 'volumeStatus': 'symbolic_unverified',
                'message': 'Exact symbolic expression retained; its sign and enclosed volume are unverified.'}
    if type(volume) is not int and not isinstance(volume, Q):
        return {'state': 'unsupported', 'volumeStatus': 'non_exact_measurement'}
    return {'state': 'passed' if volume > 0 else 'failed', 'volumeMm3': volume,
            'volumeStatus': 'positive_exact' if volume > 0 else 'nonpositive', 'proof': proof,
            'scope': 'signed_volume_and_structural_prerequisites; self_intersection_and_shell_nesting_unverified'}


def inspect(shape, body_id, checks=None):
    requested = ['watertight', 'manifold', 'volume'] if checks is None else checks
    allowed = {'watertight', 'manifold', 'volume', 'duplicateFaces', 'selfIntersection', 'thinWall', 'undercut'}
    if (not isinstance(requested, list) or not requested
            or any(not isinstance(check, str) or check not in allowed for check in requested)):
        raise ModelError('INVALID_QUERY', 'checks must select supported validation names.', expected=sorted(allowed))
    topology, topology_error = None, None
    try:
        topology = native_topology.describe(shape, body_id)
    except ModelError as error:
        topology_error = error
    issues = _structural(topology) if topology is not None else []
    duplicates = _duplicates(topology) if topology is not None else None
    orientation = _orientation_issues(topology) if topology is not None else []
    results = []
    for check in requested:
        result = {'check': check}
        if check in ('watertight', 'manifold', 'duplicateFaces', 'volume') and topology_error is not None:
            result.update(state='unsupported' if topology_error.code == 'UNSUPPORTED_EXACT_OPERATION' else 'failed',
                          code=topology_error.code, message=str(topology_error), details=topology_error.details)
        elif check == 'watertight':
            boundary = [edge['id'] for edge in topology['edges'] if len(edge['faceIds']) != 2]
            failures = [issue for issue in issues if not issue['code'].startswith('UNSUPPORTED_')]
            result.update(state='failed' if boundary or failures or orientation else 'unsupported' if issues else 'passed',
                          boundaryEdgeIds=boundary, issues=issues + orientation,
                          proof='exact_reciprocal_native_incidence_and_planar_winding',
                          scope='structural_closure; geometric_self_intersection_unverified')
            if boundary:
                result['boundaryLoops'] = _open_loops(topology)
        elif check == 'manifold':
            unsupported = [issue for issue in issues if issue['code'].startswith('UNSUPPORTED_')]
            failures = [issue for issue in issues if not issue['code'].startswith('UNSUPPORTED_')]
            result.update(state='failed' if failures else 'unsupported' if unsupported else 'passed',
                          issues=issues, proof='exact_reciprocal_incidence_and_vertex_links',
                          scope='native_two_manifold_with_boundary; geometric_self_intersection_unverified')
        elif check == 'duplicateFaces':
            result.update(duplicates)
        elif check == 'volume':
            result.update(_volume(shape, topology, issues + orientation, duplicates))
        else:
            result.update(state='unsupported', message='This check requires a general geometric intersection or directional analysis solver.')
        results.append(result)
    status = ('failed' if any(result['state'] == 'failed' for result in results)
              else 'unverified' if any(result['state'] == 'unsupported' for result in results) else 'passed')
    return {'bodyId': body_id, 'status': status, 'checks': results, 'scope': 'requested_checks_only',
            'counts': None if topology is None else {key: len(topology[key]) for key in ('faces', 'edges', 'vertices')}}


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _strings(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _strings(child)


def _fingerprint(shape):
    canonical = json.dumps(json_exact(shape), sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(canonical).hexdigest()


def model_consistency(doc, built, minWallMm=None):
    """Scan all active geometry for P2 model-consistency findings.

    Detects duplicate bodies (identical exact shape), zero-volume solids,
    unfilled or open shells, surface patches that no other feature references
    (dangling-sheet candidates), exact self-intersection for planar convex cell
    unions (overlapping cell interiors are reported with cell indices), and, when
    an exact ``minWallMm`` threshold is supplied, thin walls between opposite
    parallel convex faces of planar solids (box/polyhedron/prism cells).
    Undercuts need a general visibility analysis and stay explicitly unsupported.
    The scan never uses display tessellation for a decision.
    """
    active = built['active']
    groups = {}
    zero_volume = []
    unverified_volume = []
    open_shells = []
    surfaces = []
    shells = []
    for ident, shape in active.items():
        groups.setdefault(_fingerprint(shape), []).append(ident)
        kinds = {part['type'] for part in shape['primitives']}
        if kinds == {'surface_shell'}:
            shells.append(ident)
            closed = all(part.get('closed', False) for part in shape['primitives'])
            open_edges = sum(len(part.get('openEdges', [])) for part in shape['primitives'])
            if not closed or open_edges:
                open_shells.append({'bodyId': ident, 'closed': closed, 'openEdgeCount': open_edges})
        elif kinds == {'exact_surface'}:
            surfaces.append(ident)
        else:
            try:
                measured = geometry.measure(shape)
            except ModelError as error:
                if error.code != 'UNSUPPORTED_EXACT_OPERATION':
                    raise
                unverified_volume.append({'bodyId': ident, 'code': error.code, 'message': str(error)})
                continue
            volume = measured.get('volumeMm3')
            if volume == 0:
                zero_volume.append({'bodyId': ident, 'volumeMm3': volume})
    duplicates = [{'bodyIds': ids, 'sha256': digest}
                  for digest, ids in groups.items() if len(ids) > 1]
    thin_walls = []
    thin_unverified = []
    thin_threshold = None
    if minWallMm is not None:
        thin_threshold = number(minWallMm, {})
        if thin_threshold <= 0:
            raise ModelError('INVALID_PARAMETER', 'minWallMm must be positive.', path='minWallMm')
        for ident, shape in active.items():
            kinds = {part['type'] for part in shape['primitives']}
            if kinds & {'surface_shell', 'exact_surface'} or any(
                    part['type'] not in ('box', 'polyhedron', 'prism') for part in shape['primitives']):
                thin_unverified.append(ident)
                continue
            walls = _thin_walls(shape, thin_threshold)
            if walls is None:
                thin_unverified.append(ident)
                continue
            thin_walls.extend({'bodyId': ident, **wall} for wall in walls)
    referenced = set()
    for feature in doc['features']:
        referenced.update(_strings(feature.get('spec', {})))
    dangling = [ident for ident in surfaces if ident not in referenced]
    self_intersections = []
    self_unverified = []
    for ident, shape in active.items():
        kinds = {part['type'] for part in shape['primitives']}
        if kinds & {'surface_shell', 'exact_surface'} or any(
                part['type'] not in ('box', 'polyhedron', 'prism') for part in shape['primitives']):
            self_unverified.append(ident)
            continue
        try:
            overlaps = _self_intersection_cells(shape)
        except ModelError:
            self_unverified.append(ident)
            continue
        if overlaps is None:
            self_unverified.append(ident)
            continue
        self_intersections.extend({'bodyId': ident, **overlap} for overlap in overlaps)
    checks = {
        'duplicateBodies': {'state': 'failed' if duplicates else 'passed', 'groups': duplicates,
                            'proof': 'identical canonical exact shape fingerprint'},
        'zeroVolume': {'state': 'failed' if zero_volume else 'unverified' if unverified_volume else 'passed',
                       'bodies': zero_volume, 'unverified': unverified_volume},
        'openShells': {'state': 'failed' if open_shells else 'passed', 'shells': open_shells},
        'danglingSheets': {'state': 'candidates' if dangling else 'passed',
                           'surfaceIds': dangling, 'referencedSurfaceCount': len(surfaces) - len(dangling)},
        'thinWall': ({'state': 'failed', 'walls': thin_walls, 'thresholdMm': thin_threshold,
                      'unverifiedBodies': thin_unverified}
                     if thin_walls else
                     {'state': 'unverified', 'walls': [], 'thresholdMm': thin_threshold,
                      'unverifiedBodies': thin_unverified,
                      'message': 'Thin-wall analysis currently covers convex-faced planar solids; other bodies are unverified.'}
                     if thin_unverified else
                     {'state': 'unsupported',
                      'message': 'Pass an exact positive minWallMm to enable thin-wall analysis on planar solids.'}
                     if minWallMm is None else
                     {'state': 'passed', 'walls': [], 'thresholdMm': thin_threshold}),
        'selfIntersection': ({'state': 'failed', 'overlaps': self_intersections,
                              'unverifiedBodies': self_unverified}
                             if self_intersections else
                             {'state': 'unverified', 'overlaps': [], 'unverifiedBodies': self_unverified,
                              'message': 'Self-intersection analysis currently covers convex cell unions of planar solids; other bodies are unverified.'}
                             if self_unverified else
                             {'state': 'passed', 'overlaps': []}),
        'undercut': {'state': 'unsupported', 'message': 'Undercut detection requires directional visibility analysis.'},
    }
    status = ('failed' if any(check['state'] == 'failed' for check in checks.values())
              else 'unverified' if any(check['state'] in ('unsupported', 'unverified') for check in checks.values())
              else 'passed')
    return {'status': status, 'checks': checks, 'unit': 'mm',
            'solidCount': len(active) - len(surfaces) - len(shells),
            'surfaceCount': len(surfaces), 'shellCount': len(shells),
            'scope': 'active_geometry_only'}
