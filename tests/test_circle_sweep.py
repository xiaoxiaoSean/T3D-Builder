"""Exact circular-profile sweep regressions.

The sweep of one circle along an exactly straight path is represented as a shear
image of an analytic frustum, so classification, volume, moments, bounds, ray
queries and the display mesh stay exact. These tests are source-stage
regressions: under the current development instruction they are not executed,
they only record expected semantics for a later run.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry
import sketch
from sketch import BASE, ModelError, add


def circle_sweep(points, scales=None, radius=2, plane='XY', path_segments=False):
    solved = sketch.solve({'entities': [{'id': 'c', 'type': 'circle', 'center': [0, 0],
                                         'radius': str(radius)}]}, {})
    nodes = {'profile': {'solved': solved, 'frame': dict(BASE[plane])}}
    spec = {'sketchId': 'profile'}
    if path_segments:
        segments = [{'type': 'line', 'start': list(first), 'end': list(second)}
                    for first, second in zip(points, points[1:])]
        spec['path'] = segments
    else:
        spec['pathPoints'] = [list(point) for point in points]
    if scales is not None:
        spec['sectionScales'] = [str(scale) for scale in scales]
    return geometry.feature('sweep', spec, nodes, {})


class CircleSweep(unittest.TestCase):
    def assert_error(self, code, function, *args):
        with self.assertRaises(ModelError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)

    def test_vertical_oblique_and_reversed_paths_share_exact_volume(self):
        for start, end in (((0, 0, 0), (0, 0, 10)),
                           ((0, 0, 0), (3, 4, 10)),
                           ((0, 0, 10), (0, 0, 0)),
                           ((3, 4, 0), (3, 4, 10))):
            with self.subTest(start=start, end=end):
                shape = circle_sweep([start, end])
                measures = geometry.measure(shape)
                self.assertEqual(measures['volumeMm3'], {'piFactor': Q(40)})
                self.assertEqual(measures['centroid'], tuple(
                    Q(sum(point[i] for point in (start, end)), 2) for i in range(3)))

    def test_linear_section_scales_give_exact_frustum_volume(self):
        shape = circle_sweep([(0, 0, 0), (0, 0, 10)], scales=[1, 2])
        measures = geometry.measure(shape)
        self.assertEqual(measures['volumeMm3'], {'piFactor': Q(280, 3)})
        self.assertEqual(measures['centroid'], (Q(0), Q(0), Q(85, 14)))

    def test_classification_on_an_oblique_sweep(self):
        shape = circle_sweep([(0, 0, 0), (3, 4, 10)], radius=2)
        middle = (Q(3, 2), Q(2), Q(5))
        self.assertEqual(geometry.contains(shape['primitives'][0], middle), 'inside')
        self.assertEqual(geometry.contains(shape['primitives'][0], add(middle, (Q(2), Q(0), Q(0)))), 'boundary')
        self.assertEqual(geometry.contains(shape['primitives'][0], add(middle, (Q(3), Q(0), Q(0)))), 'outside')
        self.assertEqual(geometry.contains(shape['primitives'][0], add(middle, (Q(0), Q(0), Q(5)))), 'outside')

    def test_mid_radius_on_a_scaled_sweep(self):
        shape = circle_sweep([(0, 0, 0), (2, 0, 10)], scales=[1, 2], radius=2)
        middle = (Q(1), Q(0), Q(5))
        self.assertEqual(geometry.contains(shape['primitives'][0], add(middle, (Q(3), Q(0), Q(0)))), 'boundary')
        self.assertEqual(geometry.contains(shape['primitives'][0], add(middle, (Q(5, 2), Q(0), Q(0)))), 'inside')
        self.assertEqual(geometry.contains(shape['primitives'][0], add(middle, (Q(7, 2), Q(0), Q(0)))), 'outside')

    def test_collinear_path_points_reduce_to_one_segment(self):
        shape = circle_sweep([(0, 0, 0), (0, 0, 5), (0, 0, 10)], scales=[1, '3/2', 2])
        self.assertEqual(geometry.measure(shape)['volumeMm3'], {'piFactor': Q(280, 3)})

    def test_line_segment_path_form_is_accepted(self):
        shape = circle_sweep([(0, 0, 0), (0, 0, 10)], path_segments=True)
        self.assertEqual(geometry.measure(shape)['volumeMm3'], {'piFactor': Q(40)})

    def test_cornered_or_nonlinear_circular_sweeps_are_explicitly_rejected(self):
        self.assert_error('UNSUPPORTED_EXACT_OPERATION', circle_sweep,
                          [(0, 0, 0), (0, 0, 10), (5, 0, 20)])
        self.assert_error('UNSUPPORTED_EXACT_OPERATION', circle_sweep,
                          [(0, 0, 0), (0, 0, 5), (0, 0, 10)], [1, 1, 2])
        self.assert_error('ZERO_VOLUME_SWEEP_SEGMENT', circle_sweep,
                          [(0, 0, 0), (2, 0, 0)])


if __name__ == '__main__':
    unittest.main()
