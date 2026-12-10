"""Core 3MF packages, selected instances, mesh round trips and atomic failures."""
import pathlib
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from fractions import Fraction as Q
from zipfile import ZipFile

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'T3D-Builder/Kernel'))
import worker
import mesh_exchange as mx
from geometry import box
from sketch import BASE,ModelError,json_exact

CORE='{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}'

class ThreeMfExport(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.path=pathlib.Path(self.directory.name)/'model.3mf'
        self.body={'primitives':[box((Q(0),Q(0),Q(0)),(Q(2),Q(3),Q(4)))]}
    def tearDown(self): self.directory.cleanup()
    def read(self): return mx.build({'mesh':json_exact(mx.import_mesh(self.path,'3mf',None))})

    def test_native_mesh_roundtrip_and_package_relationships(self):
        mx.export_3mf(self.path,[(self.body,None,'#123456')])
        mesh=self.read()
        self.assertTrue(mesh['closed']); self.assertEqual(mesh['signedVolume'],24)
        with ZipFile(self.path) as archive:
            self.assertEqual(set(archive.namelist()),{'[Content_Types].xml','_rels/.rels','3D/3dmodel.model'})
            model=ET.fromstring(archive.read('3D/3dmodel.model'))
            self.assertEqual(model.attrib['unit'],'millimeter')
            self.assertEqual(model.find(CORE+'resources/'+CORE+'basematerials/'+CORE+'base').attrib['displaycolor'],'#123456FF')
            self.assertEqual(len(model.find(CORE+'build')),1)

    def test_selected_mesh_components_preserve_assembly_placements(self):
        frame={**BASE['XY'],'origin':(Q(10),Q(0),Q(0))}
        mx.export_3mf(self.path,[(self.body,None,'#FF0000'),(self.body,frame,'#00FF00')])
        mesh=self.read()
        self.assertTrue(mesh['closed']);self.assertEqual(mesh['signedVolume'],48)
        self.assertEqual(mx.measure(mesh)['bounds']['max'],(12,3,4))
        with ZipFile(self.path) as archive:
            model=ET.fromstring(archive.read('3D/3dmodel.model'))
            self.assertEqual(len(model.find(CORE+'build')),2)
            objects=model.findall(CORE+'resources/'+CORE+'object')
            self.assertEqual([obj.attrib['pindex'] for obj in objects],['0','1'])

    def test_imported_mesh_exports_without_native_reconstruction(self):
        mx.export_3mf(self.path,[(self.body,None,'#ABCDEF')])
        mesh=self.read()
        mx.export_3mf(self.path,[(mesh,None,'#ABCDEF')])
        self.assertEqual(self.read()['signedVolume'],24)

    def test_invalid_and_empty_export_preserve_existing_file(self):
        self.path.write_bytes(b'original')
        for objects in ([],[(self.body,None,'bad')],[({'sourceKind':'mesh','vertices':[(0,0,0),(1,0,0),(0,1,0)],'faces':[[0,1,2]]},None,'#FFFFFF')]):
            with self.assertRaises(ModelError): mx.export_3mf(self.path,objects)
            self.assertEqual(self.path.read_bytes(),b'original')

    def test_worker_selected_occurrence_coordinate_modes(self):
        session=worker.Session()
        session.apply('batch',{'operations':[
            {'operation':'add','args':{'id':'sk','type':'sketch','name':'base','spec':{'planeId':'XY','entities':[
                {'id':str(i),'type':'line','start':a,'end':b} for i,(a,b) in enumerate(zip([[0,0],[2,0],[2,3],[0,3]],[[2,0],[2,3],[0,3],[0,0]]))]}}},
            {'operation':'add','args':{'id':'body','type':'extrude','name':'body','spec':{'sketchId':'sk','distance':4}}},
            {'operation':'add','args':{'id':'placed','type':'occurrence','name':'placed','spec':{'partId':'body','placement':{'origin':[10,0,0],'normal':[0,0,1],'xAxis':[1,0,0]}}}},
            {'operation':'set_color','args':{'id':'placed','color':'#012345'}}]})
        for coordinates,maximum in [('part',2),('assembly',12)]:
            result=session.apply('export',{'path':str(self.path),'format':'3mf','occurrenceIds':['placed'],'coordinates':coordinates})
            self.assertTrue(result['approximate']);self.assertEqual(result['units'],'mm')
            mesh=self.read();self.assertEqual(mx.measure(mesh)['bounds']['max'][0],maximum)
            self.assertEqual(mesh['signedVolume'],24)

if __name__=='__main__': unittest.main(verbosity=2)
