import json, os, pathlib, subprocess, tempfile, time, urllib.error, urllib.request

root=pathlib.Path(__file__).resolve().parents[1]
exe=pathlib.Path(os.environ.get('T3D_TEST_EXE',root/'T3D-Builder/bin/Debug/net10.0-windows/T3D-Builder.exe')).resolve()
port=int(os.environ.get('T3D_TEST_PORT','8766'))
url=f'http://127.0.0.1:{port}/mcp'
try:
    urllib.request.urlopen(url,timeout=.5)
except urllib.error.HTTPError:
    raise RuntimeError(f'Close the existing MCP listener on port {port} before the smoke test.')
except urllib.error.URLError:
    pass
with tempfile.TemporaryDirectory() as settings:
    env={**os.environ,'T3D_SETTINGS_DIRECTORY':settings}
    workspace=pathlib.Path(settings)
    (workspace/'settings.json').write_text(json.dumps({'Port':port,'Workspace':settings}))
    p=subprocess.Popen([str(exe)],cwd=exe.parent,env=env)
    try:
        def rpc(method, params, origin=None):
            headers={'Accept':'application/json, text/event-stream','Content-Type':'application/json','MCP-Protocol-Version':'2025-11-25'}
            if origin: headers['Origin']=origin
            req=urllib.request.Request(url,json.dumps(dict(jsonrpc='2.0',id=1,method=method,params=params)).encode(),headers)
            with urllib.request.urlopen(req,timeout=8) as r:
                raw=r.read().decode()
                if r.headers.get_content_type()=='text/event-stream': raw=next(line[6:] for line in raw.splitlines() if line.startswith('data: '))
                data=json.loads(raw); assert 'error' not in data,data; return data['result']
        for _ in range(100):
            try: init=rpc('initialize',dict(protocolVersion='2025-11-25',capabilities={},clientInfo=dict(name='smoke',version='1'))); break
            except urllib.error.URLError:
                if p.poll() is not None: raise RuntimeError(f'App stopped ({p.returncode}).')
                time.sleep(.1)
        else: raise RuntimeError('MCP did not start.')
        assert 'repeatedly inspect' in init['instructions'] and 'do not merely stack primitive solids' in init['instructions'],init
        names={t['name'] for t in rpc('tools/list',{})['tools']}; assert {'query_plane','query_space','get_modeling_guide','extrude','export_model'}<=names
        try: rpc('tools/list',{},'https://example.invalid'); raise AssertionError('foreign Origin accepted')
        except urllib.error.HTTPError as e: assert e.code==403,e
        def call(name, error=None, **args):
            reply=rpc('tools/call',dict(name=name,arguments=args)); assert all(c['type']=='text' for c in reply['content']),reply
            value=reply['structuredContent']; assert reply.get('isError',False)==bool(error),reply
            if error: assert value['code']==error,reply
            return value
        guide=call('get_modeling_guide'); assert 're-query' in ' '.join(guide['workflow'])
        initial=call('get_document_state'); doc=dict(documentId=initial['documentId']); expected=dict(expectedRevision=initial['revision'])
        a=call('create_sketch',**doc,**expected,spec={'planeId':'XY','entities':[dict(id='c',type='circle',center=[0,0],radius='1/3')]})
        call('set_parameters',**doc,**expected,values={'x':3},error='STALE_DOCUMENT')
        b=call('extrude',**doc,expectedRevision=a['state']['revision'],spec=dict(sketchId=a['affectedId'],distance=3)); expected=dict(expectedRevision=b['state']['revision'])
        found=call('query_plane',**doc,**expected,query={'plane':{'origin':[0,0,1],'normal':[0,0,1],'xAxis':[1,0,0]},'modes':['section']})
        assert found['result']['sections'][0]['curves'][0]=={'type':'circle','center':[0,0],'radius':'1/3'},found
        call('query_plane',**doc,**expected,query={'plane':'XY','toleranceMm':1},error='UNSUPPORTED_FIELD')
        call('save_project',**doc,**expected,path='../test.t3bp',error='WORKSPACE_DENIED')
        call('save_project',**doc,**expected,path='circle.t3bp'); assert (workspace/'circle.t3bp').is_file()
        call('export_model',**doc,**expected,path='circle.stl',format='stl'); assert (workspace/'circle.stl').stat().st_size>84
        imported=call('import_model',**doc,**expected,path='circle.stl',format='stl',unit='mm'); mesh_id=imported['affectedId']; expected=dict(expectedRevision=imported['state']['revision'])
        mesh=call('measure',**doc,**expected,bodyId=mesh_id)['result']; assert mesh['sourceKind']=='mesh' and mesh['closedOrientedEdges'],mesh
        verts=call('list_mesh_vertices',**doc,**expected,meshId=mesh_id,limit=2)['result']; assert len(verts['vertices'])==2,verts
        dist=call('measure_mesh_points',**doc,**expected,meshId=mesh_id,first=0,second=1)['result']; assert dist['distanceMm']['sqrt']!=0,dist
        def occurrence(spec):
            result=call('create_occurrence',**doc,**expected,spec=spec); expected.update(expectedRevision=result['state']['revision']); return result['affectedId']
        def placement(x): return dict(origin=[x,0,0],normal=[0,0,1],xAxis=[1,0,0])
        group=occurrence({'placement':placement(10)})
        chosen=occurrence({'partId':mesh_id,'parentId':group,'placement':placement('1/3')})
        omitted=occurrence({'partId':mesh_id,'fixedMate':{'targetId':chosen,'frame':placement('2/3')}})
        assert call('get_bom',**doc,**expected)['result']['items'][0]['quantity']==2
        assert call('get_bom',**doc,**expected,occurrenceIds=[group])['result']['items'][0]['quantity']==1
        listed=call('list_assembly',**doc,**expected)['result']['occurrences']; assert listed[chosen]['worldPlacement']['origin']==['31/3',0,0] and listed[omitted]['worldPlacement']['origin']==[11,0,0],listed
        changed=call('set_color',**doc,**expected,id=mesh_id,color='#123456'); expected.update(expectedRevision=changed['state']['revision'])
        changed=call('set_color',**doc,**expected,id=chosen,color='#ff0080'); expected.update(expectedRevision=changed['state']['revision'])
        call('set_color',**doc,**expected,id=chosen,color='blue',error='INVALID_COLOR')
        output=call('export_model',**doc,**expected,path='测试.obj',format='obj',occurrenceIds=[chosen])['result']
        obj=(workspace/'测试.obj').read_text(); mtl=(workspace/output['materialFile']).read_text()
        assert 'usemtl rgb_FF0080' in obj and 'rgb_123456' not in mtl and 'newmtl rgb_FF0080' in mtl,(obj[:200],mtl)
        assert obj.count('\no component_')==1 and 'mtllib '+output['materialFile'] in obj
        for name,coords,origin in [('local','part',[0,0,0]),('placed','assembly',['31/3',0,0])]:
            exported=call('export_model',**doc,**expected,path=name+'.t3bp',format='t3bp',occurrenceIds=[chosen],coordinates=coords)['result']
            assert exported['occurrenceIds']==[chosen],exported
            data=json.loads((workspace/(name+'.t3bp')).read_text(encoding='utf8')); assert [f['id'] for f in data['features']]==[mesh_id,chosen],data.keys()
            assert data['features'][-1]['spec']['placement']['origin']==origin and data['features'][-1]['color']=='#FF0080'
        call('export_model',**doc,**expected,path='placed.stl',format='stl',occurrenceIds=[group],coordinates='assembly')
        import struct
        raw=(workspace/'placed.stl').read_bytes(); lo=min(struct.unpack_from('<f',raw,i+k)[0] for i in range(84,len(raw),50) for k in (12,24,36))
        assert 9<lo<11,lo
        reopened=call('open_project',**doc,**expected,path='placed.t3bp',discardUnsaved=True)['state']; assert reopened['meshIds']==[mesh_id] and reopened['occurrenceIds']==[chosen],reopened
        caps=call('get_modeling_capabilities'); assert {'model','verify','exchange','drawing','assembly','catalog'}<={w['category'] for w in caps['workflows']}
        doc.update(documentId=reopened['documentId']); expected.update(expectedRevision=reopened['revision'])
        cat=call('list_catalog_interfaces',**doc,**expected)['result']; assert cat['guides'][0]['blockLengthMm']=='347/10' and cat['guides'][1]['mountingPitchAlongMm']==20,cat
        def write_tool(name, **args):
            data=call(name,**doc,**expected,**args); expected.update(expectedRevision=data['state']['revision']); return data['affectedId']
        pts=[[0,0],[4,0],[4,3],[0,3]]
        sid=write_tool('create_sketch',spec={'planeId':'XY','entities':[dict(id=f'e{i}',type='line',start=pt,end=pts[(i+1)%4]) for i,pt in enumerate(pts)]})
        bid=write_tool('extrude',spec={'sketchId':sid,'distance':2})
        pat=write_tool('linear_pattern',spec={'bodyId':bid,'step':[4,0,0],'count':2})
        mirrored=write_tool('mirror_body',spec={'bodyId':pat,'planeId':'YZ'})
        assert call('measure',**doc,**expected,bodyId=mirrored)['result']['volumeMm3']==48
        write_tool('delete_feature',id=mirrored); write_tool('delete_feature',id=pat)
        write_tool('set_material_density',id=bid,densityKgPerM3=7800)
        assert call('measure',**doc,**expected,bodyId=bid)['result']['massKg']=='117/625000'
        aa=write_tool('create_occurrence',spec={'partId':bid})
        bb=write_tool('create_occurrence',spec={'partId':bid,'placement':placement(3)})
        check=call('check_assembly_interference',**doc,**expected,firstId=aa,secondId=bb)['result']; assert check['state']=='interference' and check['overlapMm3']==6,check
        write_tool('edit_feature',id=bb,spec={'placement':placement(4)})
        assert call('check_assembly_interference',**doc,**expected,firstId=aa,secondId=bb)['result']['state']=='touching'
        write_tool('edit_feature',id=bb,spec={'placement':placement('9/2')})
        gap=call('check_assembly_interference',**doc,**expected,firstId=aa,secondId=bb)['result']; assert gap['minimumDistanceMm']=={'sqrt':'1/4'} and gap['state']=='separate',gap
        did=write_tool('create_drawing_view',spec={'bodyId':bid,'plane':'XY','mode':'projection'})
        assert len(call('get_drawing_view',**doc,**expected,id=did)['result']['entities'])==8
        call('export_drawing_dxf',**doc,**expected,id=did,path='view.dxf'); assert 'AcDbLine' in (workspace/'view.dxf').read_text()
        section=write_tool('create_drawing_view',spec={'bodyId':bid,'plane':{'origin':[0,0,1],'xAxis':[1,0,0],'normal':[0,0,1]},'mode':'section'})
        assert len(call('get_drawing_view',**doc,**expected,id=section)['result']['entities'])==4
        write_tool('edit_feature',id=bid,spec={'distance':'1/2'})
        assert call('get_drawing_view',**doc,**expected,id=section)['result']['entities']==[]
        derived=write_tool('transform_mesh',spec={'sourceId':mesh_id,'scale':2})
        assert call('measure',**doc,**expected,bodyId=derived)['result']['sourceKind']=='mesh'
        assert call('measure_mesh_points',**doc,**expected,meshId=derived,first=0,second=1)['result']['distanceMm']['sqrt'] != 0
        concave=[[0,0],[3,0],[3,1],[1,1],[1,3],[0,3]]
        prism=write_tool('create_sketch',spec={'planeId':'XY','entities':[dict(id=f'e{i}',type='line',start=pt,end=concave[(i+1)%6]) for i,pt in enumerate(concave)]})
        shape=write_tool('extrude',spec={'sketchId':prism,'distance':-2})
        assert call('measure',**doc,**expected,bodyId=shape)['result']['volumeMm3']==10
        assert call('query_space',**doc,**expected,query={'bodyIds':[shape],'point':[2,2,-1]})['result']['state']=='outside'
        driver=write_tool('create_sketch',spec={'planeId':'XY','entities':[{'id':'a','type':'line','start':[0,0],'end':[10,9]}],
            'constraints':[{'id':'anchor','type':'fixed','a':'a.start'},{'id':'horizontal','type':'horizontal','a':'a'},
                           {'id':'length','type':'distance_x','a':'a.start','b':'a.end','value':'10/3'}]})
        solved=call('solve_sketch',**doc,**expected,id=driver)['result']['solved']; assert solved['degreesOfFreedom']==0 and solved['entities'][0]['end']==['10/3',0],solved
        disk=write_tool('create_sketch',spec={'planeId':'XY','entities':[{'id':'circle','type':'circle','center':[0,0],'radius':2}]})
        cyl=write_tool('extrude',spec={'sketchId':disk,'distance':10})
        ell=call('query_plane',**doc,**expected,query={'plane':{'origin':[0,0,5],'normal':['3/5',0,'4/5'],'xAxis':['4/5',0,'-3/5']},'bodyIds':[cyl],'modes':['section']})['result']['sections'][0]['curves'][0]
        assert ell['type']=='ellipse' and ell['majorRadius']=='5/2',ell
        curve_id=write_tool('create_sketch',spec={'planeId':'XY','entities':[{'id':'shape','type':'bezier','controlPoints':[[0,0],[2,4],[4,0]]}]})
        midpoint=call('evaluate_bezier_curve',**doc,**expected,sketchId=curve_id,curveId='shape',parameter='1/2')['result']
        assert midpoint['point']==[2,2],midpoint
        net=[[[0,0,0],[2,0,0],[4,0,0]],[[0,2,0],[2,2,4],[4,2,0]],[[0,4,0],[2,4,0],[4,4,0]]]
        patch=write_tool('create_bezier_surface',spec={'controlNet':net})
        sample=call('evaluate_bezier_surface',**doc,**expected,surfaceId=patch,u='1/2',v='1/2')['result']
        assert sample['point']==[2,2,1] and sample['normal']==[0,0,-16],sample
        assert call('measure',**doc,**expected,bodyId=patch)['result']['sourceKind']=='exact_surface'
        nurbs_id=write_tool('create_sketch',spec={'planeId':'XY','entities':[{'id':'spline','type':'nurbs','degree':2,'controlPoints':[[0,0],[2,4],[4,0]],'weights':[1,2,1],'knots':[0,0,0,1,1,1]}]})
        assert call('evaluate_bezier_curve',**doc,**expected,sketchId=nurbs_id,curveId='spline',parameter='1/2')['result']['point']==[2,'8/3']
        patch2=write_tool('create_nurbs_surface',spec={'uDegree':1,'vDegree':1,'controlNet':[[[0,0,0],[0,2,0]],[[2,0,0],[2,2,1]]],'weights':[[1,1],[1,'3/2']]})
        surf_sample=call('evaluate_nurbs_surface',**doc,**expected,surfaceId=patch2,u='1/2',v='1/2')['result']; assert surf_sample['point']==['10/9','10/9','1/3'],surf_sample
        guide=call('surface_modeling_guide')['rule']; assert 'do not merely stack primitive solids' in guide
        box2d=[[0,0],[8,0],[8,6],[0,6]]
        sk=write_tool('create_sketch',spec={'planeId':'XY','entities':[dict(id=f'p{i}',type='line',start=point,end=box2d[(i+1)%4]) for i,point in enumerate(box2d)]})
        body=write_tool('extrude',spec={'sketchId':sk,'distance':12})
        topo=call('list_topology',**doc,**expected,bodyId=body)['result']['edges']
        chosen=next(e['key'] for e in topo if e['curve']['type']=='line' and e['curve']['start'][0]==0 and e['curve']['start'][1]==0 and e['curve']['start'][2]!=e['curve']['end'][2])
        rounded=write_tool('fillet',spec={'bodyId':body,'edgeKeys':[chosen],'radius':'1/2'})
        rv=call('measure',**doc,**expected,bodyId=rounded)['result']['volumeMm3']
        assert rv=={'constant':573,'terms':[{'piFactor':'3/4'}],'piPower':0},rv
        sk2=write_tool('create_sketch',spec={'planeId':'XY','entities':[dict(id=f'q{i}',type='line',start=point,end=box2d[(i+1)%4]) for i,point in enumerate(box2d)]})
        body2=write_tool('extrude',spec={'sketchId':sk2,'distance':12})
        topo2=call('list_topology',**doc,**expected,bodyId=body2)['result']['edges']
        edge2=next(e['key'] for e in topo2 if e['curve']['type']=='line' and e['curve']['start'][0]==0 and e['curve']['start'][1]==0 and e['curve']['start'][2]!=e['curve']['end'][2])
        bevel=write_tool('chamfer',spec={'bodyId':body2,'edgeKeys':[edge2],'distance':'1/2'})
        assert call('measure',**doc,**expected,bodyId=bevel)['result']['volumeMm3']=='1149/2'
        assert 'do not merely stack primitive solids' in call('surface_modeling_guide')['rule']
        # Regression for the reported shell-only workflow: exact trim -> thicken -> Boolean -> solid measurement.
        plane_patch=write_tool('create_bezier_surface',spec={'controlNet':[[[0,0,0],[0,4,0]],[[4,0,0],[4,4,0]]]})
        trimmed=write_tool('trim_surface',spec={'surfaceId':plane_patch,'uRange':['1/4','3/4'],'vRange':['1/4','3/4']})
        thick=call('thicken_surface',**doc,**expected,spec={'surfaceId':trimmed,'thickness':2})
        expected.update(expectedRevision=thick['state']['revision']); thick_id=thick['affectedId']
        assert thick['geometry']['geometryKind']=='solid' and thick['geometry']['closed'] and thick['geometry']['volumeMm3']==8,thick['geometry']
        assert thick_id in thick['state']['solidIds'] and plane_patch in thick['state']['surfaceIds']
        assert call('query_space',**doc,**expected,query={'bodyIds':[thick_id],'point':[2,2,1]})['result']['state']=='inside'
        cutterpts=[[0,0],[2,0],[2,4],[0,4]]
        cut_sketch=write_tool('create_sketch',spec={'planeId':'XY','entities':[dict(id=f'l{i}',type='line',start=x,end=cutterpts[(i+1)%4]) for i,x in enumerate(cutterpts)]})
        cut_body=write_tool('extrude',spec={'sketchId':cut_sketch,'distance':2})
        result=call('boolean',**doc,**expected,spec={'targetId':thick_id,'toolId':cut_body,'operation':'subtract'})
        expected.update(expectedRevision=result['state']['revision']); cut_id=result['affectedId']
        assert result['geometry']['geometryKind']=='solid' and result['geometry']['volumeMm3']==4,result['geometry']
        assert call('measure',**doc,**expected,bodyId=cut_id)['result']['volumeMm3']==4
        # Closed Bezier sketch must be filled, not converted to an open sheet.
        arch=write_tool('create_sketch',spec={'planeId':'XY','entities':[{'id':'arc','type':'bezier','controlPoints':[[0,0],[2,4],[4,0]]},{'id':'close','type':'line','start':[4,0],'end':[0,0]}]})
        filled=call('extrude',**doc,**expected,spec={'sketchId':arch,'distance':3}); expected.update(expectedRevision=filled['state']['revision'])
        assert filled['geometry']['geometryKind']=='solid' and filled['geometry']['volumeMm3']==16,filled['geometry']
        assert call('query_space',**doc,**expected,query={'bodyIds':[filled['affectedId']],'point':[2,1,1]})['result']['state']=='inside'
        # Sew six exactly matching surface faces, then report an open shell if a face is removed.
        patches=[]
        def make_patch(a,b,c):
            return write_tool('create_bezier_surface',spec={'controlNet':[[a,c],[b,[b[k]+c[k]-a[k] for k in range(3)]]]})
        for a,b,c in [([0,0,0],[2,0,0],[0,2,0]),([0,0,2],[2,0,2],[0,2,2]),([0,0,0],[2,0,0],[0,0,2]),([0,2,0],[2,2,0],[0,2,2]),([0,0,0],[0,2,0],[0,0,2]),([2,0,0],[2,2,0],[2,0,2])]: patches.append(make_patch(a,b,c))
        call('sew_surfaces',**doc,**expected,spec={'surfaceIds':patches[:-1]},error='OPEN_SHELL')
        open_shell=write_tool('sew_surfaces',spec={'surfaceIds':patches[:-1],'asSolid':False})
        inspected=call('inspect_geometry',**doc,**expected,id=open_shell)['result']; assert inspected['geometryKind']=='shell' and not inspected['boundaryClosed'] and inspected['openEdges'],inspected
        call('fill_shell',**doc,**expected,spec={'shellId':open_shell},error='OPEN_SHELL')
        cap=call('cap_shell',**doc,**expected,spec={'shellId':open_shell}); expected.update(expectedRevision=cap['state']['revision'])
        assert cap['geometry']['geometryKind']=='solid' and cap['geometry']['volumeMm3']==8,cap['geometry']
        closed_shell=write_tool('sew_surfaces',spec={'surfaceIds':patches,'asSolid':False})
        fill=call('fill_shell',**doc,**expected,spec={'shellId':closed_shell}); expected.update(expectedRevision=fill['state']['revision'])
        assert fill['geometry']['closed'] and fill['geometry']['volumeMm3']==8,fill['geometry']
        sewn=call('sew_surfaces',**doc,**expected,spec={'surfaceIds':patches,'asSolid':True}); expected.update(expectedRevision=sewn['state']['revision'])
        assert sewn['geometry']['geometryKind']=='solid' and sewn['geometry']['volumeMm3']==8,sewn['geometry']
        split_top=[make_patch([0,0,2],[1,0,2],[0,2,2]),make_patch([1,0,2],[2,0,2],[1,2,2])]
        divided=write_tool('sew_surfaces',spec={'surfaceIds':patches[:1]+split_top+patches[2:]})
        assert call('measure',**doc,**expected,bodyId=divided)['result']['volumeMm3']==8
        graph=write_tool('create_bezier_surface',spec={'controlNet':[[[0,0,0],[0,2,0],[0,4,0]],[[2,0,0],[2,2,4],[2,4,0]],[[4,0,0],[4,2,0],[4,4,0]]]})
        curved=call('thicken_surface',**doc,**expected,spec={'surfaceId':graph,'thickness':'1/2','mode':'directional','direction':[0,0,1]}); expected.update(expectedRevision=curved['state']['revision'])
        assert curved['geometry']['volumeMm3']==8 and curved['geometry']['geometryKind']=='solid',curved['geometry']
        clockwise=write_tool('trim_surface',spec={'surfaceId':plane_patch,'uvLoop':[[0,0],[0,1],['1/2',1],['1/2','1/2'],[1,'1/2'],[1,0]]})
        concave=write_tool('thicken_surface',spec={'surfaceId':clockwise,'thickness':2})
        assert call('measure',**doc,**expected,bodyId=concave)['result']['volumeMm3']==24
        base_graph=write_tool('create_bezier_surface',spec={'controlNet':[[[0,0,0],[0,4,0]],[[4,0,0],[4,4,2]]]})
        middle_graph=write_tool('create_bezier_surface',spec={'controlNet':[[[0,0,1],[0,4,1]],[[4,0,1],[4,4,3]]]})
        whole=write_tool('thicken_surface',spec={'surfaceId':base_graph,'mode':'directional','thickness':3})
        middle=write_tool('thicken_surface',spec={'surfaceId':middle_graph,'mode':'directional','thickness':1})
        split=write_tool('boolean',spec={'targetId':whole,'toolId':middle,'operation':'subtract'})
        assert call('measure',**doc,**expected,bodyId=split)['result']['volumeMm3']==32
        replacement=write_tool('thicken_surface',spec={'surfaceId':middle_graph,'mode':'directional','thickness':1})
        joined=write_tool('boolean',spec={'targetId':split,'toolId':replacement,'operation':'union'})
        assert call('query_space',**doc,**expected,query={'bodyIds':[joined],'point':[2,2,'3/2']})['result']['state']=='inside'
        call('save_project',**doc,**expected,path='surface-solids.t3bp')
        source_text=(workspace/'surface-solids.t3bp').read_text(encoding='utf-8'); assert 'tolerance' not in source_text.lower()
        reopened=call('open_project',**doc,**expected,path='surface-solids.t3bp',discardUnsaved=True)['state']
        doc.update(documentId=reopened['documentId']); expected.update(expectedRevision=reopened['revision'])
        assert call('inspect_geometry',**doc,**expected,id=joined)['result']['volumeMm3']==48
        revision=expected['expectedRevision']
        operations=[{'operation':'add','args':{'id':'transaction-sketch','type':'sketch','name':'batch circle','spec':{'planeId':'XY','entities':[{'id':'c','type':'circle','center':[0,0],'radius':2}]}}},
                    {'operation':'add','args':{'id':'transaction-body','type':'extrude','name':'batch body','spec':{'sketchId':'transaction-sketch','distance':3}}}]
        result=call('apply_transaction',**doc,**expected,operations=operations)
        assert result['state']['revision']==revision+1 and result['geometry']['volumeMm3']=={'piFactor':12},result
        expected.update(expectedRevision=result['state']['revision'])
        repeated=call('apply_transaction',**doc,**expected,operations=operations)
        assert not repeated['changed'] and repeated['state']['revision']==expected['expectedRevision']
        for name in ('undo','redo'):
            result=call(name,**doc,**expected); expected.update(expectedRevision=result['state']['revision'])
            if name=='undo': assert 'transaction-body' not in result['state']['solidIds'] and 'transaction-sketch' not in [f['id'] for f in result['state']['features']]
        revision=expected['expectedRevision']
        draft=call('apply_transaction',**doc,**expected,deferRebuild=True,operations=[{'operation':'edit_feature','args':{'id':'transaction-body','spec':{'distance':6}}}])
        assert draft['state']['revision']==revision and draft['state']['rebuildPending'] and not draft['changed']
        assert call('get_pending_transaction',**doc,**expected)['result']['pendingOperationCount']==1
        call('measure',**doc,**expected,bodyId='transaction-body',error='REBUILD_REQUIRED')
        call('save_project',**doc,**expected,path='pending-must-not-save.t3bp',error='REBUILD_REQUIRED')
        result=call('rebuild',**doc,**expected); expected.update(expectedRevision=result['state']['revision'])
        assert result['state']['revision']==revision+1 and result['geometry']['volumeMm3']=={'piFactor':24}
        assert result['buildStats']['rebuiltFeatureIds']==['transaction-body'],result['buildStats']
        call('apply_transaction',**doc,**expected,deferRebuild=True,operations=[{'operation':'edit_feature','args':{'id':'transaction-body','spec':{'distance':0}}}])
        call('rebuild',**doc,**expected,error='DEGENERATE_GEOMETRY')
        result=call('discard_pending_transaction',**doc,**expected)
        assert not result['state']['rebuildPending'] and result['state']['revision']==expected['expectedRevision']
        call('apply_transaction',**doc,**expected,error='INVALID_REFERENCE',operations=[{'operation':'set_color','args':{'id':'transaction-body','color':'#AABBCC'}},{'operation':'edit_feature','args':{'id':'missing','spec':{}}}])
        result=call('set_color',**doc,**expected,id='transaction-body',color='#123ABC')
        assert result['buildStats']['rebuiltFeatureIds']==[]
        expected.update(expectedRevision=result['state']['revision'])
        repeated=call('set_color',**doc,**expected,id='transaction-body',color='#123ABC')
        assert repeated['state']['revision']==expected['expectedRevision'] and not repeated['changed']
        call('export_model',**doc,**expected,path='components.3mf',format='3mf',occurrenceIds=[reopened['occurrenceIds'][0]],coordinates='assembly')
        from zipfile import ZipFile
        with ZipFile(workspace/'components.3mf') as archive:
            assert '3D/3dmodel.model' in archive.namelist()
        assert p.poll() is None
        print(f'MCP smoke passed ({len(names)} tools; text-only, exact Bezier/NURBS curve/surface evaluation and display, exact cylinder, mesh import/measurement, assembly placement/BOM, selected export, capability guide, associative drawing/DXF, trim/sew/thicken/Boolean filled solids, closed Bezier sketch, fillet/chamfer, exact interference, atomic/deferred transactions, incremental reuse and 3MF).')
    finally:
        p.terminate(); p.wait(timeout=10)



