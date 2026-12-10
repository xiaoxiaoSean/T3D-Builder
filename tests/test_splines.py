"""Standalone exact spline regression tests, independent of the worker process."""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import sketch
import surface


class ExactSplines(unittest.TestCase):
    def assert_error(self, code, fn, *args):
        with self.assertRaises(sketch.ModelError) as caught:
            fn(*args)
        self.assertEqual(caught.exception.code, code)

    def curve(self, **kwargs):
        spec = dict(id='c', type='nurbs', degree=2,
                    controlPoints=[[0, 0], [2, 4], [4, 0]])
        spec.update(kwargs)
        return surface.curve(spec, {})

    def patch(self, **kwargs):
        spec = dict(controlNet=[[[0, 0, 0], [0, 2, 0]],
                                [[2, 0, 0], [2, 2, 0]]])
        spec.update(kwargs)
        return surface.surface(spec, {})

    def test_rational_bezier_matches_single_span_nurbs(self):
        bezier = self.curve(type='bezier', weights=[1, 2, 1])
        nurbs = self.curve(weights=[1, 2, 1])
        for t in (Q(0), Q(1, 4), Q(1, 2), Q(3, 4), Q(1)):
            self.assertEqual(surface.evaluate_curve(bezier, t), surface.evaluate_curve(nurbs, t))
        self.assertEqual(surface.evaluate_curve(bezier, Q(1, 2)), (Q(2), Q(8, 3)))
        self.assertEqual(surface.evaluate_curve(self.curve(type='bezier'), Q(1, 2)), (Q(2), Q(2)))

    def test_legacy_bezier_without_weights(self):
        c = self.curve(type='bezier')
        del c['weights']
        self.assertEqual(surface.evaluate_curve(c, Q(1, 2)), (Q(2), Q(2)))

    def test_curve_weights_must_match_and_be_positive(self):
        for kind in ('bezier', 'nurbs'):
            for weights in ([], [1], [1, 1], [1, 1, 1, 1], None, [1, 0, 1], [1, -1, 1]):
                with self.subTest(kind=kind, weights=weights):
                    self.assert_error('INVALID_SPLINE', lambda: self.curve(type=kind, weights=weights))

    def test_invalid_degrees_report_model_errors_with_or_without_knots(self):
        for degree in (None, True, '2', Q(2), -1, 0, 3):
            for explicit in (False, True):
                with self.subTest(degree=degree, explicit=explicit):
                    kwargs = {'knots': [0, 0, 0, 1, 1, 1]} if explicit else {}
                    self.assert_error('INVALID_SPLINE', lambda: self.curve(degree=degree, **kwargs))
                    kwargs = {'uKnots': [0, 0, 1, 1]} if explicit else {}
                    self.assert_error('INVALID_SPLINE', lambda: self.patch(uDegree=degree, **kwargs))
                    kwargs = {'vKnots': [0, 0, 1, 1]} if explicit else {}
                    self.assert_error('INVALID_SPLINE', lambda: self.patch(vDegree=degree, **kwargs))

    def test_invalid_knots(self):
        for knots in (None, [], [0, 0, 1, 0, 1, 1], [0] * 6, [0, 0, 0, 0, 1, 1]):
            self.assert_error('INVALID_SPLINE', lambda: self.curve(knots=knots))
        self.assert_error('INVALID_SPLINE', lambda: self.patch(uKnots=None))
        self.assert_error('INVALID_SPLINE', lambda: self.patch(vKnots=None))

    def test_nonunit_exact_curve_domain(self):
        c = self.curve(weights=[1, 2, 1], knots=[2, 2, 2, 5, 5, 5])
        self.assertEqual(c['domain'], [Q(2), Q(5)])
        self.assertEqual(surface.evaluate_curve(c, Q(7, 2)), (Q(2), Q(8, 3)))
        self.assertEqual(surface.spline_derivative(c['degree'], c['controlPoints'], c['weights'], c['knots'], Q(7, 2)), (Q(8, 9), Q(0)))
        for t in (Q(2) - Q(1, 10**20), Q(5) + Q(1, 10**20)):
            self.assert_error('INVALID_PARAMETER', surface.evaluate_curve, c, t)
        b = self.curve(type='bezier')
        for t in (Q(-1, 10**20), Q(1) + Q(1, 10**20)):
            self.assert_error('INVALID_PARAMETER', surface.evaluate_curve, b, t)

    def test_nonclamped_upper_endpoint_uses_last_nonempty_span(self):
        c = self.curve(degree=1, controlPoints=[[0, 0], [2, 0], [9, 0]], knots=[0, 1, 2, 2, 3])
        self.assertEqual(c['domain'], [Q(1), Q(2)])
        self.assertEqual(c['end'], (Q(2), Q(0)))
        self.assertEqual(surface.evaluate_curve(c, Q(3, 2)), (Q(1), Q(0)))
        self.assertEqual(surface.spline_derivative(1, c['controlPoints'], c['weights'], c['knots'], Q(2)), (Q(2), Q(0)))

    def test_repeated_interior_knots_have_right_hand_value(self):
        c = self.curve(degree=1, controlPoints=[[0, 0], [1, 0], [3, 0], [4, 0]], knots=[0, 0, 1, 1, 2, 2])
        self.assertEqual(surface.evaluate_curve(c, Q(1)), (Q(3), Q(0)))
        self.assertEqual(surface.evaluate_curve(c, Q(2)), (Q(4), Q(0)))

    def test_surface_weight_dimensions_and_sign(self):
        for weights in (None, [], [1, 1], [[1], [1]], [[1, 1]], [[1, 1], [1, 0]], [[1, 1], [1, -1]]):
            self.assert_error('INVALID_SURFACE', lambda: self.patch(weights=weights))

    def test_multispan_tensor_derivatives_use_entire_control_net(self):
        # Greville coordinates make the B-spline reproduce (u,v,2u+3v).
        xs = [Q(0), Q(1, 4), Q(3, 4), Q(1)]
        ys = [Q(0), Q(1, 3), Q(2, 3), Q(1)]
        net = [[[x, y, 2*x+3*y] for y in ys] for x in xs]
        s = self.patch(controlNet=net, uDegree=2, vDegree=1)
        for u in (Q(0), Q(1, 4), Q(1, 2), Q(7, 8), Q(1)):
            for v in (Q(0), Q(1, 3), Q(1, 2), Q(5, 6), Q(1)):
                self.assertEqual(surface.evaluate_surface(s, u, v), (u, v, 2*u+3*v))
                self.assertEqual(surface._partial(s, u, v, 'u'), (Q(1), Q(0), Q(2)))
                self.assertEqual(surface._partial(s, u, v, 'v'), (Q(0), Q(1), Q(3)))
                self.assertEqual(surface.normal(s, u, v)['normal'], (Q(-2), Q(-3), Q(1)))

    def test_rational_multispan_patch_and_nonunit_domains(self):
        # Separable homogeneous data gives x=2a/(1+a), y=3b/(1+2b).
        xs = [Q(0), Q(1, 4), Q(3, 4), Q(1)]
        ys = [Q(0), Q(1, 3), Q(2, 3), Q(1)]
        net = [[[2*a/(1+a), 3*b/(1+2*b), 0] for b in ys] for a in xs]
        weights = [[(1+a)*(1+2*b) for b in ys] for a in xs]
        s = self.patch(controlNet=net, weights=weights, uDegree=2, vDegree=1,
                       uKnots=[2, 2, 2, 4, 6, 6, 6], vKnots=[-3, -3, -1, 1, 3, 3])
        for a, b in ((Q(0), Q(0)), (Q(1, 4), Q(1, 2)), (Q(7, 8), Q(5, 6)), (Q(1), Q(1))):
            u, v = 2+4*a, -3+6*b
            dx, dy = Q(1, 2)/(1+a)**2, Q(1, 2)/(1+2*b)**2
            self.assertEqual(surface.evaluate_surface(s, u, v), (2*a/(1+a), 3*b/(1+2*b), Q(0)))
            self.assertEqual(surface._partial(s, u, v, 'u'), (dx, Q(0), Q(0)))
            self.assertEqual(surface._partial(s, u, v, 'v'), (Q(0), dy, Q(0)))
            self.assertEqual(surface.normal(s, u, v)['normal'], (Q(0), Q(0), dx*dy))
        for u, v in ((Q(2)-Q(1, 10**20), Q(0)), (Q(3), Q(3)+Q(1, 10**20))):
            self.assert_error('INVALID_PARAMETER', surface.normal, s, u, v)

    def test_nonclamped_surface_upper_endpoint(self):
        s = self.patch(controlNet=[[[0, 0, 0], [0, 2, 0]],
                                   [[2, 0, 0], [2, 2, 0]],
                                   [[9, 0, 0], [9, 2, 0]]],
                       uDegree=1, uKnots=[0, 1, 2, 2, 3])
        self.assertEqual(surface.evaluate_surface(s, Q(2), Q(1, 2)), (Q(2), Q(1), Q(0)))
        self.assertEqual(surface.normal(s, Q(2), Q(1, 2))['normal'], (Q(0), Q(0), Q(4)))

    def test_singular_patch_normal_reports_model_error(self):
        s = self.patch(controlNet=[[[0, 0, 0], [1, 0, 0]], [[2, 0, 0], [3, 0, 0]]])
        self.assert_error('SINGULAR_SURFACE', surface.normal, s, Q(1, 2), Q(1, 2))

    def test_spline_input_dof_and_fixed_constraints(self):
        for kind in ('bezier', 'nurbs'):
            entity = dict(id='c', type=kind, degree=2, controlPoints=[[0, 0], [2, 4], [4, 0]])
            for extras, expected in (({}, 6), ({'weights': [1, 2, 1]}, 9),
                                     ({'weights': [1, 2, 1], 'knots': [0, 0, 0, 1, 1, 1]}, 15)):
                if kind=='bezier' and 'knots' in extras: continue
                src = dict(entity, **extras)
                result = sketch.solve({'entities': [src]}, {})
                self.assertEqual(result['degreesOfFreedom'], expected)
                self.assertEqual(result['unboundInputCount'], expected)
                result = sketch.solve({'entities': [src], 'constraints': [dict(id='fix', type='fixed', a='c')]}, {})
                self.assertEqual(result['degreesOfFreedom'], 0)
                self.assertEqual(surface.evaluate_curve(result['entities'][0], Q(1, 2)), surface.evaluate_curve(surface.curve(src, {}), Q(1, 2)))

    def test_fixed_spline_fields_and_redundancy(self):
        entity = dict(id='c', type='bezier', controlPoints=[[0, 0], [1, 1]], weights=[1, 2])
        constraints = [dict(id='points', type='fixed', a='c.controlPoints'),
                       dict(id='weights', type='fixed', a='c.weights'),
                       dict(id='again', type='fixed', a='c')]
        result = sketch.solve({'entities': [entity], 'constraints': constraints}, {})
        self.assertEqual(result['degreesOfFreedom'], 0)
        self.assertEqual(result['redundant'], ['again'])
        result = sketch.solve({'entities': [entity], 'constraints': constraints[:1]}, {})
        self.assertEqual(result['degreesOfFreedom'], 2)

    def test_parameter_bound_spline_inputs(self):
        entity = dict(id='c', type='nurbs', degree=2,
                      controlPoints=[['zero', 0], [2, 'height'], [4, 0]], weights=[1, 'weight', 1])
        result = sketch.solve({'entities': [entity]}, {'zero': Q(0), 'height': Q(4), 'weight': Q(2)})
        self.assertEqual(result['degreesOfFreedom'], 6)
        entity['controlPoints'] = [['0', '0'], ['2', '4'], ['4', '0']]
        entity['weights'] = ['1', '2', '1']
        result = sketch.solve({'entities': [entity]}, {})
        self.assertEqual(result['degreesOfFreedom'], 0)

    def test_spline_tangency_reports_unsupported_operation(self):
        entities = [dict(id='c', type='bezier', controlPoints=[[0, 0], [1, 1]]),
                    dict(id='l', type='line', start=[0, 0], end=[1, 0])]
        self.assert_error('UNSUPPORTED_EXACT_OPERATION', sketch.solve,
                          {'entities': entities, 'constraints': [dict(id='t', type='tangent', a='c', b='l')]}, {})


if __name__ == '__main__':
    unittest.main(verbosity=2)
