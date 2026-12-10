"""Stable feature IDs and unique-name addressing through normal worker operations."""
import pathlib
import sys
import tempfile
import unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'T3D-Builder/Kernel'))
import worker
from sketch import ModelError

class References(unittest.TestCase):
    def setUp(self):
        self.s=worker.Session()
        self.s.apply('batch',{'operations':[
            {'operation':'add','args':{'id':'datum','type':'plane','name':'基准','spec':{'basePlane':'XY','offset':2}}},
            {'operation':'add','args':{'id':'profile','type':'sketch','name':'轮廓','spec':{'planeId':'基准','entities':[{'id':'c','type':'circle','center':[0,0],'radius':2}]}}},
            {'operation':'add','args':{'id':'part','type':'extrude','name':'零件','spec':{'sketchId':'轮廓','distance':3}}}]})
    def test_names_resolve_to_persisted_stable_ids(self):
        self.assertEqual(self.s.data['features'][1]['spec']['planeId'],'datum')
        self.assertEqual(self.s.data['features'][2]['spec']['sketchId'],'profile')
        self.assertEqual(self.s.apply('measure',{'bodyId':'零件'})['volumeMm3'],{'piFactor':12})
        self.assertEqual(self.s.apply('get_feature',{'id':'轮廓'})['feature']['id'],'profile')
        self.s.apply('edit_feature',{'id':'轮廓','name':'新轮廓'})
        self.assertEqual(self.s.apply('measure',{'bodyId':'零件'})['volumeMm3'],{'piFactor':12})
    def test_duplicate_names_fail_with_candidate_ids(self):
        self.s.apply('edit_feature',{'id':'profile','name':'重复'})
        self.s.apply('edit_feature',{'id':'datum','name':'重复'})
        with self.assertRaises(ModelError) as result: self.s.apply('get_feature',{'id':'重复'})
        self.assertEqual(result.exception.code,'AMBIGUOUS_REFERENCE')
        self.assertEqual(set(result.exception.details['candidateIds']),{'profile','datum'})
        self.assertEqual(self.s.apply('get_feature',{'id':'profile'})['feature']['id'],'profile')
    def test_batches_and_staged_rebuild_resolve_new_names(self):
        self.s.apply('batch',{'operations':[{'operation':'edit_feature','args':{'id':'零件','spec':{'distance':6}}}], 'deferRebuild':True})
        self.s.apply('rebuild',{})
        self.assertEqual(self.s.apply('measure',{'bodyId':'零件'})['volumeMm3'],{'piFactor':24})
        self.s.apply('batch',{'operations':[{'operation':'add','args':{'id':'instance','type':'occurrence','name':'实例','spec':{'partId':'零件'}}}]})
        self.assertEqual(self.s.apply('get_bom',{'occurrenceIds':['实例']})['items'][0]['partId'],'part')
    def test_name_resolution_preserves_parameter_expression_scope(self):
        self.s.apply('edit_feature',{'id':'datum','name':'r'})
        self.s.apply('set_parameters',{'values':{'r':3,'bodyId':'r'}})
        self.assertEqual(self.s.built['parameters']['bodyId'],3)
    def test_ids_take_precedence_and_project_reopens(self):
        self.s.apply('edit_feature',{'id':'datum','name':'part'})
        self.assertEqual(self.s.apply('get_feature',{'id':'part'})['feature']['type'],'extrude')
        with tempfile.TemporaryDirectory() as directory:
            path=str(pathlib.Path(directory)/'named.t3bp')
            self.s.apply('save',{'path':path});self.s.apply('new',{});self.s.apply('open',{'path':path})
        self.assertEqual(self.s.apply('measure',{'bodyId':'零件'})['volumeMm3'],{'piFactor':12})

if __name__=='__main__': unittest.main(verbosity=2)
