"""ISO metric thread data and profile geometry, with an explicit exactness boundary.

Supported scope
---------------
* ISO 68-1 basic 60-degree metric thread profile, ISO 724 basic dimensions and
  the ISO 261/262 coarse and selected fine pitch plans, for M1 through M64.
* ``list_threads(kind='coarse'|'fine')`` lists the tabulated nominal diameter /
  pitch combinations.
* ``thread_spec(designation)`` returns the basic dimensions.  Rational fields
  are exact :class:`fractions.Fraction` values (diameter ``d``, pitch ``P``,
  60-degree angle, lead).  Every dimension derived from the fundamental
  triangle height ``H = sqrt(3)/2 * P`` is returned as an exact symbolic value
  ``rationalPart + sqrtCoefficient*sqrt(3)``; no rounded decimal is presented
  as the standard dimension.  A display-only decimal approximation is included
  and clearly marked approximate.
* ``thread_profile_loop(...)`` returns the exact symbolic axial section of the
  basic profile (one pitch, external or internal).  It is **not executable** in
  the current exact rational kernel because the radial coordinates contain an
  irreducible ``sqrt(3)`` factor; the result carries ``kernelExecutable: False``
  and a structured ``UNSUPPORTED_EXACT_OPERATION`` payload.

Formula basis (ISO 68-1 basic profile)
--------------------------------------
With fundamental triangle height ``H = (sqrt(3)/2)P``:

* thread height (engagement height) ``H1 = (5/8)H = (5*sqrt(3)/16)P``
* external thread depth ``h3 = (17/24)H = (17*sqrt(3)/48)P``
* pitch diameter ``d2 = D2 = d - (3/4)H = d - (3*sqrt(3)/8)P``
* external minor diameter ``d3 = d - (17/12)H = d - (17*sqrt(3)/24)P``
* internal minor diameter ``D1 = d - (5/4)H = d - (5*sqrt(3)/8)P``
* root radius ``R = H/6 = (sqrt(3)/12)P``
* basic profile angle ``60 degrees`` (exact rational, not a transcendental quantity)

Source table (retrieved on RETRIEVED; the date is a fixed string so the data
set is reproducible)
--------------------------------------------------------------------------
* ISO 68-1:1998, ISO general purpose screw threads - Basic profile - Part 1:
  Metric screw threads (public-standard entry cited from the Wikipedia
  bibliography; the ISO page itself rejects automated fetch):
  http://www.iso.org/iso/catalogue_detail.htm?csnumber=3707
* ISO 724:2023, ISO general purpose metric screw threads - Basic dimensions
  (official entry; public abstract only, not the standard table):
  https://www.iso.org/standard/85104.html
  The ISO site blocks automated fetch in this environment.  Per
  ``CAD-coverage.md``, the official public summary is not a substitute for the
  standard tables.
* ISO 261:1998 general plan and ISO 262:1998 selected sizes for screws, bolts
  and nuts (entries cited from the Wikipedia bibliography):
  http://www.iso.org/iso/iso_catalogue/catalogue_tc/catalogue_detail.htm?csnumber=4165
  http://www.iso.org/iso/iso_catalogue/catalogue_tc/catalogue_detail.htm?csnumber=4167
* Wikipedia, "ISO metric screw thread" (public summary; basic-profile formulas
  and ISO 262 selected coarse/fine sizes):
  https://en.wikipedia.org/wiki/ISO_metric_screw_thread
* Valvias, "Metric Thread - DIN 13" (public summary; H1, h3, d2, D1, d3 and
  root-radius formulas plus a DIN 13 coarse table):
  https://www.valvias.com/miscellanea-metric-thread-din-13.php
* gewinde-normen.de, "ISO Metric Coarse Thread DIN 13-1" (public summary;
  nominal diameter / pitch pairs, including some non-preferred DIN sizes):
  https://www.gewinde-normen.de/en/iso-coarse-thread.html

Exactness boundary
------------------
* The standard's tabulated d2/d3/D1 numbers are *rounded* decimal values.
  This module does not copy them; it derives exact symbolic values from the
  ISO 68-1 formulas.  The public pitch tables are used only to know which
  rational (d, P) combinations are standard; ``thread_spec`` on a non-tabulated
  rational pitch computes the basic dimensions from the same formulas and flags
  ``tableMatch: false``.
* ``sqrt(3)`` is irrational.  The exact rational kernel (``Kernel/sketch.py``)
  only accepts rational coordinates and exactly representable sin/cos values,
  so it cannot create a 60-degree flank in a real sketch or solid.  Returning a
  rational approximation and calling it the standard thread would be a silent
  precision loss; this module refuses to do that.
* No solid helical thread is generated.  Real helical geometry additionally
  requires the lead angle / rotation coupling (transcendental), a swept flank
  surface and a B-rep; none of that exists in the current exact kernel.
* Tolerance classes (ISO 965-1, 6g/6H etc.), thread runout, undercut, coating
  allowance, left-hand and multi-start threads are outside this module.

Not delivered
-------------
* Insertable helical external/internal thread solids, thread callouts / GD&T,
  thread engagement analysis, ISO 965 tolerance-limit tables.
* Any float-based tessellation or "good enough" rational approximation of the
  60-degree flank presented as exact.

Integration hint
----------------
Expose ``list_threads`` and ``thread_spec`` behind a read-only MCP tool.
``thread_profile_loop`` can be exposed as a data query, but a future ``thread``
write tool must first add algebraic-coordinate support (rational + k*sqrt(3))
to the sketch/solid pipeline; until then it must return the structured
``UNSUPPORTED_EXACT_OPERATION`` payload instead of feeding the symbolic loop to
``extrude``/``revolve``.
"""
import re
from math import isqrt

from sketch import Q, ModelError, json_exact

RETRIEVED = '2026-12-10'
SQRT3_RADICAND = 3
BASIC_PROFILE_ANGLE_DEG = Q(60)
DISPLAY_DIGITS = 9
_SQRT3_DIGITS = 12

_SOURCES = [
    {
        'standard': 'ISO 68-1:1998',
        'title': 'ISO general purpose screw threads - Basic profile - Part 1: Metric screw threads',
        'url': 'http://www.iso.org/iso/catalogue_detail.htm?csnumber=3707',
        'retrieved': RETRIEVED,
        'access': 'bibliographic URL cited from the public Wikipedia bibliography; ISO pages reject automated fetch',
    },
    {
        'standard': 'ISO 724:2023',
        'title': 'ISO general purpose metric screw threads - Basic dimensions',
        'url': 'https://www.iso.org/standard/85104.html',
        'retrieved': RETRIEVED,
        'access': 'official entry only; public abstract is not the standard table and the ISO site rejects automated fetch',
    },
    {
        'standard': 'ISO 261:1998 / ISO 262:1998',
        'title': 'General plan and selected sizes for screws, bolts and nuts',
        'url': 'http://www.iso.org/iso/iso_catalogue/catalogue_tc/catalogue_detail.htm?csnumber=4165',
        'retrieved': RETRIEVED,
        'access': 'bibliographic URLs cited from the public Wikipedia bibliography',
    },
    {
        'standard': 'public summary (Wikipedia)',
        'title': 'ISO metric screw thread (basic-profile formulas and ISO 262 selected coarse/fine sizes)',
        'url': 'https://en.wikipedia.org/wiki/ISO_metric_screw_thread',
        'retrieved': RETRIEVED,
        'access': 'fetched as a public summary, not as the standard itself',
    },
    {
        'standard': 'public summary (Valvias, DIN 13)',
        'title': 'Metric thread DIN 13: H1, h3, d2, D1, d3 and root-radius formulas',
        'url': 'https://www.valvias.com/miscellanea-metric-thread-din-13.php',
        'retrieved': RETRIEVED,
        'access': 'fetched as a public summary, not as the standard itself',
    },
    {
        'standard': 'public summary (gewinde-normen.de)',
        'title': 'ISO Metric Coarse Thread DIN 13-1 nominal diameter and pitch table',
        'url': 'https://www.gewinde-normen.de/en/iso-coarse-thread.html',
        'retrieved': RETRIEVED,
        'access': 'fetched as a public summary, not as the standard itself',
    },
]

_RISK_NOTE = (
    'Public summaries are not the paid ISO standard tables. ISO 724 tabulates rounded '
    'd2/d3/D1 values; this module instead derives exact symbolic values from the ISO 68-1 '
    'basic-profile formulas. For production or safety-critical threads, verify against the '
    'purchased ISO 724 / ISO 68-1 / ISO 261 / ISO 262 documents.'
)

# (nominal diameter, coarse pitch, preferred ISO 262 selection)
_COARSE = [
    (Q(1), Q('0.25'), True),
    (Q('1.1'), Q('0.25'), False),
    (Q('1.2'), Q('0.25'), True),
    (Q('1.4'), Q('0.3'), True),
    (Q('1.6'), Q('0.35'), True),
    (Q('1.8'), Q('0.35'), True),
    (Q(2), Q('0.4'), True),
    (Q('2.2'), Q('0.45'), False),
    (Q('2.5'), Q('0.45'), True),
    (Q(3), Q('0.5'), True),
    (Q('3.5'), Q('0.6'), True),
    (Q(4), Q('0.7'), True),
    (Q('4.5'), Q('0.75'), True),
    (Q(5), Q('0.8'), True),
    (Q('5.5'), Q('0.9'), False),
    (Q(6), Q(1), True),
    (Q(7), Q(1), True),
    (Q(8), Q('1.25'), True),
    (Q(9), Q('1.25'), False),
    (Q(10), Q('1.5'), True),
    (Q(11), Q('1.5'), False),
    (Q(12), Q('1.75'), True),
    (Q(14), Q(2), True),
    (Q(16), Q(2), True),
    (Q(18), Q('2.5'), True),
    (Q(20), Q('2.5'), True),
    (Q(22), Q('2.5'), True),
    (Q(24), Q(3), True),
    (Q(27), Q(3), True),
    (Q(30), Q('3.5'), True),
    (Q(33), Q('3.5'), True),
    (Q(36), Q(4), True),
    (Q(39), Q(4), True),
    (Q(42), Q('4.5'), True),
    (Q(45), Q('4.5'), True),
    (Q(48), Q(5), True),
    (Q(52), Q(5), True),
    (Q(56), Q('5.5'), True),
    (Q(60), Q('5.5'), True),
    (Q(64), Q(6), True),
]

# ISO 262 selected fine pitches (some diameters define one or two fine pitches)
_FINE = [
    (Q(1), Q('0.2'), True),
    (Q('1.2'), Q('0.2'), True),
    (Q('1.4'), Q('0.2'), True),
    (Q('1.6'), Q('0.2'), True),
    (Q('1.8'), Q('0.2'), True),
    (Q(2), Q('0.25'), True),
    (Q('2.5'), Q('0.35'), True),
    (Q(3), Q('0.35'), True),
    (Q('3.5'), Q('0.35'), True),
    (Q(4), Q('0.5'), True),
    (Q(5), Q('0.5'), True),
    (Q(6), Q('0.75'), True),
    (Q(7), Q('0.75'), True),
    (Q(8), Q(1), True),
    (Q(8), Q('0.75'), True),
    (Q(10), Q('1.25'), True),
    (Q(10), Q(1), True),
    (Q(12), Q('1.5'), True),
    (Q(12), Q('1.25'), True),
    (Q(14), Q('1.5'), True),
    (Q(16), Q('1.5'), True),
    (Q(18), Q(2), True),
    (Q(18), Q('1.5'), True),
    (Q(20), Q(2), True),
    (Q(20), Q('1.5'), True),
    (Q(22), Q(2), True),
    (Q(22), Q('1.5'), True),
    (Q(24), Q(2), True),
    (Q(27), Q(2), True),
    (Q(30), Q(2), True),
    (Q(33), Q(2), True),
    (Q(36), Q(3), True),
    (Q(39), Q(3), True),
    (Q(42), Q(3), True),
    (Q(45), Q(3), True),
    (Q(48), Q(3), True),
    (Q(52), Q(4), True),
    (Q(56), Q(4), True),
    (Q(60), Q(4), True),
    (Q(64), Q(4), True),
]

_TABLES = {'coarse': _COARSE, 'fine': _FINE}


# --- exact text helpers ----------------------------------------------------
def _fraction_text(value):
    q = value if isinstance(value, Q) else Q(value)
    if q.denominator == 1:
        return str(q.numerator)
    denominator, twos, fives = q.denominator, 0, 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1:
        return f'{q.numerator}/{q.denominator}'
    places = max(twos, fives)
    scaled = abs(q.numerator) * 10 ** places // q.denominator
    digits = str(scaled).rjust(places + 1, '0')
    text = digits[:-places] + '.' + digits[-places:]
    text = text.rstrip('0').rstrip('.')
    return ('-' if q.numerator < 0 else '') + text


def _q(value, path):
    if isinstance(value, Q):
        return value
    if isinstance(value, bool) or value is None:
        raise ModelError('INVALID_PARAMETER', f'{path} must be an exact number or numeric string.', path=path)
    if type(value) is int:
        return Q(value)
    if isinstance(value, str):
        text = value.strip()
        if text:
            try:
                return Q(text)
            except (ValueError, ZeroDivisionError, OverflowError):
                pass
    raise ModelError('INVALID_PARAMETER', f'{path} must be a finite decimal or rational expression.', path=path)


def _expression(rational, coefficient):
    text = ''
    if rational:
        text = _fraction_text(rational)
    if coefficient:
        body = 'sqrt(3)' if abs(coefficient) == 1 else f'{_fraction_text(abs(coefficient))}*sqrt(3)'
        if not text:
            return f'-{body}' if coefficient < 0 else body
        text += (' - ' if coefficient < 0 else ' + ') + body
    return text or '0'


def _round_text(value, digits):
    scale = 10 ** digits
    scaled = value * scale
    numerator, denominator = scaled.numerator, scaled.denominator
    sign = '-' if numerator < 0 else ''
    numerator = abs(numerator)
    rounded = (2 * numerator + denominator) // (2 * denominator)
    whole, remainder = divmod(rounded, scale)
    return f'{sign}{whole}.{str(remainder).rjust(digits, "0")}'


def _sqrt3_approximation():
    # 12-digit rational approximation of sqrt(3): used for display only.
    scale = 10 ** _SQRT3_DIGITS
    return Q(isqrt(3 * scale * scale), scale)


def _exact_sqrt3(rational, coefficient, formula):
    """value = rational + coefficient*sqrt(3), kept exact and JSON-safe."""
    value = rational + coefficient * _sqrt3_approximation()
    return {
        'kind': 'rational_plus_sqrt',
        'rationalPart': rational,
        'sqrtRadicand': SQRT3_RADICAND,
        'sqrtCoefficient': coefficient,
        'sqrtForm': {'sqrt': SQRT3_RADICAND, 'factor': coefficient},
        'exact': True,
        'expression': _expression(rational, coefficient),
        'formula': formula,
        'decimalApprox': _round_text(value, DISPLAY_DIGITS),
        'decimalApproxNote': 'display only: sqrt(3) truncated to a rational approximation; never used as geometry input',
    }


# --- designation parsing ---------------------------------------------------
_DESIGNATION = re.compile(r'M([0-9]+(?:\.[0-9]+)?)(?:X([0-9]+(?:\.[0-9]+)?))?')


def _parse_designation(designation):
    if not isinstance(designation, str) or not designation.strip():
        raise ModelError('INVALID_THREAD_DESIGNATION', 'Thread designation must be a nonempty string such as "M8" or "M8x1.25".', designation=designation)
    text = designation.strip().upper().replace('\u00d7', 'X').replace('*', 'X').replace(' ', '')
    text = text.replace('-', 'X')
    match = _DESIGNATION.fullmatch(text)
    if match is None:
        raise ModelError('INVALID_THREAD_DESIGNATION',
                         'Expected M<diameter> or M<diameter>x<pitch>, for example "M8" or "M8x1.25".',
                         designation=designation)
    diameter = _q(match.group(1), 'designation.nominalDiameter')
    pitch = _q(match.group(2), 'designation.pitch') if match.group(2) is not None else None
    return diameter, pitch


def _find_table_entry(diameter, pitch):
    for kind in ('coarse', 'fine'):
        for item in _TABLES[kind]:
            if item[0] == diameter and item[1] == pitch:
                return kind, item
    return None, None


def _designation_text(diameter, pitch, include_pitch):
    text = 'M' + _fraction_text(diameter)
    return text + 'X' + _fraction_text(pitch) if include_pitch else text


def _spec_internal(designation):
    diameter, pitch = _parse_designation(designation)
    if not (Q('0.5') <= diameter <= Q(300)):
        raise ModelError('INVALID_PARAMETER', 'Nominal diameter must be between 0.5 mm and 300 mm.', path='designation.nominalDiameter')
    if pitch is None:
        kind, entry = None, None
        for item in _COARSE:
            if item[0] == diameter:
                kind, entry = 'coarse', item
                break
        if entry is None:
            raise ModelError('INVALID_THREAD_DESIGNATION',
                             'No coarse pitch is tabulated for this nominal diameter; supply the pitch explicitly.',
                             designation=designation)
        pitch = entry[1]
        include_pitch = False
    else:
        if not (Q('0.05') <= pitch <= diameter):
            raise ModelError('INVALID_PARAMETER', 'Pitch must be positive and not larger than the nominal diameter.', path='designation.pitch')
        kind, entry = _find_table_entry(diameter, pitch)
        include_pitch = True
    table_match = entry is not None
    if kind is None:
        kind = 'formula'
    height = Q(0)
    pitch_value = pitch
    thread_height = _exact_sqrt3(height, pitch_value / 2,
                                 'H = sqrt(3)/2*P')
    engagement_height = _exact_sqrt3(height, 5 * pitch_value / 16,
                                     'H1 = 5/8*H = 5*sqrt(3)/16*P')
    external_depth = _exact_sqrt3(height, 17 * pitch_value / 48,
                                  'h3 = 17/24*H = 17*sqrt(3)/48*P')
    pitch_diameter = _exact_sqrt3(diameter, -3 * pitch_value / 8,
                                  'd2 = D2 = d - 3/4*H = d - 3*sqrt(3)/8*P')
    external_minor = _exact_sqrt3(diameter, -17 * pitch_value / 24,
                                  'd3 = d - 17/12*H = d - 17*sqrt(3)/24*P')
    internal_minor = _exact_sqrt3(diameter, -5 * pitch_value / 8,
                                  'D1 = d - 5/4*H = d - 5*sqrt(3)/8*P')
    root_radius = _exact_sqrt3(height, pitch_value / 12,
                               'R = H/6 = sqrt(3)/12*P')
    exactness = {
        'rationalFields': ['nominalDiameterMm', 'pitchMm', 'basicProfileAngleDeg', 'leadMm', 'starts'],
        'symbolicSqrt3Fields': ['threadHeightH', 'threadHeightH1', 'externalThreadDepthH3',
                                'pitchDiameterD2', 'externalMinorDiameterD3',
                                'internalMinorDiameterD1', 'rootRadiusR'],
        'fieldEncoding': 'symbolic values use {kind:"rational_plus_sqrt", rationalPart, sqrtRadicand:3, sqrtCoefficient, sqrtForm:{sqrt:3,factor}}; the real value is rationalPart + sqrtCoefficient*sqrt(3) mm (equivalently rationalPart + sqrtForm.factor*sqrt(3))',
        'floatGeometry': False,
        'tableValuesRounded': 'ISO 724 prints rounded decimals; this module derives exact symbolic values instead of copying them',
        'note': 'All dimensions are basic (no ISO 965 tolerance class applied).',
    }
    return {
        'designation': _designation_text(diameter, pitch, include_pitch),
        'kind': kind,
        'standard': {
            'basicProfile': 'ISO 68-1',
            'basicDimensions': 'ISO 724',
            'generalPlan': 'ISO 261',
            'selectedSizes': 'ISO 262',
        },
        'tableMatch': table_match,
        'preferred': entry[2] if entry is not None else None,
        'nominalDiameterMm': diameter,
        'pitchMm': pitch,
        'basicProfileAngleDeg': BASIC_PROFILE_ANGLE_DEG,
        'leadMm': pitch,
        'starts': 1,
        'threadsPerInch': None,
        'threadsPerInchNote': 'not applicable to ISO metric threads; pitch is millimetres per thread',
        'threadDirection': 'right-hand basic profile; direction is not modelled',
        'threadHeightMm': thread_height,
        'engagementHeightMm': engagement_height,
        'externalThreadDepthMm': external_depth,
        'pitchDiameterMm': pitch_diameter,
        'externalMinorDiameterMm': external_minor,
        'internalMinorDiameterMm': internal_minor,
        'rootRadiusMm': root_radius,
        'fields': {
            'externalMajorDiameterD': diameter,
            'internalMajorDiameterD': diameter,
            'threadHeightH': thread_height,
            'threadHeightH1': engagement_height,
            'externalThreadDepthH3': external_depth,
            'pitchDiameterD2': pitch_diameter,
            'externalMinorDiameterD3': external_minor,
            'internalMinorDiameterD1': internal_minor,
            'rootRadiusR': root_radius,
        },
        'exactness': exactness,
        'unsupported': _helical_unsupported(),
        'sources': [dict(source) for source in _SOURCES],
        'retrieved': RETRIEVED,
        'riskNote': _RISK_NOTE,
    }


def _helical_unsupported():
    return {
        'code': 'UNSUPPORTED_EXACT_OPERATION',
        'message': (
            'True helical thread solids are not implemented. The ISO 68-1 basic profile already '
            'needs irrational sqrt(3) coordinates for its 60-degree flanks, which the exact rational '
            'sketch/solid kernel cannot store; a helical solid additionally needs a transcendental '
            'rotation/lead coupling and a swept flank B-rep. No rational or float approximation is '
            'substituted.'
        ),
        'supportedInstead': ['exact rational d/P and exact symbolic basic dimensions',
                             'exact symbolic axial basic profile (thread_profile_loop, not kernel-executable)'],
        'requires': ['algebraic coordinate support rational + k*sqrt(3) in sketch/solid primitives',
                     'transcendental helix parameterization with certified exactness policy',
                     'helical swept surfaces / native B-rep plus thread tolerance model'],
    }


# --- public API ------------------------------------------------------------
def list_threads(kind='coarse'):
    """List tabulated metric thread sizes for ``kind`` 'coarse' or 'fine'."""
    if kind not in ('coarse', 'fine'):
        raise ModelError('INVALID_PARAMETER', 'kind must be "coarse" or "fine".', path='kind', value=kind)
    entries = []
    for diameter, pitch, preferred in _TABLES[kind]:
        entries.append({
            'designation': _designation_text(diameter, pitch, kind == 'fine'),
            'nominalDiameterMm': diameter,
            'pitchMm': pitch,
            'kind': kind,
            'preferred': preferred,
            'series': 'ISO 724 basic dimensions / ISO 261-262 plan',
        })
    return json_exact({
        'kind': kind,
        'retrieved': RETRIEVED,
        'threads': entries,
        'count': len(entries),
        'note': ('Preferred flags follow the ISO 262 selected-size table as published in the cited '
                 'public summary; non-preferred DIN entries are included for common service sizes only. '
                 'Fine series is the ISO 262 selected subset, not every pitch of ISO 261.'),
        'sources': [dict(source) for source in _SOURCES],
    })


def thread_spec(designation):
    """Return exact basic dimensions for one metric thread designation.

    ``designation`` accepts ``M8``, ``M8x1.25``, ``M8×1.25`` or ``M8-1.25``.
    The returned rational fields are Fraction instances converted by
    ``sketch.json_exact`` to JSON numbers/strings; sqrt(3) fields are symbolic.
    """
    return json_exact(_spec_internal(designation))


def _profile_segments(diameter, pitch, external):
    height = _exact_sqrt3(Q(0), pitch / 2, 'H = sqrt(3)/2*P')
    if external:
        crest = pitch / 8
        flank = 17 * pitch / 48
        root = pitch / 6
        depth = _exact_sqrt3(Q(0), 17 * pitch / 48, 'depth = 17/24*H = 17*sqrt(3)/48*P')
        labels = ['crest_flat', 'flank', 'root_flat', 'flank', 'next_crest_flat']
    else:
        crest = pitch / 8
        flank = 5 * pitch / 16
        root = pitch / 4
        depth = _exact_sqrt3(Q(0), 5 * pitch / 16, 'depth = 5/8*H = 5*sqrt(3)/16*P')
        labels = ['crest_flat_at_minor', 'flank', 'root_flat_at_major', 'flank', 'next_crest_flat_at_minor']
    zeros = _exact_sqrt3(Q(0), Q(0), '0')
    first = [
        (Q(0), zeros),
        (crest, zeros),
        (crest + flank, depth),
        (crest + flank + root, depth),
        (crest + flank + root + flank, zeros),
        (crest + flank + root + flank + crest, zeros),
    ]
    segments = []
    for index, label in enumerate(labels):
        start_axial, start_radial = first[index]
        end_axial, end_radial = first[index + 1]
        segments.append({
            'index': index,
            'kind': label,
            'start': {'axialMm': start_axial, 'radialMm': start_radial},
            'end': {'axialMm': end_axial, 'radialMm': end_radial},
        })
    return segments


def thread_profile_loop(designation, external=True, length=None):
    """Return the exact symbolic basic-profile axial section for one pitch.

    The result always contains a ``sketch`` object, but the sketch is **not**
    executable by the current exact rational kernel: its radial coordinates
    contain ``sqrt(3)``.  ``kernelExecutable`` is therefore False and the
    ``unsupported`` object uses code ``UNSUPPORTED_EXACT_OPERATION``.

    ``external=True`` returns the external-thread basic profile (crest at the
    major diameter); ``external=False`` the internal-thread basic profile
    (crest at the minor diameter).  ``length`` is optional and only recorded
    for the future centre-line / sweep extent.
    """
    if type(external) is not bool:
        raise ModelError('INVALID_PARAMETER', 'external must be boolean.', path='external')
    spec = _spec_internal(designation)
    pitch = _q(spec['pitchMm'], 'pitchMm')
    length_value = None
    pitch_count = None
    if length is not None:
        length_value = _q(length, 'length')
        if length_value <= 0:
            raise ModelError('INVALID_PARAMETER', 'length must be positive.', path='length')
        pitch_count = length_value / pitch
    segments = _profile_segments(_q(spec['nominalDiameterMm'], 'nominalDiameterMm'), pitch, external)
    profile = {
        'planeId': 'XZ',
        'entities': [],
        'coordinateEncoding': 'axial_radial_rational_plus_sqrt3',
        'closedLoop': False,
        'kernelExecutable': False,
        'profileKind': 'external' if external else 'internal',
        'pitchMm': pitch,
        'lengthMm': length_value,
        'pitchCount': pitch_count,
        'profileSegments': segments,
        'radialEncoding': 'each radialMm value is {kind:"rational_plus_sqrt", rationalPart, sqrtRadicand:3, sqrtCoefficient}; real value = rationalPart + sqrtCoefficient*sqrt(3)',
        'note': ('Axial (u) coordinates are exact rationals; radial (v) coordinates contain sqrt(3). '
                 'This is the mathematically exact basic profile, not a kernel-executable sketch.'),
    }
    result = {
        'designation': spec['designation'],
        'external': external,
        'mode': 'symbolic_exact_not_kernel_executable',
        'kernelExecutable': False,
        'sketch': profile,
        'unsupported': {
            'code': 'UNSUPPORTED_EXACT_OPERATION',
            'message': ('The exact 60-degree profile needs algebraic sqrt(3) radial coordinates, which '
                        'the current exact rational sketch primitive cannot store; true helical solids '
                        'also need transcendental geometry. The symbolic profile is returned as data '
                        'only and must not be fed to extrude/revolve.'),
            'reasonCodes': ['IRRATIONAL_ALGEBRAIC_PROFILE', 'TRUE_HELIX_REQUIRES_TRANSCENDENTAL_GEOMETRY'],
            'suggestion': ('Keep using the thread for callouts/layout data. A future kernel version may add '
                           'algebraic coordinates (rational + k*sqrt(3)) and a native helical feature; until '
                           'then do not approximate the flank and present it as exact.'),
        },
        'trueHelical': {
            'supported': False,
            'message': ('A real thread solid couples the axial profile to a helix (rotation as a function '
                        'of axial travel) and is therefore transcendental; even the axial profile itself '
                        'is already irrational. No helix, no swept flank and no thread B-rep is generated.'),
            'requires': _helical_unsupported()['requires'],
        },
        'exactness': spec['exactness'],
        'sources': [dict(source) for source in _SOURCES],
        'retrieved': RETRIEVED,
        'riskNote': _RISK_NOTE,
    }
    return json_exact(result)
