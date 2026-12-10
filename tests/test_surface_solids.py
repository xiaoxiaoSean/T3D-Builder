"""End-to-end regressions for sketch solids and exact trim/sew/thicken operations."""
from test_kernel import ExactKernel as _Base
import unittest
from fractions import Fraction as Q
import json
import pathlib
import tempfile


class SurfaceSolids(unittest.TestCase):
    setUp = _Base.setUp
    tearDown = _Base.tearDown
    call = _Base.call
    add = _Base.add
    rect = _Base.rect
    plane = _Base.plane
    def panel(self,a,b,c):
        add=lambda p,q:[x+y for x,y in zip(p,q)]
        return self.add('bezier_surface',controlNet=[[a,c],[b,add(b,[x-y for x,y in zip(c,a)])]])

    def test_sew_closed_cube_and_gap(self):
        patches=[self.panel([0,0,0],[2,0,0],[0,2,0]),
                 self.panel([0,0,2],[2,0,2],[0,2,2]),
                 self.panel([0,0,0],[2,0,0],[0,0,2]),
                 self.panel([0,2,0],[2,2,0],[0,2,2]),
                 self.panel([0,0,0],[0,2,0],[0,0,2]),
                 self.panel([2,0,0],[2,2,0],[2,0,2])]
        self.call('add',id='duplicate',type='sew_surfaces',name='duplicate',spec={'surfaceIds':[patches[0],self.panel([0,0,0],[2,0,0],[0,2,0])],'asSolid':False},error='NON_MANIFOLD_SHELL')
        failed=self.call('add',id='open',type='sew_surfaces',name='gap',spec={'surfaceIds':patches[:-1]},error='OPEN_SHELL')
        self.assertTrue(failed['details']['openEdges'])
        open_shell=self.add('sew_surfaces',surfaceIds=patches[:-1],asSolid=False)
        self.call('add',id='bad-fill',type='fill_shell',name='bad',spec={'shellId':open_shell},error='OPEN_SHELL')
        capped=self.add('cap_shell',shellId=open_shell)
        self.assertEqual(self.call('measure',bodyId=capped)['volumeMm3'],8)
        closed_shell=self.add('sew_surfaces',surfaceIds=patches,asSolid=False)
        filled=self.add('fill_shell',shellId=closed_shell)
        self.assertEqual(self.call('measure',bodyId=filled)['volumeMm3'],8)
        body=self.add('sew_surfaces',surfaceIds=patches)
        result=self.call('measure',bodyId=body)
        self.assertEqual(self.call('query_space',min=[0,0,0],max=[1,1,1],bodyIds=[body])['state'],'full')
        self.assertEqual(self.call('query_space',min=[2,0,0],max=[3,1,1],bodyIds=[body])['state'],'touching')
        self.assertEqual(result['volumeMm3'],8); self.assertEqual(result['areaMm2'],24); self.assertEqual(result['centroid'],[1,1,1])
        self.assertEqual(self.call('query_space',point=[1,1,1],bodyIds=[body])['state'],'inside')
        self.assertEqual(self.call('query_space',point=[2,1,1],bodyIds=[body])['state'],'boundary')
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'shell.t3bp'
            self.call('save',path=str(p)); self.call('new'); self.call('open',path=str(p)); self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],8)

    def test_planar_trim_thickness_and_boolean(self):
        p=self.panel([0,0,0],[4,0,0],[0,4,0])
        trim=self.add('trim_surface',surfaceId=p,uRange=['1/4','3/4'],vRange=['1/4','3/4'])
        body=self.add('thicken',surfaceId=trim,thickness=2)
        result=self.call('measure',bodyId=body); self.assertEqual(result['volumeMm3'],8); self.assertEqual(result['centroid'],[2,2,1])
        self.assertEqual(self.call('query_space',point=[2,2,1])['state'],'inside')
        self.call('evaluate_surface',surfaceId=trim,u=0,v=0,error='INVALID_PARAMETER')
        # Thickened patches are real polyhedral solids and can be cut against a sketch extrusion.
        cutter=self.add('extrude',sketchId=self.rect(0,2,0,4),distance=2)
        cut=self.add('boolean',targetId=body,toolId=cutter,operation='subtract')
        self.assertEqual(self.call('measure',bodyId=cut)['volumeMm3'],4)
        with tempfile.TemporaryDirectory() as d:
            obj=pathlib.Path(d)/'cut.stl'
            self.call('export',path=str(obj),format='stl',bodyIds=[cut])
            self.call('import',id='roundtrip',name='roundtrip',path=str(obj),format='stl',unit='mm')
            self.assertEqual(abs(Q(self.call('measure',bodyId='roundtrip')['signedVolumeMm3'])),4)

    def test_polygon_trim_and_curved_graph_thickening(self):
        patch=self.panel([0,0,0],[4,0,0],[0,4,0])
        trimmed=self.add('trim_surface',surfaceId=patch,uvLoop=[[0,0],[1,0],[0,1]])
        nested=self.add('trim_surface',surfaceId=trimmed,uRange=['1/2',1])
        nested_solid=self.add('thicken',surfaceId=nested,thickness=3)
        self.assertEqual(self.call('measure',bodyId=nested_solid)['volumeMm3'],6)
        body=self.add('thicken',surfaceId=trimmed,thickness=3)
        self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],24)
        directional=self.add('thicken',surfaceId=trimmed,thickness=3,mode='directional',direction=[0,0,2])
        self.assertEqual(self.call('measure',bodyId=directional)['volumeMm3'],24)
        self.call('evaluate_surface',surfaceId=trimmed,u='3/4',v='3/4',error='INVALID_PARAMETER')
        curved=self.add('bezier_surface',controlNet=[[[0,0,0],[0,2,0],[0,4,0]],[[2,0,0],[2,2,4],[2,4,0]],[[4,0,0],[4,2,0],[4,4,0]]])
        self.call('add',id='normal',name='normal',type='thicken',spec={'surfaceId':curved,'thickness':1},error='UNSUPPORTED_EXACT_OPERATION')
        solid=self.add('thicken',surfaceId=curved,thickness='1/2',mode='directional',direction=[0,0,1])
        self.assertEqual(self.call('measure',bodyId=solid)['volumeMm3'],8)
        self.assertEqual(self.call('query_space',bodyIds=[solid],point=[2,2,'5/4'])['state'],'inside')
        self.assertEqual(self.call('query_space',bodyIds=[solid],point=[2,2,'3/2'])['state'],'boundary')
        self.assertEqual(self.call('query_space',bodyIds=[solid],point=[2,2,'1.5000000000000000000000001'])['state'],'outside')
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'curved.stl'; self.call('export',path=str(p),format='stl',bodyIds=[solid]); self.call('import',id='curved-mesh',name='mesh',path=str(p),format='stl',unit='mm')
            self.assertTrue(self.call('measure',bodyId='curved-mesh')['closedOrientedEdges'])

    def test_solid_boolean_planar_all_operations(self):
        p=self.panel([0,0,0],[4,0,0],[0,4,0])
        a=self.add('thicken',surfaceId=p,thickness=2)
        q=self.panel([2,0,0],[6,0,0],[2,4,0]); b=self.add('thicken',surfaceId=q,thickness=2)
        # Each transaction consumes its operands; undo lets the independent operations use the same baseline.
        for operation,volume in [('intersect',16),('subtract',16),('union',48)]:
            body=self.add('boolean',targetId=a,toolId=b,operation=operation)
            self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],volume)
            if operation=='union': self.assertEqual(self.call('query_space',bodyIds=[body],point=[2,2,1])['state'],'inside')
            self.call('undo')

    def test_closed_bezier_sketch_extrudes_to_real_solid(self):
        sketch=self.add('sketch',planeId='XY',entities=[{'id':'arch','type':'bezier','controlPoints':[[0,0],[2,4],[4,0]]},
                    {'id':'base','type':'line','start':[4,0],'end':[0,0]}])
        result=self.call('add',id='curved-body',type='extrude',name='filled sketch',spec={'sketchId':sketch,'distance':3})
        self.assertEqual(result['geometry']['geometryKind'],'solid'); self.assertEqual(result['geometry']['volumeMm3'],16)
        self.assertEqual(self.call('query_space',point=[2,1,1],bodyIds=['curved-body'])['state'],'inside')
        self.assertEqual(self.call('query_space',point=[2,2,1],bodyIds=['curved-body'])['state'],'boundary')
        self.assertEqual(self.call('query_space',point=[2,'2.00000000000000000001',1],bodyIds=['curved-body'])['state'],'outside')
        cut=self.call('query_plane',bodyIds=['curved-body'],plane=self.plane(1),modes=['section'])['sections'][0]['curves']
        self.assertTrue(any(c['type']=='bezier' for c in cut))
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'curve.stl'; self.call('export',path=str(p),format='stl',bodyIds=['curved-body'])
            self.call('import',id='mesh',name='mesh',path=str(p),format='stl',unit='mm')
            self.assertTrue(self.call('measure',bodyId='mesh')['closedOrientedEdges'])
        self.call('edit_sketch',id=sketch,spec={'entities':[{'id':'arch','type':'bezier','controlPoints':[[0,0],[2,8],[4,0]]},
                    {'id':'base','type':'line','start':[4,0],'end':[0,0]}]})
        self.assertEqual(self.call('measure',bodyId='curved-body')['volumeMm3'],32)

    def test_curved_graph_boolean_without_surface_approximation(self):
        patch=self.add('bezier_surface',controlNet=[[[0,0,0],[0,4,0]],[[4,0,0],[4,4,2]]])
        # Bilinear height function is a curved graph; its Z offset stays exact.
        a=self.add('thicken',surfaceId=patch,mode='directional',direction=[0,0,1],thickness=2)
        b=self.add('thicken',surfaceId=patch,mode='directional',direction=[0,0,1],thickness='1/2')
        for operation,volume in [('union',32),('intersect',8),('subtract',24)]:
            result=self.add('boolean',targetId=a,toolId=b,operation=operation)
            self.assertEqual(self.call('measure',bodyId=result)['volumeMm3'],volume)
            if operation=='subtract':
                self.assertEqual(self.call('query_space',bodyIds=[result],point=[2,2,'3/4'])['state'],'outside')
                self.assertEqual(self.call('query_space',bodyIds=[result],point=[2,2,'3/2'])['state'],'inside')
            self.call('undo')



    def test_graph_boolean_result_can_be_used_in_following_booleans(self):
        def graph(z):
            return self.add('bezier_surface', controlNet=[[[0,0,z],[0,4,z]],
                [[4,0,z],[4,4,str(Q(z)+2)]]])
        patch=graph(0)
        middle_patch=graph(1)
        whole=self.add('thicken',surfaceId=patch,mode='directional',thickness=3)
        middle=self.add('thicken',surfaceId=middle_patch,mode='directional',thickness=1)
        split=self.add('boolean',targetId=whole,toolId=middle,operation='subtract')
        self.assertEqual(self.call('measure',bodyId=split)['volumeMm3'],32)
        self.assertEqual(self.call('query_space',bodyIds=[split],point=[2,2,2])['state'],'outside')
        replacement=self.add('thicken',surfaceId=middle_patch,mode='directional',thickness=1)
        restored=self.add('boolean',targetId=split,toolId=replacement,operation='union')
        self.assertEqual(self.call('measure',bodyId=restored)['volumeMm3'],48)
        self.assertEqual(self.call('query_space',bodyIds=[restored],point=[2,2,'3/2'])['state'],'inside')
        self.call('undo')
        lower=self.add('thicken',surfaceId=patch,mode='directional',thickness=1)
        clipped=self.add('boolean',targetId=split,toolId=lower,operation='intersect')
        self.assertEqual(self.call('measure',bodyId=clipped)['volumeMm3'],16)

    def test_slanted_boolean_exports_closed_boundary(self):
        a=self.add('thicken',surfaceId=self.panel([0,0,0],[3,0,0],[0,2,0]),thickness=2)
        b=self.add('thicken',surfaceId=self.add('bezier_surface',controlNet=[[['3/2',-1,1],['-1/2',1,1]],[['7/2',1,1],['3/2',3,1]]]),thickness=2)
        for operation,volume in [('intersect','11/2'),('subtract','13/2'),('union','45/2')]:
            result=self.add('boolean',targetId=a,toolId=b,operation=operation)
            self.assertEqual(self.call('measure',bodyId=result)['volumeMm3'],volume)
            with tempfile.TemporaryDirectory() as d:
                p=pathlib.Path(d)/'slanted.stl'
                self.call('export',path=str(p),format='stl',bodyIds=[result])
                self.call('import',id='slanted-mesh',name='mesh',path=str(p),format='stl',unit='mm')
                measured=self.call('measure',bodyId='slanted-mesh')
                self.assertTrue(measured['closedOrientedEdges'])
                # STL stores binary32 mesh coordinates, while native volume above stays exact.
                self.assertAlmostEqual(float(abs(Q(measured['signedVolumeMm3']))),float(Q(volume)),places=5)
            self.call('undo')
            self.call('undo')

    def test_thickness_recompute_reopen_and_invalid_write_rollback(self):
        patch=self.panel([0,0,0],[4,0,0],[0,4,0])
        self.call('set_parameters',values={'wall':'1/3'})
        trim=self.add('trim_surface',surfaceId=patch,uRange=['1/4','3/4'],vRange=['1/4','3/4'])
        body=self.add('thicken',surfaceId=trim,thickness='wall')
        self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],'4/3')
        self.call('set_parameters',values={'wall':'2/3'})
        self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],'8/3')
        self.call('edit_feature',id=body,spec={'thickness':0},error='INVALID_PARAMETER')
        self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],'8/3')
        self.call('undo')
        self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],'4/3')
        self.call('redo')
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'parametric.t3bp'
            self.call('save',path=str(p))
            self.assertNotIn('tolerance',p.read_text(encoding='utf8').lower())
            self.call('new')
            self.call('open',path=str(p))
            self.assertEqual(self.call('inspect_geometry',id=body)['volumeMm3'],'8/3')
            self.call('set_parameters',values={'wall':-1})
            self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],4)
            self.assertEqual(self.call('query_space',bodyIds=[body],point=[2,2,'-1/2'])['state'],'inside')


    def test_clockwise_concave_trim_preserves_region(self):
        patch=self.panel([0,0,0],[4,0,0],[0,4,0])
        loop=[[0,0],[0,1],['1/2',1],['1/2','1/2'],[1,'1/2'],[1,0]]
        trim=self.add('trim_surface',surfaceId=patch,uvLoop=loop)
        body=self.add('thicken',surfaceId=trim,thickness=2)
        self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],24)
        self.assertEqual(self.call('query_space',bodyIds=[body],point=[3,3,1])['state'],'outside')
        self.assertEqual(self.call('query_space',bodyIds=[body],point=[1,3,1])['state'],'inside')
        cropped=self.add('trim_surface',surfaceId=trim,vRange=[0,'1/2'])
        cropped_body=self.add('thicken',surfaceId=cropped,thickness=2)
        self.assertEqual(self.call('measure',bodyId=cropped_body)['volumeMm3'],16)


    def test_sew_exact_subdivided_edges_and_reject_tiny_gap(self):
        patches=[self.panel([0,0,0],[2,0,0],[0,2,0]),
                 self.panel([0,0,2],[1,0,2],[0,2,2]),
                 self.panel([1,0,2],[2,0,2],[1,2,2]),
                 self.panel([0,0,0],[2,0,0],[0,0,2]),
                 self.panel([0,2,0],[2,2,0],[0,2,2]),
                 self.panel([0,0,0],[0,2,0],[0,0,2]),
                 self.panel([2,0,0],[2,2,0],[2,0,2])]
        body=self.add('sew_surfaces',surfaceIds=patches)
        self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],8)
        self.assertEqual(self.call('measure',bodyId=body)['areaMm2'],24)
        shell=self.add('sew_surfaces',surfaceIds=patches,asSolid=False)
        self.assertTrue(self.call('inspect_geometry',id=shell)['boundaryClosed'])
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'subdivided.stl'
            self.call('export',path=str(p),format='stl',bodyIds=[body])
            self.call('import',id='subdivided-mesh',name='mesh',path=str(p),format='stl',unit='mm')
            self.assertTrue(self.call('measure',bodyId='subdivided-mesh')['closedOrientedEdges'])
        front_left=self.panel([0,0,0],[1,0,0],[0,0,2])
        front_right=self.panel([1,0,0],[2,0,0],[1,0,2])
        open_shell=self.add('sew_surfaces',surfaceIds=[patches[0]]+patches[4:]+[front_left,front_right],asSolid=False)
        capped=self.add('cap_shell',shellId=open_shell)
        self.assertEqual(self.call('measure',bodyId=capped)['volumeMm3'],8)
        moved=self.add('bezier_surface',controlNet=[[[0,0,'2.0000000000000000000000001'],[0,2,'2.0000000000000000000000001']],
                    [[1,0,'2.0000000000000000000000001'],[1,2,'2.0000000000000000000000001']]])
        self.call('add',id='gap',type='sew_surfaces',name='gap',spec={'surfaceIds':[moved]+patches[:1]+patches[2:]},error='OPEN_SHELL')
        self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],8)


    def test_boolean_same_operand_and_empty_result_are_transactional(self):
        body=self.add('thicken',surfaceId=self.panel([0,0,0],[2,0,0],[0,2,0]),thickness=2)
        for operation in ('union','intersect'):
            result=self.add('boolean',targetId=body,toolId=body,operation=operation)
            self.assertEqual(self.call('measure',bodyId=result)['volumeMm3'],8)
            self.call('undo')
        self.call('add',id='empty',type='boolean',name='empty',spec={'targetId':body,'toolId':body,'operation':'subtract'},error='NO_SOLID')
        self.assertEqual(self.call('measure',bodyId=body)['volumeMm3'],8)


del _Base

if __name__=='__main__':
    import unittest
    unittest.main(verbosity=2)
