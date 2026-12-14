"""Exact ray queries for prisms and planar cell unions (recorded, static-stage only).

Prism solids and unions of planar convex cells are intersected through their
exact union boundary polygons; hits at shared edges/vertices are grouped and the
origin state is classified against the convex cells. A ray lying inside a
boundary face plane fails closed. These tests are recorded for a later run;
under the current static-only development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import ray_query
from sketch import ModelError

XY = {'origin': (Q(0), Q(0), Q(0)), 'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)), 'normal': (Q(0), Q(0), Q(1))}


def query(shape, origin, direction):
    built = {'nodes': {'b': {'shape': shape}}, 'active': {'b': shape}, 'meshes': {}, 'occurrences': {}, 'colors': {}}
    return ray_query.query({'bodyId': 'b', 'origin': origin, 'direction': direction}, built)


def prism():
    return {'primitives': [{'type': 'prism', 'frame': XY, 'height': Q(4),
                            'polygon': [(Q(0), Q(0)), (Q(5), Q(0)), (Q(1), Q(3))]}]}


def two_boxes():
    return {'primitives': [{'type': 'box', 'min': (0, 0, 0), 'max': (2, 2, 2)},
                           {'type': 'box', 'min': (5, 0, 0), 'max': (7, 2, 2)}]}


class PlanarUnionRays(unittest.TestCase):
    def test_prism_ray_enters_and_exits_exactly(self):
        result = query(prism(), [1, 1, 10], [0, 0, -1])
        self.assertEqual(result['originState'], 'outside')
        self.assertEqual([(hit['parameter'], hit['classification']) for hit in result['hits']],
                         [(Q(6), 'entry'), (Q(10), 'exit')])
        self.assertEqual(result['hits'][0]['point'], (Q(1), Q(1), Q(4)))

    def test_prism_miss_returns_no_hits(self):
        result = query(prism(), [10, 10, 10], [0, 0, -1])
        self.assertEqual(result['hits'], [])
        self.assertEqual(result['originState'], 'outside')

    def test_union_ray_through_both_boxes(self):
        result = query(two_boxes(), [-1, 1, 1], [1, 0, 0])
        self.assertEqual([(hit['parameter'], hit['classification']) for hit in result['hits']],
                         [(Q(1), 'entry'), (Q(3), 'exit'), (Q(6), 'entry'), (Q(8), 'exit')])
        inside = query(two_boxes(), [1, 1, 1], [1, 0, 0])
        self.assertEqual(inside['originState'], 'inside')
        self.assertEqual([(hit['parameter'], hit['classification']) for hit in inside['hits']],
                         [(Q(1), 'exit'), (Q(4), 'entry'), (Q(6), 'exit')])

    def test_coplanar_boundary_face_ray_fails_closed(self):
        with self.assertRaises(ModelError) as caught:
            query(two_boxes(), [1, 1, 2], [1, 0, 0])
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')


if __name__ == '__main__':
    unittest.main()
