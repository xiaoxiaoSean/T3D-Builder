import json, os, pathlib, struct, subprocess, sys, tempfile, unittest

ROOT=pathlib.Path(__file__).resolve().parents[1]

class ExactKernel(unittest.TestCase):
    def setUp(self):
        self.log=tempfile.TemporaryFile()
        self.p=subprocess.Popen([sys.executable,'-u',str(ROOT/'T3D-Builder/Kernel/worker.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.log,encoding='utf8',env={**os.environ,'PYTHONUTF8':'1'}); self.i=0
    def tearDown(self):
        self.p.stdin.close(); self.p.wait(timeout=10); self.p.stdout.close(); self.log.close()
    def call(self,op,error=None,**args):
        self.p.stdin.write(json.dumps(dict(operation=op,args=args))+'\n'); self.p.stdin.flush(); line=self.p.stdout.readline()
        if not line:
            self.log.seek(0); self.fail(self.log.read().decode(errors='replace'))
        r=json.loads(line)
        if error: self.assertEqual(r.get('code'),error,r); return r
        self.assertTrue(r['ok'],r); return r['result']
    def add(self,kind,**args):
        self.i+=1; i=f'f{self.i}'; self.call('add',id=i,type=kind,name=kind,spec=args); return i
    def circle(self,r=2,plane='XY',center=(0,0)):
        return self.add('sketch',planeId=plane,entities=[dict(id='c',type='circle',center=list(center),radius=r)])
    def rect(self,x,X,y,Y):
        ps=[[x,y],[X,y],[X,Y],[x,Y]]
        return self.add('sketch',planeId='XY',entities=[dict(id=str(i),type='line',start=a,end=b) for i,(a,b) in enumerate(zip(ps,ps[1:]+ps[:1]))])
    def plane(self,z): return dict(origin=[0,0,z],normal=[0,0,1],xAxis=[1,0,0])
    def test_exact_values_circle_and_boundary(self):
        self.call('set_parameters',values={'r':'0.1+0.2','h':'10/3'})
        s=self.circle('r'); b=self.add('extrude',sketchId=s,distance='h')
        q=self.call('query_plane',plane=self.plane('1/3'))
        self.assertEqual(q['sections'][0]['curves'],[{'type':'circle','center':[0,0],'radius':'3/10'}]); self.assertNotIn('tolerance',json.dumps(q).lower())
        self.assertEqual(self.call('measure',bodyId=b)['volumeMm3'],{'piFactor':'3/10'})
        for x,state in [('0.3','boundary'),('0.300000000000000000000000000001','outside'),('0.299999999999999999999999999999','inside')]:
            self.assertEqual(self.call('query_space',point=[x,0,1])['state'],state)
        self.call('query_space',point=[0,0,1],toleranceMm=1,error='UNSUPPORTED_FIELD')
        self.call('set_parameters',values={'r':0},error='DEGENERATE_GEOMETRY')
    def test_constraints_history_and_file(self):
        s=self.add('sketch',planeId='XY',entities=[dict(id='c',type='circle',center=['0','0'],radius=1)],constraints=[dict(id='size',type='radius',a='c',value='1/3')]); b=self.add('extrude',sketchId=s,distance=3)
        self.assertEqual(self.call('solve_sketch',id=s)['solved']['degreesOfFreedom'],0)
        self.call('edit_sketch',id=s,spec={'constraints':[dict(id='A',type='radius',a='c',value='1/3'),dict(id='B',type='radius',a='c',value='1/3+0.00000000000000000001')]},error='CONSTRAINT_CONFLICT')
        self.call('edit_feature',id=b,spec={'distance':6}); self.call('undo')
        self.assertEqual(self.call('measure',bodyId=b)['volumeMm3'],{'piFactor':'1/3'}); self.call('redo')
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'模型.t3bp'; stl=p.with_suffix('.stl')
            self.call('save',path=str(p)); self.assertNotIn('tolerance',p.read_text(encoding='utf8').lower()); self.call('new'); self.call('open',path=str(p)); self.assertEqual(self.call('measure',bodyId=b)['volumeMm3'],{'piFactor':'2/3'})
            counts=[]
            for v in (.1,.01,.001,.0001):
                self.call('export',path=str(stl),format='stl',deviationMm=v); raw=stl.read_bytes(); n=struct.unpack_from('<I',raw,80)[0]; self.assertEqual(len(raw),84+50*n); counts.append(n)
            self.assertEqual(counts,sorted(counts)); self.assertGreater(counts[-1],counts[0])
            p.write_text('{broken',encoding='utf8'); self.call('open',path=str(p),error='FILE_ERROR'); self.assertEqual(self.call('measure',bodyId=b)['volumeMm3'],{'piFactor':'2/3'})
    def test_boxes_boolean_and_space(self):
        a=self.add('extrude',sketchId=self.rect(0,3,0,3),distance=3); b=self.add('extrude',sketchId=self.rect(1,2,1,2),distance=3)
        solid=self.add('boolean',targetId=a,toolId=b,operation='subtract'); m=self.call('measure',bodyId=solid)
        self.assertEqual(m['volumeMm3'],24); self.assertEqual(m['areaMm2'],64); self.assertEqual(m['centroid'],['3/2']*3)
        out=self.call('query_space',min=[0,0,0],max=[3,3,3]); self.assertEqual(out['occupiedVolumeMm3'],24); self.assertEqual(out['state'],'partial')
        self.assertEqual(self.call('query_space',point=[1,1,1])['state'],'boundary'); self.assertEqual(self.call('query_space',point=[1,'1/2',1])['state'],'inside')
    def test_exact_swept_revolved_and_lofted(self):
        a=self.circle(); b=self.add('sweep',sketchId=a,path=[dict(type='line',start=[0,0,0],end=[0,0,7])]); self.assertEqual(self.call('measure',bodyId=b)['volumeMm3'],{'piFactor':28})
        t=self.add('revolve',sketchId=self.circle(center=(6,0)),axisOrigin=[0,0,0],axisDirection=[0,1,0],angle=360); self.assertEqual(self.call('measure',bodyId=t)['volumeMm3'],{'piPower':2,'factor':8,'sqrt':36})
        self.assertEqual(self.call('query_space',point=[6,0,0],bodyIds=[t])['state'],'inside'); self.assertEqual(self.call('query_space',point=[8,0,0],bodyIds=[t])['state'],'boundary')
        pl=self.add('plane',basePlane='XY',offset=10); s=self.circle(1,plane=pl)
        l=self.add('loft',sections=[dict(sketchId=a),dict(sketchId=s)]); self.assertEqual(self.call('measure',bodyId=l)['volumeMm3'],{'piFactor':'70/3'}); self.assertEqual(self.call('query_plane',plane=self.plane(5),modes=['section'],bodyIds=[l])['sections'][0]['curves'][0]['radius'],'3/2')
        self.call('add',id='unsupported',type='fillet',name='fillet',spec=dict(bodyId=b,edgeKeys=['edge'],radius=1),error='UNSUPPORTED_EXACT_OPERATION')
        self.assertEqual(self.call('measure',bodyId=b)['volumeMm3'],{'piFactor':28})

    def test_neutral_mesh_sources(self):
        from zipfile import ZipFile
        with tempfile.TemporaryDirectory() as root:
            root=pathlib.Path(root); source=root/'one.obj'; source.write_text('v 0 0 0\nv 2 0 0\nv 0 2 0\nf 1 2 3\n')
            self.call('import',id='obj',name='obj',path=str(source),format='obj',error='UNIT_REQUIRED')
            self.call('import',id='obj',name='obj',path=str(source),format='obj',unit='mm')
            m=self.call('measure',bodyId='obj'); self.assertEqual(m['areaMm2'],2); self.assertNotIn('signedVolumeMm3',m)
            source=root/'test.3mf'
            xml='<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" unit="centimeter"><resources><object id="1"><mesh><vertices><vertex x="0" y="0" z="0"/><vertex x="1" y="0" z="0"/><vertex x="0" y="1" z="0"/></vertices><triangles><triangle v1="0" v2="1" v3="2"/></triangles></mesh></object></resources><build><item objectid="1"/></build></model>'
            with ZipFile(source,'w') as z:
                z.writestr('_rels/.rels','<Relationships><Relationship Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel" Target="/3D/3dmodel.model"/></Relationships>'); z.writestr('3D/3dmodel.model',xml)
            self.call('import',id='mf',name='mf',path=str(source),format='3mf')
            self.assertEqual(self.call('measure',bodyId='mf')['areaMm2'],50)

    def test_exact_pattern_mirror_rebuild(self):
        self.call('set_parameters',values={'d':'3/2'})
        a=self.add('extrude',sketchId=self.rect(0,2,0,1),distance=1)
        pattern=self.add('linear_pattern',bodyId=a,step=['d',0,0],count=3)
        self.assertEqual(self.call('measure',bodyId=pattern)['volumeMm3'],5)
        mirror=self.add('mirror',bodyId=pattern,planeId='YZ')
        self.assertEqual(self.call('measure',bodyId=mirror)['bounds']['min'],[-5,0,0])
        self.call('set_parameters',values={'d':'2/3'})
        self.assertEqual(self.call('measure',bodyId=mirror)['volumeMm3'],'10/3')
        self.assertEqual(self.call('query_space',bodyIds=[mirror],point=['-10/3','1/2','1/2'])['state'],'boundary')
        self.call('set_parameters',values={'d':0},error='INVALID_PARAMETER')
        self.assertEqual(self.call('measure',bodyId=mirror)['volumeMm3'],'10/3')
        s=self.add('extrude',sketchId=self.circle(2,center=(4,0)),distance=2)
        m=self.add('mirror',bodyId=s,planeId='YZ')
        cut=self.call('query_plane',plane=self.plane(1),bodyIds=[m],modes=['section'])
        self.assertEqual(cut['sections'][0]['curves'],[{'type':'circle','center':[-4,0],'radius':2}])

    def test_concave_prism_and_bad_profiles(self):
        def polygon(coords):
            return self.add('sketch',planeId='XY',entities=[dict(id=str(i),type='line',start=a,end=b) for i,(a,b) in enumerate(zip(coords,coords[1:]+coords[:1]))])
        s=polygon([[0,0],[3,0],[3,1],[1,1],[1,3],[0,3]])
        b=self.add('extrude',sketchId=s,distance=-2)
        self.assertEqual(self.call('measure',bodyId=b)['volumeMm3'],10)
        self.assertEqual(self.call('measure',bodyId=b)['centroid'],['11/10','11/10',-1])
        self.assertEqual(self.call('query_space',point=[2,2,-1])['state'],'outside')
        self.assertEqual(self.call('query_space',point=[1,2,-1])['state'],'boundary')
        self.assertEqual(len(self.call('query_plane',plane=self.plane(-1),modes=['section'])['sections'][0]['curves']),6)
        twisted=polygon([[0,0],[3,3],[0,3],[3,0]])
        self.call('add',id='crossed',type='extrude',name='crossed',spec=dict(sketchId=twisted,distance=1),error='INVALID_PROFILE')

    def test_mesh_transform_preserves_source(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'part.obj'; p.write_text('v 0 0 0\nv 2 0 0\nv 0 2 0\nf 1 2 3\n')
            self.call('import',id='src',name='src',path=str(p),format='obj',unit='mm')
            dst=self.add('mesh_transform',sourceId='src',scale='3/2',placement=self.plane(1),reverseWinding=True)
            m=self.call('measure',bodyId=dst); self.assertEqual(m['bounds']['max'],[3,3,1]); self.assertEqual(m['areaMm2'],'9/2'); self.assertEqual(m['sourceKind'],'mesh')
            self.assertEqual(self.call('measure',bodyId='src')['areaMm2'],2)
            self.call('delete_feature',id='src',error='INVALID_REFERENCE')

    def test_driving_linear_constraints(self):
        def constraint(i,t,a,b=None,value=None):
            result=dict(id=i,type=t,a=a)
            if b is not None: result['b']=b
            if value is not None: result['value']=value
            return result
        self.call('set_parameters',values={'width':'11/3'})
        edges=[dict(id='edge',type='line',start=[2,3],end=[9,8]),dict(id='pin',type='point',at=[0,0])]
        cs=[constraint('fixed','fixed','pin'),constraint('join','coincident','edge.start','pin'),constraint('h','horizontal','edge'),constraint('width','distance_x','edge.start','edge.end','width')]
        sid=self.add('sketch',planeId='XY',entities=edges,constraints=cs)
        result=self.call('solve_sketch',id=sid)['solved']; self.assertEqual(result['degreesOfFreedom'],0); self.assertEqual(result['entities'][0]['end'],['11/3',0])
        self.call('set_parameters',values={'width':'7/3'}); self.assertEqual(self.call('solve_sketch',id=sid)['solved']['entities'][0]['end'],['7/3',0])
        self.call('edit_sketch',id=sid,spec={'constraints':cs+[constraint('conflict','distance_x','edge.start','edge.end',7)]},error='CONSTRAINT_CONFLICT')
        incomplete=self.add('sketch',planeId='XY',entities=edges,constraints=[constraint('h','horizontal','edge')]); self.assertEqual(self.call('solve_sketch',id=incomplete)['solved']['degreesOfFreedom'],5)

    def test_exact_oblique_cylinder_section(self):
        body=self.add('extrude',sketchId=self.circle(2),distance=10)
        f=dict(origin=[0,0,5],xAxis=['4/5',0,'-3/5'],normal=['3/5',0,'4/5'])
        e=self.call('query_plane',plane=f,bodyIds=[body],modes=['section'])['sections'][0]['curves'][0]
        self.assertEqual(e,{'type':'ellipse','center':[0,0],'majorDirection':['-3/5',0],'majorRadius':'5/2','minorRadius':2})
        f['origin']=[0,0,0]; result=self.call('query_plane',plane=f,bodyIds=[body],modes=['section']); self.assertEqual(result['unsupported']['section'][0]['code'],'UNSUPPORTED_EXACT_OPERATION')

    def test_axial_cylinder_section_tangent_and_miss(self):
        body=self.add('extrude',sketchId=self.circle(2),distance=10)
        def cut(x):
            f=dict(origin=[x,0,0],xAxis=[0,1,0],normal=[1,0,0]); return self.call('query_plane',plane=f,bodyIds=[body],modes=['section'])['sections'][0]['curves']
        self.assertEqual(len(cut(0)),4)
        self.assertEqual(cut(2),[{'type':'line','start':[0,0],'end':[0,10]}])
        self.assertEqual(cut('2.000000000000000000000000000001'),[])
        self.assertEqual(cut(1)[0]['start'][0],{'constant':0,'factor':1,'sqrt':3})

    def test_exact_bezier_curve_surface_eval_and_render(self):
        curve=self.add('sketch',planeId='XY',entities=[dict(id='silhouette',type='bezier',controlPoints=[[0,0],[3,6],[6,0]])])
        data=self.call('solve_sketch',id=curve)['solved']['entities'][0]
        self.assertEqual(data['type'],'bezier'); self.assertEqual(data['controlPoints'],[[0,0],[3,6],[6,0]])
        self.call('evaluate_curve',sketchId=curve,curveId='silhouette',parameter='1/2')
        self.call('set_parameters',values={'peak':4})
        net=[[[0,0,0],[5,0,2],[10,0,0]],[[0,5,0],[5,5,'peak'],[10,5,0]],[[0,10,0],[5,10,2],[10,10,0]]]
        sid=self.add('bezier_surface',controlNet=net)
        m=self.call('measure',bodyId=sid); self.assertEqual(m['sourceKind'],'exact_surface'); self.assertEqual(m['bounds']['max'],[10,10,4])
        ev=self.call('evaluate_surface',surfaceId=sid,u='1/2',v='1/2'); self.assertEqual(ev['point'],[5,5,'3/2']); self.assertEqual(ev['normal'],[0,0,-100])
        scene=self.call('view'); self.assertEqual(len(scene['bodies']),1); self.assertTrue(scene['bodies'][0]['triangles'])
        self.assertEqual(self.call('query_space',point=[5,5,2])['state'],'outside')
        self.call('query_space',bodyIds=[sid],point=[5,5,2],error='UNSUPPORTED_EXACT_OPERATION')
        self.call('set_parameters',values={'peak':8}); self.assertEqual(self.call('evaluate_surface',surfaceId=sid,u='1/2',v='1/2')['point'],[5,5,'5/2'])

    def test_exact_vertical_edge_chamfer_and_fillet(self):
        source=self.add('extrude',sketchId=self.rect(0,10,0,10),distance=10)
        topology=self.call('list_topology',bodyId=source)['edges']
        edge=next(e['key'] for e in topology if e['curve']['type']=='line' and e['curve']['start'][0]==0 and e['curve']['start'][1]==0 and e['curve']['start'][2]!=e['curve']['end'][2])
        fillet=self.add('fillet',bodyId=source,edgeKeys=[edge],radius=1)
        volume=self.call('measure',bodyId=fillet)['volumeMm3']
        self.assertEqual(volume,{'constant':990,'terms':[{'piFactor':'5/2'}],'piPower':0})
        self.assertEqual(self.call('measure',bodyId=fillet)['areaMm2'],{'constant':578,'terms':[{'piFactor':'11/2'}],'piPower':0})
        self.assertEqual(self.call('query_space',bodyIds=[fillet],point=['1/10','1/10',5])['state'],'outside')
        self.assertEqual(self.call('query_space',bodyIds=[fillet],point=[0,1,5])['state'],'boundary')
        source2=self.add('extrude',sketchId=self.rect(0,10,0,10),distance=10)
        chamfer=self.add('chamfer',bodyId=source2,edgeKeys=[edge],distance=1)
        self.assertEqual(self.call('measure',bodyId=chamfer)['volumeMm3'],995)
        self.assertEqual(self.call('measure',bodyId=chamfer)['areaMm2'],579)
        self.assertEqual(self.call('measure',bodyId=chamfer)['areaMm2'],579)
        self.call('edit_feature',id=fillet,spec={'radius':6},error='INVALID_PARAMETER')
        self.assertEqual(self.call('measure',bodyId=fillet)['volumeMm3'],volume)

    def test_exact_nurbs_curve_and_surface(self):
        nurbs=self.add('sketch',planeId='XY',entities=[dict(id='spline',type='nurbs',degree=2,controlPoints=[[0,0],[2,4],[4,0]],weights=[1,2,1],knots=[0,0,0,1,1,1])])
        solved=self.call('solve_sketch',id=nurbs)['solved']['entities'][0]
        self.assertEqual(solved['domain'],[0,1])
        mid=self.call('evaluate_curve',sketchId=nurbs,curveId='spline',parameter='1/2')['point']
        self.assertEqual(mid,[2,'8/3'])
        self.call('edit_sketch',id=nurbs,spec={'entities':[dict(id='spline',type='nurbs',degree=2,controlPoints=[[0,0],[2,4],[4,0]],weights=[1,0,1],knots=[0,0,0,1,1,1])]},error='INVALID_SPLINE')
        self.call('set_parameters',values={'w':'3/2'})
        net=[[[0,0,0],[0,2,0]],[[2,0,0],[2,2,'w']]]
        patch=self.add('bezier_surface',uDegree=1,vDegree=1,controlNet=net,weights=[[1,1],[1,'w']])
        value=self.call('evaluate_surface',surfaceId=patch,u='1/2',v='1/2')
        self.assertEqual(value['point'],['10/9','10/9','1/2'])
        self.assertEqual(value['normal'],['-128/81','-128/81','2816/729'])

if __name__=='__main__': unittest.main(verbosity=2)








