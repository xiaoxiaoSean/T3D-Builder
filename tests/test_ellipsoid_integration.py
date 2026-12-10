"""New ellipsoid feature entry points and exact query/display integration."""
import pathlib
import sys
import tempfile
import unittest
from test_kernel import ExactKernel as _Base

class EllipsoidIntegration(unittest.TestCase):
    setUp=_Base.setUp
    tearDown=_Base.tearDown
    call=_Base.call
    add=_Base.add
    plane=_Base.plane

    def test_parameterized_ellipsoid_measure_section_and_history(self):
        self.call('set_parameters',values={'a':3,'b':2,'c':1})
        body=self.add('ellipsoid',radii=['a','b','c'])
        info=self.call('inspect_geometry',id=body)
        self.assertEqual(info['volumeMm3'],{'piFactor':8})
        self.assertEqual(info['solidRepresentation'],'exact_analytic_ellipsoid')
        self.assertEqual(self.call('query_space',bodyIds=[body],point=[3,0,0])['state'],'boundary')
        self.assertEqual(self.call('query_space',bodyIds=[body],point=['3.00000000000000000001',0,0])['state'],'outside')
        section=self.call('query_plane',plane=self.plane(0),bodyIds=[body],modes=['section'])['sections'][0]
        self.assertEqual(section['classification'],'ellipse')
        self.assertEqual(section['matrix'],[['1/9',0,0],[0,'1/4',0],[0,0,-1]])
        projection=self.call('query_plane',plane=self.plane(0),bodyIds=[body],modes=['projection'])
        self.assertEqual(projection['projection'][0]['type'],'ellipse')
        self.call('set_parameters',values={'c':2})
        self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],{'piFactor':16})
        self.call('undo')
        self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],{'piFactor':8})
        self.call('redo')
        with tempfile.TemporaryDirectory() as directory:
            path=pathlib.Path(directory)/'ellipsoid.t3bp'
            self.call('save',path=str(path));self.call('new');self.call('open',path=str(path))
            self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],{'piFactor':16})

    def test_mirrored_rotated_ellipsoid_and_sphere_export(self):
        body=self.add('ellipsoid',radius=1,center=[0,0,0],placement={'origin':[5,0,0],'normal':[0,0,1],'xAxis':['3/5','4/5',0]})
        reflected=self.add('mirror',bodyId=body,planeId='YZ')
        self.assertEqual(self.call('measure',bodyId=reflected)['centroid'],[-5,0,0])
        self.assertEqual(self.call('query_space',bodyIds=[reflected],point=[-4,0,0])['state'],'boundary')
        with tempfile.TemporaryDirectory() as directory:
            path=pathlib.Path(directory)/'sphere.stl'
            self.call('export',path=str(path),format='stl',bodyIds=[reflected],deviationMm='0.1')
            self.call('import',id='sphere-mesh',name='sphere-mesh',path=str(path),format='stl',unit='mm')
            self.assertTrue(self.call('measure',bodyId='sphere-mesh')['closedOrientedEdges'])


del _Base
if __name__=='__main__':unittest.main()
