"""Standalone spatial curve contracts. Run with unittest discovery for this file."""
from copy import deepcopy
from fractions import Fraction as Q
import pathlib
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import sketch
import spatial_curve as curves
import surface


class SpatialCurves(unittest.TestCase):
    def make(self, **changes):
        spec = dict(type='bezier', controlPoints=[[0, 0, 0], [2, 4, 2], [4, 0, 4]])
        spec.update(changes)
        return curves.make(spec, {})

    def assert_error(self, code, function, *args):
        with self.assertRaises(sketch.ModelError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)

    def test_bezier_exact_point_and_unnormalized_tangent(self):
        curve = self.make()
        self.assertEqual(curves.evaluate(curve, '1/4'),
                         {'point': (Q(1), Q(3, 2), Q(1)),
                          'tangent': (Q(4), Q(4), Q(4))})
        self.assertEqual(curve['start'], (0, 0, 0))
        self.assertEqual(curve['end'], (4, 0, 4))
        self.assertTrue(all(isinstance(x, Q) for x in curves.evaluate(curve, 0)['point']))

    def test_rational_bezier_matches_nurbs_without_dropping_weights(self):
        bezier = self.make(weights=[1, 2, 1])
        nurbs = self.make(type='nurbs', degree=2, weights=[1, 2, 1])
        for t in (Q(0), Q(1, 4), Q(1, 2), Q(3, 4), Q(1)):
            self.assertEqual(curves.evaluate(bezier, t), curves.evaluate(nurbs, t))
        self.assertEqual(curves.evaluate(bezier, '1/2'),
                         {'point': (Q(2), Q(8, 3), Q(2)),
                          'tangent': (Q(8, 3), Q(0), Q(8, 3))})

    def test_shared_surface_point_and_derivative_entry_points(self):
        curve = self.make()
        with patch.object(surface, 'rational_eval', wraps=surface.rational_eval) as point:
            with patch.object(surface, 'spline_derivative', wraps=surface.spline_derivative) as derivative:
                curves.evaluate(curve, '1/3')
        point.assert_called_once()
        derivative.assert_called_once()

    def test_nonunit_knots_trim_and_parameter_expressions(self):
        params = {'a': Q(2)}
        spec = dict(type='nurbs', degree=2, weights=[1, 2, 1],
                    knots=[2, 2, 2, 5, 5, 5], domain=['a+1', 4],
                    controlPoints=[[0, 0, 0], ['a', 4, 2], [4, 0, 4]])
        original = deepcopy(spec)
        curve = curves.make(spec, params)
        self.assertEqual(spec, original)
        self.assertEqual(curve['domain'], [3, 4])
        self.assertEqual(curves.evaluate(curve, '7/2')['tangent'], (Q(8, 9), Q(0), Q(8, 9)))
        self.assertEqual(curve['start'], curves.evaluate(curve, 3)['point'])
        for t in (Q(3) - Q(1, 10**20), Q(4) + Q(1, 10**20)):
            self.assert_error('INVALID_PARAMETER', curves.evaluate, curve, t)

    def test_bezier_domain_is_trim_not_reparameterization(self):
        curve = self.make(domain=['1/4', '3/4'])
        self.assertEqual(curve['start'], (Q(1), Q(3, 2), Q(1)))
        bound = curves.bounds(curve)
        self.assertEqual(bound['min'], (Q(1), Q(3, 2), Q(1)))
        self.assertEqual(bound['max'], (Q(3), Q(2), Q(3)))

    def test_nonclamped_endpoint_and_multispan(self):
        curve = self.make(type='nurbs', degree=1,
                          controlPoints=[[0, 0, 0], [2, 4, 6], [99, 99, 99]],
                          knots=[0, 1, 2, 2, 3])
        self.assertEqual(curve['end'], (2, 4, 6))
        self.assertEqual(curves.evaluate(curve, 2)['tangent'], (2, 4, 6))
        bound = curves.bounds(curve)
        self.assertEqual(bound['max'], (2, 4, 6))
        self.assertEqual(bound['control_hull']['max'], (99, 99, 99))

    def test_full_multiplicity_jump_uses_right_branch(self):
        curve = self.make(type='nurbs', degree=1,
                          controlPoints=[[0, 0, 0], [1, 1, 1], [3, 4, 5], [5, 7, 9]],
                          knots=[0, 0, 1, 1, 2, 2])
        self.assertEqual(curves.evaluate(curve, 1),
                         {'point': (3, 4, 5), 'tangent': (2, 3, 4)})
        sample = curves.sample(curve)
        self.assertEqual(len(sample['polylines']), 2)
        self.assertEqual(sample['polylines'][0][-1], (1., 1., 1.))
        self.assertEqual(sample['polylines'][1][0], (3., 4., 5.))
        self.assertEqual(curves.bounds(curve)['max'], (5, 7, 9))

    def test_trim_at_jump_preserves_selected_endpoint_and_left_limit(self):
        curve = self.make(type='nurbs', degree=1, domain=[0, 1],
                          controlPoints=[[0, 0, 0], [10, 10, 10], [3, 4, 5], [5, 7, 9]],
                          knots=[0, 0, 1, 1, 2, 2])
        self.assertEqual(curve['end'], (3, 4, 5))
        self.assertEqual(curves.bounds(curve)['max'], (10, 10, 10))
        lines = curves.sample(curve)['polylines']
        self.assertEqual(lines[-2][-1], (10., 10., 10.))
        self.assertEqual(lines[-1], [(3., 4., 5.)])

    def test_true_quadratic_bounds_are_not_control_hull(self):
        result = curves.bounds(self.make())
        self.assertEqual(result['kind'], 'exact')
        self.assertEqual(result['min'], (0, 0, 0))
        self.assertEqual(result['max'], (4, 2, 4))
        self.assertEqual(result['control_hull']['kind'], 'control_hull')
        self.assertEqual(result['control_hull']['max'], (4, 4, 4))

    def test_rational_extrema_are_certified(self):
        result = curves.bounds(self.make(weights=[1, 2, 1]))
        self.assertEqual(result['kind'], 'exact')
        self.assertEqual(result['max'], (4, Q(8, 3), 4))

    def test_cubic_rational_roots_and_constant_axis(self):
        curve = self.make(controlPoints=[[0, 0, 7], [1, 1, 7], [2, 0, 7], [3, -3, 7]])
        result = curves.bounds(curve)
        # y(t)=3t-6t^2, with its maximum at t=1/4.
        self.assertEqual(result['kind'], 'exact')
        self.assertEqual(result['min'], (0, -3, 7))
        self.assertEqual(result['max'], (3, Q(3, 8), 7))

    def test_symbolic_irrational_stationary_roots_have_exact_equations(self):
        curve = self.make(controlPoints=[[0, 0, 7], [1, 1, 7], [2, 1, 7], [3, 0, 7]],
                          weights=[1, 2, 3, 1])
        result = curves.bounds(curve)
        self.assertEqual(result['kind'], 'symbolic_stationary_set')
        self.assertNotIn('min', result)
        self.assertNotIn('max', result)
        self.assertEqual(result['coefficientOrder'], 'ascending')
        for span in result['spans']:
            left, right = span['interval']
            h = span['homogeneousPowerCoefficients']
            for s in (Q(0), Q(1, 7), Q(1, 2), Q(1)):
                weight = curves._value(h[3], s)
                reconstructed = tuple(curves._value(axis, s) / weight for axis in h[:3])
                value = curves.evaluate(curve, left + (right - left) * s)
                self.assertEqual(reconstructed, value['point'])
                for stationary, tangent in zip(span['stationary'], value['tangent']):
                    self.assertEqual(curves._value(stationary['coefficients'], s) / weight**2,
                                     tangent * (right - left))
            self.assertEqual(span['stationary'][2]['set'], 'whole_open_span')

    def test_irrational_quadratic_roots_remain_symbolic(self):
        curve = self.make(controlPoints=[[0, 0, 0], [1, 2, 0], [2, 1, 0], [3, 0, 0]])
        result = curves.bounds(curve)
        self.assertEqual(result['kind'], 'symbolic_stationary_set')
        self.assertEqual(result['spans'][0]['stationary'][1]['coefficients'], [6, -18, 9])
        self.assertNotIn('max', result)

    def test_maximum_degree_exact_symbolic_reconstruction(self):
        curve = self.make(controlPoints=[[i, (i*i) % 7, -i] for i in range(16)],
                          weights=list(range(1, 17)))
        result = curves.bounds(curve)
        self.assertEqual(result['kind'], 'symbolic_stationary_set')
        h = result['spans'][0]['homogeneousPowerCoefficients']
        s = Q(3, 7)
        self.assertEqual(tuple(curves._value(p, s)/curves._value(h[3], s) for p in h[:3]),
                         curves.evaluate(curve, s)['point'])

    def test_multispan_symbolic_polynomials_on_trimmed_native_domain(self):
        curve = self.make(type='nurbs', degree=3,
                          controlPoints=[[0, 0, 0], [1, 4, -1], [2, -2, 3], [3, 5, 2], [4, 0, 6]],
                          weights=[1, 2, 1, 3, 1], domain=['5/2', '11/2'],
                          knots=[2, 2, 2, 2, 4, 6, 6, 6, 6])
        bound = curves.bounds(curve)
        self.assertEqual(bound['kind'], 'symbolic_stationary_set')
        self.assertEqual([span['interval'] for span in bound['spans']], [[Q(5, 2), 4], [4, Q(11, 2)]])
        for span in bound['spans']:
            left, right = span['interval']
            s = Q(2, 5)
            h = span['homogeneousPowerCoefficients']
            expected = curves.evaluate(curve, left + (right-left)*s)['point']
            self.assertEqual(tuple(curves._value(p, s)/curves._value(h[3], s) for p in h[:3]), expected)

    def test_translation_and_general_matrix_preserve_exact_affine_covariance(self):
        curve = self.make(weights=[1, 3, 2], domain=['1/4', '3/4'])
        original = deepcopy(curve)
        matrix = [[Q(1, 3), 2, -1], [1, 0, Q(2, 7)], [-2, 1, 3]]
        offset = [Q(2, 5), -3, 7]
        transformed = curves.transform(curve, {'matrix': [list(row) for row in matrix],
                                                'translation': ['d', -3, 7]}, {'d': Q(2, 5)})
        for t in (Q(1, 4), Q(1, 2), Q(3, 4)):
            before = curves.evaluate(curve, t)
            after = curves.evaluate(transformed, t)
            self.assertEqual(after['point'], tuple(sum(row[j]*before['point'][j] for j in range(3))+d
                                                  for row, d in zip(matrix, offset)))
            self.assertEqual(after['tangent'], tuple(sum(row[j]*before['tangent'][j] for j in range(3))
                                                    for row in matrix))
        self.assertEqual(curve, original)
        self.assertEqual(transformed['weights'], curve['weights'])
        self.assertEqual(transformed['knots'], curve['knots'])
        transformed['weights'][0] = 99
        self.assertEqual(curve['weights'][0], 1)
        translated = curves.transform(curve, {'translation': [1, 2, 3]}, {})
        self.assertEqual(translated['start'], tuple(x+d for x, d in zip(curve['start'], [1, 2, 3])))

    def test_singular_transform_and_constant_curves(self):
        constant = curves.transform(self.make(), {'matrix': [[0]*3 for _ in range(3)],
                                                 'translation': [3, 4, 5]}, {})
        self.assertEqual(curves.evaluate(constant, '1/2'), {'point': (3, 4, 5), 'tangent': (0, 0, 0)})
        self.assertEqual(curves.bounds(constant)['min'], (3, 4, 5))
        self.assertEqual(curves.bounds(constant)['max'], (3, 4, 5))

    def test_sample_is_only_floating_display_data_and_does_not_mutate(self):
        curve = self.make(weights=[1, 2, 1])
        original = deepcopy(curve)
        result = curves.sample(curve)
        self.assertEqual(result['kind'], 'display_sample')
        line = result['polylines'][0]
        self.assertEqual(len(line), 33)
        self.assertEqual(line[16], (2., float(Q(8, 3)), 2.))
        self.assertTrue(all(type(x) is float for point in line for x in point))
        self.assertEqual(curve, original)

    def test_invalid_control_points_and_type(self):
        self.assert_error('INVALID_CURVE', curves.make, None, {})
        for points in (None, [], [[0, 0, 0]], [[0, 0, 0]]*17):
            with self.subTest(points=points):
                self.assert_error('INVALID_CURVE', curves.make, {'controlPoints': points}, {})
        for point in ([0, 0], [0, 0, 0, 0], None):
            self.assert_error('INVALID_VECTOR', curves.make, {'controlPoints': [point, [1, 2, 3]]}, {})
        self.assert_error('INVALID_CURVE', curves.make, {'type': 'line'}, {})

    def test_invalid_degrees_weights_and_knots(self):
        for degree in (None, True, '2', Q(2), 0, -1, 3):
            for knots in (False, True):
                spec = dict(type='nurbs', degree=degree, controlPoints=[[0, 0, 0]]*3)
                if knots:
                    spec['knots'] = [0, 0, 0, 1, 1, 1]
                self.assert_error('INVALID_SPLINE', curves.make, spec, {})
        self.assert_error('INVALID_SPLINE', curves.make,
                          {'degree': 1, 'controlPoints': [[0, 0, 0]]*3}, {})
        for weights in (None, [], [1], [1, 2], [1]*4, [1, 0, 1], [1, -1, 1]):
            self.assert_error('INVALID_SPLINE', curves.make,
                              {'weights': weights, 'controlPoints': [[0, 0, 0]]*3}, {})
        for knots in (None, [], [0]*6, [0, 0, 0, 0, 1, 1], [0, 0, 1, 0, 1, 1]):
            self.assert_error('INVALID_SPLINE', curves.make,
                              {'type': 'nurbs', 'degree': 2, 'knots': knots,
                               'controlPoints': [[0, 0, 0]]*3}, {})
        self.assert_error('INVALID_SPLINE', curves.make,
                          {'knots': [2, 2, 2, 5, 5, 5], 'controlPoints': [[0, 0, 0]]*3}, {})

    def test_invalid_domains_parameters_and_transform(self):
        for domain in (None, [], [0], [0, 1, 2], [1, 0], [0, 0], [-1, 1], [0, 2]):
            self.assert_error('INVALID_PARAMETER', curves.make,
                              {'domain': domain, 'controlPoints': [[0, 0, 0], [1, 1, 1]]}, {})
        curve = self.make()
        for t in (-1, 2, True, float('nan'), float('inf'), .5):
            self.assert_error('INVALID_PARAMETER', curves.evaluate, curve, t)
        for spec in (None, {'matrix': None}, {'matrix': []}):
            self.assert_error('INVALID_PARAMETER', curves.transform, curve, spec, {})
        for spec in ({'matrix': [[1], [0], [0]]}, {'translation': [1, 2]}):
            self.assert_error('INVALID_VECTOR', curves.transform, curve, spec, {})


if __name__ == '__main__':
    unittest.main()
