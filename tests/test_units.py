"""Exact measurement unit-conversion regressions (source-stage only).

Conversion factors are exact rationals; converted values keep fractions, pi
factors and exact symbolic nodes. These tests are recorded for a later run;
under the current static-only development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import units
from sketch import ModelError


class ExactUnits(unittest.TestCase):
    def result(self):
        return {
            'volumeMm3': {'piFactor': Q(40)},
            'areaMm2': Q(6),
            'centroid': (Q(1), Q(2), Q(3)),
            'bounds': {'min': (Q(-1), Q(0), Q(0)), 'max': (Q(1), Q(1), Q(1))},
            'secondMoment': [[Q(1), Q(0), Q(0)], [Q(0), Q(2), Q(0)], [Q(0), Q(0), Q(3)]],
            'massKg': Q(1, 2),
            'densityKgPerM3': Q(7850),
        }

    def assert_error(self, code, function, *args):
        with self.assertRaises(ModelError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)

    def test_length_powers_and_points_convert_exactly(self):
        source = self.result()
        converted = units.convert_measure(source, {'length': 'in'})
        self.assertEqual(converted['units']['length'], 'in')
        self.assertEqual(converted['units']['displayLengthUnitsPerMillimetre'], Q(5, 127))
        rate = Q(5, 127)  # inches per millimetre
        values = converted['converted']
        self.assertEqual(values['volumeMm3'], {'piFactor': Q(40) * rate ** 3})
        self.assertEqual(values['areaMm2'], Q(6) * rate ** 2)
        self.assertEqual(values['centroid'], (rate, 2 * rate, 3 * rate))
        self.assertEqual(values['bounds']['min'], (-rate, Q(0), Q(0)))
        self.assertEqual(values['bounds']['max'], (rate, rate, rate))
        self.assertEqual(values['secondMoment'][0][0], Q(1) * rate ** 5)
        self.assertEqual(values['secondMoment'][1][1], Q(2) * rate ** 5)

    def test_mass_and_density_convert_exactly(self):
        converted = units.convert_measure(self.result(), {'length': 'm', 'mass': 'g'})
        values = converted['converted']
        self.assertEqual(converted['units']['mass'], 'g')
        self.assertEqual(converted['units']['displayMassUnitsPerKilogram'], Q(1000))
        self.assertEqual(values['massKg'], Q(500))
        self.assertEqual(values['density'], Q(7850) * 1000)

    def test_native_result_is_not_mutated(self):
        source = self.result()
        units.convert_measure(source, {'length': 'cm'})
        self.assertEqual(source['volumeMm3'], {'piFactor': Q(40)})
        self.assertEqual(source['centroid'], (Q(1), Q(2), Q(3)))
        self.assertNotIn('units', source)
        self.assertNotIn('converted', source)

    def test_invalid_unit_requests_fail_closed(self):
        self.assert_error('INVALID_PARAMETER', units.convert_measure, self.result(), {'length': 'mile'})
        self.assert_error('INVALID_PARAMETER', units.convert_measure, self.result(), {'mass': 'lb'})
        self.assert_error('INVALID_PARAMETER', units.convert_measure, self.result(), {})
        self.assert_error('INVALID_PARAMETER', units.convert_measure, self.result(), {'angle': 'rad'})
        self.assert_error('INVALID_PARAMETER', units.convert_measure, [], {'length': 'mm'})


if __name__ == '__main__':
    unittest.main()
