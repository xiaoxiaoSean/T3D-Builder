"""Exact IGES 5.3 export for the supported native solid families.

Scope
-----
``text(shape, name='part')`` exports one kernel body ``{'primitives': [...]}``
as an ASCII IGES 5.3 (ANSI/ASME Y14.26M-1989) exchange file in part
coordinates (millimetre):

* planar B-rep solids built from one ``box`` / ``polyhedron`` / ``prism``;
* planar cell unions built from multiple non-overlapping ``box`` /
  ``polyhedron`` / ``prism`` cells (the native cell decomposition);
* axial solids ``cylinder`` / ``frustum`` / ``cone`` including a hollow
  ``cylinder`` with a positive ``innerRadius``.

A planar cell union whose cells form several edge-disconnected components is
exported as one 186 Manifold Solid B-rep Object per component, all in the single
file; there is no IGES assembly wrapper.

Every exported body is described by ``native_topology.describe(shape, 'body')``;
the native face/edge/vertex/typed-geometry output is the single source of truth.
The writer does not re-derive topology and never invents fillets,
approximations or meshes.  The representation is deliberately rebuilt from the
native exact topology instead of being copied from ``step_exchange`` output.

File structure
--------------
The file follows the mandatory IGES section order:

* Start section (S)     - one ASCII comment record;
* Global section (G)    - parameter delimiter ',', record delimiter ';',
                          millimetre units (parameter 14 = 2, unit name "MM"),
                          model space scale 1.0, IGES version flag 11 (5.3),
                          deterministic fixed date/time and author strings;
* Directory Entry (D)   - two fixed 80-column records per entity with
                          right-justified 8-column fields, the four 2-digit
                          status sub-fields and the 7-digit sequence number;
* Parameter Data (P)    - free-format parameter records, 64 data columns,
                          blank column 65, 7-digit first-DE-record pointer in
                          columns 66-72, 'P' in column 73 and the 7-digit
                          P-record sequence number in columns 74-80;
* Terminate (T)         - the exact S/G/D/P record counts and the T record.

Records are separated by LF only (never CR), all records are exactly 80 ASCII
characters wide and the file ends after the Terminate record with a LF.

Entity mapping
--------------
    native planar face            -> 190 Plane Surface (form 1, point + normal
                                     + reference direction) + 510 Face
    native axial cap face         -> 190 Plane Surface (form 1) + 510 Face
    cylinder side face            -> 192 Right Circular Cylinder (form 1)
                                     + 510 Face
    cone / frustum side face      -> 194 Right Circular Cone (form 1,
                                     semi angle in degrees) + 510 Face
    native line edge              -> 110 Line
    native circle edge            -> 100 Circular Arc (form 0) whose local
                                     XY-coordinates are placed in model space
                                     by a 124 Transformation Matrix
    auxiliary axial seam edge     -> 110 Line (closing the periodic side face
                                     loop exactly like an OCCT seam)
    native / seam vertex          -> 502 Vertex List entry
    edge                          -> 504 Edge List entry (curve + start/end
                                     vertex list indices)
    face boundary                 -> 508 Loop (model-space curve edges, zero
                                     parameter-space trimming curves)
    face                          -> 510 Face
    closed shell                  -> 514 Shell (form 1)
    solid                         -> 186 Manifold Solid B-rep Object (form 0)
    surface support geometry      -> 116 Point, 123 Direction
    curve placement               -> 124 Transformation Matrix (form 0)

Every reference emitted in a Directory Entry or Parameter Data record points to
the first directory-entry record number of the referenced entity
(``2 * entity_index + 1``), as required by IGES.

Orientation convention
----------------------
The native boundary is outward oriented.  The IGES shell carries, for each
face, the same orientation flag OCCT writes for B-rep exchange: 1 when the
face material normal agrees with the natural normal of the underlying analytic
surface (planar faces, both caps, external side faces) and 0 when it is
opposite (the inner wall of a hollow cylinder).  The 186 object's shell
orientation flag is 1.

Loops are written counter-clockwise about the *natural surface normal* when the
loop is viewed from outside the surface, exactly as an OCCT FORWARD face is
described, and the shell flag performs the material-side reversal for inward
faces:

* planar faces are a single loop following the native outward boundary;
* caps are the outer circular loop counter-clockwise plus, for a hollow cap,
  the inner circular loop clockwise about the cap normal;
* axial side faces use the standard periodic-surface seam loop: the two
  circular bounds plus one auxiliary generator line traversed twice, once in
  each direction.  A cone with an apex uses the generator from the apex to the
  circular bound, so its loop is the circle edge plus the seam edge used twice;
* full circles have no native seam vertex, so the circular arc start point is
  the deterministic seam vertex ``center + radius * referenceDirection`` with
  ``start == end`` (form 0 closed circular arc).  The 124 placement maps the
  local arc plane to the model-space circle plane using the native right-handed
  frame ``(referenceDirection, normal x referenceDirection, normal)``.

Exactness
---------
All emitted coordinates, radii, direction ratios and transformation-matrix
entries are exact terminating decimals of the form ``numerator / (2**a *
5**b)``.  The writer never rounds: any value without a finite decimal expansion
raises ``UNSUPPORTED_EXACT_OPERATION``.  Internal arithmetic uses
``fractions.Fraction`` only and floats never enter a coordinate, radius or
direction.

One IGES parameter is inherently not a rational number: the 194 Right Circular
Cone semi angle is a REAL plane angle (and IGES stores it in degrees, unlike
STEP's radians).  Every coordinate and radius stays exact; the semi angle is
written as the deterministic shortest round-trip decimal of the true angle of
the exact rational taper.  This is the single approximating parameter and it is
documented here; no geometry is rounded.

Failure modes (all raise ``sketch.ModelError``)
-----------------------------------------------
* ``UNSUPPORTED_EXACT_OPERATION`` with ``family`` / ``primitive`` / ``category``
  details for ellipsoid, torus, capsule, parallel_loft, polygon_revolve,
  torus_sector, affine_solid, graph_solid, curve_prism, rounded_box,
  elliptic_rounded_box, surface_shell (open or sewn shell), exact_surface and
  imported triangle meshes, and for mixed analytic solids that need a general
  exact B-rep;
* ``UNSUPPORTED_EXACT_OPERATION`` with ``family`` / ``field`` / ``value``
  details when an emitted coordinate, radius, direction component or circle
  placement direction has no finite decimal expansion;
* ``INVALID_TOPOLOGY`` for malformed or inconsistent native topology, open
  shells, non-manifold edge incidence, a face boundary that is not exactly
  planar, an edge not shared by exactly two faces, etc.;
* ``INVALID_ARGUMENT`` for a non-string or oversized export name.

Fidelity limits
---------------
* The file is a watertight exact B-rep in IGES 5.3 topological form
  (186/514/510/508/504/502).  Parameter-space (u,v) trimming curves are
  deliberately omitted (zero parameter curves per loop edge); the loops carry
  the exact model-space curves that lie on each analytic surface, and readers
  that need pcurves project them onto the surface (as OCCT does).  Some
  translators that require explicit parameter-space bounds can therefore see a
  face without an explicit trim in the surface parameter plane.
* The 194 semi angle is the only non-rational parameter (see above).
* IGES has no notion of a native feature history or CSG tree; the file is a
  boundary representation only.
* Multiple disconnected planar cells become multiple 186 objects in one file;
  readers that expect exactly one solid per file must combine them.
* The Start/Global author, date and product identification strings are fixed
  deterministic values, not user or clock dependent.

Worker integration (documented here, implemented elsewhere)
------------------------------------------------------------
``export_model`` should branch on ``format == 'iges'`` analogously to the STEP
branch: require exactly one native solid selection, accept part coordinates and
(exactly one) assembly occurrence coordinates through the same exact rigid
transform helper, then write ``iges_exchange.text(shape, name=pid).encode(
'ascii')`` to the target path and return
``{'exported': True, 'format': 'iges', 'approximate': False, 'units': 'mm',
'bodyId': pid, 'coordinates': coordinates}``.  ``supported(shape)`` can gate
the dialog/selection without evaluating geometry.

Determinism
-----------
Entity ids are allocated in creation order, geometry support entities are
deduplicated by exact value, and the document timestamp is fixed, so the same
input always produces exactly the same text.  The one platform-dependent value
is the ``math.atan`` / ``math.degrees`` based semi angle in the last bit, as in
the STEP exporter.
"""

import math

from sketch import ModelError, Q, add, cross, dot, mul, sub


__all__ = ['text', 'supported', 'describe_support']


_MAX_NAME = 64
_LINE_WIDTH = 80
_START_TEXT = 'T3D-Builder exact IGES 5.3 export of one native solid body'
_SYSTEM_ID = 'T3D-Builder'
_PREPROCESSOR_VERSION = 'T3D-Builder exact IGES 5.3 writer'
_AUTHOR = 'T3D-Builder'
_ORGANIZATION = 'T3D-Builder'
_TIMESTAMP = '000101.000000'
_MIN_RESOLUTION = '1.E-06'
_UNIT_FLAG = 2
_UNIT_NAME = '2HMM'
_IGES_VERSION_FLAG = 11
_MODEL_SPACE_SCALE = '1.0'
_NUMBER_OF_LINE_WEIGHTS = '1'
_MAXIMUM_LINE_WEIGHT = '0.0'
_DRAFTING_STANDARD = '0'

_SUPPORTED_TYPES = ('box', 'cone', 'cylinder', 'frustum', 'polyhedron', 'prism')
_PLANAR_TYPES = frozenset(('box', 'polyhedron', 'prism'))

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

# Directory Entry status numbers are four independent 2-digit sub-fields:
# blank status, subordinate entity switch, entity use flag, hierarchy.
_STATUS_NONE = (0, 0, 0, 0)
_STATUS_SUBORDINATE = (0, 1, 0, 0)
_STATUS_EDGE_LIST = (0, 1, 0, 1)
_STATUS_DIRECTION = (0, 1, 2, 0)

_EMPTY_FIELD = ' ' * 8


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


def _real_text(value, field, family):
    """Exact IGES REAL text for one rational; never rounds."""
    q = _exact_scalar(value, field)
    text = _terminating_decimal(q)
    if text is None:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            f'{field} has no finite decimal expansion ({_q_text(q)}); '
            'exact IGES export never rounds.',
            family=family, field=field, value=_q_text(q))
    if 'E' in text or 'e' in text:
        return text
    return text if '.' in text else text + '.'


def _angle_degrees_text(radians, field, family):
    """Deterministic IGES REAL text (degrees) for the one non-rational angle."""
    if not math.isfinite(radians):
        raise ModelError('INVALID_TOPOLOGY', f'{field} is not finite.',
                         family=family, field=field)
    degrees = math.degrees(radians)
    text = repr(degrees)
    lowered = text.lower()
    if 'e' in lowered:
        mantissa, exponent = lowered.split('e')
        if '.' not in mantissa:
            mantissa += '.'
        return mantissa.upper() + 'E' + exponent
    return text if '.' in text else text + '.'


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


def _hollerith(text):
    """IGES Hollerith constant for a sanitized ASCII string."""
    return f'{len(text)}H{text}'


def _coordinate_text(value):
    """Exact REAL text for one nonnegative rational model coordinate."""
    text = _terminating_decimal(Q(value))
    if text is None:
        return '0.'
    return text if '.' in text else text + '.'


def _wrap_parameter_text(text, width):
    """Split free-format parameter text into records of at most ``width`` chars.

    Breaks are placed after parameter delimiters whenever possible; a single
    parameter longer than one record is continued across records, which IGES
    parameter data explicitly permits (the data is one continuous character
    stream).
    """
    lines = []
    start = 0
    length = len(text)
    while length - start > width:
        limit = start + width
        # Keep the cut strictly before the width boundary: a delimiter at
        # ``limit`` itself would make the chunk width+1 and break the 80-column
        # record contract. Python's end index is exclusive, so search to limit.
        cut = text.rfind(',', start + 1, limit)
        if cut <= start:
            cut = limit
        else:
            cut += 1
        lines.append(text[start:cut])
        start = cut
    lines.append(text[start:])
    return lines


def _iges_name(name):
    """Printable ASCII IGES name; deterministic and free of param delimiters."""
    if name is None:
        name = 'part'
    if not isinstance(name, str):
        raise ModelError('INVALID_ARGUMENT',
                         'IGES export name must be a string.')
    cleaned = ''.join(
        character if 32 <= ord(character) < 127 and character not in ",;'\\"
        else '_' for character in name)
    if len(cleaned) > _MAX_NAME:
        raise ModelError('INVALID_ARGUMENT',
                         f'IGES export name exceeds {_MAX_NAME} characters.')
    return cleaned or 'part'


# ---------------------------------------------------------------------------
# family classification
# ---------------------------------------------------------------------------

def _classify(shape):
    """Validate the supported-family gate and return the export family name."""
    if not isinstance(shape, dict):
        raise ModelError(
            'INVALID_TOPOLOGY',
            'IGES export expects a kernel shape object such as '
            '{"primitives": [...]}.')
    primitives = shape.get('primitives')
    if primitives is None and ('mesh' in shape or 'vertices' in shape):
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            'IGES export requires exact native solids; imported triangle '
            'meshes have no exact B-rep representation.',
            family='mesh', category='mesh')
    if not isinstance(primitives, (list, tuple)) or not primitives:
        raise ModelError('INVALID_TOPOLOGY',
                         'IGES export expects a nonempty primitives list.')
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
            f'IGES export supports exact box/polyhedron/prism planar solids '
            f'and cylinder/frustum/cone axial solids; primitive {kind!r} '
            f'belongs to the unsupported family {kind!r} '
            f'({category!r}).',
            family=kind, category=category, primitive=kind,
            supported=list(_SUPPORTED_TYPES))
    if len(primitives) > 1 and any(kind not in _PLANAR_TYPES for kind in kinds):
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            'IGES export combines multiple primitives only as non-overlapping '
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


# ---------------------------------------------------------------------------
# IGES writer
# ---------------------------------------------------------------------------

class _Reference:
    """A parameter-data pointer to another entity (written as 2 * index + 1)."""

    __slots__ = ('index',)

    def __init__(self, index):
        self.index = index


class _Entity:
    """One IGES entity: directory-entry fields plus parameter-data values."""

    __slots__ = ('kind', 'form', 'params', 'status', 'transform', 'label')

    def __init__(self, kind, form, params, status, transform):
        self.kind = kind
        self.form = form
        self.params = params
        self.status = status
        self.transform = transform
        self.label = ''


class _Writer:
    """Sequential IGES entity writer with shared point/direction tables."""

    def __init__(self, family):
        self.family = family
        self.entities = []
        self.max_coordinate = Q(0)
        self._points = {}
        self._directions = {}

    # -- entity allocation --------------------------------------------------

    def add(self, kind, form, params, status=_STATUS_NONE, transform=None):
        for parameter in params:
            if isinstance(parameter, _Reference) \
                    and not 0 <= parameter.index < len(self.entities):
                raise ModelError('INVALID_TOPOLOGY',
                                 'IGES entity reference is out of range.')
        self.entities.append(_Entity(kind, form, list(params),
                                     tuple(status), transform))
        return len(self.entities) - 1

    def reference(self, index):
        if not 0 <= index < len(self.entities):
            raise ModelError('INVALID_TOPOLOGY',
                             'IGES entity reference is out of range.')
        return _Reference(index)

    # -- exact numeric parameters ------------------------------------------

    def real(self, value, field):
        return _real_text(value, field, self.family)

    def coordinate(self, value, field):
        q = _exact_scalar(value, field)
        text = _real_text(q, field, self.family)
        magnitude = abs(q)
        if magnitude > self.max_coordinate:
            self.max_coordinate = magnitude
        return text

    def point(self, coordinates, field):
        key = tuple(_exact_vector(coordinates, field))
        existing = self._points.get(key)
        if existing is not None:
            return existing
        values = [self.coordinate(component, field + ' coordinate')
                  for component in key]
        index = self.add(116, 0, [*values, 0])
        self._points[key] = index
        return index

    def direction(self, ratios, field):
        key = tuple(_exact_vector(ratios, field))
        if not any(key):
            raise ModelError('INVALID_TOPOLOGY', f'{field} is a zero direction.')
        existing = self._directions.get(key)
        if existing is not None:
            return existing
        values = [self.real(component, field + ' component') for component in key]
        index = self.add(123, 0, values, _STATUS_DIRECTION)
        self._directions[key] = index
        return index

    # -- entity parameter serialization ------------------------------------

    def _parameter_text(self, entity):
        tokens = []
        for parameter in entity.params:
            if isinstance(parameter, _Reference):
                tokens.append(str(2 * parameter.index + 1))
            elif type(parameter) is int:
                tokens.append(str(parameter))
            elif isinstance(parameter, str):
                tokens.append(parameter)
            else:
                raise ModelError('INVALID_TOPOLOGY',
                                 'IGES parameter has an unsupported value type.')
        if tokens:
            return f'{entity.kind},' + ','.join(tokens) + ';'
        return f'{entity.kind};'

    # -- sections -----------------------------------------------------------

    def _start_lines(self):
        chunks = [_START_TEXT[index:index + 72]
                  for index in range(0, len(_START_TEXT), 72)]
        return [f'{chunk:<72s}S{position + 1:07d}'
                for position, chunk in enumerate(chunks)]

    def _global_lines(self, name):
        parameters = [
            '1H,', '1H;',
            _hollerith(name),
            _hollerith(name + '.igs'),
            _hollerith(_SYSTEM_ID),
            _hollerith(_PREPROCESSOR_VERSION),
            '32', '38', '6', '308', '15',
            _hollerith(name),
            _MODEL_SPACE_SCALE,
            str(_UNIT_FLAG),
            _UNIT_NAME,
            _NUMBER_OF_LINE_WEIGHTS,
            _MAXIMUM_LINE_WEIGHT,
            '13H' + _TIMESTAMP,
            _MIN_RESOLUTION,
            _coordinate_text(self.max_coordinate),
            _hollerith(_AUTHOR),
            _hollerith(_ORGANIZATION),
            str(_IGES_VERSION_FLAG),
            _DRAFTING_STANDARD,
        ]
        text = ','.join(parameters) + ';'
        chunks = _wrap_parameter_text(text, 72)
        return [f'{chunk:<72s}G{position + 1:07d}'
                for position, chunk in enumerate(chunks)]

    def _directory_lines(self, parameter_starts, parameter_counts):
        lines = []
        for index, entity in enumerate(self.entities):
            transformation = (2 * entity.transform + 1
                              if entity.transform is not None else 0)
            blank, subordinate, use_flag, hierarchy = entity.status
            first = (f'{entity.kind:>8d}{parameter_starts[index]:>8d}'
                     f'{0:>8d}{0:>8d}{0:>8d}{0:>8d}'
                     f'{transformation:>8d}{0:>8d}'
                     f'{blank:02d}{subordinate:02d}{use_flag:02d}{hierarchy:02d}'
                     f'D{2 * index + 1:07d}')
            second = (f'{entity.kind:>8d}{0:>8d}{0:>8d}'
                      f'{parameter_counts[index]:>8d}{entity.form:>8d}'
                      f'{_EMPTY_FIELD}{_EMPTY_FIELD}{entity.label:>8s}'
                      f'{0:>8d}D{2 * index + 2:07d}')
            lines.append(first)
            lines.append(second)
        return lines

    def render(self, name):
        """Assemble the five sections and verify record and reference integrity."""
        start_lines = self._start_lines()
        global_lines = self._global_lines(name)

        parameter_chunks = []
        parameter_starts = []
        parameter_counts = []
        next_record = 1
        for entity in self.entities:
            chunks = _wrap_parameter_text(self._parameter_text(entity), 64)
            parameter_chunks.append(chunks)
            parameter_starts.append(next_record)
            parameter_counts.append(len(chunks))
            next_record += len(chunks)

        directory_lines = self._directory_lines(parameter_starts,
                                                parameter_counts)

        parameter_lines = []
        for index, chunks in enumerate(parameter_chunks):
            for position, chunk in enumerate(chunks):
                parameter_lines.append(
                    f'{chunk:<64s} {2 * index + 1:07d}P{position + 1:07d}')

        defined = len(self.entities)
        for entity in self.entities:
            for parameter in entity.params:
                if isinstance(parameter, _Reference) and not 0 <= parameter.index < defined:
                    raise ModelError('INVALID_TOPOLOGY',
                                     'IGES output references an undefined entity.')
            if entity.transform is not None and not 0 <= entity.transform < defined:
                raise ModelError('INVALID_TOPOLOGY',
                                 'IGES transformation matrix is undefined.')

        terminator = (f'S{len(start_lines):>7d}G{len(global_lines):>7d}'
                      f'D{len(directory_lines):>7d}'
                      f'P{len(parameter_lines):>7d}'
                      + ' ' * 40 + 'T0000001')

        records = [*start_lines, *global_lines, *directory_lines,
                   *parameter_lines, terminator]
        for record in records:
            if len(record) != _LINE_WIDTH:
                raise ModelError('INVALID_TOPOLOGY',
                                 'IGES record width is inconsistent.',
                                 width=len(record))
        return '\n'.join(records) + '\n'


# ---------------------------------------------------------------------------
# native topology -> IGES entities
# ---------------------------------------------------------------------------

class _Body:
    """Translate one ``native_topology.describe`` result into IGES entities."""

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
            f'({text}); exact IGES export never rounds.',
            family=self.writer.family, field=field)

    def _check_loop(self, uses, label, owner, allow_repeated=False):
        """Validate a closed oriented edge loop and record its edge usage."""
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

    # -- analytic support entities -----------------------------------------

    def _plane_surface(self, location, normal, reference, field):
        point = self.writer.point(location, field + ' location')
        normal_entity = self.writer.direction(normal, field + ' normal')
        reference_entity = self.writer.direction(reference,
                                                 field + ' reference direction')
        return self.writer.add(
            190, 1,
            [self.writer.reference(point),
             self.writer.reference(normal_entity),
             self.writer.reference(reference_entity)])

    def _cylinder_surface(self, location, axis, radius, reference, field):
        point = self.writer.point(location, field + ' location')
        axis_entity = self.writer.direction(axis, field + ' axis')
        reference_entity = self.writer.direction(reference,
                                                 field + ' reference direction')
        return self.writer.add(
            192, 1,
            [self.writer.reference(point),
             self.writer.reference(axis_entity),
             self.writer.real(radius, field + ' radius'),
             self.writer.reference(reference_entity)])

    def _cone_surface(self, location, axis, radius, angle_text, reference, field):
        point = self.writer.point(location, field + ' location')
        axis_entity = self.writer.direction(axis, field + ' axis')
        reference_entity = self.writer.direction(reference,
                                                 field + ' reference direction')
        return self.writer.add(
            194, 1,
            [self.writer.reference(point),
             self.writer.reference(axis_entity),
             self.writer.real(radius, field + ' radius'),
             angle_text,
             self.writer.reference(reference_entity)])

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
            _exact_vector(point, 'vertex coordinate')

    def _line_edge(self, geometry):
        start = _exact_vector(geometry.get('start'), 'line edge start')
        end = _exact_vector(geometry.get('end'), 'line edge end')
        if start == end:
            raise ModelError('INVALID_TOPOLOGY',
                             'Native line edge has zero length.')
        values = [self.writer.coordinate(component, 'line endpoint coordinate')
                  for component in (*start, *end)]
        curve = self.writer.add(110, 0, values)
        return {'kind': 'line', 'start': start, 'end': end, 'curve': curve,
                'center': None, 'radius': None, 'normal': None,
                'reference': None}

    def _circle_edge(self, geometry):
        center = _exact_vector(geometry.get('center'), 'circle center')
        radius = _exact_scalar(geometry.get('radius'), 'circle radius')
        normal = _exact_vector(geometry.get('normal'), 'circle normal')
        if radius <= 0:
            raise ModelError('INVALID_TOPOLOGY',
                             'Native circle edge has a nonpositive radius.')
        if dot(normal, normal) != Q(1):
            raise ModelError('INVALID_TOPOLOGY',
                             'Native circle normal is not an exact unit vector.')
        candidates = []
        for name in ('xAxis', 'yAxis'):
            value = geometry.get(name)
            if value is not None:
                candidates.append(_exact_vector(value, 'circle ' + name))
        reference = self._choose_reference(candidates, normal,
                                           'circle reference direction')
        if dot(reference, reference) != Q(1):
            raise ModelError(
                'INVALID_TOPOLOGY',
                'Native circle reference direction is not an exact unit vector.')
        second_axis = cross(normal, reference)
        if not any(second_axis):
            raise ModelError('INVALID_TOPOLOGY',
                             'Native circle frame is degenerate.')
        # IGES 124 form 0 is a row-major 3x4 matrix: three rotation columns
        # (local x/y/z axes) followed by the translation column, mapping local
        # arc coordinates to model space.
        matrix = []
        for index in range(3):
            matrix.append(self.writer.real(reference[index],
                                           'circle frame component'))
            matrix.append(self.writer.real(second_axis[index],
                                           'circle frame component'))
            matrix.append(self.writer.real(normal[index],
                                           'circle frame component'))
            matrix.append(self.writer.coordinate(center[index],
                                                 'circle center'))
        transform = self.writer.add(124, 0, matrix)
        radius_text = self.writer.real(radius, 'circle radius')
        zero_text = self.writer.real(0, 'circle local coordinate')
        curve = self.writer.add(
            100, 0,
            [zero_text, zero_text, zero_text,
             radius_text, zero_text, radius_text, zero_text],
            transform=transform)
        seam = add(center, mul(reference, radius))
        return {'kind': 'circle', 'start': seam, 'end': seam, 'curve': curve,
                'center': center, 'radius': radius, 'normal': normal,
                'reference': reference}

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
                    f'IGES export supports line and circle edges only; native '
                    f'edge geometry {kind!r} is unsupported.',
                    family=self.writer.family, edge=key, geometry=kind)
            self.edges[key] = info
            if kind == 'line':
                pair = tuple(sorted((info['start'], info['end'])))
                if pair in self.line_by_pair:
                    raise ModelError(
                        'INVALID_TOPOLOGY',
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
        self._check_loop(uses, 'planar face boundary', face['id'])
        surface = self._plane_surface(polygon[0], normal,
                                      sub(polygon[1], polygon[0]),
                                      'face plane')
        self.faces.append({'id': face['id'], 'surface': surface,
                           'loops': [uses], 'flag': 1})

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
            raise ModelError(
                'INVALID_TOPOLOGY',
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
        loops = []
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
            self._check_loop([(key, orientation)], 'cap boundary', face['id'])
            loops.append([(key, orientation)])
        surface = self._plane_surface(origin, normal, reference, 'cap plane')
        self.faces.append({'id': face['id'], 'surface': surface,
                           'loops': loops, 'flag': 1})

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
            raise ModelError(
                'INVALID_TOPOLOGY',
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
        if dot(axis, axis) != Q(1):
            raise ModelError('INVALID_TOPOLOGY',
                             'Axial side axis is not an exact unit vector.')
        candidates = []
        for name in ('xAxis', 'yAxis'):
            value = geometry.get(name)
            if value is not None:
                candidates.append(_exact_vector(value, 'side ' + name))
        reference = self._choose_reference(candidates, axis,
                                           'side surface reference direction')
        if dot(reference, reference) != Q(1):
            raise ModelError(
                'INVALID_TOPOLOGY',
                'Axial side reference direction is not an exact unit vector.')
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
        seam_values = [self.writer.coordinate(component,
                                              'side seam coordinate')
                       for component in (*bottom_seam, *top_seam)]
        seam_curve = self.writer.add(110, 0, seam_values)
        seam_key = 'seam:' + face['id']
        if seam_key in self.edges:
            raise ModelError('INVALID_TOPOLOGY',
                             'Duplicate auxiliary side seam identifier.')
        self.edges[seam_key] = {'kind': 'line', 'start': bottom_seam,
                                'end': top_seam, 'curve': seam_curve,
                                'center': None, 'radius': None,
                                'normal': None, 'reference': None}
        outward = orientation_name == 'outward'
        uses = [(seam_key, False)]
        if bottom is not None:
            uses.append((bottom[0], outward))
        uses.append((seam_key, True))
        if top is not None:
            uses.append((top[0], not outward))
        if radius == end_radius:
            surface = self._cylinder_surface(start, axis, radius, reference,
                                             'side surface')
        else:
            # Keep the canonical positive semi angle: put the placement at the
            # smaller-radius end with the placement axis pointing towards
            # increasing radius.  The surface natural normal is then outward.
            if radius < end_radius:
                location, surface_axis = start, axis
                base_radius, rise = radius, end_radius - radius
            else:
                location, surface_axis = end, mul(axis, -1)
                base_radius, rise = end_radius, radius - end_radius
            radians = math.atan(rise / height)
            angle_text = _angle_degrees_text(radians, 'side semi angle',
                                             self.writer.family)
            surface = self._cone_surface(location, surface_axis, base_radius,
                                         angle_text, reference, 'side surface')
        flag = 1 if outward else 0
        if not outward:
            # The shell flag reverses the face; the loop as written must be
            # counter-clockwise about the natural surface normal.
            uses = [(key, not orientation)
                    for key, orientation in reversed(uses)]
        self._check_loop(uses, 'axial side boundary', face['id'],
                         allow_repeated=True)
        self.faces.append({'id': face['id'], 'surface': surface,
                           'loops': [uses], 'flag': flag})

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
                        'IGES export supports plane faces with an exact '
                        'boundary or an axial cap radius only.',
                        family=self.writer.family, face=face['id'])
            elif kind in ('cylinder', 'cone'):
                self._side_face(face, geometry, edge_ids)
            else:
                raise ModelError(
                    'UNSUPPORTED_EXACT_OPERATION',
                    f'IGES export supports plane, cylindrical and conical '
                    f'faces only; native face geometry {kind!r} is unsupported.',
                    family=self.writer.family, face=face['id'],
                    geometry=kind)

    # -- closure and component checks --------------------------------------

    def _check_closed(self):
        expected = self.topology.get('faces')
        if not isinstance(expected, (list, tuple)):
            raise ModelError('INVALID_TOPOLOGY',
                             'Native topology has no face list.')
        if len(self.faces) != len(expected):
            raise ModelError('INVALID_TOPOLOGY',
                             'Not every native face was exported.')
        face_flag = {face['id']: face['flag'] for face in self.faces}
        native_edges = self.topology.get('edges') or []
        native_keys = set()
        for edge in native_edges:
            key = edge.get('id') if isinstance(edge, dict) else None
            native_keys.add(key)
            uses = self.usage.get(key)
            if key not in self.usage:
                raise ModelError('INVALID_TOPOLOGY',
                                 'A native edge is missing from the exported shell.')
            if len(uses) != 2:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'Exported edge is used {len(uses)} times; a closed '
                    f'manifold shell requires exactly two opposite uses.',
                    edge=key, uses=len(uses))
            first, second = uses
            if first[1] == second[1]:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'A native edge is not shared by exactly two distinct '
                    'faces.', edge=key)
            first_sense = first[0] if face_flag[first[1]] else not first[0]
            second_sense = second[0] if face_flag[second[1]] else not second[0]
            if first_sense == second_sense:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'Exported edge is used twice in the same material '
                    'direction.', edge=key)
        for key, uses in self.usage.items():
            if key in native_keys:
                continue
            if len(uses) != 2 or uses[0][1] != uses[1][1] \
                    or uses[0][0] == uses[1][0]:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'An auxiliary seam edge must be used twice in opposite '
                    'directions by its own face.', edge=key)

    def _components(self):
        """Group exported faces into edge-connected shells, in creation order."""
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
        for face in self.faces:
            component_root = root(face['id'])
            component = by_root.get(component_root)
            if component is None:
                component = []
                by_root[component_root] = component
                components.append(component)
            component.append(face)
        if not components:
            raise ModelError('INVALID_TOPOLOGY',
                             'Native topology produced no exported shell.')
        return components

    # -- pass 3: IGES topological entities ---------------------------------

    def _component_edges(self, component):
        edge_keys = []
        seen = set()
        for face in component:
            for loop in face['loops']:
                for key, _ in loop:
                    if key not in seen:
                        seen.add(key)
                        edge_keys.append(key)
        return edge_keys

    def _component_vertices(self, edge_keys):
        vertex_coordinates = []
        vertex_index = {}
        for key in edge_keys:
            info = self.edges[key]
            for coordinates in (info['start'], info['end']):
                if coordinates not in vertex_index:
                    vertex_index[coordinates] = len(vertex_coordinates)
                    vertex_coordinates.append(coordinates)
        return vertex_coordinates, vertex_index

    def _write_component(self, component):
        edge_keys = self._component_edges(component)
        vertex_coordinates, vertex_index = self._component_vertices(edge_keys)

        vertex_parameters = [len(vertex_coordinates)]
        for coordinates in vertex_coordinates:
            for component_value in coordinates:
                vertex_parameters.append(
                    self.writer.coordinate(component_value,
                                           'vertex coordinate'))
        vertex_list = self.writer.add(502, 1, vertex_parameters,
                                      _STATUS_SUBORDINATE)

        edge_index = {}
        edge_parameters = [len(edge_keys)]
        for position, key in enumerate(edge_keys):
            info = self.edges[key]
            edge_index[key] = position + 1
            edge_parameters.extend(
                [self.writer.reference(info['curve']),
                 self.writer.reference(vertex_list),
                 vertex_index[info['start']] + 1,
                 self.writer.reference(vertex_list),
                 vertex_index[info['end']] + 1])
        edge_list = self.writer.add(504, 1, edge_parameters, _STATUS_EDGE_LIST)

        face_entities = []
        for face in component:
            loop_entities = []
            for loop in face['loops']:
                loop_parameters = [len(loop)]
                for key, orientation in loop:
                    loop_parameters.extend(
                        [0,
                         self.writer.reference(edge_list),
                         edge_index[key],
                         1 if orientation else 0,
                         0])
                loop_entities.append(
                    self.writer.add(508, 1, loop_parameters,
                                    _STATUS_SUBORDINATE))
            face_parameters = [self.writer.reference(face['surface']),
                               len(loop_entities), 1]
            face_parameters.extend(
                self.writer.reference(loop) for loop in loop_entities)
            face_entities.append(
                self.writer.add(510, 1, face_parameters, _STATUS_SUBORDINATE))

        shell_parameters = [len(face_entities)]
        for face, entity in zip(component, face_entities):
            shell_parameters.extend([self.writer.reference(entity), face['flag']])
        shell = self.writer.add(514, 1, shell_parameters, _STATUS_SUBORDINATE)
        self.writer.add(186, 0, [self.writer.reference(shell), 1, 0])

    def build(self):
        """Translate vertices, edges and faces, verify closure, write topology."""
        self._native_vertices()
        self._native_edges()
        self._native_faces()
        self._check_closed()
        for component in self._components():
            self._write_component(component)


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def text(shape, name='part'):
    """Return exact IGES 5.3 text for one supported native solid body.

    ``shape`` is the kernel representation ``{'primitives': [...]}`` in part
    coordinates (mm); ``name`` labels the product/file and the entity labels.
    The result is an ASCII, 80-column IGES 5.3 document ending after the
    Terminate record with a LF.  Raises ``sketch.ModelError`` for unsupported
    families, non-terminating coordinates (``UNSUPPORTED_EXACT_OPERATION``),
    invalid topology (``INVALID_TOPOLOGY``) or invalid arguments.
    """
    family = _classify(shape)
    export_name = _iges_name(name)
    import native_topology
    topology = native_topology.describe(shape, 'body')
    if not isinstance(topology, dict):
        raise ModelError('INVALID_TOPOLOGY',
                         'Native topology description is not an object.')
    writer = _Writer(family)
    _Body(writer, topology).build()
    return writer.render(export_name)


def text_many(shapes, name='multi-body'):
    """Return exact IGES 5.3 text for 1..64 independently supported native solids.

    Every body is classified independently (single planar/axial solid or planar
    cell union) and written as its own 186 manifold solid B-rep objects in one
    file; bodies are never Boolean-merged. Mixed planar/axial and multiple
    axial bodies are supported. There is no IGES assembly wrapper.
    """
    if not isinstance(shapes, (list, tuple)) or not 1 <= len(shapes) <= 64:
        raise ModelError('INVALID_ARGUMENT',
                         'IGES multi-body export needs 1..64 supported body shapes.')
    for shape in shapes:
        _classify(shape)
    export_name = _iges_name(name)
    import native_topology
    writer = _Writer('multi_body')
    for index, shape in enumerate(shapes):
        topology = native_topology.describe(shape, f'body{index}')
        if not isinstance(topology, dict):
            raise ModelError('INVALID_TOPOLOGY',
                             'Native topology description is not an object.')
        _Body(writer, topology).build()
    return writer.render(export_name)


def describe_support():
    """Static description of the IGES export scope (no geometry is evaluated)."""
    return {
        'api': "text(shape, name='part') -> str",
        'format': 'IGES 5.3 (ANSI/ASME Y14.26M-1989) ASCII exchange file',
        'sections': ['Start (S)', 'Global (G)', 'Directory Entry (D)',
                     'Parameter Data (P)', 'Terminate (T)'],
        'units': 'millimetre: Global parameter 14 unit flag = 2, unit name '
                 '"MM", model space scale 1.0',
        'supportedPrimitives': list(_SUPPORTED_TYPES),
        'supportedFamilies': {
            'planar_brep': 'one box / polyhedron / prism solid',
            'planar_cell_union': 'multiple non-overlapping planar cells '
                                 '(one 186 object per connected component)',
            'axial_solid': 'cylinder / frustum / cone, hollow cylinder with '
                           'innerRadius',
        },
        'rejectedFamilies': dict(sorted(_REJECTED_CATEGORIES.items())),
        'entityMapping': {
            'vertex': '502 Vertex List',
            'line': '110 Line',
            'circle': '100 Circular Arc (form 0, start = end full circle) '
                      '+ 124 Transformation Matrix',
            'plane': '190 Plane Surface (form 1) + 510 Face',
            'cylinderSide': '192 Right Circular Cylinder (form 1) + 510 Face',
            'coneSide': '194 Right Circular Cone (form 1, degrees) + 510 Face',
            'loop': '508 Loop (model-space curve edges only)',
            'face': '510 Face',
            'shell': '514 Shell (form 1 closed)',
            'solid': '186 Manifold Solid B-rep Object (form 0)',
            'support': '116 Point, 123 Direction, 124 Transformation Matrix',
        },
        'topology': 'watertight B-rep through 186 / 514 / 510 / 508 / 504 / '
                    '502; parameter-space trimming curves are omitted and '
                    'reconstructed by readers from the model-space curves',
        'arcEncoding': 'form 0; native full circles are written with '
                       'start point = end point on a deterministic seam vertex; '
                       'trimmed native arcs do not occur in the supported '
                       'families',
        'exactness': 'coordinates/radii/directions/transformation entries must '
                     'be finite decimals (denominator 2**a * 5**b); the writer '
                     'never rounds; the single non-rational parameter is the '
                     '194 semi angle (degrees), written as deterministic '
                     'shortest round-trip decimal of the exact rational taper',
        'deterministic': True,
        'lineEndings': 'LF',
        'limitations': [
            'parameter-space (u,v) trimming curves are not emitted (zero per '
            'loop edge); readers that require explicit pcurves must project '
            'the model-space curves onto the analytic surfaces',
            'the 194 semi angle is a REAL and therefore the only '
            'non-rational parameter in the file',
            'no feature history or CSG tree is present, only a B-rep',
            'multiple disconnected planar components become multiple 186 '
            'objects in one file',
            'Start/Global author, date and product strings are fixed '
            'deterministic values',
        ],
        'errorCodes': {
            'UNSUPPORTED_EXACT_OPERATION': 'unsupported primitive family or a '
                                           'coordinate/radius/direction without '
                                           'a finite decimal expansion',
            'INVALID_TOPOLOGY': 'malformed, open or non-manifold native '
                                'topology, or an internal record/pointer '
                                'inconsistency',
            'INVALID_ARGUMENT': 'export name is not a string or exceeds 64 '
                                'characters',
        },
        'workerIntegration': "worker.export_model format='iges': require "
                             'exactly one native solid, use part coordinates '
                             'or one occurrence assembly coordinates, write '
                             "iges_exchange.text(shape, name=pid).encode('ascii') "
                             "and report format 'iges', units 'mm', "
                             'approximate False',
    }
