"""General CSG Boolean primitive regressions (source-stage only).

Exact classification and enclosure bounds are checked directly; overlapping mass
properties must stay explicitly unsupported while enclosure-disjoint union and
subtract compose exact moments/composite inertia, and display data must be well
formed. These tests are recorded for a later run; under the current static-only
development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import csg
import geometry


def box(lo, hi):
    return {'primitives': [{'type': 'box', 'min': tuple(Q(v) for v in lo),
                            'max': tuple(Q(v) for v in hi)}]}


LEFT = box((0, 0, 0), (2, 2, 2))
RIGHT = box((1, 1, 1), (3, 3, 3))


def primitive(operation):
    return csg.make(operation, LEFT, RIGHT)['primitives'][0]


class GeneralCsg(unittest.TestCase):
    def assert_error(self, code, function, *args):
        with self.assertRaises(Exception) as caught:  # ModelError without importing test helpers
            function(*args)
        self.assertEqual(caught.exception.code, code)

    def test_make_validates_operation_operands_and_copies(self):
        for operation in ('union', 'subtract', 'intersect'):
            self.assertEqual(primitive(operation)['operation'], operation)
        self.assert_error('INVALID_PARAMETER', csg.make, 'xor', LEFT, RIGHT)
        surface = {'primitives': [{'type': 'exact_surface', 'surface': {}}]}
        self.assert_error('INVALID_SOLID', csg.make, 'union', LEFT, surface)
        self.assert_error('INVALID_SOLID', csg.make, 'union', LEFT, {'primitives': []})
        made = csg.make('union', LEFT, RIGHT)['primitives'][0]
        LEFT['primitives'][0]['max'] = (Q(9), Q(9), Q(9))
        self.assertEqual(csg.contains(made, (Q(1, 2), Q(1, 2), Q(1, 2))), 'inside')
        self.assertEqual(made['left']['primitives'][0]['max'], (Q(2), Q(2), Q(2)))

    def test_three_valued_classification(self):
        points = {
            'both': (Q(3, 2), Q(3, 2), Q(3, 2)),
            'left_only': (Q(1, 2), Q(1, 2), Q(1, 2)),
            'right_only': (Q(5, 2), Q(5, 2), Q(5, 2)),
            'neither': (Q(4), Q(4), Q(4)),
            'left_face_right_inside': (Q(2), Q(3, 2), Q(3, 2)),
            'left_face_right_outside': (Q(2), Q(1, 2), Q(1, 2)),
        }
        expected = {
            'union': {'both': 'inside', 'left_only': 'inside', 'right_only': 'inside',
                      'neither': 'outside', 'left_face_right_inside': 'boundary',
                      'left_face_right_outside': 'boundary'},
            'intersect': {'both': 'inside', 'left_only': 'outside', 'right_only': 'outside',
                          'neither': 'outside', 'left_face_right_inside': 'boundary',
                          'left_face_right_outside': 'outside'},
            'subtract': {'both': 'outside', 'left_only': 'inside', 'right_only': 'outside',
                         'neither': 'outside', 'left_face_right_inside': 'outside',
                         'left_face_right_outside': 'boundary'},
        }
        for operation, table in expected.items():
            made = primitive(operation)
            for name, point in points.items():
                with self.subTest(operation=operation, point=name):
                    self.assertEqual(csg.contains(made, point), table[name])
                    self.assertEqual(geometry.contains(made, point), table[name])

    def test_nested_csg_classification(self):
        inner = csg.make('union', LEFT, RIGHT)['primitives'][0]
        outer = csg.make('subtract', {'primitives': [inner]},
                         {'primitives': [{'type': 'box', 'min': (Q(1), Q(1), Q(1)),
                                          'max': (Q(3), Q(3), Q(3))}]})['primitives'][0]
        self.assertEqual(csg.contains(outer, (Q(1, 2), Q(1, 2), Q(1, 2))), 'inside')
        self.assertEqual(csg.contains(outer, (Q(2), Q(1, 2), Q(1, 2))), 'boundary')
        self.assertEqual(csg.contains(outer, (Q(5, 2), Q(5, 2), Q(5, 2))), 'outside')

    def test_bounds_are_exact_enclosures(self):
        union = csg.bounds(primitive('union'))
        self.assertEqual(union['min'], (Q(0), Q(0), Q(0)))
        self.assertEqual(union['max'], (Q(3), Q(3), Q(3)))
        self.assertEqual(union['kind'], 'enclosure')
        self.assertEqual(union['trueBoundsStatus'], 'unsupported')
        subtract = csg.bounds(primitive('subtract'))
        self.assertEqual((subtract['min'], subtract['max']), ((Q(0), Q(0), Q(0)), (Q(2), Q(2), Q(2))))

    def test_measure_stays_explicitly_unsupported_for_overlapping_operands(self):
        self.assert_error('UNSUPPORTED_EXACT_OPERATION', csg.measure, primitive('union'))
        with self.assertRaises(Exception) as caught:
            geometry.measure({'primitives': [primitive('union')]})
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')
        self.assertEqual(caught.exception.details.get('operation'), 'union')

    def test_enclosure_disjoint_union_and_subtract_compose_exact_moments(self):
        left = box((0, 0, 0), (2, 2, 2))
        right = box((5, 0, 0), (6, 1, 1))
        measured = geometry.measure(csg.make('union', left, right))
        self.assertEqual(measured['volumeMm3'], Q(9))
        self.assertEqual(measured['centroid'], [Q(3, 2), Q(17, 18), Q(17, 18)])
        self.assertEqual(measured['measureStatus'], 'exact-partial')
        self.assertEqual(measured['bounds']['min'], (Q(0), Q(0), Q(0)))
        self.assertEqual(measured['bounds']['max'], (Q(6), Q(2), Q(2)))
        self.assertEqual(measured['measureBasis'],
                         'operand enclosure bounds are disjoint, so mass properties add exactly')
        # Central inertia is derived from the composed moments, not approximated:
        # 8*(4+4)/12 + 1*(1+1)/12 plus the parallel-axis terms about the union centroid.
        self.assertEqual(measured['centralInertiaTensor'][0][0], Q(107, 18))
        subtracted = geometry.measure(csg.make('subtract', left, right))
        self.assertEqual(subtracted['volumeMm3'], Q(8))
        self.assertEqual(subtracted['geometryKind'], 'csg-subtract')
        self.assertEqual(subtracted['measureStatus'], 'exact-partial')

    def test_identical_operands_are_simplified_or_rejected(self):
        unified = csg.make('union', LEFT, box((0, 0, 0), (2, 2, 2)))
        self.assertEqual(unified['primitives'][0]['type'], 'box')
        intersected = csg.make('intersect', LEFT, box((0, 0, 0), (2, 2, 2)))
        self.assertEqual(intersected['primitives'][0]['type'], 'box')
        with self.assertRaises(Exception) as caught:
            csg.make('subtract', LEFT, box((0, 0, 0), (2, 2, 2)))
        self.assertEqual(caught.exception.code, 'NO_SOLID')
        self.assert_error('NO_SOLID', csg.measure,
                          csg.make('intersect', LEFT, box((5, 0, 0), (6, 1, 1)))['primitives'][0])

    def test_display_mesh_is_presentation_only_and_well_formed(self):
        rendered = csg.display(primitive('subtract'), '0.5')
        self.assertEqual(len(rendered['triangles']) % 3, 0)
        self.assertGreater(len(rendered['triangles']), 0)
        count = len(rendered['vertices'])
        self.assertTrue(all(len(point) == 3 and all(isinstance(value, float) for value in point)
                            for point in rendered['vertices']))
        self.assertTrue(all(isinstance(index, int) and 0 <= index < count
                            for index in rendered['triangles']))


if __name__ == '__main__':
    unittest.main()
