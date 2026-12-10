"""Exact STEP export regressions (source-stage only).

The exporter writes ISO 10303-21 AP214 B-reps for supported planar and axial
native solids with millimetre units and exact terminating-decimal coordinates.
These tests are recorded for a later run; under the current static-only
development instruction they are not executed.
"""
import pathlib
import re
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import step_exchange


def box(lo=(0, 0, 0), hi=(2, 3, 4)):
    return {'primitives': [{'type': 'box', 'min': tuple(Q(v) for v in lo),
                            'max': tuple(Q(v) for v in hi)}]}


def cylinder(inner=Q(0)):
    return {'primitives': [{'type': 'cylinder', 'start': (Q(0), Q(0), Q(0)),
                            'end': (Q(0), Q(0), Q(5)), 'axis': (Q(0), Q(0), Q(1)),
                            'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
                            'height': Q(5), 'radius': Q(2), 'innerRadius': inner}]}


class StepExport(unittest.TestCase):
    def assert_error(self, code, function, *args):
        with self.assertRaises(Exception) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)

    def test_box_export_is_deterministic_and_well_formed(self):
        first = step_exchange.text(box(), name='box')
        second = step_exchange.text(box(), name='box')
        self.assertEqual(first, second)
        self.assertTrue(first.startswith('ISO-10303-21;'))
        self.assertTrue(first.endswith('END-ISO-10303-21;'))
        self.assertIn('MANIFOLD_SOLID_BREP', first)
        self.assertIn('ADVANCED_BREP_SHAPE_REPRESENTATION', first)
        self.assertIn('SI_UNIT(.MILLI.,.METRE.)', first)
        self.assertIn('CARTESIAN_POINT', first)
        defined = set(re.findall(r'^#(\d+)=', first, re.M))
        referenced = set(re.findall(r'#(\d+)', first)) - defined
        self.assertEqual(referenced, set())
        self.assertTrue(first.isascii())

    def test_cylinder_and_hollow_cylinder_export_analytic_surfaces(self):
        solid = step_exchange.text(cylinder(), name='cyl')
        self.assertIn('CYLINDRICAL_SURFACE', solid)
        hollow = step_exchange.text(cylinder(Q(1)), name='tube')
        self.assertIn('CYLINDRICAL_SURFACE', hollow)
        self.assertGreater(len(hollow), len(solid))

    def test_unsupported_families_fail_explicitly(self):
        ellipsoid = {'primitives': [{'type': 'ellipsoid', 'center': (Q(0), Q(0), Q(0)),
                                     'radii': (Q(1), Q(2), Q(3)),
                                     'frame': {'origin': (Q(0), Q(0), Q(0)),
                                               'xAxis': (Q(1), Q(0), Q(0)),
                                               'yAxis': (Q(0), Q(1), Q(0)),
                                               'normal': (Q(0), Q(0), Q(1))}}]}
        self.assert_error('UNSUPPORTED_EXACT_OPERATION', step_exchange.text, ellipsoid)
        self.assertFalse(step_exchange.supported(ellipsoid))
        self.assertTrue(step_exchange.supported(box()))

    def test_non_terminating_coordinates_are_rejected_not_rounded(self):
        self.assert_error('UNSUPPORTED_EXACT_OPERATION', step_exchange.text,
                          box((Q(1, 3), Q(0), Q(0)), (Q(2), Q(3), Q(4))))
        # Terminating decimal coordinates are accepted exactly.
        text = step_exchange.text(box((Q(1, 4), Q(0), Q(0)), (Q(2), Q(3), Q(4))), name='exact')
        self.assertIn('0.25', text)
        self.assertNotIn('0.333', text)

    def test_assembly_coordinate_rigid_transform_export(self):
        import geometry
        frame = {'origin': (Q(10), Q(0), Q(0)),
                 'xAxis': (Q(3, 5), Q(4, 5), Q(0)),
                 'yAxis': (Q(-4, 5), Q(3, 5), Q(0)),
                 'normal': (Q(0), Q(0), Q(1))}
        placed = geometry.rigid_shape(box(), frame)
        self.assertEqual(len(placed['primitives']), 1)
        self.assertEqual(placed['primitives'][0]['type'], 'polyhedron')
        text = step_exchange.text(placed, name='placed')
        self.assertIn('MANIFOLD_SOLID_BREP', text)
        self.assertNotEqual(text, step_exchange.text(box(), name='placed'))
        axial = geometry.rigid_shape(cylinder(), frame)
        self.assertEqual(axial['primitives'][0]['type'], 'cylinder')
        self.assertEqual(axial['primitives'][0]['start'], (Q(10), Q(0), Q(0)))


if __name__ == '__main__':
    unittest.main()
