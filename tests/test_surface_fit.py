import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import sketch
import surface
import surface_fit


class SurfaceFit(unittest.TestCase):
    def assert_error(self, code, fn, *args):
        with self.assertRaises(sketch.ModelError) as caught:
            fn(*args)
        self.assertEqual(caught.exception.code, code)

    def plane_samples(self, points):
        return [{'u': u, 'v': v, 'point': [u, v, u + v]} for u, v in points]

    def base_spec(self, samples):
        return {'samples': samples, 'uDegree': 1, 'vDegree': 1,
                'uCount': 2, 'vCount': 2}

    def test_degree_one_plane_interpolates_four_samples(self):
        result = surface_fit.fit(self.base_spec(self.plane_samples(
            [(0, 0), (0, 1), (1, 0), (1, 1)])), {})
        self.assertEqual(result['fit']['rank'], 4)
        self.assertEqual(result['fit']['weightedSquaredResidualMm2'], Q(0))
        self.assertEqual(result['fit']['maxSquaredResidualMm2'], Q(0))
        self.assertEqual(surface.evaluate_surface(result['surface'], Q(1, 2), Q(1, 2)),
                         (Q(1, 2), Q(1, 2), Q(1)))

    def test_overdetermined_plane_and_parameter_expressions(self):
        samples = self.plane_samples([(0, 0), (0, 1), (1, 0), (1, 1), (Q(1, 2), Q(1, 2))])
        result = surface_fit.fit(self.base_spec(samples), {'half': Q(1, 2)})
        self.assertEqual(result['fit']['sampleCount'], 5)
        self.assertEqual(result['fit']['weightedSquaredResidualMm2'], Q(0))

    def test_nonzero_exact_residual_and_sample_weights(self):
        samples = self.plane_samples([(0, 0), (0, 1), (1, 0), (1, 1)])
        samples[-1] = {'u': 1, 'v': 1, 'point': [1, 1, 3], 'weight': 2}
        result = surface_fit.fit(self.base_spec(samples), {})
        self.assertEqual(result['fit']['weightedSquaredResidualMm2'], Q(1, 2))
        self.assertEqual(result['fit']['maxSquaredResidualMm2'], Q(1, 4))

    def test_rank_and_bad_inputs(self):
        singular = self.base_spec([{'u': Q(1, 2), 'v': Q(1, 2), 'point': [0, 0, 0]}] * 4)
        self.assert_error('INVALID_FIT', surface_fit.fit, singular, {})
        bad_knots = self.base_spec(self.plane_samples([(0, 0), (0, 1), (1, 0), (1, 1)]))
        bad_knots['uKnots'] = [0, 1, 0, 1]
        self.assert_error('INVALID_SPLINE', surface_fit.fit, bad_knots, {})
        bad_samples = self.base_spec([{'u': 2, 'v': 0, 'point': [0, 0, 0]}] * 4)
        self.assert_error('INVALID_FIT', surface_fit.fit, bad_samples, {})


if __name__ == '__main__':
    unittest.main()
