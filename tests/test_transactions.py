"""Atomic edits, deferred rebuild, selective caching and metadata-only updates."""
import copy
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'T3D-Builder/Kernel'))
import worker
from sketch import ModelError


def edit(operation,**args): return {'operation':operation,'args':args}


def cylinder(prefix,radius=2,height=3):
    return [edit('add',id=prefix+'-sketch',type='sketch',name=prefix+' profile',spec={
                'planeId':'XY','entities':[{'id':'circle','type':'circle','center':[0,0],'radius':radius}]}),
            edit('add',id=prefix,type='extrude',name=prefix,spec={'sketchId':prefix+'-sketch','distance':height})]


class Transactions(unittest.TestCase):
    def setUp(self): self.s=worker.Session()

    def batch(self,operations,**options): return self.s.apply('batch',{'operations':operations,**options})

    def test_batch_rebuilds_once_and_undo_redo_are_one_step(self):
        with patch.object(worker,'build',wraps=worker.build) as rebuild:
            result=self.batch(cylinder('body'))
            self.assertEqual(rebuild.call_count,1)
        self.assertTrue(result['changed'])
        self.assertEqual(result['affectedIds'],['body-sketch','body'])
        self.assertEqual(len(self.s.undo),1)
        self.assertEqual(result['geometry']['volumeMm3'],{'piFactor':12})
        self.s.apply('undo',{})
        self.assertEqual(self.s.built['nodes'],{})
        self.s.apply('redo',{})
        self.assertEqual(self.s.apply('measure',{'bodyId':'body'})['volumeMm3'],{'piFactor':12})

    def test_invalid_final_feature_rolls_back_entire_batch(self):
        operations=cylinder('body')+[edit('add',id='bad',type='extrude',name='bad',spec={'sketchId':'missing','distance':2})]
        with self.assertRaises(ModelError): self.batch(operations)
        self.assertEqual(self.s.data['features'],[])
        self.assertEqual(self.s.undo,[])
        self.assertEqual(self.s.scene,{'bodies':[],'lines':[]})

    def test_intermediate_inconsistency_is_allowed_in_atomic_batch(self):
        operations=cylinder('body')
        operations.insert(1,edit('edit_feature',id='body-sketch',spec={'planeId':'elevated'}))
        operations.insert(2,edit('add',id='elevated',type='plane',name='elevated',spec={'basePlane':'XY','offset':2}))
        operations.insert(3,edit('reorder_feature',id='elevated',index=0))
        self.batch(operations)
        self.assertEqual(self.s.built['nodes']['body']['shape']['primitives'][0]['start'][2],2)

    def test_stage_does_no_geometry_work_and_rebuild_commits_once(self):
        with patch.object(worker,'build',side_effect=AssertionError('stage rebuilt')):
            result=self.batch(cylinder('body'),deferRebuild=True)
        self.assertFalse(result['changed']); self.assertTrue(result['rebuildPending'])
        self.assertEqual(self.s.data['features'],[]); self.assertEqual(self.s.undo,[])
        self.assertEqual(self.s.apply('get_transaction',{})['pendingOperationCount'],2)
        for operation,args in [('measure',{'bodyId':'body'}),('save',{'path':'unused.t3bp'}),('set_parameters',{'values':{'w':3}})]:
            with self.assertRaises(ModelError) as error: self.s.apply(operation,args)
            self.assertEqual(error.exception.code,'REBUILD_REQUIRED')
        result=self.s.apply('rebuild',{})
        self.assertTrue(result['changed']); self.assertFalse(result['rebuildPending'])
        self.assertEqual(len(self.s.undo),1)
        self.assertIn('body',self.s.built['active'])
        with patch.object(worker,'build',side_effect=AssertionError('no-op rebuilt')):
            self.assertFalse(self.s.apply('rebuild',{})['changed'])

    def test_bad_draft_rebuild_preserves_prior_model_and_can_discard(self):
        self.batch(cylinder('body'))
        before=copy.deepcopy(self.s.data)
        self.batch([edit('edit_feature',id='body',spec={'distance':0})],deferRebuild=True)
        with self.assertRaises(ModelError): self.s.apply('rebuild',{})
        self.assertEqual(self.s.data,before); self.assertIsNotNone(self.s.pending)
        result=self.s.apply('discard_pending',{})
        self.assertTrue(result['draftChanged']); self.assertFalse(result['changed'])
        self.assertIsNone(self.s.pending); self.assertEqual(len(self.s.undo),1)
        self.assertFalse(self.s.apply('discard_pending',{})['draftChanged'])

    def test_staged_transaction_survives_worker_restore(self):
        self.batch(cylinder('original'))
        result=self.batch(cylinder('staged'),deferRebuild=True)
        restored=worker.Session(); restored.apply('restore',result['checkpoint'])
        self.assertIsNotNone(restored.pending)
        self.assertNotIn('staged',restored.built['nodes'])
        restored.apply('rebuild',{})
        self.assertIn('staged',restored.built['nodes'])
        restored.apply('undo',{})
        self.assertIn('original',restored.built['nodes']); self.assertNotIn('staged',restored.built['nodes'])

    def test_parameter_edit_only_rebuilds_dependent_branch(self):
        self.batch([edit('set_parameters',values={'radius':2,'height':3})]+cylinder('first','radius','height')+cylinder('second',7,2))
        first=self.s.built['nodes']['first']; second=self.s.built['nodes']['second']
        result=self.s.apply('set_parameters',{'values':{'height':6}})
        self.assertEqual(result['buildStats']['rebuiltFeatureIds'],['first'])
        self.assertIs(self.s.built['nodes']['second'],second)
        self.assertIsNot(self.s.built['nodes']['first'],first)
        self.assertEqual(self.s.apply('measure',{'bodyId':'first'})['volumeMm3'],{'piFactor':24})
        result=self.s.apply('set_parameters',{'values':{'radius':3}})
        self.assertEqual(result['buildStats']['rebuiltFeatureIds'],['first-sketch','first'])

    def test_metadata_edits_do_no_geometry_solve_measure_or_tessellation(self):
        self.batch(cylinder('body'))
        node=self.s.built['nodes']['body']; vertices=self.s.scene['bodies'][0]['vertices']
        with patch.object(worker.g,'feature',side_effect=AssertionError('geometry rebuilt')), \
             patch.object(worker,'solve',side_effect=AssertionError('sketch solved')), \
             patch.object(worker,'display',side_effect=AssertionError('display tessellated')), \
             patch.object(worker.g,'measure',side_effect=AssertionError('geometry measured')):
            result=self.s.apply('set_color',{'id':'body','color':'#123abc'})
            self.assertEqual(result['buildStats']['rebuiltFeatureIds'],[])
            self.s.apply('set_material',{'id':'body','densityKgPerM3':7850})
            self.s.apply('set_color',{'id':'body','color':None})
        self.assertIs(self.s.built['nodes']['body'],node)
        self.assertIs(self.s.scene['bodies'][0]['vertices'],vertices)
        self.assertIsNone(self.s.scene['bodies'][0]['color'])

    def test_identical_edit_and_batch_are_idempotent(self):
        operations=cylinder('body')
        self.batch(operations)
        history=len(self.s.undo)
        self.assertFalse(self.batch(operations)['changed'])
        self.assertFalse(self.s.apply('edit_feature',{'id':'body','spec':{'distance':3}})['changed'])
        self.assertEqual(len(self.s.undo),history)

    def test_reorder_rejects_forward_dependency_without_mutation(self):
        self.batch(cylinder('body')+cylinder('second'))
        before=copy.deepcopy(self.s.data)
        with self.assertRaises(ModelError): self.s.apply('reorder_feature',{'id':'body','index':0})
        self.assertEqual(self.s.data,before)
        self.s.apply('reorder_feature',{'id':'second-sketch','index':0})
        self.assertEqual(self.s.data['features'][0]['id'],'second-sketch')

    def test_incremental_result_matches_full_rebuild(self):
        self.batch([edit('set_parameters',values={'radius':2,'height':3})]+cylinder('first','radius','height')+cylinder('second',7,2))
        for radius,height in [(3,4),(2,9),(8,1)]:
            self.s.apply('set_parameters',{'values':{'radius':radius,'height':height}})
            cold=worker.build(self.s.data)
            for key in ('active','nodes','parameters','features','colors','densities','occurrences'):
                self.assertEqual(self.s.built[key],cold[key])
            self.assertEqual(self.s.scene,worker.display(cold))

    def test_appearance_export_save_and_reopen_preserve_exact_model(self):
        self.batch(cylinder('body')+[edit('set_color',id='body',color='#ABCDEF'),edit('set_material',id='body',densityKgPerM3=7850)])
        with tempfile.TemporaryDirectory() as directory:
            path=str(pathlib.Path(directory)/'transaction.t3bp')
            self.s.apply('save',{'path':path}); self.s.apply('new',{}); self.s.apply('open',{'path':path})
        self.assertEqual(self.s.built['colors']['body'],'#ABCDEF')
        self.assertEqual(self.s.built['densities']['body'],7850)


if __name__=='__main__': unittest.main(verbosity=2)
