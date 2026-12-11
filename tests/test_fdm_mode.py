"""Project-scoped FDM friendly mode regressions (source-stage only).

The mode is stored in the .t3bp document, defaults to enabled for older
projects (and is written back to the file on open), and can be toggled through a
non-rebuilding write operation. These tests are recorded for a later run; under
the current static-only development instruction they are not executed.
"""
import json
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'T3D-Builder' / 'Kernel'))
import worker
from sketch import ModelError


def legacy_project():
    return {'format': 't3bp', 'version': 1, 'units': 'mm', 'parameters': {}, 'features': []}


class FdmMode(unittest.TestCase):
    def test_new_documents_and_restores_default_to_enabled(self):
        session = worker.Session()
        self.assertTrue(session.data['fdmFriendly'])
        self.assertTrue(session.result(None, [], False)['fdmFriendly'])
        restored = worker.Session(legacy_project())
        self.assertTrue(restored.data['fdmFriendly'])
        self.assertTrue(restored.result(None, [], False)['fdmFriendly'])

    def test_open_writes_the_default_into_legacy_files(self):
        directory = tempfile.mkdtemp(prefix='t3d-fdm-test-')
        path = os.path.join(directory, 'legacy.t3bp')
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump(legacy_project(), handle)
        session = worker.Session()
        opened = session.apply('open', {'path': path})
        self.assertTrue(opened['fdmFriendly'])
        with open(path, encoding='utf-8-sig') as handle:
            self.assertTrue(json.load(handle)['fdmFriendly'])

    def test_toggle_is_exact_idempotent_and_validated(self):
        session = worker.Session()
        disabled = session.apply('set_fdm_friendly', {'value': False})
        self.assertFalse(disabled['fdmFriendly'])
        self.assertFalse(session.data['fdmFriendly'])
        enabled = session.apply('set_fdm_friendly', {'value': True})
        self.assertTrue(enabled['fdmFriendly'])
        same = session.apply('set_fdm_friendly', {'value': True})
        self.assertFalse(same['changed'])
        with self.assertRaises(ModelError) as caught:
            session.apply('set_fdm_friendly', {'value': 'no'})
        self.assertEqual(caught.exception.code, 'INVALID_ARGUMENT')


if __name__ == '__main__':
    unittest.main()
