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
