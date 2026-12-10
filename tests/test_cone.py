"""Standalone cone/frustum regressions. Integration belongs to the parent chat."""
import collections
import math
import pathlib
import sys
import unittest
from fractions import Fraction as Q
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import cone
import geometry
from sketch import BASE, ModelError, add, cross, dot, mul, sub


ARBITRARY = {'origin': [10, -20, 30], 'normal': ['2/3', '-2/3', '1/3'],
             'xAxis': ['2/3', '1/3', '-2/3']}
PLACEMENTS = [{'origin': list(frame['origin']), 'xAxis': list(frame['xAxis']),
               'normal': list(mul(frame['normal'], sign))}
              for frame in BASE.values() for sign in (1, -1)] + [ARBITRARY]


def evaluate(value):
    if isinstance(value, Q):
        return float(value)
    if value.get('type') in ('Min', 'Max'):
        return (min if value['type'] == 'Min' else max)(map(evaluate, value['args']))
    return float(value['constant']) + float(value['factor']) * math.sqrt(float(value['sqrt']))


class ExactCone(unittest.TestCase):
    def assert_error(self, code, function, *args):
        with self.assertRaises(ModelError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)

    def test_make_defaults_and_parameter_expressions(self):
        p = cone.make({'bottomRadius': 'r/2', 'height': 'h+1'}, {'r': Q(6), 'h': Q(3)})
        self.assertEqual(p, {'type': 'frustum', 'start': (0, 0, 0), 'end': (0, 0, 4),
                             'radius': 3, 'endRadius': 0, 'innerRadius': 0, 'height': 4,
                             'axis': (0, 0, 1), 'xAxis': (1, 0, 0), 'yAxis': (0, 1, 0)})
        for bottom, top, kind in ((0, 2, 'frustum'), (2, 0, 'frustum'), (2, 2, 'cylinder'),
                                  (2, 3, 'frustum'), (3, 2, 'frustum')):
            with self.subTest(bottom=bottom, top=top):
                result = cone.make({'bottomRadius': bottom, 'topRadius': top, 'height': 4}, {})
                self.assertEqual(result['type'], kind)
                self.assertEqual((result['radius'], result['endRadius']), (bottom, top))

    def test_invalid_radii_height_and_missing_fields(self):
        for bottom, top in ((0, 0), (-1, 0), (0, -1), (-1, 1), (1, -1), (-1, -1)):
            with self.subTest(bottom=bottom, top=top):
                self.assert_error('INVALID_PARAMETER', cone.make,
                                  {'bottomRadius': bottom, 'topRadius': top, 'height': 2}, {})
        for key in ('bottomRadius', 'topRadius', 'height'):
            for value in (True, None, 'nan', 'inf', '1/0'):
                with self.subTest(key=key, value=value):
                    self.assert_error('INVALID_PARAMETER', cone.make,
                                      {**{'bottomRadius': 2, 'topRadius': 1, 'height': 3}, key: value}, {})
        for height in (0, -1):
            self.assert_error('INVALID_PARAMETER', cone.make, {'bottomRadius': 1, 'height': height}, {})
        for spec in (None, [], {}, {'height': 2}, {'bottomRadius': 1}, {'bottomRadius': 0, 'height': 2}):
            self.assert_error('INVALID_PARAMETER', cone.make, spec, {})
        self.assert_error('INVALID_FRAME', cone.make,
                          {'bottomRadius': 1, 'height': 2, 'placement': {**ARBITRARY, 'normal': [1, 1, 1]}}, {})

    def test_placement_contains_and_existing_measure(self):
        for placement in PLACEMENTS:
            for bottom, top in ((3, 0), (0, 3), (3, 1), (1, 3), (2, 2)):
                with self.subTest(placement=placement, bottom=bottom, top=top):
                    p = cone.make({'bottomRadius': bottom, 'topRadius': top, 'height': 4,
                                   'placement': placement}, {})
                    self.assertEqual(p['start'], tuple(placement['origin']))
                    self.assertEqual(p['end'], add(p['start'], mul(p['axis'], 4)))
                    middle = add(p['start'], mul(p['axis'], 2))
                    radius = Q(bottom + top, 2)
                    for point, state in ((middle, 'inside'), (p['start'], 'boundary'), (p['end'], 'boundary'),
                                         (add(middle, mul(p['xAxis'], radius)), 'boundary'),
                                         (add(middle, mul(p['xAxis'], radius + Q(1, 10**30))), 'outside'),
                                         (add(middle, mul(p['xAxis'], radius - Q(1, 10**30))), 'inside'),
                                         (sub(p['start'], p['axis']), 'outside'),
                                         (add(p['end'], p['axis']), 'outside')):
                        self.assertEqual(geometry.contains(p, point), state)
                    result = geometry.measure({'primitives': [p]})
                    total = Q(bottom**2 + bottom * top + top**2)
                    self.assertEqual(result['volumeMm3'], {'piFactor': 4 * total / 3})
                    fraction = Q(bottom**2 + 2 * bottom * top + 3 * top**2, 4 * total)
                    self.assertEqual(result['centroid'], add(p['start'], mul(p['axis'], 4 * fraction)))

    def test_bounds_are_true_endpoint_disk_supports(self):
        for placement in PLACEMENTS:
            for bottom, top in ((3, 0), (0, 3), (3, 1), (1, 3), (2, 2)):
                with self.subTest(placement=placement, bottom=bottom, top=top):
                    p = cone.make({'bottomRadius': bottom, 'topRadius': top, 'height': 4,
                                   'placement': placement}, {})
                    result = cone.bounds(p)
                    for i in range(3):
                        disk_factor = math.sqrt(float(1 - p['axis'][i]**2))
                        for name, sign, extremum in (('min', -1, min), ('max', 1, max)):
                            expected = extremum(float(p[end][i]) + sign * radius * disk_factor
                                                for end, radius in (('start', bottom), ('end', top)))
                            self.assertAlmostEqual(evaluate(result[name][i]), expected, places=12)
        self.assertEqual(cone.bounds(cone.make({'bottomRadius': 3, 'height': 4}, {})),
                         {'min': (-3, -3, 0), 'max': (3, 3, 4)})

    def test_bounds_preserve_explicit_symbolic_min_max_and_exact_radicals(self):
        p = cone.make({'bottomRadius': 3, 'topRadius': 1, 'height': 4, 'placement': ARBITRARY}, {})
        result = cone.bounds(p)
        self.assertEqual(result['min'][0], {'type': 'Min', 'args': (
            {'constant': Q(10), 'factor': Q(-1), 'sqrt': Q(5)},
            {'constant': Q(38, 3), 'factor': Q(-1), 'sqrt': Q(5, 9)})})
        self.assertEqual(result['max'][2], {'type': 'Max', 'args': (
            {'constant': Q(30), 'factor': Q(1), 'sqrt': Q(8)},
            {'constant': Q(94, 3), 'factor': Q(1), 'sqrt': Q(8, 9)})})
        # The endpoint winning support depends on both axis sign and radius slope.
        self.assertLess(evaluate(result['min'][0]), float(p['start'][0]))
        self.assertGreater(evaluate(result['max'][2]), float(p['end'][2]))

    def test_mesh_closed_outward_nondegenerate_and_single_apex(self):
        for placement in PLACEMENTS:
            for bottom, top in ((3, 0), (0, 3), (3, 1), (1, 3), (2, 2)):
                with self.subTest(placement=placement, bottom=bottom, top=top):
                    p = cone.make({'bottomRadius': bottom, 'topRadius': top, 'height': 4,
                                   'placement': placement}, {})
                    result = cone.mesh(p, Q(1, 20))
                    vertices, triangles, n = result['vertices'], result['triangles'], result['circleSegments']
                    self.assertEqual(len(vertices), len(set(vertices)))
                    self.assertEqual(len(vertices), 2 * n + 2 if bottom and top else n + 2)
                    self.assertEqual(len(triangles), (4 * n if bottom and top else 2 * n) * 3)
                    for end, radius in (('start', bottom), ('end', top)):
                        if radius == 0:
                            self.assertEqual(vertices.count(tuple(map(float, p[end]))), 1)
                    edges, directed = collections.Counter(), collections.Counter()
                    interior = tuple(map(float, add(p['start'], mul(p['axis'], 2))))
                    volume = 0
                    for k in range(0, len(triangles), 3):
                        indices = triangles[k:k + 3]
                        self.assertEqual(len(set(indices)), 3)
                        a, b, c = (vertices[index] for index in indices)
                        normal = cross(sub(b, a), sub(c, a))
                        self.assertGreater(dot(normal, normal), 0)
                        self.assertGreater(dot(normal, sub(a, interior)), 0)
                        volume += dot(sub(a, interior), cross(sub(b, interior), sub(c, interior))) / 6
                        for left, right in zip(indices, indices[1:] + indices[:1]):
                            edges[tuple(sorted((left, right)))] += 1
                            directed[left, right] += 1
                    self.assertEqual(set(edges.values()), {2})
                    self.assertTrue(all(directed[b, a] == count == 1 for (a, b), count in directed.items()))
                    self.assertEqual(len(vertices) - len(edges) + len(triangles) // 3, 2)
                    expected = n * math.sin(math.tau / n) / 2 * 4 * (bottom**2 + bottom * top + top**2) / 3
                    self.assertAlmostEqual(volume, expected, places=10)

    def test_mesh_deviation_and_equal_circle_segmentation(self):
        p = cone.make({'bottomRadius': 3, 'topRadius': 1, 'height': 4}, {})
        counts = []
        for deviation in (10, 1, Q(1, 10), Q(1, 1000)):
            n = cone.mesh(p, deviation)['circleSegments']
            expected = max(12, math.ceil(math.pi / (2 * math.asin(math.sqrt(min(1, float(deviation) / 6))))))
            self.assertEqual(n, expected)
            self.assertLessEqual(6 * math.sin(math.pi / (2 * n))**2, float(deviation))
            counts.append(n)
            for bottom, top in ((3, 0), (0, 3), (1, 3), (3, 3)):
                other = cone.make({'bottomRadius': bottom, 'topRadius': top, 'height': 4}, {})
                self.assertEqual(cone.mesh(other, deviation)['circleSegments'], n)
        self.assertEqual(counts, sorted(counts))

    def test_mesh_invalid_deviation_budgets_and_coordinate_collapse(self):
        p = cone.make({'bottomRadius': 3, 'height': 4}, {})
        for deviation in (0, -1, True, None, 'nan', 'inf', float('nan'), float('inf')):
            self.assert_error('INVALID_PARAMETER', cone.mesh, p, deviation)
        self.assert_error('MESH_TOO_LARGE', cone.mesh, p, Q(1, 10**1000))
        with patch.object(cone, 'MAX_CIRCLE_SEGMENTS', 11):
            self.assert_error('MESH_TOO_LARGE', cone.mesh, p, 1)
        with patch.object(cone, 'MAX_MESH_TRIANGLES', 23):
            self.assert_error('MESH_TOO_LARGE', cone.mesh, p, 1)
        tiny = cone.make({'bottomRadius': Q(1, 10**20), 'height': 4,
                          'placement': {'origin': [10**9, 10**9, 10**9],
                                        'normal': [0, 0, 1], 'xAxis': [1, 0, 0]}}, {})
        self.assert_error('MODEL_LIMIT', cone.mesh, tiny, 1)


if __name__ == '__main__':
    unittest.main()
