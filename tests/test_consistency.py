"""Model-consistency scan regressions (source-stage only).

The scan detects duplicate bodies, zero-volume solids, open shells and
unreferenced surface patches from exact native data. These tests are recorded
for a later run; under the current static-only development instruction they are
not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry_validation


def box():
    return {'primitives': [{'type': 'box', 'min': (Q(0), Q(0), Q(0)),
                            'max': (Q(2), Q(3), Q(4))}]}


def shell():
    return {'primitives': [{'type': 'surface_shell',
                            'faces': [[(Q(0), Q(0), Q(0)), (Q(1), Q(0), Q(0)), (Q(0), Q(1), Q(0))]],
                            'openEdges': [[(Q(0), Q(0), Q(0)), (Q(1), Q(0), Q(0))]],
                            'closed': False}]}


def surface():
    return {'primitives': [{'type': 'exact_surface', 'surface': {'uDegree': 1, 'vDegree': 1}}]}


class ModelConsistency(unittest.TestCase):
    def test_duplicates_open_shells_and_dangling_surfaces_are_reported(self):
        built = {'active': {'a': box(), 'b': box(), 'c': shell(), 'd': surface()}}
        result = geometry_validation.model_consistency({'features': []}, built)
        self.assertEqual(result['status'], 'failed')
        duplicate_ids = [group['bodyIds'] for group in result['checks']['duplicateBodies']['groups']]
        self.assertIn(['a', 'b'], duplicate_ids)
        self.assertEqual([item['bodyId'] for item in result['checks']['openShells']['shells']], ['c'])
        self.assertEqual(result['checks']['danglingSheets']['surfaceIds'], ['d'])
        self.assertEqual(result['checks']['thinWall']['state'], 'unsupported')
        self.assertEqual(result['solidCount'], 2)
        self.assertEqual(result['surfaceCount'], 1)
        self.assertEqual(result['shellCount'], 1)

    def test_referenced_surface_is_not_dangling(self):
        built = {'active': {'d': surface()}}
        doc = {'features': [{'id': 'use', 'spec': {'surfaceId': 'd'}}]}
        result = geometry_validation.model_consistency(doc, built)
        self.assertEqual(result['checks']['danglingSheets']['state'], 'passed')
        self.assertEqual(result['checks']['danglingSheets']['surfaceIds'], [])

    def test_thin_wall_detection_requires_an_exact_threshold(self):
        plate = {'primitives': [{'type': 'box', 'min': (Q(0), Q(0), Q(0)),
                                 'max': (Q(10), Q(10), Q(1, 2))}]}
        built = {'active': {'plate': plate}}
        unsupported = geometry_validation.model_consistency({'features': []}, built)
        self.assertEqual(unsupported['checks']['thinWall']['state'], 'unsupported')
        found = geometry_validation.model_consistency({'features': []}, built, '1')
        self.assertEqual(found['checks']['thinWall']['state'], 'failed')
        self.assertEqual(len(found['checks']['thinWall']['walls']), 1)
        wall = found['checks']['thinWall']['walls'][0]
        self.assertEqual(wall['bodyId'], 'plate')
        self.assertEqual(wall['separationMm'], Q(1, 2))
        self.assertEqual(wall['thresholdMm'], Q(1))
        thick = {'active': {'thick': {'primitives': [{'type': 'box', 'min': (Q(0), Q(0), Q(0)),
                                                     'max': (Q(10), Q(10), Q(5))}]}}}
        clean = geometry_validation.model_consistency({'features': []}, thick, '1')
        self.assertEqual(clean['checks']['thinWall']['state'], 'passed')

    def test_thin_wall_marks_curved_bodies_unverified(self):
        curved = {'primitives': [{'type': 'ellipsoid', 'center': (Q(0), Q(0), Q(0)),
                                  'radii': (Q(1), Q(2), Q(3)),
                                  'frame': {'origin': (Q(0), Q(0), Q(0)),
                                            'xAxis': (Q(1), Q(0), Q(0)),
                                            'yAxis': (Q(0), Q(1), Q(0)),
                                            'normal': (Q(0), Q(0), Q(1))}}]}
        result = geometry_validation.model_consistency({'features': []}, {'active': {'curved': curved}}, '1')
        self.assertEqual(result['checks']['thinWall']['state'], 'unverified')
        self.assertEqual(result['checks']['thinWall']['unverifiedBodies'], ['curved'])

    def test_self_intersection_flags_only_overlapping_cell_interiors(self):
        overlapping = {'primitives': [
            {'type': 'box', 'min': (Q(0), Q(0), Q(0)), 'max': (Q(2), Q(2), Q(2))},
            {'type': 'box', 'min': (Q(1), Q(1), Q(1)), 'max': (Q(3), Q(3), Q(3))}]}
        result = geometry_validation.model_consistency({'features': []}, {'active': {'overlap': overlapping}})
        self.assertEqual(result['checks']['selfIntersection']['state'], 'failed')
        overlaps = result['checks']['selfIntersection']['overlaps']
        self.assertEqual((overlaps[0]['firstCellIndex'], overlaps[0]['secondCellIndex']), (0, 1))
        touching = {'primitives': [
            {'type': 'box', 'min': (Q(0), Q(0), Q(0)), 'max': (Q(1), Q(1), Q(1))},
            {'type': 'box', 'min': (Q(1), Q(0), Q(0)), 'max': (Q(2), Q(1), Q(1))}]}
        clean = geometry_validation.model_consistency({'features': []}, {'active': {'touch': touching}})
        self.assertEqual(clean['checks']['selfIntersection']['state'], 'passed')
        self.assertEqual(clean['checks']['selfIntersection']['overlaps'], [])

    def test_self_intersection_marks_curved_bodies_unverified(self):
        curved = {'primitives': [{'type': 'ellipsoid', 'center': (Q(0), Q(0), Q(0)),
                                  'radii': (Q(1), Q(2), Q(3)),
                                  'frame': {'origin': (Q(0), Q(0), Q(0)),
                                            'xAxis': (Q(1), Q(0), Q(0)),
                                            'yAxis': (Q(0), Q(1), Q(0)),
                                            'normal': (Q(0), Q(0), Q(1))}}]}
        result = geometry_validation.model_consistency({'features': []}, {'active': {'curved': curved}})
        self.assertEqual(result['checks']['selfIntersection']['state'], 'unverified')
        self.assertEqual(result['checks']['selfIntersection']['unverifiedBodies'], ['curved'])

    def test_clean_model_is_passed_or_unverified_only_by_unsupported_checks(self):
        built = {'active': {'a': box()}}
        result = geometry_validation.model_consistency({'features': []}, built)
        self.assertEqual(result['checks']['duplicateBodies']['state'], 'passed')
        self.assertEqual(result['checks']['zeroVolume']['state'], 'passed')
        self.assertEqual(result['checks']['openShells']['state'], 'passed')
        self.assertEqual(result['checks']['danglingSheets']['state'], 'passed')
        self.assertEqual(result['status'], 'unverified')
        self.assertEqual(result['solidCount'], 1)


if __name__ == '__main__':
    unittest.main()
