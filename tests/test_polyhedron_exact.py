"""Exact integer-coordinate preservation in polyhedron clipping and boundary output (recorded).

Python int/int division silently produces floats; polyhedron.volume, clip and
boundary must keep exact rationals even when primitive coordinates are plain
integers. These tests are recorded for a later run; under the current
static-only development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import polyhedron as ph

BOX = {'type': 'box', 'min': (0, 0, 0), 'max': (6, 2, 2)}


def cells(*boxes):
    return [cell for box in boxes for cell in ph.from_primitive(box)]


class PolyhedronExactness(unittest.TestCase):
    def test_volume_of_integer_polyhedron_is_rational(self):
        value = ph.volume(cells(BOX)[0])
        self.assertIsInstance(value, Q)
        self.assertEqual(value, Q(24))

    def test_clip_of_integer_polyhedron_has_rational_coordinates(self):
        clipped = ph.clip(cells(BOX)[0], (Q(1), Q(0), Q(0)), Q(2))
        self.assertIsNotNone(clipped)
        points = [point for face in clipped['faces'] for point in face]
        self.assertTrue(all(isinstance(coordinate, Q) for point in points for coordinate in point))
        self.assertEqual(ph.volume(clipped), Q(8))

    def test_boundary_of_adjacent_integer_boxes_is_exact(self):
        first = {'type': 'box', 'min': (0, 0, 0), 'max': (2, 2, 2)}
        second = {'type': 'box', 'min': (2, 0, 0), 'max': (4, 2, 2)}
        faces = ph.boundary(cells(first, second))
        points = [point for face in faces for point in face]
        self.assertTrue(points)
        self.assertTrue(all(isinstance(coordinate, Q) for point in points for coordinate in point))
        self.assertEqual(sum(ph.volume(cell) for cell in ph.from_primitive(second)), Q(8))


if __name__ == '__main__':
    unittest.main()
