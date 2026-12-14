"""Exact IGES 5.3 import for the native solid subset written by iges_exchange.

Scope
-----
``read(path)`` / ``read_text(text)`` parse one ASCII IGES 5.3
(ANSI/ASME Y14.26M-1989) exchange file and rebuild the kernel representation
``{'primitives': [...]}`` in millimetres with exact
:class:`fractions.Fraction` coordinates.  This module is the read side of
:mod:`iges_exchange` and supports exactly the B-rep that writer emits for:

* planar solids built from one ``box`` / ``polyhedron`` / ``prism``;
* several edge-disconnected planar components, exported as one 186 object per
  component in the same file;
* axial solids ``cylinder`` / ``frustum`` / ``cone`` including the hollow
  ``cylinder`` with a positive ``innerRadius``.

Every coordinate, radius, direction and transformation entry becomes an exact
Fraction; no float is ever created, nothing is rounded and unsupported files
fail closed with ``sketch.ModelError``.

API
---
``read(path)``
    Read an ASCII IGES file and return
    ``{'shape': {'primitives': [...]}, 'name': str | None, 'units': 'mm',
    'family': 'planar' | 'axial', 'entityCount': int}``.
``read_text(text)``
    Same result for in-memory IGES text (``str`` or ASCII ``bytes``).
``supported_entities()``
    Static dictionary of the accepted, ignored and explicitly rejected entity
    types (JSON safe, no geometry is evaluated).
``describe_support()``
    Static description of the API, entity subset, units, reconstruction rules,
    orientation rules, limits, failure modes and worker integration.

Supported entity subset (baseline: exact round trip of iges_exchange)
----------------------------------------------------------------------
    100 Circular Arc (forms 0 and 1, full circles only)
    110 Line
    116 Point
    123 Direction
    124 Transformation Matrix (exactly orthonormal, determinant +1)
    186 Manifold Solid B-Rep Object (form 0, outer shell only)
    190 Plane Surface (form 0/1; see the writer layout note below)
    192 Right Circular Cylinder (form 1)
    194 Right Circular Cone (form 1, semi angle in degrees)
    502 Vertex List
    504 Edge List
    508 Loop
    510 Face
    514 Shell (form 1 closed)

Presentation and annotation entities (Color 314, Associativity 402, Property
406, View 410/412, dimensions/notes/leader 202..232) are ignored: they describe
appearance or drawing annotations and cannot contribute material.  Every other
entity type (conic arcs 102/104, copious data 106, plane 108, splines 112/126/
128, ruled/revolved/tabulated/offset/trimmed surfaces 118/120/122/140/144,
solid primitives 150..164, Boolean 180, sphere/torus surfaces 196/198, ...)
raises ``UNSUPPORTED_EXACT_OPERATION`` with the entity pointer.

Sections, records and pointers
------------------------------
The mandatory IGES section order Start (S), Global (G), Directory Entry (D),
Parameter Data (P), Terminate (T) is enforced; every record must be exactly 80
printable ASCII columns and the file may end with at most one LF.  LF, CR/LF
and CR line endings are normalised before the width check.  The Terminate
record must declare the exact S/G/D/P record counts.  Directory Entry records
are paired, their sequence numbers must be consecutive and every entity must
point at a contiguous range of Parameter Data records whose own Directory Entry
pointer matches the entity.  Parameter Data record ranges must partition the
section.  The Free-format Parameter Data stream of each entity must begin with
its entity type number and end with the record delimiter; Hollerith lengths are
honoured exactly.

Writer encoding conventions mirrored here
-----------------------------------------
* ``100`` full circles are written with ``start == end`` at the deterministic
  seam vertex ``center + radius * referenceDirection`` and a local ``124``
  transformation matrix whose columns are the exact frame
  ``(referenceDirection, normal x referenceDirection, normal)`` and whose
  translation is the circle center.  Note that the reference writer lays the
  seven local arc parameters out as ``ZT, center X, center Y, start X,
  start Y, end X, end Y`` while standard IGES 5.3 uses ``ZT, start X, start Y,
  end X, end Y, center X, center Y``.  The two layouts are told apart exactly:
  the standard layout requires the first point pair to equal the second, the
  writer layout requires the second point pair to equal the third.  Both are
  accepted; a partial arc raises ``UNSUPPORTED_EXACT_OPERATION``.
* ``190`` / ``192`` / ``194`` surfaces are written with exact entity pointers
  to subordinate ``116`` Point and ``123`` Direction entities instead of raw
  coordinate values (the writer layout).  Standard IGES files that carry raw
  coordinate values (6/9 parameters for 190, 7/10 for 192, 8/11 for 194) are
  accepted as well; the parameter count and token kind make the layouts
  unambiguous.
* ``186`` parameter 2 is the shell orientation flag, ``514`` form 1 is the
  closed shell, ``514`` parameter pairs are ``(face pointer, orientation
  flag)`` and the per-face flag says whether the face material normal agrees
  with the natural surface normal.  ``510`` carries
  ``(surface pointer, loop count, outer loop flag, loop pointers...)`` where
  the first loop is the outer loop; ``508`` carries
  ``(edge type, edge list pointer, edge index, orientation, pcurve count)`` per
  member with zero parameter-space curves, and ``504`` carries
  ``(curve pointer, start list pointer, start index, end list pointer, end
  index)`` per edge.  The periodic seam line of a cylindrical or conical side
  face is the one edge used twice by its own face (in opposite directions);
  every other edge must be used by exactly two faces in opposite material
  directions.

Reconstruction mapping
----------------------
One ``186`` object defines one closed shell.  Its shell is split into
edge-connected face components and each component is rebuilt as:

* planar components (all ``190`` faces bounded by ``110`` lines):
  1. a native ``box`` when the shell is exactly an axis-aligned rectangular
     box;
  2. one ``polyhedron`` primitive when the shell is exactly convex;
  3. one ``prism`` primitive when the shell is exactly a straight prism
     (translational extrusion of one planar polygon) and its orthonormal frame
     is exactly rational;
  4. a set of convex ``polyhedron`` cells obtained by exactly triangulating the
     prism profile, when the shell is still an exact prism but its frame axes
     are not exactly rational;
  5. otherwise ``UNSUPPORTED_EXACT_OPERATION``: general concave planar B-rep
     decomposition is not implemented.
* axial components (one or two circular ``190`` caps plus one or two ``192`` /
  ``194`` side faces): a native ``cylinder`` / hollow ``cylinder`` /
  ``frustum`` primitive (cones use apex radius 0) with the same fields as ``native_topology``
  (``start``, ``end``, ``axis``, ``xAxis``, ``yAxis``, ``height``, ``radius``,
  ``endRadius``, ``innerRadius``).  The taper is recovered exactly from the
  circular edge radii and the exact distance between the cap planes; the 194
  semi angle is a transcendental REAL and is only checked for sign and range
  consistency, never used as a length (the same rule as ``step_import``).  A
  hollow frustum/cone has no native primitive and raises
  ``UNSUPPORTED_EXACT_OPERATION``.

Several 186 objects are allowed only when they rebuild as non-overlapping
planar components; more than one analytic solid, or a mix of planar and
analytic solids, has no single native body representation and raises
``UNSUPPORTED_EXACT_OPERATION``.

Units and exact decimal parsing
-------------------------------
Every IGES REAL and INTEGER, including ``1.25E-3`` and ``1.E-06`` forms, is
parsed as an exact Fraction built from the decimal digit string; no float is
created and nothing is rounded.  The Global parameter 14 units flag selects the
exact millimetres-per-unit factor:

    1 inch        = 127/5 mm          2 millimetre  = 1 mm
    4 foot       = 1524/5 mm          5 mile        = 1609344 mm
    6 metre      = 1000 mm            7 kilometre   = 1000000 mm
    8 mil        = 127/5000 mm        9 micron      = 1/1000 mm
    10 centimetre = 10 mm            11 microinch   = 127/5000000 mm

Flag 3 (unspecified) and any other flag raise
``UNSUPPORTED_EXACT_OPERATION`` instead of guessing.  Global parameter 13
(model space scale) is also applied exactly; it must be positive.  The model
space coordinates are converted as ``file value * unit factor * model space
scale``.

Exactness boundary and conventions
----------------------------------
* Coordinates, radii, heights, matrix entries and circle seams are exact
  rationals.  Required values without a finite decimal expansion in the source
  are parsed exactly as written, but required square roots (circle radius from
  a seam point, prism height normalisation) must be rational squares, otherwise
  ``UNSUPPORTED_EXACT_OPERATION`` is raised.
* ``123`` direction ratios are used as exact ratio vectors where only the
  direction line matters (plane normals).  Where the native representation
  needs an exact unit vector (axial side axis, circle frame axis, cap
  reference) the direction is normalised only when its squared length is a
  rational square; otherwise ``UNSUPPORTED_EXACT_OPERATION`` is raised.
* A ``124`` transformation is applied exactly to the definition-space
  coordinates of the entity that owns it.  The 3x3 block must be exactly
  orthonormal with determinant +1 (a proper rigid placement); scaled, sheared,
  non-unit or mirroring matrices raise ``UNSUPPORTED_EXACT_OPERATION``.
  Transformation chains are composed in order and limited in depth.
* ``xAxis`` / ``yAxis`` of a rebuilt axial primitive are a free gauge taken
  from the file's exact unit reference direction (side surface reference or
  circular-arc seam direction), so the solid geometry is unchanged.
* The axial parameterisation is canonical: ``start`` is the end with the
  smaller coordinate along the common side axis and a cone is stored as
  ``start = apex`` (radius 0) and ``end = base``.  This may swap
  ``start``/``end`` relative to the file while describing the identical solid.
* The shell must be closed and consistently oriented: every edge is used
  exactly twice (the periodic side seam is the documented same-face
  exception), distinct face uses must traverse an edge in opposite material
  directions, loops must close exactly, and cap boundary loops must be
  counter-clockwise about the natural cap normal (holes clockwise).  The
  material normal of a face is the natural surface normal or its opposite as
  selected by the 186 shell orientation flag and the 514 face orientation flag.
* When the native kernel is importable the rebuilt shape is validated with
  ``native_topology.describe`` before it is returned, so a successful call
  always returns a shape the kernel can rebuild.  ``polyhedron`` is imported
  lazily for exact convex-cell construction and for the disjointness test of
  multiple planar components.

Failure modes (all raise ``sketch.ModelError``)
-----------------------------------------------
* ``UNSUPPORTED_EXACT_OPERATION`` - unsupported entity type, partial arcs,
  parameter-space trimming curves, open shells, solids with void shells,
  mixed/multiple analytic solids, hollow frustum/cone, non-rigid or mirroring
  transformations, non-rational required values or unit normalisations,
  unsupported or unspecified units.
* ``INVALID_TOPOLOGY`` - malformed entity parameters, undefined/typed entity
  references, inconsistent Directory Entry / Parameter Data pointers,
  bad Hollerith lengths, open or non-manifold shells, orientation conflicts,
  cap/axis parameter inconsistencies.
* ``MODEL_LIMIT`` - file/record/entity/loop/face/cell budgets exceeded or a
  numeric value outside the exact rational range of the native kernel.
* ``INVALID_ARGUMENT`` - a non-string text argument or an unreadable path.
* ``INVALID_FORMAT`` - the text is not an IGES 5.3 file: wrong section order,
  records that are not exactly 80 printable ASCII columns, a malformed or
  inconsistent Terminate record.

Limits
------
``MAX_FILE_BYTES = 2 MiB``, ``MAX_RECORDS = 200000``,
``MAX_ENTITIES = 200000``, a closed shell may have at most 1024 faces, a face
at most 16 loops, a loop at most 8192 members, a vertex list at most 65536
vertices, an edge list at most 65536 edges, a rebuilt planar body at most 256
convex cells, a profile at most 512 vertices and a transformation chain at most
8 matrices.

Dependencies
------------
The lexer, unit resolution and all exact arithmetic depend only on the standard
library and :mod:`sketch`.  ``polyhedron`` and ``native_topology`` are imported
lazily inside functions, so the parser can also be used standalone.

Worker integration (documented here, implemented elsewhere)
-----------------------------------------------------------
``worker.import`` should branch on ``format == 'iges'`` exactly like the STEP
branch: call ``iges_import.read(a['path'])``, then append an
``imported_solid`` feature whose spec stores
``{'sourceFormat': 'iges', 'family': parsed['family'], 'entityCount':
parsed['entityCount'], 'primitives': json_exact(parsed['shape']['primitives'])}``
under the requested feature id and name (falling back to ``parsed['name']``).
The existing ``build`` branch for ``imported_solid`` restores that spec with
``exact_primitives`` and registers the shape as an editable active body, so no
new build path is needed.  Like STEP, IGES files declare their own units, so the
import operation should reject an explicit ``unit`` argument for ``iges`` and
report ``INVALID_FORMAT`` from the reader unchanged.  ``CadTools.import_model``
should drop "IGES remains unavailable" and document the exact IGES 5.3 subset
(planar and axial native solids, exact decimals, file-declared units); README /
CAD-coverage wording should move "IGES import" from the pending column to the
documented exact subset and note that surface-only, drawing, spline and mixed
analytic files fail explicitly with no partial import.
"""

import os
import re
from math import isqrt

from sketch import ModelError, Q, add, cross, dot, mul, sub


__all__ = ['read', 'read_text', 'supported_entities', 'describe_support']


# ---------------------------------------------------------------------------
# budgets and limits
# ---------------------------------------------------------------------------

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_RECORDS = 200000
MAX_ENTITIES = 200000
MAX_PARAMETER_VALUES = 1000000
MAX_GLOBAL_PARAMETERS = 64
MAX_HOLLERITH = 4096
MAX_NUMBER_CHARS = 512
MAX_EXPONENT = 4096
MAX_INTEGER_DIGITS = 12
MAX_INTEGER_ABS = 10 ** 12
MAX_KERNEL_BITS = 240
MAX_KERNEL_ABS = Q(10 ** 9)
MAX_TRANSFORM_DEPTH = 8
MAX_SHELLS = 256
MAX_FACES_PER_SHELL = 1024
MAX_LOOPS_PER_FACE = 16
MAX_LOOP_MEMBERS = 8192
MAX_VERTICES_PER_LIST = 65536
MAX_EDGES_PER_LIST = 65536
MAX_POLYHEDRON_FACES = 512
MAX_POLYHEDRON_VERTICES = 512
MAX_PROFILE_VERTICES = 512
MAX_PLANAR_CELLS = 256

_LINE_WIDTH = 80
_SECTION_COLUMN = 72
_DATA_COLUMNS = 72
_PARAMETER_COLUMNS = 64
_MIN_PRINTABLE = 32
_MAX_PRINTABLE = 126
_CONE_SEMI_ANGLE_LIMIT_DEGREES = Q(90)

# Global parameter 14 units flag -> exact millimetres per one file unit.
_UNIT_FLAG_FACTORS_MM = {
    1: Q(127, 5),                    # inch
    2: Q(1),                         # millimetre
    4: Q(1524, 5),                   # foot (304.8 mm)
    5: Q(1609344),                   # mile
    6: Q(1000),                      # metre
    7: Q(1000000),                   # kilometre
    8: Q(127, 5000),                 # mil (0.001 inch)
    9: Q(1, 1000),                   # micron
    10: Q(10),                       # centimetre
    11: Q(127, 5000000),             # microinch
}

_UNIT_FLAG_NAMES = {
    1: 'inch', 2: 'millimetre', 3: 'unspecified', 4: 'foot', 5: 'mile',
    6: 'metre', 7: 'kilometre', 8: 'mil', 9: 'micron', 10: 'centimetre',
    11: 'microinch',
}

_SUPPORTED_TYPE_NAMES = {
    100: 'Circular Arc',
    110: 'Line',
    116: 'Point',
    123: 'Direction',
    124: 'Transformation Matrix',
    186: 'Manifold Solid B-Rep Object',
    190: 'Plane Surface',
    192: 'Right Circular Cylinder',
    194: 'Right Circular Cone',
    502: 'Vertex List',
    504: 'Edge List',
    508: 'Loop',
    510: 'Face',
    514: 'Shell',
}

_IGNORED_TYPE_NAMES = {
    202: 'Angular Dimension',
    204: 'Diameter Dimension',
    206: 'Linear Dimension',
    208: 'Flag Note',
    210: 'General Note',
    212: 'General Label',
    214: 'Leader',
    216: 'Linear Dimension',
    218: 'Ordinate Dimension',
    220: 'Point Dimension',
    222: 'Radius Dimension',
    224: 'Angular Dimension',
    226: 'Diameter Dimension',
    228: 'Linear Dimension',
    230: 'Ordinate Dimension',
    232: 'Point Dimension',
    314: 'Color Definition',
    402: 'Associativity Definition or Instance',
    406: 'Property Entity',
    408: 'Singular Subfigure Instance',
    410: 'View Entity',
    412: 'Perspective View Entity',
}

_UNSUPPORTED_TYPE_NAMES = {
    102: 'Conic Arc',
    104: 'Conic Arc',
    106: 'Copious Data',
    108: 'Plane',
    112: 'Parametric Spline Curve',
    114: 'Parametric Spline Curve',
    118: 'Ruled Surface',
    120: 'Surface of Revolution',
    122: 'Tabulated Cylinder',
    126: 'Rational B-Spline Curve',
    128: 'Rational B-Spline Surface',
    130: 'Offset Curve',
    132: 'Connect Point',
    134: 'Node',
    136: 'Finite Element',
    138: 'Nodal Displacement',
    140: 'Offset Surface',
    142: 'Curve on Parametric Surface',
    144: 'Trimmed Parametric Surface',
    146: 'Boundary',
    150: 'Block',
    152: 'Right Angular Wedge',
    154: 'Right Circular Cylinder Solid',
    156: 'Right Circular Cone Solid',
    158: 'Sphere Solid',
    160: 'Torus Solid',
    162: 'Solid of Revolution',
    164: 'Solid of Linear Extrusion',
    168: 'Solid with Void',
    180: 'Boolean Tree',
    184: 'Solid Assembly',
    196: 'Spherical Surface',
    198: 'Toroidal Surface',
}

_HOLLERITH = re.compile(r'([0-9]{1,7})H')
_NUMBER = re.compile(
    r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[EeDd][+-]?[0-9]+)?')


# ---------------------------------------------------------------------------
# scalar formatting helpers (never a float)
# ---------------------------------------------------------------------------

def _number_text(value):
    """Plain rational text for error details (never a float)."""
    exact = Q(value)
    if exact.denominator == 1:
        return str(exact.numerator)
    return str(exact.numerator) + '/' + str(exact.denominator)


def _point_text(point):
    return '(' + ', '.join(_number_text(value) for value in point) + ')'


def _sign(value):
    if value > 0:
        return 1
    if value < 0:
        return -1
    return 0


def _type_label(kind):
    """Readable IGES entity type for error details."""
    name = _SUPPORTED_TYPE_NAMES.get(kind)
    if name is None:
        name = _UNSUPPORTED_TYPE_NAMES.get(kind)
    if name is None:
        name = _IGNORED_TYPE_NAMES.get(kind)
    if name is None:
        return 'IGES entity type ' + str(kind)
    return 'IGES ' + name + ' (type ' + str(kind) + ')'


def _bounded_kernel_value(value, what):
    """Reject a rational outside the exact range accepted by the native kernel."""
    exact = Q(value)
    if abs(exact) > MAX_KERNEL_ABS \
            or max(exact.numerator.bit_length(),
                   exact.denominator.bit_length()) > MAX_KERNEL_BITS:
        raise ModelError(
            'MODEL_LIMIT',
            what + ' (' + _number_text(exact) + ') exceeds the exact rational '
            'range of the native kernel.', value=_number_text(exact))
    return exact


def _check_primitive_ranges(value, what):
    """Walk one built primitive and reject values outside the kernel range."""
    if isinstance(value, Q):
        _bounded_kernel_value(value, what)
    elif isinstance(value, dict):
        for item in value.values():
            _check_primitive_ranges(item, what)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _check_primitive_ranges(item, what)


# ---------------------------------------------------------------------------
# exact decimal parsing (no float is ever created)
# ---------------------------------------------------------------------------

def _integer_text(text):
    """True when an IGES numeric literal has no decimal point or exponent."""
    body = text
    if body[:1] in ('+', '-'):
        body = body[1:]
    return bool(body) and body.isdigit()


def _exact_number(text, what):
    """Convert one IGES REAL/INTEGER literal to an exact Fraction."""
    if len(text) > MAX_NUMBER_CHARS:
        raise ModelError(
            'MODEL_LIMIT',
            what + ': the numeric literal is longer than ' +
            str(MAX_NUMBER_CHARS) + ' characters.', value=text)
    body = text
    negative = False
    if body[:1] in ('+', '-'):
        negative = body[0] == '-'
        body = body[1:]
    exponent = 0
    exponent_at = -1
    for marker in ('E', 'e', 'D', 'd'):
        found = body.find(marker)
        if found >= 0 and (exponent_at < 0 or found < exponent_at):
            exponent_at = found
    if exponent_at >= 0:
        exponent_text = body[exponent_at + 1:]
        body = body[:exponent_at]
        if not exponent_text or exponent_text in ('+', '-'):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': malformed IGES exponent in ' + repr(text) + '.')
        exponent_digits = exponent_text
        if exponent_digits[:1] in ('+', '-'):
            exponent_digits = exponent_digits[1:]
        if not exponent_digits.isdigit():
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': malformed IGES exponent in ' + repr(text) + '.')
        if len(exponent_digits) > 6:
            raise ModelError(
                'MODEL_LIMIT',
                what + ': the IGES exponent of ' + repr(text) +
                ' is outside the supported range.', value=text)
        exponent = int(exponent_text)
        if abs(exponent) > MAX_EXPONENT:
            raise ModelError(
                'MODEL_LIMIT',
                what + ': the IGES exponent of ' + repr(text) +
                ' is outside the supported range.', value=text)
    whole, point, fraction = body.partition('.')
    if not whole and not fraction:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': malformed IGES numeric literal ' + repr(text) + '.')
    if whole and not whole.isdigit():
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': malformed IGES numeric literal ' + repr(text) + '.')
    if fraction and not fraction.isdigit():
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': malformed IGES numeric literal ' + repr(text) + '.')
    digits = whole + fraction
    if len(digits) > MAX_NUMBER_CHARS:
        raise ModelError(
            'MODEL_LIMIT',
            what + ': the numeric literal is longer than ' +
            str(MAX_NUMBER_CHARS) + ' characters.', value=text)
    value = Q(int(digits), 10 ** len(fraction)) if digits else Q(0)
    if exponent > 0:
        value = value * 10 ** exponent
    elif exponent < 0:
        value = value / 10 ** (-exponent)
    if negative:
        value = -value
    return _bounded_kernel_value(value, what)


def _rational_sqrt(value):
    """Exact nonnegative rational square root, or None."""
    exact = Q(value)
    if exact < 0:
        return None
    numerator = isqrt(exact.numerator)
    denominator = isqrt(exact.denominator)
    if numerator * numerator != exact.numerator \
            or denominator * denominator != exact.denominator:
        return None
    return Q(numerator, denominator)


# ---------------------------------------------------------------------------
# parsed parameter values and document model
# ---------------------------------------------------------------------------

class _Value:
    """One IGES parameter value: an exact number or a Hollerith string."""

    __slots__ = ('value', 'integer', 'text')

    def __init__(self, value, integer, text):
        self.value = value
        self.integer = integer
        self.text = text


class _Entity:
    """One IGES entity: Directory Entry fields plus Parameter Data values."""

    __slots__ = ('index', 'de', 'kind', 'form', 'transform', 'pointer',
                 'count', 'data', 'params')

    def __init__(self, index, kind, form, transform):
        self.index = index
        self.de = 2 * index + 1
        self.kind = kind
        self.form = form
        self.transform = transform
        self.pointer = 0
        self.count = 0
        self.data = ''
        self.params = None


class _Document:
    """Parsed IGES file: entity table, delimiters, unit scale and file name."""

    __slots__ = ('entities', 'parameter_delimiter', 'record_delimiter',
                 'scale', 'unit_flag', 'unit_name', 'name')

    def __init__(self):
        self.entities = []
        self.parameter_delimiter = ','
        self.record_delimiter = ';'
        self.scale = Q(1)
        self.unit_flag = 2
        self.unit_name = ''
        self.name = None


class _Context:
    """Per-import caches and claims used during shell reconstruction."""

    __slots__ = ('document', 'scale', 'points', 'directions', 'transforms',
                 'curves', 'surfaces', 'vertex_lists', 'edge_lists', 'loops',
                 'faces', 'shells', 'claims')

    def __init__(self, document):
        self.document = document
        self.scale = document.scale
        self.points = {}
        self.directions = {}
        self.transforms = {}
        self.curves = {}
        self.surfaces = {}
        self.vertex_lists = {}
        self.edge_lists = {}
        self.loops = {}
        self.faces = {}
        self.shells = {}
        self.claims = {'shells': {}, 'faces': {}, 'loops': {}}


# ---------------------------------------------------------------------------
# section / record validation
# ---------------------------------------------------------------------------

def _sequence_number(record, what, record_number):
    """Read the seven-column IGES record sequence number field."""
    text = record[73:80].strip()
    if not text or not text.isdigit():
        raise ModelError(
            'INVALID_FORMAT',
            what + ': record ' + str(record_number) +
            ' has a malformed sequence number field.', record=record_number)
    return int(text)


def _split_records(text):
    """Split the file into validated 80-column IGES records."""
    normalized = text.replace('\r\n', '\n').replace('\r', '\n')
    if normalized.endswith('\n'):
        normalized = normalized[:-1]
    records = normalized.split('\n')
    if not records or records == ['']:
        raise ModelError('INVALID_FORMAT',
                         'The IGES text is empty.')
    if len(records) > MAX_RECORDS:
        raise ModelError(
            'MODEL_LIMIT',
            'The IGES file has ' + str(len(records)) + ' records; the importer '
            'accepts at most ' + str(MAX_RECORDS) + '.',
            records=len(records), limit=MAX_RECORDS)
    for position, record in enumerate(records):
        number = position + 1
        if len(record) != _LINE_WIDTH:
            raise ModelError(
                'INVALID_FORMAT',
                'IGES record ' + str(number) + ' has ' + str(len(record)) +
                ' columns; every record must be exactly 80 ASCII columns.',
                record=number, width=len(record))
        for character in record:
            if not _MIN_PRINTABLE <= ord(character) <= _MAX_PRINTABLE:
                raise ModelError(
                    'INVALID_FORMAT',
                    'IGES record ' + str(number) + ' contains a '
                    'non-printable or non-ASCII character.', record=number)
        section = record[_SECTION_COLUMN]
        if section not in 'SGDPT':
            raise ModelError(
                'INVALID_FORMAT',
                'IGES record ' + str(number) + ' has section identifier ' +
                repr(section) + '; expected S, G, D, P or T.', record=number,
                section=section)
    return records


def _split_sections(records):
    """Group validated records into sections and check order and counts."""
    groups = {'S': [], 'G': [], 'D': [], 'P': [], 'T': []}
    order = []
    for record in records:
        section = record[_SECTION_COLUMN]
        if not order or order[-1] != section:
            order.append(section)
        groups[section].append(record)
    if order not in (['S', 'G', 'D', 'P', 'T'], ['G', 'D', 'P', 'T']):
        raise ModelError(
            'INVALID_FORMAT',
            'IGES sections must appear in Start, Global, Directory Entry, '
            'Parameter Data, Terminate order exactly once each.',
            sections=order)
    if len(groups['T']) != 1:
        raise ModelError(
            'INVALID_FORMAT',
            'The IGES file must contain exactly one Terminate record.',
            terminateRecords=len(groups['T']))
    if not groups['G']:
        raise ModelError('INVALID_FORMAT',
                         'The IGES file has no Global section records.')
    if not groups['D']:
        raise ModelError(
            'INVALID_FORMAT',
            'The IGES file has no Directory Entry records.')
    for letter in ('S', 'G', 'P'):
        for position, record in enumerate(groups[letter]):
            _sequence_number(record, 'IGES ' + letter + ' section',
                             position + 1)
    for position, record in enumerate(groups['D']):
        number = _sequence_number(record, 'IGES Directory Entry section',
                                  position + 1)
        if number != position + 1:
            raise ModelError(
                'INVALID_FORMAT',
                'IGES Directory Entry sequence numbers must be consecutive '
                'starting at 1.', record=position + 1, sequence=number)
    if len(groups['D']) % 2 != 0:
        raise ModelError(
            'INVALID_FORMAT',
            'The IGES Directory Entry section has an odd number of records; '
            'every entity needs exactly two records.')
    counts = {letter: len(groups[letter]) for letter in 'SGDP'}
    return groups, counts


def _validate_terminate(records, counts):
    """Validate the Terminate record layout and its declared section counts."""
    record = records[0]
    if record[0] != 'S' or record[8] != 'G' or record[16] != 'D' \
            or record[24] != 'P' or record[_SECTION_COLUMN] != 'T':
        raise ModelError(
            'INVALID_FORMAT',
            'The IGES Terminate record does not have the required '
            'S/G/D/P/T column layout.')
    if record[32:72].strip():
        raise ModelError(
            'INVALID_FORMAT',
            'The IGES Terminate record must leave columns 33-72 blank.')
    declared = {}
    for letter, start in (('S', 1), ('G', 9), ('D', 17), ('P', 25)):
        text = record[start:start + 7].strip()
        if not text.isdigit():
            raise ModelError(
                'INVALID_FORMAT',
                'The IGES Terminate record has a malformed ' + letter +
                ' record count field.')
        declared[letter] = int(text)
    for letter in 'SGDP':
        if declared[letter] != counts[letter]:
            raise ModelError(
                'INVALID_FORMAT',
                'The IGES Terminate record declares ' + str(declared[letter]) +
                ' ' + letter + ' record(s) but the file contains ' +
                str(counts[letter]) + '.')
    terminate_count = record[73:80].strip()
    if not terminate_count.isdigit() or int(terminate_count) != 1:
        raise ModelError(
            'INVALID_FORMAT',
            'The IGES Terminate record sequence field must be 0000001.')


def _parse_hollerith(text, position, what):
    """Read one Hollerith constant starting at ``position``."""
    start = position
    while position < len(text) and text[position].isdigit():
        position += 1
    if position == start:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': expected a Hollerith constant (length H text).')
    count_text = text[start:position]
    if len(count_text) > 7:
        raise ModelError('MODEL_LIMIT',
                         what + ': the Hollerith length is too long.')
    if position >= len(text) or text[position] != 'H':
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': a Hollerith constant must give its length followed by H.')
    count = int(count_text)
    if count > MAX_HOLLERITH:
        raise ModelError(
            'MODEL_LIMIT',
            what + ': the Hollerith length ' + str(count) + ' exceeds the '
            'supported budget of ' + str(MAX_HOLLERITH) + '.',
            length=count, limit=MAX_HOLLERITH)
    position += 1
    if position + count > len(text):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the Hollerith constant runs past the Global section.')
    return text[position:position + count], position + count


def _tokenize(text, position, parameter_delimiter, record_delimiter, what):
    """Tokenise one free-format IGES parameter data stream exactly."""
    tokens = []
    length = len(text)
    expect_delimiter = False
    while True:
        while position < length and text[position] in ' \t':
            position += 1
        if position >= length:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': the parameter data does not end with the record '
                'delimiter ' + repr(record_delimiter) + '.')
        if text.startswith(record_delimiter, position):
            position += len(record_delimiter)
            while position < length and text[position] in ' \t':
                position += 1
            if position != length:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': unexpected data after the record delimiter ' +
                    repr(record_delimiter) + '.')
            return tokens
        if text.startswith(parameter_delimiter, position):
            position += len(parameter_delimiter)
            expect_delimiter = False
            continue
        if expect_delimiter:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': missing parameter delimiter at character ' +
                str(position + 1) + '.')
        match = _HOLLERITH.match(text, position)
        if match is not None:
            count = int(match.group(1))
            if count > MAX_HOLLERITH:
                raise ModelError(
                    'MODEL_LIMIT',
                    what + ': a Hollerith parameter is longer than ' +
                    str(MAX_HOLLERITH) + ' characters.')
            start = match.end()
            if start + count > length:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': a Hollerith parameter runs past the parameter '
                    'data.')
            tokens.append(_Value(text[start:start + count], False, None))
            position = start + count
            expect_delimiter = True
        else:
            match = _NUMBER.match(text, position)
            if match is None:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': malformed parameter token at character ' +
                    str(position + 1) + '.')
            token = match.group(0)
            position = match.end()
            value = _exact_number(token, what)
            tokens.append(_Value(value, _integer_text(token), token))
            expect_delimiter = True
        if len(tokens) > MAX_PARAMETER_VALUES:
            raise ModelError(
                'MODEL_LIMIT',
                what + ': the parameter data has more than ' +
                str(MAX_PARAMETER_VALUES) + ' values.',
                limit=MAX_PARAMETER_VALUES)


def _value_number(value, what):
    """Exact Fraction of one numeric parameter value."""
    if not isinstance(value, _Value) or isinstance(value.value, str):
        raise ModelError('INVALID_TOPOLOGY',
                         what + ' must be an exact numeric IGES value.')
    return value.value


def _value_integer(value, what):
    """Python integer of one INTEGER parameter value."""
    if not isinstance(value, _Value) or isinstance(value.value, str) \
            or not value.integer:
        raise ModelError('INVALID_TOPOLOGY',
                         what + ' must be an IGES INTEGER value.')
    number = value.value
    if abs(number) > MAX_INTEGER_ABS:
        raise ModelError(
            'MODEL_LIMIT',
            what + ': the integer value ' + _number_text(number) +
            ' exceeds the supported range.')
    return int(number)


def _value_string(value, what):
    """Text of one Hollerith parameter value."""
    if not isinstance(value, _Value) or not isinstance(value.value, str):
        raise ModelError('INVALID_TOPOLOGY',
                         what + ' must be a Hollerith string value.')
    return value.value


# ---------------------------------------------------------------------------
# Global section
# ---------------------------------------------------------------------------

def _parse_global(records):
    """Parse the Global section delimiters and parameter list."""
    data = ''.join(record[:_DATA_COLUMNS] for record in records)
    parameter_delimiter, position = _parse_hollerith(
        data, 0, 'Global parameter 1 (parameter delimiter)')
    if not parameter_delimiter:
        raise ModelError(
            'INVALID_TOPOLOGY',
            'The IGES Global parameter 1 declares an empty parameter '
            'delimiter.')
    if not data.startswith(parameter_delimiter, position):
        raise ModelError(
            'INVALID_TOPOLOGY',
            'The IGES Global section does not separate its first two '
            'parameters with the declared parameter delimiter.')
    position += len(parameter_delimiter)
    record_delimiter, position = _parse_hollerith(
        data, position, 'Global parameter 2 (record delimiter)')
    if not record_delimiter:
        raise ModelError(
            'INVALID_TOPOLOGY',
            'The IGES Global parameter 2 declares an empty record delimiter.')
    if parameter_delimiter == record_delimiter:
        raise ModelError(
            'INVALID_TOPOLOGY',
            'The IGES Global parameter and record delimiters must differ.')
    if not data.startswith(parameter_delimiter, position):
        raise ModelError(
            'INVALID_TOPOLOGY',
            'The IGES Global section does not separate its second parameter '
            'from its parameters with the declared parameter delimiter.')
    position += len(parameter_delimiter)
    values = _tokenize(data, position, parameter_delimiter, record_delimiter,
                       'Global section')
    if len(values) > MAX_GLOBAL_PARAMETERS:
        raise ModelError(
            'MODEL_LIMIT',
            'The IGES Global section has more than ' +
            str(MAX_GLOBAL_PARAMETERS) + ' parameters.',
            parameters=len(values), limit=MAX_GLOBAL_PARAMETERS)
    return parameter_delimiter, record_delimiter, values


def _parse_global_values(document, values):
    """Resolve the units, model space scale and name from Global parameters."""
    if len(values) < 22:
        raise ModelError(
            'INVALID_TOPOLOGY',
            'The IGES Global section has only ' + str(len(values)) +
            ' parameters after the delimiters; the standard 24 fields through '
            'the drafting standard are required.')
    product_name = _value_string(
        values[0], 'Global parameter 3 (product identification from sender)')
    file_name = _value_string(
        values[1], 'Global parameter 4 (file name)')
    scale = _value_number(values[10],
                          'Global parameter 13 (model space scale)')
    unit_flag = _value_integer(values[11],
                               'Global parameter 14 (units flag)')
    unit_name = _value_string(values[12],
                              'Global parameter 15 (units name)')
    if scale <= 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            'The IGES Global model space scale must be positive.',
            scale=_number_text(scale))
    factor = _UNIT_FLAG_FACTORS_MM.get(unit_flag)
    if factor is None:
        name = _UNIT_FLAG_NAMES.get(unit_flag, 'unknown')
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            'The IGES Global unit flag ' + str(unit_flag) + ' (' + name +
            ') has no exact millimetre conversion; supported flags are ' +
            ', '.join(str(flag) for flag in sorted(_UNIT_FLAG_FACTORS_MM)) +
            '.', unitFlag=unit_flag, unitName=name,
            supportedFlags=sorted(_UNIT_FLAG_FACTORS_MM))
    document.scale = factor * scale
    document.unit_flag = unit_flag
    document.unit_name = unit_name.strip()
    name = product_name.strip()
    if not name:
        name = file_name.strip()
        if name.lower().endswith('.igs'):
            name = name[:-4]
    document.name = name or None


# ---------------------------------------------------------------------------
# Directory Entry / Parameter Data linking
# ---------------------------------------------------------------------------

def _field_integer(record, start, end, what, record_number, optional=False):
    """Parse one right-justified numeric Directory Entry field."""
    text = record[start:end].strip()
    if not text:
        if optional:
            return 0
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ' of IGES record ' + str(record_number) + ' is blank.',
            record=record_number, field=what)
    if not text.isdigit():
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ' of IGES record ' + str(record_number) +
            ' is not an unsigned integer.', record=record_number, field=what)
    if len(text) > MAX_INTEGER_DIGITS:
        raise ModelError(
            'MODEL_LIMIT',
            what + ' of IGES record ' + str(record_number) +
            ' exceeds the supported integer range.', record=record_number)
    return int(text)


def _parse_directory(document, records):
    """Parse the Directory Entry section into the entity table."""
    entity_count = len(records) // 2
    if entity_count > MAX_ENTITIES:
        raise ModelError(
            'MODEL_LIMIT',
            'The IGES file defines ' + str(entity_count) + ' entities; the '
            'importer accepts at most ' + str(MAX_ENTITIES) + '.',
            entities=entity_count, limit=MAX_ENTITIES)
    entities = []
    for index in range(entity_count):
        first_number = 2 * index + 1
        second_number = 2 * index + 2
        first = records[2 * index]
        second = records[2 * index + 1]
        kind = _field_integer(first, 0, 8, 'entity type', first_number)
        kind_second = _field_integer(second, 0, 8, 'entity type',
                                     second_number)
        if kind != kind_second:
            raise ModelError(
                'INVALID_TOPOLOGY',
                'IGES entity ' + str(index + 1) + ' has mismatched entity '
                'type fields in its two Directory Entry records.',
                entity='D' + str(first_number), first=kind, second=kind_second)
        pointer = _field_integer(first, 8, 16, 'parameter data pointer',
                                 first_number)
        if pointer <= 0:
            raise ModelError(
                'INVALID_TOPOLOGY',
                'IGES entity D' + str(first_number) + ' has no Parameter Data '
                'pointer.', entity='D' + str(first_number))
        count = _field_integer(second, 24, 32, 'parameter data record count',
                               second_number)
        if count <= 0:
            raise ModelError(
                'INVALID_TOPOLOGY',
                'IGES entity D' + str(first_number) + ' declares no Parameter '
                'Data records.', entity='D' + str(first_number))
        form = _field_integer(second, 32, 40, 'form number', second_number,
                              optional=True)
        transform_pointer = _field_integer(
            first, 48, 56, 'transformation matrix pointer', first_number,
            optional=True)
        transform = None
        if transform_pointer:
            if transform_pointer % 2 != 1:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'IGES entity D' + str(first_number) + ' has the invalid '
                    'transformation matrix pointer ' +
                    str(transform_pointer) + '; an odd Directory Entry '
                    'sequence number is required.',
                    entity='D' + str(first_number))
            transform = (transform_pointer - 1) // 2
            if transform >= entity_count:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'IGES entity D' + str(first_number) + ' references the '
                    'undefined transformation matrix pointer ' +
                    str(transform_pointer) + '.',
                    entity='D' + str(first_number))
        entity = _Entity(index, kind, form, transform)
        entity.pointer = pointer
        entity.count = count
        entities.append(entity)
    for entity in entities:
        if entity.transform is not None:
            target = entities[entity.transform]
            if target.kind != 124:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'IGES entity D' + str(entity.de) + ' references ' +
                    _type_label(target.kind) + ' as its transformation '
                    'matrix; a 124 Transformation Matrix is required.',
                    entity='D' + str(entity.de))
    document.entities = entities
    return entities


def _parse_parameter_data(document, entities, records):
    """Verify Parameter Data pointers and attach each entity data stream."""
    if len(records) > MAX_RECORDS:
        raise ModelError(
            'MODEL_LIMIT',
            'The IGES Parameter Data section is larger than the importer '
            'budget.', records=len(records), limit=MAX_RECORDS)
    covered = [False] * len(records)
    for entity in entities:
        start = entity.pointer - 1
        if start < 0 or start + entity.count > len(records):
            raise ModelError(
                'INVALID_TOPOLOGY',
                'IGES entity D' + str(entity.de) + ' points at Parameter Data '
                'records ' + str(entity.pointer) + '..' +
                str(entity.pointer + entity.count - 1) + ' outside the ' +
                str(len(records)) + '-record section.',
                entity='D' + str(entity.de))
        chunks = []
        for offset in range(entity.count):
            record_index = start + offset
            record_number = record_index + 1
            record = records[record_index]
            if covered[record_index]:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'IGES Parameter Data record ' + str(record_number) +
                    ' is claimed by more than one entity.')
            covered[record_index] = True
            if record[_PARAMETER_COLUMNS] != ' ':
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'IGES Parameter Data record ' + str(record_number) +
                    ' must leave column 65 blank.')
            pointer_text = record[65:72].strip()
            if not pointer_text.isdigit():
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'IGES Parameter Data record ' + str(record_number) +
                    ' has a malformed Directory Entry pointer field.')
            if int(pointer_text) != entity.de:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'IGES Parameter Data record ' + str(record_number) +
                    ' points at D' + pointer_text + ' but belongs to entity '
                    'D' + str(entity.de) + '.',
                    record=record_number)
            chunks.append(record[:_PARAMETER_COLUMNS])
        entity.data = ''.join(chunks)
    for record_index, seen in enumerate(covered):
        if not seen:
            raise ModelError(
                'INVALID_TOPOLOGY',
                'IGES Parameter Data record ' + str(record_index + 1) +
                ' is not referenced by any Directory Entry.')
    return entities


def _parse_entity_parameters(document, entities):
    """Tokenise supported entity parameter data and gate unsupported types."""
    for entity in entities:
        if entity.kind not in _SUPPORTED_TYPE_NAMES \
                and entity.kind not in _IGNORED_TYPE_NAMES:
            name = _UNSUPPORTED_TYPE_NAMES.get(entity.kind, 'unknown entity')
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                'IGES entity D' + str(entity.de) + ' is a ' + name + ' (' +
                _type_label(entity.kind) + '); exact import supports only the '
                'watertight planar/axial B-rep subset written by '
                'iges_exchange.', entity='D' + str(entity.de),
                entityType=entity.kind, entityName=name,
                supported=sorted(_SUPPORTED_TYPE_NAMES))
    for entity in entities:
        if entity.kind in _IGNORED_TYPE_NAMES:
            entity.params = []
            continue
        values = _tokenize(
            entity.data, 0, document.parameter_delimiter,
            document.record_delimiter,
            'Entity D' + str(entity.de) + ' parameter data')
        if not values:
            raise ModelError(
                'INVALID_TOPOLOGY',
                'IGES entity D' + str(entity.de) + ' has empty Parameter '
                'Data.', entity='D' + str(entity.de))
        declared = _value_integer(
            values[0], 'the leading entity type number of D' + str(entity.de))
        if declared != entity.kind:
            raise ModelError(
                'INVALID_TOPOLOGY',
                'IGES entity D' + str(entity.de) + ' starts its Parameter Data '
                'with type ' + str(declared) + ' instead of ' +
                str(entity.kind) + '.', entity='D' + str(entity.de))
        entity.params = values[1:]
    return entities


def _parse_document(text):
    """Parse one IGES 5.3 text and return the document model."""
    records = _split_records(text)
    sections, counts = _split_sections(records)
    _validate_terminate(sections['T'], counts)
    parameter_delimiter, record_delimiter, values = _parse_global(
        sections['G'])
    document = _Document()
    document.parameter_delimiter = parameter_delimiter
    document.record_delimiter = record_delimiter
    _parse_global_values(document, values)
    entities = _parse_directory(document, sections['D'])
    _parse_parameter_data(document, entities, sections['P'])
    _parse_entity_parameters(document, entities)
    return document


# ---------------------------------------------------------------------------
# entity / parameter access helpers
# ---------------------------------------------------------------------------

def _entity(context, index, what):
    """Resolve one entity index, failing closed for an undefined entity."""
    entities = context.document.entities
    if type(index) is not int or not 0 <= index < len(entities):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': entity ' + str(index) + ' is not defined.')
    return entities[index]


def _entity_by_pointer(context, pointer, what, expected=None):
    """Resolve an odd IGES Directory Entry pointer to an entity index."""
    if type(pointer) is not int or pointer <= 0 or pointer % 2 != 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + str(pointer) + ' is not a valid IGES entity pointer '
            '(an odd Directory Entry sequence number is required).',
            pointer=pointer)
    index = (pointer - 1) // 2
    entity = _entity(context, index, what)
    if expected is not None and entity.kind not in expected:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': pointer ' + str(pointer) + ' refers to ' +
            _type_label(entity.kind) + '; expected ' +
            ', '.join(_type_label(kind) for kind in expected) + '.',
            pointer=pointer, entityType=entity.kind)
    return index


def _param(entity, position, what):
    if position >= len(entity.params):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ' of IGES entity D' + str(entity.de) + ' is missing '
            'parameter ' + str(position + 1) + '.',
            entity='D' + str(entity.de))
    return entity.params[position]


def _param_number(entity, position, what):
    return _value_number(
        _param(entity, position, what),
        what + ' of IGES entity D' + str(entity.de))


def _param_integer(entity, position, what):
    return _value_integer(
        _param(entity, position, what),
        what + ' of IGES entity D' + str(entity.de))


def _param_entity(context, entity, position, what, expected=None):
    pointer = _param_integer(entity, position, what)
    return _entity_by_pointer(
        context, pointer, what + ' of IGES entity D' + str(entity.de),
        expected)


def _require_arity(entity, allowed, what):
    if len(entity.params) not in allowed:
        expected = ' or '.join(str(value) for value in allowed)
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ' of IGES entity D' + str(entity.de) + ' (' +
            _type_label(entity.kind) + ') has ' + str(len(entity.params)) +
            ' parameters; expected ' + expected + '.',
            entity='D' + str(entity.de))


def _require_untransformed(entity, what):
    if entity.transform is not None:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ' of IGES entity D' + str(entity.de) + ' carries a '
            'transformation matrix; transformed topological entities are '
            'outside the supported exact subset.',
            entity='D' + str(entity.de))


# ---------------------------------------------------------------------------
# exact rigid transformations (124)
# ---------------------------------------------------------------------------

def _matrix_transform(context, entity, what):
    """Resolve one 124 entity to an exact rigid 3x4 transformation."""
    if entity.kind != 124:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(entity.kind) + ' is not a 124 '
            'Transformation Matrix.')
    _require_arity(entity, (12,), 'Transformation Matrix')
    values = [_param_number(entity, position, 'matrix entry')
              for position in range(12)]
    rows = tuple(tuple(values[4 * row + column] for column in range(3))
                 for row in range(3))
    translation = tuple(values[4 * row + 3] for row in range(3))
    for first in range(3):
        for second in range(3):
            expected = Q(1) if first == second else Q(0)
            if dot(rows[first], rows[second]) != expected:
                raise ModelError(
                    'UNSUPPORTED_EXACT_OPERATION',
                    'The IGES transformation matrix D' + str(entity.de) +
                    ' is not an exact orthonormal rigid placement (row ' +
                    str(first + 1) + ' . row ' + str(second + 1) + ' = ' +
                    _number_text(dot(rows[first], rows[second])) +
                    '); scaled, sheared or non-unit transformations cannot be '
                    'applied exactly.', entity='D' + str(entity.de))
    determinant = dot(rows[0], cross(rows[1], rows[2]))
    if determinant == -1:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            'The IGES transformation matrix D' + str(entity.de) + ' is a '
            'reflection (determinant -1); mirrored placements are outside the '
            'exact solid subset.', entity='D' + str(entity.de))
    if determinant != 1:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            'The IGES transformation matrix D' + str(entity.de) +
            ' does not have determinant +1.', entity='D' + str(entity.de))
    return {'rows': rows, 'translation': translation}


def _compose_transforms(outer, inner):
    """Return the exact rigid transformation outer(inner(point))."""
    inner_rows = inner['rows']
    rows = []
    for row in outer['rows']:
        rows.append(tuple(
            dot(row, (inner_rows[0][column], inner_rows[1][column],
                      inner_rows[2][column]))
            for column in range(3)))
    translation = add(
        tuple(dot(row, inner['translation']) for row in outer['rows']),
        outer['translation'])
    return {'rows': tuple(rows), 'translation': translation}


def _transform_for_entity(context, entity, what):
    """Resolve the exact composed rigid transformation of one entity."""
    if entity.transform is None:
        return None
    cached = context.transforms.get(entity.index)
    if cached is not None:
        return cached
    chain = []
    current = entity
    seen = set()
    while current.transform is not None:
        if current.index in seen:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': the IGES transformation matrix pointers form a '
                'cycle.', entity='D' + str(current.de))
        seen.add(current.index)
        if len(chain) >= MAX_TRANSFORM_DEPTH:
            raise ModelError(
                'MODEL_LIMIT',
                what + ': the IGES transformation chain is deeper than ' +
                str(MAX_TRANSFORM_DEPTH) + ' matrices.',
                limit=MAX_TRANSFORM_DEPTH)
        target = _entity(context, current.transform,
                        what + ' transformation matrix')
        if target.kind != 124:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': the transformation pointer of D' + str(current.de) +
                ' refers to ' + _type_label(target.kind) + '; a 124 '
                'Transformation Matrix is required.',
                entity='D' + str(current.de))
        chain.append(target)
        current = target
    result = None
    for matrix_entity in chain:
        matrix = _matrix_transform(context, matrix_entity, what)
        result = matrix if result is None \
            else _compose_transforms(matrix, result)
    context.transforms[entity.index] = result
    return result


def _apply_point(transform, point):
    """Apply one exact rigid transformation to a point."""
    if transform is None:
        return point
    rows = transform['rows']
    return add(tuple(dot(row, point) for row in rows),
               transform['translation'])


def _apply_vector(transform, vector):
    """Apply the rotation part of one exact rigid transformation."""
    if transform is None:
        return vector
    return tuple(dot(row, vector) for row in transform['rows'])


def _scaled_point(context, point):
    """Convert one file-space point to exact millimetres."""
    if context.scale == 1:
        return tuple(point)
    return tuple(value * context.scale for value in point)


def _scaled_length(context, value):
    if context.scale == 1:
        return value
    return value * context.scale


def _exact_unit_direction(vector, what):
    """Exact unit vector from direction ratios, or fail closed."""
    squared = dot(vector, vector)
    if squared == 0:
        raise ModelError('INVALID_TOPOLOGY', what + ' is the zero vector.')
    if squared == 1:
        return vector
    root = _rational_sqrt(squared)
    if root is None:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ' is not an exact rational unit direction (squared length ' +
            _number_text(squared) + '); normalising it requires an irrational '
            'factor and the native representation needs exact unit axes.',
            squaredLength=_number_text(squared))
    return tuple(value / root for value in vector)


# ---------------------------------------------------------------------------
# geometry resolvers (exact millimetres)
# ---------------------------------------------------------------------------

def _point_geometry(context, index, what):
    """Resolve one 116 Point to an exact millimetre point."""
    cached = context.points.get(index)
    if cached is not None:
        return cached
    entity = _entity(context, index, what)
    if entity.kind != 116:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': expected a ' + _type_label(116) + '; found ' +
            _type_label(entity.kind) + '.', entity='D' + str(entity.de))
    _require_arity(entity, (3, 4), 'Point')
    coordinates = tuple(
        _param_number(entity, position, 'point coordinate')
        for position in range(3))
    if len(entity.params) == 4:
        _param_integer(entity, 3, 'point display symbol pointer')
    transform = _transform_for_entity(context, entity, what)
    point = _scaled_point(context, _apply_point(transform, coordinates))
    for value in point:
        _bounded_kernel_value(value, what + ' coordinate')
    context.points[index] = point
    return point


def _direction_geometry(context, index, what):
    """Resolve one 123 Direction to its exact ratio vector."""
    cached = context.directions.get(index)
    if cached is not None:
        return cached
    entity = _entity(context, index, what)
    if entity.kind != 123:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': expected a ' + _type_label(123) + '; found ' +
            _type_label(entity.kind) + '.', entity='D' + str(entity.de))
    _require_arity(entity, (3,), 'Direction')
    ratios = tuple(
        _param_number(entity, position, 'direction ratio')
        for position in range(3))
    if not any(ratios):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(123) + ' D' + str(entity.de) +
            ' is the zero vector.', entity='D' + str(entity.de))
    transform = _transform_for_entity(context, entity, what)
    direction = _apply_vector(transform, ratios)
    context.directions[index] = direction
    return direction


def _line_geometry(context, index, what):
    """Resolve one 110 Line to an exact model-space segment."""
    cached = context.curves.get(index)
    if cached is not None:
        return cached
    entity = _entity(context, index, what)
    if entity.kind != 110:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': expected a ' + _type_label(110) + '; found ' +
            _type_label(entity.kind) + '.', entity='D' + str(entity.de))
    _require_arity(entity, (6,), 'Line')
    values = [_param_number(entity, position, 'line endpoint coordinate')
              for position in range(6)]
    transform = _transform_for_entity(context, entity, what)
    start = _scaled_point(context, _apply_point(transform,
                                                tuple(values[0:3])))
    end = _scaled_point(context, _apply_point(transform,
                                              tuple(values[3:6])))
    if start == end:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(110) + ' D' + str(entity.de) +
            ' has zero length.', entity='D' + str(entity.de))
    curve = {'kind': 'line', 'start': start, 'end': end,
             'direction': sub(end, start)}
    context.curves[index] = curve
    return curve


def _arc_geometry(context, index, what):
    """Resolve one 100 Circular Arc to an exact full-circle record.

    The seven local parameters are read in standard IGES order
    (ZT, start X/Y, end X/Y, centre X/Y).  The reference writer stores
    (ZT, centre X/Y, start X/Y, end X/Y); the layouts are distinguished
    exactly by which two of the three point pairs coincide.  Only full
    circles (start == end) are supported.
    """
    cached = context.curves.get(index)
    if cached is not None:
        return cached
    entity = _entity(context, index, what)
    if entity.kind != 100:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': expected a ' + _type_label(100) + '; found ' +
            _type_label(entity.kind) + '.', entity='D' + str(entity.de))
    if entity.form not in (0, 1):
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ': ' + _type_label(100) + ' D' + str(entity.de) +
            ' has the unsupported form ' + str(entity.form) + '.',
            entity='D' + str(entity.de))
    _require_arity(entity, (7,), 'Circular Arc')
    zt = _param_number(entity, 0, 'arc plane ZT')
    first = (_param_number(entity, 1, 'arc start X'),
             _param_number(entity, 2, 'arc start Y'))
    second = (_param_number(entity, 3, 'arc end X'),
              _param_number(entity, 4, 'arc end Y'))
    third = (_param_number(entity, 5, 'arc centre X'),
             _param_number(entity, 6, 'arc centre Y'))
    if first == second:
        centre_local = third
        seam_local = first
    elif second == third:
        centre_local = first
        seam_local = second
    else:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ': ' + _type_label(100) + ' D' + str(entity.de) +
            ' is a partial circular arc; only full circles (start == end) are '
            'inside the exact subset.', entity='D' + str(entity.de),
            suggestion='Export full circular edges only.')
    transform = _transform_for_entity(context, entity, what)
    centre = _scaled_point(context, _apply_point(
        transform, (centre_local[0], centre_local[1], zt)))
    seam = _scaled_point(context, _apply_point(
        transform, (seam_local[0], seam_local[1], zt)))
    normal = _apply_vector(transform, (Q(0), Q(0), Q(1)))
    offset = sub(seam, centre)
    radius = _rational_sqrt(dot(offset, offset))
    if radius is None:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ': the radius of ' + _type_label(100) + ' D' +
            str(entity.de) + ' is not an exact rational length (squared '
            'radius ' + _number_text(dot(offset, offset)) + '); the native '
            'circle requires an exact rational radius.',
            entity='D' + str(entity.de))
    if radius == 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(100) + ' D' + str(entity.de) +
            ' has zero radius.', entity='D' + str(entity.de))
    if dot(offset, normal) != 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the seam point of ' + _type_label(100) + ' D' +
            str(entity.de) + ' is not on its arc plane.',
            entity='D' + str(entity.de))
    reference = tuple(value / radius for value in offset)
    curve = {'kind': 'circle', 'centre': centre, 'normal': normal,
             'reference': reference, 'radius': radius, 'seam': seam,
             'ccw_sign': 1 if entity.form == 0 else -1}
    context.curves[index] = curve
    return curve


def _curve_geometry(context, index, what):
    """Resolve an edge curve entity to a line or full-circle record."""
    entity = _entity(context, index, what)
    if entity.kind == 110:
        return _line_geometry(context, index, what)
    if entity.kind == 100:
        return _arc_geometry(context, index, what)
    raise ModelError(
        'UNSUPPORTED_EXACT_OPERATION',
        what + ': edge curve ' + _type_label(entity.kind) + ' D' +
        str(entity.de) + ' is outside the exact line/full-circle subset.',
        entity='D' + str(entity.de), entityType=entity.kind)


def _plane_surface(context, entity, what):
    """Resolve one 190 Plane Surface (writer reference layout or coordinates)."""
    cached = context.surfaces.get(entity.index)
    if cached is not None:
        return cached
    _require_arity(entity, (3, 6, 9), 'Plane Surface')
    if len(entity.params) == 3:
        if entity.transform is not None:
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                what + ': ' + _type_label(190) + ' D' + str(entity.de) +
                ' combines entity-pointer parameters with a transformation '
                'matrix; that layout is outside the supported exact subset.',
                entity='D' + str(entity.de))
        location_index = _param_entity(context, entity, 0, 'plane location',
                                       (116,))
        normal_index = _param_entity(context, entity, 1, 'plane normal',
                                     (123,))
        reference_index = _param_entity(
            context, entity, 2, 'plane reference direction', (123,))
        location = _point_geometry(context, location_index, 'plane location')
        normal = _direction_geometry(context, normal_index, 'plane normal')
        reference = _direction_geometry(context, reference_index,
                                        'plane reference direction')
        if dot(normal, reference) != 0:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': the reference direction of ' + _type_label(190) +
                ' D' + str(entity.de) + ' is not perpendicular to its normal.',
                entity='D' + str(entity.de))
        result = {'kind': 'plane', 'layout': 'references',
                  'location': location, 'normal': normal,
                  'reference': reference}
    else:
        values = [_param_number(entity, position, 'plane parameter')
                  for position in range(len(entity.params))]
        transform = _transform_for_entity(context, entity, what)
        location = _scaled_point(
            context, _apply_point(transform, tuple(values[0:3])))
        normal = _apply_vector(transform, tuple(values[3:6]))
        if not any(normal):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': ' + _type_label(190) + ' D' + str(entity.de) +
                ' has a zero normal.', entity='D' + str(entity.de))
        reference = None
        if len(values) == 9:
            reference = _apply_vector(transform, tuple(values[6:9]))
            if not any(reference):
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': ' + _type_label(190) + ' D' + str(entity.de) +
                    ' has a zero reference direction.',
                    entity='D' + str(entity.de))
            if dot(normal, reference) != 0:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': the reference direction of ' +
                    _type_label(190) + ' D' + str(entity.de) +
                    ' is not perpendicular to its normal.',
                    entity='D' + str(entity.de))
        result = {'kind': 'plane', 'layout': 'coordinates',
                  'location': location, 'normal': normal,
                  'reference': reference}
    context.surfaces[entity.index] = result
    return result


def _cylinder_surface(context, entity, what):
    """Resolve one 192 Right Circular Cylinder."""
    cached = context.surfaces.get(entity.index)
    if cached is not None:
        return cached
    _require_arity(entity, (4, 7, 10), 'Right Circular Cylinder')
    if len(entity.params) == 4:
        if entity.transform is not None:
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                what + ': ' + _type_label(192) + ' D' + str(entity.de) +
                ' combines entity-pointer parameters with a transformation '
                'matrix; that layout is outside the supported exact subset.',
                entity='D' + str(entity.de))
        location_index = _param_entity(context, entity, 0, 'cylinder location',
                                       (116,))
        axis_index = _param_entity(context, entity, 1, 'cylinder axis', (123,))
        radius = _scaled_length(
            context, _param_number(entity, 2, 'cylinder radius'))
        reference_index = _param_entity(
            context, entity, 3, 'cylinder reference direction', (123,))
        location = _point_geometry(context, location_index,
                                   'cylinder location')
        axis = _direction_geometry(context, axis_index, 'cylinder axis')
        reference = _direction_geometry(context, reference_index,
                                        'cylinder reference direction')
    else:
        values = [_param_number(entity, position, 'cylinder parameter')
                  for position in range(len(entity.params))]
        transform = _transform_for_entity(context, entity, what)
        location = _scaled_point(
            context, _apply_point(transform, tuple(values[0:3])))
        axis = _apply_vector(transform, tuple(values[3:6]))
        radius = _scaled_length(context, values[6])
        reference = None
        if len(values) == 10:
            reference = _apply_vector(transform, tuple(values[7:10]))
    if radius <= 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(192) + ' D' + str(entity.de) +
            ' has a nonpositive radius.', entity='D' + str(entity.de))
    if not any(axis):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(192) + ' D' + str(entity.de) +
            ' has a zero axis.', entity='D' + str(entity.de))
    if reference is not None:
        if not any(reference):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': ' + _type_label(192) + ' D' + str(entity.de) +
                ' has a zero reference direction.',
                entity='D' + str(entity.de))
        if dot(axis, reference) != 0:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': the reference direction of ' + _type_label(192) +
                ' D' + str(entity.de) + ' is not perpendicular to its axis.',
                entity='D' + str(entity.de))
    result = {'kind': 'cylinder', 'location': location, 'axis': axis,
              'reference': reference, 'radius': radius}
    context.surfaces[entity.index] = result
    return result


def _cone_surface(context, entity, what):
    """Resolve one 194 Right Circular Cone (semi angle stored in degrees)."""
    cached = context.surfaces.get(entity.index)
    if cached is not None:
        return cached
    _require_arity(entity, (5, 8, 11), 'Right Circular Cone')
    if len(entity.params) == 5:
        if entity.transform is not None:
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                what + ': ' + _type_label(194) + ' D' + str(entity.de) +
                ' combines entity-pointer parameters with a transformation '
                'matrix; that layout is outside the supported exact subset.',
                entity='D' + str(entity.de))
        location_index = _param_entity(context, entity, 0, 'cone location',
                                       (116,))
        axis_index = _param_entity(context, entity, 1, 'cone axis', (123,))
        radius = _scaled_length(
            context, _param_number(entity, 2, 'cone radius'))
        semi_angle = _param_number(entity, 3, 'cone semi angle')
        reference_index = _param_entity(
            context, entity, 4, 'cone reference direction', (123,))
        location = _point_geometry(context, location_index, 'cone location')
        axis = _direction_geometry(context, axis_index, 'cone axis')
        reference = _direction_geometry(context, reference_index,
                                        'cone reference direction')
    else:
        values = [_param_number(entity, position, 'cone parameter')
                  for position in range(len(entity.params))]
        transform = _transform_for_entity(context, entity, what)
        location = _scaled_point(
            context, _apply_point(transform, tuple(values[0:3])))
        axis = _apply_vector(transform, tuple(values[3:6]))
        radius = _scaled_length(context, values[6])
        semi_angle = values[7]
        reference = None
        if len(values) == 11:
            reference = _apply_vector(transform, tuple(values[8:11]))
    if radius < 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(194) + ' D' + str(entity.de) +
            ' has a negative placement radius.', entity='D' + str(entity.de))
    if semi_angle == 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(194) + ' D' + str(entity.de) +
            ' has a zero semi angle; a cylindrical side must use a ' +
            _type_label(192) + '.', entity='D' + str(entity.de))
    if abs(semi_angle) >= _CONE_SEMI_ANGLE_LIMIT_DEGREES:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the semi angle of ' + _type_label(194) + ' D' +
            str(entity.de) + ' is outside the open interval (-90, 90) '
            'degrees.', entity='D' + str(entity.de))
    if not any(axis):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(194) + ' D' + str(entity.de) +
            ' has a zero axis.', entity='D' + str(entity.de))
    if reference is not None:
        if not any(reference):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': ' + _type_label(194) + ' D' + str(entity.de) +
                ' has a zero reference direction.',
                entity='D' + str(entity.de))
        if dot(axis, reference) != 0:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': the reference direction of ' + _type_label(194) +
                ' D' + str(entity.de) + ' is not perpendicular to its axis.',
                entity='D' + str(entity.de))
    result = {'kind': 'cone', 'location': location, 'axis': axis,
              'reference': reference, 'radius': radius,
              'semi_angle': semi_angle}
    context.surfaces[entity.index] = result
    return result


def _surface_record(context, index, what):
    """Resolve a face surface entity to a plane/cylinder/cone record."""
    entity = _entity(context, index, what)
    if entity.kind == 190:
        return _plane_surface(context, entity, what)
    if entity.kind == 192:
        return _cylinder_surface(context, entity, what)
    if entity.kind == 194:
        return _cone_surface(context, entity, what)
    raise ModelError(
        'UNSUPPORTED_EXACT_OPERATION',
        what + ': face surface ' + _type_label(entity.kind) + ' D' +
        str(entity.de) + ' is outside the exact plane/cylinder/cone subset.',
        entity='D' + str(entity.de), entityType=entity.kind)


# ---------------------------------------------------------------------------
# topology resolvers
# ---------------------------------------------------------------------------

def _vertex_list(context, index, what):
    """Resolve one 502 Vertex List to exact millimetre points."""
    cached = context.vertex_lists.get(index)
    if cached is not None:
        return cached
    entity = _entity(context, index, what)
    if entity.kind != 502:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': expected a ' + _type_label(502) + '; found ' +
            _type_label(entity.kind) + '.', entity='D' + str(entity.de))
    _require_untransformed(entity, 'Vertex List')
    count = _param_integer(entity, 0, 'vertex count')
    if count < 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(502) + ' D' + str(entity.de) +
            ' has no vertices.', entity='D' + str(entity.de))
    if count > MAX_VERTICES_PER_LIST:
        raise ModelError(
            'MODEL_LIMIT',
            what + ': ' + _type_label(502) + ' D' + str(entity.de) +
            ' has more than ' + str(MAX_VERTICES_PER_LIST) + ' vertices.',
            entity='D' + str(entity.de), limit=MAX_VERTICES_PER_LIST)
    if len(entity.params) != 1 + 3 * count:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(502) + ' D' + str(entity.de) +
            ' declares ' + str(count) + ' vertices but has ' +
            str(len(entity.params)) + ' parameters.', entity='D' + str(entity.de))
    points = []
    for position in range(count):
        base = 1 + 3 * position
        coordinates = tuple(
            _param_number(entity, base + offset, 'vertex coordinate')
            for offset in range(3))
        points.append(_scaled_point(context, coordinates))
    context.vertex_lists[index] = points
    return points


def _edge_list(context, index, what):
    """Resolve one 504 Edge List into typed line/full-circle edge records."""
    cached = context.edge_lists.get(index)
    if cached is not None:
        return cached
    entity = _entity(context, index, what)
    if entity.kind != 504:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': expected a ' + _type_label(504) + '; found ' +
            _type_label(entity.kind) + '.', entity='D' + str(entity.de))
    _require_untransformed(entity, 'Edge List')
    count = _param_integer(entity, 0, 'edge count')
    if count < 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(504) + ' D' + str(entity.de) +
            ' has no edges.', entity='D' + str(entity.de))
    if count > MAX_EDGES_PER_LIST:
        raise ModelError(
            'MODEL_LIMIT',
            what + ': ' + _type_label(504) + ' D' + str(entity.de) +
            ' has more than ' + str(MAX_EDGES_PER_LIST) + ' edges.',
            entity='D' + str(entity.de), limit=MAX_EDGES_PER_LIST)
    if len(entity.params) != 1 + 5 * count:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(504) + ' D' + str(entity.de) +
            ' declares ' + str(count) + ' edges but has ' +
            str(len(entity.params)) + ' parameters.', entity='D' + str(entity.de))
    edges = []
    for edge_number in range(count):
        base = 1 + 5 * edge_number
        curve_index = _param_entity(context, entity, base, 'edge curve',
                                    (110, 100))
        start_list_index = _param_entity(
            context, entity, base + 1, 'start vertex list', (502,))
        start_position = _param_integer(entity, base + 2,
                                        'start vertex index')
        end_list_index = _param_entity(
            context, entity, base + 3, 'end vertex list', (502,))
        end_position = _param_integer(entity, base + 4, 'end vertex index')
        start_vertices = _vertex_list(context, start_list_index, what)
        end_vertices = _vertex_list(context, end_list_index, what)
        if not 1 <= start_position <= len(start_vertices):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': edge ' + str(edge_number + 1) + ' of ' +
                _type_label(504) + ' D' + str(entity.de) +
                ' has an out-of-range start vertex index.',
                entity='D' + str(entity.de))
        if not 1 <= end_position <= len(end_vertices):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': edge ' + str(edge_number + 1) + ' of ' +
                _type_label(504) + ' D' + str(entity.de) +
                ' has an out-of-range end vertex index.',
                entity='D' + str(entity.de))
        start = start_vertices[start_position - 1]
        end = end_vertices[end_position - 1]
        curve = _curve_geometry(context, curve_index, what)
        if curve['kind'] == 'line':
            if start == end:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': straight edge ' + str(edge_number + 1) +
                    ' of ' + _type_label(504) + ' D' + str(entity.de) +
                    ' has zero length.', entity='D' + str(entity.de))
            if any(cross(curve['direction'], sub(start, curve['start']))) \
                    or any(cross(curve['direction'],
                                 sub(end, curve['start']))):
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': the vertices of straight edge ' +
                    str(edge_number + 1) + ' of ' + _type_label(504) + ' D' +
                    str(entity.de) + ' are not on its ' + _type_label(110) +
                    '.', entity='D' + str(entity.de))
            edge = {'kind': 'line', 'start': start, 'end': end,
                    'curve': curve}
        else:
            if start != end:
                raise ModelError(
                    'UNSUPPORTED_EXACT_OPERATION',
                    what + ': circular edge ' + str(edge_number + 1) +
                    ' of ' + _type_label(504) + ' D' + str(entity.de) +
                    ' is a partial arc; the exact subset requires a full '
                    'circle whose start and end vertex coincide.',
                    entity='D' + str(entity.de))
            centre = curve['centre']
            normal = curve['normal']
            radius = curve['radius']
            offset = sub(start, centre)
            if dot(offset, offset) != radius * radius:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': the seam vertex of circular edge ' +
                    str(edge_number + 1) + ' of ' + _type_label(504) + ' D' +
                    str(entity.de) + ' is not on its circle.',
                    entity='D' + str(entity.de))
            if dot(offset, normal) != 0:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': the seam vertex of circular edge ' +
                    str(edge_number + 1) + ' of ' + _type_label(504) + ' D' +
                    str(entity.de) + ' is off its circle plane.',
                    entity='D' + str(entity.de))
            reference = tuple(value / radius for value in offset)
            edge = {'kind': 'circle', 'centre': centre, 'normal': normal,
                    'reference': reference, 'radius': radius, 'seam': start,
                    'ccw_sign': curve['ccw_sign']}
        edges.append(edge)
    context.edge_lists[index] = edges
    return edges


def _loop_record(context, index, what):
    """Resolve one 508 Loop into ordered, exactly closed edge uses."""
    cached = context.loops.get(index)
    if cached is not None:
        return cached
    entity = _entity(context, index, what)
    if entity.kind != 508:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': expected a ' + _type_label(508) + '; found ' +
            _type_label(entity.kind) + '.', entity='D' + str(entity.de))
    _require_untransformed(entity, 'Loop')
    member_count = _param_integer(entity, 0, 'loop edge count')
    if member_count < 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(508) + ' D' + str(entity.de) +
            ' has no edges.', entity='D' + str(entity.de))
    if member_count > MAX_LOOP_MEMBERS:
        raise ModelError(
            'MODEL_LIMIT',
            what + ': ' + _type_label(508) + ' D' + str(entity.de) +
            ' has more than ' + str(MAX_LOOP_MEMBERS) + ' members.',
            entity='D' + str(entity.de), limit=MAX_LOOP_MEMBERS)
    if len(entity.params) != 1 + 5 * member_count:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(508) + ' D' + str(entity.de) +
            ' declares ' + str(member_count) + ' members but has ' +
            str(len(entity.params)) + ' parameters.', entity='D' + str(entity.de))
    uses = []
    for member in range(member_count):
        base = 1 + 5 * member
        edge_type = _param_integer(entity, base, 'loop edge type')
        if edge_type != 0:
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                what + ': loop edge ' + str(member + 1) + ' of ' +
                _type_label(508) + ' D' + str(entity.de) + ' has type ' +
                str(edge_type) + '; parameter-space trimming curves are '
                'outside the exact subset.', entity='D' + str(entity.de))
        edge_list_index = _param_entity(context, entity, base + 1,
                                        'loop edge list', (504,))
        edge_position = _param_integer(entity, base + 2, 'loop edge index')
        orientation = _param_integer(entity, base + 3,
                                     'loop edge orientation')
        if orientation not in (0, 1):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': loop edge ' + str(member + 1) + ' of ' +
                _type_label(508) + ' D' + str(entity.de) +
                ' has an invalid orientation flag ' + str(orientation) + '.',
                entity='D' + str(entity.de))
        pcurve_count = _param_integer(entity, base + 4,
                                      'loop parameter-space curve count')
        if pcurve_count != 0:
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                what + ': loop edge ' + str(member + 1) + ' of ' +
                _type_label(508) + ' D' + str(entity.de) + ' carries ' +
                str(pcurve_count) + ' parameter-space trimming curve(s); the '
                'exact subset reconstructs trimming from model-space edges '
                'only.', entity='D' + str(entity.de))
        edges = _edge_list(context, edge_list_index, what)
        if not 1 <= edge_position <= len(edges):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': loop edge ' + str(member + 1) + ' of ' +
                _type_label(508) + ' D' + str(entity.de) +
                ' has an out-of-range edge index.',
                entity='D' + str(entity.de))
        edge = edges[edge_position - 1]
        if edge['kind'] == 'circle':
            # A full-circle edge has coincident start/end seam vertices; the
            # IGES orientation flag selects its traversal sense.
            start = end = edge['seam']
        elif orientation:
            start = edge['start']
            end = edge['end']
        else:
            start = edge['end']
            end = edge['start']
        uses.append({'edge_list': edge_list_index,
                     'edge_index': edge_position,
                     'orientation': bool(orientation), 'edge': edge,
                     'start': start, 'end': end})
    origin = uses[0]['start']
    cursor = origin
    for use in uses:
        if use['start'] != cursor:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': ' + _type_label(508) + ' D' + str(entity.de) +
                ' is not a closed edge loop at ' + _point_text(use['start']) +
                '.', entity='D' + str(entity.de))
        cursor = use['end']
    if cursor != origin:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(508) + ' D' + str(entity.de) +
            ' is not a closed edge loop.', entity='D' + str(entity.de))
    counts = {}
    for use in uses:
        key = (use['edge_list'], use['edge_index'])
        counts.setdefault(key, []).append(use['orientation'])
    for key, orientations in counts.items():
        if len(orientations) > 2:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': an edge of ' + _type_label(508) + ' D' +
                str(entity.de) + ' is used more than twice.',
                entity='D' + str(entity.de))
        if len(orientations) == 2 and orientations[0] == orientations[1]:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': an edge of ' + _type_label(508) + ' D' +
                str(entity.de) + ' is traversed twice in the same direction.',
                entity='D' + str(entity.de))
    record = {'index': index, 'uses': uses, 'start': origin,
              'end': cursor}
    context.loops[index] = record
    return record


def _face_record(context, index, what):
    """Resolve one 510 Face to its surface and loops."""
    cached = context.faces.get(index)
    if cached is not None:
        return cached
    entity = _entity(context, index, what)
    if entity.kind != 510:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': expected a ' + _type_label(510) + '; found ' +
            _type_label(entity.kind) + '.', entity='D' + str(entity.de))
    _require_untransformed(entity, 'Face')
    if len(entity.params) < 3:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(510) + ' D' + str(entity.de) +
            ' has fewer than three parameters.', entity='D' + str(entity.de))
    surface_pointer = _param_integer(entity, 0, 'face surface pointer')
    loop_count = _param_integer(entity, 1, 'face loop count')
    outer_flag = _param_integer(entity, 2, 'face outer loop flag')
    if loop_count < 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(510) + ' D' + str(entity.de) +
            ' has no boundary loops.', entity='D' + str(entity.de))
    if loop_count > MAX_LOOPS_PER_FACE:
        raise ModelError(
            'MODEL_LIMIT',
            what + ': ' + _type_label(510) + ' D' + str(entity.de) +
            ' has more than ' + str(MAX_LOOPS_PER_FACE) + ' loops.',
            entity='D' + str(entity.de), limit=MAX_LOOPS_PER_FACE)
    if len(entity.params) != 3 + loop_count:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(510) + ' D' + str(entity.de) +
            ' declares ' + str(loop_count) + ' loops but has ' +
            str(len(entity.params)) + ' parameters.', entity='D' + str(entity.de))
    if outer_flag not in (0, 1):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(510) + ' D' + str(entity.de) +
            ' has an invalid outer loop flag ' + str(outer_flag) + '.',
            entity='D' + str(entity.de))
    if surface_pointer == 0:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ': ' + _type_label(510) + ' D' + str(entity.de) +
            ' has no analytic surface pointer; a face without surface '
            'geometry cannot be classified exactly.',
            entity='D' + str(entity.de))
    surface_index = _entity_by_pointer(context, surface_pointer,
                                       'face surface pointer', (190, 192, 194))
    surface = _surface_record(context, surface_index, what)
    loops = []
    for position in range(loop_count):
        loop_pointer = _param_integer(entity, 3 + position, 'loop pointer')
        loop_index = _entity_by_pointer(context, loop_pointer,
                                        'face loop pointer', (508,))
        loop = _loop_record(context, loop_index, what)
        if loop_index in context.claims['loops']:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': ' + _type_label(508) + ' D' +
                str(context.document.entities[loop_index].de) +
                ' is referenced by more than one face.',
                entity='D' + str(context.document.entities[loop_index].de))
        context.claims['loops'][loop_index] = index
        loops.append(loop)
    record = {'index': index, 'surface': surface, 'loops': loops,
              'outer_flag': outer_flag}
    context.faces[index] = record
    return record


# ---------------------------------------------------------------------------
# exact planar math helpers over rational points
# ---------------------------------------------------------------------------

def _newell(polygon):
    """Exact Newell area vector of a planar polygon."""
    total = [Q(0), Q(0), Q(0)]
    count = len(polygon)
    for index in range(count):
        term = cross(polygon[index], polygon[(index + 1) % count])
        total[0] += term[0]
        total[1] += term[1]
        total[2] += term[2]
    return tuple(total)


def _signed_volume(polygons):
    """Exact signed volume of closed outward-oriented planar polygons."""
    total = Q(0)
    for polygon in polygons:
        origin = polygon[0]
        for index in range(1, len(polygon) - 1):
            total += dot(origin, cross(polygon[index], polygon[index + 1]))
    return total / 6


def _centroid(polygon):
    count = len(polygon)
    return tuple(sum(point[index] for point in polygon) / count
                 for index in range(3))


def _orientation2(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _between(a, b, point):
    return (min(a[0], b[0]) <= point[0] <= max(a[0], b[0])
            and min(a[1], b[1]) <= point[1] <= max(a[1], b[1]))


def _segments_intersect(a, b, c, d):
    first = _orientation2(a, b, c)
    second = _orientation2(a, b, d)
    third = _orientation2(c, d, a)
    fourth = _orientation2(c, d, b)
    if ((first > 0 and second < 0) or (first < 0 and second > 0)) \
            and ((third > 0 and fourth < 0) or (third < 0 and fourth > 0)):
        return True
    if first == 0 and _between(a, b, c):
        return True
    if second == 0 and _between(a, b, d):
        return True
    if third == 0 and _between(c, d, a):
        return True
    if fourth == 0 and _between(c, d, b):
        return True
    return False


def _is_simple_flat(points):
    """True when a projected polygon is simple (no crossing/touching edges)."""
    count = len(points)
    for first in range(count):
        a = points[first]
        b = points[(first + 1) % count]
        for second in range(first + 2, count):
            if first == 0 and second == count - 1:
                continue
            c = points[second]
            d = points[(second + 1) % count]
            if _segments_intersect(a, b, c, d):
                return False
    return True


def _simplify_polygon(polygon):
    """Drop exact collinear vertices; raise when the boundary doubles back."""
    points = [tuple(point) for point in polygon]
    while len(points) > 3:
        removed = False
        count = len(points)
        for index in range(count):
            previous = points[index - 1]
            current = points[index]
            following = points[(index + 1) % count]
            incoming = sub(current, previous)
            outgoing = sub(following, current)
            if any(cross(incoming, outgoing)):
                continue
            if dot(incoming, incoming) == 0 or dot(outgoing, outgoing) == 0:
                del points[index]
                removed = True
                break
            if dot(incoming, outgoing) < 0:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    'A rebuilt planar boundary doubles back on itself.')
            del points[index]
            removed = True
            break
        if not removed:
            break
    return points


def _triangulate_flat(flat, what):
    """Exact ear clipping of a simple, non-degenerate 2D polygon."""
    count = len(flat)
    if count < 3:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': a face boundary needs at least three vertices.')
    area = Q(0)
    for index in range(count):
        a = flat[index]
        b = flat[(index + 1) % count]
        area += a[0] * b[1] - a[1] * b[0]
    if area == 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': a projected face boundary has zero area.')
    order = list(range(count))
    if area < 0:
        order.reverse()
    remaining = list(order)
    triangles = []
    budget = 4 * count + 16
    while len(remaining) > 3:
        budget -= 1
        if budget < 0:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': could not triangulate a simple planar boundary.')
        clipped = False
        for position in range(len(remaining)):
            first = remaining[position - 1]
            middle = remaining[position]
            last = remaining[(position + 1) % len(remaining)]
            a = flat[first]
            b = flat[middle]
            c = flat[last]
            if _orientation2(a, b, c) <= 0:
                continue
            inside = False
            for other in remaining:
                if other == first or other == middle or other == last:
                    continue
                point = flat[other]
                if _orientation2(a, b, point) >= 0 \
                        and _orientation2(b, c, point) >= 0 \
                        and _orientation2(c, a, point) >= 0:
                    inside = True
                    break
            if inside:
                continue
            triangles.append((first, middle, last))
            del remaining[position]
            clipped = True
            break
        if not clipped:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a face boundary is not a simple polygon.')
    triangles.append((remaining[0], remaining[1], remaining[2]))
    return triangles


# ---------------------------------------------------------------------------
# face classification
# ---------------------------------------------------------------------------

def _face_label(context, face):
    index = face.get('index', face.get('id'))
    entity = context.document.entities[index]
    return 'face D' + str(entity.de)


def _planar_face_polygon(context, face, what):
    """Validate one line-bounded planar face and return its outward polygon."""
    loops = face['loops']
    label = _face_label(context, face)
    if len(loops) != 1:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ': planar ' + label + ' has ' + str(len(loops)) +
            ' boundary loops; native planar cells cannot carry holes or '
            'multiple boundaries.',
            entity=_face_label(context, face))
    uses = loops[0]['uses']
    if len(uses) < 3:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': planar ' + label + ' needs at least three boundary '
            'edges.', entity=_face_label(context, face))
    if len(uses) > MAX_POLYHEDRON_VERTICES:
        raise ModelError(
            'MODEL_LIMIT',
            what + ': planar ' + label + ' has more than ' +
            str(MAX_POLYHEDRON_VERTICES) + ' boundary vertices.',
            entity=_face_label(context, face), limit=MAX_POLYHEDRON_VERTICES)
    polygon = [use['start'] for use in uses]
    if len(set(polygon)) != len(polygon):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the boundary loop of planar ' + label +
            ' repeats a vertex.', entity=_face_label(context, face))
    count = len(polygon)
    for position in range(count):
        direction = sub(polygon[(position + 1) % count], polygon[position])
        if not any(direction):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': the boundary of planar ' + label +
                ' contains a zero-length edge.',
                entity=_face_label(context, face))
    normal = _newell(polygon)
    if not any(normal):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the boundary of planar ' + label +
            ' encloses zero area.', entity=_face_label(context, face))
    surface = face['surface']
    for point in polygon:
        if dot(surface['normal'], sub(point, surface['location'])) != 0:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': boundary vertex ' + _point_text(point) + ' of ' +
                label + ' is not on its face PLANE.',
                entity=_face_label(context, face))
    if dot(normal, surface['normal']) <= 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the boundary loop of planar ' + label +
            ' is not counter-clockwise about the natural surface normal.',
            entity=_face_label(context, face))
    for use in uses:
        edge = use['edge']
        if edge['kind'] != 'line':
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                what + ': planar ' + label + ' has a circular boundary edge; '
                'a trimmed planar face is outside the exact subset.',
                entity=_face_label(context, face))
        direction = sub(use['end'], use['start'])
        if not any(direction):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a boundary edge of planar ' + label +
                ' has zero length.', entity=_face_label(context, face))
        if any(cross(edge['curve']['direction'], direction)):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a boundary edge of planar ' + label +
                ' is not collinear with its ' + _type_label(110) + '.',
                entity=_face_label(context, face))
    outward = list(polygon)
    if not face['material_flag']:
        outward.reverse()
    return {'polygon': outward, 'normal': _newell(outward)}


def _cap_face_data(context, face, what):
    """Validate one circular planar cap and return its centre and radii."""
    loops = face['loops']
    label = _face_label(context, face)
    if len(loops) not in (1, 2):
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ': circular ' + label + ' has ' + str(len(loops)) +
            ' boundary loops; only one outer and one inner circular bound '
            'are supported.', entity=_face_label(context, face))
    surface = face['surface']
    plane_normal = surface['normal']
    items = []
    for loop in loops:
        uses = loop['uses']
        if len(uses) != 1:
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                what + ': a boundary loop of circular ' + label + ' has ' +
                str(len(uses)) + ' edges; only a single full-circle edge per '
                'bound is supported.', entity=_face_label(context, face))
        use = uses[0]
        edge = use['edge']
        if edge['kind'] != 'circle':
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a boundary edge of circular ' + label +
                ' is not circular.', entity=_face_label(context, face))
        items.append({'use': use, 'edge': edge})
    centre = items[0]['edge']['centre']
    for item in items:
        edge = item['edge']
        if edge['centre'] != centre:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': the circular bounds of ' + label +
                ' are not concentric.', entity=_face_label(context, face))
        if any(cross(edge['normal'], plane_normal)):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a circular bound of ' + label +
                ' is not parallel to its cap plane.',
                entity=_face_label(context, face))
        if dot(plane_normal, sub(edge['centre'], surface['location'])) != 0:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a circular bound of ' + label +
                ' is not centred on its cap plane.',
                entity=_face_label(context, face))
    for position, item in enumerate(items):
        edge = item['edge']
        dot_sign = dot(edge['normal'], plane_normal)
        if dot_sign == 0:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': the normal of a circular bound of ' + label +
                ' is parallel to its cap plane.',
                entity=_face_label(context, face))
        direction = edge.get('ccw_sign', 1)
        traversal = (direction if item['use']['orientation'] else -direction) \
            * (1 if dot_sign > 0 else -1)
        required = 1 if position == 0 else -1
        if traversal != required:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a boundary loop of circular ' + label +
                ' is inconsistent with the cap normal orientation.',
                entity=_face_label(context, face))
    outer = items[0]['edge']['radius']
    inner = items[1]['edge']['radius'] if len(items) > 1 else None
    if inner is not None and (inner <= 0 or inner >= outer):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the inner radius of ' + label +
            ' must be positive and smaller than its outer radius.',
            entity=_face_label(context, face))
    return {'centre': centre, 'outer': outer, 'inner': inner}


def _side_face_data(context, face, what):
    """Validate one cylindrical/conical side face and collect its circles."""
    loops = face['loops']
    label = _face_label(context, face)
    if len(loops) != 1:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ': analytic ' + label + ' has ' + str(len(loops)) +
            ' boundary loops; trimmed analytic faces are outside the exact '
            'subset.', entity=_face_label(context, face))
    surface = face['surface']
    axis = surface['axis']
    circles = []
    line_uses = []
    for use in loops[0]['uses']:
        edge = use['edge']
        if edge['kind'] == 'circle':
            circles.append(edge)
        else:
            line_uses.append(use)
    if not circles:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': analytic ' + label + ' has no circular boundary edge.',
            entity=_face_label(context, face))
    if len(line_uses) != 2:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': analytic ' + label + ' needs exactly one periodic seam '
            'line traversed twice; found ' + str(len(line_uses)) +
            ' straight edge use(s).', entity=_face_label(context, face))
    first, second = line_uses
    if (first['edge_list'], first['edge_index']) \
            != (second['edge_list'], second['edge_index']):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': analytic ' + label + ' has two different straight '
            'boundary edges; only a single periodic seam line is supported.',
            entity=_face_label(context, face))
    if first['orientation'] == second['orientation']:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the periodic seam line of analytic ' + label +
            ' is traversed twice in the same direction.',
            entity=_face_label(context, face))
    for edge in circles:
        if any(cross(edge['normal'], axis)):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a circular bound of analytic ' + label +
                ' is not coaxial with its surface axis.',
                entity=_face_label(context, face))
        if any(cross(sub(edge['centre'], surface['location']), axis)):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a circular bound of analytic ' + label +
                ' is not centred on its surface axis.',
                entity=_face_label(context, face))
    return {'circles': circles}


def _classify_face(context, face, material_flag, what):
    """Classify one face as planar polygon, circular cap or analytic side."""
    surface = face['surface']
    kinds = set()
    for loop in face['loops']:
        for use in loop['uses']:
            kinds.add(use['edge']['kind'])
    record = {'id': face['index'], 'surface': surface, 'loops': face['loops'],
              'material_flag': bool(material_flag)}
    if surface['kind'] == 'plane':
        if kinds == {'line'}:
            record.update(_planar_face_polygon(context, record, what))
            record['kind'] = 'polygon'
            return record
        if kinds == {'circle'}:
            record.update(_cap_face_data(context, record, what))
            record['kind'] = 'cap'
            return record
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ': planar ' + _face_label(context, record) +
            ' mixes straight and circular boundary edges; a trimmed planar '
            'face is outside the exact subset.',
            entity=_face_label(context, record))
    if surface['kind'] in ('cylinder', 'cone'):
        record.update(_side_face_data(context, record, what))
        record['kind'] = 'side'
        return record
    raise ModelError(
        'INVALID_TOPOLOGY',
        what + ': unsupported face surface classification.')


# ---------------------------------------------------------------------------
# shell incidence validation
# ---------------------------------------------------------------------------

def _edge_usage(context, records, what):
    """Validate two opposite material uses per edge; return the usage map."""
    usage = {}
    for index, record in enumerate(records):
        for loop in record['loops']:
            for use in loop['uses']:
                key = (use['edge_list'], use['edge_index'])
                usage.setdefault(key, []).append({
                    'face': index,
                    'orientation': use['orientation'],
                    'kind': use['edge']['kind'],
                })
    for key, uses in usage.items():
        edge_entity = context.document.entities[key[0]]
        if len(uses) != 2:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': an edge of ' + _type_label(504) + ' D' +
                str(edge_entity.de) + ' is used by ' + str(len(uses)) +
                ' oriented edge(s); a closed manifold shell requires exactly '
                'two.', entity='D' + str(edge_entity.de), uses=len(uses))
        first, second = uses
        if first['face'] == second['face']:
            record = records[first['face']]
            if record['kind'] != 'side' or first['kind'] != 'line':
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': an edge of ' + _type_label(504) + ' D' +
                    str(edge_entity.de) + ' is used twice by face D' +
                    '; only the periodic seam line of a cylindrical or '
                    'conical side face may repeat an edge.',
                    entity='D' + str(edge_entity.de))
            if first['orientation'] == second['orientation']:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': the periodic seam edge of ' + _type_label(504) +
                    ' D' + str(edge_entity.de) + ' is traversed twice in the '
                    'same direction.', entity='D' + str(edge_entity.de))
        else:
            first_sense = first['orientation'] \
                if records[first['face']]['material_flag'] \
                else not first['orientation']
            second_sense = second['orientation'] \
                if records[second['face']]['material_flag'] \
                else not second['orientation']
            if first_sense == second_sense:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': shell orientation conflict on ' + _type_label(504)
                    + ' D' + str(edge_entity.de) + '; both incident faces '
                    'traverse it in the same material direction.',
                    entity='D' + str(edge_entity.de))
    return usage


def _check_vertex_fans(context, records, usage, what):
    """Reject non-manifold vertex fans (shells touching only at a vertex)."""
    vertices = {}
    for index, record in enumerate(records):
        for loop in record['loops']:
            for use in loop['uses']:
                edge = use['edge']
                if edge['kind'] != 'line':
                    continue
                key = (use['edge_list'], use['edge_index'])
                for point in (edge['start'], edge['end']):
                    vertex = vertices.get(point)
                    if vertex is None:
                        vertex = {'edges': set(), 'faces': set()}
                        vertices[point] = vertex
                    vertex['edges'].add(key)
                    vertex['faces'].add(index)
    for point, vertex in vertices.items():
        if len(vertex['faces']) < 2:
            continue
        start = min(vertex['faces'])
        reached = {start}
        pending = [start]
        while pending:
            current = pending.pop()
            for key in vertex['edges']:
                for use in usage[key]:
                    neighbour = use['face']
                    if neighbour in reached:
                        continue
                    reached.add(neighbour)
                    pending.append(neighbour)
        if reached != vertex['faces']:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': the shell is non-manifold at vertex ' +
                _point_text(point) + '; its incident faces are not connected '
                'through incident edges.', vertex=_point_text(point))
    return vertices


def _shell_components(count, usage):
    """Split a shell into edge-connected face components (deterministic)."""
    parent = list(range(count))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for uses in usage.values():
        first = uses[0]['face']
        second = uses[1]['face']
        if first == second:
            continue
        first_root = find(first)
        second_root = find(second)
        if first_root != second_root:
            parent[second_root] = first_root
    groups = {}
    for index in range(count):
        groups.setdefault(find(index), []).append(index)
    return [groups[root] for root in sorted(groups)]


# ---------------------------------------------------------------------------
# planar reconstruction
# ---------------------------------------------------------------------------

def _is_convex(polygons):
    """True when every vertex lies behind every outward face plane."""
    points = set()
    for entry in polygons:
        points.update(entry['polygon'])
    points = list(points)
    for entry in polygons:
        normal = entry['normal']
        origin = entry['polygon'][0]
        for point in points:
            if dot(normal, sub(point, origin)) > 0:
                return False
    return True


def _box_primitive(polygons, volume):
    """Exact axis-aligned rectangular box detection for a six-faced shell."""
    if len(polygons) != 6:
        return None
    axes = []
    for polygon in polygons:
        normal = _newell(polygon)
        nonzero = [index for index in range(3) if normal[index] != 0]
        if len(nonzero) != 1:
            return None
        axes.append((nonzero[0], 1 if normal[nonzero[0]] > 0 else -1))
    if len(set(axes)) != 6:
        return None
    if set(axes) != {(0, 1), (0, -1), (1, 1), (1, -1), (2, 1), (2, -1)}:
        return None
    points = sorted({point for polygon in polygons for point in polygon})
    if len(points) != 8:
        return None
    low = tuple(min(point[index] for point in points) for index in range(3))
    high = tuple(max(point[index] for point in points) for index in range(3))
    if any(low[index] >= high[index] for index in range(3)):
        return None
    corners = set()
    for first_bit in (0, 1):
        for second_bit in (0, 1):
            for third_bit in (0, 1):
                corners.add((
                    high[0] if first_bit else low[0],
                    high[1] if second_bit else low[1],
                    high[2] if third_bit else low[2],
                ))
    if corners != set(points):
        return None
    for (axis, sign), polygon in zip(axes, polygons):
        target = low[axis] if sign < 0 else high[axis]
        for point in polygon:
            if point[axis] != target:
                return None
    box_volume = (high[0] - low[0]) * (high[1] - low[1]) * (high[2] - low[2])
    if box_volume != volume:
        return None
    return {'type': 'box', 'min': low, 'max': high}


def _prism_lateral_faces(polygons, first, second, start_polygon, start_set,
                         delta):
    """Check that the remaining faces are exact lateral quads of a prism."""
    count = len(start_polygon)
    positions = {}
    for index, point in enumerate(start_polygon):
        positions[point] = index
    covered = set()
    for position, entry in enumerate(polygons):
        if position == first or position == second:
            continue
        polygon = entry['polygon']
        bottom = [point for point in polygon if point in start_set]
        top = [point for point in polygon if point not in start_set]
        if len(bottom) < 2 or len(top) < 2:
            return False
        if len(bottom) + len(top) != len(polygon):
            return False
        moved = {(point[0] + delta[0], point[1] + delta[1],
                  point[2] + delta[2]) for point in bottom}
        if moved != set(top):
            return False
        indices = [positions[point] for point in bottom]
        for offset in range(len(indices) - 1):
            difference = (indices[offset + 1] - indices[offset]) % count
            if difference == 1:
                edge_key = indices[offset]
            elif difference == count - 1:
                edge_key = indices[offset + 1]
            else:
                return False
            if edge_key in covered:
                return False
            covered.add(edge_key)
    return covered == set(range(count))


def _find_prism(polygons):
    """Detect an exact straight prism: one cap polygon translated onto another."""
    count = len(polygons)
    if count < 5:
        return None
    for first in range(count):
        start_polygon = polygons[first]['polygon']
        start_normal = polygons[first]['normal']
        start_set = set(start_polygon)
        for second in range(count):
            if second == first:
                continue
            end_polygon = polygons[second]['polygon']
            end_normal = polygons[second]['normal']
            if len(start_polygon) != len(end_polygon):
                continue
            if dot(start_normal, end_normal) >= 0:
                continue
            if any(cross(start_normal, end_normal)):
                continue
            delta = sub(_centroid(end_polygon), _centroid(start_polygon))
            if not any(delta):
                continue
            if any(cross(delta, start_normal)):
                continue
            moved = {(point[0] + delta[0], point[1] + delta[1],
                      point[2] + delta[2]) for point in start_set}
            if moved != set(end_polygon):
                continue
            if _prism_lateral_faces(polygons, first, second, start_polygon,
                                    start_set, delta):
                return {'polygon': start_polygon, 'delta': delta}
    return None


def _prism_shape(record, volume):
    """Exact ``prism`` primitive for a detected prism, or None."""
    polygon = record['polygon']
    delta = record['delta']
    height = _rational_sqrt(dot(delta, delta))
    if height is None or height == 0:
        return None
    normal = tuple(value / height for value in delta)
    simple = _simplify_polygon(polygon)
    if len(simple) < 3 or len(simple) > MAX_PROFILE_VERTICES:
        return None
    if len(set(simple)) != len(simple):
        return None
    origin = simple[0]
    count = len(simple)
    candidates = []
    for index in range(count):
        edge = sub(simple[(index + 1) % count], simple[index])
        squared = dot(edge, edge)
        if squared == 0:
            continue
        root = _rational_sqrt(squared)
        if root is None or root == 0:
            continue
        axis = tuple(value / root for value in edge)
        if any(cross(axis, normal)):
            continue
        if axis in candidates or mul(axis, Q(-1)) in candidates:
            continue
        candidates.append(axis)
    for x_axis in candidates:
        y_axis = cross(normal, x_axis)
        profile = []
        for point in simple:
            offset = sub(point, origin)
            profile.append((dot(offset, x_axis), dot(offset, y_axis)))
        if not _is_simple_flat(profile):
            continue
        area = Q(0)
        for index in range(len(profile)):
            a = profile[index]
            b = profile[(index + 1) % len(profile)]
            area += a[0] * b[1] - a[1] * b[0]
        if area == 0:
            continue
        if abs(area) / 2 * height != volume:
            continue
        if area < 0:
            # Keep the native profile counter-clockwise so downstream exact
            # users (polyhedron triangulation) do not need to guess.
            profile = list(reversed(profile))
        return {'type': 'prism',
                'frame': {'origin': origin, 'xAxis': x_axis,
                          'yAxis': y_axis, 'normal': normal},
                'height': height, 'polygon': profile}
    return None


def _prism_cells(record, what, volume):
    """Exact convex triangular-prism cell decomposition of a prism."""
    polygon = record['polygon']
    delta = record['delta']
    simple = _simplify_polygon(polygon)
    if len(simple) < 3:
        return None
    if len(simple) > MAX_PROFILE_VERTICES:
        raise ModelError(
            'MODEL_LIMIT',
            what + ': the prism profile has more than ' +
            str(MAX_PROFILE_VERTICES) + ' vertices.',
            limit=MAX_PROFILE_VERTICES)
    drop = max(range(3), key=lambda index: abs(delta[index]))
    axes = [index for index in range(3) if index != drop]
    flat = [(point[axes[0]], point[axes[1]]) for point in simple]
    if not _is_simple_flat(flat):
        return None
    triangles = _triangulate_flat(flat, what)
    if len(triangles) > MAX_PLANAR_CELLS:
        raise ModelError(
            'MODEL_LIMIT',
            what + ': the exact cell decomposition needs ' +
            str(len(triangles)) + ' cells; the importer accepts at most ' +
            str(MAX_PLANAR_CELLS) + '.',
            cells=len(triangles), limit=MAX_PLANAR_CELLS)
    try:
        import polyhedron as exact_cells
    except ImportError:
        return None
    cells = []
    for first, middle, last in triangles:
        base = [simple[first], simple[middle], simple[last]]
        top = [add(point, delta) for point in base]
        faces = [[base[0], base[2], base[1]],
                 [top[0], top[1], top[2]],
                 [base[0], base[1], top[1], top[0]],
                 [base[1], base[2], top[2], top[1]],
                 [base[2], base[0], top[0], top[2]]]
        try:
            cells.append(exact_cells.make(faces))
        except ModelError as error:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a rebuilt convex cell failed exact validation: ' +
                str(error), cause=error.code) from error
    total = Q(0)
    for cell in cells:
        total += exact_cells.volume(cell)
    if total != volume:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the exact cell decomposition volume ' +
            _number_text(total) + ' disagrees with the shell volume ' +
            _number_text(volume) + '.', cells=len(cells))
    return cells


def _validated_polyhedron(faces, what):
    """Return one convex polyhedron primitive, validated when possible."""
    try:
        import polyhedron as exact_cells
    except ImportError:
        return {'type': 'polyhedron', 'faces': faces}
    try:
        return exact_cells.make(faces)
    except ModelError as error:
        code = 'UNSUPPORTED_EXACT_OPERATION' \
            if error.code == 'UNSUPPORTED_EXACT_OPERATION' \
            else 'INVALID_TOPOLOGY'
        raise ModelError(
            code,
            what + ': the convex shell failed exact polyhedron validation: ' +
            str(error), cause=error.code) from error


def _planar_primitives(records, what):
    """Rebuild one closed planar shell component as native planar primitives."""
    if len(records) < 4:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': a closed planar solid needs at least four faces.')
    polygons = [{'face': record['id'], 'polygon': record['polygon'],
                 'normal': record['normal']} for record in records]
    volume = _signed_volume([entry['polygon'] for entry in polygons])
    if volume == 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the closed planar shell encloses zero volume.')
    if volume < 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the closed planar shell is not consistently outward '
            'oriented.', volume=_number_text(volume))
    polygon_faces = [entry['polygon'] for entry in polygons]
    box = _box_primitive(polygon_faces, volume)
    if box is not None:
        return [box]
    if _is_convex(polygons):
        if len(polygons) > MAX_POLYHEDRON_FACES:
            raise ModelError(
                'MODEL_LIMIT',
                what + ': a convex cell has ' + str(len(polygons)) +
                ' faces; the native polyhedron accepts at most ' +
                str(MAX_POLYHEDRON_FACES) + '.',
                limit=MAX_POLYHEDRON_FACES)
        vertices = set()
        for polygon in polygon_faces:
            vertices.update(polygon)
        if len(vertices) > MAX_POLYHEDRON_VERTICES:
            raise ModelError(
                'MODEL_LIMIT',
                what + ': a convex cell has ' + str(len(vertices)) +
                ' vertices; the native polyhedron accepts at most ' +
                str(MAX_POLYHEDRON_VERTICES) + '.',
                limit=MAX_POLYHEDRON_VERTICES)
        return [_validated_polyhedron(
            [list(polygon) for polygon in polygon_faces], what)]
    if len(polygons) > MAX_POLYHEDRON_FACES:
        raise ModelError(
            'MODEL_LIMIT',
            what + ': the concave planar shell has ' + str(len(polygons)) +
            ' faces; the exact prism decomposition accepts at most ' +
            str(MAX_POLYHEDRON_FACES) + '.',
            faces=len(polygons), limit=MAX_POLYHEDRON_FACES)
    prism = _find_prism(polygons)
    if prism is not None:
        primitive = _prism_shape(prism, volume)
        if primitive is not None:
            return [primitive]
        cells = _prism_cells(prism, what, volume)
        if cells is not None:
            return cells
    raise ModelError(
        'UNSUPPORTED_EXACT_OPERATION',
        what + ': the closed planar shell is concave and is not an exact '
        'straight prism; exact convex decomposition of a general concave '
        'planar B-rep is not implemented.',
        suggestion='Import a convex solid, an exact straight prism, or '
                   'disconnected prismatic components.')


# ---------------------------------------------------------------------------
# axial (cylinder / hollow cylinder / frustum / cone) reconstruction
# ---------------------------------------------------------------------------

def _axial_sides(sides, what):
    """Resolve coaxial analytic side faces and their circular bounds."""
    data = []
    for side in sides:
        surface = side['surface']
        item = {'face': side, 'surface': surface,
                'circles': side['circles']}
        item['axis'] = _exact_unit_direction(
            surface['axis'],
            what + ': the axis of an analytic side surface')
        if surface['kind'] == 'cylinder':
            item['type'] = 'cylinder'
            item['radius'] = surface['radius']
        else:
            item['type'] = 'cone'
            item['radius'] = surface['radius']
            item['angle'] = surface['semi_angle']
        data.append(item)
    axis = data[0]['axis']
    base_point = data[0]['surface']['location']
    for item in data:
        alignment = dot(item['axis'], axis)
        if alignment == 1:
            item['axis_sign'] = 1
        elif alignment == -1:
            item['axis_sign'] = -1
        else:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': an analytic side face is not coaxial with the other '
                'side faces.', axisSign=_number_text(alignment))
        item['axis'] = axis
        if any(cross(sub(item['surface']['location'], base_point), axis)):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': an analytic side surface placement is off the common '
                'axis.')
        for edge in item['circles']:
            if any(cross(edge['normal'], axis)):
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': a circular edge is not coaxial with the side '
                    'surface.')
            if any(cross(sub(edge['centre'], base_point), axis)):
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': a circular edge is not centred on the common '
                    'axis.')
    return axis, base_point, data


def _axial_caps(caps, axis, base_point, what):
    """Resolve circular planar caps, their material orientation and radii."""
    data = []
    for cap in caps:
        surface = cap['surface']
        plane_axis = surface['normal']
        if any(cross(plane_axis, axis)):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a circular cap plane is not perpendicular to the '
                'side axis.')
        plane_sign = 1 if dot(plane_axis, axis) > 0 else -1
        material_sign = plane_sign if cap['material_flag'] else -plane_sign
        centre = cap['centre']
        if any(cross(sub(centre, base_point), axis)):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a circular cap centre is off the side axis.')
        data.append({'face': cap, 'centre': centre,
                     'material_sign': material_sign, 'outer': cap['outer'],
                     'inner': cap['inner'],
                     't': dot(sub(centre, base_point), axis)})
    return data


def _check_side_circles(item, start, end, radius_start, radius_end, what):
    """Check the two circular bounds of one analytic side face."""
    count = 0
    for edge in item['circles']:
        if edge['centre'] == start:
            expected = radius_start
        elif edge['centre'] == end:
            expected = radius_end
        else:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a circular edge of an analytic side face is not '
                'centred on an end point of the axial solid.')
        if edge['radius'] != expected:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a circular edge radius disagrees with the cap radius '
                'at that end.')
        count += 1
    if count != 2:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': an analytic side face must carry exactly two circular '
            'bounds; found ' + str(count) + '.', bounds=count)


def _check_cone_profile(item, start, end, radius_start, radius_end, height,
                        axis, what):
    """Validate the exact linear radius profile of a conical side face."""
    location = item['surface']['location']
    t_location = dot(sub(location, start), axis)
    expected = radius_start + (radius_end - radius_start) * t_location / height
    if item['radius'] != expected:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': a conical face placement radius ' +
            _number_text(item['radius']) + ' disagrees with the exact cap radii '
            'and axis distance (expected ' + _number_text(expected) + ').')
    rise = radius_end - radius_start
    expected_sign = item['axis_sign'] * _sign(item['angle'])
    if _sign(rise) != expected_sign:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': a conical face semi angle sign is inconsistent with the '
            'taper direction.')


def _axial_references(side_data):
    """Exact reference directions available for the axial frame gauge."""
    references = []
    for item in side_data:
        reference = item['surface']['reference']
        if reference is not None:
            references.append(reference)
    for item in side_data:
        for edge in item['circles']:
            references.append(edge['reference'])
    return references


def _frame_for_axis(axis, references, what):
    """Exact unit xAxis/yAxis for an axial primitive; deterministic gauge."""
    for reference in references:
        if not any(reference):
            continue
        if dot(reference, axis) != 0:
            continue
        root = _rational_sqrt(dot(reference, reference))
        if root is None or root == 0:
            continue
        x_axis = tuple(value / root for value in reference)
        if dot(x_axis, x_axis) != 1:
            continue
        return x_axis, cross(axis, x_axis)
    raise ModelError(
        'UNSUPPORTED_EXACT_OPERATION',
        what + ': no exact rational unit reference direction perpendicular to '
        'the axial axis is available; the native axial frame requires exact '
        'unit axes and an irrational normalisation is not allowed.')


def _check_axial_primitive(primitive, what):
    """Final exact validation of a rebuilt axial primitive."""
    axis = primitive['axis']
    start = primitive['start']
    end = primitive['end']
    height = primitive['height']
    radius = primitive['radius']
    end_radius = primitive['endRadius']
    inner_radius = primitive['innerRadius']
    if dot(axis, axis) != 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the rebuilt axial axis is not an exact unit vector.')
    if dot(primitive['xAxis'], primitive['xAxis']) != 1 \
            or dot(primitive['yAxis'], primitive['yAxis']) != 1 \
            or dot(primitive['xAxis'], axis) != 0 \
            or dot(primitive['yAxis'], axis) != 0 \
            or dot(primitive['xAxis'], primitive['yAxis']) != 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the rebuilt axial frame is not exactly orthonormal.')
    if height <= 0 or end != add(start, mul(axis, height)):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the rebuilt axial endpoints are inconsistent with its '
            'axis and height.')
    if min(radius, end_radius, inner_radius) < 0 \
            or max(radius, end_radius) == 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the rebuilt axial radii are invalid.')
    if inner_radius and inner_radius >= min(radius, end_radius):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the rebuilt inner radius is not smaller than the outer '
            'radii.')
    if primitive['type'] == 'cylinder' and radius != end_radius:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the rebuilt cylinder has unequal cap radii.')
    if primitive['type'] == 'cone' and radius != 0 and end_radius != 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the rebuilt cone must have exactly one apex.')
    if primitive['type'] != 'cylinder' and inner_radius:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ': a hollow frustum/cone has no exact native primitive.')


def _axial_two_caps(cap_data, side_data, axis, what):
    """Rebuild a cylinder/frustum or hollow cylinder from two circular caps."""
    ordered = sorted(cap_data, key=lambda item: item['t'])
    first, second = ordered
    if first['t'] == second['t']:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': both circular cap planes lie at the same axis position.')
    if first['material_sign'] != -1 or second['material_sign'] != 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': cap face normals do not point out of the axial solid; '
            'the shell orientation is inconsistent.')
    start = first['centre']
    end = second['centre']
    height = second['t'] - first['t']
    radius_start = first['outer']
    radius_end = second['outer']
    if radius_start <= 0 or radius_end <= 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': an axial cap radius must be positive.')
    if (first['inner'] is None) != (second['inner'] is None):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the two caps disagree about the presence of a hole.')
    kind = 'cylinder' if radius_start == radius_end else 'frustum'
    if len(side_data) == 2:
        if kind != 'cylinder':
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                what + ': a concentric hollow frustum has no exact native '
                'primitive; only a hollow cylinder is representable.',
                suggestion='Import the solid frustum without the inner void.')
        first_side, second_side = side_data
        if first_side['radius'] > second_side['radius']:
            outer_side, inner_side = first_side, second_side
        elif first_side['radius'] < second_side['radius']:
            outer_side, inner_side = second_side, first_side
        else:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': two analytic side faces share the same radius.')
        for item in side_data:
            if item['type'] != 'cylinder':
                raise ModelError(
                    'UNSUPPORTED_EXACT_OPERATION',
                    what + ': hollow conical side faces have no exact native '
                    'primitive.')
        if first['inner'] is None:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': hollow side faces require inner cap bounds.')
        if first['inner'] != second['inner']:
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                what + ': a tapered inner void is not a native hollow '
                'cylinder.')
        inner_radius = first['inner']
        if inner_radius <= 0 or inner_radius >= radius_start:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': the inner radius must be positive and smaller than '
                'the outer radius.')
        if inner_side['radius'] != inner_radius:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': the inner side surface radius disagrees with the '
                'cap hole.')
        if outer_side['radius'] != radius_start:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': the outer side surface radius disagrees with the cap '
                'radius.')
        _check_side_circles(outer_side, start, end, radius_start, radius_end,
                            what)
        _check_side_circles(inner_side, start, end, inner_radius, inner_radius,
                            what)
    else:
        if first['inner'] is not None:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a cap hole requires an inner side face.')
        inner_radius = Q(0)
        item = side_data[0]
        _check_side_circles(item, start, end, radius_start, radius_end, what)
        if kind == 'cylinder':
            if item['type'] != 'cylinder':
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': a conical side surface cannot bound equal cap '
                    'radii.')
            if item['radius'] != radius_start:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': the cylindrical surface radius disagrees with '
                    'the caps.')
        else:
            if item['type'] != 'cone':
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    what + ': unequal cap radii require a conical side '
                    'surface.')
            _check_cone_profile(item, start, end, radius_start, radius_end,
                                height, axis, what)
    x_axis, y_axis = _frame_for_axis(axis, _axial_references(side_data), what)
    primitive = {'type': kind, 'start': start, 'end': end, 'axis': axis,
                 'xAxis': x_axis, 'yAxis': y_axis, 'height': height,
                 'radius': radius_start, 'endRadius': radius_end,
                 'innerRadius': inner_radius}
    _check_axial_primitive(primitive, what)
    return primitive


def _axial_one_cap(cap, side_data, axis, what):
    """Rebuild an apex-bearing cone from one circular cap and its side face."""
    if len(side_data) != 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': a single circular cap cannot be bounded by two analytic '
            'side faces.')
    item = side_data[0]
    if item['type'] != 'cone':
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': a single circular cap with a cylindrical side surface is '
            'not a closed cone.')
    if cap['inner'] is not None:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': a cone cap cannot carry a hole.')
    base_centre = cap['centre']
    base_radius = cap['outer']
    if len(item['circles']) != 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': a conical side face must carry exactly one circular '
            'bound; found ' + str(len(item['circles'])) + '.')
    circle = item['circles'][0]
    if circle['centre'] != base_centre or circle['radius'] != base_radius:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the conical side circle does not match the base cap.')
    radius_squared = base_radius * base_radius
    apexes = set()
    for loop in item['face']['loops']:
        for use in loop['uses']:
            edge = use['edge']
            if edge['kind'] != 'line':
                continue
            for point in (edge['start'], edge['end']):
                offset = sub(point, circle['centre'])
                on_circle = dot(offset, offset) == radius_squared \
                    and dot(offset, circle['normal']) == 0
                if not on_circle:
                    apexes.add(point)
    if len(apexes) != 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the conical side face does not expose exactly one apex '
            'vertex; found ' + str(len(apexes)) + '.', apexes=len(apexes))
    apex = apexes.pop()
    direction = sub(base_centre, apex)
    if not any(direction):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the cone apex coincides with the base cap centre.')
    if any(cross(direction, axis)):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the cone apex is not on the side surface axis.')
    projection = dot(direction, axis)
    if projection == 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the cone apex lies in the base cap plane.')
    cone_axis = axis if projection > 0 else mul(axis, Q(-1))
    height = dot(direction, cone_axis)
    if height <= 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the cone height must be positive.')
    expected_sign = 1 if projection > 0 else -1
    if cap['material_sign'] != expected_sign:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the cone base cap normal points into the solid.')
    location = item['surface']['location']
    t_location = dot(sub(location, apex), cone_axis)
    expected = base_radius * t_location / height
    if item['radius'] != expected:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the conical face placement radius ' +
            _number_text(item['radius']) + ' disagrees with the exact apex and '
            'base circle (expected ' + _number_text(expected) + ').')
    expected_semi_sign = item['axis_sign'] * expected_sign
    if _sign(item['angle']) != expected_semi_sign:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': the conical face semi angle sign is inconsistent with '
            'the apex direction.')
    x_axis, y_axis = _frame_for_axis(cone_axis, _axial_references(side_data),
                                     what)
    primitive = {'type': 'frustum', 'start': apex, 'end': base_centre,
                 'axis': cone_axis, 'xAxis': x_axis, 'yAxis': y_axis,
                 'height': height, 'radius': Q(0), 'endRadius': base_radius,
                 'innerRadius': Q(0)}
    _check_axial_primitive(primitive, what)
    return primitive


def _axial_solid(records, what):
    """Rebuild one closed axial shell component as one native primitive."""
    caps = [record for record in records if record['kind'] == 'cap']
    sides = [record for record in records if record['kind'] == 'side']
    if len(caps) not in (1, 2) or len(sides) not in (1, 2):
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ': exact axial reconstruction requires one or two circular '
            'planar caps and one or two analytic side faces; found ' +
            str(len(caps)) + ' cap(s) and ' + str(len(sides)) +
            ' side face(s).',
            suggestion='Import a solid cylinder, frustum or cone (optionally '
                       'a hollow cylinder) with planar circular caps.')
    axis, base_point, side_data = _axial_sides(sides, what)
    cap_data = _axial_caps(caps, axis, base_point, what)
    if len(cap_data) == 2:
        return [_axial_two_caps(cap_data, side_data, axis, what)]
    return [_axial_one_cap(cap_data[0], side_data, axis, what)]


# ---------------------------------------------------------------------------
# shell / solid assembly
# ---------------------------------------------------------------------------

def _rebuild_component(records, what):
    """Rebuild one edge-connected shell component as native primitives."""
    kinds = set(record['kind'] for record in records)
    if kinds == {'polygon'}:
        return _planar_primitives(records, what)
    if 'side' in kinds and kinds <= {'cap', 'side'}:
        return _axial_solid(records, what)
    if kinds == {'cap'}:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': a closed shell made only of circular caps has no side '
            'surface.')
    raise ModelError(
        'UNSUPPORTED_EXACT_OPERATION',
        what + ': the shell component mixes planar polygon faces with '
        'analytic cap/side faces; a general exact B-rep cannot be rebuilt '
        'as a native primitive.', faceKinds=sorted(kinds))


def _shell_to_primitives(context, entry, what):
    """Classify, validate and rebuild one resolved 514 shell."""
    faces = entry['faces']
    shell_orientation = entry['orientation']
    records = []
    for face in faces:
        material_flag = face['orientation'] if shell_orientation \
            else not face['orientation']
        records.append(_classify_face(context, face, material_flag, what))
    usage = _edge_usage(context, records, what)
    _check_vertex_fans(context, records, usage, what)
    primitives = []
    for component in _shell_components(len(records), usage):
        primitives.extend(
            _rebuild_component([records[index] for index in component], what))
    return primitives


def _shell_record(context, index, what):
    """Resolve one 514 Shell into face records with their orientation flags."""
    cached = context.shells.get(index)
    if cached is not None:
        return cached
    entity = _entity(context, index, what)
    if entity.kind != 514:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': expected a ' + _type_label(514) + '; found ' +
            _type_label(entity.kind) + '.', entity='D' + str(entity.de))
    if entity.form == 0:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ': IGES Shell D' + str(entity.de) + ' is an open shell '
            '(form 0); exact solid import requires a closed shell '
            '(form 1).', entity='D' + str(entity.de))
    if entity.form != 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': IGES Shell D' + str(entity.de) + ' has the unexpected '
            'form ' + str(entity.form) + '.', entity='D' + str(entity.de))
    _require_untransformed(entity, 'Shell')
    count = _param_integer(entity, 0, 'shell face count')
    if count < 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': IGES Shell D' + str(entity.de) + ' has no faces.',
            entity='D' + str(entity.de))
    if count > MAX_FACES_PER_SHELL:
        raise ModelError(
            'MODEL_LIMIT',
            what + ': IGES Shell D' + str(entity.de) + ' has more than ' +
            str(MAX_FACES_PER_SHELL) + ' faces.',
            entity='D' + str(entity.de), limit=MAX_FACES_PER_SHELL)
    if len(entity.params) != 1 + 2 * count:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': IGES Shell D' + str(entity.de) + ' declares ' +
            str(count) + ' faces but has ' + str(len(entity.params)) +
            ' parameters.', entity='D' + str(entity.de))
    faces = []
    for position in range(count):
        face_index = _param_entity(context, entity, 1 + 2 * position,
                                   'shell face', (510,))
        orientation = _param_integer(entity, 2 + 2 * position,
                                     'shell face orientation')
        if orientation not in (0, 1):
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': IGES Shell D' + str(entity.de) +
                ' has an invalid face orientation flag ' + str(orientation) +
                '.', entity='D' + str(entity.de))
        if face_index in context.claims['faces']:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': IGES Face D' +
                str(context.document.entities[face_index].de) +
                ' is referenced by more than one shell.',
                entity='D' + str(context.document.entities[face_index].de))
        context.claims['faces'][face_index] = index
        face = _face_record(context, face_index, what)
        record = dict(face)
        record['orientation'] = bool(orientation)
        faces.append(record)
    context.shells[index] = faces
    return faces


def _solid_record(context, index, what):
    """Resolve one 186 solid and its closed shell."""
    entity = _entity(context, index, what)
    if entity.kind != 186:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': expected a ' + _type_label(186) + '; found ' +
            _type_label(entity.kind) + '.', entity='D' + str(entity.de))
    if entity.form != 0:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ': ' + _type_label(186) + ' D' + str(entity.de) +
            ' has the unsupported form ' + str(entity.form) + '.',
            entity='D' + str(entity.de))
    if len(entity.params) < 3:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(186) + ' D' + str(entity.de) +
            ' has fewer than three parameters.', entity='D' + str(entity.de))
    shell_pointer = _param_integer(entity, 0, 'outer shell pointer')
    orientation = _param_integer(entity, 1, 'shell orientation flag')
    void_count = _param_integer(entity, 2, 'void shell count')
    if orientation not in (0, 1):
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(186) + ' D' + str(entity.de) +
            ' has an invalid shell orientation flag ' + str(orientation) + '.',
            entity='D' + str(entity.de))
    if void_count < 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(186) + ' D' + str(entity.de) +
            ' has a negative void shell count.', entity='D' + str(entity.de))
    if len(entity.params) != 3 + void_count:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': ' + _type_label(186) + ' D' + str(entity.de) +
            ' declares ' + str(void_count) + ' void shell(s) but has ' +
            str(len(entity.params)) + ' parameters.',
            entity='D' + str(entity.de))
    if void_count:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            what + ': ' + _type_label(186) + ' D' + str(entity.de) +
            ' declares ' + str(void_count) + ' void shell(s); native shapes '
            'cannot carry internal voids.', entity='D' + str(entity.de),
            suggestion='Remove the void shells or import the outer shell as a '
                       'separate solid.')
    shell_index = _entity_by_pointer(context, shell_pointer,
                                     'outer shell pointer', (514,))
    if shell_index in context.claims['shells']:
        raise ModelError(
            'INVALID_TOPOLOGY',
            what + ': IGES Shell D' +
            str(context.document.entities[shell_index].de) +
            ' is referenced by more than one solid.',
            entity='D' + str(context.document.entities[shell_index].de))
    context.claims['shells'][shell_index] = index
    faces = _shell_record(
        context, shell_index,
        'shell D' + str(context.document.entities[shell_index].de))
    return {'index': index, 'shell': shell_index, 'faces': faces,
            'orientation': bool(orientation)}


# ---------------------------------------------------------------------------
# assembled shape checks
# ---------------------------------------------------------------------------

def _check_planar_components(primitives, what):
    """Reject overlapping disconnected planar components with exact predicates."""
    if len(primitives) <= 1:
        return
    try:
        import polyhedron as exact_cells
    except ImportError:
        return
    cells_by_primitive = []
    total = 0
    for primitive in primitives:
        try:
            cells = exact_cells.from_primitive(primitive)
        except ImportError:
            return
        except ModelError as error:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a rebuilt planar primitive cannot be converted to '
                'exact convex cells: ' + str(error),
                cause=error.code) from error
        total += len(cells)
        if total > MAX_PLANAR_CELLS:
            raise ModelError(
                'MODEL_LIMIT',
                what + ': the rebuilt planar components need more than ' +
                str(MAX_PLANAR_CELLS) + ' convex cells.',
                cells=total, limit=MAX_PLANAR_CELLS)
        cells_by_primitive.append(cells)
    bounds = []
    for cells in cells_by_primitive:
        points = []
        for cell in cells:
            points.extend(exact_cells.vertices(cell['faces']))
        if not points:
            raise ModelError(
                'INVALID_TOPOLOGY',
                what + ': a rebuilt planar primitive has no vertices.')
        bounds.append((
            tuple(min(point[index] for point in points) for index in range(3)),
            tuple(max(point[index] for point in points) for index in range(3))))
    for first in range(len(primitives)):
        for second in range(first + 1, len(primitives)):
            separated = False
            for axis in range(3):
                if min(bounds[first][1][axis], bounds[second][1][axis]) \
                        <= max(bounds[first][0][axis], bounds[second][0][axis]):
                    separated = True
                    break
            if separated:
                continue
            for left in cells_by_primitive[first]:
                for right in cells_by_primitive[second]:
                    if exact_cells.contact(left, right) == 'overlap':
                        raise ModelError(
                            'UNSUPPORTED_EXACT_OPERATION',
                            what + ': two disconnected planar components '
                            'overlap; they cannot be combined into one exact '
                            'native body.')
    return None


def _validate_reconstructed(shape, document):
    """Last gate: the returned shape must be rebuildable by the native kernel."""
    try:
        import native_topology
    except ImportError:
        return
    try:
        native_topology.describe(shape, 'iges-import')
    except ModelError as error:
        error.details.setdefault('stage', 'native shape validation')
        error.details.setdefault('entityCount', len(document.entities))
        raise
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) \
            as error:
        raise ModelError(
            'INVALID_TOPOLOGY',
            'The rebuilt shape failed native exact validation: ' + str(error),
            stage='native shape validation',
            entityCount=len(document.entities)) from error


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def read_text(text):
    """Parse ASCII IGES 5.3 text into an exact native body description.

    ``text`` is a ``str`` or ASCII ``bytes`` containing one IGES 5.3 exchange
    file.  The result is
    ``{'shape': {'primitives': [...]}, 'name': str | None, 'units': 'mm',
    'family': 'planar' | 'axial', 'entityCount': int}``.

    All coordinates and radii are exact :class:`fractions.Fraction` values in
    millimetres and ``shape`` can be handed to ``native_topology`` /
    ``geometry`` unchanged.  Raises ``sketch.ModelError`` for unsupported
    entities, malformed files, inconsistent topology, unsupported units or
    exceeded budgets.
    """
    if isinstance(text, bytes):
        try:
            text = text.decode('ascii')
        except UnicodeDecodeError as error:
            raise ModelError(
                'INVALID_FORMAT',
                'The IGES bytes are not plain ASCII text: ' +
                str(error) + '.') from error
    if not isinstance(text, str):
        raise ModelError(
            'INVALID_ARGUMENT',
            'IGES import expects the file text as str or ASCII bytes.')
    if len(text) > MAX_FILE_BYTES:
        raise ModelError(
            'MODEL_LIMIT',
            'The IGES text has ' + str(len(text)) + ' characters; the '
            'importer accepts at most ' + str(MAX_FILE_BYTES) + '.',
            characters=len(text), limit=MAX_FILE_BYTES)
    document = _parse_document(text)
    context = _Context(document)
    solid_indices = [entity.index for entity in document.entities
                     if entity.kind == 186]
    if not solid_indices:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            'The IGES file contains no ' + _type_label(186) + '; exact native '
            'import requires a watertight 186/514/510/508/504/502 solid '
            'B-rep.  Surface-only, wireframe and drawing IGES files have no '
            'enclosed solid volume.', entityCount=len(document.entities))
    if len(solid_indices) > MAX_SHELLS:
        raise ModelError(
            'MODEL_LIMIT',
            'The IGES file contains more than ' + str(MAX_SHELLS) +
            ' solid objects.', solids=len(solid_indices), limit=MAX_SHELLS)
    rebuilt = []
    for solid_index in solid_indices:
        rebuilt.append(_solid_record(
            context, solid_index, 'solid D' + str(2 * solid_index + 1)))
    owners = {}
    for entry in rebuilt:
        for face in entry['faces']:
            for loop in face['loops']:
                for use in loop['uses']:
                    key = use['edge_list']
                    previous = owners.get(key)
                    if previous is not None and previous != entry['shell']:
                        raise ModelError(
                            'INVALID_TOPOLOGY',
                            'IGES Edge List D' +
                            str(2 * key + 1) + ' is shared by different '
                            'shells; IGES topology must be a forest.')
                    owners[key] = entry['shell']
    primitives = []
    for entry in rebuilt:
        primitives.extend(_shell_to_primitives(
            context, entry, 'shell D' + str(2 * entry['shell'] + 1)))
    if len(primitives) > MAX_PLANAR_CELLS:
        raise ModelError(
            'MODEL_LIMIT',
            'The rebuilt body needs ' + str(len(primitives)) + ' primitives; '
            'the importer accepts at most ' + str(MAX_PLANAR_CELLS) + '.',
            primitives=len(primitives), limit=MAX_PLANAR_CELLS)
    for primitive in primitives:
        _check_primitive_ranges(primitive, 'a rebuilt primitive')
    families = set(primitive['type'] for primitive in primitives)
    planar = families <= {'box', 'polyhedron', 'prism'}
    axial = families <= {'cylinder', 'frustum', 'cone'}
    if planar:
        family = 'planar'
        _check_planar_components(primitives, 'planar components')
    elif axial and len(primitives) == 1:
        family = 'axial'
    elif axial:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            'The IGES file rebuilds ' + str(len(primitives)) + ' analytic '
            'solid components; a native body carries exactly one '
            'cylinder/frustum/cone primitive.', primitives=len(primitives))
    else:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            'The IGES file mixes planar and analytic solid components; a '
            'native body cannot combine them exactly.',
            primitiveTypes=sorted(families))
    shape = {'primitives': primitives}
    _validate_reconstructed(shape, document)
    return {
        'shape': shape,
        'name': document.name,
        'units': 'mm',
        'family': family,
        'entityCount': len(document.entities),
    }


def read(path):
    """Read one ASCII IGES 5.3 file and return the exact native body.

    ``path`` is a filesystem path (``str`` or path-like object) to an ASCII
    IGES 5.3 file of at most 2 MiB.  See :func:`read_text` for the result
    structure and failure modes.
    """
    if not isinstance(path, (str, bytes, os.PathLike)):
        raise ModelError(
            'INVALID_ARGUMENT',
            'IGES import expects a filesystem path (str or path-like object).')
    try:
        size = os.path.getsize(path)
    except OSError as error:
        raise ModelError(
            'INVALID_ARGUMENT',
            'Cannot read the IGES file ' + repr(path) + ': ' +
            str(error) + '.') from error
    if size > MAX_FILE_BYTES:
        raise ModelError(
            'MODEL_LIMIT',
            'The IGES file is ' + str(size) + ' bytes; the importer accepts '
            'at most ' + str(MAX_FILE_BYTES) + ' bytes.',
            bytes=size, limit=MAX_FILE_BYTES)
    try:
        with open(path, 'rb') as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
    except OSError as error:
        raise ModelError(
            'INVALID_ARGUMENT',
            'Cannot read the IGES file ' + repr(path) + ': ' +
            str(error) + '.') from error
    if len(raw) > MAX_FILE_BYTES:
        raise ModelError(
            'MODEL_LIMIT',
            'The IGES file is larger than the ' + str(MAX_FILE_BYTES) +
            ' byte budget.', limit=MAX_FILE_BYTES)
    try:
        text = raw.decode('ascii')
    except UnicodeDecodeError as error:
        raise ModelError(
            'INVALID_FORMAT',
            'The IGES file ' + repr(path) + ' is not plain ASCII text: ' +
            str(error) + '.') from error
    return read_text(text)


def supported_entities():
    """Static dictionary of accepted, ignored and rejected IGES entity types."""
    return {
        'supported': {str(kind): name for kind, name
                      in sorted(_SUPPORTED_TYPE_NAMES.items())},
        'ignored': {str(kind): name for kind, name
                    in sorted(_IGNORED_TYPE_NAMES.items())},
        'unsupported': {str(kind): name for kind, name
                        in sorted(_UNSUPPORTED_TYPE_NAMES.items())},
        'reconstruction': {
            'planar': 'box, polyhedron, or prism primitive (exact '
                      'convex/prismatic analysis; general concave planar '
                      'B-rep decomposition is unsupported)',
            'axial': 'cylinder, hollow cylinder, frustum or cone primitive '
                     'from circular planar caps plus cylindrical/conical '
                     'side faces',
            'components': 'multiple edge-disconnected 186 solids are '
                          'supported only as non-overlapping planar '
                          'components; multiple or mixed analytic solids are '
                          'unsupported',
        },
        'notes': [
            'Only closed, consistently oriented shells with exactly two '
            'opposite material edge uses per edge are accepted; the periodic '
            'seam line of a cylindrical/conical side face is used twice by '
            'its own face.',
            'Planar faces must be single-loop straight polygons; planar holes '
            'are unsupported (hollow cylinder cap holes are supported).',
            'Circular edges must be full circles; arcs and parameter-space '
            'trimming curves are unsupported.',
            'Every numeric literal is parsed as an exact Fraction and '
            'converted exactly to millimetres; no geometry is rounded.',
        ],
    }


def describe_support():
    """Static description of the IGES import scope (no geometry is evaluated)."""
    return {
        'api': {
            'read': "read(path) -> {'shape', 'name', 'units', 'family', "
                    "'entityCount'}",
            'read_text': 'read_text(text) -> same mapping for memory text',
            'supported_entities': 'supported_entities() -> dict',
            'describe_support': 'describe_support() -> dict',
        },
        'format': 'IGES 5.3 (ANSI/ASME Y14.26M-1989) ASCII exchange file',
        'sections': ['Start (S)', 'Global (G)', 'Directory Entry (D)',
                     'Parameter Data (P)', 'Terminate (T)'],
        'units': {
            'output': 'mm',
            'declared': 'Global parameter 14 units flag converted with an '
                        'exact rational factor (1, 2, 4, 5, 6, 7, 8, 9, 10, '
                        '11); flag 3 and unknown flags are rejected',
            'modelSpaceScale': 'Global parameter 13 is applied exactly and '
                               'must be positive',
            'factorTable': {str(flag): _number_text(factor) for flag, factor
                            in sorted(_UNIT_FLAG_FACTORS_MM.items())},
        },
        'families': {
            'planar': 'box / polyhedron / prism (single closed shell or '
                      'several non-overlapping planar components)',
            'axial': 'cylinder / hollow cylinder / frustum / cone',
            'mixed': 'not representable as one native body',
        },
        'entitySubset': supported_entities(),
        'writerEncoding': {
            'circularArc': '100 form 0/1 full circles; the reference writer '
                           'stores local parameters as ZT, centre, start, end '
                           'while standard IGES uses ZT, start, end, centre; '
                           'both layouts are detected exactly',
            'surfaces': '190/192/194 accept the writer entity-pointer layout '
                        '(116 point + 123 directions) and the standard raw '
                        'coordinate layout',
            'topology': '502 Vertex List, 504 Edge List, 508 Loop, 510 Face, '
                        '514 Shell (form 1 closed), 186 Manifold Solid B-Rep '
                        'Object (form 0)',
            'transform': '124 Transformation Matrix is applied exactly; the '
                         '3x3 block must be exactly orthonormal with '
                         'determinant +1',
        },
        'exactness': {
            'numbers': 'every REAL/INTEGER literal becomes an exact Fraction; '
                       'no float is created and nothing is rounded',
            'directions': '123 ratios are exact; exact unit normalisation is '
                          'required only where the native frame needs exact '
                          'unit axes and is only possible when the squared '
                          'length is a rational square',
            'coneSemiAngle': 'the transcendental 194 semi angle (degrees) is '
                             'never used as a length; the exact taper comes '
                             'from the circular edge radii and the cap '
                             'distance, and the angle is only checked for '
                             'sign/range consistency',
            'gauge': 'xAxis/yAxis are an exact rational gauge; axial '
                     'start/end are canonical (smaller axis coordinate first, '
                     'cone apex first)',
        },
        'reconstruction': supported_entities()['reconstruction'],
        'orientationRules': [
            'each edge is used by exactly two oriented edge uses in opposite '
            'material directions',
            'the periodic seam line of cylindrical/conical side faces is used '
            'twice by its own face with opposite directions (net zero)',
            'cap outer loops are counter-clockwise about the natural cap '
            'normal and holes clockwise',
            'the 186 shell orientation flag and the 514 per-face flag select '
            'the material side of each face',
        ],
        'limits': {
            'fileBytes': MAX_FILE_BYTES,
            'records': MAX_RECORDS,
            'entityCount': MAX_ENTITIES,
            'shells': MAX_SHELLS,
            'facesPerShell': MAX_FACES_PER_SHELL,
            'loopsPerFace': MAX_LOOPS_PER_FACE,
            'loopMembers': MAX_LOOP_MEMBERS,
            'verticesPerList': MAX_VERTICES_PER_LIST,
            'edgesPerList': MAX_EDGES_PER_LIST,
            'polyhedronFaces': MAX_POLYHEDRON_FACES,
            'polyhedronVertices': MAX_POLYHEDRON_VERTICES,
            'profileVertices': MAX_PROFILE_VERTICES,
            'planarCells': MAX_PLANAR_CELLS,
            'transformDepth': MAX_TRANSFORM_DEPTH,
            'exponent': MAX_EXPONENT,
        },
        'errorCodes': {
            'UNSUPPORTED_EXACT_OPERATION': 'unsupported entity type, partial '
                                           'arcs, trimming curves, open '
                                           'shells or voids, mixed/multiple '
                                           'analytic solids, hollow '
                                           'frustum/cone, non-rigid or '
                                           'mirroring transformations, '
                                           'non-rational required values, '
                                           'unsupported units',
            'INVALID_TOPOLOGY': 'malformed entity parameters, undefined or '
                                'mistyped references, bad Hollerith lengths, '
                                'open or non-manifold shells, orientation '
                                'conflicts, inconsistent cap/axis parameters',
            'MODEL_LIMIT': 'file/record/entity/shell/loop/face/cell budgets '
                           'exceeded or a numeric value outside the kernel '
                           'exact range',
            'INVALID_ARGUMENT': 'bad API argument or unreadable path',
            'INVALID_FORMAT': 'not an IGES 5.3 file: wrong section order, '
                              'records that are not 80 printable ASCII '
                              'columns, malformed Terminate record',
        },
        'dependencies': {
            'always': 'standard library and sketch',
            'lazily': 'polyhedron and native_topology for exact convex cell '
                      'construction, the planar component disjointness test '
                      'and the final rebuildability gate',
        },
        'workerIntegration': {
            'worker.import': "branch on format == 'iges' like the STEP branch: "
                             "parsed = iges_import.read(a['path']); append an "
                             "imported_solid feature spec with sourceFormat "
                             "'iges', family, entityCount and "
                             'json_exact(parsed[shape][primitives]); the '
                             'existing imported_solid build branch restores '
                             'it with exact_primitives. Reject an explicit '
                             'unit argument because IGES declares its own '
                             'units.',
            'CadTools.import_model': 'document the exact IGES 5.3 subset '
                                     '(planar and axial native solids, exact '
                                     'decimals, file-declared units) instead '
                                     'of IGES being unavailable.',
            'docs': 'move IGES import from the pending column to the '
                    'documented exact subset and note that surface-only, '
                    'drawing, spline and mixed analytic files fail '
                    'explicitly without partial import.',
        },
    }
