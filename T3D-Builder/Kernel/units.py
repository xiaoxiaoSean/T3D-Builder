"""Explicit exact measurement units for read-only measure results.

Lengths and masses are reported in millimetres and kilograms by default. A
measurement request may ask for another display unit: the kernel adds an exact
converted copy next to the untouched native millimetre/kilogram values. Every
conversion factor is a positive exact rational (for example 1 in = 127/5 mm),
so converted scalars stay fractions, pi factors or exact symbolic expressions;
no value is rounded.

Supported units:
  length: mm, cm, m, in, ft, micron
  mass:   kg, g, mg, tonne

Angle remains degrees in the document convention; angular outputs are not
converted here.
"""
from copy import deepcopy

from sketch import Q, ModelError

LENGTH = {'mm': Q(1), 'cm': Q(10), 'm': Q(1000), 'in': Q(127, 5), 'ft': Q(381, 25),
          'micron': Q(1, 1000)}
MASS = {'kg': Q(1), 'g': Q(1, 1000), 'mg': Q(1, 10**6), 'tonne': Q(1000)}
DEFAULT_LENGTH = 'mm'
DEFAULT_MASS = 'kg'

_LENGTH_FIELDS = {
    'lengthMm': 1,
    'minimumDistanceMm': 1,
    'squaredDistanceMm2': 2,
    'areaMm2': 2,
    'volumeMm3': 3,
    'secondMoment': 5,
    'centralSecondMoment': 5,
    'inertiaTensor': 5,
    'centralInertiaTensor': 5,
}
_MASS_FIELDS = {
    'massKg': 1,
    'massInertiaTensorKgMm2': 2,          # mass * length^2
    'centralMassInertiaTensorKgMm2': 2,
}
_POINT_FIELDS = ('centroid', 'closestPoints')
_TENSOR_FIELDS = {'secondMoment', 'centralSecondMoment', 'inertiaTensor', 'centralInertiaTensor',
                  'massInertiaTensorKgMm2', 'centralMassInertiaTensorKgMm2'}


def _factor(spec, table, key, default_name):
    """Return display units per native unit (mm or kg), the unit name and whether requested."""
    value = spec.get(key)
    if value is None:
        return Q(1), default_name, False
    if not isinstance(value, str) or value not in table:
        raise ModelError('INVALID_PARAMETER', f'Unknown {key} unit {value!r}.',
                         path=f'units.{key}', expected=sorted(table))
    return Q(1) / table[value], value, True


def _scaled(value, factor):
    """Exact scalar multiplication without float or rounding."""
    if factor == 0:
        return Q(0)
    if factor == 1:
        return deepcopy(value)
    if isinstance(value, (int, Q)):
        return value * factor
    if isinstance(value, dict) and 'type' not in value and (
            {'constant', 'factor', 'piFactor', 'terms', 'plus'} & value.keys()):
        import affine
        return affine._scaled(value, factor)
    from exact_expr import multiply
    return multiply(value, factor)


def _points(value, factor):
    if isinstance(value, (list, tuple)) and value and all(
            isinstance(point, (list, tuple)) for point in value):
        return [_points(point, factor) for point in value]
    if isinstance(value, (list, tuple)):
        return tuple(_scaled(coordinate, factor) for coordinate in value)
    return _scaled(value, factor)


def _bounds(value, factor):
    if not isinstance(value, dict):
        return _scaled(value, factor)
    result = {}
    for key, item in value.items():
        result[key] = tuple(_scaled(coordinate, factor) for coordinate in item) \
            if key in ('min', 'max') else deepcopy(item)
    return result


def _tensor(value, factor):
    return [[_scaled(entry, factor) for entry in row] for row in value]


def _converted(result, length_name, length_rate, mass_name, mass_rate):
    converted = {}
    for field, power in _LENGTH_FIELDS.items():
        if field in result:
            value = result[field]
            converted[field] = _tensor(value, length_rate ** power) if field in _TENSOR_FIELDS \
                else _scaled(value, length_rate ** power)
    for field, power in _MASS_FIELDS.items():
        if field in result:
            value = result[field]
            factor = mass_rate * length_rate ** power
            converted[field] = _tensor(value, factor) if field in _TENSOR_FIELDS \
                else _scaled(value, factor)
    for field in ('centroid',):
        if field in result:
            converted[field] = _points(result[field], length_rate)
    if 'bounds' in result:
        converted['bounds'] = _bounds(result['bounds'], length_rate)
    if 'closestPoints' in result:
        value = result['closestPoints']
        converted['closestPoints'] = {key: _points(item, length_rate)
                                      for key, item in value.items()}
    if 'densityKgPerM3' in result:
        # kg/m^3 -> massRate * kg / ((1000 mm * lengthRate) / m)^3
        converted['density'] = _scaled(result['densityKgPerM3'],
                                       mass_rate / (1000 * length_rate) ** 3)
    return converted


def convert_measure(result, spec):
    """Attach an exact unit-converted copy of a measure result.

    ``spec`` is {length?: unit, mass?: unit}; at least one conversion must be
    requested. The original millimetre/kilogram fields are left unchanged so
    existing consumers keep their meaning.
    """
    if not isinstance(result, dict):
        raise ModelError('INVALID_PARAMETER', 'Unit conversion expects a measurement object.')
    if not isinstance(spec, dict):
        raise ModelError('INVALID_PARAMETER', 'units must be an object with optional length and mass.',
                         path='units', expected=['length', 'mass'])
    unknown = set(spec) - {'length', 'mass'}
    if unknown:
        raise ModelError('INVALID_PARAMETER', 'Unknown measurement unit kind.',
                         path='units', unexpected=sorted(unknown), expected=['length', 'mass'])
    length_rate, length_name, length_given = _factor(spec, LENGTH, 'length', DEFAULT_LENGTH)
    mass_rate, mass_name, mass_given = _factor(spec, MASS, 'mass', DEFAULT_MASS)
    if not (length_given or mass_given):
        raise ModelError('INVALID_PARAMETER', 'Supply at least one of units.length or units.mass.',
                         path='units', suggestion='For example {"length":"in","mass":"g"}.')
    return {**deepcopy(result),
            'units': {'length': length_name, 'mass': mass_name, 'angle': 'deg', 'exact': True,
                      'displayLengthUnitsPerMillimetre': length_rate,
                      'displayMassUnitsPerKilogram': mass_rate,
                      'note': 'converted is an exact rational or symbolic copy; native fields stay in mm/kg.'},
            'converted': _converted(result, length_name, length_rate, mass_name, mass_rate)}
