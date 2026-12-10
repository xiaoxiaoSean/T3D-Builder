"""Native topology of rigidly transformed affine solids (source-stage only).

A proper-rotation affine solid is expanded back into plain planar/axial native
primitives so topology queries, edge selection and downstream exact operations
keep working on placed or transformed bodies. Scaling, shear and mirror
transformations stay explicitly unsupported. These tests are recorded for a
later run; under the current static-only development instruction they are not
executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import affine
import native_topology
from sketch import ModelError

IDENTITY = [[Q(1), Q(0), Q(0)], [Q(0), Q(1), Q(0)], [Q(0), Q(0), Q(1)]]
QUARTER = [[Q(0), Q(-1), Q(0)], [Q(1), Q(0), Q(0)], [Q(0), Q(0), Q(1)]]
MIRROR = [[Q(-1), Q(0), Q(0)], [Q(0), Q(1), Q(0)], [Q(0), Q(0), Q(1)]]


def box():
    return {'primitives': [{'type': 'box', 'min': (Q(0), Q(0), Q(0)),
                            'max': (Q(2), Q(3), Q(4))}]}


def cylinder():
    return {'primitives': [{'type': 'cylinder', 'start': (Q(0), Q(0), Q(0)),
                            'end': (Q(0), Q(0), Q(5)), 'axis': (Q(0), Q(0), Q(1)),
                            'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
                            'height': Q(5), 'radius': Q(2), 'innerRadius': Q(0)}]}


class AffineTopology(unittest.TestCase):
    def assert_error(self, code, function, *args):
        with self.assertRaises(ModelError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)

    def test_rotated_box_exposes_expanded_planar_topology(self):
        placed = affine.make(box(), {'matrix': QUARTER, 'translation': [Q(10), Q(0), Q(0)]}, {})
        topology = native_topology.describe(placed, 'body')
        self.assertEqual(len(topology['faces']), 6)
        self.assertEqual(len(topology['edges']), 12)
        self.assertEqual(len(topology['vertices']), 8)
        self.assertTrue(all(edge['geometry']['type'] == 'line' for edge in topology['edges']))
        # Every edge is used by exactly two faces (closed solid).
        self.assertTrue(all(len(edge['faceIds']) == 2 for edge in topology['edges']))

    def test_rotated_or_translated_cylinder_exposes_analytic_topology(self):
        for matrix in (IDENTITY, QUARTER):
            with self.subTest(matrix=matrix):
                placed = affine.make(cylinder(), {'matrix': matrix, 'translation': [Q(0), Q(5), Q(0)]}, {})
                topology = native_topology.describe(placed, 'body')
                self.assertEqual(len(topology['faces']), 3)
                self.assertEqual(len(topology['edges']), 2)
                self.assertTrue(all(edge['geometry']['type'] == 'circle' for edge in topology['edges']))

    def test_scaled_sheared_and_mirrored_affine_solids_fail_closed(self):
        scaled = affine.make(box(), {'matrix': IDENTITY, 'scale': [Q(2), Q(1), Q(1)]}, {})
        self.assert_error('UNSUPPORTED_EXACT_OPERATION', native_topology.describe, scaled, 'body')
        sheared = affine.make(box(), {'matrix': [[Q(1), Q(0), Q(0)], [Q(0), Q(1), Q(0)], [Q(1), Q(0), Q(1)]]}, {})
        self.assert_error('UNSUPPORTED_EXACT_OPERATION', native_topology.describe, sheared, 'body')
        mirrored = affine.make(box(), {'matrix': MIRROR}, {})
        self.assert_error('UNSUPPORTED_EXACT_OPERATION', native_topology.describe, mirrored, 'body')

    def test_mixed_affine_and_direct_primitives_fail_closed(self):
        mixed = {'primitives': [affine.make(box(), {'matrix': IDENTITY}, {})['primitives'][0],
                                {'type': 'box', 'min': (Q(5), Q(0), Q(0)), 'max': (Q(6), Q(1), Q(1))}]}
        self.assert_error('UNSUPPORTED_EXACT_OPERATION', native_topology.describe, mixed, 'body')


if __name__ == '__main__':
    unittest.main()
