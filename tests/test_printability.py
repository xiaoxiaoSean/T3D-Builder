"""FDM floating-cantilever detection regressions (recorded, static-stage only).

The detector slices solid geometry into horizontal layers, rasterizes them and
reports unsupported overhang cells. Export refuses to write when a finding is
present unless the explicit skip flag is passed. These tests are recorded for a
later run; under the current static-only development instruction they are not
executed.
"""
import json
import os
import pathlib
import sys
import tempfile
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import printability
import prism
import worker
from sketch import json_exact


def l_shaped_cantilever():
    profile = [(Q(0), Q(0)), (Q(2), Q(0)), (Q(2), Q(10)), (Q(10), Q(10)), (Q(10), Q(12)), (Q(0), Q(12))]
    edges = [{'start': profile[index], 'end': profile[(index + 1) % len(profile)]} for index in range(len(profile))]
    frame = {'origin': (Q(0), Q(2), Q(0)), 'xAxis': (Q(1), Q(0), Q(0)),
             'yAxis': (Q(0), Q(0), Q(1)), 'normal': (Q(0), Q(-1), Q(0))}
    return prism.make(frame, edges, Q(2))


class FloatingCantilever(unittest.TestCase):
    def test_box_passes_and_cantilever_fails_with_locations(self):
        box = {'primitives': [{'type': 'box', 'min': (Q(0), Q(0), Q(0)), 'max': (Q(20), Q(10), Q(5))}]}
        self.assertEqual(printability.check([(box, None, 'box')])['status'], 'passed')
        report = printability.check([({'primitives': [l_shaped_cantilever()]}, None, 'L')])
        self.assertEqual(report['status'], 'failed')
        issue = report['issues'][0]
        self.assertGreaterEqual(issue['bboxMm']['min'][0], 2.0)
        self.assertAlmostEqual(issue['bboxMm']['min'][2], 10.0, delta=0.25)
        self.assertGreater(issue['estimatedAreaMm2'], 0)
        self.assertEqual(issue['bodyIds'], ['L'])
        self.assertEqual(issue['type'], 'floatingCantilever')

    def test_export_blocks_unless_skip_flag_is_set(self):
        cell = l_shaped_cantilever()
        data = {'format': 't3bp', 'version': 1, 'units': 'mm', 'fdmFriendly': True, 'parameters': {},
                'features': [{'id': 'L', 'type': 'imported_solid', 'name': 'L',
                              'spec': {'sourceFormat': 'internal', 'family': 'planar', 'entityCount': 1,
                                       'primitives': json_exact([cell])}}]}
        session = worker.Session(data)
        path = os.path.join(tempfile.mkdtemp(prefix='t3d-floating-'), 'L.stl')
        with self.assertRaises(Exception) as caught:
            session.apply('export', {'path': path, 'format': 'stl', 'deviationMm': '0.2'})
        self.assertEqual(caught.exception.code, 'PRINTABILITY_CHECK_FAILED')
        self.assertFalse(os.path.exists(path))
        result = session.apply('export', {'path': path, 'format': 'stl', 'deviationMm': '0.2',
                                          'skipFloatingCantileverCheck': True})
        self.assertTrue(result['exported'])
        self.assertTrue(os.path.getsize(path) > 0)
        self.assertTrue(result['floatingCantileverCheck']['skipped'])

    def test_options_are_validated(self):
        with self.assertRaises(Exception) as caught:
            printability.check([], {'overhangAngleDeg': 200})
        self.assertEqual(caught.exception.code, 'INVALID_PARAMETER')
        with self.assertRaises(Exception) as caught:
            printability.check([], {'unknown': 1})
        self.assertEqual(caught.exception.code, 'INVALID_PARAMETER')


if __name__ == '__main__':
    unittest.main()
