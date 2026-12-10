"""Standalone analytic ellipsoid regressions, with no worker integration edits."""
import collections
import json
import math
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import ellipsoid
from sketch import BASE, ModelError, cross, dot, json_exact, sub


ROTATED = {'origin': [10, 20, 30], 'normal': [0, 0, 1],
           'xAxis': ['3/5', '4/5', 0]}


class ExactEllipsoid(unittest.TestCase):
    def assert_model_error(self, code, function, *args):
        with self.assertRaises(ModelError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)

    def test_make_defaults_parameters_and_exclusive_radius(self):
        p = ellipsoid.make({'radius': 'r/2'}, {'r': Q(6)})
        self.assertEqual(p['type'], 'ellipsoid')
        self.assertEqual(p['center'], (0, 0, 0))
        self.assertEqual(p['radii'], (3, 3, 3))
        self.assertEqual(p['frame'], BASE['XY'])
        for spec in ({}, {'radius': 1, 'radii': [1, 1, 1]}, {'radius': 0},
                     {'radius': -1}, {'radii': [1, 2]}, {'radii': [1, 2, 0]},
                     {'radius': True}, {'radius': 'nan'}, {'radii': [1, 1, '1/0']},
                     {'radius': 1, 'center': [0, 0]}):
            with self.subTest(spec=spec), self.assertRaises(ModelError):
                ellipsoid.make(spec, {})

    def test_placement_transforms_local_center_and_reuses_framespec(self):
        p = ellipsoid.make({'radii': [3, 2, 1], 'center': [5, 0, 2], 'placement': ROTATED}, {})
        self.assertEqual(p['center'], (13, 24, 32))
        self.assertEqual(p['frame']['yAxis'], (Q(-4, 5), Q(3, 5), 0))
        # Approximate axes are accepted and projected onto an exact rational frame.
        scaled = {**ROTATED, 'xAxis': [1, 1, 0]}
        adjusted = ellipsoid.make({'radius': 1, 'placement': scaled}, {})
        frame = adjusted['frame']
        self.assertTrue(frame['adjusted'])
        self.assertEqual(dot(frame['xAxis'], frame['xAxis']), 1)
        self.assertEqual(dot(frame['normal'], frame['normal']), 1)
        self.assertEqual(dot(frame['xAxis'], frame['normal']), 0)
        self.assertEqual(frame['yAxis'], cross(frame['normal'], frame['xAxis']))
        self.assertEqual(frame['xAxis'][2], 0)
        self.assertGreater(dot(frame['xAxis'], (1, 1, 0)), 0)

    def test_contains_exact_boundary_and_tiny_displacement(self):
        p = ellipsoid.make({'radii': [3, 2, 1]}, {})
        for point, state in (([0, 0, 0], 'inside'), ([3, 0, 0], 'boundary'),
                             (['2.9999999999999999999999', 0, 0], 'inside'),
                             (['3.0000000000000000000001', 0, 0], 'outside'),
                             (['9/5', '8/5', 0], 'boundary')):
            self.assertEqual(ellipsoid.contains(p, point), state)
        rotated = ellipsoid.make({'radii': [5, 2, 1], 'placement': ROTATED}, {})
        self.assertEqual(ellipsoid.contains(rotated, [13, 24, 30]), 'boundary')
        self.assertEqual(ellipsoid.contains(rotated, [10, 20, 31]), 'boundary')

    def test_sphere_measure_is_exact(self):
        result = ellipsoid.measure(ellipsoid.make({'radius': 2}, {}))
        self.assertEqual(result['volumeMm3'], {'piFactor': Q(32, 3)})
        self.assertEqual(result['areaMm2'], {'piFactor': 16})
        self.assertEqual(result['bounds'], {'min': (-2, -2, -2), 'max': (2, 2, 2)})
        self.assertEqual(result['centralSecondMoment'][0][0], {'piFactor': Q(128, 15)})
        self.assertEqual(result['centralInertiaTensor'][2][2], {'piFactor': Q(256, 15)})

    def test_rotated_bounds_are_true_support_radicals(self):
        p = ellipsoid.make({'radii': [3, 2, 1], 'placement': ROTATED}, {})
        result = ellipsoid.measure(p)
        self.assertEqual(result['bounds']['max'][0], {'constant': 10, 'factor': 1, 'sqrt': Q(29, 5)})
        self.assertEqual(result['bounds']['min'][1], {'constant': 20, 'factor': -1, 'sqrt': Q(36, 5)})
        self.assertEqual(result['bounds']['min'][2], 29)
        self.assertEqual(result['bounds']['max'][2], 31)

    def test_general_area_has_defined_exact_integral(self):
        p = ellipsoid.make({'radii': ['1/2', '2/3', '3/4']}, {})
        area = ellipsoid.measure(p)['areaMm2']
        self.assertEqual(area['type'], 'definiteIntegral')
        self.assertEqual(area['parameters'], {'a': Q(1, 2), 'b': Q(2, 3), 'c': Q(3, 4)})
        self.assertEqual(area['variables'][0]['upper'], {'piFactor': 1})
        self.assertEqual(area['variables'][1]['upper'], {'piFactor': 2})
        self.assertIn('sqrt(', area['integrand'])
        # Independent cross-product Jacobian for the stated spherical parametrization.
        a, b, c = 0.5, 2 / 3, 0.75
        theta, phi = 0.7, 1.3
        dt = (a * math.cos(theta) * math.cos(phi), b * math.cos(theta) * math.sin(phi), -c * math.sin(theta))
        dp = (-a * math.sin(theta) * math.sin(phi), b * math.sin(theta) * math.cos(phi), 0)
        expected = math.sqrt(dot(cross(dt, dp), cross(dt, dp)))
        integrand = math.sin(theta) * math.sqrt(b*b*c*c*math.sin(theta)**2*math.cos(phi)**2 +
                    a*a*c*c*math.sin(theta)**2*math.sin(phi)**2 + a*a*b*b*math.cos(theta)**2)
        self.assertAlmostEqual(integrand, expected)

    def test_rotated_translated_second_moments_parallel_axis(self):
        result = ellipsoid.measure(ellipsoid.make({'radii': [3, 2, 1], 'placement': ROTATED}, {}))
        central = [[entry['piFactor'] for entry in row] for row in result['centralSecondMoment']]
        moment = [[entry['piFactor'] for entry in row] for row in result['secondMoment']]
        inertia = [[entry['piFactor'] for entry in row] for row in result['inertiaTensor']]
        self.assertEqual(central[0][0], Q(232, 25))
        self.assertEqual(central[0][1], Q(96, 25))
        self.assertEqual(central[1][1], Q(288, 25))
        self.assertEqual(central[2][2], Q(8, 5))
        center = (10, 20, 30)
        for i in range(3):
            for j in range(3):
                self.assertEqual(moment[i][j] - central[i][j], 8 * center[i] * center[j])
                self.assertEqual(inertia[i][j], (sum(moment[k][k] for k in range(3)) if i == j else 0) - moment[i][j])

    def test_sections_empty_tangent_and_ellipse(self):
        p = ellipsoid.make({'radii': [3, 2, 1]}, {})
        for z, classification, level in ((0, 'ellipse', 1), (1, 'tangent', 0),
                                        ('1.00000000000000000001', 'empty', None),
                                        (-1, 'tangent', 0)):
            with self.subTest(z=z):
                section = ellipsoid.section(p, {**BASE['XY'], 'origin': [0, 0, z]})
                self.assertEqual(section['classification'], classification)
                if level is not None:
                    self.assertEqual(section['radiusLevel'], level)
                self.assertEqual(len(section['curves']), int(classification == 'ellipse'))
                self.assertEqual(len(section['points']), int(classification == 'tangent'))
        section = ellipsoid.section(p, BASE['XY'])
        self.assertEqual(section['matrix'], ((Q(1, 9), 0, 0), (0, Q(1, 4), 0), (0, 0, -1)))

    def test_oblique_section_matrix_matches_world_quadratic(self):
        p = ellipsoid.make({'radii': [3, 2, 1], 'placement': ROTATED}, {})
        plane = {'origin': [10, 20, 30], 'normal': [1, 2, 3]}
        section = ellipsoid.section(p, plane)
        self.assertEqual(section['classification'], 'ellipse')
        f = section['frame']
        self.assertEqual(dot(f['normal'], f['xAxis']), 0)
        self.assertEqual(dot(f['normal'], f['yAxis']), 0)
        for u, v in ((Q(0), Q(0)), (Q(1, 3), Q(-2, 5)), (Q(4), Q(2))):
            homogeneous = (u, v, Q(1))
            value = sum(homogeneous[i] * section['matrix'][i][j] * homogeneous[j]
                        for i in range(3) for j in range(3))
            point = tuple(f['origin'][i] + u*f['xAxis'][i] + v*f['yAxis'][i] for i in range(3))
            delta = sub(point, p['center'])
            world_value = sum((dot(delta, p['frame'][key]) / radius)**2
                              for key, radius in zip(('xAxis', 'yAxis', 'normal'), p['radii'])) - 1
            self.assertEqual(value, world_value)

    def test_oblique_tangent_and_nonorthogonal_plane_basis(self):
        p = ellipsoid.make({'radius': 1}, {})
        result = ellipsoid.section(p, {'origin': ['3/5', '4/5', 0], 'normal': [3, 4, 0]})
        self.assertEqual(result['classification'], 'tangent')
        self.assertEqual(result['worldCenter'], (Q(3, 5), Q(4, 5), 0))
        result = ellipsoid.section(p, {'origin': [0, 0, '1/2'], 'normal': [0, 0, 7],
                                       'xAxis': [2, 0, 0], 'yAxis': [1, 3, 0]})
        self.assertEqual(result['matrix'], ((4, 2, 0), (2, 10, 0), (0, 0, Q(-3, 4))))
        self.assertEqual(result['radiusLevel'], Q(3, 4))

    def test_plane_rejects_invalid_normal_and_basis(self):
        p = ellipsoid.make({'radius': 1}, {})
        for plane in ({}, {'origin': [0, 0, 0], 'normal': [0, 0, 0]},
                      {'origin': [0, 0, 0], 'normal': [0, 0, 1], 'xAxis': [0, 0, 1]},
                      {'origin': [0, 0, 0], 'normal': [0, 0, 1], 'xAxis': [1, 0, 0], 'yAxis': [2, 0, 0]}):
            self.assert_model_error('INVALID_PLANE', ellipsoid.section, p, plane)

    def test_mesh_watertight_orientation_and_euler_characteristic(self):
        p = ellipsoid.make({'radii': [3, 2, 1], 'placement': ROTATED}, {})
        result = ellipsoid.mesh(p, '1/5')
        vertices, triangles = result['vertices'], result['triangles']
        self.assertEqual(len(vertices), len(set(vertices)))
        edges = collections.Counter()
        directed = collections.Counter()
        signed_volume = 0
        for i in range(0, len(triangles), 3):
            ids = triangles[i:i+3]
            a, b, c = (vertices[index] for index in ids)
            normal = cross(sub(b, a), sub(c, a))
            middle = tuple((a[k] + b[k] + c[k]) / 3 for k in range(3))
            self.assertGreater(dot(normal, sub(middle, p['center'])), 0)
            signed_volume += dot(sub(a, p['center']), cross(sub(b, p['center']), sub(c, p['center']))) / 6
            for x, y in zip(ids, ids[1:] + ids[:1]):
                edges[tuple(sorted((x, y)))] += 1
                directed[(x, y)] += 1
        self.assertTrue(all(count == 2 for count in edges.values()))
        self.assertTrue(all(directed[(x, y)] == directed[(y, x)] == 1 for x, y in edges))
        self.assertEqual(len(vertices) - len(edges) + len(triangles)//3, 2)
        self.assertLess(signed_volume, 8 * math.pi)
        for vertex in vertices:
            d = sub(vertex, p['center'])
            value = sum((dot(d, p['frame'][key]) / radius)**2
                        for key, radius in zip(('xAxis', 'yAxis', 'normal'), p['radii']))
            self.assertAlmostEqual(value, 1)

    def test_mesh_conservative_bound_and_refinement(self):
        p = ellipsoid.make({'radii': [3, 2, 1]}, {})
        coarse, fine = ellipsoid.mesh(p, '1/2'), ellipsoid.mesh(p, '1/10')
        self.assertGreater(len(fine['triangles']), len(coarse['triangles']))
        for result, tolerance in ((coarse, Q(1, 2)), (fine, Q(1, 10))):
            bound = result['deviationBound']['constant'] + result['deviationBound']['plus']
            self.assertLessEqual(bound, tolerance)
            # Sample each nonpolar parameter triangle at the barycenter.
            n, m = result['latitudeSegments'], result['longitudeSegments']
            for i in range(1, n - 1):
                j = m - 1  # Include the welded seam interval.
                theta = math.pi * (i + Q(2, 3)) / n
                phi = 2 * math.pi * (j + Q(1, 3)) / m
                surface_point = (3*math.sin(theta)*math.cos(phi),
                                 2*math.sin(theta)*math.sin(phi), math.cos(theta))
                ids = (1 + (i-1)*m + j, 1 + i*m + j, 1 + i*m)
                triangle_point = tuple(sum(result['vertices'][k][axis] for k in ids)/3 for axis in range(3))
                self.assertLessEqual(math.dist(surface_point, triangle_point), float(bound))

    def test_mesh_explicit_limits_and_invalid_deviations(self):
        p = ellipsoid.make({'radius': 1}, {})
        for deviation in (0, -1, 'nan', 'inf', True, None):
            self.assert_model_error('INVALID_PARAMETER', ellipsoid.mesh, p, deviation)
        self.assert_model_error('MODEL_LIMIT', ellipsoid.mesh, p, '1e-12')
        large = ellipsoid.make({'radius': 1, 'center': [1000000000, 0, 0]}, {})
        self.assert_model_error('MODEL_LIMIT', ellipsoid.mesh, large, '1e-10')

    def test_exact_outputs_serialize_without_floats(self):
        p = ellipsoid.make({'radii': ['1/2', '2/3', '3/4'], 'placement': ROTATED}, {})
        outputs = [p, ellipsoid.measure(p), ellipsoid.section(p, BASE['XY'])]
        def check(value):
            self.assertNotIsInstance(value, float)
            if isinstance(value, dict):
                for item in value.values():
                    check(item)
            elif isinstance(value, (tuple, list)):
                for item in value:
                    check(item)
        check(outputs)
        self.assertIn('piFactor', json.dumps(json_exact(outputs)))


if __name__ == '__main__':
    unittest.main()
