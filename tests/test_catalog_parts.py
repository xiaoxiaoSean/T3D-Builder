"""Catalog parts and metric thread data regressions (source-stage only).

The catalogue module returns exact rational feature-operation batches for
insertable standard-part envelopes; thread data stays exact symbolic and never
claims an executable helical solid. These tests are recorded for a later run;
under the current static-only development instruction they are not executed.
"""
import json
import pathlib
import sys
import unittest
from fractions import Fraction as Q

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import catalog_parts
import threads
from sketch import ModelError

ALLOWED_TYPES = {'polygon_prism', 'sketch', 'revolve', 'plane', 'boolean'}


class CatalogParts(unittest.TestCase):
    def skus(self):
        return {entry['sku'] for entry in catalog_parts.list_parts()['parts']}

    def test_catalog_listing_reports_sources_and_modes(self):
        listing = catalog_parts.list_parts()
        skus = self.skus()
        self.assertIn('hiwin-mgn12c-block', skus)
        self.assertIn('hiwin-mgn12h-block', skus)
        self.assertIn('hiwin-mgn12-rail', skus)
        self.assertTrue(any(sku.startswith('shaft-d10-') for sku in skus))
        self.assertIn('idler-bore-5', skus)
        self.assertIn('bearing-608', skus)
        for entry in listing['parts']:
            self.assertTrue(entry['sources'])
            self.assertIn(entry['mode'], ('buildable', 'reference_only'))
        self.assertGreaterEqual(listing['count'], 20)

    def test_shaft_build_is_exact_atomic_and_deterministic(self):
        first = catalog_parts.build('shaft-d10-h6', 'shaft', {'lengthMm': 120})
        second = catalog_parts.build('shaft-d10-h6', 'shaft', {'lengthMm': 120})
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))
        self.assertEqual(first['sku'], 'shaft-d10-h6')
        operations = first['operations']
        self.assertTrue(operations)
        for operation in operations:
            self.assertEqual(operation['operation'], 'add')
            args = operation['args']
            self.assertIn(args['type'], ALLOWED_TYPES)
            self.assertTrue(args['id'].startswith('shaft-'))
            self.assertIn('spec', args)
        self.assertTrue(first['sources'])
        self.assertIn('summary', first)

    def test_reference_only_bearing_returns_structured_unsupported(self):
        result = catalog_parts.build('bearing-608', 'bearing')
        self.assertEqual(result['mode'], 'reference_only')
        self.assertEqual(result['operations'], [])
        self.assertEqual(result['unsupported']['code'], 'UNSUPPORTED_EXACT_OPERATION')

    def test_unknown_sku_and_options_fail_closed(self):
        with self.assertRaises(ModelError) as caught:
            catalog_parts.build('no-such-part')
        self.assertEqual(caught.exception.code, 'INVALID_REFERENCE')
        with self.assertRaises(ModelError) as caught:
            catalog_parts.build('shaft-d10-h6', 'shaft', {'noSuchOption': 1})
        self.assertEqual(caught.exception.code, 'INVALID_PARAMETER')


class MetricThreads(unittest.TestCase):
    def test_coarse_and_fine_listings(self):
        coarse = threads.list_threads('coarse')
        self.assertGreater(coarse['count'], 30)
        designations = {item['designation'] for item in coarse['threads']}
        self.assertIn('M8', designations)
        fine = threads.list_threads('fine')
        self.assertIn(fine['kind'], ('fine',))
        self.assertTrue(fine['threads'])

    def test_thread_spec_stays_exact_symbolic(self):
        spec = threads.thread_spec('M8x1.25')
        self.assertEqual(str(spec['nominalDiameterMm']), '8')
        self.assertEqual(str(spec['pitchMm']), '5/4')
        self.assertEqual(spec['basicProfileAngleDeg'], 60)
        encoded = json.dumps(spec)
        self.assertIn('sqrt', encoded)
        self.assertIn('sources', spec)

    def test_profile_is_not_executable_geometry(self):
        profile = threads.thread_profile_loop('M8')
        self.assertFalse(profile['kernelExecutable'])
        self.assertEqual(profile['unsupported']['code'], 'UNSUPPORTED_EXACT_OPERATION')
        internal = threads.thread_profile_loop('M8', external=False)
        self.assertEqual(internal['profileKind'], 'internal')

    def test_unknown_designation_fails_closed(self):
        with self.assertRaises(ModelError) as caught:
            threads.thread_spec('M8x999')
        self.assertIn(caught.exception.code, ('INVALID_THREAD_DESIGNATION', 'INVALID_PARAMETER'))


if __name__ == '__main__':
    unittest.main()
