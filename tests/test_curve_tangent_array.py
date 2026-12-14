"""Exact tangent-aligned curve arrays (recorded, static-stage only).

`array_geometry` with kind=along_curve and orientation=tangent evaluates the
curve tangent at each sampled parameter, normalizes it onto the rational unit
sphere and builds an exact rotation mapping alignAxis onto that tangent. These
tests are recorded for a later run; under the current static-only development
instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry_array
import spatial_curve
from sketch import ModelError

BOX = {'primitives': [{'type': 'box', 'min': (Q(0), Q(0), Q(0)), 'max': (Q(1), Q(1), Q(1))}]}


def built(curve):
    return {'nodes': {'src': {'shape': BOX}, 'path': {'curve': curve}}, 'parameters': {}}


def expand(spec, curve):
    return geometry_array.expand({'sourceId': 'src', 'idPrefix': 'arr', 'kind': 'along_curve',
                                  'curveId': 'path', **spec}, built(curve), [])


class CurveTangentArray(unittest.TestCase):
    def test_straight_curve_tangent_maps_align_axis_exactly(self):
        curve = spatial_curve.make({'type': 'bezier', 'controlPoints': [[0, 0, 0], [0, 0, 10]]}, {})
        operations = expand({'count': 3, 'orientation': 'tangent', 'alignAxis': [1, 0, 0]}, curve)
        matrix = [[Q(value) for value in row] for row in operations[0]['args']['spec']['matrix']]
        self.assertEqual(tuple(matrix[row][0] for row in range(3)), (Q(0), Q(0), Q(1)))
        self.assertEqual(operations[0]['args']['spec']['translation'], ['0', '0', '0'])
        self.assertIn('curvePlacement', operations[0]['args']['spec'])

    def test_quadratic_curve_tangent_changes_with_parameter(self):
        curve = spatial_curve.make({'type': 'bezier', 'controlPoints': [[0, 0, 0], [5, 0, 0], [5, 5, 0]]}, {})
        operations = expand({'count': 3, 'orientation': 'tangent', 'alignAxis': [1, 0, 0]}, curve)
        middle = [[Q(value) for value in row] for row in operations[0]['args']['spec']['matrix']]
        end = [[Q(value) for value in row] for row in operations[1]['args']['spec']['matrix']]
        self.assertEqual(tuple(end[row][0] for row in range(3)), (Q(0), Q(1), Q(0)))
        self.assertNotEqual(middle, end)
        self.assertEqual(middle[0][0], middle[1][0])
        self.assertEqual(middle[2][0], 0)

    def test_fixed_orientation_keeps_parametric_placement_only(self):
        curve = spatial_curve.make({'type': 'bezier', 'controlPoints': [[0, 0, 0], [10, 0, 0]]}, {})
        operations = expand({'count': 3}, curve)
        self.assertEqual(set(operations[0]['args']['spec']), {'curvePlacement', 'sourceId'})

    def test_invalid_orientation_is_rejected(self):
        curve = spatial_curve.make({'type': 'bezier', 'controlPoints': [[0, 0, 0], [10, 0, 0]]}, {})
        with self.assertRaises(ModelError) as caught:
            expand({'count': 3, 'orientation': 'twist'}, curve)
        self.assertEqual(caught.exception.code, 'INVALID_PATTERN')


if __name__ == '__main__':
    unittest.main()
