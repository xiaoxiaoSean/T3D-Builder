"""Exact orthographic visible/hidden projection of planar cell solids (recorded, static-stage only).

Planar solids (box/polyhedron/prism and their unions) project all true boundary
edges with exact self-occlusion intervals; visibility changes split edges and
point-like projected edges are omitted. These tests are recorded for a later
run; under the current static-only development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry
from sketch import BASE, framespec

XY = BASE['XY']
OBLIQUE = framespec({'origin': [0, 0, 0], 'normal': [1, 1, 1], 'xAxis': [1, -1, 0]}, {})
BOX = {'primitives': [{'type': 'box', 'min': (0, 0, 0), 'max': (10, 10, 10)}]}
TWO = {'primitives': [{'type': 'box', 'min': (0, 0, 0), 'max': (2, 2, 2)},
                      {'type': 'box', 'min': (5, 0, 0), 'max': (7, 2, 2)}]}
PRISM = {'primitives': [{'type': 'prism',
                         'frame': {'origin': (Q(0), Q(0), Q(0)), 'xAxis': (Q(1), Q(0), Q(0)),
                                   'yAxis': (Q(0), Q(1), Q(0)), 'normal': (Q(0), Q(0), Q(1))},
                         'height': Q(4), 'polygon': [(Q(0), Q(0)), (Q(5), Q(0)), (Q(1), Q(3))]}]}


def counts(lines):
    return len(lines), sum(1 for line in lines if line['visibility'] == 'visible')


class PlanarProjection(unittest.TestCase):
    def test_box_principal_view_keeps_four_visible_four_hidden_edges(self):
        lines = geometry.projection(BOX, XY)
        self.assertEqual(counts(lines), (8, 4))
        self.assertTrue(all(line['type'] == 'line' for line in lines))

    def test_box_oblique_view_projects_all_twelve_edges(self):
        lines = geometry.projection(BOX, OBLIQUE)
        self.assertEqual(counts(lines), (12, 9))
        self.assertTrue(all(line['start'] != line['end'] for line in lines))

    def test_prism_parallel_and_oblique_views(self):
        self.assertEqual(counts(geometry.projection(PRISM, XY)), (6, 3))
        self.assertEqual(counts(geometry.projection(PRISM, OBLIQUE)), (9, 6))

    def test_two_box_union_projection_has_both_solids(self):
        lines = geometry.projection(TWO, XY)
        self.assertEqual(counts(lines), (16, 8))
        pairs = {(line['start'], line['end'], line['visibility']) for line in lines}
        self.assertIn(((Q(0), Q(0)), (Q(2), Q(0)), 'visible'), pairs)
        self.assertIn(((Q(0), Q(0)), (Q(2), Q(0)), 'hidden'), pairs)

    def test_axial_cylinder_projection_is_unchanged(self):
        cylinder = {'primitives': [{'type': 'cylinder', 'start': (Q(0), Q(0), Q(0)), 'end': (Q(0), Q(0), Q(5)),
                                    'axis': (Q(0), Q(0), Q(1)), 'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
                                    'height': Q(5), 'radius': Q(2), 'innerRadius': Q(0)}]}
        lines = geometry.projection(cylinder, XY)
        self.assertEqual([line['type'] for line in lines], ['circle', 'circle'])
        self.assertEqual([line['visibility'] for line in lines], ['visible', 'hidden'])


if __name__ == '__main__':
    unittest.main()
