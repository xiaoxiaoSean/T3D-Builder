"""Presentation mesh readback for assembly occurrences (recorded, static-stage only).

`get_display_mesh` accepts an occurrence ID, tessellates its source part or
mesh, applies the exact rigid world placement to vertices and reports
sourceBodyId plus coordinateSystem=assembly. Group occurrences fail closed.
These tests are recorded for a later run; under the current static-only
development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import worker
from sketch import ModelError, json_exact

BOX = {'type': 'box', 'min': (0, 0, 0), 'max': (2, 2, 2)}


def session(features):
    return worker.Session({'format': 't3bp', 'version': 1, 'units': 'mm', 'fdmFriendly': True,
                           'parameters': {}, 'features': features})


def part():
    return {'id': 'b', 'type': 'imported_solid', 'name': 'B',
            'spec': {'sourceFormat': 'internal', 'family': 'planar', 'entityCount': 1,
                     'primitives': json_exact([BOX])}}


class DisplayOccurrence(unittest.TestCase):
    def test_translated_occurrence_mesh_uses_world_placement(self):
        model = session([part(), {'id': 'o', 'type': 'occurrence', 'name': 'O',
                                  'spec': {'partId': 'b', 'placement': {'origin': [10, 20, 30],
                                                                         'normal': [0, 0, 1], 'xAxis': [1, 0, 0]}}}])
        result = model.apply('display_mesh', {'bodyId': 'o', 'deviationMm': '0.1',
                                              'pageKind': 'vertices', 'limit': 100})
        self.assertEqual(result['bodyId'], 'o')
        self.assertEqual(result['sourceBodyId'], 'b')
        self.assertEqual(result['coordinateSystem'], 'assembly')
        self.assertEqual(sorted({vertex[0] for vertex in result['vertices']}), [10.0, 12.0])
        self.assertEqual(sorted({vertex[1] for vertex in result['vertices']}), [20.0, 22.0])
        self.assertEqual(sorted({vertex[2] for vertex in result['vertices']}), [30.0, 32.0])

    def test_rotated_occurrence_mesh_rotates_vertices(self):
        model = session([part(), {'id': 'o', 'type': 'occurrence', 'name': 'O',
                                  'spec': {'partId': 'b', 'placement': {'origin': [0, 0, 0],
                                                                         'normal': [0, 0, 1], 'xAxis': [0, 1, 0]}}}])
        result = model.apply('display_mesh', {'bodyId': 'o', 'deviationMm': '0.1',
                                              'pageKind': 'vertices', 'limit': 100})
        self.assertEqual(sorted({vertex[0] for vertex in result['vertices']}), [-2.0, 0.0])
        self.assertEqual(sorted({vertex[1] for vertex in result['vertices']}), [0.0, 2.0])

    def test_part_body_mesh_reports_part_coordinates(self):
        model = session([part()])
        result = model.apply('display_mesh', {'bodyId': 'b', 'deviationMm': '0.1',
                                              'pageKind': 'vertices', 'limit': 100})
        self.assertEqual(result['coordinateSystem'], 'part')
        self.assertEqual(result['sourceBodyId'], 'b')
        self.assertEqual(sorted({vertex[0] for vertex in result['vertices']}), [0.0, 2.0])

    def test_group_occurrence_has_no_display_mesh(self):
        model = session([part(), {'id': 'g', 'type': 'occurrence', 'name': 'G', 'spec': {}}])
        with self.assertRaises(ModelError) as caught:
            model.apply('display_mesh', {'bodyId': 'g'})
        self.assertEqual(caught.exception.code, 'INVALID_REFERENCE')


if __name__ == '__main__':
    unittest.main()
