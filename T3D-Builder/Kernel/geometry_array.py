"""Expand a geometry array into one atomic batch of associated feature edits."""
from math import isqrt

from sketch import ModelError, Q, number, v, add, sub, mul, dot, cross, unit_direction, _perpendicular_unit


def _exact_sqrt(value):
    """Exact rational square root, or None when the value is irrational."""
    numerator, denominator = isqrt(value.numerator), isqrt(value.denominator)
    if numerator * numerator == value.numerator and denominator * denominator == value.denominator:
        return Q(numerator, denominator)
    return None


def _segment_path(points):
    """Cumulative exact arc lengths and unit tangents of a polyline path."""
    lengths, tangents = [], []
    total = Q(0)
    for start, end in zip(points, points[1:]):
        direction = sub(end, start)
        squared = dot(direction, direction)
        if squared == 0:
            raise ModelError('INVALID_PATH', 'Polyline array path points must not repeat consecutively.', path='pathPoints')
        length = _exact_sqrt(squared)
        if length is None:
            raise ModelError('UNSUPPORTED_EXACT_OPERATION',
                             'Exact arc-length placement along a polyline requires every segment length to be rational; '
                             'split irrational segments into rational-length sub-segments or use along_curve.', path='pathPoints')
        total += length
        lengths.append(total)
        tangents.append(tuple(value / length for value in direction))
    return lengths, tangents, total


def _position(points, lengths, tangents, distance):
    previous = Q(0)
    for index, end_length in enumerate(lengths):
        if distance < end_length or index == len(lengths) - 1:
            fraction = (distance - previous) / (end_length - previous) if end_length != previous else Q(0)
            start, end = points[index], points[index + 1]
            return add(start, mul(sub(end, start), fraction)), tangents[index]
        previous = end_length
    raise ModelError('INVALID_PATH', 'Requested array distance lies outside the polyline.', path='pathPoints')


def _basis(axis):
    hint = (Q(0), Q(1), Q(0)) if axis == (Q(1), Q(0), Q(0)) else (Q(1), Q(0), Q(0))
    first = _perpendicular_unit(axis, hint)
    return (axis, first, cross(axis, first))


def _rotation(source_axis, target_axis):
    """Exact rational rotation mapping one unit axis onto another."""
    source, target = _basis(source_axis), _basis(target_axis)
    return [[sum(target[column][row] * source[column][line] for column in range(3)) for line in range(3)]
            for row in range(3)]


def _apply(matrix, vector):
    return tuple(dot(row, vector) for row in matrix)


def _polyline_transforms(spec, built, count):
    raw_points = spec.get('pathPoints')
    if not isinstance(raw_points, list) or not 2 <= len(raw_points) <= 128:
        raise ModelError('INVALID_PATH', 'along_polyline requires pathPoints with 2..128 exact world points.', path='pathPoints')
    points = [v(point, 3, built['parameters']) for point in raw_points]
    lengths, tangents, total = _segment_path(points)
    start = number(spec.get('startOffsetMm', 0), built['parameters'])
    if start < 0 or start > total:
        raise ModelError('INVALID_PARAMETER', 'startOffsetMm must lie between 0 and the path length.', path='startOffsetMm',
                         pathLengthMm=str(total))
    if 'spacingMm' in spec:
        spacing = number(spec['spacingMm'], built['parameters'])
        if spacing <= 0:
            raise ModelError('INVALID_PARAMETER', 'spacingMm must be positive.', path='spacingMm')
        last = start + (count - 1) * spacing
        if last > total:
            maximum = int((total - start) / spacing) + 1
            raise ModelError('INVALID_PARAMETER', 'spacingMm and count exceed the path length.', path='spacingMm',
                             pathLengthMm=str(total), maxCount=maximum)
    else:
        spacing = (total - start) / (count - 1)
        if spacing <= 0:
            raise ModelError('INVALID_PARAMETER', 'count cannot fit the selected startOffsetMm and path length.', path='count')
    orientation = spec.get('orientation', 'translate')
    if orientation not in ('translate', 'tangent'):
        raise ModelError('INVALID_PATTERN', 'orientation must be translate or tangent.', path='orientation')
    anchor = v(spec.get('anchor', [0, 0, 0]), 3, built['parameters'])
    source_axis = unit_direction(spec.get('alignAxis', [1, 0, 0]), built['parameters'], path='alignAxis')
    transforms = []
    for index in range(1, count):
        target, tangent = _position(points, lengths, tangents, start + index * spacing)
        if orientation == 'tangent':
            matrix = _rotation(source_axis, tangent)
            translation = sub(target, _apply(matrix, anchor))
        else:
            matrix = None
            translation = sub(target, anchor)
        entry = {'translation': [str(component) for component in translation]}
        if matrix is not None:
            entry['matrix'] = [[str(component) for component in row] for row in matrix]
        transforms.append(entry)
    return transforms


def _curve_transforms(spec, built, count):
    """Parameter-spaced curve placements, optionally aligned to exact curve tangents."""
    import spatial_curve
    curve_id = spec.get('curveId')
    curve = built['nodes'].get(curve_id, {}).get('curve')
    if curve is None:
        raise ModelError('INVALID_REFERENCE', 'curveId must select a spatial curve.', path='curveId')
    orientation = spec.get('orientation', 'fixed')
    if orientation not in ('fixed', 'tangent'):
        raise ModelError('INVALID_PATTERN', 'orientation must be fixed or tangent.', path='orientation')
    start = number(spec.get('startParameter', 0), built['parameters'])
    end = number(spec.get('endParameter', 1), built['parameters'])
    anchor = v(spec.get('anchor', [0, 0, 0]), 3, built['parameters'])
    if orientation == 'fixed':
        return [{'curvePlacement': {'curveId': curve_id,
                 'parameter': f'({start})+({index})*(({end})-({start}))/({int(count)-1})',
                 'anchor': spec.get('anchor', [0, 0, 0])}}
                for index in range(1, count)]
    source_axis = unit_direction(spec.get('alignAxis', [1, 0, 0]), built['parameters'], path='alignAxis')
    transforms = []
    for index in range(1, count):
        parameter = start + Q(index, count - 1) * (end - start)
        sample = spatial_curve.evaluate(curve, parameter)
        tangent = sample['tangent']
        if tangent == (Q(0), Q(0), Q(0)):
            raise ModelError('INVALID_PATH', 'Curve tangent is zero at the requested array parameter.',
                             parameter=str(parameter), path='curveId')
        matrix = _rotation(source_axis, unit_direction(tangent, built['parameters'], path='curveId'))
        translation = sub(anchor, _apply(matrix, anchor))
        transforms.append({'matrix': [[str(component) for component in row] for row in matrix],
                           'translation': [str(component) for component in translation],
                           'curvePlacement': {'curveId': curve_id,
                                              'parameter': f'({start})+({index})*(({end})-({start}))/({int(count)-1})',
                                              'anchor': spec.get('anchor', [0, 0, 0])}})
    return transforms


def expand(spec, built, features):
    if not isinstance(spec, dict):
        raise ModelError('INVALID_PATTERN', 'spec must be an object.', path='spec')
    source_id = spec.get('sourceId')
    source = built['nodes'].get(source_id, {})
    if 'shape' not in source and 'curve' not in source:
        raise ModelError('INVALID_REFERENCE', 'Select native geometry or a spatial curve.', path='sourceId')
    prefix = spec.get('idPrefix')
    if not isinstance(prefix, str) or not prefix or len(prefix) > 100:
        raise ModelError('INVALID_PATTERN', 'Choose a nonempty idPrefix of at most 100 characters.', path='idPrefix')
    mode = spec.get('mode', 'copies')
    if mode not in ('copies', 'union'):
        raise ModelError('INVALID_PATTERN', 'mode must be copies or union.', path='mode')
    if mode == 'union' and ('curve' in source or any(part['type'] in ('exact_surface', 'surface_shell') for part in source['shape']['primitives'])):
        raise ModelError('INVALID_PATTERN', 'Union mode requires solid source geometry.', path='mode')
    kind = spec.get('kind', 'linear')
    if kind not in ('linear', 'circular', 'along_curve', 'along_polyline'):
        raise ModelError('INVALID_PATTERN', 'kind must be linear, circular, along_curve or along_polyline.', path='kind')
    transforms = spec.get('transforms')
    if transforms is None:
        count = number(spec.get('count', 2), built['parameters'])
        if count.denominator != 1 or not 2 <= count <= 64:
            raise ModelError('INVALID_PATTERN', 'count must be an integer from 2 to 64 including the source.', path='count')
        if kind == 'along_polyline':
            transforms = _polyline_transforms(spec, built, int(count))
        elif kind == 'circular':
            rotation = spec.get('rotation')
            if not isinstance(rotation, dict):
                raise ModelError('INVALID_PATTERN', 'Circular arrays require rotation.', path='rotation')
            transforms = [{'rotation': rotation} for _ in range(1, int(count))]
        elif kind == 'along_curve':
            transforms = _curve_transforms(spec, built, int(count))
        else:
            step = spec.get('step')
            if not isinstance(step, list) or len(step) != 3:
                raise ModelError('INVALID_PATTERN', 'step must contain three exact coordinate expressions.', path='step')
            values = [number(value, built['parameters']) for value in step]
            if not any(values):
                raise ModelError('INVALID_PATTERN', 'step must be nonzero.', path='step')
            # Preserve symbolic step dependencies in every associated transform.
            transforms = [{'translation': [f'{index}*({value})' for value in step]}
                          for index in range(1, int(count))]
    if not isinstance(transforms, list) or not 1 <= len(transforms) <= 63:
        raise ModelError('INVALID_PATTERN', 'transforms must contain 1..63 transform objects.', path='transforms')
    operations = []
    unions = []
    previous = source_id
    for index, transform in enumerate(transforms, 1):
        if not isinstance(transform, dict) or set(transform) - {'matrix', 'scale', 'translation', 'rotation', 'curvePlacement'}:
            raise ModelError('INVALID_PATTERN', 'Each transform accepts matrix, scale, translation and rotation.', path=f'transforms[{index-1}]')
        ident = f'{prefix}-{index}'
        operations.append({'operation': 'add', 'args': {'id': ident, 'type': 'transform_geometry',
                           'name': ident, 'spec': {**transform, 'sourceId': f'{prefix}-{index-1}' if kind == 'circular' and index > 1 else source_id}}})
        if mode == 'union':
            combined = f'{prefix}-union-{index}'
            unions.append({'operation': 'add', 'args': {'id': combined, 'type': 'boolean',
                               'name': combined, 'spec': {'targetId': previous, 'toolId': ident, 'operation': 'union'}}})
            previous = combined
    result = operations + unions
    existing = {feature['id']: feature for feature in features}
    for operation in result:
        feature = operation['args']
        prior = existing.get(feature['id'])
        if prior is not None and any(prior.get(key) != value for key, value in feature.items()):
            raise ModelError('DUPLICATE_ID', 'A generated ID has different existing feature inputs. Choose another idPrefix.', featureId=feature['id'])
    return result
