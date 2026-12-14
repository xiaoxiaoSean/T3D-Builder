"""Exact plane trimming of affine planar surface patches (recorded, static-stage only).

A datum plane or explicit plane frame clips the current patch region (rectangle
or existing UV loop) as an exact half-plane in parameter space; planar affine
certification keeps the operation exact and curved patches fail closed. These
tests are recorded for a later run; under the current static-only development
instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry
import surface
import surface_ops
from sketch import ModelError

NET = [[(Q(0), Q(0), Q(0)), (Q(10), Q(0), Q(0))], [(Q(0), Q(6), Q(0)), (Q(10), Q(6), Q(0))]]
FLAT = {'origin': (Q(4), Q(0), Q(0)), 'normal': (Q(1), Q(0), Q(0)), 'xAxis': (Q(0), Q(1), Q(0))}
OBLIQUE = {'origin': (Q(0), Q(5), Q(0)), 'normal': (Q(3), Q(4), Q(0)), 'xAxis': (Q(4), Q(-3), Q(0))}
FAR = {'origin': (Q(20), Q(0), Q(0)), 'normal': (Q(1), Q(0), Q(0)), 'xAxis': (Q(0), Q(1), Q(0))}


def patch(net=NET, u_degree=1, v_degree=1):
    return {'primitives': [{'type': 'exact_surface', 'surface': surface.surface(
        {'controlNet': net, 'uDegree': u_degree, 'vDegree': v_degree}, {})}]}


def trim(spec, shape=None, nodes=None):
    source = shape or patch()
    return geometry.feature('trim_surface', {'surfaceId': 's', **spec},
                            nodes if nodes is not None else {'s': {'shape': source}}, {})


def corners(shape):
    return set(surface_ops.planar_polygon(shape['primitives'][0]))


class PlaneTrimSurface(unittest.TestCase):
    def test_plane_x_ge_4_clips_rectangle(self):
        result = trim({'plane': FLAT, 'keep': 'positive'})
        self.assertEqual(corners(result), {(Q(4), Q(0), Q(0)), (Q(10), Q(0), Q(0)),
                                          (Q(10), Q(6), Q(0)), (Q(4), Q(6), Q(0))})

    def test_plane_x_le_4_clips_other_side(self):
        result = trim({'plane': FLAT, 'keep': 'negative'})
        self.assertEqual(corners(result), {(Q(0), Q(0), Q(0)), (Q(4), Q(0), Q(0)),
                                          (Q(4), Q(6), Q(0)), (Q(0), Q(6), Q(0))})

    def test_oblique_plane_clips_exact_pentagon_and_triangle(self):
        positive = trim({'plane': OBLIQUE, 'keep': 'positive'})
        self.assertEqual(corners(positive), {(Q(0), Q(5), Q(0)), (Q(0), Q(6), Q(0)), (Q(10), Q(6), Q(0)),
                                             (Q(10), Q(0), Q(0)), (Q(20, 3), Q(0), Q(0))})
        negative = trim({'plane': OBLIQUE, 'keep': 'negative'})
        self.assertEqual(corners(negative), {(Q(0), Q(0), Q(0)), (Q(0), Q(5), Q(0)), (Q(20, 3), Q(0), Q(0))})

    def test_plane_that_keeps_entire_patch_returns_full_region(self):
        result = trim({'plane': FAR, 'keep': 'negative'})
        self.assertEqual(corners(result), {(Q(0), Q(0), Q(0)), (Q(0), Q(6), Q(0)),
                                          (Q(10), Q(6), Q(0)), (Q(10), Q(0), Q(0))})

    def test_empty_side_is_rejected(self):
        with self.assertRaises(ModelError) as caught:
            trim({'plane': FAR, 'keep': 'positive'})
        self.assertEqual(caught.exception.code, 'EMPTY_TRIM')

    def test_datum_plane_identifier_is_resolved(self):
        result = trim({'plane': 'cut', 'keep': 'positive'}, nodes={'s': {'shape': patch()}, 'cut': {'frame': FLAT}})
        self.assertEqual(corners(result), {(Q(4), Q(0), Q(0)), (Q(10), Q(0), Q(0)),
                                          (Q(10), Q(6), Q(0)), (Q(4), Q(6), Q(0))})

    def test_curved_patch_plane_trim_fails_closed(self):
        curved = [[(Q(0), Q(0), Q(0)), (Q(10), Q(0), Q(0))],
                  [(Q(0), Q(6), Q(0)), (Q(10), Q(6), Q(0))],
                  [(Q(0), Q(12), Q(3)), (Q(10), Q(12), Q(3))]]
        with self.assertRaises(ModelError) as caught:
            trim({'plane': FLAT, 'keep': 'positive'}, shape=patch(curved, 2, 1))
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')

    def test_both_plane_fields_are_rejected(self):
        with self.assertRaises(ModelError) as caught:
            trim({'plane': FLAT, 'planeId': 'cut', 'keep': 'positive'},
                 nodes={'s': {'shape': patch()}, 'cut': {'frame': FLAT}})
        self.assertEqual(caught.exception.code, 'INVALID_PARAMETER')


if __name__ == '__main__':
    unittest.main()
