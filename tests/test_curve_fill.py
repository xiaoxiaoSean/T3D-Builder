"""Exact curve fill and presentation-only adaptive tessellation regressions."""
import copy
import itertools
import json
import pathlib
import struct
import sys
import tempfile
import unittest
from collections import Counter
from fractions import Fraction as Q
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'T3D-Builder' / 'Kernel'))
import curve_solid
import presentation
import sketch
import surface
import test_kernel


def profile(width=4, rise=4, ends=1):
    entities = [
        {'id': 'arch', 'type': 'bezier',
         'controlPoints': [[0, ends], [Q(width, 2), ends + rise], [width, ends]]},
        {'id': 'right', 'type': 'line', 'start': [width, ends], 'end': [width, 0]},
        {'id': 'base', 'type': 'line', 'start': [width, 0], 'end': [0, 0]},
        {'id': 'left', 'type': 'line', 'start': [0, 0], 'end': [0, ends]},
    ]
    return [surface.curve(e, {}) if e['type'] == 'bezier' else
            {**e, 'start': tuple(map(Q, e['start'])), 'end': tuple(map(Q, e['end']))}
            for e in entities]


def reverse(edge):
    edge = copy.deepcopy(edge)
    edge['start'], edge['end'] = edge['end'], edge['start']
    if 'controlPoints' in edge:
        edge['controlPoints'].reverse()
    return edge


def split_at(points, t):
    row = list(points)
    left, right = [row[0]], [row[-1]]
    while len(row) > 1:
        row = [tuple((1-t)*a + t*b for a, b in zip(u, v))
               for u, v in zip(row, row[1:])]
        left.append(row[0])
        right.append(row[-1])
    return left, right[::-1]


def restrict(points, start, end):
    left, _ = split_at(points, end)
    _, result = split_at(left, start / end)
    return result


class CurveFill(unittest.TestCase):
    def assert_error(self, code, fn, *args):
        with self.assertRaises(sketch.ModelError) as caught:
            fn(*args)
        self.assertEqual(caught.exception.code, code)

    def mesh_volume(self, mesh):
        vertices, indices = mesh['vertices'], mesh['triangles']
        edges = Counter()
        volume = 0
        for i in range(0, len(indices), 3):
            a, b, c = [vertices[j] for j in indices[i:i+3]]
            self.assertTrue(any(sketch.cross(sketch.sub(b, a), sketch.sub(c, a))))
            for u, v in ((a, b), (b, c), (c, a)):
                edges[u, v] += 1
            volume += sketch.dot(a, sketch.cross(b, c)) / 6
        for (u, v), count in edges.items():
            self.assertEqual(count, 1)
            self.assertEqual(edges[v, u], 1)
        return volume

    def test_all_16_edge_directions_and_four_loop_starts(self):
        original = profile()
        before = copy.deepcopy(original)
        expected = curve_solid.make(sketch.BASE['XY'], original, Q(3))
        for mask in range(16):
            directed = [reverse(e) if mask & (1 << i) else e
                        for i, e in enumerate(original)]
            for start in range(4):
                rotated = directed[start:] + directed[:start]
                with self.subTest(mask=mask, start=start):
                    self.assertEqual(curve_solid.make(sketch.BASE['XY'], rotated, Q(3)), expected)
                    self.assertEqual(curve_solid.make(sketch.BASE['XY'], rotated[::-1], Q(3)), expected)
        self.assertEqual(original, before)

    def test_two_edge_lens_and_single_vertical_closure(self):
        edges = profile(ends=0)[:1] + profile(ends=0)[2:3]
        for directions in itertools.product((False, True), repeat=2):
            directed = [reverse(e) if flip else e for e, flip in zip(edges, directions)]
            for ordered in (directed, directed[::-1]):
                p = curve_solid.make(sketch.BASE['XY'], ordered, Q(3))
                self.assertEqual(curve_solid.measure(p)['volumeMm3'], 16)
        single = sketch.solve({'entities': [
            {'id': 'a', 'type': 'bezier', 'controlPoints': [[0, 0], [2, 4], [4, 1]]},
            {'id': 'b', 'type': 'line', 'start': [4, 1], 'end': [4, 0]},
            {'id': 'c', 'type': 'line', 'start': [4, 0], 'end': [0, 0]},
        ]}, {})['entities']
        self.mesh_volume(presentation.mesh({'primitives': [curve_solid.make(sketch.BASE['XY'], single, Q(2))]}))

    def test_vertical_return_spikes_rejected_at_both_ends(self):
        arch, _, base, _ = profile(ends=0)
        for x in (0, 4):
            spike = [dict(type='line', start=(Q(x), Q(0)), end=(Q(x), Q(3))),
                     dict(type='line', start=(Q(x), Q(3)), end=(Q(x), Q(0)))]
            edges = [arch, base] + spike if x == 0 else [arch] + spike + [base]
            for start in range(4):
                with self.subTest(x=x, start=start):
                    self.assert_error('INVALID_PROFILE', curve_solid.make, sketch.BASE['XY'],
                                      edges[start:] + edges[:start], Q(3))

    def test_zero_length_extra_edge_rejected(self):
        arch, _, base, _ = profile(ends=0)
        zero = dict(type='line', start=(Q(0), Q(0)), end=(Q(0), Q(0)))
        self.assert_error('INVALID_PROFILE', curve_solid.make, sketch.BASE['XY'], [arch, base, zero], Q(3))

    def test_open_and_scrambled_profiles_rejected(self):
        edges = profile()
        for invalid in (edges[:-1], [edges[0], edges[2], edges[1], edges[3]]):
            self.assert_error('INVALID_PROFILE', curve_solid.make, sketch.BASE['XY'], invalid, Q(3))
        # A microscopic gap is still an exact gap.
        edges[-1] = copy.deepcopy(edges[-1])
        edges[-1]['end'] = (Q(0), Q(1) + Q(1, 10**30))
        self.assert_error('INVALID_PROFILE', curve_solid.make, sketch.BASE['XY'], edges, Q(3))

    def test_crossing_and_interior_touch_are_rejected(self):
        for controls in ([[0, 1], [2, 0], [4, -1]], [[0, 1], [2, -1], [4, 1]]):
            edges = profile()
            edges[0] = surface.curve(dict(id='a', type='bezier', controlPoints=controls), {})
            edges[1]['start'] = edges[0]['end']
            with self.subTest(controls=controls):
                self.assert_error('UNSUPPORTED_EXACT_OPERATION', curve_solid.make,
                                  sketch.BASE['XY'], edges, Q(3))

    def test_weighted_and_non_affine_curves_are_rejected(self):
        for field, value in (('weights', [Q(1), Q(2), Q(1)]),
                             ('controlPoints', [(Q(0), Q(1)), (Q(1), Q(5)), (Q(4), Q(1))])):
            edges = copy.deepcopy(profile())
            edges[0][field] = value
            self.assert_error('UNSUPPORTED_EXACT_OPERATION', curve_solid.make, sketch.BASE['XY'], edges, Q(3))

    def test_large_arch_deviation_controls_mesh_and_conservative_error(self):
        p = curve_solid.make(sketch.BASE['XY'], profile(4000, 4000, 0)[::2], Q(3))
        before = copy.deepcopy(p)
        counts = []
        for deviation in (Q(1), Q(1, 10), Q(1, 100)):
            mesh = presentation.mesh({'primitives': [p]}, deviation)
            counts.append(len(mesh['triangles']))
            xs = sorted({Q(v[0]) for v in mesh['vertices']})
            for x0, x1 in zip(xs, xs[1:]):
                start, end = x0 / 4000, x1 / 4000
                for boundary in (p['lower'], p['upper']):
                    controls = restrict(boundary, start, end)
                    degree = len(controls) - 1
                    # Independent exact convex-hull bound for every emitted chord.
                    for i, point in enumerate(controls):
                        chord = tuple(controls[0][k] + (controls[-1][k]-controls[0][k])*Q(i, degree)
                                      for k in range(2))
                        self.assertLessEqual(sum((point[k]-chord[k])**2 for k in range(2)), deviation**2)
            self.assertGreater(self.mesh_volume(mesh), 0)
        self.assertLess(counts[0], counts[1])
        self.assertLess(counts[1], counts[2])
        self.assertEqual(p, before)

    def test_differing_degrees_and_curvatures_share_all_mesh_seams(self):
        edges = profile()
        edges[2] = surface.curve(dict(id='base', type='bezier',
                                     controlPoints=[[4, 0], ['8/3', -2], ['4/3', -2], [0, 0]]), {})
        p = curve_solid.make(sketch.BASE['XY'], edges, Q(3))
        self.assertGreater(self.mesh_volume(presentation.mesh({'primitives': [p]}, Q(1, 100))), 0)

    def test_xy_xz_yz_positive_and_negative_extrusion(self):
        for plane, height in itertools.product(('XY', 'XZ', 'YZ'), (Q(3), Q(-3))):
            with self.subTest(plane=plane, height=height):
                frame = sketch.BASE[plane]
                p = curve_solid.make(frame, profile(), height)
                self.assertEqual(curve_solid.measure(p)['volumeMm3'], Q(28))
                center = sketch.add(sketch.world(frame, (Q(2), Q(1))),
                                    sketch.mul(frame['normal'], height/2))
                self.assertEqual(curve_solid.contains(p, center), 'inside')
                self.assertAlmostEqual(self.mesh_volume(presentation.mesh({'primitives': [p]}, Q(1, 100))), 28, delta=.1)

    def test_coarse_deviation_keeps_lens_closed(self):
        p = curve_solid.make(sketch.BASE['XY'], profile(ends=0)[::2], Q(3))
        self.assertGreater(self.mesh_volume(presentation.mesh({'primitives': [p]}, 100)), 0)

    def test_subdivision_budget_fails_with_model_limit(self):
        p = curve_solid.make(sketch.BASE['XY'], profile(), Q(3))
        with patch.object(presentation, 'MAX_CURVE_SEGMENTS', 2):
            self.assert_error('MODEL_LIMIT', presentation.mesh, {'primitives': [p]}, Q(1, 10000))
        self.assert_error('MODEL_LIMIT', presentation.mesh, {'primitives': [p]}, Q(1, 10**50))

    def test_invalid_deviation(self):
        p = curve_solid.make(sketch.BASE['XY'], profile(), Q(3))
        for deviation in (0, -1, float('nan'), float('inf')):
            self.assert_error('INVALID_PARAMETER', presentation.mesh, {'primitives': [p]}, deviation)


class CurveFillWorker(unittest.TestCase):
    setUp = test_kernel.ExactKernel.setUp
    tearDown = test_kernel.ExactKernel.tearDown
    call = test_kernel.ExactKernel.call
    add = test_kernel.ExactKernel.add

    def test_export_deviation_queries_and_exact_save_roundtrip(self):
        entities = [dict(id='arch', type='bezier', controlPoints=[[0, 0], [2000, 4000], [4000, 0]]),
                    dict(id='base', type='line', start=[4000, 0], end=[0, 0])]
        sketch_id = self.add('sketch', planeId='XY', entities=entities)
        body = self.add('extrude', sketchId=sketch_id, distance=3)
        measured = self.call('measure', bodyId=body)
        self.assertEqual(measured['volumeMm3'], 16000000)
        with tempfile.TemporaryDirectory() as directory:
            directory = pathlib.Path(directory)
            counts = []
            project = directory / 'curve.t3bp'
            self.call('save', path=str(project))
            saved = project.read_bytes()
            for deviation in ('1', '0.01'):
                path = directory / (deviation + '.stl')
                self.call('export', path=str(path), format='stl', bodyIds=[body], deviationMm=deviation)
                raw = path.read_bytes()
                counts.append(struct.unpack_from('<I', raw, 80)[0])
                self.call('import', id='mesh' + deviation, name='mesh', path=str(path), format='stl', unit='mm')
                self.assertTrue(self.call('measure', bodyId='mesh' + deviation)['closedOrientedEdges'])
            self.assertLess(counts[0], counts[1])
            self.call('new')
            self.call('open', path=str(project))
            self.assertEqual(self.call('measure', bodyId=body), measured)
            for y, state in ((2000, 'boundary'), ('2000.00000000000000000001', 'outside')):
                self.assertEqual(self.call('query_space', point=[2000, y, 1], bodyIds=[body])['state'], state)
            self.call('save', path=str(project))
            self.assertEqual(json.loads(project.read_bytes()), json.loads(saved))

    def test_spike_rejected_through_extrude(self):
        entities = [dict(id='arch', type='bezier', controlPoints=[[0, 0], [2, 4], [4, 0]]),
                    dict(id='base', type='line', start=[4, 0], end=[0, 0]),
                    dict(id='out', type='line', start=[0, 0], end=[0, 3]),
                    dict(id='back', type='line', start=[0, 3], end=[0, 0])]
        sketch_id = self.add('sketch', planeId='XY', entities=entities)
        self.call('add', id='spike', name='spike', type='extrude',
                  spec=dict(sketchId=sketch_id, distance=3), error='INVALID_PROFILE')


if __name__ == '__main__':
    unittest.main()
