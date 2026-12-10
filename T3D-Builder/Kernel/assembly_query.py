"""Exact assembly distance and overlap for supported families."""
from sketch import ModelError, unsupported, Q


def placed_planar_shape(occ, active):
    """Materialize a supported planar part in exact assembly coordinates."""
    part_id = occ['partId']
    shape = active.get(part_id)
    if shape is None:
        raise ModelError('INVALID_REFERENCE', 'Assembly interference requires a native planar solid occurrence.')
    if any(part.get('type') not in ('box', 'prism', 'polyhedron')
           for part in shape.get('primitives', [])):
        unsupported('Exact assembly interference currently requires box, prism or polyhedron parts.')
    frame = occ['worldPlacement']
    matrix = [[frame[key][axis] for key in ('xAxis', 'yAxis', 'normal')]
              for axis in range(3)]
    import affine
    return affine.make(shape, {'matrix': matrix, 'translation': frame['origin']}, {})


def interference(first_shape, second_shape):
    """Return exact overlap volume and set distance for planar solid occurrences."""
    import planar_distance
    import polyhedron

    first_cells = [cell for part in first_shape['primitives']
                   for cell in polyhedron.from_primitive(part)]
    second_cells = [cell for part in second_shape['primitives']
                    for cell in polyhedron.from_primitive(part)]
    if len(first_cells) * len(second_cells) > 4096:
        raise ModelError('MODEL_LIMIT', 'Assembly interference exceeds 4096 convex cell pairs.')
    distance = planar_distance.distance(first_shape, second_shape)
    overlaps = polyhedron.boolean('intersect', first_cells, second_cells)
    overlap_volume = sum((polyhedron.volume(cell) for cell in overlaps), Q(0))
    status = distance['status']
    return {'state': 'interference' if status == 'overlapping' else
                       'touching' if status == 'touching' else 'separate',
            'overlapMm3': overlap_volume,
            'minimumDistanceMm': distance['minimumDistanceMm'],
            'closestPoints': distance['closestPoints']}
