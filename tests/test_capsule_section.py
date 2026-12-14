"""Exact perpendicular plane sections of capsules (recorded, static-stage only).

A plane perpendicular to the capsule axis cuts a disk: radius is constant in
the cylindrical region and sqrt(r^2 - excess^2) in a hemispherical cap, with
isolated tangency at the pole and empty sections beyond. Oblique planes remain
explicitly unsupported. These tests are recorded for a later run; under the
current static-only development instruction they are not executed.
"""
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import geometry
from sketch import ModelError

CAPSULE = {'type': 'capsule', 'center': (Q(0), Q(0), Q(5)), 'axis': (Q(0), Q(0), Q(1)),
           'xAxis': (Q(1), Q(0), Q(0)), 'yAxis': (Q(0), Q(1), Q(0)),
           'radius': Q(2), 'segmentHalfLength': Q(3)}
SHAPE = {'primitives': [CAPSULE]}


def frame(origin, normal=(0, 0, 1), x_axis=(1, 0, 0), y_axis=(0, 1, 0)):
    return {'origin': tuple(Q(value) for value in origin), 'normal': tuple(Q(value) for value in normal),
            'xAxis': tuple(Q(value) for value in x_axis), 'yAxis': tuple(Q(value) for value in y_axis)}


class CapsuleSection(unittest.TestCase):
    def test_cylindrical_region_returns_exact_disk(self):
        result = geometry.section_body(SHAPE, frame([0, 0, 7]))
        self.assertEqual(result['curves'], [{'type': 'circle', 'center': (Q(0), Q(0)), 'radius': Q(2)}])
        self.assertEqual(result['filledRegions'],
                         [{'type': 'disk', 'center': (Q(0), Q(0)), 'radius': Q(2), 'areaMm2': {'piFactor': Q(4)}}])
        self.assertEqual(result['points'], [])

    def test_hemispherical_caps_return_exact_radical_radius(self):
        upper = geometry.section_body(SHAPE, frame([0, 0, 9]))
        self.assertEqual(upper['curves'][0]['radius'], {'sqrt': Q(3)})
        self.assertEqual(upper['filledRegions'][0]['areaMm2'], {'piFactor': Q(3)})
        lower = geometry.section_body(SHAPE, frame([0, 0, '1/2']))
        self.assertEqual(lower['curves'][0]['radius'], {'sqrt': Q(7, 4)})
        self.assertEqual(lower['filledRegions'][0]['areaMm2'], {'piFactor': Q(7, 4)})

    def test_apex_tangency_and_miss(self):
        tangent = geometry.section_body(SHAPE, frame([0, 0, 10]))
        self.assertEqual(tangent['curves'], [])
        self.assertEqual(tangent['points'], [(Q(0), Q(0))])
        miss = geometry.section_body(SHAPE, frame([0, 0, 11]))
        self.assertEqual(miss['curves'], [])
        self.assertEqual(miss['points'], [])

    def test_side_plane_is_rejected(self):
        with self.assertRaises(ModelError) as caught:
            geometry.section_body(SHAPE, frame([5, 0, 0], normal=(1, 0, 0), x_axis=(0, 1, 0), y_axis=(0, 0, 1)))
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_EXACT_OPERATION')


if __name__ == '__main__':
    unittest.main()
