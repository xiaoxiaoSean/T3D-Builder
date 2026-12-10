"""General constructive-solid-geometry (CSG) Boolean solid primitive.

Representation
--------------
A CSG primitive is stored inside a normal kernel shape::

    {'type': 'csg',
     'operation': 'union' | 'subtract' | 'intersect',
     'left': <shape {'primitives': [...]}>,
     'right': <shape {'primitives': [...]}>}

``left`` and ``right`` are complete kernel shapes, so they may themselves
contain CSG primitives (nesting is limited by ``MAX_NESTING``).  ``make`` never
evaluates geometry: it only validates the operation and the two solid operands
and stores independent deep copies.  No input dictionary is modified.

Public API
----------
``make(op, left, right)``       build ``{'primitives': [csg_primitive]}``
``is_csg(value)``               primitive dict or shape dict predicate
``operation(primitive)``        the stored operation string
``operands(primitive)``         ``(left_shape, right_shape)`` read-only views
``contains(primitive, point)``  exact ``'inside' | 'boundary' | 'outside'``
``bounds(primitive)``           exact enclosure AABB, ``kind='enclosure'``
``enclosure_bounds(primitive)`` soft variant returning ``kind='unknown'``
``measure(primitive)``          exact mass properties when enclosure-disjoint
``display(primitive, dev)``     presentation-only approximate boundary mesh

Exactness boundary
------------------
* ``make``, ``contains``, ``bounds`` and ``measure`` stay in exact rational
  arithmetic.  ``contains`` delegates each operand leaf to
  ``geometry.contains`` (lazy import, single-primitive signature) and combines
  the three results with the Kleene tables documented below.  No tolerance,
  snapping or floating point is used anywhere on the predicate path.
* ``bounds`` returns an *enclosure*, never the true swept AABB:
  ``union`` uses the exact min/max of the operands' exact bounds, while
  ``intersect``/``subtract`` use the left operand's exact bound box.  The
  required keys are ``min``, ``max``, ``kind='enclosure'`` and
  ``trueBoundsStatus='unsupported'``.  Coordinates are exact ``Fraction``/int
  values or exact symbolic expression nodes; a union whose two operand extrema
  cannot be compared exactly (radicals) yields the documented symbolic
  ``{'type': 'Min'|'Max', 'args': [...]}`` node instead of a rounded number.
* ``measure`` is exact for enclosure-disjoint union/subtract operands: exact
  operand AABBs prove the solids separate, so union mass properties compose by
  exact rational/symbolic addition and a subtraction reduces to its left
  operand.  An overlapping general CSG Boolean still requires an exposed-boundary
  B-rep with trimmed intersection curves; it fails closed with
  ``UNSUPPORTED_EXACT_OPERATION`` and never guesses a float volume.
* ``display`` is a presentation-only approximation.  Operand meshes come from
  ``presentation.mesh`` with float vertices; each display vertex is converted
  to an exact rational (a float is an exact binary rational, so no tolerance is
  introduced) and classified exactly against the other operand.  Straddling
  triangles are bisected at their longest edge until all three vertices share
  one classification or until the deviation-derived depth limit is reached.
  The result is never written back to the model.  Float rounding can leave
  thin slivers or coarsen the approximated intersection curve; this is display
  data only.

Three-valued composition (Kleene logic used by ``contains``)
------------------------------------------------------------
With L/R the classification of the point against the left/right operand:

==========  =========  =========  =========
operation   left       right      result
==========  =========  =========  =========
union       inside     any        inside
union       outside    outside    outside
union       otherwise  otherwise  boundary
-----------  ---------  ---------  ---------
intersect   inside     inside     inside
intersect   outside    any        outside
intersect   any        outside    outside
intersect   otherwise  otherwise  boundary
-----------  ---------  ---------  ---------
subtract    inside     outside    inside
subtract    outside    any        outside
subtract    any        inside     outside
subtract    otherwise  otherwise  boundary
==========  =========  =========  =========

A point lying exactly on an operand boundary therefore stays ``'boundary'``
(or becomes ``'outside'`` under the subtract rules above); the composition is
conservative and never promotes a contact point to ``'inside'``.  Calling
``contains`` on a point that is not an exact rational coordinate is rejected.
"""

import copy
import math

from sketch import Q, ModelError


OPERATIONS = ('union', 'subtract', 'intersect')

# Primitive types for which both exact point classification (geometry.contains)
# and display tessellation (presentation.mesh) have a dispatch branch.  This
# list is deliberately explicit so unknown representations fail closed instead
# of falling through to an unrelated kernel branch.  'csg' is accepted
# recursively and is handled by this module, never by geometry.contains.
SOLID_TYPES = frozenset({
    'box', 'polyhedron', 'prism', 'curve_prism', 'graph_solid',
    'affine_solid', 'rounded_box', 'elliptic_rounded_box', 'parallel_loft',
    'polygon_revolve', 'torus', 'torus_sector', 'capsule', 'cylinder',
    'frustum', 'ellipsoid',
})

# Zero-thickness boundary representations cannot be a solid operand.
REJECTED_TYPES = frozenset({'exact_surface', 'exact_surface_solid', 'surface_shell'})

_INSIDE = 'inside'
_BOUNDARY = 'boundary'
_OUTSIDE = 'outside'
_STATES = frozenset({_INSIDE, _BOUNDARY, _OUTSIDE})

# Recursive nesting of csg primitives, shared by validation/classification.
MAX_NESTING = 32

# Display-only limits.  The final mesh is bounded by the output triangle
# budget; operand tessellation is additionally bounded before clipping.
MAX_SUBDIVISION_DEPTH = 12
MAX_DISPLAY_TRIANGLES = 200000
MAX_DISPLAY_INPUT_TRIANGLES = 300000
MAX_DISPLAY_NODES = 2000000


def _invalid(message, **details):
    raise ModelError('INVALID_SOLID', message, **details)


def _operation_details(primitive):
    operation = primitive.get('operation') if isinstance(primitive, dict) else None
    return {'operation': operation} if isinstance(operation, str) else {}


def _check_solid_kind(kind, role):
    if kind in REJECTED_TYPES:
        _invalid('CSG operands must be closed solid volumes; surface and shell geometry has no inside volume.',
                 operand=role, primitiveType=kind)
    if kind not in SOLID_TYPES:
        _invalid('Exact classification and display are unavailable for this CSG operand primitive type.',
                 operand=role, primitiveType=kind)


def _checked_shape(shape, role, level):
    """Validate one operand shape (structure + solid leaves) and return it."""
    if not isinstance(shape, dict):
        _invalid('CSG operands must be kernel shape objects.', operand=role)
    parts = shape.get('primitives')
    if not isinstance(parts, list) or not parts:
        _invalid('CSG operands must be nonempty kernel shapes with a nonempty `primitives` list.', operand=role)
    for part in parts:
        _checked_solid_primitive(part, role, level)
    return shape


def _checked_solid_primitive(part, role, level):
    """Validate one operand primitive and return it unchanged."""
    if not isinstance(part, dict):
        _invalid('CSG operands must contain primitive objects.', operand=role)
    kind = part.get('type')
    if not isinstance(kind, str) or not kind:
        _invalid('Each CSG operand primitive needs a nonempty string type.', operand=role)
    if kind == 'csg':
        return _checked_csg(part, level)
    _check_solid_kind(kind, role)
    return part


def _checked_csg(primitive, level):
    """Validate the fields of one csg primitive, recursing into nested csg."""
    if level >= MAX_NESTING:
        raise ModelError('MODEL_LIMIT', 'CSG nesting exceeds the supported 32 Boolean levels.')
    operation = primitive.get('operation')
    if operation not in OPERATIONS:
        raise ModelError('INVALID_SOLID', 'CSG operation must be union, subtract or intersect.',
                         **_operation_details(primitive))
    for key in ('left', 'right'):
        _checked_shape(primitive.get(key), key, level + 1)
    return primitive


def make(op, left, right):
    """Return ``{'primitives': [csg_primitive]}`` without evaluating geometry.

    ``op`` must be exactly one of ``'union'``, ``'subtract'``, ``'intersect'``.
    ``left``/``right`` must be nonempty kernel shapes whose primitives are
    closed solid volumes; zero-thickness surfaces, shells and unknown
    representations are rejected with ``INVALID_SOLID``.  Operands are stored
    as independent deep copies, so later mutation of the caller's dictionaries
    cannot change the returned primitive.  This function is exact: input
    validation never converts coordinates or touches the predicate path.
    Identical operands are simplified exactly: union/intersect return that solid
    and subtract raises ``NO_SOLID`` for the empty result.
    """
    if op not in OPERATIONS:
        details = {'operation': op} if isinstance(op, str) else {}
        raise ModelError('INVALID_PARAMETER', 'CSG operation must be union, subtract or intersect.', **details)
    left = _checked_shape(left, 'left', 0)
    right = _checked_shape(right, 'right', 0)
    if left == right:
        # Identical operands are an exact degenerate case: the union and the
        # intersection are that solid, while the subtraction is empty and must
        # fail explicitly rather than create a closed tree that classifies
        # everywhere as outside.
        if op in ('union', 'intersect'):
            return {'primitives': copy.deepcopy(left['primitives'])}
        raise ModelError('NO_SOLID', 'Subtracting a solid from itself leaves an empty result.',
                         operation=op, reason='identical operands')
    return {'primitives': [{'type': 'csg', 'operation': op,
                            'left': copy.deepcopy(left), 'right': copy.deepcopy(right)}]}


def is_csg(value):
    """True for a csg primitive dict or for a shape containing a csg primitive."""
    if not isinstance(value, dict):
        return False
    if value.get('type') == 'csg':
        return True
    parts = value.get('primitives')
    return isinstance(parts, list) and any(
        isinstance(part, dict) and part.get('type') == 'csg' for part in parts)


def _as_csg(value):
    """Unwrap a csg primitive or the single-csg-primitive shape envelope."""
    if not isinstance(value, dict):
        _invalid('Expected a CSG primitive object.')
    if value.get('type') == 'csg':
        return value
    parts = value.get('primitives')
    if (isinstance(parts, list) and len(parts) == 1
            and isinstance(parts[0], dict) and parts[0].get('type') == 'csg'):
        return parts[0]
    _invalid('Expected a CSG primitive (type "csg") or a shape containing exactly one.')


def _csg_fields(primitive):
    """Validate and return ``(op, left_shape, right_shape)`` for one level."""
    if not isinstance(primitive, dict) or primitive.get('type') != 'csg':
        _invalid('Expected a CSG primitive.')
    operation = primitive.get('operation')
    if operation not in OPERATIONS:
        _invalid('CSG operation must be union, subtract or intersect.',
                 **_operation_details(primitive))
    for key in ('left', 'right'):
        shape = primitive.get(key)
        if not isinstance(shape, dict) or not isinstance(shape.get('primitives'), list) or not shape['primitives']:
            _invalid('CSG operands must be nonempty kernel shapes with a nonempty `primitives` list.',
                     operand=key)
    return operation, primitive['left'], primitive['right']


def operation(primitive):
    """Return the stored Boolean operation string."""
    return _csg_fields(_as_csg(primitive))[0]


def operands(primitive):
    """Return ``(left_shape, right_shape)``; treat them as read-only views."""
    _, left, right = _csg_fields(_as_csg(primitive))
    return left, right


def _exact_point(point):
    """Accept only exact rational/int coordinates; reject floats by design."""
    if not isinstance(point, (list, tuple)) or len(point) != 3:
        raise ModelError('INVALID_QUERY', 'CSG point classification requires exactly three coordinates.')
    coordinates = []
    for value in point:
        if isinstance(value, Q):
            coordinates.append(value)
        elif type(value) is int:
            coordinates.append(Q(value))
        else:
            raise ModelError('INVALID_QUERY',
                             'CSG point classification requires exact rational coordinates; floats and expressions are rejected.')
    return tuple(coordinates)


def _shape_parts(shape):
    parts = shape.get('primitives') if isinstance(shape, dict) else None
    if not isinstance(parts, list) or not parts:
        _invalid('CSG operands must be nonempty kernel shapes with a nonempty `primitives` list.')
    return parts


def _union_states(states):
    """Fold per-primitive states as a union (a shape is a union of its primitives)."""
    if any(state == _INSIDE for state in states):
        return _INSIDE
    if all(state == _OUTSIDE for state in states):
        return _OUTSIDE
    return _BOUNDARY


def _combine(op, left, right):
    """Apply the exact three-valued CSG truth tables (see the module docstring)."""
    if op == 'union':
        if left == _INSIDE or right == _INSIDE:
            return _INSIDE
        if left == _OUTSIDE and right == _OUTSIDE:
            return _OUTSIDE
        return _BOUNDARY
    if op == 'intersect':
        if left == _INSIDE and right == _INSIDE:
            return _INSIDE
        if left == _OUTSIDE or right == _OUTSIDE:
            return _OUTSIDE
        return _BOUNDARY
    # subtract(left - right)
    if left == _INSIDE and right == _OUTSIDE:
        return _INSIDE
    if left == _OUTSIDE or right == _INSIDE:
        return _OUTSIDE
    return _BOUNDARY


def _primitive_state(part, point, level):
    """Classify one operand leaf with exact geometry.contains, or recurse into csg."""
    if not isinstance(part, dict):
        _invalid('CSG operands must contain primitive objects.')
    kind = part.get('type')
    if not isinstance(kind, str) or not kind:
        _invalid('Each CSG operand primitive needs a nonempty string type.')
    if kind == 'csg':
        return _csg_state(part, point, level)
    _check_solid_kind(kind, 'operand')
    import geometry
    state = geometry.contains(part, point)
    if state not in _STATES:
        raise ModelError('KERNEL_FAILURE', 'Operand point classification returned an unknown state.',
                         primitiveType=kind)
    return state


def _shape_state(shape, point, level):
    """Classify a point against one operand shape (union of its primitives)."""
    return _union_states([_primitive_state(part, point, level) for part in _shape_parts(shape)])


def _csg_state(primitive, point, level):
    if level >= MAX_NESTING:
        raise ModelError('MODEL_LIMIT', 'CSG nesting exceeds the supported 32 Boolean levels.')
    op, left, right = _csg_fields(primitive)
    return _combine(op, _shape_state(left, point, level + 1), _shape_state(right, point, level + 1))


def contains(primitive, point):
    """Exact three-valued classification of an exact rational world point.

    Operand leaves are classified by ``geometry.contains``; nested csg
    primitives are composed recursively with the Kleene tables in the module
    docstring.  A shape with several primitives is the union of those
    primitives.  Floats are rejected on purpose: this predicate is exact.
    """
    return _csg_state(_as_csg(primitive), _exact_point(point), 0)


def _measure_unsupported(op):
    raise ModelError(
        'UNSUPPORTED_EXACT_OPERATION',
        'Exact closed-form mass properties of a general curved CSG solid are not yet available.',
        operation=op,
        representation='general_csg',
        suggestion='Use contains for exact point classification and bounds for an enclosure; '
                   'enclosure-disjoint union/subtract operands do report exact mass properties; '
                   'convert planar operands to polyhedron cells when an exact volume is required.')


def _plain_scalar(value):
    return value if isinstance(value, (int, Q)) else None


def _extents_disjoint(left, right):
    """True only when exact comparable enclosure extents prove the operands separate."""
    for axis in range(3):
        left_max, right_min = _plain_scalar(left['max'][axis]), _plain_scalar(right['min'][axis])
        if left_max is not None and right_min is not None and left_max < right_min:
            return True
        left_min, right_max = _plain_scalar(left['min'][axis]), _plain_scalar(right['max'][axis])
        if left_min is not None and right_max is not None and left_min > right_max:
            return True
    return False


def _operand_measure(shape, key):
    import geometry
    try:
        return geometry.measure(shape)
    except ModelError as error:
        if error.code != 'UNSUPPORTED_EXACT_OPERATION':
            raise
        raise ModelError('UNSUPPORTED_EXACT_OPERATION',
                         f'The {key} CSG operand has no exact closed-form mass properties, so the Boolean total cannot be composed.',
                         operand=key, reason=error.details.get('message') if hasattr(error, 'details') and isinstance(error.details, dict) else str(error)) from None


def _matrix_combine(left, right):
    from exact_expr import add
    return [[add(left[i][j], right[i][j]) for j in range(3)] for i in range(3)]


def _central_second(second, volume, centroid):
    from exact_expr import add, multiply
    return [[add(second[i][j], multiply(-1, volume, centroid[i], centroid[j])) for j in range(3)]
            for i in range(3)]


def _inertia(tensor):
    from exact_expr import add, multiply
    return [[add(*(tensor[k][k] for k in range(3) if k != i)) if i == j
             else multiply(-1, tensor[i][j]) for j in range(3)] for i in range(3)]


def _disjoint_union_measure(left, right):
    from exact_expr import add, multiply, divide
    first = _operand_measure(left, 'left')
    second = _operand_measure(right, 'right')
    if any(key not in first for key in ('volumeMm3', 'centroid', 'secondMoment')) \
            or any(key not in second for key in ('volumeMm3', 'centroid', 'secondMoment')):
        _measure_unsupported('union')
    volume = add(first['volumeMm3'], second['volumeMm3'])
    centroid = [divide(add(multiply(first['volumeMm3'], first['centroid'][i]),
                           multiply(second['volumeMm3'], second['centroid'][i])), volume)
                for i in range(3)]
    second_moment = _matrix_combine(first['secondMoment'], second['secondMoment'])
    central = _central_second(second_moment, volume, centroid)
    result = {'volumeMm3': volume, 'centroid': centroid,
              'secondMoment': second_moment, 'centralSecondMoment': central,
              'inertiaTensor': _inertia(second_moment), 'centralInertiaTensor': _inertia(central),
              'momentUnits': 'mm^5', 'momentReference': 'world axes; noncentral tensors about world origin',
              'geometryKind': 'csg-union', 'representation': 'csg', 'operation': 'union',
              'measureStatus': 'exact-partial',
              'measureBasis': 'operand enclosure bounds are disjoint, so mass properties add exactly'}
    if 'bounds' in first and 'bounds' in second:
        result['bounds'] = {
            'min': tuple(_extremum('min', (first['bounds']['min'][i], second['bounds']['min'][i])) for i in range(3)),
            'max': tuple(_extremum('max', (first['bounds']['max'][i], second['bounds']['max'][i])) for i in range(3))}
    if 'areaMm2' in first and 'areaMm2' in second:
        result['areaMm2'] = add(first['areaMm2'], second['areaMm2'])
    return result


def _disjoint_subtract_measure(left):
    measured = _operand_measure(left, 'left')
    if any(key not in measured for key in ('volumeMm3', 'centroid')):
        _measure_unsupported('subtract')
    result = copy.deepcopy(measured)
    result.update({'geometryKind': 'csg-subtract', 'representation': 'csg', 'operation': 'subtract',
                   'measureStatus': 'exact-partial',
                   'measureBasis': 'right operand enclosure bounds are disjoint from the left, so the result equals the left operand'})
    return result


def measure(primitive):
    """Exact mass properties for enclosure-disjoint union/subtract operands.

    A general overlapping CSG Boolean still needs an exposed-boundary B-rep with
    trimmed intersection curves, so it raises ``UNSUPPORTED_EXACT_OPERATION``.
    When exact operand enclosure AABBs prove the two solids separate, a union's
    volume, centroid, second moments and inertia tensors add exactly, and a
    subtraction reduces exactly to its left operand.  An intersection whose
    operand enclosure bounds are disjoint is provably empty and raises
    ``NO_SOLID``.  Point classification and enclosure bounds remain available in
    every case; no float is used.
    """
    part = _as_csg(primitive)
    op, left, right = _csg_fields(part)
    if op in ('union', 'subtract', 'intersect'):
        try:
            left_extent = _shape_enclosure(left, 'left', 1)
            right_extent = _shape_enclosure(right, 'right', 1)
        except ModelError:
            _measure_unsupported(op)
        if _extents_disjoint(left_extent, right_extent):
            if op == 'union':
                return _disjoint_union_measure(left, right)
            if op == 'subtract':
                return _disjoint_subtract_measure(left)
            raise ModelError('NO_SOLID', 'The intersection is provably empty: operand enclosure bounds are disjoint.',
                             operation=op, reason='enclosure-disjoint operands')
    _measure_unsupported(op)


def _extremum(op, values):
    """Exact min/max of exact values without floating point.

    Integers and rationals compare exactly.  When one of the values is an
    exact symbolic expression (for example a ``{constant, factor, sqrt}``
    radical) an exact ``{'type': 'Min'|'Max', 'args': [...]}`` node is returned
    instead, matching the cone bounds convention.
    """
    values = tuple(values)
    if not values:
        raise ModelError('INVALID_SOLID', 'Cannot combine an empty list of CSG operand bounds.')
    if all(isinstance(value, (int, Q)) for value in values):
        return min(values) if op == 'min' else max(values)
    first = values[0]
    if all(value == first for value in values):
        return first
    return {'type': 'Min' if op == 'min' else 'Max', 'args': list(values)}


def _combine_extents(extents):
    return {'min': tuple(_extremum('min', [extent['min'][i] for extent in extents]) for i in range(3)),
            'max': tuple(_extremum('max', [extent['max'][i] for extent in extents]) for i in range(3))}


def _normalized_bounds(extent):
    """Validate one exact bound box; returns None when the representation is unusable."""
    if not isinstance(extent, dict):
        return None
    low, high = extent.get('min'), extent.get('max')
    if not isinstance(low, (list, tuple)) or not isinstance(high, (list, tuple)):
        return None
    if len(low) != 3 or len(high) != 3:
        return None
    result = {'min': tuple(low), 'max': tuple(high)}
    for values in result.values():
        for value in values:
            if isinstance(value, float):
                raise ModelError('INVALID_SOLID',
                                 'CSG bounds require exact coordinates; a floating-point operand bound cannot be used.')
    return result


def _primitive_enclosure(part, level):
    """Exact AABB for one operand primitive, or None when unavailable."""
    if not isinstance(part, dict):
        return None
    kind = part.get('type')
    if not isinstance(kind, str):
        return None
    if kind == 'csg':
        if level >= MAX_NESTING:
            raise ModelError('MODEL_LIMIT', 'CSG nesting exceeds the supported 32 Boolean levels.')
        return _csg_enclosure(part, level)
    if kind in REJECTED_TYPES:
        return None
    if kind == 'box':
        return _normalized_bounds({'min': part.get('min'), 'max': part.get('max')})
    if kind == 'polyhedron':
        faces = part.get('faces')
        if not isinstance(faces, list) or not faces:
            return None
        points = []
        for face in faces:
            if not isinstance(face, (list, tuple)) or not face:
                return None
            points.extend(face)
        try:
            return {'min': tuple(min(point[i] for point in points) for i in range(3)),
                    'max': tuple(max(point[i] for point in points) for i in range(3))}
        except (TypeError, IndexError, KeyError):
            return None
    if kind == 'rounded_box':
        import rounded_box
        try:
            return _normalized_bounds(rounded_box.bounds(part))
        except (ModelError, KeyError, TypeError, ValueError):
            return None
    if kind == 'affine_solid':
        import affine
        try:
            return _normalized_bounds(affine.bounds(part))
        except (ModelError, KeyError, TypeError, ValueError):
            return None
    # A graph solid's exact AABB requires polynomial extrema that the kernel
    # does not expose, so it has no exact operand bounds; fail closed instead of
    # reporting a control hull as if it were exact.
    if kind == 'graph_solid':
        return None
    # Analytic primitives expose exact support-function extents through the
    # same internal helper that geometry.measure uses for its 'bounds' field.
    import affine
    generic = getattr(affine, '_primitive_bounds', None)
    if generic is not None:
        try:
            extent = generic(part, affine.IDENTITY, (Q(0), Q(0), Q(0)))
        except (ModelError, KeyError, TypeError, ValueError, ZeroDivisionError, AttributeError):
            extent = None
        if extent is not None:
            return _normalized_bounds(extent)
    # Last resort: exact mass properties expose 'bounds' for many
    # representations, but not for every one.
    try:
        import geometry
        measured = geometry.measure({'primitives': [part]})
    except ModelError:
        return None
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    if isinstance(measured, dict):
        return _normalized_bounds(measured.get('bounds'))
    return None


def _shape_enclosure(shape, role, level):
    """Exact bound box of an operand shape (union of its primitive extents)."""
    extents = []
    for part in _shape_parts(shape):
        extent = _primitive_enclosure(part, level)
        if extent is None:
            primitive_type = part.get('type') if isinstance(part, dict) else None
            raise ModelError('UNSUPPORTED_EXACT_OPERATION',
                             'Exact bounds are unavailable for a CSG operand primitive.',
                             operand=role,
                             **({'primitiveType': primitive_type} if isinstance(primitive_type, str) else {}))
        extents.append(extent)
    return _combine_extents(extents)


def _csg_enclosure(primitive, level):
    if level >= MAX_NESTING:
        raise ModelError('MODEL_LIMIT', 'CSG nesting exceeds the supported 32 Boolean levels.')
    op, left, right = _csg_fields(primitive)
    left_extent = _shape_enclosure(left, 'left', level + 1)
    if op != 'union':
        # Intersection and subtraction are contained in the left operand, so its
        # exact AABB is a valid enclosure.  The right operand is not consulted.
        return left_extent
    right_extent = _shape_enclosure(right, 'right', level + 1)
    return _combine_extents([left_extent, right_extent])


def _enclosure(primitive, strict):
    try:
        extent = _csg_enclosure(_as_csg(primitive), 0)
    except ModelError as error:
        if not strict and error.code == 'UNSUPPORTED_EXACT_OPERATION':
            return {'kind': 'unknown', 'trueBoundsStatus': 'unsupported'}
        raise
    return {'min': tuple(extent['min']), 'max': tuple(extent['max']),
            'kind': 'enclosure', 'trueBoundsStatus': 'unsupported'}


def bounds(primitive):
    """Exact enclosure AABB, never the true swept boundary box.

    For ``union`` the result is the exact min/max of the operands' exact
    operand bounds (recursively for nested csg).  For ``intersect`` and
    ``subtract`` the left operand's exact AABB is used as the enclosure; the
    right operand is intentionally not consulted.  The result always declares
    ``kind='enclosure'`` and ``trueBoundsStatus='unsupported'`` because a
    general curved Boolean's true AABB is not computed here.  No floating point
    is used.  When a required operand bound is unavailable (for example a graph
    solid, whose exact polynomial extrema are not exposed) this raises
    ``UNSUPPORTED_EXACT_OPERATION``; use ``enclosure_bounds`` for a soft variant
    that returns ``kind='unknown'``.
    """
    return _enclosure(primitive, strict=True)


def enclosure_bounds(primitive):
    """Soft ``bounds`` variant: ``{'kind': 'unknown', ...}`` instead of raising."""
    return _enclosure(primitive, strict=False)


def _display_deviation(value):
    try:
        deviation = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ModelError('INVALID_PARAMETER', 'CSG display deviation must be a finite positive number.') from None
    if not math.isfinite(deviation) or deviation <= 0:
        raise ModelError('INVALID_PARAMETER', 'CSG display deviation must be a finite positive number.')
    return deviation


def _display_point(point):
    """Normalize a presentation vertex to a finite float triple."""
    if not isinstance(point, (list, tuple)) or len(point) != 3:
        raise ModelError('INVALID_SOLID', 'Presentation mesh vertices must have three coordinates.')
    try:
        values = tuple(float(value) for value in point)
    except (TypeError, ValueError, OverflowError):
        raise ModelError('DISPLAY_PRECISION_LOSS',
                         'A CSG operand display vertex cannot be represented as a float.') from None
    if not all(math.isfinite(value) for value in values):
        raise ModelError('DISPLAY_PRECISION_LOSS',
                         'A CSG operand display vertex is not finite after float conversion.')
    return values


def _display_exact(value):
    """Convert one finite float display coordinate to its exact binary rational."""
    try:
        return Q(value)
    except (TypeError, ValueError, OverflowError):
        raise ModelError('DISPLAY_PRECISION_LOSS',
                         'A display vertex coordinate cannot be converted to an exact rational.') from None


def _display_shape(shape, deviation, level, counter):
    """Approximate boundary mesh of one operand shape (union of its primitives)."""
    vertices = []
    triangles = []
    for part in _shape_parts(shape):
        if not isinstance(part, dict):
            _invalid('CSG operands must contain primitive objects.')
        kind = part.get('type')
        if not isinstance(kind, str) or not kind:
            _invalid('Each CSG operand primitive needs a nonempty string type.')
        if kind == 'csg':
            rendered = _display_csg(part, deviation, level, counter)
        else:
            _check_solid_kind(kind, 'operand')
            import presentation
            rendered = presentation.mesh({'primitives': [part]}, deviation)
        offset = len(vertices)
        for point in rendered['vertices']:
            vertices.append(_display_point(point))
        for index in rendered['triangles']:
            triangles.append(offset + int(index))
    return {'vertices': vertices, 'triangles': triangles}


def _shape_classifier(shape, level):
    """Return a cached exact classifier for display vertices against one shape."""
    parts = _shape_parts(shape)
    cache = {}

    def classify(point):
        state = cache.get(point)
        if state is None:
            exact = tuple(_display_exact(value) for value in point)
            state = _union_states([_primitive_state(part, exact, level) for part in parts])
            cache[point] = state
        return state

    return classify


def _keep_state(op, side, state):
    """Presentation keep rule for a triangle whose vertices all share one state."""
    if op == 'union':
        if side == 'left':
            return state != _INSIDE
        # Coincident boundary surfaces are emitted once, from the left operand.
        return state == _OUTSIDE
    if op == 'intersect':
        if side == 'left':
            return state != _OUTSIDE
        return state == _INSIDE
    # subtract: keep the left surface outside the tool and the tool surface
    # inside the target; the tool contribution is emitted with reversed winding.
    if side == 'left':
        return state != _INSIDE
    return state == _INSIDE


def _dist(a, b):
    return math.dist(a, b)


def _refine_depth(triangle, deviation):
    """Deviation-derived subdivision limit for one display triangle.

    The longest edge is halved at every bisection, so the triangle stops when
    its longest edge is at or below the requested deviation, capped by
    ``MAX_SUBDIVISION_DEPTH``.  Only presentation floats are used here.
    """
    longest = max(_dist(triangle[0], triangle[1]),
                  _dist(triangle[1], triangle[2]),
                  _dist(triangle[2], triangle[0]))
    if not longest > deviation:
        return 0
    try:
        needed = math.ceil(math.log2(longest / deviation))
    except (OverflowError, ValueError):
        needed = MAX_SUBDIVISION_DEPTH
    return max(0, min(MAX_SUBDIVISION_DEPTH, int(needed)))


def _split_longest(triangle):
    """Bisect a triangle at the midpoint of its longest edge, preserving winding."""
    a, b, c = triangle
    ab, bc, ca = _dist(a, b), _dist(b, c), _dist(c, a)
    if bc >= ab and bc >= ca:
        a, b, c = b, c, a
    elif ca >= ab and ca >= bc:
        a, b, c = c, a, b
    middle = tuple((a[i] + b[i]) * 0.5 for i in range(3))
    return [(a, middle, c), (middle, b, c)]


def _centroid(triangle):
    return tuple((triangle[0][i] + triangle[1][i] + triangle[2][i]) / 3.0 for i in range(3))


def _emit(sink, triangle, reverse, counter):
    counter['triangles'] += 1
    if counter['triangles'] > MAX_DISPLAY_TRIANGLES:
        raise ModelError('MODEL_LIMIT',
                         'CSG display tessellation exceeds the 200,000-triangle budget; '
                         'increase the deviation or split the Boolean into simpler operands.')
    indices = []
    for point in triangle:
        index = sink['index'].get(point)
        if index is None:
            index = len(sink['vertices'])
            sink['index'][point] = index
            sink['vertices'].append([float(value) for value in point])
        indices.append(index)
    if reverse:
        indices.reverse()
    sink['triangles'].extend(indices)


def _clip_mesh(mesh, other, op, side, deviation, level, sink, counter):
    """Keep/drop operand triangles using exact display-vertex classification."""
    classify = _shape_classifier(other, level)
    reverse = side == 'right' and op == 'subtract'
    vertices, triangles = mesh['vertices'], mesh['triangles']
    for base in range(0, len(triangles), 3):
        root = [vertices[triangles[base]], vertices[triangles[base + 1]], vertices[triangles[base + 2]]]
        stack = [(root, 0)]
        while stack:
            triangle, depth = stack.pop()
            counter['nodes'] += 1
            if counter['nodes'] > MAX_DISPLAY_NODES:
                raise ModelError('MODEL_LIMIT',
                                 'CSG display subdivision exceeds the 2,000,000-node work budget; '
                                 'increase the deviation.')
            if triangle[0] == triangle[1] or triangle[1] == triangle[2] or triangle[0] == triangle[2]:
                continue
            states = (classify(triangle[0]), classify(triangle[1]), classify(triangle[2]))
            if states[0] == states[1] == states[2]:
                if _keep_state(op, side, states[0]):
                    _emit(sink, triangle, reverse, counter)
                continue
            if depth < _refine_depth(triangle, deviation):
                stack.extend(_split_longest(triangle))
            elif _keep_state(op, side, classify(_centroid(triangle))):
                _emit(sink, triangle, reverse, counter)


def _display_csg(primitive, deviation, level, counter):
    if level >= MAX_NESTING:
        raise ModelError('MODEL_LIMIT', 'CSG display nesting exceeds the supported 32 Boolean levels.')
    op, left, right = _csg_fields(primitive)
    left_mesh = _display_shape(left, deviation, level + 1, counter)
    right_mesh = _display_shape(right, deviation, level + 1, counter)
    if (len(left_mesh['triangles']) + len(right_mesh['triangles'])) // 3 > MAX_DISPLAY_INPUT_TRIANGLES:
        raise ModelError('MODEL_LIMIT',
                         'CSG display operand tessellation exceeds the 300,000-triangle input budget; '
                         'increase the deviation.')
    sink = {'vertices': [], 'triangles': [], 'index': {}}
    _clip_mesh(left_mesh, right, op, 'left', deviation, level + 1, sink, counter)
    _clip_mesh(right_mesh, left, op, 'right', deviation, level + 1, sink, counter)
    return {'vertices': sink['vertices'], 'triangles': sink['triangles']}


def display(primitive, deviation):
    """Presentation-only approximate boundary mesh of the CSG solid.

    Operands are tessellated with ``presentation.mesh`` (or recursively with
    this function for nested csg primitives).  Every display vertex is
    classified exactly against the *other* operand; triangles whose vertices do
    not share one classification are recursively bisected at their longest edge
    until they do, with the per-triangle depth derived from ``deviation`` and the
    triangle size (capped at ``MAX_SUBDIVISION_DEPTH``).  Depth-limited mixed
    triangles are decided by their exact centroid classification.

    The result is ``{'vertices': [[x, y, z], ...], 'triangles': [i, j, k, ...]}``
    with float coordinates and globally indexed flat triangles.  It is display
    data only, is intentionally approximate, and is never written back to the
    model.  Triangle winding follows the solid's outward orientation; subtract
    reverses the kept tool triangles.  Exactly coincident operand boundaries are
    emitted once from the left operand, so an exactly touching union still shows
    its contact face in the approximate display; a zero-volume result (for
    example subtracting identical operands) can likewise retain a coincident
    face.  Display data is never a volume or validity proof.  Exceeding the
    triangle/work budgets raises ``MODEL_LIMIT``.
    """
    csg = _as_csg(primitive)
    limit = _display_deviation(deviation)
    counter = {'triangles': 0, 'nodes': 0}
    return _display_csg(csg, limit, 0, counter)
