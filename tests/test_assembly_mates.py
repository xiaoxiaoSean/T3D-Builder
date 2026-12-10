"""Exact assembly distance/angle mate regressions (source-stage only).

Distance mates coincide two datum frames and offset along the target normal by
an exact rational distance. Angle mates coincide the frames and rotate about the
target normal by an exact rational quaternion or rational half-angle. These
tests are recorded for a later run; under the current static-only development
instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import assembly
from sketch import BASE, ModelError, add, dot, mul, sub


def frame(origin=(0, 0, 0)):
    return {'origin': tuple(Q(v) for v in origin), 'xAxis': (Q(1), Q(0), Q(0)),
            'yAxis': (Q(0), Q(1), Q(0)), 'normal': (Q(0), Q(0), Q(1))}


def part():
    return {'primitives': [{'type': 'box', 'min': (Q(0), Q(0), Q(0)), 'max': (Q(1), Q(1), Q(1))}]}


def occurrence():
    world = frame((10, 0, 0))
    return {'t': {'partId': 'p', 'parentId': None, 'placement': world, 'worldPlacement': world}}


class MatePlacements(unittest.TestCase):
    def assert_error(self, code, spec, occ=None):
        with self.assertRaises(ModelError) as caught:
            assembly.instance(spec, {}, {'p': part()}, {}, occ if occ is not None else occurrence(), {})
        self.assertEqual(caught.exception.code, code)

    def test_distance_mate_offsets_along_the_target_normal(self):
        record = assembly.instance({'partId': 'p', 'distanceMate': {
            'targetId': 't', 'frame': frame(), 'targetFrame': frame(), 'distance': Q(5)}},
            {}, {'p': part()}, {}, occurrence(), {})
        self.assertEqual(record['worldPlacement']['origin'], (Q(10), Q(0), Q(5)))
        self.assertEqual(record['worldPlacement']['xAxis'], (Q(1), Q(0), Q(0)))
        negative = assembly.instance({'partId': 'p', 'distanceMate': {
            'targetId': 't', 'frame': frame(), 'targetFrame': frame(), 'distance': Q(-3, 2)}},
            {}, {'p': part()}, {}, occurrence(), {})
        self.assertEqual(negative['worldPlacement']['origin'], (Q(10), Q(0), Q(-3, 2)))

    def test_angle_mate_rotates_about_the_target_normal(self):
        # cosOfHalf = 3/5, sinOfHalf = 4/5 is a rational 106.26-degree rotation.
        record = assembly.instance({'partId': 'p', 'angleMate': {
            'targetId': 't', 'frame': frame(), 'targetFrame': frame(),
            'cosHalfAngle': Q(3, 5), 'sinHalfAngle': Q(4, 5)}},
            {}, {'p': part()}, {}, occurrence(), {})
        world = record['worldPlacement']
        cosine, sine = Q(3, 5) ** 2 - Q(4, 5) ** 2, 2 * Q(3, 5) * Q(4, 5)
        self.assertEqual(world['origin'], (Q(10), Q(0), Q(0)))
        self.assertEqual(world['xAxis'], (cosine, sine, Q(0)))
        self.assertEqual(world['yAxis'], (-sine, cosine, Q(0)))
        self.assertEqual(world['normal'], (Q(0), Q(0), Q(1)))

    def test_quaternion_angle_mate_and_invalid_half_angles(self):
        record = assembly.instance({'partId': 'p', 'angleMate': {
            'targetId': 't', 'frame': frame(), 'targetFrame': frame(), 'quaternion': [Q(0), Q(0), Q(0), Q(1)]}},
            {}, {'p': part()}, {}, occurrence(), {})
        world = record['worldPlacement']
        self.assertEqual(world['xAxis'], (Q(-1), Q(0), Q(0)))
        self.assertEqual(world['yAxis'], (Q(0), Q(-1), Q(0)))
        self.assertEqual(world['normal'], (Q(0), Q(0), Q(1)))
        self.assert_error('INVALID_ROTATION', {'partId': 'p', 'angleMate': {
            'targetId': 't', 'frame': frame(), 'targetFrame': frame(),
            'cosHalfAngle': Q(1), 'sinHalfAngle': Q(1)}})

    def test_mate_validation_rejects_ambiguous_supplies(self):
        self.assert_error('INVALID_FEATURE', {'partId': 'p', 'fixedMate': {'targetId': 't'},
                                              'distanceMate': {'targetId': 't'}})
        self.assert_error('INVALID_REFERENCE', {'partId': 'p', 'distanceMate': {
            'targetId': 'missing', 'frame': frame(), 'targetFrame': frame(), 'distance': Q(1)}})


if __name__ == '__main__':
    unittest.main()
