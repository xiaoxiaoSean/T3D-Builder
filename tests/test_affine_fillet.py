"""Fillet/chamfer on rigidly placed boxes (source-stage only).

The placed box is expanded through native topology for edge selection, filleted
or chamfered in its local frame with the existing exact box operation, then
wrapped back into the same exact affine placement. These tests are recorded for
a later run; under the current static-only development instruction they are not
executed.
"""
import hashlib
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import affine
import geometry
import native_topology
from sketch import ModelError, add, dot, json_exact

IDENTITY = [[Q(1), Q(0), Q(0)], [Q(0), Q(1), Q(0)], [Q(0), Q(0), Q(1)]]
QUARTER = [[Q(0), Q(-1), Q(0)], [Q(1), Q(0), Q(0)], [Q(0), Q(0), Q(1)]]
TRANSLATION = [Q(10), Q(5), Q(0)]


def box():
    return {'primitives': [{'type': 'box', 'min': (Q(0), Q(0), Q(0)),
                            'max': (Q(2), Q(3), Q(4))}]}


def placed_box(matrix=QUARTER):
    """Build the affine_solid wrapper explicitly.

    transform_geometry expands planar boxes into polyhedra; this fixture keeps
    the legacy affine_solid representation so the affine_solid branch of
    modify_box_edge stays covered alongside the polyhedron reconstruction path.
    """
    rows = tuple(tuple(Q(value) for value in row) for row in matrix)
    inverse = tuple(tuple(rows[column][row] for column in range(3)) for row in range(3))
    return {'primitives': [{'type': 'affine_solid', 'source': box(),
                            'matrix': rows, 'inverse': inverse,
                            'translation': tuple(Q(value) for value in TRANSLATION),
                            'determinant': Q(1)}]}


def world_key(shape, a, b):
    part = shape['primitives'][0]
    matrix, translation = part['matrix'], part['translation']
    def mapped(point):
        return add(tuple(dot(row, point) for row in matrix), translation)
    line = {'type': 'line', 'start': mapped(a), 'end': mapped(b)}
    return hashlib.sha256(repr(json_exact(line)).encode()).hexdigest()[:24]


def vertical_edge_keys(shape, local=box()['primitives'][0]):
    keys = []
    for a, b in geometry.box_edges(local):
        if a[0] == b[0] and a[1] == b[1] and a[2] != b[2]:
            keys.append(world_key(shape, a, b))
    return keys


class PlacedBoxEdits(unittest.TestCase):
    def assert_error(self, code, function, *args):
        with self.assertRaises(ModelError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)

    def test_rotated_box_fillet_keeps_exact_rounded_volume(self):
        shape = placed_box()
        keys = vertical_edge_keys(shape)
        self.assertEqual(len(keys), 4)
        result = geometry.modify_box_edge(shape, {'bodyId': 'body', 'radius': Q(1, 2),
                                                  'edgeIds': [keys[0]]}, {}, 'fillet')
        measured = geometry.measure(result)['volumeMm3']
        self.assertEqual(measured, {'constant': Q(23), 'terms': [{'piFactor': Q(1, 4)}], 'piPower': Q(0)})
        self.assertEqual(result['primitives'][0]['type'], 'affine_solid')
        self.assertEqual(result['primitives'][0]['determinant'], Q(1))

    def test_rotated_box_chamfer_keeps_exact_volume(self):
        shape = placed_box()
        keys = vertical_edge_keys(shape)
        result = geometry.modify_box_edge(shape, {'bodyId': 'body', 'distance': Q(1, 2),
                                                  'edgeIds': [keys[1]]}, {}, 'chamfer')
        primitives = result['primitives'][0]['source']['primitives']
        self.assertEqual(primitives[0]['type'], 'rounded_box')
        self.assertEqual(primitives[0]['mode'], 'chamfer')
        measured = geometry.measure(result)['volumeMm3']
        # Chamfer of size c removes c^2/2 from one corner area, times height.
        self.assertEqual(measured, Q(47, 2))

    def test_identity_placement_and_edge_validation(self):
        shape = placed_box(IDENTITY)
        keys = vertical_edge_keys(shape)
        result = geometry.modify_box_edge(shape, {'bodyId': 'body', 'radius': Q(1, 2),
                                                  'edgeIds': [keys[0]]}, {}, 'fillet')
        self.assertEqual(geometry.measure(result)['volumeMm3']['constant'], Q(23))
        self.assert_error('EDGE_REFERENCE_LOST', geometry.modify_box_edge, shape,
                          {'bodyId': 'body', 'radius': Q(1, 2), 'edgeIds': ['not-a-key']}, {}, 'fillet')
        horizontal = [world_key(shape, a, b) for a, b in geometry.box_edges(box()['primitives'][0])
                      if not (a[0] == b[0] and a[1] == b[1])]
        self.assert_error('UNSUPPORTED_EDGE', geometry.modify_box_edge, shape,
                          {'bodyId': 'body', 'radius': Q(1, 2), 'edgeIds': [horizontal[0]]}, {}, 'fillet')

    def test_mirrored_affine_box_is_explicitly_rejected(self):
        matrix = ((Q(-1), Q(0), Q(0)), (Q(0), Q(1), Q(0)), (Q(0), Q(0), Q(1)))
        mirrored = {'primitives': [{'type': 'affine_solid', 'source': box(), 'matrix': matrix,
                                    'inverse': matrix, 'translation': (Q(0), Q(0), Q(0)), 'determinant': Q(-1)}]}
        with self.assertRaises(ModelError) as caught:
            geometry.modify_box_edge(mirrored, {'bodyId': 'body', 'radius': Q(1, 2), 'edgeIds': ['x']}, {}, 'fillet')
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')

    def test_placed_box_topology_still_matches_local_vertical_edges(self):
        shape = placed_box()
        topology = native_topology.describe(shape, 'body')
        native_keys = {edge['key'] for edge in topology['edges']}
        local = box()['primitives'][0]
        for a, b in geometry.box_edges(local):
            if not (a[0] == b[0] and a[1] == b[1] and a[2] != b[2]):
                continue
            forward, reverse = world_key(shape, a, b), world_key(shape, b, a)
            self.assertTrue(forward in native_keys or reverse in native_keys)


if __name__ == '__main__':
    unittest.main()
