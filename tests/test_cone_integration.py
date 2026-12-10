import pathlib
import tempfile
import unittest
from test_kernel import ExactKernel as _Base

class ConeIntegration(unittest.TestCase):
    setUp=_Base.setUp
    tearDown=_Base.tearDown
    call=_Base.call
    add=_Base.add
    plane=_Base.plane
    def test_analytic_cone_apex_export_and_parametric_edit(self):
        body=self.add('cone',bottomRadius=3,topRadius=0,height=4)
        measure=self.call('measure',bodyId=body)
        self.assertEqual(measure['volumeMm3'],{'piFactor':12})
        self.assertEqual(measure['centroid'],[0,0,1])
        self.assertEqual(measure['bounds'],{'min':[-3,-3,0],'max':[3,3,4]})
        self.assertEqual(self.call('query_space',bodyIds=[body],point=[0,0,4])['state'],'boundary')
        self.assertEqual(self.call('query_plane',bodyIds=[body],plane=self.plane(4),modes=['section'])['sections'][0]['points'],[[0,0]])
        with tempfile.TemporaryDirectory() as directory:
            path=pathlib.Path(directory)/'cone.stl'
            self.call('export',path=str(path),format='stl',bodyIds=[body],deviationMm='0.1')
            self.call('import',id='mesh',name='mesh',path=str(path),format='stl',unit='mm')
            mesh=self.call('measure',bodyId='mesh')
            self.assertTrue(mesh['closedOrientedEdges']);self.assertEqual(mesh['degenerateFaceCount'],0)
        self.call('edit_feature',id=body,spec={'topRadius':1})
        self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],{'piFactor':'52/3'})


del _Base
if __name__=='__main__':unittest.main()
