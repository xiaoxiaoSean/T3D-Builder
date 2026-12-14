"""Closed loops and filled regions for planar-union sections (recorded, static-stage only).

Exact section segments with two-manifold point incidence are chained into CCW
UV loops; nesting is resolved by exact point-in-polygon tests so odd-depth
loops become holes. These tests are recorded for a later run; under the
current static-only development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry

XY = {'origin': (Q(0), Q(0), Q(0)), 'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)), 'normal': (Q(0), Q(0), Q(1))}


def frame(origin, normal, x_axis, y_axis):
    return {'origin': tuple(Q(value) for value in origin), 'normal': tuple(Q(value) for value in normal),
            'xAxis': tuple(Q(value) for value in x_axis), 'yAxis': tuple(Q(value) for value in y_axis)}


def two_boxes():
    return {'primitives': [{'type': 'box', 'min': (0, 0, 0), 'max': (2, 2, 2)},
                           {'type': 'box', 'min': (5, 0, 0), 'max': (7, 2, 2)}]}


def ring():
    bars = [{'type': 'box', 'min': (0, 0, 0), 'max': (6, 2, 2)},
            {'type': 'box', 'min': (0, 4, 0), 'max': (6, 6, 2)},
            {'type': 'box', 'min': (0, 2, 0), 'max': (2, 4, 2)},
            {'type': 'box', 'min': (4, 2, 0), 'max': (6, 4, 2)}]
    return {'primitives': bars}


def prism():
    return {'primitives': [{'type': 'prism', 'frame': XY, 'height': Q(4),
                            'polygon': [(Q(0), Q(0)), (Q(5), Q(0)), (Q(1), Q(3))]}]}


class SectionLoops(unittest.TestCase):
    def test_two_disjoint_boxes_give_two_outer_loops(self):
        result = geometry.section_body(two_boxes(), frame([0, 0, 1], [0, 0, 1], [1, 0, 0], [0, 1, 0]))
        self.assertEqual([loop['role'] for loop in result['loops']], ['outer', 'outer'])
        self.assertEqual([loop['areaMm2'] for loop in result['loops']], [Q(4), Q(4)])
        self.assertEqual([region['areaMm2'] for region in result['filledRegions']], [Q(4), Q(4)])
        self.assertTrue(all(len(loop['points']) == 4 for loop in result['loops']))

    def test_ring_section_reports_outer_loop_and_hole(self):
        result = geometry.section_body(ring(), frame([0, 0, 1], [0, 0, 1], [1, 0, 0], [0, 1, 0]))
        roles = {loop['role']: loop for loop in result['loops']}
        self.assertEqual(set(roles), {'outer', 'hole'})
        self.assertEqual(roles['outer']['areaMm2'], Q(36))
        self.assertEqual(roles['hole']['areaMm2'], Q(4))
        self.assertEqual(roles['hole']['depth'], 1)
        self.assertEqual(len(result['filledRegions']), 1)
        region = result['filledRegions'][0]
        self.assertEqual(region['type'], 'polygonWithHoles')
        self.assertEqual(region['areaMm2'], Q(32))
        self.assertEqual(len(region['holes']), 1)

    def test_oblique_prism_section_loops_are_closed_rectangles(self):
        result = geometry.section_body(prism(), frame([0, 1, 0], [0, 1, 0], [1, 0, 0], [0, 0, 1]))
        self.assertEqual(len(result['loops']), 1)
        self.assertEqual(result['loops'][0]['areaMm2'], Q(40, 3))
        self.assertEqual(result['filledRegions'][0]['type'], 'polygon')
        self.assertEqual(result['filledRegions'][0]['areaMm2'], Q(40, 3))

    def test_prism_side_section_rectangle_region(self):
        result = geometry.section_body(prism(), frame([2, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]))
        self.assertEqual(len(result['loops']), 1)
        self.assertEqual(len(result['loops'][0]['points']), 4)
        self.assertEqual(result['filledRegions'][0]['areaMm2'], Q(9))

    def test_coplanar_section_skips_loop_regions(self):
        result = geometry.section_body(two_boxes(), frame([0, 0, 0], [0, 0, 1], [1, 0, 0], [0, 1, 0]))
        self.assertEqual(result['loops'], [])
        self.assertEqual(result['filledRegions'], [])


if __name__ == '__main__':
    unittest.main()
