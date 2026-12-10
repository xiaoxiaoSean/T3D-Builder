"""Small exact scalar-expression constructors for analytic mass properties.

Nodes retain rationals, pi factors and exact symbolic angles. Products and
quotients cancel structurally identical factors. No numerical evaluation is
performed and no expression is converted to floating point.
"""
from collections import Counter
from copy import deepcopy
import json
from sketch import Q, ModelError, json_exact

_PI = {'piFactor': Q(1)}


def _rational(value):
    return type(value) is int or isinstance(value, Q)


def _key(value):
    return json.dumps(json_exact(value), sort_keys=True, separators=(',', ':'))


def _fraction(value):
    """Split a scalar into a rational coefficient and symbolic factors."""
    if _rational(value):
        return Q(value), [], []
    if isinstance(value, dict) and set(value) == {'piFactor'} and _rational(value['piFactor']):
        return Q(value['piFactor']), [_PI], []
    if isinstance(value, dict) and value.get('type') == 'product':
        coefficient = Q(1)
        numerator, denominator = [], []
        for factor in value['factors']:
            scalar, top, bottom = _fraction(factor)
            coefficient *= scalar
            numerator.extend(top)
            denominator.extend(bottom)
        return coefficient, numerator, denominator
    if isinstance(value, dict) and value.get('type') == 'quotient':
        scalar, top, bottom = _fraction(value['numerator'])
        divisor, divisor_top, divisor_bottom = _fraction(value['denominator'])
        if divisor == 0:
            raise ModelError('INVALID_EXACT_EXPRESSION', 'An exact expression divides by zero.')
        return scalar/divisor, top+divisor_bottom, bottom+divisor_top
    return Q(1), [value], []


def _pack(coefficient, factors):
    if coefficient == 0:
        return Q(0)
    factors = sorted(factors, key=_key)
    if not factors:
        return coefficient
    if len(factors) == 1 and factors[0] == _PI:
        return {'piFactor': coefficient}
    if coefficient != 1:
        factors = [coefficient, *factors]
    if len(factors) == 1:
        return deepcopy(factors[0])
    return {'type': 'product', 'factors': deepcopy(factors)}


def _normalized(coefficient, numerator, denominator):
    if coefficient == 0:
        return Q(0)
    top_counts = Counter(_key(value) for value in numerator)
    bottom_counts = Counter(_key(value) for value in denominator)
    values = {_key(value): value for value in numerator+denominator}
    for key in top_counts.keys() & bottom_counts.keys():
        common = min(top_counts[key], bottom_counts[key])
        top_counts[key] -= common
        bottom_counts[key] -= common
    top = [values[key] for key in sorted(top_counts) for _ in range(top_counts[key])]
    bottom = [values[key] for key in sorted(bottom_counts) for _ in range(bottom_counts[key])]
    result = _pack(coefficient, top)
    if not bottom:
        return result
    return {'type': 'quotient', 'numerator': result, 'denominator': _pack(Q(1), bottom)}


def multiply(*values):
    coefficient = Q(1)
    numerator, denominator = [], []
    for value in values:
        scalar, top, bottom = _fraction(value)
        coefficient *= scalar
        numerator.extend(top)
        denominator.extend(bottom)
    return _normalized(coefficient, numerator, denominator)


def divide(numerator, denominator):
    coefficient, top, bottom = _fraction(numerator)
    divisor, divisor_top, divisor_bottom = _fraction(denominator)
    if divisor == 0:
        raise ModelError('INVALID_EXACT_EXPRESSION', 'An exact expression divides by zero.')
    return _normalized(coefficient/divisor, top+divisor_bottom, bottom+divisor_top)


def add(*values):
    pending = list(values)
    groups = {}
    while pending:
        value = pending.pop()
        if isinstance(value, dict) and value.get('type') == 'sum':
            pending.extend(value['terms'])
            continue
        coefficient, top, bottom = _fraction(value)
        if coefficient == 0:
            continue
        base = _normalized(Q(1), top, bottom)
        key = _key(base)
        if key not in groups:
            groups[key] = [Q(0), base]
        groups[key][0] += coefficient
    terms = [multiply(coefficient, base) for key, (coefficient, base) in sorted(groups.items())
             if coefficient != 0]
    if not terms:
        return Q(0)
    if len(terms) == 1:
        return terms[0]
    return {'type': 'sum', 'terms': terms}
