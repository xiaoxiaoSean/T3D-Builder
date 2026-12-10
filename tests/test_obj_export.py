"""OBJ export topology regressions (source-stage only).

The OBJ writer must weld coincident display vertices so shared faces reference
the same index and the exported object is watertight instead of a collection of
isolated shell islands. These tests are recorded for a later run; under the
current static-only development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import presentation


def box():
    return {'primitives': [{'type': 'box', 'min': (Q(0), Q(0), Q(0)),
                            'max': (Q(2), Q(3), Q(4))}]}


def cylinder():
    return {'primitives': [{'type': 'cylinder', 'start': (Q(0), Q(0), Q(0)),
                            'end': (Q(0), Q(0), Q(5)), 'axis': (Q(0), Q(0), Q(1)),
                            'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
                            'height': Q(5), 'radius': Q(2), 'innerRadius': Q(0)}]}


def parse_object(text):
    vertices, faces = [], []
    for line in text.decode('ascii').splitlines():
        if line.startswith('v '):
            vertices.append(tuple(float(value) for value in line.split()[1:4]))
        elif line.startswith('f '):
            faces.append(tuple(int(token.split('/')[0]) for token in line.split()[1:]))
    return vertices, faces


def edge_uses(faces):
    uses = {}
    for face in faces:
        for index in range(len(face)):
            a, b = face[index], face[(index + 1) % len(face)]
            key = (a, b) if a < b else (b, a)
            uses[key] = uses.get(key, 0) + 1
    return uses


class ObjExportTopology(unittest.TestCase):
    def test_all_vertices_precede_faces(self):
        text, _ = presentation.obj([(box(), None, '#EF995F'), (cylinder(), None, '#EF995F')])
        lines = text.decode('ascii').splitlines()
        first_face = next(index for index, line in enumerate(lines) if line.startswith('f '))
        last_vertex = max(index for index, line in enumerate(lines) if line.startswith('v '))
        self.assertLess(last_vertex, first_face)

    def test_box_obj_is_welded_and_watertight(self):
        text, mtl = presentation.obj([(box(), None, '#EF995F')])
        self.assertTrue(mtl)
        vertices, faces = parse_object(text)
        self.assertEqual(len(vertices), 8)
        self.assertEqual(len(faces), 12)
        self.assertTrue(all(1 <= index <= len(vertices) for face in faces for index in face))
        self.assertTrue(all(uses == 2 for uses in edge_uses(faces).values()))
        # All positions are shared indices, not one triple per face.
        self.assertEqual(len(set(vertices)), 8)

    def test_cylinder_obj_is_welded_and_watertight(self):
        vertices, faces = parse_object(presentation.obj([(cylinder(), None, '#EF995F')])[0])
        self.assertGreater(len(vertices), 8)
        self.assertTrue(all(1 <= index <= len(vertices) for face in faces for index in face))
        self.assertTrue(all(uses == 2 for uses in edge_uses(faces).values()))
        self.assertEqual(len(vertices), len(set(vertices)))

    def test_occurrence_frame_is_applied_after_welding(self):
        frame = {'origin': (Q(10), Q(0), Q(0)), 'xAxis': (Q(0), Q(1), Q(0)),
                 'yAxis': (Q(-1), Q(0), Q(0)), 'normal': (Q(0), Q(0), Q(1))}
        vertices, faces = parse_object(presentation.obj([(box(), frame, '#EF995F')])[0])
        self.assertEqual(len(vertices), 8)
        self.assertTrue(all(uses == 2 for uses in edge_uses(faces).values()))
        self.assertAlmostEqual(min(point[0] for point in vertices), 7.0)
        self.assertAlmostEqual(max(point[0] for point in vertices), 10.0)
        self.assertAlmostEqual(min(point[1] for point in vertices), 0.0)
        self.assertAlmostEqual(max(point[1] for point in vertices), 2.0)


if __name__ == '__main__':
    unittest.main()
