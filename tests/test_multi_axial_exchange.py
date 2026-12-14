"""Multi-body STEP/IGES export for axial and mixed solid lists (recorded, static-stage only).

Each body is classified independently and written as its own solid in one
file; bodies are never Boolean-merged.  Re-import of multi-axial/mixed files
remains explicitly unsupported because a native body carries one axial
primitive.  These tests are recorded for a later run; under the current
static-only development instruction they are not executed.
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
from sketch import ModelError


def cylinder(x):
    return {'primitives': [{'type': 'cylinder', 'start': (Q(x), Q(0), Q(0)), 'end': (Q(x), Q(0), Q(5)),
                            'axis': (Q(0), Q(0), Q(1)), 'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
                            'height': Q(5), 'radius': Q(2), 'innerRadius': Q(0)}]}


def box(x):
    return {'primitives': [{'type': 'box', 'min': (Q(x), Q(0), Q(0)), 'max': (Q(x + 4), Q(2), Q(2))}]}


def cone_features():
    features = []
    for index, x in enumerate((0, 10)):
        features.append({'id': f'c{index}', 'type': 'cone', 'name': f'c{index}',
                         'spec': {'bottomRadius': 2, 'topRadius': 2, 'height': 5,
                                  'placement': {'origin': [x, 0, 0], 'normal': [0, 0, 1], 'xAxis': [1, 0, 0]}}})
    return features


def session(features):
    return worker.Session({'format': 't3bp', 'version': 1, 'units': 'mm', 'fdmFriendly': True,
                           'parameters': {}, 'features': features})


class MultiAxialExchange(unittest.TestCase):
    def test_two_cylinders_export_as_two_step_solids(self):
        text = step_exchange.text_many([cylinder(0), cylinder(10)], name='two-cyl')
        self.assertEqual(text.count('MANIFOLD_SOLID_BREP'), 2)
        with self.assertRaises(ModelError) as caught:
            step_import.read_text(text)
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')
        self.assertIn('2 analytic solids', str(caught.exception))

    def test_two_cylinders_export_as_two_iges_components(self):
        text = iges_exchange.text_many([cylinder(0), cylinder(10)], name='two-cyl')
        self.assertGreater(len(text), len(iges_exchange.text(cylinder(0), name='one')))
        with self.assertRaises(ModelError) as caught:
            iges_import.read_text(text)
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')
        self.assertIn('2 analytic solid components', str(caught.exception))

    def test_mixed_planar_and_axial_export(self):
        shapes = [box(0), cylinder(10)]
        step = step_exchange.text_many(shapes, name='mixed')
        self.assertEqual(step.count('MANIFOLD_SOLID_BREP'), 2)
        iges = iges_exchange.text_many(shapes, name='mixed')
        self.assertGreater(len(iges), len(iges_exchange.text(box(0), name='one')))
        with self.assertRaises(ModelError) as caught:
            step_import.read_text(step)
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')

    def test_unsupported_family_in_list_fails_closed(self):
        ellipsoid = {'primitives': [{'type': 'ellipsoid', 'center': (Q(0), Q(0), Q(0)),
                                     'radii': (Q(2), Q(2), Q(2)), 'frame': {
                                         'origin': (Q(0), Q(0), Q(0)), 'xAxis': (Q(1), Q(0), Q(0)),
                                         'yAxis': (Q(0), Q(1), Q(0)), 'normal': (Q(0), Q(0), Q(1))}}]}
        for writer in (step_exchange.text_many, iges_exchange.text_many):
            with self.assertRaises(ModelError) as caught:
                writer([cylinder(0), ellipsoid], name='bad')
            self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')

    def test_worker_exports_multi_axial_and_reports_representation(self):
        model = session(cone_features())
        directory = tempfile.mkdtemp(prefix='t3d-multi-axial-')
        for fmt in ('step', 'iges'):
            path = os.path.join(directory, 'multi.' + fmt)
            result = model.apply('export', {'path': path, 'format': fmt})
            self.assertTrue(result['exported'])
            self.assertEqual(result['bodyIds'], ['c0', 'c1'])
            self.assertEqual(result['representation'], 'multi_body_solids')
            self.assertEqual(result['floatingCantileverCheck']['status'], 'passed')
            if fmt == 'step':
                self.assertEqual(open(path, encoding='ascii').read().count('MANIFOLD_SOLID_BREP'), 2)


if __name__ == '__main__':
    unittest.main()
