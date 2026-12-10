import pathlib
import tempfile
import unittest
from test_kernel import ExactKernel as _Base

class SpatialCurveIntegration(unittest.TestCase):
    setUp=_Base.setUp
    tearDown=_Base.tearDown
    call=_Base.call
    add=_Base.add

    def test_curve_feature_display_query_transform_and_recompute(self):
        self.call('set_parameters',values={'h':4})
        curve=self.add('spatial_curve',type='bezier',controlPoints=[[0,0,0],[2,'h',3],[4,0,6]])
        sample=self.call('evaluate_spatial_curve',curveId=curve,parameter='1/2')
        self.assertEqual(sample['point'],[2,2,3]);self.assertEqual(sample['tangent'],[4,0,6])
        self.assertEqual(self.call('inspect_geometry',id=curve)['geometryKind'],'curve')
        transformed=self.add('spatial_curve_transform',sourceId=curve,matrix=[[0,-1,0],[1,0,0],[0,0,1]],translation=[10,0,0])
        self.assertEqual(self.call('evaluate_spatial_curve',curveId=transformed,parameter='1/2')['point'],[8,2,3])
        self.assertIn('curve',self.call('get_feature',id=transformed))
        self.assertEqual(self.call('query_space',point=[2,2,3])['state'],'outside')
        scene=self.call('view');self.assertEqual(len(scene['bodies']),0);self.assertEqual(len(scene['lines']),2)
        self.call('set_parameters',values={'h':8})
        self.assertEqual(self.call('evaluate_spatial_curve',curveId=transformed,parameter='1/2')['point'],[6,2,3])
        self.call('undo')
        self.assertEqual(self.call('evaluate_spatial_curve',curveId=transformed,parameter='1/2')['point'],[8,2,3])
        with tempfile.TemporaryDirectory() as directory:
            path=pathlib.Path(directory)/'curves.t3bp'
            self.call('save',path=str(path));self.call('new');self.call('open',path=str(path))
        self.assertEqual(self.call('evaluate_spatial_curve',curveId=curve,parameter='1/2')['point'],[2,2,3])

    def test_bad_curve_edits_rollback(self):
        curve=self.add('spatial_curve',controlPoints=[[0,0,0],[2,4,3],[4,0,6]])
        self.call('edit_feature',id=curve,spec={'weights':[1,0,1]},error='INVALID_SPLINE')
        self.assertEqual(self.call('evaluate_spatial_curve',curveId=curve,parameter='1/2')['point'],[2,2,3])
        self.call('evaluate_spatial_curve',curveId=curve,parameter=2,error='INVALID_PARAMETER')


del _Base
if __name__=='__main__':unittest.main()
