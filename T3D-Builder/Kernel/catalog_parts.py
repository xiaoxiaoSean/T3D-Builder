"""Insertable mechanical standard parts, built from exact rational kernel primitives.

Purpose
-------
This module is the *data + operation-builder* layer for a small, auditable set
of mechanical catalogue parts.  It never executes geometry: :func:`build`
returns a list of ``apply_transaction`` "add" operations whose specs use only
feature types that ``Kernel/worker.py`` already implements
(``sketch``, ``plane``, ``polygon_prism``, ``revolve``, ``boolean``).  The
caller (worker / MCP tool) submits that list as one atomic batch, so IDs stay
under caller control through ``idPrefix`` and all dimensions are exact decimal
or rational strings accepted by ``Kernel/sketch.py``'s ``number()`` parser.

Supported scope
---------------
* HIWIN MGN12C / MGN12H narrow miniature linear-guide blocks and the MGN12
  rail, expressed as *published nominal interface envelopes*: block box,
  rail box and, optionally, exact CSG cuts for the published mounting-hole
  pattern.  Ball grooves, Gothic-arch raceways, seals, wipers, end caps,
  chamfers, fillets and the real mounting-hole helix are explicitly *not*
  modelled.  Tapped M3 block holes are modelled as plain blind tap-drill
  bores, not threads.
* Parametric plain shafts, nominal diameter 6/8/10/12/16/20 mm with an h6 or
  h7 ISO 286 shaft tolerance *recorded as metadata*; geometry is the exact
  nominal cylinder with an optional 45-degree rational chamfer (a design
  option, not a vendor claim).
* Parametric idler/pulley rings with bearing bore 3/4/5/6/8 mm, exact outer
  diameter and width, and an optional rational-flank V groove.  The standard
  V-belt half-angles (17/19/20 degrees) have irrational tangents and therefore
  cannot be represented in the exact rational kernel; the options accept an
  exact groove depth and half-width instead of silently rounding an angle.
* Miniature deep-groove bearing boundary dimensions are recorded as
  ``reference_only`` entries (they inform the idler bore family); they are not
  converted into fake bearing solids.

Source table (all pages retrieved on RETRIEVED below; the date is fixed so the
data set is reproducible)
--------------------------------------------------------------------------
* HIWIN linear-guideway catalogue ``G99TE24-2410``, table 2-4-19, page 88
  (PDF page 91), as recorded in ``Kernel/catalog.py``:
  https://s3.amazonaws.com/www.motionusa.com/hiwin/2025/Linear-Guideway-Catalog-2025.pdf#page=91
  The PDF is not machine-readable through the static fetch tooling available
  for this pass (``application/pdf`` is rejected), so the MGN12 interface
  numbers below are carried over from that previously audited record and were
  *not* re-typed from the PDF in this pass.
* HIWIN MG series product page (variant naming, model size 12, C/H block
  lengths, dynamic load ratings 2.84 kN / 3.72 kN):
  https://hiwin.com/products/linear-guideways/mg-series/
* HIWIN current English linear-guideway catalogue download entry
  (version ``G99TE25``, 2026/02) - current-revision reference only, full PDF
  text extraction was not available in this static pass:
  https://www.hiwinsupport.com/download/tech_doc/gw/Linear_Guideway-(E).pdf
* ISO 286 IT6/IT7 tolerance values (``IT Grade`` table, Wikipedia, retrieved
  RETRIEVED); ISO 286-1:2010 official OBP entry:
  https://en.wikipedia.org/wiki/IT_Grade
  https://www.iso.org/obp/ui/#iso:std:iso:286:-1:ed-2:v1:en
  ISO 286-2:2010 is the table of shaft/hole limit deviations.  The ISO pages
  block automated fetching; the IT table above was fetched and is cited as the
  public summary, not as the standard itself.
* Miniature/deep-groove bearing boundary dimensions (public summary page;
  used only for the ``reference_only`` bearing entries):
  https://www.bearingworks.com/bearing-sizes/
  ISO 15 is the corresponding boundary-dimension standard.  The specific
  623/624/625/626/608 rows were not visible in the fetched portion of that
  page in this pass, so those values are marked ``reference_only`` and are not
  presented as a vendor SKU guarantee.

Exactness boundary
------------------
* All dimensions are exact rationals (millimetres).  ``build`` emits decimal
  or ``n/d`` strings; no floating-point number is ever produced here.
* Volumes that the module can state in closed form are reported as exact
  ``rational`` or ``piFactor`` values.  Box/prism parts are exact polyhedral
  solids with exact volume/centroid through the kernel; polygon-revolved parts
  are ``polygon_revolve`` solids whose closed-form volume this module reports
  from Pappus' theorem.
* Optional mounting holes create general curved CSG bodies because the exact
  kernel has no circular-cut path for a polygon prism.  Point classification
  and bounds stay exact, but closed-form mass properties are documented as
  unsupported for that family; the summary deliberately refuses to report a
  volume once holes are cut.
* No vendor-specific ball groove, fillet, seal, wiper, end-cap, tolerance
  class, preload class or part-number suffix is modelled or implied.

Not delivered here
------------------
* True vendor B-rep / STEP geometry for any HIWIN part.
* Real helical threads (see ``threads.py``), bearing internals, keyways,
  flats, retaining-ring grooves, flanges.
* Vendor part-number selection (accuracy/preload/shield/rail length variants).
* Any claim that the envelope is dimensionally sufficient for interference
  analysis; it is an interface reference, not an acceptance model.

Integration hint
----------------
The worker can expose ``list_parts``, ``describe_part`` and ``build`` behind a
read-only MCP tool (catalogue lookup) plus a write tool that feeds
``build(...)['operations']`` straight into the existing ``apply_transaction``
batch.  Do not import this module from ``geometry.py``; it is a pure data
producer that only imports ``sketch``.
"""
import copy
import re

from sketch import Q, ModelError, unsupported, json_exact

RETRIEVED = '2026-12-10'

# --- source records --------------------------------------------------------
_HIWIN_CATALOG = {
    'vendor': 'HIWIN',
    'document': 'Linear Guideway Catalog G99TE24-2410, table 2-4-19 (MGN series), page 88 (PDF page 91)',
    'url': 'https://s3.amazonaws.com/www.motionusa.com/hiwin/2025/Linear-Guideway-Catalog-2025.pdf#page=91',
    'retrieved': RETRIEVED,
    'access': 'recorded in Kernel/catalog.py; PDF text extraction was unavailable to the static fetch tooling, so values are carried over from that audited record',
}
_HIWIN_MG_PAGE = {
    'vendor': 'HIWIN',
    'document': 'MG Series miniature linear guideway product page',
    'url': 'https://hiwin.com/products/linear-guideways/mg-series/',
    'retrieved': RETRIEVED,
    'access': 'fetched as HTML; confirms MGN12C/MGN12H variant naming, model size 12 and dynamic load ratings 2.84 kN / 3.72 kN',
}
_HIWIN_CATALOG_CURRENT = {
    'vendor': 'HIWIN',
    'document': 'Linear guideway technical catalogue, English, version G99TE25, 2026/02 (download-center entry)',
    'url': 'https://www.hiwinsupport.com/download/tech_doc/gw/Linear_Guideway-(E).pdf',
    'retrieved': RETRIEVED,
    'access': 'download-center HTML fetched; the PDF itself could not be text-extracted in this static pass, so it is recorded as revision evidence only',
}
_ISO286_IT = {
    'vendor': 'ISO',
    'document': 'ISO 286-1:2010 / ISO 286-2:2010, IT6 and IT7 tolerance values per nominal-size range (public summary table "IT Grade")',
    'url': 'https://en.wikipedia.org/wiki/IT_Grade',
    'retrieved': RETRIEVED,
    'access': 'fetched; used for IT6/IT7 micrometre values only. ISO 286-2:2010 defines the h shaft limit deviations (upper deviation 0, lower deviation -IT)',
}
_ISO286_OBP = {
    'vendor': 'ISO',
    'document': 'ISO 286-1:2010 official OBP entry',
    'url': 'https://www.iso.org/obp/ui/#iso:std:iso:286:-1:ed-2:v1:en',
    'retrieved': RETRIEVED,
    'access': 'cited from the public-summary bibliography; ISO pages reject automated fetch in this environment',
}
_BEARING_TABLE = {
    'vendor': 'public bearing-size summary (Bearing Works)',
    'document': 'Metric deep-groove ball bearing boundary dimension table; ISO 15 is the corresponding boundary-dimension standard',
    'url': 'https://www.bearingworks.com/bearing-sizes/',
    'retrieved': RETRIEVED,
    'access': 'fetched; the miniature 623-626/608 rows were not visible in the fetched portion, so those values are reference_only and not a vendor guarantee',
}


def _source(*records):
    return [copy.deepcopy(record) for record in records]


# --- exact scalar helpers --------------------------------------------------
def _exact_text(value):
    """Return an exact decimal or ``n/d`` string accepted by sketch.number()."""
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


def _bounded(value, path, limit=Q(1000000)):
    if abs(value) > limit:
        raise ModelError('INVALID_PARAMETER', f'{path} is outside the supported catalogue range.', path=path)
    return value


def _number_option(options, key, default, minimum=None, maximum=None, path=None):
    path = path or f'options.{key}'
    if key not in options:
        value = default
    else:
        value = _q(options[key], path)
    _bounded(value, path)
    if minimum is not None and value < minimum:
        raise ModelError('INVALID_PARAMETER', f'{path} must be at least {_exact_text(minimum)}.', path=path)
    if maximum is not None and value > maximum:
        raise ModelError('INVALID_PARAMETER', f'{path} must be at most {_exact_text(maximum)}.', path=path)
    return value


def _int_option(options, key, default, minimum, maximum, path=None):
    path = path or f'options.{key}'
    value = options.get(key, default)
    if isinstance(value, bool) or type(value) is not int:
        raise ModelError('INVALID_PARAMETER', f'{path} must be an integer.', path=path)
    if not minimum <= value <= maximum:
        raise ModelError('INVALID_PARAMETER', f'{path} must be between {minimum} and {maximum}.', path=path)
    return value


def _bool_option(options, key, default):
    value = options.get(key, default)
    if type(value) is not bool:
        raise ModelError('INVALID_PARAMETER', f'options.{key} must be boolean.', path=f'options.{key}')
    return value


def _vector_texts(value, path, size=3):
    if not isinstance(value, (list, tuple)) or len(value) != size:
        raise ModelError('INVALID_VECTOR', f'{path} must contain {size} exact coordinates.', path=path)
    return [_exact_text(_q(item, f'{path}[{index}]')) for index, item in enumerate(value)]


def _vector_q(value, path, size=3):
    if not isinstance(value, (list, tuple)) or len(value) != size:
        raise ModelError('INVALID_VECTOR', f'{path} must contain {size} exact coordinates.', path=path)
    return tuple(_q(item, f'{path}[{index}]') for index, item in enumerate(value))


def _add(feature_id, name, kind, spec):
    return {'operation': 'add', 'args': {'id': feature_id, 'name': name, 'type': kind, 'spec': spec}}


def _pair(points):
    return list(zip(points, points[1:] + points[:1]))


def _twice_area(points):
    total = Q(0)
    for (x1, y1), (x2, y2) in _pair(points):
        total += x1 * y2 - x2 * y1
    return total


def _revolve_pi_volume(points):
    """Exact pi factor of a full-turn polygon meridian volume (Pappus)."""
    area2 = _twice_area(points)
    if area2 == 0:
        raise ModelError('INVALID_PROFILE', 'Revolved meridian has zero area.')
    moment = Q(0)
    for (x1, y1), (x2, y2) in _pair(points):
        moment += (x1 + x2) * (x1 * y2 - x2 * y1)
    # V = 2*pi*A*Cx = pi*moment/3 for a planar region revolved a full turn.
    return moment / 3


def _format_volume(points):
    return {'kind': 'piFactor', 'piFactor': _exact_text(_revolve_pi_volume(points)),
            'units': 'mm^3', 'exact': True}


def _format_prism_volume(value):
    return {'kind': 'rational', 'value': _exact_text(value), 'units': 'mm^3', 'exact': True}


# --- catalogue data --------------------------------------------------------
_RAIL_WIDTH = Q(12)
_RAIL_HEIGHT = Q(8)
_ASSEMBLY_HEIGHT = Q(13)
_BLOCK_WIDTH = Q(27)
_MOUNTING_PITCH_ACROSS = Q(20)
_MOUNTING_THREAD = 'M3'
_MOUNTING_THREAD_DEPTH = Q('3.5')
_RAIL_HOLE_PITCH = Q(25)
_RAIL_THROUGH = Q('3.5')
_RAIL_COUNTERBORE = Q(6)
_RAIL_COUNTERBORE_DEPTH = Q('4.5')

_MGN_BLOCKS = (
    ('MGN12C', Q('34.7'), Q(15)),
    ('MGN12H', Q('45.4'), Q(20)),
)

_BLOCK_EXACTNESS = {
    'mode': 'exact_interface_envelope',
    'primitive': 'polygon_prism (exact polyhedral solid)',
    'rationalPlacementAndDimensions': True,
    'volumeWhenNoHoles': 'exact rational from the block box dimensions',
    'volumeWithHoles': 'not reported: circular Boolean cuts become an exact CSG body without closed-form mass properties in the current kernel',
    'notModelled': ['Gothic-arch ball grooves/raceways', 'seals, wipers, end caps, retainers',
                    'chamfers, fillets and surface finish', 'real M3 thread helix (holes use plain tap-drill bores)',
                    'accuracy/preload/shield part-number suffixes'],
}
_RAIL_EXACTNESS = {
    'mode': 'exact_interface_envelope',
    'primitive': 'polygon_prism (exact polyhedral solid)',
    'rationalPlacementAndDimensions': True,
    'volumeWhenNoHoles': 'exact rational from the rail box dimensions',
    'volumeWithHoles': 'not reported: stepped circular Boolean cuts become an exact CSG body without closed-form mass properties in the current kernel',
    'notModelled': ['rail raceway profile and hardening', 'chamfers and end machining',
                    'rail end distance / hole layout unless the caller supplies the layout explicitly',
                    'vendor rail-length part-number suffixes'],
}
_SHAFT_EXACTNESS = {
    'mode': 'exact_parametric_solid',
    'primitive': 'revolve of a closed rational straight-line meridian (polygon_revolve)',
    'rationalPlacementAndDimensions': True,
    'volume': 'exact pi factor by Pappus theorem',
    'notModelled': ['tolerance-material geometry below nominal diameter', 'keyways, flats, threads, retaining-ring grooves',
                    'surface finish, straightness, case hardening', 'vendor shaft end machining (unless modelled as a plain chamfer option)'],
}
_IDLER_EXACTNESS = {
    'mode': 'exact_parametric_solid',
    'primitive': 'revolve of a closed rational straight-line meridian (polygon_revolve)',
    'rationalPlacementAndDimensions': True,
    'volume': 'exact pi factor by Pappus theorem; the bore is the inner boundary of the meridian',
    'groove': 'rational-flank V groove only; standard 34/38/40-degree V-belt half-angles have irrational tangents and are rejected with UNSUPPORTED_EXACT_OPERATION',
    'notModelled': ['timing-pulley tooth profiles', 'flanges/web lightening', 'bearing internals', 'balance features and surface finish'],
}
_BEARING_EXACTNESS = {
    'mode': 'reference_only',
    'primitive': None,
    'note': 'Boundary dimensions only. No bearing solid, raceway, ball set, cage or seal geometry is generated; a plain ring would not be the standard part.',
}


def _guide_sources():
    return _source(_HIWIN_CATALOG, _HIWIN_MG_PAGE, _HIWIN_CATALOG_CURRENT)


def _guide_revision(model):
    return {
        'vendor': 'HIWIN',
        'series': 'MGN (narrow miniature, MG series)',
        'variant': model,
        'catalogue': 'G99TE24-2410, table 2-4-19, page 88 (PDF page 91)',
        'currentEnglishCatalogue': 'G99TE25 (2026/02)',
        'partNumberNote': f'{model} is a published nominal interface variant only; purchased SKU suffixes (accuracy, preload, shield, rail length, hole count) are not modelled.',
        'verification': 'interface values carried over from the audited record in Kernel/catalog.py; the source PDF text could not be re-extracted in this static pass',
    }


def _mgn_block_entry(sku, model, length, pitch_along):
    dimensions = {
        'assemblyHeightMm': _ASSEMBLY_HEIGHT,
        'blockWidthMm': _BLOCK_WIDTH,
        'blockLengthMm': length,
        'mountingHolePitchAcrossMm': _MOUNTING_PITCH_ACROSS,
        'mountingHolePitchAlongMm': pitch_along,
        'railWidthMm': _RAIL_WIDTH,
        'railHeightMm': _RAIL_HEIGHT,
        'mountingThread': _MOUNTING_THREAD,
        'mountingThreadDepthMm': _MOUNTING_THREAD_DEPTH,
        'railHolePitchMm': _RAIL_HOLE_PITCH,
        'railThroughHoleDiameterMm': _RAIL_THROUGH,
        'railCounterboreDiameterMm': _RAIL_COUNTERBORE,
        'railCounterboreDepthMm': _RAIL_COUNTERBORE_DEPTH,
    }
    return {
        'sku': sku,
        'name': f'HIWIN {model} 滑块（名义接口包络）',
        'nameEn': f'HIWIN {model} block (nominal interface envelope)',
        'category': 'linear-guide-block',
        'vendor': 'HIWIN',
        'mode': 'exact_interface_envelope',
        'geometryFidelity': 'nominal_interface_envelope',
        'buildable': True,
        'revision': _guide_revision(model),
        'dimensions': dimensions,
        'vendorSymbols': {
            'H': 'assemblyHeightMm', 'W': 'blockWidthMm', 'L': 'blockLengthMm',
            'B': 'mountingHolePitchAcrossMm', 'C': 'mountingHolePitchAlongMm',
        },
        'unverifiedVendorSymbols': ['H1', 'A', 'F'],
        'unverifiedNote': 'H1, A and F are not present in the audited interface record used here; they are omitted instead of being guessed.',
        'options': {
            'placement': {'type': 'frame', 'default': None,
                          'description': 'Optional exact frame {origin,normal,xAxis} for the extrusion start face; the default start face is [-L/2,0,0] so the block is centred at the local origin.'},
            'includeMountingHoles': {'type': 'boolean', 'default': False,
                                     'description': 'Cut the published 2x2 M3 mounting-hole pattern as exact CSG bores (thread helix not modelled).'},
            'mountingThreadDepthMm': {'type': 'number', 'default': _MOUNTING_THREAD_DEPTH, 'minimumMm': Q(0),
                                      'description': 'Blind-hole depth from the block top face.'},
            'mountingDrillDiameterMm': {'type': 'number', 'default': Q('2.5'), 'minimumMm': Q(0),
                                        'description': 'Plain bore diameter for the tapped M3 hole; 2.5 mm is the ISO metric tap drill for M3x0.5.'},
        },
        'sources': _guide_sources(),
        'exactness': copy.deepcopy(_BLOCK_EXACTNESS),
        'notes': [
            'Box envelope only: the published H/W/L/B/C interface values define the block outline; raceways and cosmetic features are not modelled.',
            'The local origin is the rail mounting base: the block occupies z = railHeightMm (8) .. assemblyHeightMm (13) above that base, matching the published assembly height.',
            'B and C are the mounting-hole pitches across and along the block; C differs between the C (standard) and H (long) variants.',
            'The 2x2 mounting holes are M3 threads in the vendor part; this module may cut plain 2.5 mm tap-drill bores of the stated depth and never claims a thread.',
        ],
    }


def _mgn_rail_entry():
    dimensions = {
        'railWidthMm': _RAIL_WIDTH,
        'railHeightMm': _RAIL_HEIGHT,
        'assemblyHeightMm': _ASSEMBLY_HEIGHT,
        'railHolePitchMm': _RAIL_HOLE_PITCH,
        'railThroughHoleDiameterMm': _RAIL_THROUGH,
        'railCounterboreDiameterMm': _RAIL_COUNTERBORE,
        'railCounterboreDepthMm': _RAIL_COUNTERBORE_DEPTH,
        'lengthDesignDefaultMm': Q(300),
    }
    return {
        'sku': 'hiwin-mgn12-rail',
        'name': 'HIWIN MGN12 导轨（名义接口包络）',
        'nameEn': 'HIWIN MGN12 rail (nominal interface envelope)',
        'category': 'linear-guide-rail',
        'vendor': 'HIWIN',
        'mode': 'exact_interface_envelope',
        'geometryFidelity': 'nominal_interface_envelope',
        'buildable': True,
        'revision': {
            'vendor': 'HIWIN',
            'series': 'MGN (narrow miniature, MG series)',
            'variant': 'MGN12 rail (MGNR12)',
            'catalogue': 'G99TE24-2410, table 2-4-19, page 88 (PDF page 91)',
            'currentEnglishCatalogue': 'G99TE25 (2026/02)',
            'partNumberNote': 'Rail length, hole count, accuracy and preload suffixes are order-specific and are not modelled.',
            'verification': 'interface values carried over from the audited record in Kernel/catalog.py; the source PDF text could not be re-extracted in this static pass',
        },
        'dimensions': dimensions,
        'vendorSymbols': {
            'P': 'railHolePitchMm', 'd': 'railThroughHoleDiameterMm', 'D': 'railCounterboreDiameterMm',
        },
        'unverifiedVendorSymbols': ['H1', 'W'],
        'unverifiedNote': 'The rail cross-section symbols H1/W are not asserted here; the rail width and height are recorded as project-named dimensions from the audited interface record.',
        'options': {
            'lengthMm': {'type': 'number', 'default': Q(300), 'minimumMm': Q(1),
                         'description': 'Rail length along the local +X direction; a design parameter, not a vendor catalogue claim.'},
            'placement': {'type': 'frame', 'default': None,
                          'description': 'Optional exact frame {origin,normal,xAxis} for the rail start face; origin defaults to [-length/2,0,0].'},
            'includeRailMountingHoles': {'type': 'boolean', 'default': False,
                                         'description': 'Cut the counterbored rail mounting holes as exact CSG cuts.'},
            'railHoleCount': {'type': 'integer', 'default': None, 'minimum': 2,
                              'description': 'Required with includeRailMountingHoles; the rail end distance is not part of the audited record so it is not defaulted.'},
            'railEndMarginMm': {'type': 'number', 'default': None, 'minimumMm': Q(0),
                                'description': 'Required with includeRailMountingHoles: distance from each rail end to the first/last hole centre.'},
        },
        'sources': _guide_sources(),
        'exactness': copy.deepcopy(_RAIL_EXACTNESS),
        'notes': [
            'Box envelope only; the rail raceway cross-section and end machining are not modelled.',
            'The local origin is the rail mounting base: the rail occupies z = 0 .. railHeightMm (8) and spans y = +/-railWidthMm/2 (12 mm total).',
            'The hole end distance is deliberately not defaulted because it was not part of the audited interface record. Provide railHoleCount and railEndMarginMm explicitly to cut holes.',
        ],
    }


_SHAFT_DIAMETERS = (6, 8, 10, 12, 16, 20)
_SHAFT_IT = {
    6: (Q(8), Q(12)),
    8: (Q(9), Q(15)),
    10: (Q(9), Q(15)),
    12: (Q(11), Q(18)),
    16: (Q(11), Q(18)),
    20: (Q(13), Q(21)),
}


def _shaft_entry(diameter, tolerance_class):
    it6, it7 = _SHAFT_IT[diameter]
    it = it6 if tolerance_class == 'h6' else it7
    upper = Q(0)
    lower = -it / 1000
    sku = f'shaft-d{diameter}-{tolerance_class}'
    return {
        'sku': sku,
        'name': f'光轴 Ø{diameter} {tolerance_class}（参数化）',
        'nameEn': f'Plain shaft Ø{diameter} mm, ISO 286 {tolerance_class} tolerance band (parametric)',
        'category': 'shaft',
        'vendor': None,
        'mode': 'exact_parametric_solid',
        'geometryFidelity': 'nominal_cylinder_with_optional_rational_chamfer',
        'buildable': True,
        'revision': {
            'standard': 'ISO 286-1:2010 / ISO 286-2:2010 (IT grades and shaft limit deviations)',
            'toleranceClass': tolerance_class,
            'note': 'Nominal diameter is modelled; the h6/h7 band is recorded as metadata only. This is not a vendor SKU.',
        },
        'dimensions': {
            'nominalDiameterMm': Q(diameter),
            'toleranceClass': tolerance_class,
            'itGradeMicrometre': it,
            'upperDeviationMm': upper,
            'lowerDeviationMm': lower,
            'lengthDesignDefaultMm': Q(300),
        },
        'options': {
            'lengthMm': {'type': 'number', 'default': Q(300), 'minimumMm': Q('0.001'),
                         'description': 'Shaft length along the local +Z direction.'},
            'chamferMm': {'type': 'number', 'default': Q(0), 'minimumMm': Q(0),
                          'description': 'Optional 45-degree end chamfer leg length (design option, not a vendor claim; 0 disables it).'},
            'placementOriginMm': {'type': 'vector3', 'default': [0, 0, 0],
                                  'description': 'Translation-only placement (rotation is not supported for revolved parts).'},
        },
        'sources': _source(_ISO286_IT, _ISO286_OBP),
        'exactness': copy.deepcopy(_SHAFT_EXACTNESS),
        'notes': [
            'h shafts have upper deviation 0 and lower deviation -IT, so the h6/h7 band is exact rational metadata.',
            'The solid is generated at the nominal diameter; do not read the tolerance band into the solid geometry.',
        ],
    }


_IDLERS = (
    (3, '623', Q(10), Q(4), Q(16), Q(6)),
    (4, '624', Q(13), Q(5), Q(18), Q(7)),
    (5, '625', Q(16), Q(5), Q(20), Q(7)),
    (6, '626', Q(19), Q(6), Q(24), Q(8)),
    (8, '608', Q(22), Q(7), Q(30), Q(9)),
)


def _idler_entry(bore, bearing, bearing_outer, bearing_width, outer, width):
    sku = f'idler-bore-{bore}'
    return {
        'sku': sku,
        'name': f'惰轮 内孔{bore} mm（参数化）',
        'nameEn': f'Idler/pulley, {bore} mm bore (parametric exact ring)',
        'category': 'idler-pulley',
        'vendor': None,
        'mode': 'exact_parametric_solid',
        'geometryFidelity': 'parametric_exact_ring',
        'buildable': True,
        'revision': {
            'bearingReference': f'{bearing} ({_exact_text(bore)} mm bore)',
            'note': 'Outer diameter and width are parametric design defaults for this catalogue family, not a vendor SKU claim. Bearing boundary dimensions are reference-only.',
        },
        'dimensions': {
            'boreDiameterMm': Q(bore),
            'bearingDesignation': bearing,
            'bearingBoreDiameterMm': Q(bore),
            'bearingOuterDiameterMm': bearing_outer,
            'bearingWidthMm': bearing_width,
            'outerDiameterDesignDefaultMm': outer,
            'widthDesignDefaultMm': width,
        },
        'options': {
            'outerDiameterMm': {'type': 'number', 'default': outer, 'minimumMm': Q('0.001'),
                                'description': 'Pulley outer diameter; must be larger than the bore.'},
            'widthMm': {'type': 'number', 'default': width, 'minimumMm': Q('0.001'),
                        'description': 'Pulley axial width.'},
            'grooveDepthMm': {'type': 'number', 'default': Q(0), 'minimumMm': Q(0),
                              'description': 'Optional V-groove depth; 0 disables the groove. Must be paired with grooveHalfWidthMm.'},
            'grooveHalfWidthMm': {'type': 'number', 'default': Q(0), 'minimumMm': Q(0),
                                  'description': 'Optional V-groove axial half-width; the included angle is 2*atan(halfWidth/depth), an exact rational-slope cone, not a standard V-belt angle.'},
            'placementOriginMm': {'type': 'vector3', 'default': [0, 0, 0],
                                  'description': 'Translation-only placement (rotation is not supported for revolved parts).'},
        },
        'sources': _source(_BEARING_TABLE),
        'exactness': copy.deepcopy(_IDLER_EXACTNESS),
        'notes': [
            'The ring, bore and optional V groove are exact polygon_revolve geometry with rational meridians.',
            'Standard V-belt groove angles 34/38/40 degrees cannot be represented exactly (tan(17/19/20 degrees) is irrational). Pass exact depth and half-width instead; requesting a standard angle raises UNSUPPORTED_EXACT_OPERATION.',
            'Timing-pulley tooth profiles are not modelled.',
        ],
    }


_BEARINGS = (
    ('623', Q(3), Q(10), Q(4)),
    ('624', Q(4), Q(13), Q(5)),
    ('625', Q(5), Q(16), Q(5)),
    ('626', Q(6), Q(19), Q(6)),
    ('608', Q(8), Q(22), Q(7)),
)


def _bearing_entry(designation, bore, outer, width):
    return {
        'sku': f'bearing-{designation}',
        'name': f'深沟球轴承 {designation}（仅参考尺寸）',
        'nameEn': f'Deep-groove ball bearing {designation} (reference dimensions only)',
        'category': 'bearing',
        'vendor': None,
        'mode': 'reference_only',
        'geometryFidelity': 'reference_dimensions_only',
        'buildable': False,
        'revision': {
            'standard': 'ISO 15 boundary dimensions (general plan)',
            'note': 'Boundary dimensions are recorded for idler bore selection only. No bearing solid is generated; a plain ring is not the standard part.',
        },
        'dimensions': {
            'boreDiameterMm': bore,
            'outerDiameterMm': outer,
            'widthMm': width,
        },
        'options': {},
        'sources': _source(_BEARING_TABLE),
        'exactness': copy.deepcopy(_BEARING_EXACTNESS),
        'referenceReason': 'Bearing geometry (races, balls, cage, seals) is not modelled in the exact kernel; only boundary dimensions are recorded. A simplified ring would misrepresent the standard part.',
        'notes': ['Values are reference-only in this pass: the miniature rows were not visible in the fetched public table portion.'],
    }


def _build_registry():
    entries = []
    for model, length, pitch in _MGN_BLOCKS:
        entries.append(_mgn_block_entry(f'hiwin-{model.lower()}-block', model, length, pitch))
    entries.append(_mgn_rail_entry())
    for diameter in _SHAFT_DIAMETERS:
        for tolerance_class in ('h6', 'h7'):
            entries.append(_shaft_entry(diameter, tolerance_class))
    for bore, bearing, outer, width, design_outer, design_width in _IDLERS:
        entries.append(_idler_entry(bore, bearing, outer, width, design_outer, design_width))
    for designation, bore, outer, width in _BEARINGS:
        entries.append(_bearing_entry(designation, bore, outer, width))
    return entries


_ENTRIES = _build_registry()
_BY_SKU = {entry['sku']: entry for entry in _ENTRIES}
_ORDER = [entry['sku'] for entry in _ENTRIES]

INTEGRATION_NOTES = (
    'Expose list_parts/describe_part behind a read-only MCP tool (catalogue lookup, no document write). '
    'Expose build behind a small tool that returns build(...)["operations"] and feeds it straight into '
    'apply_transaction; for reference_only entries return the structured unsupported payload and do not write. '
    'build() already returns JSON-safe values (exact strings, ints, booleans) so no float conversion is needed.'
)


# --- public metadata API ---------------------------------------------------
def _public_entry(entry):
    data = copy.deepcopy(entry)
    data['retrieved'] = RETRIEVED
    return data


def list_parts():
    """Return metadata for every catalogue entry (JSON-safe, exact values)."""
    parts = []
    for sku in _ORDER:
        entry = _BY_SKU[sku]
        parts.append({
            'sku': entry['sku'],
            'name': entry['name'],
            'nameEn': entry['nameEn'],
            'category': entry['category'],
            'vendor': entry['vendor'],
            'mode': entry['mode'],
            'geometryFidelity': entry['geometryFidelity'],
            'buildable': entry['buildable'],
            'retrieved': RETRIEVED,
            'sources': copy.deepcopy(entry['sources']),
            'revision': copy.deepcopy(entry['revision']),
        })
    return json_exact({
        'retrieved': RETRIEVED,
        'count': len(parts),
        'parts': parts,
        'modes': ['exact_interface_envelope', 'exact_parametric_solid', 'reference_only'],
        'note': 'Modes are exact builder modes; reference_only entries return a structured UNSUPPORTED_EXACT_OPERATION payload instead of geometry.',
    })


def _entry(sku):
    if not isinstance(sku, str) or sku not in _BY_SKU:
        raise ModelError('INVALID_REFERENCE', 'Unknown catalogue SKU.',
                         sku=sku if isinstance(sku, str) else repr(sku),
                         availableSkus=list(_ORDER))
    return _BY_SKU[sku]


def describe_part(sku):
    """Return the full catalogue record for one SKU (JSON-safe)."""
    return json_exact(_public_entry(_entry(sku)))


# --- build helpers ---------------------------------------------------------
def _check_prefix(idPrefix):
    if not isinstance(idPrefix, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,47}', idPrefix):
        raise ModelError('INVALID_PARAMETER', 'idPrefix must be 1..48 ASCII letters/digits/_/- and start with a letter.', path='idPrefix')


def _prism_placement(options, default_origin):
    raw = options.get('placement')
    if raw is None:
        return {'origin': [_exact_text(value) for value in default_origin],
                'normal': ['1', '0', '0'], 'xAxis': ['0', '1', '0']}
    if not isinstance(raw, dict) or not raw:
        raise ModelError('INVALID_PARAMETER', 'options.placement must be an exact frame object.', path='options.placement')
    extra = sorted(set(raw) - {'origin', 'normal', 'xAxis'})
    if extra:
        raise ModelError('INVALID_PARAMETER', 'options.placement has unknown fields.', path='options.placement', unknownFields=extra)
    if 'origin' not in raw or 'normal' not in raw:
        raise ModelError('INVALID_PARAMETER', 'options.placement requires origin and normal.', path='options.placement')
    placement = {'origin': _vector_texts(raw['origin'], 'options.placement.origin'),
                 'normal': _vector_texts(raw['normal'], 'options.placement.normal')}
    if 'xAxis' in raw:
        placement['xAxis'] = _vector_texts(raw['xAxis'], 'options.placement.xAxis')
    return placement


def _default_prism_axes(placement):
    normal = [_q(text, 'placement.normal') for text in placement['normal']]
    xaxis = [_q(text, 'placement.xAxis') for text in placement.get('xAxis', ['0', '1', '0'])]
    return normal == [Q(1), Q(0), Q(0)] and xaxis == [Q(0), Q(1), Q(0)]


def _placement_origin(placement):
    return _vector_q(placement['origin'], 'placement.origin')


def _revolve_plane(prefix, options):
    """Return (operations, sketch planeId, translation origin)."""
    origin = _vector_q(options.get('placementOriginMm', [0, 0, 0]), 'options.placementOriginMm')
    if all(value == 0 for value in origin):
        return [], 'XZ', origin
    plane_id = f'{prefix}-plane'
    operation = _add(plane_id, '标准件定位基准面', 'plane',
                     {'origin': [_exact_text(value) for value in origin],
                      'normal': ['0', '-1', '0'], 'xAxis': ['1', '0', '0']})
    return [operation], plane_id, origin


def _sketch_lines(points):
    entities = []
    for index, (start, end) in enumerate(_pair(points)):
        entities.append({'id': f'p{index}', 'type': 'line',
                         'start': [_exact_text(start[0]), _exact_text(start[1])],
                         'end': [_exact_text(end[0]), _exact_text(end[1])]})
    return entities


def _result(entry, idPrefix, operations, summary, warnings):
    return {
        'sku': entry['sku'],
        'name': entry['name'],
        'mode': entry['mode'],
        'geometryFidelity': entry['geometryFidelity'],
        'idPrefix': idPrefix,
        'operations': operations,
        'summary': summary,
        'warnings': warnings,
        'sources': copy.deepcopy(entry['sources']),
        'revision': copy.deepcopy(entry['revision']),
        'retrieved': RETRIEVED,
        'exactness': copy.deepcopy(entry['exactness']),
    }


def _reference_only_result(entry, idPrefix):
    reason = entry['referenceReason']
    result = {
        'sku': entry['sku'],
        'name': entry['name'],
        'mode': 'reference_only',
        'geometryFidelity': 'reference_dimensions_only',
        'idPrefix': idPrefix,
        'operations': [],
        'buildable': False,
        'summary': {
            'buildable': False,
            'reason': reason,
            'dimensions': copy.deepcopy(entry['dimensions']),
        },
        'unsupported': {
            'code': 'UNSUPPORTED_EXACT_OPERATION',
            'message': reason,
            'suggestion': 'Use the recorded boundary dimensions for layout or placeholder envelopes; do not present a simplified ring as the standard bearing.',
        },
        'warnings': ['reference_only entry: no feature operations were produced.'],
        'sources': copy.deepcopy(entry['sources']),
        'revision': copy.deepcopy(entry['revision']),
        'retrieved': RETRIEVED,
        'exactness': copy.deepcopy(entry['exactness']),
    }
    return json_exact(result)


def _build_block(entry, prefix, options):
    dims = entry['dimensions']
    length = _q(dims['blockLengthMm'], 'dimensions.blockLengthMm')
    width = _q(dims['blockWidthMm'], 'dimensions.blockWidthMm')
    height = _q(dims['assemblyHeightMm'], 'dimensions.assemblyHeightMm')
    rail_height = _q(dims['railHeightMm'], 'dimensions.railHeightMm')
    pitch_across = _q(dims['mountingHolePitchAcrossMm'], 'dimensions.mountingHolePitchAcrossMm')
    pitch_along = _q(dims['mountingHolePitchAlongMm'], 'dimensions.mountingHolePitchAlongMm')
    block_height = height - rail_height
    placement = _prism_placement(options, [-length / 2, Q(0), Q(0)])
    loop = [[_exact_text(-width / 2), _exact_text(rail_height)],
            [_exact_text(width / 2), _exact_text(rail_height)],
            [_exact_text(width / 2), _exact_text(height)],
            [_exact_text(-width / 2), _exact_text(height)]]
    block_id = f'{prefix}-block'
    operations = [_add(block_id, entry['name'], 'polygon_prism',
                       {'placement': placement, 'loops': [loop], 'distance': _exact_text(length)})]
    warnings = [
        'Nominal interface envelope only: ball grooves, seals, end caps, fillets and chamfers are not modelled.',
    ]
    summary = {
        'blockLengthMm': _exact_text(length),
        'blockWidthMm': _exact_text(width),
        'assemblyHeightMm': _exact_text(height),
        'blockHeightAboveRailMm': _exact_text(block_height),
        'mountingHolePitchAcrossMm': _exact_text(pitch_across),
        'mountingHolePitchAlongMm': _exact_text(pitch_along),
        'mountingThread': dims['mountingThread'],
        'mountingHolesModelled': False,
        'volumeMm3': _format_prism_volume(length * width * block_height),
        'localCoordinates': 'block extrusion starts at placement.origin and runs +normal for blockLengthMm; cross-section (u,v)=(worldY,worldZ) spans ±W/2 and railHeight..assemblyHeight',
        'unverifiedVendorSymbols': copy.deepcopy(entry['unverifiedVendorSymbols']),
    }
    include_holes = _bool_option(options, 'includeMountingHoles', False)
    if not include_holes:
        warnings.append('Mounting holes are not included; enable includeMountingHoles to cut the published 2x2 pattern (exact CSG, no closed-form mass properties).')
        return _result(entry, prefix, operations, summary, warnings)
    if not _default_prism_axes(placement):
        unsupported('Mounting-hole layout currently requires the default +X extrusion orientation; supply a placement without rotation or omit includeMountingHoles.')
    depth = _number_option(options, 'mountingThreadDepthMm', _MOUNTING_THREAD_DEPTH,
                           minimum=Q(0), maximum=block_height)
    drill = _number_option(options, 'mountingDrillDiameterMm', Q('2.5'), minimum=Q(0), maximum=width)
    if depth <= 0 or drill <= 0:
        raise ModelError('INVALID_PARAMETER', 'Hole depth and drill diameter must be positive.',
                         path='options.mountingThreadDepthMm/options.mountingDrillDiameterMm')
    origin = _placement_origin(placement)
    current = block_id
    hole_records = []
    for row_sign in (-1, 1):
        row_y = origin[1] + row_sign * pitch_across / 2
        row = 0 if row_sign < 0 else 1
        plane_id = f'{prefix}-block-hole-plane-{row}'
        operations.append(_add(plane_id, '滑块安装孔基准面', 'plane',
                               {'origin': ['0', _exact_text(row_y), _exact_text(origin[2])],
                                'normal': ['0', '-1', '0'], 'xAxis': ['1', '0', '0']}))
        for column_sign in (-1, 1):
            column = 0 if column_sign < 0 else 1
            local_x = length / 2 + column_sign * pitch_along / 2
            world_x = origin[0] + local_x
            top_z = origin[2] + height
            bottom_z = top_z - depth
            sketch_id = f'{prefix}-block-hole-{row}{column}-sketch'
            tool_id = f'{prefix}-block-hole-{row}{column}-tool'
            cut_id = f'{prefix}-block-hole-{row}{column}-cut'
            points = [(world_x, height - depth), (world_x + drill / 2, height - depth),
                      (world_x + drill / 2, height), (world_x, height)]
            operations.append(_add(sketch_id, 'M3 底孔剖面', 'sketch',
                                   {'planeId': plane_id, 'entities': _sketch_lines(points)}))
            operations.append(_add(tool_id, 'M3 底孔工具体', 'revolve',
                                   {'sketchId': sketch_id,
                                    'axisOrigin': [_exact_text(world_x), _exact_text(row_y), _exact_text(origin[2])],
                                    'axisDirection': ['0', '0', '1'], 'angle': '360'}))
            operations.append(_add(cut_id, '滑块安装孔切除', 'boolean',
                                   {'targetId': current, 'toolId': tool_id, 'operation': 'subtract'}))
            current = cut_id
            hole_records.append({
                'hole': f'{row}-{column}',
                'worldXMm': _exact_text(world_x),
                'worldYMm': _exact_text(row_y),
                'topZMm': _exact_text(top_z),
                'bottomZMm': _exact_text(bottom_z),
                'drillDiameterMm': _exact_text(drill),
            })
    warnings.append('Tapped M3 holes are modelled as plain tap-drill bores; no thread helix is generated.')
    warnings.append('Circular Boolean cuts create an exact CSG body; exact closed-form volume/centroid are not reported for this result.')
    summary['mountingHolesModelled'] = True
    summary['mountingHoleDrillDiameterMm'] = _exact_text(drill)
    summary['mountingHoleDepthMm'] = _exact_text(depth)
    summary['mountingHoles'] = hole_records
    summary['volumeMm3'] = None
    summary['volumeNote'] = 'Not reported after CSG hole cuts; the current kernel documents unsupported closed-form mass properties for general curved CSG solids.'
    return _result(entry, prefix, operations, summary, warnings)


def _build_rail(entry, prefix, options):
    dims = entry['dimensions']
    width = _q(dims['railWidthMm'], 'dimensions.railWidthMm')
    height = _q(dims['railHeightMm'], 'dimensions.railHeightMm')
    through = _q(dims['railThroughHoleDiameterMm'], 'dimensions.railThroughHoleDiameterMm')
    counterbore = _q(dims['railCounterboreDiameterMm'], 'dimensions.railCounterboreDiameterMm')
    counterbore_depth = _q(dims['railCounterboreDepthMm'], 'dimensions.railCounterboreDepthMm')
    pitch = _q(dims['railHolePitchMm'], 'dimensions.railHolePitchMm')
    length = _number_option(options, 'lengthMm', Q(300), minimum=Q('0.001'), maximum=Q(100000))
    placement = _prism_placement(options, [-length / 2, Q(0), Q(0)])
    loop = [[_exact_text(-width / 2), '0'], [_exact_text(width / 2), '0'],
            [_exact_text(width / 2), _exact_text(height)], [_exact_text(-width / 2), _exact_text(height)]]
    rail_id = f'{prefix}-rail'
    operations = [_add(rail_id, entry['name'], 'polygon_prism',
                       {'placement': placement, 'loops': [loop], 'distance': _exact_text(length)})]
    warnings = [
        'Nominal interface envelope only: rail raceway profile, end machining, chamfers and hardening are not modelled.',
    ]
    summary = {
        'lengthMm': _exact_text(length),
        'railWidthMm': _exact_text(width),
        'railHeightMm': _exact_text(height),
        'railHolePitchMm': _exact_text(pitch),
        'railThroughHoleDiameterMm': _exact_text(through),
        'railCounterboreDiameterMm': _exact_text(counterbore),
        'railCounterboreDepthMm': _exact_text(counterbore_depth),
        'mountingHolesModelled': False,
        'volumeMm3': _format_prism_volume(length * width * height),
        'localCoordinates': 'rail extrusion starts at placement.origin and runs +normal for lengthMm; cross-section (u,v)=(worldY,worldZ) spans ±railWidthMm/2 and 0..railHeightMm',
    }
    include_holes = _bool_option(options, 'includeRailMountingHoles', False)
    if not include_holes:
        warnings.append('Rail mounting holes are not included. The rail end distance is not in the audited record, so enable includeRailMountingHoles and supply railHoleCount + railEndMarginMm explicitly.')
        return _result(entry, prefix, operations, summary, warnings)
    if not _default_prism_axes(placement):
        unsupported('Rail mounting-hole layout currently requires the default +X extrusion orientation; supply a placement without rotation or omit includeRailMountingHoles.')
    if 'railHoleCount' not in options or 'railEndMarginMm' not in options:
        raise ModelError('INVALID_PARAMETER',
                         'includeRailMountingHoles requires explicit railHoleCount and railEndMarginMm; the rail end distance is not part of the audited interface record.',
                         path='options.railHoleCount/options.railEndMarginMm')
    count = _int_option(options, 'railHoleCount', None, 2, 64)
    margin = _number_option(options, 'railEndMarginMm', Q(0), minimum=Q(0), maximum=length)
    span = (count - 1) * pitch
    if span + 2 * margin > length:
        max_count = int((length - 2 * margin) // pitch) + 1 if length >= 2 * margin else 0
        raise ModelError('INVALID_PARAMETER',
                         'The requested rail hole layout does not fit inside the rail length.',
                         path='options.railHoleCount', maxHoleCount=max(max_count, 0))
    if counterbore_depth >= height:
        raise ModelError('INVALID_PARAMETER', 'Rail counterbore depth must be smaller than the rail height.',
                         path='dimensions.railCounterboreDepthMm')
    origin = _placement_origin(placement)
    plane_id = f'{prefix}-rail-hole-plane'
    operations.append(_add(plane_id, '导轨安装孔基准面', 'plane',
                           {'origin': ['0', _exact_text(origin[1]), _exact_text(origin[2])],
                            'normal': ['0', '-1', '0'], 'xAxis': ['1', '0', '0']}))
    current = rail_id
    hole_records = []
    through_radius = through / 2
    counterbore_radius = counterbore / 2
    for index in range(count):
        offset = margin + index * pitch
        world_x = origin[0] + offset
        sketch_id = f'{prefix}-rail-hole-{index}-sketch'
        tool_id = f'{prefix}-rail-hole-{index}-tool'
        cut_id = f'{prefix}-rail-hole-{index}-cut'
        points = [(world_x, Q(0)),
                  (world_x + through_radius, Q(0)),
                  (world_x + through_radius, height - counterbore_depth),
                  (world_x + counterbore_radius, height - counterbore_depth),
                  (world_x + counterbore_radius, height),
                  (world_x, height)]
        operations.append(_add(sketch_id, '导轨沉头孔剖面', 'sketch',
                               {'planeId': plane_id, 'entities': _sketch_lines(points)}))
        operations.append(_add(tool_id, '导轨沉头孔工具体', 'revolve',
                               {'sketchId': sketch_id,
                                'axisOrigin': [_exact_text(world_x), _exact_text(origin[1]), _exact_text(origin[2])],
                                'axisDirection': ['0', '0', '1'], 'angle': '360'}))
        operations.append(_add(cut_id, '导轨安装孔切除', 'boolean',
                               {'targetId': current, 'toolId': tool_id, 'operation': 'subtract'}))
        current = cut_id
        hole_records.append({'index': index, 'railOffsetMm': _exact_text(offset), 'worldXMm': _exact_text(world_x)})
    warnings.append('Circular Boolean cuts create an exact CSG body; exact closed-form volume/centroid are not reported for this result.')
    summary['mountingHolesModelled'] = True
    summary['railHoleCount'] = count
    summary['railEndMarginMm'] = _exact_text(margin)
    summary['mountingHoles'] = hole_records
    summary['volumeMm3'] = None
    summary['volumeNote'] = 'Not reported after CSG hole cuts; the current kernel documents unsupported closed-form mass properties for general curved CSG solids.'
    return _result(entry, prefix, operations, summary, warnings)


def _build_shaft(entry, prefix, options):
    dims = entry['dimensions']
    diameter = _q(dims['nominalDiameterMm'], 'dimensions.nominalDiameterMm')
    radius = diameter / 2
    length = _number_option(options, 'lengthMm', Q(300), minimum=Q('0.001'), maximum=Q(100000))
    chamfer = _number_option(options, 'chamferMm', Q(0), minimum=Q(0), maximum=Q(1000000))
    if chamfer > 0 and chamfer >= radius:
        raise ModelError('INVALID_PARAMETER', 'chamferMm must be smaller than the shaft radius.', path='options.chamferMm')
    if chamfer > 0 and 2 * chamfer >= length:
        raise ModelError('INVALID_PARAMETER', 'chamferMm is too large for the requested shaft length.', path='options.chamferMm')
    if chamfer > 0:
        points = [(Q(0), Q(0)), (radius - chamfer, Q(0)), (radius, chamfer),
                  (radius, length - chamfer), (radius - chamfer, length), (Q(0), length)]
    else:
        points = [(Q(0), Q(0)), (radius, Q(0)), (radius, length), (Q(0), length)]
    plane_ops, plane_id, origin = _revolve_plane(prefix, options)
    sketch_id = f'{prefix}-profile'
    solid_id = f'{prefix}-solid'
    operations = list(plane_ops)
    operations.append(_add(sketch_id, entry['name'] + ' 剖面', 'sketch',
                           {'planeId': plane_id, 'entities': _sketch_lines(points)}))
    operations.append(_add(solid_id, entry['name'], 'revolve',
                           {'sketchId': sketch_id,
                            'axisOrigin': [_exact_text(value) for value in origin],
                            'axisDirection': ['0', '0', '1'], 'angle': '360'}))
    warnings = []
    if chamfer > 0:
        warnings.append('chamferMm is a design option, not a vendor catalogue dimension; it creates a 45-degree conical end chamfer.')
    warnings.append('Shaft is modelled at its nominal diameter; the h6/h7 tolerance band is metadata only.')
    summary = {
        'nominalDiameterMm': _exact_text(diameter),
        'lengthMm': _exact_text(length),
        'chamferMm': _exact_text(chamfer),
        'toleranceClass': dims['toleranceClass'],
        'upperDeviationMm': _exact_text(_q(dims['upperDeviationMm'], 'dimensions.upperDeviationMm')),
        'lowerDeviationMm': _exact_text(_q(dims['lowerDeviationMm'], 'dimensions.lowerDeviationMm')),
        'volumeMm3': _format_volume(points),
        'axis': 'local +Z through the placement origin',
        'profileClosed': True,
    }
    return _result(entry, prefix, operations, summary, warnings)


def _build_idler(entry, prefix, options):
    dims = entry['dimensions']
    bore = _q(dims['boreDiameterMm'], 'dimensions.boreDiameterMm')
    bore_radius = bore / 2
    outer = _number_option(options, 'outerDiameterMm', _q(dims['outerDiameterDesignDefaultMm'], 'dimensions.outerDiameterDesignDefaultMm'),
                           minimum=Q('0.001'), maximum=Q(100000))
    width = _number_option(options, 'widthMm', _q(dims['widthDesignDefaultMm'], 'dimensions.widthDesignDefaultMm'),
                           minimum=Q('0.001'), maximum=Q(100000))
    outer_radius = outer / 2
    if outer_radius <= bore_radius:
        raise ModelError('INVALID_PARAMETER', 'outerDiameterMm must be larger than the bore diameter.', path='options.outerDiameterMm')
    if 'grooveAngleDeg' in options:
        unsupported('A standard V-belt groove half-angle has an irrational tangent, so it is not representable in the exact rational kernel. Supply grooveDepthMm and grooveHalfWidthMm as exact rationals instead.')
    groove_depth = _number_option(options, 'grooveDepthMm', Q(0), minimum=Q(0), maximum=Q(100000))
    groove_half = _number_option(options, 'grooveHalfWidthMm', Q(0), minimum=Q(0), maximum=Q(100000))
    has_groove = groove_depth > 0 or groove_half > 0
    if has_groove and (groove_depth == 0 or groove_half == 0):
        raise ModelError('INVALID_PARAMETER', 'grooveDepthMm and grooveHalfWidthMm must both be positive when a V groove is requested.', path='options.grooveDepthMm')
    if has_groove:
        if groove_depth >= outer_radius - bore_radius:
            raise ModelError('INVALID_PARAMETER', 'grooveDepthMm must be smaller than the radial wall thickness.', path='options.grooveDepthMm')
        if 2 * groove_half >= width:
            raise ModelError('INVALID_PARAMETER', 'grooveHalfWidthMm must be smaller than half the pulley width.', path='options.grooveHalfWidthMm')
        points = [(bore_radius, Q(0)), (outer_radius, Q(0)),
                  (outer_radius, width / 2 - groove_half),
                  (outer_radius - groove_depth, width / 2),
                  (outer_radius, width / 2 + groove_half),
                  (outer_radius, width), (bore_radius, width)]
    else:
        points = [(bore_radius, Q(0)), (outer_radius, Q(0)),
                  (outer_radius, width), (bore_radius, width)]
    plane_ops, plane_id, origin = _revolve_plane(prefix, options)
    sketch_id = f'{prefix}-profile'
    solid_id = f'{prefix}-solid'
    operations = list(plane_ops)
    operations.append(_add(sketch_id, entry['name'] + ' 剖面', 'sketch',
                           {'planeId': plane_id, 'entities': _sketch_lines(points)}))
    operations.append(_add(solid_id, entry['name'], 'revolve',
                           {'sketchId': sketch_id,
                            'axisOrigin': [_exact_text(value) for value in origin],
                            'axisDirection': ['0', '0', '1'], 'angle': '360'}))
    warnings = []
    if has_groove:
        warnings.append('V groove flanks use the exact rational slope (depth, halfWidth); the resulting included angle 2*atan(halfWidth/depth) is not a standard V-belt angle.')
    warnings.append('Outer diameter and width are parametric design values for this family, not a vendor SKU claim.')
    summary = {
        'boreDiameterMm': _exact_text(bore),
        'outerDiameterMm': _exact_text(outer),
        'widthMm': _exact_text(width),
        'grooveDepthMm': _exact_text(groove_depth),
        'grooveHalfWidthMm': _exact_text(groove_half),
        'hasVGroove': has_groove,
        'bearingDesignation': dims['bearingDesignation'],
        'bearingOuterDiameterMm': _exact_text(_q(dims['bearingOuterDiameterMm'], 'dimensions.bearingOuterDiameterMm')),
        'bearingWidthMm': _exact_text(_q(dims['bearingWidthMm'], 'dimensions.bearingWidthMm')),
        'volumeMm3': _format_volume(points),
        'axis': 'local +Z through the placement origin',
        'profileClosed': True,
    }
    return _result(entry, prefix, operations, summary, warnings)


def build(sku, idPrefix='part', options=None):
    """Build the atomic add-operation batch for one catalogue SKU.

    Returns a JSON-safe dict::

        {'operations': [{'operation': 'add', 'args': {'id', 'name', 'type', 'spec'}}, ...],
         'summary': {...}, 'sources': [...], 'mode': ..., 'warnings': [...], ...}

    The operations are accepted verbatim by ``worker.apply_transaction`` (all
    feature types are already implemented).  Feature IDs are
    ``{idPrefix}-...`` and stable for identical inputs.  For a
    ``reference_only`` SKU no operations are returned; the result carries a
    structured ``unsupported`` object with code ``UNSUPPORTED_EXACT_OPERATION``
    instead of fabricated geometry.
    """
    entry = _entry(sku)
    _check_prefix(idPrefix)
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise ModelError('INVALID_PARAMETER', 'options must be an object.', path='options')
    unknown = sorted(set(options) - set(entry['options']))
    if unknown:
        raise ModelError('INVALID_PARAMETER', 'Unknown option for this SKU.',
                         path='options', unknownOptions=unknown, allowedOptions=sorted(entry['options']))
    if entry['mode'] == 'reference_only':
        return _reference_only_result(entry, idPrefix)
    if entry['category'] == 'linear-guide-block':
        return json_exact(_build_block(entry, idPrefix, options))
    if entry['category'] == 'linear-guide-rail':
        return json_exact(_build_rail(entry, idPrefix, options))
    if entry['category'] == 'shaft':
        return json_exact(_build_shaft(entry, idPrefix, options))
    if entry['category'] == 'idler-pulley':
        return json_exact(_build_idler(entry, idPrefix, options))
    unsupported(f'Catalogue category {entry["category"]} has no exact builder.')
