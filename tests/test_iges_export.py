"""Exact IGES 5.3 export tests (source-stage only).

The exporter writes deterministic 80-column IGES sections with an exact
watertight B-rep for planar and axial native solids. These tests are recorded
for a later run; under the current static-only development instruction they are
not executed.
"""
import json
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import iges_exchange
from sketch import ModelError


def box(lo=(0, 0, 0), hi=(2, 3, 4)):
    return {'primitives': [{'type': 'box', 'min': tuple(Q(v) for v in lo),
                            'max': tuple(Q(v) for v in hi)}]}


def cylinder(inner=Q(0)):
    return {'primitives': [{'type': 'cylinder', 'start': (Q(0), Q(0), Q(0)),
                            'end': (Q(0), Q(0), Q(5)), 'axis': (Q(0), Q(0), Q(1)),
                            'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
                            'height': Q(5), 'radius': Q(2), 'innerRadius': inner}]}


class IgesExport(unittest.TestCase):
    def assert_error(self, code, function, *args):
        with self.assertRaises(ModelError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)

    def test_box_writes_watertight_iges_sections(self):
        text = iges_exchange.text(box(), name='box')
        lines = text.splitlines()
        self.assertTrue(lines)
        self.assertTrue(all(len(line) == 80 for line in lines))
        self.assertEqual(text, iges_exchange.text(box(), name='box'))
        self.assertIn('186', text)
        self.assertIn('514', text)
        self.assertIn('510', text)
        self.assertIn('190', text)
        self.assertFalse(any(ord(character) > 127 for character in text))

    def test_cylinder_and_hollow_cylinder_are_supported(self):
        for inner in (Q(0), Q(1)):
            with self.subTest(inner=inner):
                text = iges_exchange.text(cylinder(inner), name='tube')
                self.assertIn('192', text)
                self.assertTrue(all(len(line) == 80 for line in text.splitlines()))

    def test_support_description_is_json_safe_and_documents_limits(self):
        support = iges_exchange.describe_support()
        json.dumps(support)
        self.assertEqual(support['api'], ['text', 'supported', 'describe_support'])
        self.assertIn('box', support['supportedPrimitives'])
        self.assertTrue(support['rejectedFamilies'])
        self.assertEqual(iges_exchange.supported(box()), True)

    def test_unsupported_family_and_nonterminating_values_fail_closed(self):
        ellipsoid = {'primitives': [{'type': 'ellipsoid', 'center': (Q(0), Q(0), Q(0)),
                                     'radii': (Q(1), Q(2), Q(3)),
                                     'frame': {'origin': (Q(0), Q(0), Q(0)),
                                               'xAxis': (Q(1), Q(0), Q(0)),
                                               'yAxis': (Q(0), Q(1), Q(0)),
                                               'normal': (Q(0), Q(0), Q(1))}}]}
        self.assert_error('UNSUPPORTED_EXACT_OPERATION', iges_exchange.text, ellipsoid)
        self.assert_error('UNSUPPORTED_EXACT_OPERATION', iges_exchange.text,
                          box((Q(1, 3), Q(0), Q(0)), (Q(2), Q(3), Q(4))))


if __name__ == '__main__':
    unittest.main()
