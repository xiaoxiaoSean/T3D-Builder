"""Exact constant-thickness shelling of convex straight-sided prisms (recorded, static-stage only).

A single convex prism is rebuilt from its exact convex-cell boundary, inward
offset planes are intersected for the cavity and the cavity is subtracted.
Non-convex prisms, curved solids and walls that consume the interior fail
closed. These tests are recorded for a later run; under the current static-only
development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry
from sketch import ModelError

XY = {'origin': (Q(0), Q(0), Q(0)), 'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)), 'normal': (Q(0), Q(0), Q(1))}


def prism(polygon, height):
    return {'primitives': [{'type': 'prism', 'frame': XY, 'height': Q(height),
                            'polygon': [(Q(x), Q(y)) for x, y in polygon]}]}


def shell(shape, thickness):
    return geometry.feature('shell_body', {'bodyId': 'p', 'thickness': thickness},
                            {'p': {'shape': shape}}, {})


class ShellPrism(unittest.TestCase):
    def test_right_triangle_prism_shell_volume_is_exact(self):
        # 6-8-10 profile: inradius 2, so a 1 mm wall scales the inner triangle by 1/2.
        # Inner area 6, inner height 4 -> cavity 24; 144 - 24 = 120.
        result = shell(prism([(0, 0), (6, 0), (0, 8)], 6), 1)
        self.assertTrue(all(part['type'] == 'polyhedron' for part in result['primitives']))
        measured = geometry.measure(result)
        self.assertEqual(measured['volumeMm3'], Q(120))
        self.assertEqual(measured['bounds']['min'], (Q(0), Q(0), Q(0)))
        self.assertEqual(measured['bounds']['max'], (Q(6), Q(8), Q(6)))

    def test_box_shelling_behavior_is_unchanged(self):
        box = {'primitives': [{'type': 'box', 'min': (0, 0, 0), 'max': (10, 10, 10)}]}
        self.assertEqual(geometry.measure(shell(box, 1))['volumeMm3'], Q(488))

    def test_excessive_thickness_reports_no_cavity(self):
        with self.assertRaises(ModelError) as caught:
            shell(prism([(0, 0), (6, 0), (0, 8)], 6), 2)
        self.assertEqual(caught.exception.code, 'NO_CAVITY')

    def test_concave_prism_shelling_fails_closed(self):
        concave = prism([(0, 0), (6, 0), (6, 2), (2, 2), (2, 6), (0, 6)], 4)
        with self.assertRaises(ModelError) as caught:
            shell(concave, 1)
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')

    def test_curved_body_is_still_rejected(self):
        capsule = {'primitives': [{'type': 'capsule', 'start': (Q(0), Q(0), Q(0)), 'end': (Q(0), Q(0), Q(10)),
                                   'axis': (Q(0), Q(0), Q(1)), 'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
                                   'height': Q(10), 'radius': Q(2), 'halfLength': Q(3)}]}
        with self.assertRaises(ModelError) as caught:
            shell(capsule, 1)
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')


if __name__ == '__main__':
    unittest.main()
