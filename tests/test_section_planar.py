"""Exact plane sections of planar cell unions and oblique prisms (recorded, static-stage only).

Multi-cell planar solids and oblique prism sections use the exact union
boundary from ``polyhedron.boundary``; each convex boundary polygon contributes
at most one exact segment, coplanar faces contribute their boundary edges and
isolated contacts are reported separately. These tests are recorded for a later
run; under the current static-only development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry
from sketch import ModelError

XY = {'origin': (Q(0), Q(0), Q(0)), 'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)), 'normal': (Q(0), Q(0), Q(1))}


def frame(origin, normal, x_axis, y_axis):
    return {'origin': tuple(Q(value) for value in origin), 'normal': tuple(Q(value) for value in normal),
            'xAxis': tuple(Q(value) for value in x_axis), 'yAxis': tuple(Q(value) for value in y_axis)}


def two_boxes():
    return {'primitives': [{'type': 'box', 'min': (0, 0, 0), 'max': (2, 2, 2)},
                           {'type': 'box', 'min': (5, 0, 0), 'max': (7, 2, 2)}]}


def prism():
    return {'primitives': [{'type': 'prism', 'frame': XY, 'height': Q(4),
                            'polygon': [(Q(0), Q(0)), (Q(5), Q(0)), (Q(1), Q(3))]}]}


class PlanarSections(unittest.TestCase):
    def test_union_crossing_both_boxes(self):
        result = geometry.section_body(two_boxes(), frame([0, 0, 1], [0, 0, 1], [1, 0, 0], [0, 1, 0]))
        self.assertEqual(len(result['curves']), 8)
        self.assertEqual(result['coplanar'], [])
        self.assertEqual(result['points'], [])

    def test_union_crossing_one_box(self):
        result = geometry.section_body(two_boxes(), frame([1, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]))
        self.assertEqual(len(result['curves']), 4)

    def test_union_coincident_bottom_faces_report_coplanar_edges(self):
        result = geometry.section_body(two_boxes(), frame([0, 0, 0], [0, 0, 1], [1, 0, 0], [0, 1, 0]))
        self.assertEqual(len(result['coplanar']), 8)
        self.assertEqual(result['points'], [])

    def test_oblique_prism_section_is_exact_rectangle(self):
        result = geometry.section_body(prism(), frame([0, 1, 0], [0, 1, 0], [1, 0, 0], [0, 0, 1]))
        self.assertEqual(len(result['curves']), 4)
        endpoints = {(line['start'], line['end']) for line in result['curves']}
        self.assertIn(((Q(1, 3), Q(0)), (Q(1, 3), Q(4))), endpoints)
        self.assertIn(((Q(11, 3), Q(0)), (Q(11, 3), Q(4))), endpoints)

    def test_prism_midplane_section_has_three_edges(self):
        result = geometry.section_body(prism(), frame([0, 0, 2], [0, 0, 1], [1, 0, 0], [0, 1, 0]))
        self.assertEqual(len(result['curves']), 3)

    def test_mixed_curved_union_still_fails_closed(self):
        mixed = {'primitives': [{'type': 'box', 'min': (0, 0, 0), 'max': (2, 2, 2)},
                                {'type': 'cylinder', 'start': (Q(5), Q(0), Q(0)), 'end': (Q(5), Q(0), Q(2)),
                                 'axis': (Q(0), Q(0), Q(1)), 'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
                                 'height': Q(2), 'radius': Q(1), 'innerRadius': Q(0)}]}
        with self.assertRaises(ModelError) as caught:
            geometry.section_body(mixed, frame([0, 0, 1], [0, 0, 1], [1, 0, 0], [0, 1, 0]))
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')


if __name__ == '__main__':
    unittest.main()
