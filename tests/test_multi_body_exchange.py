"""Multi-body planar STEP/IGES exchange and round-trip fixes (recorded, static-stage only).

Multiple disjoint planar native bodies export into one file with one solid per
component. Importers reconstruct them and canonicalize cone/apex primitives as
frustum(start apex radius 0). These tests are recorded for a later run; under
the current static-only development instruction they are not executed.
"""
import os
import pathlib
import sys
import tempfile
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry
import iges_exchange
import iges_import
import step_exchange
import step_import
import worker
from sketch import ModelError, json_exact


def solid(identifier, lo, hi):
    return {'id': identifier, 'type': 'imported_solid', 'name': identifier,
            'spec': {'sourceFormat': 'internal', 'family': 'planar', 'entityCount': 1,
                     'primitives': json_exact([{'type': 'box', 'min': lo, 'max': hi}])}}


def session(features):
    return worker.Session({'format': 't3bp', 'version': 1, 'units': 'mm', 'fdmFriendly': True,
                           'parameters': {}, 'features': features})


class MultiBodyExchange(unittest.TestCase):
    def test_multiple_planar_bodies_export_and_import_step_and_iges(self):
        directory = tempfile.mkdtemp(prefix='t3d-multi-exchange-')
        model = session([solid('a', (0, 0, 0), (10, 10, 5)), solid('b', (20, 0, 0), (30, 10, 5))])
        for fmt, reader in (('step', step_import.read_text), ('iges', iges_import.read_text)):
            path = os.path.join(directory, 'multi.' + fmt)
            result = model.apply('export', {'path': path, 'format': fmt})
            self.assertTrue(result['exported'])
            self.assertEqual(result['bodyIds'], ['a', 'b'])
            text = open(path, encoding='ascii').read()
            parsed = reader(text)
            self.assertEqual(len(parsed['shape']['primitives']), 2)
            self.assertEqual(geometry.measure(parsed['shape'])['volumeMm3'], Q(1000))

    def test_mixed_planar_and_axial_multi_body_fails_closed(self):
        cylinder = {'id': 'c', 'type': 'imported_solid', 'name': 'cyl',
                    'spec': {'sourceFormat': 'internal', 'family': 'axial', 'entityCount': 1,
                             'primitives': json_exact([{'type': 'cylinder', 'start': (Q(0), Q(0), Q(0)),
                                                         'end': (Q(0), Q(0), Q(5)), 'axis': (Q(0), Q(0), Q(1)),
                                                         'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
                                                         'height': Q(5), 'radius': Q(2), 'innerRadius': Q(0)}])}}
        model = session([solid('a', (0, 0, 0), (10, 10, 5)), cylinder])
        with self.assertRaises(ModelError) as caught:
            model.apply('export', {'path': os.path.join(tempfile.mkdtemp(), 'mixed.step'), 'format': 'step'})
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')

    def test_cone_round_trip_is_canonical_frustum_with_exact_volume(self):
        cone = {'primitives': [{'type': 'frustum', 'start': (Q(0), Q(0), Q(0)), 'end': (Q(0), Q(0), Q(6)),
                                'axis': (Q(0), Q(0), Q(1)), 'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
                                'height': Q(6), 'radius': Q(4), 'endRadius': Q(0), 'innerRadius': Q(0)}]}
        for writer, reader in ((step_exchange.text, step_import.read_text),
                               (iges_exchange.text, iges_import.read_text)):
            parsed = reader(writer(cone, name='cone'))
            primitive = parsed['shape']['primitives'][0]
            self.assertEqual(primitive['type'], 'frustum')
            self.assertEqual(primitive['radius'], 0)
            self.assertEqual(geometry.measure(parsed['shape'])['volumeMm3'], {'piFactor': Q(32)})


if __name__ == '__main__':
    unittest.main()
