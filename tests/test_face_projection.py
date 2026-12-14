"""Curve projection onto a planar solid face (recorded, static-stage only).

The projected Bezier/NURBS control hull is certified inside a convex planar
face polygon; curves leaving the face return CURVE_OUTSIDE_TRIM and concave or
curved faces are explicitly unsupported. These tests are recorded for a later
run; under the current static-only development instruction they are not
executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import native_topology
import worker
from sketch import ModelError, json_exact

BOX = {'type': 'box', 'min': (Q(0), Q(0), Q(0)), 'max': (Q(10), Q(10), Q(10))}


def top_face_id():
    topology = native_topology.describe({'primitives': [BOX]}, 'box')
    return next(face['id'] for face in topology['faces']
                if face['geometry'].get('type') == 'plane' and face['geometry']['normal'] == (Q(0), Q(0), Q(1)))


def project(control_points, face_id=None):
    data = {'format': 't3bp', 'version': 1, 'units': 'mm', 'fdmFriendly': True, 'parameters': {},
            'features': [
                {'id': 'box', 'type': 'imported_solid', 'name': 'Box',
                 'spec': {'sourceFormat': 'internal', 'family': 'planar', 'entityCount': 1,
                          'primitives': json_exact([BOX])}},
                {'id': 'curve', 'type': 'spatial_curve', 'name': 'Curve',
                 'spec': {'type': 'bezier', 'controlPoints': control_points}},
                {'id': 'proj', 'type': 'project_curve', 'name': 'Projected',
                 'spec': {'sourceId': 'curve', 'bodyId': 'box', 'faceId': face_id or top_face_id()}}]}
    session = worker.Session(data)
    return session.built['nodes']['proj']


class FaceProjection(unittest.TestCase):
    def test_curve_projects_onto_top_face_plane_with_metadata(self):
        node = project([[2, 2, 20], [5, 5, 25], [8, 8, 20]])
        self.assertEqual([point[2] for point in node['curve']['controlPoints']], [Q(10), Q(10), Q(10)])
        self.assertEqual(node['projection']['targetBodyId'], 'box')
        self.assertEqual(node['projection']['targetFaceId'], top_face_id())
        self.assertEqual(node['projection']['trimStatus'], 'exact_control_hull_inside_convex_face')
        self.assertEqual(node['projection']['normalSemantics'], 'orthogonal_to_face_plane')

    def test_curve_outside_face_is_rejected(self):
        with self.assertRaises(ModelError) as caught:
            project([[2, 2, 20], [15, 5, 25], [8, 8, 20]])
        self.assertEqual(caught.exception.code, 'CURVE_OUTSIDE_TRIM')

    def test_unknown_face_is_rejected(self):
        with self.assertRaises(ModelError) as caught:
            project([[2, 2, 20], [5, 5, 25], [8, 8, 20]], face_id='box:face:missing')
        self.assertEqual(caught.exception.code, 'INVALID_REFERENCE')


if __name__ == '__main__':
    unittest.main()
