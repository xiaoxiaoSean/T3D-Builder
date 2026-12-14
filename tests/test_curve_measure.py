"""Exact spatial-curve length measurement (recorded, static-stage only).

Degree-1 rational NURBS are straight on every knot span and report an exact
piecewise-linear length; higher-degree curves report an exact chord lower bound
and control-polygon upper-bound terms instead of a floating arc length. These
tests are recorded for a later run; under the current static-only development
instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import worker


def session(spec):
    return worker.Session({'format': 't3bp', 'version': 1, 'units': 'mm', 'fdmFriendly': True, 'parameters': {},
                           'features': [{'id': 'curve', 'type': 'spatial_curve', 'name': 'Curve', 'spec': spec}]})


def square():
    return session({'type': 'nurbs', 'degree': 1,
                    'controlPoints': [[0, 0, 0], [3, 0, 0], [3, 4, 0], [0, 4, 0], [0, 0, 0]],
                    'knots': [0, 0, 1, 2, 3, 4, 4]})


class CurveMeasure(unittest.TestCase):
    def test_closed_polyline_has_exact_rational_length(self):
        model = square()
        measured = model.apply('measure', {'bodyId': 'curve'})
        self.assertEqual(measured['lengthStatus'], 'exact_rational')
        self.assertEqual(measured['lengthMm'], Q(14))
        self.assertEqual(measured['segmentCount'], 4)
        self.assertTrue(measured['closed'])
        inspected = model.apply('inspect_geometry', {'id': 'curve'})
        self.assertEqual(inspected['lengthMm'], Q(14))
        self.assertEqual(inspected['lengthStatus'], 'exact_rational')

    def test_irrational_segments_report_exact_radical_terms(self):
        model = session({'type': 'nurbs', 'degree': 1,
                         'controlPoints': [[0, 0, 0], [1, 1, 0], [1, 1, 3]],
                         'knots': [0, 0, 1, 2, 2]})
        measured = model.apply('measure', {'bodyId': 'curve'})
        self.assertEqual(measured['lengthStatus'], 'exact_sum_of_radicals')
        self.assertNotIn('lengthMm', measured)
        terms = measured['lengthTermsMm']
        self.assertEqual(len(terms), 2)
        self.assertEqual(terms[0]['lengthMm'], {'sqrt': Q(2)})
        self.assertEqual(terms[0]['lengthSquaredMm2'], Q(2))
        self.assertEqual(terms[1]['lengthMm'], Q(3))

    def test_nonlinear_curve_reports_exact_bounds(self):
        model = session({'type': 'bezier', 'controlPoints': [[0, 0, 0], [3, 6, 0], [6, 0, 0]]})
        measured = model.apply('measure', {'bodyId': 'curve'})
        self.assertEqual(measured['lengthStatus'], 'bounded_arc_length')
        self.assertEqual(measured['chordLengthMm'], Q(6))
        self.assertNotIn('lengthMm', measured)
        self.assertEqual(measured['controlPolygonLengthTermsMm'],
                         [{'start': (Q(0), Q(0), Q(0)), 'end': (Q(3), Q(6), Q(0)),
                           'lengthSquaredMm2': Q(45), 'lengthMm': {'sqrt': Q(45)}},
                          {'start': (Q(3), Q(6), Q(0)), 'end': (Q(6), Q(0), Q(0)),
                           'lengthSquaredMm2': Q(45), 'lengthMm': {'sqrt': Q(45)}}])

    def test_units_convert_rational_curve_length(self):
        model = square()
        measured = model.apply('measure', {'bodyId': 'curve', 'units': {'length': 'in'}})
        self.assertEqual(measured['converted']['lengthMm'], Q(70, 127))
        self.assertEqual(measured['units']['length'], 'in')


if __name__ == '__main__':
    unittest.main()
