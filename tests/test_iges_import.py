"""Exact IGES 5.3 import tests (source-stage only).

The importer parses the deterministic subset written by iges_exchange and
reconstructs kernel native solids exactly. These tests are recorded for a later
run; under the current static-only development instruction they are not
executed.
"""
import json
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry
import iges_exchange
import iges_import
from sketch import ModelError


def box(lo=(0, 0, 0), hi=(2, 3, 4)):
    return {'primitives': [{'type': 'box', 'min': tuple(Q(v) for v in lo),
                            'max': tuple(Q(v) for v in hi)}]}


def cylinder(inner=Q(0)):
    return {'primitives': [{'type': 'cylinder', 'start': (Q(0), Q(0), Q(0)),
                            'end': (Q(0), Q(0), Q(5)), 'axis': (Q(0), Q(0), Q(1)),
                            'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
                            'height': Q(5), 'radius': Q(2), 'innerRadius': inner}]}


class IgesImport(unittest.TestCase):
    def assert_error(self, code, function, *args):
        with self.assertRaises(ModelError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)

    def test_box_round_trip_preserves_exact_geometry(self):
        text = iges_exchange.text(box((0, 0, 0), (4, 6, 8)), name='box')
        parsed = iges_import.read_text(text)
        self.assertEqual(parsed['units'], 'mm')
        self.assertEqual(parsed['family'], 'planar')
        self.assertGreater(parsed['entityCount'], 0)
        self.assertGreaterEqual(len(parsed['shape']['primitives']), 1)
        self.assertEqual(geometry.measure(parsed['shape'])['volumeMm3'], Q(192))

    def test_cylinder_and_hollow_cylinder_round_trip(self):
        for inner in (Q(0), Q(1)):
            with self.subTest(inner=inner):
                parsed = iges_import.read_text(iges_exchange.text(cylinder(inner), name='tube'))
                self.assertEqual(parsed['family'], 'axial')
                primitive = parsed['shape']['primitives'][0]
                self.assertIn(primitive['type'], ('cylinder', 'frustum'))
                if inner:
                    self.assertGreater(primitive.get('innerRadius', Q(0)), 0)

    def test_describe_support_and_supported_entities_are_json_safe(self):
        support = iges_import.describe_support()
        json.dumps(support)
        self.assertEqual(support['api'], ['read', 'read_text', 'supported_entities', 'describe_support'])
        entities = iges_import.supported_entities()
        json.dumps(entities)
        self.assertIn('supported', entities)
        self.assertIn('unsupported', entities)

    def test_non_iges_and_unsupported_content_fail_closed(self):
        self.assert_error('INVALID_FORMAT', iges_import.read_text, 'not an IGES file')
        with self.assertRaises(ModelError) as caught:
            iges_import.read_text('S      1\n')
        self.assertIn(caught.exception.code, ('INVALID_FORMAT', 'INVALID_TOPOLOGY', 'INVALID_ARGUMENT'))


if __name__ == '__main__':
    unittest.main()
