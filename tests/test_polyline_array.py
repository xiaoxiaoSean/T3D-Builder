"""Exact arc-length polyline arrays (recorded, static-stage only).

`array_geometry` with kind=along_polyline places copies at exact arc-length
distances along a rational-length polyline, optionally rotating each copy so a
source align axis follows the outgoing path tangent. These tests are recorded
for a later run; under the current static-only development instruction they are
not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry_array
from sketch import ModelError

BOX = {'primitives': [{'type': 'box', 'min': (Q(0), Q(0), Q(0)), 'max': (Q(1), Q(1), Q(1))}]}
BUILT = {'nodes': {'src': {'shape': BOX}}, 'parameters': {}}


def expand(**spec):
    return geometry_array.expand({'sourceId': 'src', 'idPrefix': 'arr', **spec}, BUILT, [])


class PolylineArray(unittest.TestCase):
    def test_exact_arc_length_translations(self):
        operations = expand(kind='along_polyline', pathPoints=[[0, 0, 0], [10, 0, 0], [10, 10, 0]],
                            count=4, spacingMm=5, anchor=[0, 0, 0])
        translations = [tuple(Q(value) for value in op['args']['spec']['translation']) for op in operations]
        self.assertEqual(translations, [(Q(5), Q(0), Q(0)), (Q(10), Q(0), Q(0)), (Q(10), Q(5), Q(0))])
        self.assertTrue(all('matrix' not in op['args']['spec'] for op in operations))

    def test_tangent_orientation_follows_outgoing_segment(self):
        operations = expand(kind='along_polyline', pathPoints=[[0, 0, 0], [5, 0, 0], [5, 5, 0]],
                            count=3, orientation='tangent', alignAxis=[1, 0, 0], anchor=[0, 0, 0])
        second = operations[1]['args']['spec']
        matrix = [[Q(value) for value in row] for row in second['matrix']]
        aligned = tuple(matrix[row][0] for row in range(3))
        self.assertEqual(aligned, (Q(0), Q(1), Q(0)))
        self.assertEqual(tuple(Q(value) for value in second['translation']), (Q(5), Q(5), Q(0)))

    def test_anchor_and_even_distribution(self):
        operations = expand(kind='along_polyline', pathPoints=[[0, 0, 0], [8, 0, 0]],
                            count=3, anchor=[0, 0, 0])
        translations = [tuple(Q(value) for value in op['args']['spec']['translation']) for op in operations]
        self.assertEqual(translations, [(Q(4), Q(0), Q(0)), (Q(8), Q(0), Q(0))])

    def test_irrational_segment_and_overrun_fail_closed(self):
        with self.assertRaises(ModelError) as caught:
            expand(kind='along_polyline', pathPoints=[[0, 0, 0], [1, 1, 0]], count=2)
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')
        with self.assertRaises(ModelError) as caught:
            expand(kind='along_polyline', pathPoints=[[0, 0, 0], [5, 0, 0]], count=3, spacingMm=4)
        self.assertEqual(caught.exception.code, 'INVALID_PARAMETER')
        with self.assertRaises(ModelError) as caught:
            expand(kind='along_polyline', pathPoints=[[0, 0, 0], [5, 0, 0]], count=3, orientation='twist')
        self.assertEqual(caught.exception.code, 'INVALID_PATTERN')


if __name__ == '__main__':
    unittest.main()
