"""Expand a geometry array into one atomic batch of associated feature edits."""
from sketch import ModelError, number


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
    if kind not in ('linear', 'circular', 'along_curve'):
        raise ModelError('INVALID_PATTERN', 'kind must be linear, circular or along_curve.', path='kind')
    transforms = spec.get('transforms')
    if transforms is None:
        count = number(spec.get('count', 2), built['parameters'])
        if count.denominator != 1 or not 2 <= count <= 64:
            raise ModelError('INVALID_PATTERN', 'count must be an integer from 2 to 64 including the source.', path='count')
        if kind == 'circular':
            rotation = spec.get('rotation')
            if not isinstance(rotation, dict):
                raise ModelError('INVALID_PATTERN', 'Circular arrays require rotation.', path='rotation')
            transforms = [{'rotation': rotation} for _ in range(1, int(count))]
        elif kind == 'along_curve':
            curve_id = spec.get('curveId')
            if 'curve' not in built['nodes'].get(curve_id, {}):
                raise ModelError('INVALID_REFERENCE', 'curveId must select a spatial curve.', path='curveId')
            start = spec.get('startParameter', 0)
            end = spec.get('endParameter', 1)
            transforms = [{'curvePlacement': {'curveId': curve_id,
                           'parameter': f'({start})+({index})*(({end})-({start}))/({int(count)-1})',
                           'anchor': spec.get('anchor', [0, 0, 0])}}
                          for index in range(1, int(count))]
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
