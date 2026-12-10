"""Body splitting by a datum plane or by another planar solid (source-stage only).

The tool-based split intersects/subtracts exact planar cells directly, so it
stays exact and only consumes the source body. These tests are recorded for a
later run; under the current static-only development instruction they are not
executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry
from sketch import ModelError


def box(lo, hi):
    return {'primitives': [{'type': 'box', 'min': tuple(Q(v) for v in lo),
                            'max': tuple(Q(v) for v in hi)}]}


def split(body, tool, keep):
    nodes = {'body': {'shape': body}, 'tool': {'shape': tool}}
    return geometry.feature('split_body', {'bodyId': 'body', 'toolId': 'tool', 'keep': keep}, nodes, {})


class BodySplitting(unittest.TestCase):
    def test_inside_keeps_the_exact_intersection(self):
        result = split(box((0, 0, 0), (4, 4, 4)), box((1, 1, -1), (3, 3, 2)), 'inside')
        self.assertEqual(geometry.measure(result)['volumeMm3'], Q(8))

    def test_outside_subtracts_the_tool_and_preserves_it(self):
        result = split(box((0, 0, 0), (4, 4, 4)), box((1, 1, -1), (3, 3, 2)), 'outside')
        self.assertEqual(geometry.measure(result)['volumeMm3'], Q(56))

    def test_invalid_keep_and_empty_results_fail_closed(self):
        with self.assertRaises(ModelError) as caught:
            split(box((0, 0, 0), (4, 4, 4)), box((1, 1, 1), (2, 2, 2)), 'positive')
        self.assertEqual(caught.exception.code, 'INVALID_PARAMETER')
        with self.assertRaises(ModelError) as caught:
            split(box((0, 0, 0), (1, 1, 1)), box((5, 5, 5), (6, 6, 6)), 'inside')
        self.assertEqual(caught.exception.code, 'NO_SOLID')

    def test_mixed_families_fail_closed(self):
        curved = {'primitives': [{'type': 'ellipsoid', 'center': (Q(0), Q(0), Q(0)),
                                  'radii': (Q(1), Q(2), Q(3)),
                                  'frame': {'origin': (Q(0), Q(0), Q(0)),
                                            'xAxis': (Q(1), Q(0), Q(0)),
                                            'yAxis': (Q(0), Q(1), Q(0)),
                                            'normal': (Q(0), Q(0), Q(1))}}]}
        with self.assertRaises(ModelError) as caught:
            split(box((0, 0, 0), (1, 1, 1)), curved, 'inside')
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')


if __name__ == '__main__':
    unittest.main()
