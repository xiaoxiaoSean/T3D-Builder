import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))

import affine
from sketch import ModelError


class AffineTests(unittest.TestCase):
    def test_matrix_scale_translation_and_inverse_contains(self):
        source = {'primitives': [{'type': 'box', 'min': (Q(0), Q(0), Q(0)),
                                  'max': (Q(1), Q(2), Q(3))}]}
        primitive = affine.make(source, {'scale': [-2, 3, 4],
                                         'translation': [10, 20, 30]}, {})['primitives'][0]
        self.assertEqual(primitive['matrix'], ((-2, 0, 0), (0, 3, 0), (0, 0, 4)))
        self.assertEqual(primitive['determinant'], -24)
        self.assertEqual(affine.contains(primitive, (10, 20, 30)), 'boundary')
        self.assertEqual(affine.contains(primitive, (9, 23, 36)), 'inside')
        self.assertEqual(affine.contains(primitive, (12, 20, 30)), 'outside')

    def test_rotation_shear_and_singular_rejection(self):
        source = {'primitives': [{'type': 'box', 'min': (0, 0, 0), 'max': (1, 1, 1)}]}
        rotation = affine.make(source, {'matrix': [[0, -1, 0], [1, 0, 0], [0, 0, 1]]}, {})['primitives'][0]
        self.assertEqual(rotation['determinant'], 1)
        shear = affine.make(source, {'matrix': [[1, 1, 0], [0, 1, 0], [0, 0, 1]]}, {})['primitives'][0]
        self.assertEqual(shear['determinant'], 1)
        with self.assertRaises(ModelError) as caught:
            affine.make(source, {'matrix': [[1, 0, 0], [0, 0, 0], [0, 0, 1]]}, {})
        self.assertEqual(caught.exception.code, 'SINGULAR_TRANSFORM')

    def test_nonuniform_ellipsoid_bounds_and_exact_volume(self):
        source = {'primitives': [{'type': 'sphere', 'center': (1, 2, 3), 'radius': Q(2)}]}
        primitive = affine.make(source, {'scale': [2, 3, 4], 'translation': [5, 6, 7]}, {})['primitives'][0]
        measured = affine.measure(primitive)
        self.assertEqual(measured['volumeMm3'], {'piFactor': Q(256)})
        self.assertEqual(measured['centroid'], (7, 12, 19))
        self.assertEqual(measured['bounds']['min'], (3, 6, 11))
        self.assertEqual(measured['bounds']['max'], (11, 18, 27))
        self.assertEqual(affine.bounds(primitive), measured['bounds'])
        self.assertEqual(measured['areaMm2']['type'], 'surfaceIntegral')

    def test_surface_maps_control_net_and_preserves_uv_trim_weights_knots(self):
        surface = {
            'type': 'nurbs_surface', 'uDegree': 1, 'vDegree': 1,
            'controlNet': [[(0, 0, 0), (0, 1, 0)], [(1, 0, 0), (1, 1, 0)]],
            'weights': [[1, Q(2)], [Q(3), Q(4)]],
            'uKnots': [0, 0, 1, 1], 'vKnots': [0, 0, 1, 1],
            'uDomain': [0, 1], 'vDomain': [0, 1],
        }
        patch = {'type': 'exact_surface', 'surface': surface,
                 'uvLoop': [(0, 0), (1, 0), (1, 1), (0, 1)],
                 'uRange': [0, 1], 'vRange': [0, 1]}
        result = affine.transform_surface({'primitives': [patch]},
                                          {'matrix': [[-1, 0, 0], [0, 1, 0], [0, 0, 1]],
                                           'translation': [5, 6, 7]}, {})['primitives'][0]
        self.assertEqual(result['surface']['controlNet'][1][1], (4, 7, 7))
        self.assertEqual(result['surface']['weights'], surface['weights'])
        self.assertEqual(result['surface']['uKnots'], surface['uKnots'])
        self.assertEqual(result['uvLoop'], patch['uvLoop'])
        self.assertEqual(result['normalSemantics'], 'du_cross_dv')
        self.assertEqual(result['normalOrientation'], 'reversed')

    def test_composition_rotation_shear_and_snapshot(self):
        source = {'primitives': [{'type': 'box', 'min': (Q(0),)*3, 'max': (Q(1),)*3}]}
        spec = {'matrix': [[0, -1, 1], [1, 0, 0], [0, 0, 1]],
                'scale': [2, 3, -4], 'translation': [5, 6, 7]}
        p = affine.make(source, spec, {})['primitives'][0]
        self.assertEqual(affine.contains(p, (Q(3, 2), 7, 5)), 'inside')
        self.assertEqual(affine.contains(p, (5, 6, 7)), 'boundary')
        self.assertEqual(affine.bounds(p), {'min': (-2, 6, 3), 'max': (5, 8, 7)})
        self.assertEqual(affine.measure(p)['volumeMm3'], 24)
        source['primitives'][0]['max'] = (100, 100, 100)
        self.assertEqual(p['source']['primitives'][0]['max'], (1, 1, 1))

    def test_similarity_symbolic_area_and_negative_uniform_scale(self):
        p = affine.make({'primitives': [{'type': 'sphere', 'center': (0, 0, 0), 'radius': Q(2)}]},
                        {'scale': '-s'}, {'s': Q(3)})['primitives'][0]
        m = affine.measure(p)
        self.assertEqual(m['areaMm2'], {'piFactor': 144})
        self.assertEqual(m['volumeMm3'], {'piFactor': 288})
        self.assertEqual(affine.contains(p, (6, 0, 0)), 'boundary')
        self.assertEqual(affine.contains(p, (0, 0, 0)), 'inside')

    def test_sheared_sphere_support_radical(self):
        p = affine.make({'primitives': [{'type': 'sphere', 'center': (0, 0, 0), 'radius': Q(1)}]},
                        {'matrix': [[1, 1, 0], [0, 1, 0], [0, 0, 1]]}, {})['primitives'][0]
        self.assertEqual(affine.bounds(p)['max'][0], {'constant': 0, 'factor': 1, 'sqrt': 2})
        self.assertEqual(affine.contains(p, (1, 1, 0)), 'boundary')
        self.assertEqual(affine.contains(p, (Q(1, 2), Q(1, 2), 0)), 'inside')

    def test_disk_support_bounds_for_oblique_unit_axis_and_frustum(self):
        for kind in ('cylinder', 'frustum'):
            source = {'primitives': [{'type': kind, 'start': (Q(0),)*3,
                                     'axis': (Q(3, 5), Q(4, 5), Q(0)),
                                     'height': Q(5), 'radius': Q(1), 'endRadius': Q(2),
                                     'innerRadius': Q(0), 'end': (Q(3), Q(4), Q(0))}]}
            p = affine.make(source, {'matrix': [[1, 1, 0], [0, 1, 0], [0, 0, 1]]}, {})['primitives'][0]
            extent = affine.bounds(p)
            radius = 1 if kind == 'cylinder' else 2
            self.assertEqual(extent['min'], (Q(-1, 5), Q(-3, 5), -radius))
            self.assertEqual(extent['max'], (7 + Q(radius, 5), 4 + Q(3*radius, 5), radius))

    def test_curve_prism_stationary_bounds_and_volume(self):
        from sketch import BASE
        source = {'primitives': [{'type': 'curve_prism', 'frame': BASE['XY'], 'height': Q(2),
                                  'lower': [(Q(0), Q(0)), (Q(1), Q(0))],
                                  'upper': [(Q(0), Q(0)), (Q(1, 2), Q(2)), (Q(1), Q(0))]}]}
        p = affine.make(source, {}, {})['primitives'][0]
        m = affine.measure(p)
        self.assertEqual(m['volumeMm3'], Q(4, 3))
        bound = m['bounds']['max'][1]
        self.assertEqual(bound['type'], 'polynomialExtremum')
        self.assertIn([0, 4, -4], bound['polynomials'])
        self.assertEqual(m['areaMm2']['type'], 'surfaceIntegral')

    def test_complex_bounds_omitted_and_torus_volume_symbolic(self):
        source = {'primitives': [{'type': 'torus', 'center': (Q(0),)*3,
                                  'axisDirection': (0, 0, 1), 'majorRadiusSquared': Q(5),
                                  'minorRadius': Q(1)}]}
        p = affine.make(source, {'scale': 2}, {})['primitives'][0]
        m = affine.measure(p)
        self.assertNotIn('bounds', m)
        self.assertEqual(m['volumeMm3'], {'piPower': 2, 'factor': 16, 'sqrt': 5})
        self.assertEqual(m['areaMm2'], {'piPower': 2, 'factor': 16, 'sqrt': 5})

    def test_union_overlaps_are_counted_once(self):
        source = {'primitives': [{'type': 'box', 'min': (Q(0),)*3, 'max': (Q(2),)*3},
                                  {'type': 'box', 'min': (Q(1), Q(0), Q(0)), 'max': (Q(3), Q(2), Q(2))}]}
        p = affine.make(source, {'scale': [-1, 1, 1]}, {})['primitives'][0]
        m = affine.measure(p)
        self.assertEqual(m['volumeMm3'], 12)
        self.assertEqual(m['areaMm2'], 32)
        self.assertEqual(m['centroid'], (Q(-3, 2), 1, 1))
        self.assertEqual(affine.contains(p, (-1, 1, 1)), 'inside')

    def test_surface_normal_has_parametric_reflection_sign(self):
        import surface
        patch = {'type': 'exact_surface', 'surface': surface.surface({
            'controlNet': [[[0, 0, 0], [0, 1, 0]], [[1, 0, 0], [1, 1, 0]]]}, {})}
        result = affine.transform_surface(patch, {'scale': [-2, 3, 4]}, {})
        self.assertEqual(surface.normal(result['surface'], Q(1, 2), Q(1, 2))['normal'], (0, 0, -6))
        self.assertEqual(patch['surface']['controlNet'][1][1], (1, 1, 0))

    def test_invalid_specs(self):
        source = {'primitives': [{'type': 'box', 'min': (Q(0),)*3, 'max': (Q(1),)*3}]}
        for spec in ({'scale': 0}, {'scale': [1, 0, 1]}, {'matrix': [[1, 0, 0]]},
                     {'translation': [0, 0]}, {'scale': True}, {'scale': 1.5}):
            with self.subTest(spec=spec), self.assertRaises(ModelError):
                affine.make(source, spec, {})

    def test_surface_and_shell_are_not_solid_affines(self):
        for kind in ('exact_surface', 'surface_shell'):
            with self.assertRaises(ModelError):
                affine.make({'primitives': [{'type': kind}]}, {}, {})


if __name__ == '__main__':
    unittest.main()
