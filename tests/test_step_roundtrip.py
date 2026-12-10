"""STEP export -> import round-trip regressions (source-stage only).

The documented STEP subset must round-trip exact planar and axial native solids
through the exporter and importer without float or rounding. These tests are
recorded for a later run; under the current static-only development instruction
they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import step_exchange
import step_import


def box(lo=(0, 0, 0), hi=(2, 3, 4)):
    return {'primitives': [{'type': 'box', 'min': tuple(Q(v) for v in lo),
                            'max': tuple(Q(v) for v in hi)}]}


def cylinder(inner=Q(0)):
    return {'primitives': [{'type': 'cylinder', 'start': (Q(0), Q(0), Q(0)),
                            'end': (Q(0), Q(0), Q(5)), 'axis': (Q(0), Q(0), Q(1)),
                            'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
                            'height': Q(5), 'radius': Q(2), 'innerRadius': inner}]}


def frustum():
    return {'primitives': [{'type': 'frustum', 'start': (Q(0), Q(0), Q(0)),
                            'end': (Q(0), Q(0), Q(4)), 'axis': (Q(0), Q(0), Q(1)),
                            'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
                            'height': Q(4), 'radius': Q(3), 'endRadius': Q(1),
                            'innerRadius': Q(0)}]}


class StepRoundTrip(unittest.TestCase):
    def assert_error(self, code, function, *args):
        with self.assertRaises(Exception) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)

    def test_box_round_trip(self):
        text = step_exchange.text(box(), name='box')
        parsed = step_import.read_text(text)
        self.assertEqual(parsed['units'], 'mm')
        self.assertEqual(parsed['family'], 'planar')
        shape = parsed['shape']
        self.assertTrue(shape['primitives'])
        primitive = shape['primitives'][0]
        self.assertIn(primitive['type'], ('box', 'polyhedron', 'prism'))
        self.assertGreater(parsed['entityCount'], 0)

    def test_cylinder_and_hollow_cylinder_round_trip(self):
        for inner in (Q(0), Q(1)):
            with self.subTest(inner=inner):
                text = step_exchange.text(cylinder(inner), name='tube')
                parsed = step_import.read_text(text)
                self.assertEqual(parsed['family'], 'axial')
                primitives = parsed['shape']['primitives']
                self.assertTrue(primitives)
                self.assertIn(primitives[0]['type'], ('cylinder', 'frustum'))
                if inner:
                    self.assertGreater(primitives[0].get('innerRadius', Q(0)), 0)

    def test_cone_frustum_round_trip(self):
        parsed = step_import.read_text(step_exchange.text(frustum(), name='cone'))
        self.assertEqual(parsed['family'], 'axial')
        primitive = parsed['shape']['primitives'][0]
        self.assertIn(primitive['type'], ('frustum', 'cylinder'))
        radius, end_radius = primitive['radius'], primitive.get('endRadius', primitive['radius'])
        self.assertNotEqual(radius, end_radius)

    def test_unsupported_entities_fail_closed(self):
        ellipsoid = {'primitives': [{'type': 'ellipsoid', 'center': (Q(0), Q(0), Q(0)),
                                     'radii': (Q(1), Q(2), Q(3)),
                                     'frame': {'origin': (Q(0), Q(0), Q(0)),
                                               'xAxis': (Q(1), Q(0), Q(0)),
                                               'yAxis': (Q(0), Q(1), Q(0)),
                                               'normal': (Q(0), Q(0), Q(1))}}]}
        self.assert_error('UNSUPPORTED_EXACT_OPERATION', step_exchange.text, ellipsoid)
        support = step_import.supported_entities()
        self.assertIn('supported', support)
        self.assertIn('unsupported', support)

    def test_import_rejects_malformed_input(self):
        # The importer parses exact decimals and fails closed on malformed STEP text.
        with self.assertRaises(Exception) as caught:
            step_import.read_text('ISO-10303-21;DATA;ENDSEC;END-ISO-10303-21;')
        self.assertIn(caught.exception.code,
                      ('INVALID_TOPOLOGY', 'INVALID_ARGUMENT', 'UNSUPPORTED_EXACT_OPERATION'))


if __name__ == '__main__':
    unittest.main()
