"""Exact ISO 10303-21 (STEP) import for the supported native solid families.

This module is the read side of :mod:`step_exchange`.  It parses a STEP Part 21
exchange structure, rebuilds the exact rational native kernel shape
``{'primitives': [...]}`` in millimetres and never approximates geometry.

API
---
``read(path)``
    Read a UTF-8/ASCII STEP file and return
    ``{'shape': {'primitives': [...]}, 'name': str | None, 'units': 'mm',
    'family': 'planar' | 'axial', 'entityCount': int}``.  A file whose solids
    would need a mix of planar and analytic primitives has no single native
    body representation and raises ``UNSUPPORTED_EXACT_OPERATION`` instead of
    reporting ``'mixed'``.
``read_text(text)``
    Same result for an in-memory ISO 10303-21 text (``str`` or UTF-8 bytes).
``supported_entities()``
    Static dictionary of the accepted, ignored and explicitly rejected entity
    types.
``describe_support()``
    Static description of the API, entity subset, units, reconstruction rules,
    limits and failure modes.  No geometry is evaluated.

Supported entity subset (baseline: exact round trip of ``step_exchange.text``)
------------------------------------------------------------------------------
* points/directions: ``CARTESIAN_POINT``, ``DIRECTION``, ``VECTOR``;
* placements: ``AXIS2_PLACEMENT_3D``;
* topology: ``VERTEX_POINT``, ``EDGE_CURVE``, ``ORIENTED_EDGE``, ``EDGE_LOOP``,
  ``FACE_OUTER_BOUND``, ``FACE_BOUND``, ``ADVANCED_FACE``, ``CLOSED_SHELL``;
* solids: ``MANIFOLD_SOLID_BREP``, ``FACETED_BREP``;
* geometry: ``LINE``, full ``CIRCLE`` (a closed edge whose start and end vertex
  coincide at the deterministic seam point), ``PLANE``,
  ``CYLINDRICAL_SURFACE``, ``CONICAL_SURFACE``;
* shape representations: ``ADVANCED_BREP_SHAPE_REPRESENTATION``,
  ``FACETED_BREP_SHAPE_REPRESENTATION``, ``SHAPE_REPRESENTATION``;
* units: complex/plain ``LENGTH_UNIT`` + ``SI_UNIT`` and
  ``CONVERSION_BASED_UNIT`` length measures;
* product/context entities (``PRODUCT``, ``PRODUCT_DEFINITION*``,
  ``APPLICATION_CONTEXT``, ``SHAPE_DEFINITION_REPRESENTATION``,
  ``UNCERTAINTY_MEASURE_WITH_UNIT``, ``GEOMETRIC_REPRESENTATION_CONTEXT`` ...)
  are accepted and ignored; they only supply the name and unit context.

Everything else (spheres, tori, splines, trimmed surfaces, arcs, ellipses,
mapped items, assemblies, open shells, ``BREP_WITH_VOIDS`` ...) raises
``UNSUPPORTED_EXACT_OPERATION`` with the entity id.

Reconstruction mapping
----------------------
The reader rebuilds one native body.  A ``CLOSED_SHELL`` whose faces are all
planar line-bounded polygons is rebuilt as, in this order:

1. a native ``box`` when the shell is exactly an axis-aligned box;
2. one ``polyhedron`` primitive when the shell is exactly convex;
3. one ``prism`` primitive when the shell is exactly a straight prism
   (translational extrusion of one planar polygon) and its orthonormal frame is
   exactly rational;
4. otherwise a set of convex ``polyhedron`` cells obtained by exactly
   triangulating the prism profile, when the shell is still an exact prism but
   its frame axes are not rational unit vectors;
5. otherwise ``UNSUPPORTED_EXACT_OPERATION``: general concave planar B-reps
   need a general exact convex decomposition, which is not implemented.

A shell with one or two circular planar caps and one or two analytic side faces
is rebuilt as a native ``cylinder`` / ``frustum`` primitive (cones use apex radius 0) with the
same fields as ``geometry.py`` (``start``, ``end``, ``axis``, ``xAxis``,
``yAxis``, ``height``, ``radius``, ``endRadius``, optional ``innerRadius``).
The taper is recovered exactly from the circular edge radii and the exact
distance between the cap planes; the STEP ``CONICAL_SURFACE`` ``semi_angle``
attribute is a transcendental REAL and is only used for a sign consistency
check, never as a length.  A hollow frustum/cone has no native primitive and
raises ``UNSUPPORTED_EXACT_OPERATION``; a hollow cylinder is supported.

A representation may contain several solids (``step_exchange`` writes one
``MANIFOLD_SOLID_BREP`` per edge-disconnected component).  Multiple planar
solids are concatenated as non-overlapping planar primitives; more than one
analytic solid, or a mix of planar and analytic solids, has no single native
body representation and raises ``UNSUPPORTED_EXACT_OPERATION``.

Units and exact decimal parsing
-------------------------------
Every STEP REAL/INTEGER, including ``1.25E-3`` and ``1.E-07`` forms, is parsed
as an exact :class:`fractions.Fraction` built from the decimal digit string; no
float is ever created and nothing is rounded.  The length context is resolved
from ``GLOBAL_UNIT_ASSIGNED_CONTEXT`` (falling back to the declared length
units) and converted exactly to millimetres:

* ``SI_UNIT`` prefixes are converted exactly (``.MILLI.`` -> 1 mm, ``.CENTI.``
  -> 10 mm, no prefix -> 1000 mm, ``.KILO.`` -> 1000000 mm, ...);
* ``CONVERSION_BASED_UNIT`` factors are multiplied exactly, e.g.
  ``LENGTH_MEASURE(25.4)`` inch -> ``Q(127, 5)`` millimetres;
* different declared length units are ambiguous and rejected; a file without
  any declared length unit is rejected rather than silently assumed to be mm;
* plane angles and solid angles are ignored because every reconstructed shape
  keeps exact rational geometry and no angle is needed (except the cone sign
  check above).

Exactness boundary and conventions
----------------------------------
* Coordinates, radii, heights and prism profiles are exact rationals.  No
  coordinate is rounded; a non-rational required value raises
  ``UNSUPPORTED_EXACT_OPERATION``.
* ``DIRECTION`` ratios that are already unit vectors are used as given.  A
  non-unit direction is normalized only when its squared length is a rational
  square; otherwise ``UNSUPPORTED_EXACT_OPERATION`` is raised for directions
  that must become exact unit frame axes.
* ``xAxis``/``yAxis`` of rebuilt axial solids are a free gauge: the file's
  ``CIRCLE`` reference direction is used when it is perpendicular to the axis
  and normalizable exactly, otherwise a deterministic exact rational frame is
  derived from :func:`sketch.framespec`.  The solid geometry is unchanged.
* The axial parameterization is canonical: ``start`` is the end with the
  smaller coordinate along the side surface axis, ``end`` is the other end,
  and a cone is stored as a ``frustum`` with ``start = apex`` (radius 0) and ``end = base``.  This
  can reverse ``start``/``end`` relative to the writer's original fields while
  describing the identical exact solid.
* The shell must be closed and consistently oriented: every ``EDGE_CURVE``
  must be used by exactly two ``ORIENTED_EDGE`` instances traversing it in
  opposite directions (the OCCT-style periodic seam line of a cylindrical or
  conical side face is the one documented exception: its two opposite uses
  live in the same side face and cancel).  Cap boundary loops must be
  counter-clockwise about the outward cap normal (holes clockwise).
* Every planar face must have exactly one outer boundary loop; a planar face
  with a hole is outside the subset (a cap hole on a hollow cylinder is the
  documented exception).
* The reconstruction never invents faces, splits edges or snaps points.  When
  the native kernel (``polyhedron``/``native_topology``) is importable, the
  rebuilt shape is validated with ``native_topology.describe`` before it is
  returned, so a successful call always returns a shape the kernel can rebuild.

Failure modes (all raise ``sketch.ModelError``)
-----------------------------------------------
* ``UNSUPPORTED_EXACT_OPERATION`` - unsupported entity/geometry family, arcs,
  planar holes, general concave planar B-rep, hollow frustum/cone, mixed
  analytic solids, non-rational required values, mixed/ambiguous units, missing
  length unit.
* ``INVALID_TOPOLOGY`` - malformed ISO 10303-21 text (with ``line``/``offset``
  details), undefined references, duplicate entity ids, open or non-manifold
  shells, orientation conflicts, cap/axis parameter inconsistencies (radius
  not matching the caps, caps not perpendicular to the axis, apex off axis...).
* ``MODEL_LIMIT`` - file larger than 2 MiB, more than 200000 entity instances,
  deep parameter nesting, oversized shells/cells, numeric literals outside the
  kernel exact range.
* ``INVALID_ARGUMENT`` - a non-string text argument or an unreadable file path.

Limits
------
``MAX_FILE_BYTES = 2 MiB``, ``MAX_ENTITIES = 200000``, a closed shell may have
at most 1024 faces, a face boundary loop at most 8192 members, and a rebuilt
planar body at most 256 convex cells (the native ``polyhedron.MAX_CELLS``
budget).

Dependencies
------------
The lexer, the unit resolution and all exact arithmetic depend only on the
standard library and :mod:`sketch`.  Convex cell construction/validation and
the optional final shape gate import the sibling kernel modules
``polyhedron``/``native_topology`` lazily, so this module can also be used
standalone for parsing.
"""

import os
import re
from math import isqrt

from sketch import (ModelError, Q, add, cross, dot, framespec, mul, number,
                    sub)

__all__ = ['read', 'read_text', 'supported_entities', 'describe_support']


# ---------------------------------------------------------------------------
# budgets and limits
# ---------------------------------------------------------------------------

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_ENTITIES = 200000
MAX_HEADER_RECORDS = 64
MAX_COMPLEX_PARTS = 64
MAX_VALUE_DEPTH = 64
MAX_NUMBER_CHARS = 512
MAX_EXPONENT = 4096
MAX_ID_DIGITS = 12
MAX_SHELLS = 256
MAX_FACES_PER_SHELL = 1024
MAX_BOUNDS_PER_FACE = 16
MAX_LOOP_MEMBERS = 8192
MAX_POLYHEDRON_FACES = 512
MAX_POLYHEDRON_VERTICES = 512
MAX_PROFILE_VERTICES = 512
MAX_PLANAR_CELLS = 256

# ``|semi_angle| < 5/3`` is strictly below pi/2 (1.5708... < 1.6667).
CONE_ANGLE_LIMIT = Q(5, 3)

_SOLID_NAMES = ('MANIFOLD_SOLID_BREP', 'FACETED_BREP')
_REPRESENTATION_NAMES = ('ADVANCED_BREP_SHAPE_REPRESENTATION',
                         'FACETED_BREP_SHAPE_REPRESENTATION',
                         'SHAPE_REPRESENTATION')
_SURFACE_REPRESENTATION_NAMES = ('MANIFOLD_SURFACE_SHAPE_REPRESENTATION',
                                 'GEOMETRICALLY_BOUNDED_WIREFRAME_SHAPE_REPRESENTATION')
_IGNORED_ITEM_NAMES = ('AXIS2_PLACEMENT_3D',
                       'GEOMETRIC_REPRESENTATION_CONTEXT')

_SI_PREFIX_EXPONENTS = {
    'EXA': 18,
    'PETA': 15,
    'TERA': 12,
    'GIGA': 9,
    'MEGA': 6,
    'KILO': 3,
    'HECTO': 2,
    'DECA': 1,
    'DECI': -1,
    'CENTI': -2,
    'MILLI': -3,
    'MICRO': -6,
    'NANO': -9,
    'PICO': -12,
    'FEMTO': -15,
    'ATTO': -18,
}

_IDENTIFIER = re.compile(r'[A-Za-z][A-Za-z0-9_-]*')
_NUMBER = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?')


# ---------------------------------------------------------------------------
# small formatting helpers
# ---------------------------------------------------------------------------

def _number_text(value):
    """Plain rational text for error details (never a float)."""
    exact = Q(value)
    if exact.denominator == 1:
        return str(exact.numerator)
    return str(exact.numerator) + '/' + str(exact.denominator)


def _point_text(point):
    return '(' + ', '.join(_number_text(value) for value in point) + ')'


# ---------------------------------------------------------------------------
# Part 21 value model
# ---------------------------------------------------------------------------

class _Ref:
    """``#123`` entity instance reference."""

    __slots__ = ('id',)

    def __init__(self, identifier):
        self.id = identifier


class _Enum:
    """``.T.`` / ``.MILLI.`` enumeration value."""

    __slots__ = ('name',)

    def __init__(self, name):
        self.name = name


class _Typed:
    """Typed parameter such as ``LENGTH_MEASURE(1.E-07)``."""

    __slots__ = ('name', 'args')

    def __init__(self, name, args):
        self.name = name
        self.args = args


class _Derived:
    """The ``*`` derived-attribute marker."""

    __slots__ = ()


_DERIVED = _Derived()


class _Entity:
    """One ``#id = ...;`` instance (simple or complex)."""

    __slots__ = ('id', 'name', 'args', 'parts')

    def __init__(self, identifier, name=None, args=None, parts=None):
        self.id = identifier
        self.name = name
        self.args = args
        self.parts = parts


class _Document:
    """Parsed exchange structure plus the resolved millimetre scale."""

    __slots__ = ('entities', 'order', 'header', 'scale')

    def __init__(self):
        self.entities = {}
        self.order = []
        self.header = []
        self.scale = Q(1)


# ---------------------------------------------------------------------------
# Part 21 lexing / parsing
# ---------------------------------------------------------------------------

def _strip_comments(text):
    """Remove ``/* ... */`` comments without touching string literals."""
    pieces = []
    position = 0
    length = len(text)
    while position < length:
        quote = text.find("'", position)
        comment = text.find('/*', position)
        if quote < 0 and comment < 0:
            pieces.append(text[position:])
            break
        if quote >= 0 and (comment < 0 or quote < comment):
            pieces.append(text[position:quote + 1])
            position = quote + 1
            while True:
                if position >= length:
                    raise ModelError(
                        'INVALID_TOPOLOGY',
                        'Unterminated string literal in the STEP text.')
                character = text[position]
                if character == "'":
                    if position + 1 < length and text[position + 1] == "'":
                        pieces.append("''")
                        position += 2
                        continue
                    pieces.append("'")
                    position += 1
                    break
                pieces.append(character)
                position += 1
            continue
        pieces.append(text[position:comment])
        closing = text.find('*/', comment + 2)
        if closing < 0:
            raise ModelError('INVALID_TOPOLOGY',
                             'Unterminated /* */ comment in the STEP text.')
        pieces.append(' ')
        position = closing + 2
    return ''.join(pieces)


def _exact_number(token):
    """Convert one STEP numeric literal to an exact Fraction (never a float)."""
    body = token
    negative = False
    if body[:1] in ('+', '-'):
        negative = body[0] == '-'
        body = body[1:]
    exponent = 0
    marker = body.find('E')
    if marker < 0:
        marker = body.find('e')
    if marker >= 0:
        exponent_text = body[marker + 1:]
        body = body[:marker]
        if not exponent_text or exponent_text in ('+', '-'):
            raise ModelError('INVALID_TOPOLOGY',
                             f'Malformed STEP REAL literal {token!r}.')
        exponent = int(exponent_text)
        if abs(exponent) > MAX_EXPONENT:
            raise ModelError('MODEL_LIMIT',
                             f'STEP numeric exponent of {token!r} is outside the supported range.',
                             value=token)
    whole, _, fraction = body.partition('.')
    digits = whole + fraction
    if not digits or not digits.isdigit():
        raise ModelError('INVALID_TOPOLOGY',
                         f'Unsupported STEP numeric literal {token!r}.')
    value = Q(int(digits), 10 ** len(fraction))
    if exponent > 0:
        value = value * 10 ** exponent
    elif exponent < 0:
        value = value / 10 ** (-exponent)
    if negative:
        value = -value
    try:
        return number(value, {})
    except ModelError as error:
        raise ModelError(
            'MODEL_LIMIT',
            f'STEP numeric literal {token!r} exceeds the exact rational range of the kernel.',
            value=token) from error


class _Parser:
    """Recursive-descent parser for the ISO 10303-21 exchange structure."""

    __slots__ = ('text', 'position', 'length', 'entities', 'order', 'header',
                 'depth', 'section')

    def __init__(self, text):
        self.text = text
        self.position = 0
        self.length = len(text)
        self.entities = {}
        self.order = []
        self.header = []
        self.depth = 0
        self.section = 'file'

    # -- cursor helpers -----------------------------------------------------

    def _fail(self, message):
        line = self.text.count('\n', 0, self.position) + 1
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'ISO 10303-21 syntax error in the {self.section} section near line {line}: {message}.',
            line=line, offset=self.position, section=self.section)

    def _skip(self):
        text = self.text
        position = self.position
        length = self.length
        while position < length and text[position] in ' \t\r\n\f\v':
            position += 1
        self.position = position

    def _peek(self):
        if self.position >= self.length:
            return ''
        return self.text[self.position]

    def _expect(self, character):
        if self.position >= self.length or self.text[self.position] != character:
            self._fail(f'expected {character!r}')
        self.position += 1

    def _word(self):
        match = _IDENTIFIER.match(self.text, self.position)
        if match is None:
            self._fail('expected a keyword')
        self.position = match.end()
        return match.group(0).upper()

    def _digits(self):
        start = self.position
        while self.position < self.length and self.text[self.position].isdigit():
            self.position += 1
        if self.position == start:
            self._fail('expected digits')
        if self.position - start > MAX_ID_DIGITS:
            raise ModelError('MODEL_LIMIT',
                             'A STEP entity identifier has too many digits.')
        return self.text[start:self.position]

    # -- document structure -------------------------------------------------

    def parse(self):
        self._skip()
        word = self._word()
        if word != 'ISO-10303-21':
            self._fail('expected ISO-10303-21;')
        self._expect(';')
        saw_data = False
        while True:
            self._skip()
            if self.position >= self.length:
                self._fail('missing the END-ISO-10303-21; terminator')
            word = self._word()
            if word == 'HEADER':
                self._expect(';')
                self.section = 'header'
                self._header_section()
            elif word == 'DATA':
                self._skip()
                if self._peek() == '(':
                    self._parse_parameter_list()
                self._expect(';')
                self.section = 'data'
                saw_data = True
                self._data_section()
            elif word == 'END-ISO-10303-21':
                self._expect(';')
                break
            elif word == 'ENDSEC':
                self._fail('unexpected ENDSEC')
            else:
                self._fail(f'unexpected top-level keyword {word!r}')
        if not saw_data:
            raise ModelError('INVALID_TOPOLOGY',
                             'The STEP file has no DATA section.')
        document = _Document()
        document.entities = self.entities
        document.order = self.order
        document.header = self.header
        return document

    def _ensure_record_capacity(self):
        if len(self.order) >= MAX_ENTITIES:
            raise ModelError(
                'MODEL_LIMIT',
                f'The STEP file defines more than {MAX_ENTITIES} entity instances.',
                limit=MAX_ENTITIES)

    def _header_section(self):
        while True:
            self._skip()
            if self._at_endsection():
                return
            if self.position >= self.length:
                self._fail('unterminated HEADER section')
            name = self._word()
            args = self._parse_parameter_list()
            self._expect(';')
            if len(self.header) < MAX_HEADER_RECORDS:
                self.header.append((name, args))

    def _data_section(self):
        while True:
            self._skip()
            if self._at_endsection():
                return
            if self.position >= self.length:
                self._fail('unterminated DATA section')
            if self._peek() != '#':
                self._fail('expected an entity instance beginning with #')
            self._parse_record()

    def _at_endsection(self):
        if self.position >= self.length:
            return False
        if not self.text[self.position].isalpha():
            return False
        save = self.position
        word = self._word()
        if word == 'ENDSEC':
            self._expect(';')
            return True
        self.position = save
        return False

    def _parse_record(self):
        self._expect('#')
        identifier = int(self._digits())
        if identifier <= 0:
            self._fail('entity identifiers must be positive')
        if identifier in self.entities:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'Entity #{identifier} is defined more than once.',
                entity=f'#{identifier}')
        self._skip()
        self._expect('=')
        entity = self._parse_entity(identifier)
        self._expect(';')
        self._ensure_record_capacity()
        self.entities[identifier] = entity
        self.order.append(identifier)

    # -- entity bodies ------------------------------------------------------

    def _parse_entity(self, identifier):
        self._skip()
        if self._peek() == '(':
            self.position += 1
            parts = []
            while True:
                self._skip()
                if self._peek() == ')':
                    self.position += 1
                    break
                name = self._word()
                args = self._parse_parameter_list()
                parts.append((name, args))
                if len(parts) > MAX_COMPLEX_PARTS:
                    raise ModelError('MODEL_LIMIT',
                                     'A complex STEP entity has too many parts.')
            if not parts:
                self._fail('an empty complex entity instance is not valid')
            return _Entity(identifier, parts=tuple(parts))
        name = self._word()
        args = self._parse_parameter_list()
        return _Entity(identifier, name=name, args=args)

    def _parse_parameter_list(self):
        if self.depth >= MAX_VALUE_DEPTH:
            raise ModelError('MODEL_LIMIT',
                             'STEP parameter nesting exceeds the supported depth.')
        self.depth += 1
        try:
            self._skip()
            self._expect('(')
            values = []
            self._skip()
            if self._peek() == ')':
                self.position += 1
                return tuple(values)
            while True:
                values.append(self._parse_value())
                if len(values) > MAX_ENTITIES:
                    raise ModelError('MODEL_LIMIT',
                                     'A STEP parameter list is too long.')
                self._skip()
                character = self._peek()
                if character == ',':
                    self.position += 1
                    continue
                if character == ')':
                    self.position += 1
                    return tuple(values)
                self._fail('expected , or ) inside a parameter list')
        finally:
            self.depth -= 1

    def _parse_value(self):
        self._skip()
        character = self._peek()
        if not character:
            self._fail('unexpected end of file inside a parameter value')
        if character == "'":
            return self._parse_string()
        if character == '#':
            return self._parse_reference()
        if character == '(':
            return self._parse_parameter_list()
        if character == '$':
            self.position += 1
            return None
        if character == '*':
            self.position += 1
            return _DERIVED
        if character == '.':
            if self.position + 1 < self.length and self.text[self.position + 1].isdigit():
                return self._parse_number()
            return self._parse_enumeration()
        if character.isdigit() or character in ('+', '-'):
            return self._parse_number()
        if character.isalpha() or character == '_':
            name = self._word()
            return _Typed(name, self._parse_parameter_list())
        self._fail(f'unexpected character {character!r} in a parameter value')

    def _parse_string(self):
        self._expect("'")
        pieces = []
        start = self.position
        while self.position < self.length:
            if self.text[self.position] == "'":
                if self.position + 1 < self.length and self.text[self.position + 1] == "'":
                    pieces.append(self.text[start:self.position + 1])
                    self.position += 2
                    start = self.position
                    continue
                pieces.append(self.text[start:self.position])
                self.position += 1
                return ''.join(pieces)
            self.position += 1
        self._fail('unterminated string literal')

    def _parse_reference(self):
        self._expect('#')
        return _Ref(int(self._digits()))

    def _parse_enumeration(self):
        self._expect('.')
        start = self.position
        while self.position < self.length and (
                self.text[self.position].isalnum()
                or self.text[self.position] == '_'):
            self.position += 1
        if self.position == start:
            self._fail('expected an enumeration value such as .T.')
        name = self.text[start:self.position].upper()
        self._expect('.')
        return _Enum(name)

    def _parse_number(self):
        match = _NUMBER.match(self.text, self.position)
        if match is None:
            self._fail('expected a number')
        token = match.group(0)
        self.position = match.end()
        if len(token) > MAX_NUMBER_CHARS:
            raise ModelError('MODEL_LIMIT',
                             'A STEP numeric literal is too long.', value=token)
        return _exact_number(token)


def _parse_document(text):
    stripped = _strip_comments(text)
    parser = _Parser(stripped)
    return parser.parse()


def _check_references(document):
    """Fail closed on dangling ``#id`` references anywhere in the DATA section."""
    entities = document.entities
    for identifier in document.order:
        entity = entities[identifier]
        pending = []
        if entity.args is not None:
            pending.append(entity.args)
        if entity.parts is not None:
            pending.extend(args for _, args in entity.parts)
        while pending:
            values = pending.pop()
            for value in values:
                if isinstance(value, _Ref):
                    if value.id not in entities:
                        raise ModelError(
                            'INVALID_TOPOLOGY',
                            f'Entity #{identifier} references the undefined entity #{value.id}.',
                            entity=f'#{identifier}', reference=f'#{value.id}')
                elif isinstance(value, _Typed):
                    pending.append(value.args)
                elif isinstance(value, tuple):
                    pending.append(value)


# ---------------------------------------------------------------------------
# entity / argument access helpers
# ---------------------------------------------------------------------------

def _entity(document, identifier, context):
    entity = document.entities.get(identifier)
    if entity is None:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: entity #{identifier} is referenced but never defined.',
            entity=f'#{identifier}')
    return entity


def _type_label(entity):
    if entity.name is not None:
        return entity.name
    return '(' + ''.join(name for name, _ in entity.parts) + ')'


def _names(entity):
    if entity.name is not None:
        return (entity.name,)
    return tuple(name for name, _ in entity.parts)


def _part(document, identifier, name):
    entity = _entity(document, identifier, 'entity')
    if entity.name == name:
        return entity.args
    if entity.parts is not None:
        for part_name, part_args in entity.parts:
            if part_name == name:
                return part_args
    return None


def _require_part(document, identifier, names, context, code='INVALID_TOPOLOGY'):
    entity = _entity(document, identifier, context)
    if isinstance(names, str):
        names = (names,)
    if entity.name in names:
        return entity.args
    if entity.parts is not None:
        for part_name, part_args in entity.parts:
            if part_name in names:
                return part_args
    expected = ' or '.join(names)
    raise ModelError(
        code,
        f'{context}: entity #{identifier} is {_type_label(entity)}; expected {expected}.',
        entity=f'#{identifier}', entityType=_type_label(entity),
        expected=list(names))


def _argument(args, index, owner, what):
    if index >= len(args):
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{what} of #{owner} is missing parameter {index + 1}.',
            entity=f'#{owner}')
    return args[index]


def _real_argument(args, index, owner, what):
    value = _argument(args, index, owner, what)
    if not isinstance(value, Q):
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{what} of #{owner} must be a REAL or INTEGER value.',
            entity=f'#{owner}')
    return value


def _reference_argument(args, index, owner, what):
    value = _argument(args, index, owner, what)
    if not isinstance(value, _Ref):
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{what} of #{owner} must be an entity reference.',
            entity=f'#{owner}')
    return value.id


def _optional_reference_argument(args, index, owner, what):
    value = _argument(args, index, owner, what)
    if value is None:
        return None
    if not isinstance(value, _Ref):
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{what} of #{owner} must be an entity reference or $.',
            entity=f'#{owner}')
    return value.id


def _enumeration_argument(args, index, owner, what):
    value = _argument(args, index, owner, what)
    if not isinstance(value, _Enum):
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{what} of #{owner} must be an enumeration value.',
            entity=f'#{owner}')
    return value.name


def _boolean_argument(args, index, owner, what):
    name = _enumeration_argument(args, index, owner, what)
    if name == 'T':
        return True
    if name == 'F':
        return False
    raise ModelError(
        'INVALID_TOPOLOGY',
        f'{what} of #{owner} must be .T. or .F., not .{name}.',
        entity=f'#{owner}')


def _list_argument(args, index, owner, what):
    value = _argument(args, index, owner, what)
    if not isinstance(value, tuple):
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{what} of #{owner} must be a parameter list.',
            entity=f'#{owner}')
    return value


# ---------------------------------------------------------------------------
# exact unit resolution
# ---------------------------------------------------------------------------

def _is_length_unit(document, identifier):
    entity = _entity(document, identifier, 'length unit')
    names = set(_names(entity))
    if 'LENGTH_UNIT' in names:
        return True
    si = _part(document, identifier, 'SI_UNIT')
    if si is not None and len(si) > 1 and isinstance(si[1], _Enum):
        return si[1].name in ('METRE', 'METER')
    conversion = _part(document, identifier, 'CONVERSION_BASED_UNIT')
    if conversion is not None and len(conversion) > 1 and isinstance(conversion[1], _Ref):
        measure = conversion[1].id
        return (_part(document, measure, 'LENGTH_MEASURE_WITH_UNIT') is not None
                or _part(document, measure, 'MEASURE_WITH_UNIT') is not None)
    return False


def _measure_with_unit_arguments(document, identifier):
    """Arguments of a length measure, plain or inside a complex instance."""
    args = _part(document, identifier, 'LENGTH_MEASURE_WITH_UNIT')
    if args is not None and len(args) >= 2:
        return args
    args = _part(document, identifier, 'MEASURE_WITH_UNIT')
    if args is not None and len(args) >= 2:
        return args
    entity = _entity(document, identifier, 'measure with unit')
    if entity.parts is not None:
        for _, part_args in entity.parts:
            if part_args is not None and len(part_args) >= 2:
                return part_args
    raise ModelError(
        'UNSUPPORTED_EXACT_OPERATION',
        f'Unit measure #{identifier} is {_type_label(entity)}; an exact '
        f'LENGTH_MEASURE_WITH_UNIT conversion factor is required.',
        entity=f'#{identifier}', entityType=_type_label(entity))


def _measure_value(document, args, owner):
    value = _argument(args, 0, owner, 'value_component')
    if isinstance(value, _Typed):
        if len(value.args) != 1:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'value_component of #{owner} has an unexpected typed parameter.',
                entity=f'#{owner}')
        value = value.args[0]
    if not isinstance(value, Q):
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'value_component of #{owner} must be an exact numeric measure.',
            entity=f'#{owner}')
    return value


def _unit_factor_mm(document, identifier, seen):
    """Exact millimetres per one unit of the given length unit entity."""
    if identifier in seen:
        raise ModelError('INVALID_TOPOLOGY',
                         'Cyclic unit conversion definition.',
                         entity=f'#{identifier}')
    seen = seen | {identifier}
    entity = _entity(document, identifier, 'length unit')
    names = set(_names(entity))
    if 'CONVERSION_BASED_UNIT' in names:
        args = _require_part(document, identifier, 'CONVERSION_BASED_UNIT',
                             f'length unit #{identifier}')
        measure = _reference_argument(args, 1, identifier, 'conversion_factor')
        measure_args = _measure_with_unit_arguments(document, measure)
        value = _measure_value(document, measure_args, measure)
        base = _reference_argument(measure_args, 1, measure, 'unit_component')
        if not _is_length_unit(document, base):
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                f'Length unit #{identifier} converts from #{base}, which is not a length unit.',
                entity=f'#{identifier}', reference=f'#{base}')
        return value * _unit_factor_mm(document, base, seen)
    if 'SI_UNIT' in names:
        args = _require_part(document, identifier, 'SI_UNIT',
                             f'length unit #{identifier}')
        unit_name = _argument(args, 1, identifier, 'name')
        if not isinstance(unit_name, _Enum) or unit_name.name not in ('METRE', 'METER'):
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                f'Length unit #{identifier} is not an SI metre unit.',
                entity=f'#{identifier}')
        prefix = _argument(args, 0, identifier, 'prefix')
        exponent = 0
        if prefix is not None:
            if not isinstance(prefix, _Enum) or prefix.name not in _SI_PREFIX_EXPONENTS:
                raise ModelError(
                    'UNSUPPORTED_EXACT_OPERATION',
                    f'Length unit #{identifier} uses the unknown SI prefix of {_type_label(entity)}.',
                    entity=f'#{identifier}')
            exponent = _SI_PREFIX_EXPONENTS[prefix.name]
        return Q(1000) * (Q(10) ** exponent)
    if 'LENGTH_UNIT' in names:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            f'Length unit #{identifier} is {_type_label(entity)} without an exact '
            f'SI_UNIT or CONVERSION_BASED_UNIT definition.',
            entity=f'#{identifier}', entityType=_type_label(entity))
    raise ModelError(
        'UNSUPPORTED_EXACT_OPERATION',
        f'Entity #{identifier} is not a supported length unit.',
        entity=f'#{identifier}')


def _length_scale(document):
    """Exact millimetres-per-unit scale, or raise for a missing/ambiguous unit."""
    factors = {}
    for identifier in document.order:
        if _is_length_unit(document, identifier):
            factors[identifier] = _unit_factor_mm(document, identifier, frozenset())
    context_units = []
    for identifier in document.order:
        args = _part(document, identifier, 'GLOBAL_UNIT_ASSIGNED_CONTEXT')
        if args is None:
            continue
        units = _list_argument(args, 0, identifier, 'units')
        for unit in units:
            if not isinstance(unit, _Ref):
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'GLOBAL_UNIT_ASSIGNED_CONTEXT #{identifier} references a non-entity unit.',
                    entity=f'#{identifier}')
            if unit.id in factors:
                context_units.append(unit.id)
    candidates = context_units if context_units else list(factors)
    if not candidates:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            'The STEP file declares no length unit; an exact millimetre scale cannot be established.',
            suggestion='Declare a LENGTH_UNIT with SI_UNIT(.MILLI.,.METRE.) in a '
                       'GLOBAL_UNIT_ASSIGNED_CONTEXT.')
    distinct = {}
    for identifier in candidates:
        factor = factors[identifier]
        if factor <= 0:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'Length unit #{identifier} has a nonpositive conversion factor.',
                entity=f'#{identifier}')
        distinct.setdefault(factor, identifier)
    if len(distinct) > 1:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            'The STEP file declares more than one different length unit; the '
            'importer refuses to guess a scale.',
            units=[_number_text(factor) for factor in sorted(distinct)],
            entities=[f'#{distinct[factor]}' for factor in sorted(distinct)])
    return next(iter(distinct))


# ---------------------------------------------------------------------------
# geometry resolvers (exact, scaled to millimetres)
# ---------------------------------------------------------------------------

def _coordinate_values(values, owner, what, dimension=3):
    if len(values) != dimension:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{what} of #{owner} must have exactly {dimension} coordinates.',
            entity=f'#{owner}')
    result = []
    for value in values:
        if not isinstance(value, Q):
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{what} of #{owner} contains a non-numeric coordinate.',
                entity=f'#{owner}')
        result.append(value)
    return tuple(result)


def _cartesian_point(document, identifier, context):
    args = _require_part(document, identifier, 'CARTESIAN_POINT', context)
    point = _coordinate_values(
        _list_argument(args, 1, identifier, 'coordinates'), identifier, 'point')
    scale = document.scale
    if scale == 1:
        return point
    return tuple(value * scale for value in point)


def _direction_vector(document, identifier, context):
    args = _require_part(document, identifier, 'DIRECTION', context)
    direction = _coordinate_values(
        _list_argument(args, 1, identifier, 'direction_ratios'), identifier, 'direction')
    if not any(direction):
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'DIRECTION #{identifier} is the zero vector.',
            entity=f'#{identifier}')
    return direction


def _vector_geometry(document, identifier, context):
    args = _require_part(document, identifier, 'VECTOR', context)
    direction = _direction_vector(
        document, _reference_argument(args, 1, identifier, 'orientation'), context)
    magnitude = _real_argument(args, 2, identifier, 'magnitude')
    if magnitude == 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'VECTOR #{identifier} has zero magnitude.',
            entity=f'#{identifier}')
    return direction, magnitude


def _axis2_placement(document, identifier, context):
    args = _require_part(document, identifier, 'AXIS2_PLACEMENT_3D', context)
    location = _cartesian_point(
        document, _reference_argument(args, 1, identifier, 'location'), context)
    axis_id = _optional_reference_argument(args, 2, identifier, 'axis')
    reference_id = _optional_reference_argument(args, 3, identifier, 'ref_direction')
    axis = (Q(0), Q(0), Q(1)) if axis_id is None \
        else _direction_vector(document, axis_id, context)
    reference = (Q(1), Q(0), Q(0)) if reference_id is None \
        else _direction_vector(document, reference_id, context)
    return location, axis, reference


def _line_geometry(document, identifier, context):
    args = _require_part(document, identifier, 'LINE', context)
    point = _cartesian_point(
        document, _reference_argument(args, 1, identifier, 'pnt'), context)
    direction, _magnitude = _vector_geometry(
        document, _reference_argument(args, 2, identifier, 'dir'), context)
    return point, direction


def _circle_geometry(document, identifier, context):
    args = _require_part(document, identifier, 'CIRCLE', context)
    location, normal, reference = _axis2_placement(
        document, _reference_argument(args, 1, identifier, 'position'), context)
    radius = _real_argument(args, 2, identifier, 'radius')
    if radius <= 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'CIRCLE #{identifier} has a nonpositive radius.',
            entity=f'#{identifier}')
    if dot(normal, reference) != 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'CIRCLE #{identifier} reference direction is not perpendicular to its plane normal.',
            entity=f'#{identifier}')
    return {'center': location, 'normal': normal, 'reference': reference,
            'radius': radius * document.scale}


def _plane_geometry(document, identifier, context):
    args = _require_part(document, identifier, 'PLANE', context)
    return _axis2_placement(
        document, _reference_argument(args, 1, identifier, 'position'), context)


def _cylindrical_geometry(document, identifier, context):
    args = _require_part(document, identifier, 'CYLINDRICAL_SURFACE', context)
    location, axis, reference = _axis2_placement(
        document, _reference_argument(args, 1, identifier, 'position'), context)
    radius = _real_argument(args, 2, identifier, 'radius')
    if radius <= 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'CYLINDRICAL_SURFACE #{identifier} has a nonpositive radius.',
            entity=f'#{identifier}')
    return {'location': location, 'axis': axis, 'reference': reference,
            'radius': radius * document.scale}


def _conical_geometry(document, identifier, context):
    args = _require_part(document, identifier, 'CONICAL_SURFACE', context)
    location, axis, reference = _axis2_placement(
        document, _reference_argument(args, 1, identifier, 'position'), context)
    radius = _real_argument(args, 2, identifier, 'radius')
    semi_angle = _real_argument(args, 3, identifier, 'semi_angle')
    if radius < 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'CONICAL_SURFACE #{identifier} has a negative placement radius.',
            entity=f'#{identifier}')
    if semi_angle == 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'CONICAL_SURFACE #{identifier} has a zero semi angle; a cylinder '
            f'must use CYLINDRICAL_SURFACE.',
            entity=f'#{identifier}')
    return {'location': location, 'axis': axis, 'reference': reference,
            'radius': radius * document.scale, 'semi_angle': semi_angle}


# ---------------------------------------------------------------------------
# topology resolvers
# ---------------------------------------------------------------------------

def _vertex_point(document, identifier, context):
    args = _require_part(document, identifier, 'VERTEX_POINT', context)
    return _cartesian_point(
        document, _reference_argument(args, 1, identifier, 'vertex_geometry'), context)


def _edge_curve(document, identifier, context):
    args = _require_part(document, identifier, 'EDGE_CURVE', context)
    start = _vertex_point(
        document, _reference_argument(args, 1, identifier, 'edge_start'), context)
    end = _vertex_point(
        document, _reference_argument(args, 2, identifier, 'edge_end'), context)
    curve = _reference_argument(args, 3, identifier, 'edge_geometry')
    same_sense = True
    if len(args) > 4:
        same_sense = _boolean_argument(args, 4, identifier, 'same_sense')
    return {'start': start, 'end': end, 'curve': curve, 'same_sense': same_sense}


def _oriented_edge(document, identifier, context):
    args = _require_part(document, identifier, 'ORIENTED_EDGE', context)
    edge = _reference_argument(args, 3, identifier, 'edge_element')
    orientation = _boolean_argument(args, 4, identifier, 'orientation')
    return edge, orientation


def _edge_loop(document, identifier, context):
    args = _require_part(document, identifier, 'EDGE_LOOP', context)
    return _list_argument(args, 1, identifier, 'edge_list')


def _face_bound(document, identifier, context):
    entity = _entity(document, identifier, context)
    names = _names(entity)
    is_outer = 'FACE_OUTER_BOUND' in names
    if not is_outer and 'FACE_BOUND' not in names:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: entity #{identifier} is {_type_label(entity)}; '
            f'expected FACE_OUTER_BOUND or FACE_BOUND.',
            entity=f'#{identifier}', entityType=_type_label(entity))
    args = _require_part(document, identifier, ('FACE_OUTER_BOUND', 'FACE_BOUND'), context)
    loop = _reference_argument(args, 1, identifier, 'bound')
    orientation = _boolean_argument(args, 2, identifier, 'orientation')
    return is_outer, orientation, loop


def _advanced_face(document, identifier, context):
    args = _require_part(document, identifier, 'ADVANCED_FACE', context)
    bounds = _list_argument(args, 1, identifier, 'bounds')
    surface = _reference_argument(args, 2, identifier, 'face_geometry')
    same_sense = _boolean_argument(args, 3, identifier, 'same_sense')
    return bounds, surface, same_sense


# ---------------------------------------------------------------------------
# exact math helpers over rational points
# ---------------------------------------------------------------------------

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


def _unit_direction(vector, owner, what):
    """Exact rational unit vector for a frame axis or raise ModelError."""
    squared = dot(vector, vector)
    if squared == 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{what} of #{owner} is the zero vector.',
            entity=f'#{owner}')
    if squared == 1:
        return vector
    root = _rational_sqrt(squared)
    if root is None:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            f'{what} of #{owner} is not an exact rational unit vector and cannot '
            f'be normalized exactly; native frames require exact unit axes.',
            entity=f'#{owner}',
            suggestion='Use a direction whose squared length is a rational '
                       'square, such as an axis-aligned unit direction.')
    return tuple(value / root for value in vector)


def _newell(polygon):
    """Exact Newell area vector of a planar polygon."""
    total = (Q(0), Q(0), Q(0))
    count = len(polygon)
    for index in range(count):
        total = add(total, cross(polygon[index], polygon[(index + 1) % count]))
    return total


def _signed_volume(polygons):
    total = Q(0)
    for entry in polygons:
        polygon = entry['polygon']
        origin = polygon[0]
        for index in range(1, len(polygon) - 1):
            total += dot(origin, cross(polygon[index], polygon[index + 1]))
    return total / 6


def _centroid(polygon):
    count = len(polygon)
    return tuple(sum(point[index] for point in polygon) / count for index in range(3))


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


def _triangulate_flat(flat, context):
    """Exact ear clipping of a simple, non-degenerate 2D polygon."""
    count = len(flat)
    if count < 3:
        raise ModelError('INVALID_TOPOLOGY',
                         f'{context}: a face boundary needs at least three vertices.')
    area = Q(0)
    for index in range(count):
        a = flat[index]
        b = flat[(index + 1) % count]
        area += a[0] * b[1] - a[1] * b[0]
    if area == 0:
        raise ModelError('INVALID_TOPOLOGY',
                         f'{context}: a projected face boundary has zero area.')
    order = list(range(count))
    if area < 0:
        order.reverse()
    remaining = list(order)
    triangles = []
    budget = 4 * count + 16
    while len(remaining) > 3:
        budget -= 1
        if budget < 0:
            raise ModelError('INVALID_TOPOLOGY',
                             f'{context}: could not triangulate a simple planar boundary.')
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
            raise ModelError('INVALID_TOPOLOGY',
                             f'{context}: a face boundary is not a simple polygon.')
    triangles.append((remaining[0], remaining[1], remaining[2]))
    return triangles


# ---------------------------------------------------------------------------
# edge / face / shell records
# ---------------------------------------------------------------------------

def _edge_record(document, identifier, context):
    """Typed edge binding: line or full-circle, with exact geometry checks."""
    info = _edge_curve(document, identifier, context)
    curve_id = info['curve']
    kind = None
    curve = None
    if _part(document, curve_id, 'LINE') is not None:
        kind = 'line'
        point, direction = _line_geometry(document, curve_id, context)
        span = sub(info['end'], info['start'])
        if not any(span):
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: EDGE_CURVE #{identifier} has a zero-length straight edge.',
                entity=f'#{identifier}')
        if any(cross(direction, sub(info['start'], point))) \
                or any(cross(direction, sub(info['end'], point))):
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: the vertices of line edge #{identifier} are not on its LINE.',
                entity=f'#{identifier}')
        curve = {'kind': 'line', 'point': point, 'direction': direction}
    elif _part(document, curve_id, 'CIRCLE') is not None:
        kind = 'circle'
        circle = _circle_geometry(document, curve_id, context)
        if info['start'] != info['end']:
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                f'{context}: circular arc edge #{identifier} is outside the exact '
                f'full-circle subset.',
                entity=f'#{identifier}', entityType='EDGE_CURVE',
                suggestion='Only full circles that start and end at the same '
                           'deterministic seam vertex are supported.')
        offset = sub(info['start'], circle['center'])
        if dot(offset, offset) != circle['radius'] * circle['radius']:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: the seam vertex of circle edge #{identifier} is not on its CIRCLE.',
                entity=f'#{identifier}')
        if dot(offset, circle['normal']) != 0:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: the seam vertex of circle edge #{identifier} is off the circle plane.',
                entity=f'#{identifier}')
        curve = {'kind': 'circle', 'center': circle['center'],
                 'normal': circle['normal'], 'reference': circle['reference'],
                 'radius': circle['radius']}
    else:
        entity = _entity(document, curve_id, context)
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            f'{context}: edge curve {_type_label(entity)} #{curve_id} is outside '
            f'the exact line/circle subset.',
            entity=f'#{curve_id}', entityType=_type_label(entity),
            suggestion='Only LINE and full CIRCLE edge curves are supported.')
    return {'id': identifier, 'start': info['start'], 'end': info['end'],
            'same_sense': info['same_sense'], 'kind': kind, 'curve': curve}


def _loop_uses(document, identifier, context, edge_cache):
    """Planarise one EDGE_LOOP into directed uses and verify exact closure."""
    members = _edge_loop(document, identifier, context)
    if not members:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: EDGE_LOOP #{identifier} has no members.',
            entity=f'#{identifier}')
    if len(members) > MAX_LOOP_MEMBERS:
        raise ModelError(
            'MODEL_LIMIT',
            f'{context}: EDGE_LOOP #{identifier} has more than {MAX_LOOP_MEMBERS} members.',
            entity=f'#{identifier}')
    uses = []
    for position, member in enumerate(members):
        if not isinstance(member, _Ref):
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: member {position + 1} of EDGE_LOOP #{identifier} is not an entity reference.',
                entity=f'#{identifier}')
        edge_id, orientation = _oriented_edge(
            document, member.id, f'{context} oriented edge {position + 1}')
        edge = edge_cache.get(edge_id)
        if edge is None:
            edge = _edge_record(document, edge_id, context)
            edge_cache[edge_id] = edge
        uses.append({
            'edge': edge_id,
            'edge_record': edge,
            'orientation': orientation,
            'start': edge['start'] if orientation else edge['end'],
            'end': edge['end'] if orientation else edge['start'],
        })
    origin = uses[0]['start']
    cursor = origin
    for use in uses:
        if use['start'] != cursor:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: EDGE_LOOP #{identifier} is not a closed edge loop at '
                f'edge #{use["edge"]}.',
                entity=f'#{identifier}')
        cursor = use['end']
    if cursor != origin:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: EDGE_LOOP #{identifier} is not a closed edge loop.',
            entity=f'#{identifier}')
    return uses


def _surface_record(document, identifier, context):
    if _part(document, identifier, 'PLANE') is not None:
        location, axis, reference = _plane_geometry(document, identifier, context)
        return {'kind': 'plane', 'location': location, 'axis': axis,
                'reference': reference}
    if _part(document, identifier, 'CYLINDRICAL_SURFACE') is not None:
        data = _cylindrical_geometry(document, identifier, context)
        return {'kind': 'cylinder', 'location': data['location'],
                'axis': data['axis'], 'reference': data['reference'],
                'radius': data['radius']}
    if _part(document, identifier, 'CONICAL_SURFACE') is not None:
        data = _conical_geometry(document, identifier, context)
        return {'kind': 'cone', 'location': data['location'],
                'axis': data['axis'], 'reference': data['reference'],
                'radius': data['radius'], 'semi_angle': data['semi_angle']}
    entity = _entity(document, identifier, context)
    raise ModelError(
        'UNSUPPORTED_EXACT_OPERATION',
        f'{context}: face surface {_type_label(entity)} #{identifier} is outside '
        f'the exact plane/cylinder/cone subset.',
        entity=f'#{identifier}', entityType=_type_label(entity),
        suggestion='Only PLANE, CYLINDRICAL_SURFACE and CONICAL_SURFACE faces '
                   'are supported.')


def _face_record(document, face_id, context, edge_cache):
    bounds_refs, surface_id, same_sense = _advanced_face(document, face_id, context)
    if not bounds_refs:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: ADVANCED_FACE #{face_id} has no face bounds.',
            entity=f'#{face_id}')
    if len(bounds_refs) > MAX_BOUNDS_PER_FACE:
        raise ModelError(
            'MODEL_LIMIT',
            f'{context}: ADVANCED_FACE #{face_id} has more than {MAX_BOUNDS_PER_FACE} bounds.',
            entity=f'#{face_id}')
    surface = _surface_record(document, surface_id, f'{context} face surface')
    bounds = []
    outer_count = 0
    for position, bound_ref in enumerate(bounds_refs):
        if not isinstance(bound_ref, _Ref):
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: bound {position + 1} of face #{face_id} is not an entity reference.',
                entity=f'#{face_id}')
        is_outer, orientation, loop_id = _face_bound(
            document, bound_ref.id, f'{context} bound {position + 1}')
        uses = _loop_uses(
            document, loop_id, f'{context} bound {position + 1} loop', edge_cache)
        bounds.append({'outer': is_outer, 'orientation': orientation,
                       'loop': loop_id, 'uses': uses})
        if is_outer:
            outer_count += 1
    if outer_count == 0 and len(bounds) == 1:
        # Tolerated legacy convention: one plain FACE_BOUND is the outer bound.
        bounds[0]['outer'] = True
        outer_count = 1
    if outer_count != 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: ADVANCED_FACE #{face_id} must carry exactly one outer '
            f'boundary; found {outer_count}.',
            entity=f'#{face_id}')
    return {'id': face_id, 'surface': surface, 'same_sense': same_sense,
            'bounds': bounds, 'kind': None}


def _classify_face(record, context):
    surface = record['surface']
    kinds = set()
    for bound in record['bounds']:
        for use in bound['uses']:
            kinds.add(use['edge_record']['kind'])
    if surface['kind'] == 'plane':
        if kinds == {'line'}:
            for bound in record['bounds']:
                if not bound['outer']:
                    raise ModelError(
                        'UNSUPPORTED_EXACT_OPERATION',
                        f'{context}: planar face #{record["id"]} has an inner '
                        f'boundary loop (a hole); exact native planar cells '
                        f'cannot carry holes.',
                        entity=f'#{record["id"]}',
                        suggestion='Import the solid without planar holes.')
            record['kind'] = 'polygon'
        elif kinds == {'circle'}:
            record['kind'] = 'cap'
        else:
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                f'{context}: planar face #{record["id"]} mixes straight and '
                f'circular boundary edges; a trimmed planar face is outside the '
                f'exact subset.',
                entity=f'#{record["id"]}')
    elif surface['kind'] in ('cylinder', 'cone'):
        for bound in record['bounds']:
            if not bound['outer']:
                raise ModelError(
                    'UNSUPPORTED_EXACT_OPERATION',
                    f'{context}: analytic face #{record["id"]} has an inner '
                    f'boundary loop; trimmed analytic faces are outside the '
                    f'exact subset.',
                    entity=f'#{record["id"]}')
        record['kind'] = 'curved'
    return record


def _edge_usage(records, context):
    """Validate two opposite uses per edge; return edge -> uses mapping."""
    usage = {}
    for index, record in enumerate(records):
        for bound in record['bounds']:
            for use in bound['uses']:
                usage.setdefault(use['edge'], []).append({
                    'face': index,
                    'sign': 1 if use['orientation'] else -1,
                    'kind': use['edge_record']['kind'],
                })
    for edge_id, uses in usage.items():
        if len(uses) != 2:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: EDGE_CURVE #{edge_id} is used by {len(uses)} '
                f'oriented edge(s); a closed manifold shell requires exactly two.',
                entity=f'#{edge_id}', uses=len(uses))
        first, second = uses
        if first['sign'] == second['sign']:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: shell orientation conflict on EDGE_CURVE #{edge_id}; '
                f'both incident faces traverse it in the same direction.',
                entity=f'#{edge_id}')
        if first['face'] == second['face']:
            face = records[first['face']]
            if face['surface']['kind'] not in ('cylinder', 'cone') \
                    or first['kind'] != 'line':
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: EDGE_CURVE #{edge_id} is used twice by face '
                    f'#{face["id"]}; only the periodic seam line of a cylindrical '
                    f'or conical side face may repeat an edge.',
                    entity=f'#{edge_id}')
    return usage


def _check_vertex_fans(records, usage, context):
    """Reject non-manifold vertex fans (two shells touching at a vertex)."""
    vertices = {}
    for index, record in enumerate(records):
        for bound in record['bounds']:
            for use in bound['uses']:
                edge = use['edge_record']
                if edge['kind'] != 'line':
                    continue
                for point in (edge['start'], edge['end']):
                    vertex = vertices.get(point)
                    if vertex is None:
                        vertex = {'edges': set(), 'faces': set()}
                        vertices[point] = vertex
                    vertex['edges'].add(edge['id'])
                    vertex['faces'].add(index)
    for point, vertex in vertices.items():
        if len(vertex['faces']) < 2:
            continue
        start = min(vertex['faces'])
        reached = {start}
        pending = [start]
        while pending:
            current = pending.pop()
            for edge_id in vertex['edges']:
                for use in usage[edge_id]:
                    neighbour = use['face']
                    if neighbour in reached:
                        continue
                    reached.add(neighbour)
                    pending.append(neighbour)
        if reached != vertex['faces']:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: the shell is non-manifold at vertex {_point_text(point)}; '
                f'its incident faces are not connected through incident edges.',
                vertex=_point_text(point))


def _shell_components(count, usage):
    """Split a shell into edge-connected face components (deterministic order)."""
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

def _planar_polygons(records):
    """Extract oriented outward planar polygons with exact consistency checks."""
    polygons = []
    for record in records:
        face_id = record['id']
        context = f'planar face #{face_id}'
        outer = None
        for bound in record['bounds']:
            if bound['outer']:
                outer = bound
                break
        if outer is None:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: no outer boundary loop.',
                entity=f'#{face_id}')
        polygon = [use['start'] for use in outer['uses']]
        if len(polygon) < 3:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: a planar face needs at least three boundary edges; '
                f'found {len(polygon)}.',
                entity=f'#{face_id}')
        if len(polygon) > MAX_POLYHEDRON_VERTICES:
            raise ModelError(
                'MODEL_LIMIT',
                f'{context}: a planar face has {len(polygon)} boundary vertices; '
                f'the native polyhedron accepts at most {MAX_POLYHEDRON_VERTICES}.',
                entity=f'#{face_id}', limit=MAX_POLYHEDRON_VERTICES)
        if len(set(polygon)) != len(polygon):
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: the boundary loop repeats a vertex.',
                entity=f'#{face_id}')
        normal = _newell(polygon)
        if not any(normal):
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: the boundary loop encloses zero area.',
                entity=f'#{face_id}')
        surface = record['surface']
        plane_point = surface['location']
        plane_axis = surface['axis']
        for point in polygon:
            if dot(plane_axis, sub(point, plane_point)) != 0:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: boundary vertex {_point_text(point)} is not on '
                    f'the face PLANE.',
                    entity=f'#{face_id}')
        face_normal = plane_axis if record['same_sense'] else mul(plane_axis, Q(-1))
        expected = face_normal if outer['orientation'] else mul(face_normal, Q(-1))
        if dot(normal, expected) <= 0:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: the boundary loop orientation disagrees with the '
                f'face and PLANE sense.',
                entity=f'#{face_id}')
        for use in outer['uses']:
            edge = use['edge_record']
            direction = sub(use['end'], use['start'])
            if not any(direction):
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: boundary edge #{edge["id"]} has zero length.',
                    entity=f'#{edge["id"]}')
            if any(cross(edge['curve']['direction'], direction)):
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: boundary edge #{edge["id"]} is not collinear '
                    f'with its LINE curve.',
                    entity=f'#{edge["id"]}')
        if dot(normal, face_normal) < 0:
            polygon.reverse()
            normal = _newell(polygon)
        polygons.append({'face': face_id, 'polygon': polygon, 'normal': normal})
    return polygons


def _is_convex(polygons):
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


def _box_primitive(polygon_faces, volume):
    """Exact axis-aligned box detection for a six-faced shell."""
    if len(polygon_faces) != 6:
        return None
    axes = []
    for polygon in polygon_faces:
        normal = _newell(polygon)
        nonzero = [index for index in range(3) if normal[index] != 0]
        if len(nonzero) != 1:
            return None
        axes.append((nonzero[0], 1 if normal[nonzero[0]] > 0 else -1))
    if len(set(axes)) != 6:
        return None
    if set(axes) != {(0, 1), (0, -1), (1, 1), (1, -1), (2, 1), (2, -1)}:
        return None
    points = sorted({point for polygon in polygon_faces for point in polygon})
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
    for (axis, sign), polygon in zip(axes, polygon_faces):
        target = low[axis] if sign < 0 else high[axis]
        for point in polygon:
            if point[axis] != target:
                return None
    box_volume = (high[0] - low[0]) * (high[1] - low[1]) * (high[2] - low[2])
    if box_volume != volume:
        return None
    return {'type': 'box', 'min': low, 'max': high}


def _prism_lateral_faces(polygons, first, second, start_polygon, start_set, delta):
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
        moved = {(point[0] + delta[0], point[1] + delta[1], point[2] + delta[2])
                 for point in bottom}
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
    """Detect an exact straight prism: one cap polygon translated onto the other."""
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
            moved = {(point[0] + delta[0], point[1] + delta[1], point[2] + delta[2])
                     for point in start_set}
            if moved != set(end_polygon):
                continue
            if _prism_lateral_faces(polygons, first, second, start_polygon,
                                    start_set, delta):
                return {'polygon': start_polygon, 'delta': delta}
    return None


def _prism_shape(record, volume):
    """Exact ``prism`` primitive for a detected prism, or None when not rational."""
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
    first_edge = sub(simple[1], simple[0])
    length = _rational_sqrt(dot(first_edge, first_edge))
    if length is None or length == 0:
        return None
    x_axis = tuple(value / length for value in first_edge)
    if dot(x_axis, normal) != 0:
        return None
    y_axis = cross(normal, x_axis)
    origin = simple[0]
    profile = []
    for point in simple:
        offset = sub(point, origin)
        profile.append((dot(offset, x_axis), dot(offset, y_axis)))
    if not _is_simple_flat(profile):
        return None
    area = Q(0)
    for index in range(len(profile)):
        a = profile[index]
        b = profile[(index + 1) % len(profile)]
        area += a[0] * b[1] - a[1] * b[0]
    if area == 0:
        return None
    if abs(area) / 2 * height != volume:
        return None
    return {'type': 'prism',
            'frame': {'origin': origin, 'xAxis': x_axis, 'yAxis': y_axis,
                      'normal': normal},
            'height': height, 'polygon': profile}


def _prism_cells(record, context, volume):
    """Exact convex cell decomposition of a prism into triangular prisms."""
    polygon = record['polygon']
    delta = record['delta']
    simple = _simplify_polygon(polygon)
    if len(simple) < 3:
        return None
    if len(simple) > MAX_PROFILE_VERTICES:
        raise ModelError(
            'MODEL_LIMIT',
            f'{context}: prism profile has more than {MAX_PROFILE_VERTICES} vertices.',
            limit=MAX_PROFILE_VERTICES)
    drop = max(range(3), key=lambda index: abs(delta[index]))
    axes = [index for index in range(3) if index != drop]
    flat = [(point[axes[0]], point[axes[1]]) for point in simple]
    if not _is_simple_flat(flat):
        return None
    triangles = _triangulate_flat(flat, context)
    if len(triangles) > MAX_PLANAR_CELLS:
        raise ModelError(
            'MODEL_LIMIT',
            f'{context}: exact cell decomposition needs {len(triangles)} cells; '
            f'the importer accepts at most {MAX_PLANAR_CELLS}.',
            cells=len(triangles), limit=MAX_PLANAR_CELLS)
    import polyhedron as ph
    cells = []
    for first, middle, last in triangles:
        base = [simple[first], simple[middle], simple[last]]
        top = [add(point, delta) for point in base]
        # The bottom triangle must be traversed opposite to the three lateral
        # quads so that every cell edge is used once in each direction.
        faces = [[base[0], base[2], base[1]], [top[0], top[1], top[2]],
                 [base[0], base[1], top[1], top[0]],
                 [base[1], base[2], top[2], top[1]],
                 [base[2], base[0], top[0], top[2]]]
        try:
            cells.append(ph.make(faces))
        except ModelError as error:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: a rebuilt convex cell failed exact validation: {error}',
                cause=error.code) from error
    total = Q(0)
    for cell in cells:
        total += ph.volume(cell)
    if total != volume:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: the exact cell decomposition volume {_number_text(total)} '
            f'disagrees with the shell volume {_number_text(volume)}.',
            cells=len(cells))
    return cells


def _planar_primitives(records, context):
    if len(records) < 4:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: a closed solid needs at least four planar faces.',
            entity=f'#{records[0]["id"]}')
    polygons = _planar_polygons(records)
    volume = _signed_volume(polygons)
    if volume == 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: the closed planar shell encloses zero volume.',
            entity=f'#{records[0]["id"]}')
    if volume < 0:
        for entry in polygons:
            entry['polygon'] = list(reversed(entry['polygon']))
            entry['normal'] = _newell(entry['polygon'])
        volume = -volume
    polygon_faces = [entry['polygon'] for entry in polygons]
    box = _box_primitive(polygon_faces, volume)
    if box is not None:
        return [box]
    if _is_convex(polygons):
        if len(polygons) > MAX_POLYHEDRON_FACES:
            raise ModelError(
                'MODEL_LIMIT',
                f'{context}: a convex cell has {len(polygons)} faces; the native '
                f'polyhedron accepts at most {MAX_POLYHEDRON_FACES}.',
                limit=MAX_POLYHEDRON_FACES)
        vertices = set()
        for polygon in polygon_faces:
            vertices.update(polygon)
        if len(vertices) > MAX_POLYHEDRON_VERTICES:
            raise ModelError(
                'MODEL_LIMIT',
                f'{context}: a convex cell has {len(vertices)} vertices; the native '
                f'polyhedron accepts at most {MAX_POLYHEDRON_VERTICES}.',
                limit=MAX_POLYHEDRON_VERTICES)
        return [{'type': 'polyhedron',
                 'faces': [list(polygon) for polygon in polygon_faces]}]
    prism = _find_prism(polygons)
    if prism is not None:
        primitive = _prism_shape(prism, volume)
        if primitive is not None:
            return [primitive]
        cells = _prism_cells(prism, context, volume)
        if cells is not None:
            return cells
    raise ModelError(
        'UNSUPPORTED_EXACT_OPERATION',
        f'{context}: the closed planar shell is concave and is not an exact '
        f'straight prism; exact convex decomposition of a general concave planar '
        f'B-rep is not implemented.',
        entity=f'#{polygons[0]["face"]}',
        faceIds=[f'#{entry["face"]}' for entry in polygons[:16]],
        suggestion='Import a convex solid, an exact straight prism (for example a '
                   'union of boxes that stays prismatic), or one solid per file.')


# ---------------------------------------------------------------------------
# axial (cylinder / frustum / cone) reconstruction
# ---------------------------------------------------------------------------

def _face_circles(face, context):
    """Circular edge uses of one face, in boundary order."""
    circles = []
    for bound in face['bounds']:
        for use in bound['uses']:
            edge = use['edge_record']
            if edge['kind'] != 'circle':
                continue
            curve = edge['curve']
            circles.append({
                'edge': edge['id'],
                'center': curve['center'],
                'normal': curve['normal'],
                'reference': curve['reference'],
                'radius': curve['radius'],
                'same_sense': edge['same_sense'],
                'orientation': use['orientation'],
            })
    return circles


def _axial_sides(sides, context):
    """Resolve coaxial analytic side faces and their circular bounds."""
    data = []
    for side in sides:
        surface = side['surface']
        item = {'face': side, 'surface': surface,
                'circles': _face_circles(side, context)}
        item['axis'] = _unit_direction(surface['axis'], side['id'],
                                       'analytic face axis')
        if surface['kind'] == 'cylinder':
            item['type'] = 'cylinder'
            item['radius'] = surface['radius']
        else:
            item['type'] = 'cone'
            item['radius'] = surface['radius']
            item['semi_angle'] = surface['semi_angle']
            if abs(surface['semi_angle']) >= CONE_ANGLE_LIMIT:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: conical face #{side["id"]} semi angle is outside '
                    f'the open interval (-pi/2, pi/2).',
                    entity=f'#{side["id"]}')
        if not item['circles']:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: analytic face #{side["id"]} has no circular boundary edge.',
                entity=f'#{side["id"]}')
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
                f'{context}: analytic side face #{item["face"]["id"]} is not '
                f'coaxial with the other side faces.',
                entity=f'#{item["face"]["id"]}')
        item['axis'] = axis
        if any(cross(sub(item['surface']['location'], base_point), axis)):
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: analytic side face #{item["face"]["id"]} placement is '
                f'off the common axis.',
                entity=f'#{item["face"]["id"]}')
        for circle in item['circles']:
            if any(cross(circle['normal'], axis)):
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: circular edge #{circle["edge"]} is not coaxial '
                    f'with the side surface.',
                    entity=f'#{circle["edge"]}')
            if any(cross(sub(circle['center'], base_point), axis)):
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: circular edge #{circle["edge"]} is not centered '
                    f'on the common axis.',
                    entity=f'#{circle["edge"]}')
    return axis, base_point, data


def _axial_caps(caps, axis, base_point, context):
    """Resolve circular planar caps, their orientation and their radii."""
    data = []
    for cap in caps:
        surface = cap['surface']
        plane_axis = surface['axis']
        if any(cross(plane_axis, axis)):
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: cap face #{cap["id"]} plane is not perpendicular to '
                f'the side axis.',
                entity=f'#{cap["id"]}')
        plane_sign = 1 if dot(plane_axis, axis) > 0 else -1
        normal_sign = plane_sign * (1 if cap['same_sense'] else -1)
        center = None
        outer = None
        inner = None
        for bound in cap['bounds']:
            uses = bound['uses']
            if len(uses) != 1:
                raise ModelError(
                    'UNSUPPORTED_EXACT_OPERATION',
                    f'{context}: cap face #{cap["id"]} boundary has {len(uses)} '
                    f'edges; only a single full-circle edge per cap bound is '
                    f'supported.',
                    entity=f'#{cap["id"]}')
            use = uses[0]
            edge = use['edge_record']
            if edge['kind'] != 'circle':
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: cap face #{cap["id"]} boundary edge #{edge["id"]} '
                    f'is not circular.',
                    entity=f'#{edge["id"]}')
            curve = edge['curve']
            if center is None:
                center = curve['center']
            elif center != curve['center']:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: cap face #{cap["id"]} circular bounds are not concentric.',
                    entity=f'#{cap["id"]}')
            if dot(plane_axis, sub(curve['center'], surface['location'])) != 0:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: circular edge #{edge["id"]} center is off the cap plane.',
                    entity=f'#{edge["id"]}')
            if any(cross(curve['normal'], plane_axis)):
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: circular edge #{edge["id"]} plane is not parallel '
                    f'to its cap plane.',
                    entity=f'#{edge["id"]}')
            relative = 1 if dot(curve['normal'], plane_axis) > 0 else -1
            traversal = (1 if edge['same_sense'] else -1) \
                * (1 if use['orientation'] else -1) * relative
            required = (1 if bound['outer'] else -1) \
                * (1 if bound['orientation'] else -1)
            if traversal != required:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: cap face #{cap["id"]} boundary orientation is '
                    f'inconsistent with the cap normal.',
                    entity=f'#{cap["id"]}')
            if bound['outer']:
                if outer is not None:
                    raise ModelError(
                        'INVALID_TOPOLOGY',
                        f'{context}: cap face #{cap["id"]} repeats its outer bound.',
                        entity=f'#{cap["id"]}')
                outer = curve['radius']
            else:
                if inner is not None:
                    raise ModelError(
                        'INVALID_TOPOLOGY',
                        f'{context}: cap face #{cap["id"]} repeats its inner bound.',
                        entity=f'#{cap["id"]}')
                inner = curve['radius']
        if outer is None:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: cap face #{cap["id"]} has no outer circular bound.',
                entity=f'#{cap["id"]}')
        if inner is not None and inner >= outer:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: cap face #{cap["id"]} inner radius is not below its '
                f'outer radius.',
                entity=f'#{cap["id"]}')
        if any(cross(sub(center, base_point), axis)):
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: cap face #{cap["id"]} center is off the side axis.',
                entity=f'#{cap["id"]}')
        data.append({
            'face': cap,
            'center': center,
            'normal_sign': normal_sign,
            'outer': outer,
            'inner': inner,
            't': dot(sub(center, base_point), axis),
        })
    return data


def _check_side_circles(item, start, end, radius_start, radius_end, context):
    count = 0
    for circle in item['circles']:
        if circle['center'] == start:
            expected = radius_start
        elif circle['center'] == end:
            expected = radius_end
        else:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: side face #{item["face"]["id"]} circular edge '
                f'#{circle["edge"]} is not centered on an end point of the axial solid.',
                entity=f'#{circle["edge"]}')
        if circle['radius'] != expected:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: circular edge #{circle["edge"]} radius disagrees with '
                f'the cap radius at that end.',
                entity=f'#{circle["edge"]}')
        count += 1
    if count != 2:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: side face #{item["face"]["id"]} must carry exactly two '
            f'circular bounds; found {count}.',
            entity=f'#{item["face"]["id"]}')


def _check_cone_profile(item, start, end, radius_start, radius_end, height,
                        axis, context):
    """Validate the exact linear radius profile of a conical side face."""
    location = item['surface']['location']
    t_location = dot(sub(location, start), axis)
    expected = radius_start + (radius_end - radius_start) * t_location / height
    if item['radius'] != expected:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: conical face #{item["face"]["id"]} placement radius '
            f'{_number_text(item["radius"])} disagrees with the exact cap radii '
            f'and axis distance (expected {_number_text(expected)}).',
            entity=f'#{item["face"]["id"]}')
    rise = radius_end - radius_start
    semi_angle = item['semi_angle']
    expected_sign = item['axis_sign'] * (1 if semi_angle > 0 else -1)
    if (1 if rise > 0 else -1) != expected_sign:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: conical face #{item["face"]["id"]} semi angle sign is '
            f'inconsistent with the taper direction.',
            entity=f'#{item["face"]["id"]}')


def _axial_references(side_data):
    references = []
    for item in side_data:
        for circle in item['circles']:
            references.append(circle['reference'])
    return references


def _frame_for_axis(axis, references, context):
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
    frame = framespec({'origin': (Q(0), Q(0), Q(0)), 'normal': axis}, {})
    return frame['xAxis'], frame['yAxis']


def _check_axial_primitive(primitive, context):
    axis = primitive['axis']
    start = primitive['start']
    end = primitive['end']
    height = primitive['height']
    radius = primitive['radius']
    end_radius = primitive['endRadius']
    inner_radius = primitive['innerRadius']
    if dot(axis, axis) != 1:
        raise ModelError('INVALID_TOPOLOGY',
                         f'{context}: rebuilt axial axis is not an exact unit vector.')
    if dot(primitive['xAxis'], primitive['xAxis']) != 1 \
            or dot(primitive['yAxis'], primitive['yAxis']) != 1 \
            or dot(primitive['xAxis'], axis) != 0 \
            or dot(primitive['yAxis'], axis) != 0 \
            or dot(primitive['xAxis'], primitive['yAxis']) != 0:
        raise ModelError('INVALID_TOPOLOGY',
                         f'{context}: rebuilt axial frame is not exact orthonormal.')
    if height <= 0 or end != add(start, mul(axis, height)):
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: rebuilt axial endpoints are inconsistent with its axis '
            f'and height.')
    if min(radius, end_radius, inner_radius) < 0 or max(radius, end_radius) == 0:
        raise ModelError('INVALID_TOPOLOGY',
                         f'{context}: rebuilt axial radii are invalid.')
    if inner_radius and inner_radius >= min(radius, end_radius):
        raise ModelError('INVALID_TOPOLOGY',
                         f'{context}: rebuilt inner radius is not smaller than the '
                         f'outer radii.')
    if primitive['type'] == 'cylinder' and radius != end_radius:
        raise ModelError('INVALID_TOPOLOGY',
                         f'{context}: rebuilt cylinder has unequal cap radii.')
    if primitive['type'] == 'cone' and radius != 0 and end_radius != 0:
        raise ModelError('INVALID_TOPOLOGY',
                         f'{context}: rebuilt cone must have exactly one apex.')
    if primitive['type'] != 'cylinder' and inner_radius:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            f'{context}: a hollow frustum/cone has no exact native primitive.',
            suggestion='Import the solid frustum without the inner void.')


def _axial_two_caps(cap_data, side_data, axis, context):
    ordered = sorted(cap_data, key=lambda item: item['t'])
    first, second = ordered
    if first['t'] == second['t']:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: both circular cap planes lie at the same axis position.',
            entity=f'#{first["face"]["id"]}')
    if first['normal_sign'] != -1 or second['normal_sign'] != 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: cap face normals do not point out of the axial solid; '
            f'the shell orientation is inconsistent.',
            entity=f'#{first["face"]["id"]}')
    start = first['center']
    end = second['center']
    height = second['t'] - first['t']
    radius_start = first['outer']
    radius_end = second['outer']
    if radius_start <= 0 or radius_end <= 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: an axial cap radius must be positive.',
            entity=f'#{first["face"]["id"]}')
    if (first['inner'] is None) != (second['inner'] is None):
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: the two caps disagree about the presence of a hole.',
            entity=f'#{first["face"]["id"]}')
    kind = 'cylinder' if radius_start == radius_end else 'frustum'
    if len(side_data) == 2:
        if kind != 'cylinder':
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                f'{context}: a concentric hollow frustum has no exact native '
                f'primitive; only a hollow cylinder is representable.',
                entity=f'#{side_data[0]["face"]["id"]}',
                suggestion='Import the solid frustum without the inner void.')
        first_side, second_side = side_data
        if first_side['radius'] > second_side['radius']:
            outer_side, inner_side = first_side, second_side
        elif first_side['radius'] < second_side['radius']:
            outer_side, inner_side = second_side, first_side
        else:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: two analytic side faces share the same radius.',
                entity=f'#{first_side["face"]["id"]}')
        for item in side_data:
            if item['type'] != 'cylinder':
                raise ModelError(
                    'UNSUPPORTED_EXACT_OPERATION',
                    f'{context}: hollow conical side faces have no exact native '
                    f'primitive.',
                    entity=f'#{item["face"]["id"]}')
        if first['inner'] is None:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: hollow side faces require inner cap bounds.',
                entity=f'#{first["face"]["id"]}')
        if first['inner'] != second['inner']:
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                f'{context}: a tapered inner void is not a native hollow cylinder.',
                entity=f'#{first["face"]["id"]}')
        inner_radius = first['inner']
        if inner_radius <= 0 or inner_radius >= radius_start:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: the inner radius must be positive and smaller than '
                f'the outer radius.',
                entity=f'#{first["face"]["id"]}')
        if inner_side['radius'] != inner_radius:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: inner side surface radius disagrees with the cap hole.',
                entity=f'#{inner_side["face"]["id"]}')
        if outer_side['radius'] != radius_start:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: outer side surface radius disagrees with the cap radius.',
                entity=f'#{outer_side["face"]["id"]}')
        _check_side_circles(outer_side, start, end, radius_start, radius_end, context)
        _check_side_circles(inner_side, start, end, inner_radius, inner_radius, context)
    else:
        if first['inner'] is not None:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: a cap hole requires an inner side face.',
                entity=f'#{first["face"]["id"]}')
        inner_radius = Q(0)
        item = side_data[0]
        _check_side_circles(item, start, end, radius_start, radius_end, context)
        if kind == 'cylinder':
            if item['type'] != 'cylinder':
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: a conical side surface cannot bound equal cap radii.',
                    entity=f'#{item["face"]["id"]}')
            if item['radius'] != radius_start:
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: cylindrical surface radius disagrees with the caps.',
                    entity=f'#{item["face"]["id"]}')
        else:
            if item['type'] != 'cone':
                raise ModelError(
                    'INVALID_TOPOLOGY',
                    f'{context}: unequal cap radii require a conical side surface.',
                    entity=f'#{item["face"]["id"]}')
            _check_cone_profile(item, start, end, radius_start, radius_end,
                                height, axis, context)
    x_axis, y_axis = _frame_for_axis(axis, _axial_references(side_data), context)
    primitive = {'type': kind, 'start': start, 'end': end, 'axis': axis,
                 'xAxis': x_axis, 'yAxis': y_axis, 'height': height,
                 'radius': radius_start, 'endRadius': radius_end,
                 'innerRadius': inner_radius}
    _check_axial_primitive(primitive, context)
    return primitive


def _axial_one_cap(cap, side_data, axis, base_point, context):
    if len(side_data) != 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: a single circular cap cannot be bounded by two analytic '
            f'side faces.',
            entity=f'#{cap["face"]["id"]}')
    item = side_data[0]
    if item['type'] != 'cone':
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: a single circular cap with a cylindrical side surface '
            f'is not a closed cone.',
            entity=f'#{cap["face"]["id"]}')
    if cap['inner'] is not None:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: a cone cap cannot carry a hole.',
            entity=f'#{cap["face"]["id"]}')
    base_center = cap['center']
    base_radius = cap['outer']
    if len(item['circles']) != 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: a conical side face must carry exactly one circular bound.',
            entity=f'#{item["face"]["id"]}')
    circle = item['circles'][0]
    if circle['center'] != base_center or circle['radius'] != base_radius:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: the conical side circle does not match the base cap.',
            entity=f'#{circle["edge"]}')
    radius_squared = circle['radius'] * circle['radius']
    apexes = set()
    for bound in item['face']['bounds']:
        for use in bound['uses']:
            edge = use['edge_record']
            if edge['kind'] != 'line':
                continue
            for point in (edge['start'], edge['end']):
                offset = sub(point, circle['center'])
                if dot(offset, offset) != radius_squared:
                    apexes.add(point)
    if len(apexes) != 1:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: the conical side face does not expose exactly one apex '
            f'vertex; found {len(apexes)}.',
            entity=f'#{item["face"]["id"]}')
    apex = apexes.pop()
    direction = sub(base_center, apex)
    if not any(direction):
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: the cone apex coincides with the base cap center.',
            entity=f'#{item["face"]["id"]}')
    if any(cross(direction, axis)):
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: the cone apex is not on the side surface axis.',
            entity=f'#{item["face"]["id"]}')
    projection = dot(direction, axis)
    if projection == 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: the cone apex lies in the base cap plane.',
            entity=f'#{item["face"]["id"]}')
    cone_axis = axis if projection > 0 else mul(axis, Q(-1))
    height = dot(direction, cone_axis)
    if height <= 0:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: the cone height must be positive.',
            entity=f'#{item["face"]["id"]}')
    expected_sign = 1 if projection > 0 else -1
    if cap['normal_sign'] != expected_sign:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: the cone base cap normal points into the solid.',
            entity=f'#{cap["face"]["id"]}')
    location = item['surface']['location']
    t_location = dot(sub(location, apex), cone_axis)
    expected = base_radius * t_location / height
    if item['radius'] != expected:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: conical face #{item["face"]["id"]} placement radius '
            f'{_number_text(item["radius"])} disagrees with the exact apex and '
            f'base circle (expected {_number_text(expected)}).',
            entity=f'#{item["face"]["id"]}')
    semi_angle = item['semi_angle']
    expected_semi_sign = item['axis_sign'] * expected_sign
    if (1 if semi_angle > 0 else -1) != expected_semi_sign:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: conical face #{item["face"]["id"]} semi angle sign is '
            f'inconsistent with the apex direction.',
            entity=f'#{item["face"]["id"]}')
    x_axis, y_axis = _frame_for_axis(cone_axis, _axial_references(side_data), context)
    primitive = {'type': 'frustum', 'start': apex, 'end': base_center,
                 'axis': cone_axis, 'xAxis': x_axis, 'yAxis': y_axis,
                 'height': height, 'radius': Q(0), 'endRadius': base_radius,
                 'innerRadius': Q(0)}
    _check_axial_primitive(primitive, context)
    return primitive


def _axial_solid(records, context):
    caps = [record for record in records if record['kind'] == 'cap']
    sides = [record for record in records if record['kind'] == 'curved']
    if len(caps) not in (1, 2) or len(sides) not in (1, 2):
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            f'{context}: exact axial reconstruction requires one or two circular '
            f'planar caps and one or two analytic side faces; found '
            f'{len(caps)} cap(s) and {len(sides)} side face(s).',
            entity=f'#{records[0]["id"]}',
            suggestion='Import a solid cylinder, frustum or cone (optionally a '
                       'hollow cylinder) with planar circular caps.')
    axis, base_point, side_data = _axial_sides(sides, context)
    cap_data = _axial_caps(caps, axis, base_point, context)
    if len(cap_data) == 2:
        return _axial_two_caps(cap_data, side_data, axis, context)
    return _axial_one_cap(cap_data[0], side_data, axis, base_point, context)


# ---------------------------------------------------------------------------
# shell / solid / representation rebuild
# ---------------------------------------------------------------------------

def _rebuild_component(records, context):
    kinds = set(record['kind'] for record in records)
    if kinds == {'polygon'}:
        return _planar_primitives(records, context)
    if kinds <= {'cap', 'curved'}:
        return [_axial_solid(records, context)]
    raise ModelError(
        'UNSUPPORTED_EXACT_OPERATION',
        f'{context}: this shell component mixes planar polygon faces with '
        f'analytic cap/side faces; a general exact B-rep cannot be rebuilt as a '
        f'native primitive.',
        entity=f'#{records[0]["id"]}',
        faceKinds=sorted(kinds),
        suggestion='Import a solid whose closed shell is purely planar or purely '
                   'a cylinder/frustum/cone with planar caps.')


def _rebuild_shell(document, shell_id, context):
    args = _require_part(document, shell_id, 'CLOSED_SHELL', context)
    face_refs = _list_argument(args, 1, shell_id, 'cfs_faces')
    if not face_refs:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: the CLOSED_SHELL has no faces.',
            entity=f'#{shell_id}')
    if len(face_refs) > MAX_FACES_PER_SHELL:
        raise ModelError(
            'MODEL_LIMIT',
            f'{context}: the closed shell has {len(face_refs)} faces; the '
            f'importer accepts at most {MAX_FACES_PER_SHELL}.',
            entity=f'#{shell_id}', limit=MAX_FACES_PER_SHELL)
    edge_cache = {}
    records = []
    for position, face_ref in enumerate(face_refs):
        if not isinstance(face_ref, _Ref):
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'{context}: face {position + 1} of the CLOSED_SHELL is not an '
                f'entity reference.',
                entity=f'#{shell_id}')
        record = _face_record(
            document, face_ref.id, f'{context} face {position + 1}', edge_cache)
        records.append(_classify_face(record, context))
    usage = _edge_usage(records, context)
    _check_vertex_fans(records, usage, context)
    primitives = []
    for component in _shell_components(len(records), usage):
        primitives.extend(_rebuild_component(
            [records[index] for index in component], context))
    return primitives


def _rebuild_solid(document, solid_id, context):
    entity = _entity(document, solid_id, context)
    names = set(_names(entity))
    if 'MANIFOLD_SOLID_BREP' in names or 'FACETED_BREP' in names:
        args = _require_part(document, solid_id, _SOLID_NAMES, context)
        shell_id = _reference_argument(args, 1, solid_id, 'outer')
        shell_entity = _entity(document, shell_id, context)
        shell_names = set(_names(shell_entity))
        if 'CLOSED_SHELL' in shell_names:
            return _rebuild_shell(document, shell_id,
                                  f'{context} shell #{shell_id}')
        if 'OPEN_SHELL' in shell_names:
            raise ModelError(
                'UNSUPPORTED_EXACT_OPERATION',
                f'{context}: solid #{solid_id} references the open shell '
                f'#{shell_id}; exact solid import requires a closed shell.',
                entity=f'#{shell_id}', entityType=_type_label(shell_entity))
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'{context}: solid #{solid_id} references {_type_label(shell_entity)} '
            f'#{shell_id}; expected CLOSED_SHELL.',
            entity=f'#{shell_id}')
    if 'BREP_WITH_VOIDS' in names:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            f'{context}: #{solid_id} is a BREP_WITH_VOIDS; native shapes cannot '
            f'carry internal voids.',
            entity=f'#{solid_id}', entityType='BREP_WITH_VOIDS',
            suggestion='Remove the voids or import the outer shell as a separate '
                       'solid.')
    raise ModelError(
        'INVALID_TOPOLOGY',
        f'{context}: #{solid_id} is {_type_label(entity)}; expected '
        f'MANIFOLD_SOLID_BREP or FACETED_BREP.',
        entity=f'#{solid_id}')


def _select_solids(document):
    """Locate the solid B-reps of the exchange structure."""
    representations = []
    for identifier in document.order:
        entity = document.entities[identifier]
        names = set(_names(entity))
        if names & set(_REPRESENTATION_NAMES):
            representations.append(identifier)
    solids = []
    seen = set()
    if representations:
        for identifier in representations:
            args = _require_part(document, identifier, _REPRESENTATION_NAMES,
                                 f'representation #{identifier}')
            items = _list_argument(args, 1, identifier, 'items')
            for position, item in enumerate(items):
                if not isinstance(item, _Ref):
                    raise ModelError(
                        'INVALID_TOPOLOGY',
                        f'Representation #{identifier} item {position + 1} is not '
                        f'an entity reference.',
                        entity=f'#{identifier}')
                item_entity = _entity(document, item.id,
                                      f'representation #{identifier}')
                item_names = set(_names(item_entity))
                if item_names & set(_SOLID_NAMES):
                    if item.id not in seen:
                        seen.add(item.id)
                        solids.append(item.id)
                elif item_names & set(_IGNORED_ITEM_NAMES):
                    continue
                elif 'BREP_WITH_VOIDS' in item_names:
                    raise ModelError(
                        'UNSUPPORTED_EXACT_OPERATION',
                        f'Representation #{identifier} references the '
                        f'BREP_WITH_VOIDS solid #{item.id}; native shapes cannot '
                        f'carry internal voids.',
                        entity=f'#{item.id}', entityType='BREP_WITH_VOIDS')
                else:
                    raise ModelError(
                        'UNSUPPORTED_EXACT_OPERATION',
                        f'Representation #{identifier} references '
                        f'{_type_label(item_entity)} #{item.id}, which is outside '
                        f'the exact solid B-rep subset.',
                        entity=f'#{item.id}',
                        entityType=_type_label(item_entity))
    if not solids:
        for identifier in document.order:
            entity = document.entities[identifier]
            if set(_names(entity)) & set(_SOLID_NAMES):
                if identifier not in seen:
                    seen.add(identifier)
                    solids.append(identifier)
    if not solids:
        for identifier in document.order:
            entity = document.entities[identifier]
            names = set(_names(entity))
            if names & set(_SURFACE_REPRESENTATION_NAMES):
                raise ModelError(
                    'UNSUPPORTED_EXACT_OPERATION',
                    f'The STEP file contains the surface representation '
                    f'#{identifier}; open or surface shells have no exact solid '
                    f'volume import.',
                    entity=f'#{identifier}',
                    entityType=_type_label(entity))
            if 'OPEN_SHELL' in names or 'SHELL_BASED_SURFACE_MODEL' in names:
                raise ModelError(
                    'UNSUPPORTED_EXACT_OPERATION',
                    f'The STEP file contains the open surface shell #{identifier}; '
                    f'exact solid import requires closed shells.',
                    entity=f'#{identifier}',
                    entityType=_type_label(entity))
        raise ModelError(
            'INVALID_TOPOLOGY',
            'The STEP file contains no MANIFOLD_SOLID_BREP or FACETED_BREP solid '
            'B-rep.')
    if len(solids) > MAX_SHELLS:
        raise ModelError(
            'MODEL_LIMIT',
            f'The STEP file contains {len(solids)} solids; the importer accepts '
            f'at most {MAX_SHELLS}.',
            solids=len(solids), limit=MAX_SHELLS)
    return solids, representations


def _shape_name(document, representations, solids):
    candidates = []
    for identifier in list(representations) + list(solids):
        args = document.entities[identifier].args
        if args:
            name = args[0]
            if isinstance(name, str) and name.strip():
                candidates.append(name.strip())
    for identifier in document.order:
        entity = document.entities[identifier]
        if entity.name != 'PRODUCT' or not entity.args:
            continue
        for index in (1, 0):
            if index < len(entity.args):
                name = entity.args[index]
                if isinstance(name, str) and name.strip():
                    candidates.append(name.strip())
                    break
    for name, args in document.header:
        if name == 'FILE_NAME' and args and isinstance(args[0], str) \
                and args[0].strip():
            candidates.append(args[0].strip())
            break
    return candidates[0] if candidates else None


def _validate_reconstructed(shape, document):
    """Last gate: the returned shape must be rebuildable by the native kernel."""
    try:
        import native_topology
    except ImportError:
        return
    try:
        native_topology.describe(shape, 'step-import')
    except ModelError as error:
        error.details.setdefault('stage', 'native shape validation')
        error.details.setdefault('entityCount', len(document.entities))
        raise
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'The rebuilt shape failed native exact validation: {error}',
            stage='native shape validation',
            entityCount=len(document.entities)) from error


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def read_text(text):
    """Parse ISO 10303-21 text into an exact native body description.

    ``text`` is a ``str`` (or UTF-8 ``bytes``) containing one Part 21 exchange
    structure.  The result is
    ``{'shape': {'primitives': [...]}, 'name': str | None, 'units': 'mm',
    'family': 'planar' | 'axial', 'entityCount': int}``.

    All coordinates and radii are exact :class:`fractions.Fraction` values in
    millimetres and ``shape`` can be handed to ``native_topology``/``geometry``
    unchanged.  Raises ``sketch.ModelError`` for syntax errors, unsupported
    entities, inconsistent topology, ambiguous units or exceeded budgets.
    """
    if isinstance(text, bytes):
        try:
            text = text.decode('utf-8-sig')
        except UnicodeDecodeError as error:
            raise ModelError(
                'INVALID_TOPOLOGY',
                f'The STEP bytes are not valid UTF-8/ASCII text: {error}.') from error
    if not isinstance(text, str):
        raise ModelError(
            'INVALID_ARGUMENT',
            'STEP import expects ISO 10303-21 text (str or UTF-8 bytes).')
    if text[:1] == '\ufeff':
        text = text[1:]
    if len(text) > MAX_FILE_BYTES:
        raise ModelError(
            'MODEL_LIMIT',
            f'The STEP text has {len(text)} characters; the importer accepts at '
            f'most {MAX_FILE_BYTES}.',
            characters=len(text), limit=MAX_FILE_BYTES)
    document = _parse_document(text)
    document.scale = _length_scale(document)
    _check_references(document)
    solids, representations = _select_solids(document)
    primitives = []
    for solid in solids:
        primitives.extend(_rebuild_solid(document, solid, f'solid #{solid}'))
    if len(primitives) > MAX_PLANAR_CELLS:
        raise ModelError(
            'MODEL_LIMIT',
            f'The rebuilt body needs {len(primitives)} planar primitives; the '
            f'importer accepts at most {MAX_PLANAR_CELLS}.',
            primitives=len(primitives), limit=MAX_PLANAR_CELLS)
    families = set(primitive['type'] for primitive in primitives)
    planar = families <= {'box', 'polyhedron', 'prism'}
    axial = families <= {'cylinder', 'frustum', 'cone'}
    if planar:
        family = 'planar'
    elif axial and len(primitives) == 1:
        family = 'axial'
    elif axial:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            f'The STEP file contains {len(primitives)} analytic solids; a native '
            f'body carries one cylinder/frustum/cone primitive.',
            primitives=len(primitives))
    else:
        raise ModelError(
            'UNSUPPORTED_EXACT_OPERATION',
            'The STEP file mixes planar and analytic solids; a native body '
            'cannot combine them exactly.',
            primitiveTypes=sorted(families))
    shape = {'primitives': primitives}
    _validate_reconstructed(shape, document)
    return {
        'shape': shape,
        'name': _shape_name(document, representations, solids),
        'units': 'mm',
        'family': family,
        'entityCount': len(document.entities),
    }


def read(path):
    """Read one STEP file and return the exact native body description.

    ``path`` is a filesystem path to a UTF-8/ASCII ISO 10303-21 file of at most
    2 MiB.  See :func:`read_text` for the result structure and failure modes.
    """
    if not isinstance(path, (str, bytes, os.PathLike)):
        raise ModelError(
            'INVALID_ARGUMENT',
            'STEP import expects a filesystem path (str or path-like object).')
    try:
        size = os.path.getsize(path)
    except OSError as error:
        raise ModelError(
            'INVALID_ARGUMENT',
            f'Cannot read the STEP file {path!r}: {error}.') from error
    if size > MAX_FILE_BYTES:
        raise ModelError(
            'MODEL_LIMIT',
            f'The STEP file is {size} bytes; the importer accepts at most '
            f'{MAX_FILE_BYTES} bytes.',
            bytes=size, limit=MAX_FILE_BYTES)
    try:
        with open(path, 'rb') as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
    except OSError as error:
        raise ModelError(
            'INVALID_ARGUMENT',
            f'Cannot read the STEP file {path!r}: {error}.') from error
    if len(raw) > MAX_FILE_BYTES:
        raise ModelError(
            'MODEL_LIMIT',
            f'The STEP file is larger than the {MAX_FILE_BYTES} byte budget.',
            limit=MAX_FILE_BYTES)
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError as error:
        raise ModelError(
            'INVALID_TOPOLOGY',
            f'The STEP file {path!r} is not valid UTF-8/ASCII text: {error}.') from error
    return read_text(text)


_SUPPORTED_ENTITY_TABLE = {
    'CARTESIAN_POINT': 'exact point coordinates (scaled to mm)',
    'DIRECTION': 'exact direction ratios',
    'VECTOR': 'direction plus magnitude',
    'AXIS2_PLACEMENT_3D': 'placement frame (literal or default axes)',
    'VERTEX_POINT': 'topological vertex',
    'LINE': 'straight edge curve',
    'CIRCLE': 'full circular edge curve with one seam vertex',
    'PLANE': 'planar face surface / axial cap',
    'CYLINDRICAL_SURFACE': 'cylinder side surface',
    'CONICAL_SURFACE': 'frustum / cone side surface',
    'EDGE_CURVE': 'edge geometry binding',
    'ORIENTED_EDGE': 'directed edge use',
    'EDGE_LOOP': 'closed face boundary loop',
    'FACE_OUTER_BOUND': 'outer face boundary',
    'FACE_BOUND': 'inner cap boundary (hollow cylinder cap)',
    'ADVANCED_FACE': 'face with an analytic surface',
    'CLOSED_SHELL': 'closed manifold shell',
    'MANIFOLD_SOLID_BREP': 'solid bounded by one closed shell',
    'FACETED_BREP': 'solid bounded by one faceted closed shell',
    'ADVANCED_BREP_SHAPE_REPRESENTATION': 'shape representation of solids',
    'FACETED_BREP_SHAPE_REPRESENTATION': 'representation of faceted solids',
    'SHAPE_REPRESENTATION': 'generic shape representation of solids',
}

_IGNORED_ENTITY_TABLE = {
    'APPLICATION_CONTEXT': 'product context only',
    'APPLICATION_PROTOCOL_DEFINITION': 'product context only',
    'PRODUCT': 'supplies the body name',
    'PRODUCT_CONTEXT': 'product context only',
    'PRODUCT_DEFINITION': 'product context only',
    'PRODUCT_DEFINITION_CONTEXT': 'product context only',
    'PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE': 'product context only',
    'PRODUCT_DEFINITION_SHAPE': 'product context only',
    'SHAPE_DEFINITION_REPRESENTATION': 'links product and representation',
    'LENGTH_UNIT': 'supplies the exact millimetre scale',
    'NAMED_UNIT': 'unit context only',
    'SI_UNIT': 'supplies the exact SI prefix scale',
    'CONVERSION_BASED_UNIT': 'supplies an exact rational scale factor',
    'PLANE_ANGLE_UNIT': 'unit context only',
    'SOLID_ANGLE_UNIT': 'unit context only',
    'DIMENSIONAL_EXPONENTS': 'unit context only',
    'GEOMETRIC_REPRESENTATION_CONTEXT': 'unit context only',
    'GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT': 'ignored (no tolerance is used)',
    'GLOBAL_UNIT_ASSIGNED_CONTEXT': 'supplies the length unit',
    'REPRESENTATION_CONTEXT': 'context only',
    'UNCERTAINTY_MEASURE_WITH_UNIT': 'ignored (no tolerance is used)',
    'LENGTH_MEASURE_WITH_UNIT': 'unit conversion factor only',
    'MEASURE_WITH_UNIT': 'unit conversion factor only',
}

_UNSUPPORTED_ENTITY_TABLE = {
    'SPHERICAL_SURFACE': 'exact sphere import is not a native solid primitive',
    'TOROIDAL_SURFACE': 'exact torus import is not a native solid primitive',
    'SURFACE_OF_REVOLUTION': 'general revolved surface is outside the subset',
    'SURFACE_OF_LINEAR_EXTRUSION': 'general extruded surface is outside the subset',
    'B_SPLINE_SURFACE': 'spline surfaces cannot be rebuilt exactly',
    'B_SPLINE_SURFACE_WITH_KNOTS': 'spline surfaces cannot be rebuilt exactly',
    'RATIONAL_B_SPLINE_SURFACE': 'spline surfaces cannot be rebuilt exactly',
    'BEZIER_SURFACE': 'spline surfaces cannot be rebuilt exactly',
    'B_SPLINE_CURVE': 'spline edges cannot be rebuilt exactly',
    'B_SPLINE_CURVE_WITH_KNOTS': 'spline edges cannot be rebuilt exactly',
    'RATIONAL_B_SPLINE_CURVE': 'spline edges cannot be rebuilt exactly',
    'ELLIPSE': 'elliptical arcs are outside the exact full-circle subset',
    'POLYLINE': 'polylines are not exact edge geometry',
    'SURFACE_CURVE': 'curves on surfaces are outside the exact subset',
    'SEAM_CURVE': 'curves on surfaces are outside the exact subset',
    'TRIMMED_CURVE': 'trimmed curves are outside the exact subset',
    'PCURVE': 'parametric curves are outside the exact subset',
    'BREP_WITH_VOIDS': 'native shapes cannot carry internal voids',
    'OPEN_SHELL': 'open shells have no enclosed solid volume',
    'SHELL_BASED_SURFACE_MODEL': 'surface models have no enclosed solid volume',
    'MANIFOLD_SURFACE_SHAPE_REPRESENTATION': 'surface representations are not solids',
    'MAPPED_ITEM': 'mapped/transformed items are not resolved',
}


def supported_entities():
    """Static dictionary of accepted, ignored and rejected STEP entity types."""
    return {
        'supported': dict(sorted(_SUPPORTED_ENTITY_TABLE.items())),
        'ignored': dict(sorted(_IGNORED_ENTITY_TABLE.items())),
        'unsupported': dict(sorted(_UNSUPPORTED_ENTITY_TABLE.items())),
        'reconstruction': {
            'planar': 'box, polyhedron, or prism primitive (exact convex/prismatic '
                      'decomposition; general concave planar B-rep is unsupported)',
            'axial': 'cylinder, hollow cylinder, frustum or cone primitive from '
                     'circular caps plus cylindrical/conical side faces',
        },
        'notes': [
            'Only closed, consistently oriented shells with exactly two opposite '
            'edge uses per EDGE_CURVE are accepted.',
            'Planar faces must be single-loop straight polygons; planar holes are '
            'unsupported (hollow cylinder cap holes are supported).',
            'Circular edges must be full circles with one seam vertex; arcs are '
            'unsupported.',
            'Every numeric literal is parsed as an exact Fraction and converted '
            'exactly to millimetres; no geometry is rounded.',
        ],
    }


def describe_support():
    """Static description of the STEP import scope (no geometry is evaluated)."""
    return {
        'api': {
            'read': "read(path) -> {'shape', 'name', 'units', 'family', 'entityCount'}",
            'read_text': "read_text(text) -> same mapping for memory text",
            'supported_entities': 'supported_entities() -> dict',
            'describe_support': 'describe_support() -> dict',
        },
        'units': {
            'output': 'mm',
            'accepted': 'SI_UNIT length prefixes and CONVERSION_BASED_UNIT length '
                        'measures; converted with exact rational factors',
            'rejected': 'missing, unknown or ambiguous length units; nonpositive '
                        'factors',
            'defaults': 'none: a file without a declared length unit is rejected',
        },
        'families': {
            'planar': 'box / polyhedron / prism (single or multiple exact cells)',
            'axial': 'cylinder / hollow cylinder / frustum / cone',
            'mixed': 'not representable as one native body',
        },
        'entitySubset': supported_entities(),
        'exactness': {
            'numbers': 'every REAL/INTEGER literal becomes an exact Fraction; no '
                       'float is created and nothing is rounded',
            'directions': 'unit directions are used as given; non-unit directions '
                          'are normalized only when the squared length is a '
                          'rational square',
            'coneSemiAngle': 'the transcendental CONICAL_SURFACE semi angle is not '
                             'used as geometry; the exact taper comes from the '
                             'circular edge radii and cap distance, and the angle '
                             'is only checked for a consistent sign',
            'gauge': 'xAxis/yAxis are an exact rational gauge; axial start/end are '
                     'canonical (smaller axis coordinate first, cone apex first)',
        },
        'reconstruction': supported_entities()['reconstruction'],
        'orientationRules': [
            'each EDGE_CURVE is used by exactly two ORIENTED_EDGE instances in '
            'opposite directions',
            'the periodic seam line of cylindrical/conical side faces is used '
            'twice by its own face with opposite directions (net zero)',
            'cap outer loops are counter-clockwise about the outward cap normal, '
            'holes clockwise',
        ],
        'limits': {
            'fileBytes': MAX_FILE_BYTES,
            'entityCount': MAX_ENTITIES,
            'facesPerShell': MAX_FACES_PER_SHELL,
            'loopMembers': MAX_LOOP_MEMBERS,
            'planarCells': MAX_PLANAR_CELLS,
            'parameterDepth': MAX_VALUE_DEPTH,
        },
        'errorCodes': {
            'UNSUPPORTED_EXACT_OPERATION': 'unsupported entity/geometry, arcs, '
                                           'planar holes, concave planar B-rep, '
                                           'hollow frustum/cone, units',
            'INVALID_TOPOLOGY': 'syntax errors, undefined references, open or '
                                'non-manifold shells, orientation conflicts, '
                                'inconsistent axial parameters',
            'MODEL_LIMIT': 'file/entity/nesting/cell budgets exceeded',
            'INVALID_ARGUMENT': 'bad API argument or unreadable path',
        },
        'dependencies': {
            'always': 'standard library and sketch',
            'lazily': 'polyhedron and native_topology for exact cell construction '
                      'and the final rebuildability gate',
        },
    }
