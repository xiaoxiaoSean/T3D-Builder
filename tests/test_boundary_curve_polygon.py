"""Boundary curve extraction from polygon-trimmed planar patches (recorded, static-stage only).

A polygon UV trim on a certified affine planar patch yields its whole boundary
as one exact clamped degree-1 NURBS: integer parameters evaluate to the polygon
vertices and the final control point repeats the first. Rectangular trims keep
the exact isoparametric spline extraction. These tests are recorded for a later
run; under the current static-only development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry
import surface
import surface_ops
import spatial_curve
from sketch import ModelError

NET = [[(Q(0), Q(0), Q(0)), (Q(10), Q(0), Q(0))], [(Q(0), Q(6), Q(0)), (Q(10), Q(6), Q(0))]]
FLAT = {'origin': (Q(4), Q(0), Q(0)), 'normal': (Q(1), Q(0), Q(0)), 'xAxis': (Q(0), Q(1), Q(0))}


def patch():
    return {'primitives': [{'type': 'exact_surface', 'surface': surface.surface(
        {'controlNet': NET, 'uDegree': 1, 'vDegree': 1}, {})}]}


class BoundaryCurvePolygon(unittest.TestCase):
    def test_rectangular_trim_still_returns_isoparametric_curve(self):
        curve = surface_ops.boundary_curve(patch(), {'edge': 'uMin'}, {})
        self.assertEqual(curve['type'], 'nurbs')
        self.assertEqual(curve['domain'], [Q(0), Q(1)])
        self.assertEqual(len(curve['controlPoints']), 2)

    def test_polygon_trim_boundary_is_closed_degree_one_nurbs(self):
        source = patch()
        trimmed = geometry.feature('trim_surface', {'surfaceId': 's', 'plane': FLAT, 'keep': 'positive'},
                                  {'s': {'shape': source}}, {})
        curve = surface_ops.boundary_curve(trimmed, {'edge': 'boundary'}, {})
        self.assertEqual(curve['type'], 'nurbs')
        self.assertEqual(curve['degree'], 1)
        self.assertEqual(curve['domain'], [Q(0), Q(4)])
        self.assertEqual(curve['controlPoints'][0], curve['controlPoints'][-1])
        self.assertTrue(all(weight == 1 for weight in curve['weights']))
        vertices = [spatial_curve.evaluate(curve, Q(index))['point'] for index in range(4)]
        expected = set(surface_ops.planar_polygon(trimmed['primitives'][0]))
        self.assertEqual(set(vertices), expected)
        first, second = vertices[0], vertices[1]
        midpoint = tuple((first[axis] + second[axis]) / 2 for axis in range(3))
        self.assertEqual(spatial_curve.evaluate(curve, Q(1, 2))['point'], midpoint)
        self.assertEqual(spatial_curve.evaluate(curve, Q(4))['point'], vertices[0])

    def test_edge_selector_is_rejected_for_polygon_trim(self):
        source = patch()
        trimmed = geometry.feature('trim_surface', {'surfaceId': 's', 'plane': FLAT, 'keep': 'positive'},
                                  {'s': {'shape': source}}, {})
        with self.assertRaises(ModelError) as caught:
            surface_ops.boundary_curve(trimmed, {'edge': 'uMin'}, {})
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')

    def test_default_edge_omitted_also_returns_polygon_loop(self):
        source = patch()
        trimmed = geometry.feature('trim_surface', {'surfaceId': 's', 'plane': FLAT, 'keep': 'positive'},
                                  {'s': {'shape': source}}, {})
        curve = surface_ops.boundary_curve(trimmed, {}, {})
        self.assertEqual(curve['domain'], [Q(0), Q(4)])


if __name__ == '__main__':
    unittest.main()
