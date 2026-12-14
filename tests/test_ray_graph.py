"""Vertical ray intersection with graph solids (recorded, static-stage only).

For a certified affine-XY graph solid z in [f(x,y), f(x,y)+displacement], a
vertical world-Z ray hits the lower and upper graph level sets with exact
parameters; outward normals come from exact surface partial derivatives.
Horizontal rays remain unsupported.  These tests are recorded for a later run;
under the current static-only development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import ray_query
import surface
import surface_ops
from sketch import ModelError

NET = [[(Q(0), Q(0), Q(0)), (Q(10), Q(0), Q(0))],
       [(Q(0), Q(6), Q(0)), (Q(10), Q(6), Q(0))],
       [(Q(0), Q(12), Q(3)), (Q(10), Q(12), Q(3))]]


def graph_solid():
    patch = {'primitives': [{'type': 'exact_surface', 'surface': surface.surface(
        {'controlNet': NET, 'uDegree': 2, 'vDegree': 1}, {})}]}
    return surface_ops.thicken(patch, {'thickness': 2, 'mode': 'directional', 'direction': [0, 0, 1]}, {})


def query(shape, origin, direction):
    built = {'nodes': {'b': {'shape': shape}}, 'active': {'b': shape}, 'meshes': {}, 'occurrences': {}, 'colors': {}}
    return ray_query.query({'bodyId': 'b', 'origin': origin, 'direction': direction}, built)


class GraphSolidRays(unittest.TestCase):
    def test_vertical_ray_hits_both_graph_boundaries_exactly(self):
        shape = graph_solid()
        self.assertEqual(shape['primitives'][0]['type'], 'graph_solid')
        # At x=5, y=6 the graph value is z=3/4; solid spans z in [3/4, 11/4].
        result = query(shape, [5, 6, '23/4'], [0, 0, -1])
        self.assertEqual(result['originState'], 'outside')
        self.assertEqual([(hit['parameter'], hit['point']) for hit in result['hits']],
                         [(Q(3), (Q(5), Q(6), Q(11, 4))), (Q(5), (Q(5), Q(6), Q(3, 4)))])
        self.assertEqual([hit['classification'] for hit in result['hits']], ['entry', 'exit'])
        self.assertEqual(result['hits'][0]['normal'], (Q(0), Q(-1, 4), Q(1)))
        self.assertEqual(result['hits'][1]['normal'], (Q(0), Q(1, 4), Q(-1)))

    def test_origin_inside_reports_exit_only(self):
        result = query(graph_solid(), [5, 6, '7/4'], [0, 0, -1])
        self.assertEqual(result['originState'], 'inside')
        self.assertEqual([(hit['parameter'], hit['classification']) for hit in result['hits']], [(Q(1), 'exit')])

    def test_miss_outside_graph_domain_is_empty(self):
        result = query(graph_solid(), [20, 6, 5], [0, 0, -1])
        self.assertEqual(result['hits'], [])
        self.assertEqual(result['originState'], 'outside')

    def test_horizontal_ray_is_explicitly_unsupported(self):
        with self.assertRaises(ModelError) as caught:
            query(graph_solid(), [5, 6, 5], [1, 0, 0])
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')


if __name__ == '__main__':
    unittest.main()
