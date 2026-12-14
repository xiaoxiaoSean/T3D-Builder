"""Exact ISO 10303-21 (STEP) export for the supported native solid families.

Scope of this first delivery
----------------------------
``text(shape, name='part')`` exports one kernel body ``{'primitives': [...]}``:

* planar B-rep solids built from one ``box`` / ``polyhedron`` / ``prism``;
* planar cell unions built from multiple non-overlapping ``box`` /
  ``polyhedron`` / ``prism`` cells (the native cell decomposition);
* axial solids ``cylinder`` / ``frustum`` / ``cone`` including a hollow
  ``cylinder`` with a positive ``innerRadius``.

A planar cell union whose cells form several edge-disconnected components is
exported as one CLOSED_SHELL / MANIFOLD_SOLID_BREP per component, all listed
inside the single ADVANCED_BREP_SHAPE_REPRESENTATION of the body.

Every exported body is described by ``native_topology.describe(shape, 'body')``;
the native face/edge/vertex/typed-geometry output is the single source of
truth.  The writer does not re-derive topology and never invents fillets,
approximations or meshes.

Entity mapping
--------------
    native vertex                 -> CARTESIAN_POINT + VERTEX_POINT
    native line edge              -> LINE + VECTOR + DIRECTION + EDGE_CURVE
    native circle edge            -> CIRCLE + AXIS2_PLACEMENT_3D + EDGE_CURVE
    native planar face            -> PLANE + ADVANCED_FACE
    native axial cap face         -> PLANE + ADVANCED_FACE
    cylinder / frustum side face  -> CYLINDRICAL_SURFACE / CONICAL_SURFACE
                                     + ADVANCED_FACE
    native edge direction use     -> ORIENTED_EDGE
    face boundary                 -> EDGE_LOOP + FACE_OUTER_BOUND / FACE_BOUND
    closed shell                  -> CLOSED_SHELL
    solid                         -> MANIFOLD_SOLID_BREP
    body                          -> ADVANCED_BREP_SHAPE_REPRESENTATION
    units                         -> SI_UNIT(.MILLI.,.METRE.)

Orientation convention
----------------------
The native boundary is outward oriented: plane face normals point out of the
solid and axial ``orientation='outward'`` side faces are the material faces.
The exported shell is a closed, consistently oriented manifold:

* every EDGE_CURVE is referenced by exactly two ORIENTED_EDGEs and the two
  orientation flags are opposite (.T. and .F.);
* outer bounds are counter-clockwise about the face normal, hole bounds are
  clockwise about the face normal, so a cap with ``innerRadius > 0`` carries
  one FACE_OUTER_BOUND loop and one FACE_BOUND loop;
* full circles have no native seam vertex, so each circle edge is written as a
  closed EDGE_CURVE whose start and end are the *same, deterministic* seam
  vertex: ``center + radius * referenceDirection``.  The CIRCLE curve is
  parameterized counter-clockwise about ``normal`` from ``referenceDirection``
  (the native ``xAxis`` when it is exactly decimal, otherwise ``yAxis``).
  Using the same seam vertex for both ends means no artificial split edge and
  no rounded arc parameters are needed;
* axial side faces lie on periodic surfaces, so their FACE_OUTER_BOUND loop is
  a standard OCCT-style seam loop: it contains the two circular bounds plus one
  auxiliary generator line (``bottomSeam -> topSeam``) traversed twice, once as
  .F. and once as .T.  That opens the periodic surface into a single closed
  rectangular parameter loop.  The auxiliary generator is *not* a native edge:
  all native edges are still used by exactly two different faces in opposite
  senses, while the generator edge carries two opposite uses of its own face
  (net contribution zero), exactly as OpenCascade writes cylindrical,
  conical and toroidal faces.

Failure modes (all raise ``sketch.ModelError``)
-----------------------------------------------
* ``UNSUPPORTED_EXACT_OPERATION`` with ``family`` / ``primitive`` details for
  ellipsoid, torus, capsule, parallel_loft, polygon_revolve, torus_sector,
  affine_solid, graph_solid, curve_prism, rounded_box, elliptic_rounded_box,
  surface_shell (open or sewn shell), exact_surface and imported triangle
  meshes, and for mixed analytic solids requiring a general exact B-rep;
* ``UNSUPPORTED_EXACT_OPERATION`` with ``family`` / ``field`` / ``value``
  details when an emitted coordinate, radius or direction cannot be written as
  a finite decimal of the form ``numerator / (2**a * 5**b)``.  The writer never
  rounds: it raises instead.  Internal arithmetic uses ``fractions.Fraction``
  only, floats never enter a coordinate;
* ``INVALID_TOPOLOGY`` for malformed or inconsistent native topology, open
  shells, non-manifold edge incidence, non-planar face boundaries, etc.;
* ``INVALID_ARGUMENT`` for a non-string/oversized export name.

One ISO 10303 parameter is inherently not a rational number: the
``CONICAL_SURFACE`` ``semi_angle`` attribute is a REAL plane angle.  All
coordinates, radii, directions and topology stay exact; the semi angle is
written as a deterministic full-precision (shortest round-trip) decimal of the
true angle of the exact rational taper.  Cylinders (zero taper) need no angle.
DIRECTION/VECTOR attributes are exact rational direction ratios; they are
normalized to unit length only when that normalization is itself an exact
finite-decimal operation, otherwise the exact non-normalized ratios are
emitted (ISO 10303-42 permits this and requires no rounding).
The document timestamp is fixed so that the same input always produces exactly
the same text; entity ids are allocated in creation order starting at #1.
"""

import math
import re

import native_topology
from sketch import ModelError, Q, add, cross, dot, mul, sub


__all__ = ['text', 'supported', 'describe_support']

_MAX_NAME = 256
_TIMESTAMP = '2000-01-01T00:00:00'
_SCHEMA = 'AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'

_SUPPORTED_TYPES = ('box', 'cone', 'cylinder', 'frustum', 'polyhedron', 'prism')
_PLANAR_TYPES = frozenset(('box', 'polyhedron', 'prism'))

# Broad geometry category for rejected primitives.  The error details report
# both the concrete primitive type in ``family`` and this broad
# ``category``.
_REJECTED_CATEGORIES = {
    'ellipsoid': 'analytic_curved_solid',
    'torus': 'analytic_curved_solid',
    'capsule': 'analytic_curved_solid',
    'rounded_box': 'analytic_curved_solid',
    'elliptic_rounded_box': 'analytic_curved_solid',
    'torus_sector': 'analytic_curved_solid',
    'parallel_loft': 'analytic_loft_solid',
    'polygon_revolve': 'analytic_revolved_solid',
    'affine_solid': 'transformed_solid',
    'graph_solid': 'exact_surface_solid',
    'curve_prism': 'exact_surface_solid',
    'surface_shell': 'surface_shell',
    'exact_surface': 'exact_surface',
    'csg': 'csg',
}


# ---------------------------------------------------------------------------
# exact scalar / vector helpers
# ---------------------------------------------------------------------------

def _exact_scalar(value, field):
    """Return the exact Fraction for one native scalar or raise ModelError."""
    if isinstance(value, Q):
        return value
    if type(value) is int:
        return Q(value)
    raise ModelError('INVALID_TOPOLOGY',
                     f'{field} is not an exact rational value.')


def _exact_vector(value, field):
    """Return a three-component exact rational vector or raise ModelError."""
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ModelError('INVALID_TOPOLOGY',
                         f'{field} must have exactly three exact coordinates.')
    return tuple(_exact_scalar(component, field) for component in value)


def _terminating_decimal(value):
    """Plain decimal text for a rational with denominator 2**a * 5**b, else None.

    The decimal is exact: no rounding, no exponent and no trailing zero loss.
    """
    q = Q(value)
    denominator = q.denominator
    twos = fives = 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1:
        return None
    digits = twos if twos > fives else fives
    scaled = abs(q.numerator) * 2 ** (digits - twos) * 5 ** (digits - fives)
    raw = str(scaled)
    if digits:
        raw = raw.rjust(digits + 1, '0')
        raw = raw[:-digits] + '.' + raw[-digits:]
    return ('-' if q < 0 else '') + raw


def _q_text(value):
    q = Q(value)
    return str(q.numerator) if q.denominator == 1 else f'{q.numerator}/{q.denominator}'


def _unit_ratios(direction):
    """Exact unit direction ratios when normalization needs no rounding.

    ISO 10303-42 DIRECTION/VECTOR carry direction ratios, not necessarily a
    unit vector, but unit vectors are the common convention.  Normalization is
    applied only when the squared length is an exact rational square and the
    normalized components still have finite decimal expansions; otherwise the
    exact ratios are kept.  Nothing is ever rounded.
    """
    squared = dot(direction, direction)
    if squared <= 0:
        return None
    numerator = math.isqrt(squared.numerator)
    denominator = math.isqrt(squared.denominator)
    if numerator * numerator != squared.numerator \
            or denominator * denominator != squared.denominator:
        return None
    root = Q(numerator, denominator)
    unit = tuple(component / root for component in direction)
    if all(_terminating_decimal(component) is not None for component in unit):
        return unit
    return None


def _real(value, field, family):
    """Exact STEP REAL text for one rational; never rounds."""
    q = _exact_scalar(value, field)
    text = _terminating_decimal(q)
    if text is None:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            f'{field} has no finite decimal expansion ({_q_text(q)}); '
            'exact STEP export never rounds.',
            family=family, field=field, value=_q_text(q))
    return text if '.' in text else text + '.'


def _float_real(value, field, family):
    """Deterministic STEP REAL text for the one non-rational ISO parameter."""
    number = float(value)
    if not math.isfinite(number):
        raise ModelError('INVALID_TOPOLOGY', f'{field} is not finite.')
    text = repr(number)
    lowered = text.lower()
    if 'e' in lowered:
        mantissa, exponent = lowered.split('e')
        if '.' not in mantissa:
            mantissa += '.'
        return mantissa + 'E' + exponent
    if '.' not in text:
        text += '.'
    return text


def _newell(polygon):
    """Exact Newell area vector of a planar polygon; its direction is outward."""
    total = [Q(0), Q(0), Q(0)]
    count = len(polygon)
    for index in range(count):
        term = cross(polygon[index], polygon[(index + 1) % count])
        total[0] += term[0]
        total[1] += term[1]
        total[2] += term[2]
    return tuple(total)


def _step_name(name):
    """Printable ASCII STEP name; deterministic and free of quote escaping."""
    if name is None:
        name = 'part'
    if not isinstance(name, str):
        raise ModelError('INVALID_ARGUMENT',
                         'STEP export name must be a string.')
    cleaned = ''.join(
        character if 32 <= ord(character) < 127 and character not in "'\\"
        else '_' for character in name)
    if len(cleaned) > _MAX_NAME:
        raise ModelError('INVALID_ARGUMENT',
                         f'STEP export name exceeds {_MAX_NAME} characters.')
    return cleaned or 'part'


# ---------------------------------------------------------------------------
# family classification
# ---------------------------------------------------------------------------

def _classify(shape):
    """Validate the supported-family gate and return the export family name."""
    if not isinstance(shape, dict):
        raise ModelError(
            'INVALID_TOPOLOGY',
            'STEP export expects a kernel shape object such as '
            '{"primitives": [...]}.')
    primitives = shape.get('primitives')
    if primitives is None and ('mesh' in shape or 'vertices' in shape):
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            'STEP export requires exact native solids; imported triangle '
            'meshes have no exact B-rep representation.',
            family='mesh', category='mesh')
    if not isinstance(primitives, (list, tuple)) or not primitives:
        raise ModelError('INVALID_TOPOLOGY',
                         'STEP export expects a nonempty primitives list.')
    kinds = []
    for primitive in primitives:
        if not isinstance(primitive, dict) or not isinstance(primitive.get('type'), str):
            raise ModelError(
                'INVALID_TOPOLOGY',
                'Every shape primitive must be an object with a string type.')
        kinds.append(primitive['type'])
    rejected = [kind for kind in kinds if kind not in _SUPPORTED_TYPES]
    if rejected:
        kind = rejected[0]
        category = _REJECTED_CATEGORIES.get(kind, 'unsupported_primitive')
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            f'STEP export supports exact box/polyhedron/prism planar solids '
            f'and cylinder/frustum/cone axial solids; primitive {kind!r} '
            f'belongs to the unsupported family {kind!r} '
            f'({category!r}).',
            family=kind, category=category, primitive=kind,
            supported=list(_SUPPORTED_TYPES))
    if len(primitives) > 1 and any(kind not in _PLANAR_TYPES for kind in kinds):
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            'STEP export combines multiple primitives only as non-overlapping '
            'planar cells; combined analytic solids require a general exact '
            'B-rep.',
            family='mixed_analytic_bodies', category='mixed_analytic_solids',
            primitives=sorted(set(kinds)))
    if len(primitives) == 1:
        return 'planar_brep' if kinds[0] in _PLANAR_TYPES else 'axial_solid'
    return 'planar_cell_union'


def supported(shape):
    """True when the primitive family gate accepts ``shape``.

    This is a cheap family test: ``text`` can still raise ``INVALID_TOPOLOGY``
    for malformed geometry or ``UNSUPPORTED_EXACT_OPERATION`` for coordinates
    without a finite decimal expansion.
    """
    try:
        _classify(shape)
    except ModelError:
        return False
    return True


def text_many(shapes, name='multi-body'):
    """Return exact STEP text for 1..64 independently supported native solids.

    Each body is exported as its own MANIFOLD_SOLID_BREP (a planar cell-union
    body may contribute several solids); bodies are written side by side in one
    ADVANCED_BREP_SHAPE_REPRESENTATION and are never Boolean-merged. Per-body
    vertex tables are isolated so touching bodies do not share VERTEX_POINT
    entities. Mixed planar and axial bodies and multiple axial bodies are all
    accepted as long as each body individually passes ``_classify``.
    """
    if not isinstance(shapes, (list, tuple)) or not 1 <= len(shapes) <= 64:
        raise ModelError('INVALID_ARGUMENT',
                         'STEP multi-body export needs 1..64 supported body shapes.')
    for shape in shapes:
        _classify(shape)
    export_name = _step_name(name)
    writer = _Writer('multi_body', export_name)
    writer.header(export_name)
    solids = []
    for index, shape in enumerate(shapes):
        topology = native_topology.describe(shape, f'body{index}')
        if not isinstance(topology, dict):
            raise ModelError('INVALID_TOPOLOGY',
                             'Native topology description is not an object.')
        writer._vertices = {}
        components = _Body(writer, topology).build()
        for faces in components:
            solids.append(writer.manifold_solid(export_name, writer.closed_shell(faces)))
    if not solids:
        raise ModelError('INVALID_TOPOLOGY',
                         'Native topology produced no exported shell.')
    writer.representation(solids)
    return writer.render()


def describe_support():
    """Static description of the STEP export scope (no geometry is evaluated)."""
    return {
        'api': "text(shape, name='part') -> str",
        'units': 'mm',
        'schema': _SCHEMA,
        'supportedPrimitives': list(_SUPPORTED_TYPES),
        'supportedFamilies': {
            'planar_brep': 'one box / polyhedron / prism solid',
            'planar_cell_union': 'multiple non-overlapping planar cells',
            'axial_solid': 'cylinder / frustum / cone, hollow cylinder with innerRadius',
        },
        'rejectedFamilies': dict(sorted(_REJECTED_CATEGORIES.items())),
        'entityMapping': {
            'vertex': 'VERTEX_POINT',
            'line': 'LINE + VECTOR + EDGE_CURVE',
            'circle': 'CIRCLE + EDGE_CURVE (closed seam vertex)',
            'plane': 'PLANE + ADVANCED_FACE',
            'cylinderSide': 'CYLINDRICAL_SURFACE + ADVANCED_FACE',
            'coneSide': 'CONICAL_SURFACE + ADVANCED_FACE',
            'bound': 'EDGE_LOOP + FACE_OUTER_BOUND / FACE_BOUND',
            'shell': 'CLOSED_SHELL',
            'solid': 'MANIFOLD_SOLID_BREP',
        },
        'exactness': 'coordinates/radii/directions must be finite decimals '
                     '(denominator 2**a * 5**b); the writer never rounds',
        'deterministic': True,
    }


# ---------------------------------------------------------------------------
# STEP writer
# ---------------------------------------------------------------------------

class _Writer:
    """Sequential STEP entity writer with shared point/vertex/direction tables."""

    def __init__(self, family, name):
        self.family = family
        self.name = name
        self.records = []
        self._next_id = 1
        self._points = {}
        self._directions = {}
        self._vertices = {}
        self.context = None
        self.definition_shape = None

    def _add(self, body):
        identifier = self._next_id
        self._next_id += 1
        self.records.append(f'#{identifier}={body};')
        return identifier

    def real(self, value, field):
        return _real(value, field, self.family)

    def point(self, coordinates, field):
        key = tuple(_exact_vector(coordinates, field))
        existing = self._points.get(key)
        if existing is not None:
            return existing
        values = ','.join(self.real(component, field) for component in key)
        identifier = self._add(f"CARTESIAN_POINT('',({values}))")
        self._points[key] = identifier
        return identifier

    def direction(self, ratios, field):
        key = tuple(_exact_vector(ratios, field))
        if not any(key):
            raise ModelError('INVALID_TOPOLOGY', f'{field} is a zero direction.')
        exact_unit = _unit_ratios(key)
        if exact_unit is not None:
            key = exact_unit
        existing = self._directions.get(key)
        if existing is not None:
            return existing
        values = ','.join(self.real(component, field) for component in key)
        identifier = self._add(f"DIRECTION('',({values}))")
        self._directions[key] = identifier
        return identifier

    def vector(self, ratios, field):
        direction = self.direction(ratios, field)
        return self._add(f"VECTOR('',#{direction},1.)")

    def axis2(self, location, axis, reference, field):
        axis_key = _exact_vector(axis, field + ' axis')
        reference_key = _exact_vector(reference, field + ' reference')
        if dot(axis_key, reference_key) != 0:
            raise ModelError('INVALID_TOPOLOGY',
                             f'{field} reference is not perpendicular to its axis.')
        location_id = self.point(location, field + ' location')
        axis_id = self.direction(axis_key, field + ' axis')
        reference_id = self.direction(reference_key, field + ' reference')
        return self._add(
            f"AXIS2_PLACEMENT_3D('',#{location_id},#{axis_id},#{reference_id})")

    def plane(self, location, axis, reference, field):
        placement = self.axis2(location, axis, reference, field)
        return self._add(f"PLANE('',#{placement})")

    def cylindrical_surface(self, location, axis, reference, radius, field):
        placement = self.axis2(location, axis, reference, field)
        return self._add(
            f"CYLINDRICAL_SURFACE('',#{placement},{self.real(radius, field + ' radius')})")

    def conical_surface(self, location, axis, reference, radius, semi_angle, field):
        placement = self.axis2(location, axis, reference, field)
        return self._add(
            f"CONICAL_SURFACE('',#{placement},{self.real(radius, field + ' radius')},"
            f"{_float_real(semi_angle, field + ' semi angle', self.family)})")

    def line(self, start, direction, field):
        point = self.point(start, field + ' point')
        vector = self.vector(direction, field + ' direction')
        return self._add(f"LINE('',#{point},#{vector})")

    def circle(self, center, normal, reference, radius, field):
        placement = self.axis2(center, normal, reference, field)
        return self._add(
            f"CIRCLE('',#{placement},{self.real(radius, field + ' radius')})")

    def vertex(self, coordinates, field):
        key = tuple(_exact_vector(coordinates, field))
        existing = self._vertices.get(key)
        if existing is not None:
            return existing
        point = self.point(key, field)
        identifier = self._add(f"VERTEX_POINT('',#{point})")
        self._vertices[key] = identifier
        return identifier

    def edge_curve(self, start_vertex, end_vertex, curve, field):
        return self._add(
            f"EDGE_CURVE('',#{start_vertex},#{end_vertex},#{curve},.T.)")

    def oriented_edge(self, edge_curve, orientation):
        sense = '.T.' if orientation else '.F.'
        return self._add(f"ORIENTED_EDGE('',*,*,#{edge_curve},{sense})")

    def edge_loop(self, oriented_edges):
        members = ','.join(f'#{identifier}' for identifier in oriented_edges)
        return self._add(f"EDGE_LOOP('',({members}))")

    def face_bound(self, loop, outer):
        kind = 'FACE_OUTER_BOUND' if outer else 'FACE_BOUND'
        return self._add(f"{kind}('',#{loop},.T.)")

    def advanced_face(self, bounds, surface, same_sense):
        members = ','.join(f'#{identifier}' for identifier in bounds)
        sense = '.T.' if same_sense else '.F.'
        return self._add(f"ADVANCED_FACE('',({members}),#{surface},{sense})")

    def closed_shell(self, faces):
        members = ','.join(f'#{identifier}' for identifier in faces)
        return self._add(f"CLOSED_SHELL('',({members}))")

    def manifold_solid(self, name, shell):
        return self._add(f"MANIFOLD_SOLID_BREP('{name}',#{shell})")

    def header(self, name):
        application = self._add(
            "APPLICATION_CONTEXT('core data for automotive mechanical design processes')")
        self._add(
            f"APPLICATION_PROTOCOL_DEFINITION('international standard',"
            f"'automotive_design',2000,#{application})")
        product_context = self._add(
            f"PRODUCT_CONTEXT('',#{application},'mechanical')")
        product = self._add(
            f"PRODUCT('{name}','{name}','{name}',(#{product_context}))")
        formation = self._add(
            f"PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE('','',"
            f"#{product},.NOT_KNOWN.)")
        definition_context = self._add(
            f"PRODUCT_DEFINITION_CONTEXT('part definition',#{application},'design')")
        definition = self._add(
            f"PRODUCT_DEFINITION('design','',#{formation},#{definition_context})")
        self.definition_shape = self._add(
            f"PRODUCT_DEFINITION_SHAPE('','',#{definition})")
        length_unit = self._add(
            "(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
        angle_unit = self._add(
            "(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
        solid_angle_unit = self._add(
            "(NAMED_UNIT(*)SOLID_ANGLE_UNIT()SI_UNIT($,.STERADIAN.))")
        uncertainty = self._add(
            f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-07),"
            f"#{length_unit},'distance_accuracy_value','confusion accuracy')")
        self.context = self._add(
            f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)"
            f"GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{uncertainty}))"
            f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{length_unit},#{angle_unit},"
            f"#{solid_angle_unit}))REPRESENTATION_CONTEXT('',''))")

    def representation(self, solids):
        items = ','.join(f'#{solid}' for solid in solids)
        shape = self._add(
            f"ADVANCED_BREP_SHAPE_REPRESENTATION('{self.name}',({items}),"
            f"#{self.context})")
        self._add(
            f"SHAPE_DEFINITION_REPRESENTATION(#{self.definition_shape},#{shape})")

    def render(self):
        """Join the document and verify every ``#id`` reference is defined."""
        defined = set(range(1, self._next_id))
        if len(self.records) != len(defined):
            raise ModelError('INVALID_TOPOLOGY',
                             'STEP entity numbering is inconsistent.')
        for record in self.records:
            # Strip string literals so a product name containing '#' cannot be
            # mistaken for an entity reference.
            literal_free = re.sub(r"'[^']*'", "''", record)
            for reference in re.finditer(r'#(\d+)', literal_free):
                if int(reference.group(1)) not in defined:
                    raise ModelError(
                        'INVALID_TOPOLOGY',
                        'STEP output references an undefined entity.',
                        reference=reference.group(0))
        lines = [
            'ISO-10303-21;',
            'HEADER;',
            "FILE_DESCRIPTION(('T3D-Builder exact native solid'),'2;1');",
            f"FILE_NAME('{self.name}','{_TIMESTAMP}',('T3D-Builder'),"
            f"('T3D-Builder'),'T3D-Builder exact kernel','T3D-Builder','');",
            f"FILE_SCHEMA(('{_SCHEMA}'));",
            'ENDSEC;',
            'DATA;',
            *self.records,
            'ENDSEC;',
            'END-ISO-10303-21;',
        ]
        return '\n'.join(lines)


# ---------------------------------------------------------------------------
# native topology -> STEP body
# ---------------------------------------------------------------------------

class _Body:
    """Translate one ``native_topology.describe`` result into STEP entities."""

    def __init__(self, writer, topology):
        self.writer = writer
        self.topology = topology
        self.edges = {}
        self.line_by_pair = {}
        self.usage = {}
        self.faces = []
        self.native_face_ids = []

    # -- shared helpers -----------------------------------------------------

    def _choose_reference(self, candidates, normal, field):
        """First exactly decimal candidate direction perpendicular to normal."""
        for candidate in candidates:
            if candidate is None or not any(candidate):
                continue
            if dot(normal, candidate) != 0:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{field} candidate is not perpendicular to the normal.')
            if all(_terminating_decimal(component) is not None
                   for component in candidate):
                return candidate
        text = '; '.join(','.join(_q_text(component) for component in candidate)
                         for candidate in candidates if candidate is not None)
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            f'{field} cannot be written as an exact finite decimal direction '
            f'({text}); exact STEP export never rounds.',
            family=self.writer.family, field=field)

    def _loop(self, uses, label, owner, allow_repeated=False):
        """Create an EDGE_LOOP, verify closure and record edge usage."""
        seen = set()
        first_start = None
        cursor = None
        for key, orientation in uses:
            info = self.edges.get(key)
            if info is None:
                raise ModelError('INVALID_TOPOLOGY',
                                 f'{label} references an unknown edge.')
            if not allow_repeated and key in seen:
                raise ModelError('INVALID_TOPOLOGY',
                                 f'{label} repeats an edge.')
            seen.add(key)
            start, end = info['start'], info['end']
            if not orientation:
                start, end = end, start
            if first_start is None:
                first_start = start
            elif start != cursor:
                raise ModelError('INVALID_TOPOLOGY',
                                 f'{label} is not a closed edge loop.')
            cursor = end
            self.usage.setdefault(key, []).append((bool(orientation), owner))
        if cursor != first_start:
            raise ModelError('INVALID_TOPOLOGY',
                             f'{label} is not a closed edge loop.')
        oriented = [self.writer.oriented_edge(self.edges[key]['edge'], orientation)
                    for key, orientation in uses]
        return self.writer.edge_loop(oriented)

    def _append_face(self, bounds, surface, same_sense):
        self.faces.append(self.writer.advanced_face(bounds, surface, same_sense))

    # -- pass 1: native vertices and edges ---------------------------------

    def _native_vertices(self):
        vertices = self.topology.get('vertices')
        if vertices is None:
            vertices = []
        if not isinstance(vertices, (list, tuple)):
            raise ModelError('INVALID_TOPOLOGY',
                             'Native topology has an invalid vertex list.')
        for vertex in vertices:
            if not isinstance(vertex, dict):
                raise ModelError('INVALID_TOPOLOGY',
                                 'Native vertex is not an object.')
            geometry = vertex.get('geometry') or {}
            point = vertex.get('point', geometry.get('point'))
            self.writer.vertex(point, 'vertex coordinate')

    def _line_edge(self, geometry):
        start = _exact_vector(geometry.get('start'), 'line edge start')
        end = _exact_vector(geometry.get('end'), 'line edge end')
        if start == end:
            raise ModelError('INVALID_TOPOLOGY',
                             'Native line edge has zero length.')
        start_vertex = self.writer.vertex(start, 'line edge vertex')
        end_vertex = self.writer.vertex(end, 'line edge vertex')
        curve = self.writer.line(start, sub(end, start), 'line edge')
        edge_curve = self.writer.edge_curve(start_vertex, end_vertex, curve,
                                            'line edge')
        return {'kind': 'line', 'start': start, 'end': end,
                'edge': edge_curve, 'center': None, 'radius': None,
                'normal': None, 'reference': None}

    def _circle_edge(self, geometry):
        center = _exact_vector(geometry.get('center'), 'circle center')
        radius = _exact_scalar(geometry.get('radius'), 'circle radius')
        normal = _exact_vector(geometry.get('normal'), 'circle normal')
        if radius <= 0:
            raise ModelError('INVALID_TOPOLOGY',
                             'Native circle edge has a nonpositive radius.')
        candidates = []
        for name in ('xAxis', 'yAxis'):
            value = geometry.get(name)
            if value is not None:
                candidates.append(_exact_vector(value, 'circle ' + name))
        reference = self._choose_reference(candidates, normal,
                                           'circle reference direction')
        seam = add(center, mul(reference, radius))
        seam_vertex = self.writer.vertex(seam, 'circle seam vertex')
        curve = self.writer.circle(center, normal, reference, radius, 'circle')
        edge_curve = self.writer.edge_curve(seam_vertex, seam_vertex, curve,
                                            'circle edge')
        return {'kind': 'circle', 'start': seam, 'end': seam,
                'edge': edge_curve, 'center': center, 'radius': radius,
                'normal': normal, 'reference': reference}

    def _native_edges(self):
        edges = self.topology.get('edges')
        if not isinstance(edges, (list, tuple)) or not edges:
            raise ModelError('INVALID_TOPOLOGY',
                             'A closed shell needs native edge topology.')
        for edge in edges:
            if not isinstance(edge, dict) or not isinstance(edge.get('id'), str) \
                    or not edge['id']:
                raise ModelError('INVALID_TOPOLOGY',
                                 'Native edge has no stable identifier.')
            key = edge['id']
            if key in self.edges:
                raise ModelError('INVALID_TOPOLOGY',
                                 'Native edge identifiers are not unique.')
            geometry = edge.get('geometry') or {}
            kind = geometry.get('type')
            if kind == 'line':
                info = self._line_edge(geometry)
            elif kind == 'circle':
                info = self._circle_edge(geometry)
            else:
                raise ModelError(
                    'UNSUPPORTED_EXACT_OPERATION',
                    f'STEP export supports line and circle edges only; native '
                    f'edge geometry {kind!r} is unsupported.',
                    family=self.writer.family, edge=key, geometry=kind)
            self.edges[key] = info
            if kind == 'line':
                pair = tuple(sorted((info['start'], info['end'])))
                if pair in self.line_by_pair:
                    raise ModelError('INVALID_TOPOLOGY',
                                     'Two native edges share the same segment.')
                self.line_by_pair[pair] = key

    # -- pass 2: faces ------------------------------------------------------

    def _planar_face(self, face, geometry, edge_ids):
        boundary = geometry.get('boundary')
        if not isinstance(boundary, (list, tuple)) or len(boundary) < 3:
            raise ModelError('INVALID_TOPOLOGY',
                             'Planar face needs a 3+ vertex boundary.')
        polygon = [_exact_vector(point, 'face boundary vertex')
                   for point in boundary]
        normal = _newell(polygon)
        if not any(normal):
            raise ModelError('INVALID_TOPOLOGY',
                             'Planar face boundary has zero area.')
        count = len(polygon)
        for index in range(count):
            direction = sub(polygon[(index + 1) % count], polygon[index])
            if not any(direction):
                raise ModelError('INVALID_TOPOLOGY',
                                 'Planar face boundary has a zero-length edge.')
            if dot(normal, direction) != 0:
                raise ModelError('INVALID_TOPOLOGY',
                                 'Face boundary is not exactly planar.')
        if len(edge_ids) != count:
            raise ModelError(
                'INVALID_TOPOLOGY',
                'Planar face edge count disagrees with its boundary polygon.')
        uses = []
        used = set()
        for index in range(count):
            start = polygon[index]
            end = polygon[(index + 1) % count]
            key = self.line_by_pair.get(tuple(sorted((start, end))))
            if key is None:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'A planar face boundary edge is missing from the native '
                    'edge list.')
            info = self.edges[key]
            if info['start'] == start and info['end'] == end:
                orientation = True
            elif info['start'] == end and info['end'] == start:
                orientation = False
            else:
                raise ModelError('INVALID_TOPOLOGY',
                                 'A planar face edge has unexpected endpoints.')
            uses.append((key, orientation))
            used.add(key)
        if used != set(edge_ids):
            raise ModelError(
                'INVALID_TOPOLOGY',
                'A planar face edge list disagrees with its boundary polygon.')
        loop = self._loop(uses, 'planar face boundary', face['id'])
        surface = self.writer.plane(polygon[0], normal,
                                    sub(polygon[1], polygon[0]), 'face plane')
        self._append_face([self.writer.face_bound(loop, True)], surface, True)

    def _cap_face(self, face, geometry, edge_ids):
        origin = _exact_vector(geometry.get('origin'), 'cap center')
        normal = _exact_vector(geometry.get('normal'), 'cap normal')
        outer_radius = _exact_scalar(geometry.get('outerRadius'),
                                     'cap outer radius')
        inner_radius = _exact_scalar(geometry.get('innerRadius', 0),
                                     'cap inner radius')
        if outer_radius <= 0:
            raise ModelError('INVALID_TOPOLOGY',
                             'Axial cap needs a positive outer radius.')
        if inner_radius < 0 or inner_radius >= outer_radius:
            raise ModelError('INVALID_TOPOLOGY',
                             'Axial cap inner radius must be below the outer radius.')
        candidates = []
        for name in ('xAxis', 'yAxis'):
            value = geometry.get(name)
            if value is not None:
                candidates.append(_exact_vector(value, 'cap ' + name))
        reference = self._choose_reference(candidates, normal,
                                           'cap plane reference direction')
        outer = None
        inner = None
        for key in edge_ids:
            info = self.edges.get(key)
            if info is None or info['kind'] != 'circle':
                raise ModelError('INVALID_TOPOLOGY',
                                 'Cap face boundary is not a native circle edge.')
            if info['radius'] == outer_radius and outer is None:
                outer = (key, info)
            elif inner_radius and info['radius'] == inner_radius and inner is None:
                inner = (key, info)
            else:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'Cap circular edge radius does not match the cap surface.')
        if outer is None:
            raise ModelError('INVALID_TOPOLOGY',
                             'Cap face is missing its outer circular edge.')
        if inner_radius and inner is None:
            raise ModelError('INVALID_TOPOLOGY',
                             'Hollow cap face is missing its inner circular edge.')
        bounds = []
        entries = [(outer, True)]
        if inner is not None:
            entries.append((inner, False))
        for (key, info), is_outer in entries:
            alignment = dot(normal, info['normal'])
            if alignment == 0:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'Cap surface normal is parallel to the cap plane.')
            orientation = alignment > 0
            if not is_outer:
                orientation = not orientation
            loop = self._loop([(key, orientation)], 'cap boundary', face['id'])
            bounds.append(self.writer.face_bound(loop, is_outer))
        surface = self.writer.plane(origin, normal, reference, 'cap plane')
        self._append_face(bounds, surface, True)

    def _side_face(self, face, geometry, edge_ids):
        start = _exact_vector(geometry.get('start'), 'axial side start')
        end = _exact_vector(geometry.get('end'), 'axial side end')
        axis = _exact_vector(geometry.get('axis'), 'axial side axis')
        radius = _exact_scalar(geometry.get('radius'), 'axial side radius')
        end_radius = _exact_scalar(geometry.get('endRadius'),
                                   'axial side end radius')
        height = _exact_scalar(geometry.get('height'), 'axial side height')
        orientation_name = geometry.get('orientation')
        if orientation_name not in ('outward', 'inward'):
            raise ModelError('INVALID_TOPOLOGY',
                             'Axial side face needs an outward/inward orientation.')
        if radius < 0 or end_radius < 0 or height <= 0:
            raise ModelError('INVALID_TOPOLOGY',
                             'Axial side radii/height must be positive.')
        kind = geometry.get('type')
        if kind == 'cylinder' and radius != end_radius:
            raise ModelError('INVALID_TOPOLOGY',
                             'Cylinder side face has unequal end radii.')
        if kind == 'cone' and radius == end_radius:
            raise ModelError('INVALID_TOPOLOGY',
                             'Cone side face has equal end radii.')
        candidates = []
        for name in ('xAxis', 'yAxis'):
            value = geometry.get(name)
            if value is not None:
                candidates.append(_exact_vector(value, 'side ' + name))
        reference = self._choose_reference(candidates, axis,
                                           'side surface reference direction')
        bottom = None
        top = None
        for key in edge_ids:
            info = self.edges.get(key)
            if info is None or info['kind'] != 'circle':
                raise ModelError('INVALID_TOPOLOGY',
                                 'Axial side boundary is not a native circle edge.')
            if info['center'] == start:
                if bottom is not None:
                    raise ModelError('INVALID_TOPOLOGY',
                                     'Axial side face repeats its bottom circle.')
                bottom = (key, info)
            elif info['center'] == end:
                if top is not None:
                    raise ModelError('INVALID_TOPOLOGY',
                                     'Axial side face repeats its top circle.')
                top = (key, info)
            else:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'Axial side circle is not centered on a side end point.')
        if radius > 0 and bottom is None:
            raise ModelError('INVALID_TOPOLOGY',
                             'Axial side face is missing its bottom circle.')
        if radius == 0 and bottom is not None:
            raise ModelError('INVALID_TOPOLOGY',
                             'Axial side face has a circle at an apex end.')
        if end_radius > 0 and top is None:
            raise ModelError('INVALID_TOPOLOGY',
                             'Axial side face is missing its top circle.')
        if end_radius == 0 and top is not None:
            raise ModelError('INVALID_TOPOLOGY',
                             'Axial side face has a circle at an apex end.')
        if bottom is not None and bottom[1]['radius'] != radius:
            raise ModelError('INVALID_TOPOLOGY',
                             'Axial side bottom circle radius mismatch.')
        if top is not None and top[1]['radius'] != end_radius:
            raise ModelError('INVALID_TOPOLOGY',
                             'Axial side top circle radius mismatch.')
        bottom_seam = bottom[1]['start'] if bottom is not None else start
        top_seam = top[1]['start'] if top is not None else end
        if bottom_seam == top_seam:
            raise ModelError('INVALID_TOPOLOGY',
                             'Axial side seam degenerates to a point.')
        seam_start = self.writer.vertex(bottom_seam, 'side seam vertex')
        seam_end = self.writer.vertex(top_seam, 'side seam vertex')
        seam_curve = self.writer.line(bottom_seam, sub(top_seam, bottom_seam),
                                      'side seam')
        seam_edge = self.writer.edge_curve(seam_start, seam_end, seam_curve,
                                           'side seam edge')
        seam_key = 'seam:' + face['id']
        if seam_key in self.edges:
            raise ModelError('INVALID_TOPOLOGY',
                             'Duplicate auxiliary side seam identifier.')
        self.edges[seam_key] = {'kind': 'line', 'start': bottom_seam,
                                'end': top_seam, 'edge': seam_edge,
                                'center': None, 'radius': None,
                                'normal': None, 'reference': None}
        outward = orientation_name == 'outward'
        uses = [(seam_key, False)]
        if bottom is not None:
            uses.append((bottom[0], outward))
        uses.append((seam_key, True))
        if top is not None:
            uses.append((top[0], not outward))
        loop = self._loop(uses, 'axial side boundary', face['id'],
                          allow_repeated=True)
        if radius == end_radius:
            surface = self.writer.cylindrical_surface(
                start, axis, reference, radius, 'side surface')
            same_sense = outward
        else:
            # Keep the canonical positive CONICAL_SURFACE semi angle: put the
            # placement on the smaller-radius end with the placement axis
            # pointing towards increasing radius.  The surface's natural normal
            # is then outward, matching the outward axial side face.
            if radius < end_radius:
                location, surface_axis = start, axis
                base_radius, rise = radius, end_radius - radius
            else:
                location, surface_axis = end, mul(axis, -1)
                base_radius, rise = end_radius, radius - end_radius
            semi_angle = math.atan(float(rise / height))
            # math.atan can round an extreme taper to exactly pi/2, which would
            # violate conical_surface's semi-angle domain; keep it strictly
            # inside (-pi/2, pi/2) deterministically.
            if semi_angle >= math.pi / 2:
                semi_angle = math.nextafter(math.pi / 2, 0.0)
            surface = self.writer.conical_surface(
                location, surface_axis, reference, base_radius, semi_angle,
                'side surface')
            same_sense = outward
        self._append_face([self.writer.face_bound(loop, True)], surface,
                          same_sense)

    def _native_faces(self):
        faces = self.topology.get('faces')
        if not isinstance(faces, (list, tuple)) or not faces:
            raise ModelError('INVALID_TOPOLOGY',
                             'A closed solid needs at least one native face.')
        seen = set()
        for face in faces:
            if not isinstance(face, dict) or not isinstance(face.get('id'), str) \
                    or not face['id']:
                raise ModelError('INVALID_TOPOLOGY',
                                 'Native face has no stable identifier.')
            if face['id'] in seen:
                raise ModelError('INVALID_TOPOLOGY',
                                 'Native face identifiers are not unique.')
            seen.add(face['id'])
            self.native_face_ids.append(face['id'])
            edge_ids = face.get('edgeIds')
            if not isinstance(edge_ids, list):
                raise ModelError('INVALID_TOPOLOGY',
                                 'Native face has no edgeIds list.')
            geometry = face.get('geometry') or {}
            kind = geometry.get('type')
            if kind == 'plane':
                if 'boundary' in geometry:
                    self._planar_face(face, geometry, edge_ids)
                elif 'outerRadius' in geometry:
                    self._cap_face(face, geometry, edge_ids)
                else:
                    raise ModelError(
                        'UNSUPPORTED_EXACT_OPERATION',
                        'STEP export supports plane faces with an exact '
                        'boundary or an axial cap radius only.',
                        family=self.writer.family, face=face['id'])
            elif kind in ('cylinder', 'cone'):
                self._side_face(face, geometry, edge_ids)
            else:
                raise ModelError(
                    'UNSUPPORTED_EXACT_OPERATION',
                    f'STEP export supports plane, cylindrical and conical '
                    f'faces only; native face geometry {kind!r} is unsupported.',
                    family=self.writer.family, face=face['id'], geometry=kind)

    def build(self):
        """Translate vertices, edges and faces, verify closure, group components."""
        self._native_vertices()
        self._native_edges()
        self._native_faces()
        self._check_closed()
        return self._components()

    def _components(self):
        """Group exported faces into edge-connected shells, in creation order."""
        if len(self.native_face_ids) != len(self.faces):
            raise ModelError('INVALID_TOPOLOGY',
                             'Not every native face was exported.')
        parent = {face_id: face_id for face_id in self.native_face_ids}

        def root(face_id):
            while parent[face_id] != face_id:
                parent[face_id] = parent[parent[face_id]]
                face_id = parent[face_id]
            return face_id

        for key in self.usage:
            owners = {owner for _, owner in self.usage[key]}
            if len(owners) == 2:
                first, second = sorted(owners)
                first_root, second_root = root(first), root(second)
                if first_root != second_root:
                    parent[second_root] = first_root
        components = []
        by_root = {}
        for native_id, advanced_id in zip(self.native_face_ids, self.faces):
            component_root = root(native_id)
            component = by_root.get(component_root)
            if component is None:
                component = []
                by_root[component_root] = component
                components.append(component)
            component.append(advanced_id)
        if not components:
            raise ModelError('INVALID_TOPOLOGY',
                             'Native topology produced no exported shell.')
        return components

    def _check_closed(self):
        expected = self.topology.get('faces')
        if not isinstance(expected, (list, tuple)):
            raise ModelError('INVALID_TOPOLOGY',
                             'Native topology has no face list.')
        if len(self.faces) != len(expected):
            raise ModelError('INVALID_TOPOLOGY',
                             'Not every native face was exported.')
        for key in self.edges:
            uses = self.usage.get(key, [])
            if len(uses) != 2:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'Exported edge is used {len(uses)} times; a closed '
                    f'manifold shell requires exactly two opposite uses.',
                    edge=key, uses=len(uses))
            if uses[0][0] == uses[1][0]:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'Exported edge is used twice in the same direction.',
                    edge=key)
        for edge in self.topology.get('edges') or []:
            key = edge.get('id') if isinstance(edge, dict) else None
            if key not in self.usage:
                raise ModelError('INVALID_TOPOLOGY',
                                 'A native edge is missing from the exported shell.')
            owners = {owner for _, owner in self.usage[key]}
            if len(owners) != 2:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'A native edge is not shared by exactly two distinct '
                    'faces.', edge=key)


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def text(shape, name='part'):
    """Return exact ISO 10303-21 STEP text for one supported native solid body.

    ``shape`` is the kernel representation ``{'primitives': [...]}`` in part
    coordinates (mm); ``name`` labels the product/solid.  The result starts
    with ``ISO-10303-21;`` and ends with ``END-ISO-10303-21;`` without a
    trailing newline.  Raises ``sketch.ModelError`` for unsupported families,
    non-terminating coordinates (``UNSUPPORTED_EXACT_OPERATION``), invalid
    topology (``INVALID_TOPOLOGY``) or invalid arguments.
    """
    family = _classify(shape)
    export_name = _step_name(name)
    topology = native_topology.describe(shape, 'body')
    if not isinstance(topology, dict):
        raise ModelError('INVALID_TOPOLOGY',
                         'Native topology description is not an object.')
    writer = _Writer(family, export_name)
    writer.header(export_name)
    body = _Body(writer, topology)
    components = body.build()
    solids = [writer.manifold_solid(export_name, writer.closed_shell(faces))
              for faces in components]
    writer.representation(solids)
    return writer.render()
