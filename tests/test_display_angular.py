"""Angular display tolerance converted to conservative chord deviation (recorded, static-stage only).

For deviation-driven curved analytic families the largest characteristic radius
turns a maximum angular step into a sagitta; the effective chord deviation is
the smaller of the requested chord deviation and that sagitta. Fixed-grid
families report that angular control does not apply. These tests are recorded
for a later run; under the current static-only development instruction they are
not executed.
"""
import math
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import presentation
import worker
from sketch import ModelError, json_exact

CYLINDER = {'type': 'cylinder', 'start': (Q(0), Q(0), Q(0)), 'end': (Q(0), Q(0), Q(10)),
            'axis': (Q(0), Q(0), Q(1)), 'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
            'height': Q(10), 'radius': Q(5), 'innerRadius': Q(0)}


def cylinder_session():
    return worker.Session({'format': 't3bp', 'version': 1, 'units': 'mm', 'fdmFriendly': True, 'parameters': {},
                           'features': [{'id': 'c', 'type': 'imported_solid', 'name': 'C',
                                         'spec': {'sourceFormat': 'internal', 'family': 'axial', 'entityCount': 1,
                                                  'primitives': json_exact([CYLINDER])}}]})


class DisplayAngular(unittest.TestCase):
    def test_sagitta_uses_largest_radius(self):
        effective, report = presentation.angular_effective_deviation({'primitives': [CYLINDER]}, Q(2), 60)
        self.assertAlmostEqual(effective, 5 * (1 - math.cos(math.radians(30))), places=12)
        self.assertEqual(report['families'], ['cylinder'])
        self.assertEqual(report['scope'], 'deviation_driven_analytic_families')
        self.assertTrue(report['applied'])
        self.assertEqual(report['conservativeRadiusMm'], 5.0)

    def test_chord_deviation_wins_when_stricter(self):
        effective, report = presentation.angular_effective_deviation({'primitives': [CYLINDER]}, Q(1, 100), 60)
        self.assertEqual(effective, 0.01)
        self.assertTrue(report['applied'])

    def test_tiny_angle_clamps_to_display_floor(self):
        effective, _ = presentation.angular_effective_deviation({'primitives': [CYLINDER]}, Q(2), 0.1)
        self.assertEqual(effective, 0.0001)

    def test_planar_shape_reports_not_applicable(self):
        box = {'primitives': [{'type': 'box', 'min': (Q(0), Q(0), Q(0)), 'max': (Q(1), Q(1), Q(1))}]}
        effective, report = presentation.angular_effective_deviation(box, Q(2), 30)
        self.assertEqual(effective, 2.0)
        self.assertFalse(report['applied'])
        self.assertEqual(report['scope'], 'no_deviation_driven_curved_family')

    def test_worker_reports_effective_deviation_and_invalidates_cursor(self):
        model = cylinder_session()
        angled = model.apply('display_mesh', {'bodyId': 'c', 'deviationMm': '2', 'angularToleranceDeg': '5',
                                              'pageKind': 'triangles', 'limit': 5000})
        plain = model.apply('display_mesh', {'bodyId': 'c', 'deviationMm': '2', 'pageKind': 'triangles', 'limit': 5000})
        expected = 5 * (1 - math.cos(math.radians(2.5)))
        self.assertAlmostEqual(angled['effectiveDeviationMm'], expected, places=12)
        self.assertEqual(angled['angularToleranceDeg'], Q(5))
        self.assertGreater(angled['triangleCount'], plain['triangleCount'])
        self.assertEqual(angled['angularControl']['families'], ['cylinder'])
        page = model.apply('display_mesh', {'bodyId': 'c', 'deviationMm': '2', 'angularToleranceDeg': '5',
                                            'pageKind': 'triangles', 'limit': 5})
        self.assertIsNotNone(page['nextCursor'])
        with self.assertRaises(ModelError) as caught:
            model.apply('display_mesh', {'bodyId': 'c', 'deviationMm': '2', 'angularToleranceDeg': '10',
                                         'pageKind': 'triangles', 'limit': 5, 'cursor': page['nextCursor']})
        self.assertEqual(caught.exception.code, 'STALE_CURSOR')

    def test_worker_rejects_out_of_range_angle(self):
        model = cylinder_session()
        for value in ('0', '180.1', '-5'):
            with self.assertRaises(ModelError) as caught:
                model.apply('display_mesh', {'bodyId': 'c', 'angularToleranceDeg': value})
            self.assertEqual(caught.exception.code, 'INVALID_PARAMETER')


if __name__ == '__main__':
    unittest.main()
