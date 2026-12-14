"""Exact polygon loft regressions (recorded, static-stage only).

Parallel convex polygon sections with the same vertex count and exactly planar
side faces form an exact convex polyhedron; twisted/non-planar side faces,
non-parallel planes and mismatched vertex counts fail closed. These tests are
recorded for a later run; under the current static-only development instruction
they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry
import polygon_loft
from sketch import ModelError

XY = {'origin': (Q(0), Q(0), Q(0)), 'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)), 'normal': (Q(0), Q(0), Q(1))}
UP = {'origin': (Q(0), Q(0), Q(5)), 'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)), 'normal': (Q(0), Q(0), Q(1))}
BOTTOM = [(-5, -5), (5, -5), (5, 5), (-5, 5)]
TOP = [(-3, -3), (3, -3), (3, 3), (-3, 3)]
TOP_DIAMOND = [(0, -3), (3, 0), (0, 3), (-3, 0)]


def sketch(frame, polygon):
    entities = [{'id': f'e{index}', 'type': 'line', 'start': polygon[index],
                 'end': polygon[(index + 1) % len(polygon)]} for index in range(len(polygon))]
    return {'frame': frame, 'solved': {'entities': entities, 'frame': frame}}


class PolygonLoft(unittest.TestCase):
    def test_planar_side_faces_build_exact_frustum(self):
        result = geometry.feature('loft', {'sections': [{'sketchId': 's1'}, {'sketchId': 's2'}]},
                                  {'s1': sketch(XY, BOTTOM), 's2': sketch(UP, TOP)}, {})
        self.assertEqual(result['primitives'][0]['type'], 'polyhedron')
        # Rectangular frustum: h/3 * (A1 + A2 + sqrt(A1*A2)) with rational sqrt.
        self.assertEqual(geometry.measure(result)['volumeMm3'], Q(980, 3))
        self.assertEqual(geometry.measure(result)['bounds']['max'], (Q(5), Q(5), Q(5)))

    def test_nonplanar_side_faces_fail_closed(self):
        with self.assertRaises(ModelError) as caught:
            polygon_loft.make([(XY, BOTTOM), (UP, TOP_DIAMOND)])
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')

    def test_vertex_count_and_parallel_plane_checks(self):
        with self.assertRaises(ModelError) as caught:
            polygon_loft.make([(XY, BOTTOM), (UP, [(-3, -3), (3, -3), (0, 3)])])
        self.assertEqual(caught.exception.code, 'INVALID_LOFT')
        rotated = {'origin': (Q(0), Q(0), Q(5)), 'xAxis': (Q(1), Q(0), Q(0)),
                   'yAxis': (Q(0), Q(0), Q(-1)), 'normal': (Q(0), Q(1), Q(0))}
        with self.assertRaises(ModelError) as caught:
            polygon_loft.make([(XY, BOTTOM), (rotated, TOP)])
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')
        mirrored = {**UP, 'normal': (Q(0), Q(0), Q(-1))}
        with self.assertRaises(ModelError) as caught:
            polygon_loft.make([(XY, BOTTOM), (mirrored, TOP)])
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')

    def test_section_order_is_sorted_by_height(self):
        result = geometry.feature('loft', {'sections': [{'sketchId': 's2'}, {'sketchId': 's1'}]},
                                  {'s1': sketch(XY, BOTTOM), 's2': sketch(UP, TOP)}, {})
        self.assertEqual(geometry.measure(result)['volumeMm3'], Q(980, 3))


if __name__ == '__main__':
    unittest.main()
