"""One targeted MCP check for newly added guides, primitives and 3D curves."""
import json
import os
import pathlib
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

ROOT=pathlib.Path(__file__).resolve().parents[1]
EXE=pathlib.Path(os.environ.get('T3D_TEST_EXE',str(ROOT/'out/integration/T3D-Builder.exe')))
PORT=int(os.environ.get('T3D_TEST_PORT','38771'))
URL=f'http://127.0.0.1:{PORT}/mcp'

def rpc(method,params):
    request=urllib.request.Request(URL,json.dumps({'jsonrpc':'2.0','id':1,'method':method,'params':params}).encode(),
        {'Accept':'application/json, text/event-stream','Content-Type':'application/json','MCP-Protocol-Version':'2025-11-25'})
    with urllib.request.urlopen(request,timeout=10) as response:
        text=response.read().decode()
        if response.headers.get_content_type()=='text/event-stream':
            text=next(line[6:] for line in text.splitlines() if line.startswith('data: '))
        result=json.loads(text)
        assert 'error' not in result,result
        return result['result']

try:
    urllib.request.urlopen(URL,timeout=.2)
    raise RuntimeError('Targeted test port is already in use.')
except urllib.error.HTTPError:
    raise RuntimeError('Targeted test port is already in use.')
except urllib.error.URLError:
    pass

with tempfile.TemporaryDirectory() as directory:
    settings=pathlib.Path(directory)
    (settings/'settings.json').write_text(json.dumps({'Port':PORT,'Workspace':directory}))
    process=subprocess.Popen([str(EXE)],cwd=EXE.parent,env={**os.environ,'T3D_SETTINGS_DIRECTORY':directory})
    try:
        for attempt in range(100):
            try:
                rpc('initialize',{'protocolVersion':'2025-11-25','capabilities':{},'clientInfo':{'name':'new-features','version':'1'}})
                break
            except urllib.error.URLError:
                assert process.poll() is None
                time.sleep(.1)
        else: raise RuntimeError('MCP startup timed out.')
        tools={item['name']:item for item in rpc('tools/list',{})['tools']}
        assert {'create_cone','create_ellipsoid','create_spatial_curve','evaluate_spatial_curve','transform_spatial_curve'}<=tools.keys()
        def call(tool,**arguments):
            response=rpc('tools/call',{'name':tool,'arguments':arguments})
            assert not response.get('isError'),response
            assert all(item['type']=='text' for item in response['content'])
            return response['structuredContent']
        guide=call('get_modeling_guide')
        assert 'transactions' in guide and 'sqrt' in guide['parameters']
        assert {'apply_transaction','create_cone','create_ellipsoid','create_spatial_curve','export_3mf'}<=guide['examples'].keys()
        assert 'candidateIds' in guide['instructions']
        capabilities=call('get_modeling_capabilities')
        assert 'workflowSemantics' in capabilities
        assert 'create_cone' in next(item['tools'] for item in capabilities['workflows'] if item['category']=='model')
        assert 'create_spatial_curve' in next(item['tools'] for item in capabilities['workflows'] if item['category']=='surface')
        state=call('get_document_state');doc={'documentId':state['documentId']};revision=state['revision']
        def write(tool,**arguments):
            global revision
            result=call(tool,**doc,expectedRevision=revision,**arguments)
            revision=result['state']['revision']
            return result
        sphere=write('create_ellipsoid',name='Named sphere',spec={'radius':2})
        assert sphere['geometry']['volumeMm3']=={'piFactor':'32/3'}
        assert call('measure',**doc,bodyId='Named sphere')['result']['volumeMm3']=={'piFactor':'32/3'}
        cone=write('create_cone',spec={'bottomRadius':3,'topRadius':0,'height':4})
        assert cone['geometry']['volumeMm3']=={'piFactor':12}
        curve=write('create_spatial_curve',name='Path',spec={'controlPoints':[[0,0,0],[2,4,3],[4,0,6]]})
        assert curve['affectedId'] in curve['state']['curveIds']
        sample=call('evaluate_spatial_curve',**doc,curveId='Path',parameter='1/2')['result']
        assert sample['point']==[2,2,3] and sample['tangent']==[4,0,6]
        transformed=write('transform_spatial_curve',spec={'sourceId':'Path','matrix':[[0,-1,0],[1,0,0],[0,0,1]],'translation':[10,0,0]})
        assert call('evaluate_spatial_curve',**doc,curveId=transformed['affectedId'],parameter='1/2')['result']['point']==[8,2,3]
        write('set_parameters',values={'root':'sqrt(4/9)','height':'max(abs(-3),min(8,4))'})
        print('Targeted MCP check passed: usage guides, name references, expression functions, analytic primitives and exact spatial curves.')
    finally:
        process.terminate();process.wait(timeout=10)
