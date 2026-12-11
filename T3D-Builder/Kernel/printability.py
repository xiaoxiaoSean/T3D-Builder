"""Approximate FDM floating-cantilever / unsupported-overhang analysis.

The analysis follows the layer-by-layer idea used by Orca-family FDM slicers:
the model is sliced into horizontal layers at ``layerHeightMm``, each layer is
rasterized on a regular XY grid at ``gridMm``, and every layer cell that is not
within ``layerHeightMm * tan(overhangAngleDeg)`` of the previous layer's
material is reported as an unsupported overhang/floating cantilever.  Regions
are grouped into connected clusters and reported with exact millimetre bounding
boxes, a layer range, an estimated area and an estimated volume so the caller can
locate them.

This is a printability heuristic, not an exact geometric predicate: it is based
on the documented display tessellation and a fixed layer/grid sampling, and it
never changes modelling data.  Deterministic limits keep the cost bounded.  The
report always states its method and resolution; callers must not present the
result as a proof about the exact analytic geometry.
"""
import math

from sketch import ModelError

DEFAULTS = {
    'layerHeightMm': 0.2,
    'gridMm': 0.5,
    'overhangAngleDeg': 45.0,
    'minAreaMm2': 0.5,
    'maxIssues': 20,
    'deviationMm': 0.1,
}

LIMITS = {
    'maxTriangles': 200000,
    'maxLayers': 4000,
    'maxCells': 4000000,
    'maxAxesItems': 20000000,
}


def _positive(value, name, default):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ModelError('INVALID_PARAMETER', f'{name} must be a finite number.', path=name) from None
    if not math.isfinite(number) or number <= 0:
        raise ModelError('INVALID_PARAMETER', f'{name} must be positive and finite.', path=name)
    return number


def _options(raw):
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ModelError('INVALID_PARAMETER', 'options must be an object.', path='options')
    unknown = sorted(set(raw) - set(DEFAULTS))
    if unknown:
        raise ModelError('INVALID_PARAMETER', 'Unknown printability option.', path='options',
                         unknownOptions=unknown, allowedOptions=sorted(DEFAULTS))
    layer = _positive(raw.get('layerHeightMm', DEFAULTS['layerHeightMm']), 'layerHeightMm', 0.2)
    grid = _positive(raw.get('gridMm', DEFAULTS['gridMm']), 'gridMm', 0.5)
    angle = _positive(raw.get('overhangAngleDeg', DEFAULTS['overhangAngleDeg']), 'overhangAngleDeg', 45.0)
    minimum = _positive(raw.get('minAreaMm2', DEFAULTS['minAreaMm2']), 'minAreaMm2', 0.5)
    deviation = _positive(raw.get('deviationMm', DEFAULTS['deviationMm']), 'deviationMm', 0.1)
    max_issues = raw.get('maxIssues', DEFAULTS['maxIssues'])
    if type(max_issues) is not int or not 1 <= max_issues <= 200:
        raise ModelError('INVALID_PARAMETER', 'maxIssues must be an integer between 1 and 200.', path='maxIssues')
    if not 0.02 <= layer <= 5.0:
        raise ModelError('INVALID_PARAMETER', 'layerHeightMm must be between 0.02 and 5 mm.', path='layerHeightMm')
    if not 0.05 <= grid <= 10.0:
        raise ModelError('INVALID_PARAMETER', 'gridMm must be between 0.05 and 10 mm.', path='gridMm')
    if not 5.0 <= angle <= 85.0:
        raise ModelError('INVALID_PARAMETER', 'overhangAngleDeg must be between 5 and 85 degrees.', path='overhangAngleDeg')
    return {'layerHeightMm': layer, 'gridMm': grid, 'overhangAngleDeg': angle,
            'minAreaMm2': minimum, 'maxIssues': max_issues, 'deviationMm': deviation}


def _triangles(entry):
    shape, frame, ident = entry
    if shape.get('sourceKind') == 'mesh':
        vertices = [tuple(point) for point in shape['vertices']]
        faces = [tuple(face) for face in shape['faces']]
    else:
        import presentation
        rendered = presentation.mesh(shape, DEV_DEVIATION)
        vertices = [tuple(point) for point in rendered['vertices']]
        faces = [tuple(rendered['triangles'][i:i + 3]) for i in range(0, len(rendered['triangles']), 3)]
    if frame is not None:
        from assembly import point as place
        vertices = [place(frame, point) for point in vertices]
    return vertices, faces, ident


DEV_DEVIATION = 0.1


def _slice_segments(vertices, triangles, owners, z):
    segments = []
    for index, face in enumerate(triangles):
        points = [vertices[i] for i in face]
        crossing = []
        for edge in range(3):
            a = points[edge]
            b = points[(edge + 1) % 3]
            da = a[2] - z
            db = b[2] - z
            if da == 0 and db == 0:
                continue
            if da == 0:
                crossing.append((a[0], a[1]))
            elif db == 0:
                crossing.append((b[0], b[1]))
            elif (da > 0) != (db > 0):
                t = da / (da - db)
                crossing.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
        if len(crossing) < 2:
            continue
        unique = []
        for point in crossing:
            if all(abs(point[0] - other[0]) > 1e-12 or abs(point[1] - other[1]) > 1e-12 for other in unique):
                unique.append(point)
        if len(unique) < 2:
            continue
        first, second = unique[0], unique[1]
        segments.append((first, second, owners[index]))
    return segments


def _layer_occupancy(segments, xmin, ymin, grid, nx, ny):
    rows = [[] for _ in range(ny)]
    for first, second, owner in segments:
        y0, y1 = first[1], second[1]
        if y0 == y1:
            continue
        low, high = (y0, y1) if y0 < y1 else (y1, y0)
        j_start = max(0, int(math.ceil((low - ymin) / grid - 0.5)))
        j_end = min(ny - 1, int(math.floor((high - ymin) / grid - 0.5)))
        for j in range(j_start, j_end + 1):
            y = ymin + (j + 0.5) * grid
            t = (y - y0) / (y1 - y0)
            x = first[0] + t * (second[0] - first[0])
            rows[j].append((x, owner))
    occupied = {}
    for j, values in enumerate(rows):
        if len(values) < 2:
            continue
        values.sort()
        for index in range(0, len(values) - 1, 2):
            x_low = values[index][0]
            x_high = values[index + 1][0]
            if x_high - x_low <= 1e-12:
                continue
            i_start = max(0, int(math.ceil((x_low - xmin) / grid - 0.5)))
            i_end = min(nx - 1, int(math.floor((x_high - xmin) / grid - 0.5)))
            for i in range(i_start, i_end + 1):
                occupied[(i, j)] = values[index][1]
    return occupied


def _dilate(cells, radius):
    if radius <= 0:
        return set(cells)
    dilated = set()
    for i, j in cells:
        for di in range(-radius, radius + 1):
            for dj in range(-radius, radius + 1):
                dilated.add((i + di, j + dj))
    return dilated


def _components(cells):
    remaining = set(cells)
    components = []
    while remaining:
        seed = remaining.pop()
        group = [seed]
        stack = [seed]
        while stack:
            i, j = stack.pop()
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    if di == 0 and dj == 0:
                        continue
                    neighbor = (i + di, j + dj)
                    if neighbor in remaining:
                        remaining.remove(neighbor)
                        group.append(neighbor)
                        stack.append(neighbor)
        components.append(group)
    return components


def _triangle_count(shapes):
    return sum(len(face) for _, _, face in shapes)


def _collect(entries, options):
    vertices, triangles, owners, raw = [], [], [], []
    for entry in entries:
        vs, fs, ident = _triangles(entry)
        if not fs:
            continue
        offset = len(vertices)
        vertices.extend(vs)
        for face in fs:
            triangles.append(tuple(offset + index for index in face))
            owners.append(ident)
        raw.append((ident, len(vs), len(fs)))
    return vertices, triangles, owners, raw


def check(entries, options=None):
    """Run the layer-based floating-cantilever analysis.

    ``entries`` is a list of ``(shape, frame_or_None, body_id)`` tuples.  The
    returned report is deterministic for the given resolution and reports
    ``status='passed'``, ``status='failed'`` with located issues, or
    ``status='unsupported'`` when a documented budget is exceeded.
    """
    settings = _options(options)
    vertices, triangles, owners, bodies = _collect(entries, settings)
    if not triangles:
        return {'status': 'passed', 'issues': [], 'summary': {'issueCount': 0, 'estimatedAreaMm2': 0.0,
                'totalVolumeMm3': 0.0, 'triangles': 0, 'layers': 0, 'bodies': [ident for ident, _, _ in bodies]},
                'method': 'layer-grid', 'approximate': True,
                'resolution': {'layerHeightMm': settings['layerHeightMm'], 'gridMm': settings['gridMm'],
                               'overhangAngleDeg': settings['overhangAngleDeg']},
                'note': 'Display-tessellation layer/grid analysis; not an exact geometric proof.'}
    if len(triangles) > LIMITS['maxTriangles']:
        return {'status': 'unsupported', 'issues': [], 'reason': 'triangle budget exceeded',
                'budget': {'triangles': len(triangles), 'maxTriangles': LIMITS['maxTriangles']},
                'method': 'layer-grid', 'approximate': True}
    xs = [point[0] for point in vertices]
    ys = [point[1] for point in vertices]
    zs = [point[2] for point in vertices]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    zmin, zmax = min(zs), max(zs)
    height = zmax - zmin
    layer_height = settings['layerHeightMm']
    grid = settings['gridMm']
    nx = max(1, int(math.ceil((xmax - xmin) / grid)))
    ny = max(1, int(math.ceil((ymax - ymin) / grid)))
    layers = max(1, int(math.ceil(height / layer_height)))
    if layers > LIMITS['maxLayers'] or nx * ny > LIMITS['maxCells']:
        return {'status': 'unsupported', 'issues': [], 'reason': 'layer/grid budget exceeded',
                'budget': {'layers': layers, 'maxLayers': LIMITS['maxLayers'],
                           'cells': nx * ny, 'maxCells': LIMITS['maxCells']},
                'method': 'layer-grid', 'approximate': True}
    support_radius = int(math.ceil((layer_height * math.tan(math.radians(settings['overhangAngleDeg']))) / grid))
    occupancies = []
    for layer in range(layers):
        z = zmin + (layer + 0.5) * layer_height
        segments = _slice_segments(vertices, triangles, owners, z)
        occupancies.append(_layer_occupancy(segments, xmin, ymin, grid, nx, ny))
    issues = []
    active = []
    for layer in range(1, layers):
        current = occupancies[layer]
        if not current:
            active = []
            continue
        supported = _dilate(occupancies[layer - 1], support_radius)
        unsupported = {cell: owner for cell, owner in current.items() if cell not in supported}
        if not unsupported:
            active = []
            continue
        next_active = []
        for component in _components(set(unsupported)):
            area = len(component) * grid * grid
            if area < settings['minAreaMm2']:
                continue
            is_, js = [cell[0] for cell in component], [cell[1] for cell in component]
            i0, i1, j0, j1 = min(is_), max(is_), min(js), max(js)
            centroid_x = xmin + (sum(is_) / len(component) + 0.5) * grid
            centroid_y = ymin + (sum(js) / len(component) + 0.5) * grid
            layer_z0 = zmin + layer * layer_height
            layer_z1 = min(zmax, zmin + (layer + 1) * layer_height)
            contributing = sorted({unsupported[cell] for cell in component if cell in unsupported})
            merged = None
            for entry in active:
                if entry['owners'] == contributing and _grid_overlap(entry, i0, j0, i1, j1):
                    merged = entry
                    break
            if merged is None:
                issue = {'type': 'floatingCantilever', 'bodyIds': contributing,
                         'firstLayer': layer, 'lastLayer': layer,
                         'layerRangeMm': [layer_z0, layer_z1],
                         'bboxMm': {'min': [xmin + i0 * grid, ymin + j0 * grid, layer_z0],
                                    'max': [xmin + (i1 + 1) * grid, ymin + (j1 + 1) * grid, layer_z1]},
                         'centroidMm': [centroid_x, centroid_y, (layer_z0 + layer_z1) / 2],
                         'estimatedAreaMm2': area, 'estimatedVolumeMm3': area * layer_height,
                         'cellCount': len(component)}
                issues.append(issue)
                next_active.append({'issue': issue, 'owners': contributing,
                                    'i0': i0, 'j0': j0, 'i1': i1, 'j1': j1})
            else:
                issue = merged['issue']
                issue['lastLayer'] = layer
                issue['layerRangeMm'][1] = layer_z1
                issue['bboxMm']['max'][2] = layer_z1
                issue['estimatedAreaMm2'] += area
                issue['estimatedVolumeMm3'] += area * layer_height
                issue['centroidMm'][2] = (issue['layerRangeMm'][0] + layer_z1) / 2
                issue['cellCount'] += len(component)
                merged.update({'i0': min(merged['i0'], i0), 'j0': min(merged['j0'], j0),
                               'i1': max(merged['i1'], i1), 'j1': max(merged['j1'], j1)})
                next_active.append(merged)
        active = next_active
    if len(issues) > settings['maxIssues']:
        issues = issues[:settings['maxIssues']]
    issues.sort(key=lambda issue: (-issue['estimatedAreaMm2'], issue['layerRangeMm'][0]))
    total_area = sum(issue['estimatedAreaMm2'] for issue in issues)
    return {'status': 'failed' if issues else 'passed', 'issues': issues,
            'summary': {'issueCount': len(issues), 'estimatedAreaMm2': total_area,
                        'totalVolumeMm3': sum(issue['estimatedVolumeMm3'] for issue in issues),
                        'triangles': len(triangles), 'layers': layers,
                        'bodies': sorted({ident for ident, _, _ in bodies})},
            'method': 'layer-grid', 'approximate': True,
            'resolution': {'layerHeightMm': layer_height, 'gridMm': grid,
                           'overhangAngleDeg': settings['overhangAngleDeg'],
                           'supportRadiusMm': support_radius * grid},
            'note': 'Display-tessellation layer/grid analysis; not an exact geometric proof. '
                    'Locations are deterministic grid-cell clusters in model millimetres.'}


def _grid_overlap(entry, i0, j0, i1, j1):
    return not (i1 + 1 < entry['i0'] or entry['i1'] + 1 < i0
                or j1 + 1 < entry['j0'] or entry['j1'] + 1 < j0)
