"""Fillet on translated and rotated box polyhedra (recorded, static-stage only).

transform_geometry expands planar boxes into exact polyhedra.  A rectangular
box is recognised exactly, mapped to a right-handed local box frame and the
selected world edge family is filleted locally before the same rigid placement
is reapplied.  These tests are recorded for a later run; under the current
static-only development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry
import native_topology
import polyhedron as ph
from sketch import ModelError

BOX = {'primitives': [{'type': 'box', 'min': (Q(0), Q(0), Q(0)), 'max': (Q(2), Q(3), Q(4))}]}
IDENTITY = [[Q(1), Q(0), Q(0)], [Q(0), Q(1), Q(0)], [Q(0), Q(0), Q(1)]]
QUARTER = [[Q(0), Q(-1), Q(0)], [Q(1), Q(0), Q(0)], [Q(0), Q(0), Q(1)]]


def moved_box(matrix=IDENTITY, translation=(10, 5, 0)):
    return geometry.feature('transform_geometry',
                            {'sourceId': 'b', 'matrix': matrix,
                             'translation': [Q(value) for value in translation]},
                            {'b': {'shape': BOX}}, {})


def edge_keys(shape, predicate):
    topology = native_topology.describe(shape, 'body')
    keys = []
    for edge in topology['edges']:
        curve = edge['geometry']
        if curve['type'] == 'line' and predicate(curve['start'], curve['end']):
            keys.append(edge['key'])
    return keys


def fillet(shape, keys, radius=Q(1, 2)):
    return geometry.feature('fillet', {'bodyId': 'b', 'edgeIds': keys, 'radius': radius},
                            {'b': {'shape': shape}}, {})


class FilletPlacedBox(unittest.TestCase):
    def test_translated_box_any_parallel_family_fillets(self):
        shape = moved_box()
        vertical = edge_keys(shape, lambda a, b: a[0] == b[0] and a[1] == b[1] and a[2] != b[2])
        self.assertEqual(len(vertical), 4)
        result = fillet(shape, [vertical[0]])
        self.assertEqual(result['primitives'][0]['type'], 'affine_solid')
        self.assertEqual(result['primitives'][0]['determinant'], Q(1))
        self.assertEqual(geometry.measure(result)['volumeMm3'],
                         {'constant': Q(23), 'terms': [{'piFactor': Q(1, 4)}], 'piPower': 0})
        bounds = geometry.measure(result)['bounds']
        self.assertEqual(bounds['min'], (Q(10), Q(5), Q(0)))
        self.assertEqual(bounds['max'], (Q(12), Q(8), Q(4)))

    def test_rotated_box_fillet_preserves_placement_and_volume(self):
        shape = moved_box(QUARTER)
        vertical = edge_keys(shape, lambda a, b: a[0] == b[0] and a[1] == b[1] and a[2] != b[2])
        result = fillet(shape, [vertical[0]])
        measured = geometry.measure(result)
        self.assertEqual(measured['volumeMm3'],
                         {'constant': Q(23), 'terms': [{'piFactor': Q(1, 4)}], 'piPower': 0})
        self.assertEqual(measured['bounds']['min'], (Q(7), Q(5), Q(0)))
        self.assertEqual(measured['bounds']['max'], (Q(10), Q(7), Q(4)))

    def test_horizontal_edge_family_is_also_supported(self):
        shape = moved_box()
        along_x = edge_keys(shape, lambda a, b: a[1] == b[1] and a[2] == b[2] and a[0] != b[0])
        self.assertEqual(len(along_x), 4)
        result = fillet(shape, [along_x[0]])
        # Edge length 2 (local Z after remapping): 24 - (1-pi/4)*(1/4)*2 = 47/2 + pi/8.
        self.assertEqual(geometry.measure(result)['volumeMm3'],
                         {'constant': Q(47, 2), 'terms': [{'piFactor': Q(1, 8)}], 'piPower': 0})

    def test_mixed_edge_families_are_rejected(self):
        shape = moved_box()
        vertical = edge_keys(shape, lambda a, b: a[0] == b[0] and a[1] == b[1] and a[2] != b[2])
        along_x = edge_keys(shape, lambda a, b: a[1] == b[1] and a[2] == b[2] and a[0] != b[0])
        with self.assertRaises(ModelError) as caught:
            fillet(shape, [vertical[0], along_x[0]])
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EDGE')

    def test_direct_modify_box_edge_accepts_placed_polyhedron(self):
        shape = moved_box()
        vertical = edge_keys(shape, lambda a, b: a[0] == b[0] and a[1] == b[1] and a[2] != b[2])
        result = geometry.modify_box_edge(shape, {'bodyId': 'b', 'radius': Q(1, 2),
                                                  'edgeIds': [vertical[0]]}, {}, 'fillet')
        self.assertEqual(geometry.measure(result)['volumeMm3'],
                         {'constant': Q(23), 'terms': [{'piFactor': Q(1, 4)}], 'piPower': 0})

    def test_radius_must_stay_below_half_smaller_width(self):
        shape = moved_box()
        vertical = edge_keys(shape, lambda a, b: a[0] == b[0] and a[1] == b[1] and a[2] != b[2])
        with self.assertRaises(ModelError) as caught:
            fillet(shape, [vertical[0]], Q(1))
        self.assertEqual(caught.exception.code, 'INVALID_PARAMETER')

    def test_non_box_polyhedron_is_rejected(self):
        tetra = ph.make([[(Q(0), Q(0), Q(0)), (Q(2), Q(0), Q(0)), (Q(0), Q(2), Q(0))],
                         [(Q(0), Q(0), Q(0)), (Q(2), Q(0), Q(0)), (Q(0), Q(0), Q(2))],
                         [(Q(0), Q(0), Q(0)), (Q(0), Q(2), Q(0)), (Q(0), Q(0), Q(2))],
                         [(Q(2), Q(0), Q(0)), (Q(0), Q(2), Q(0)), (Q(0), Q(0), Q(2))]])
        with self.assertRaises(ModelError) as caught:
            fillet({'primitives': [tetra]}, ['x'])
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')


if __name__ == '__main__':
    unittest.main()
