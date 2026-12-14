"""Versioned model worker. Only the WPF host can speak the private stdio protocol."""
import ast
import base64
import hashlib
import re
import json
import math
import os
import sys
import tempfile
from copy import deepcopy

# Give the private protocol an explicitly UTF-8 output channel.
wire = os.fdopen(os.dup(sys.stdout.fileno()), 'w', encoding='utf-8', buffering=1)

import geometry as g
import assembly
import assembly_query
import surface
import spatial_curve
import surface_fit
import native_topology
import ray_query
import model_script
import geometry_array
import surface_intersection
import planar_distance
import view_snapshot
import hidden_line
import point_query
import geometry_validation
import catalog
import drawing
import mesh_exchange as mx
from sketch import ModelError, number, parameters, solve, framespec, BASE, Q, json_exact, unsupported, add, sub, mul, dot, cross, world, uv, v
from presentation import display, stl, obj, mesh as display_mesh, angular_effective_deviation
import surface as exact_surface


def reject_constant(value): raise ValueError(f'Non-finite value {value} is not allowed.')

def empty(): return {'format':'t3bp','version':1,'units':'mm','fdmFriendly':True,'parameters':{},'features':[]}


def reject_precision_fields(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            name=''.join(c for c in key.lower() if c.isalnum())
            if name.startswith(('tolerance','fuzzy','volumetolerance','approximationtolerance','lineartolerance','angulartolerance')) or name in ('tol','tolmm','deviationmm','公差'):
                raise ModelError('UNSUPPORTED_FIELD',f'{key} is not a modeling or project field. STL export accepts deviationMm separately.')
            reject_precision_fields(value)
    elif isinstance(obj, list):
        for child in obj: reject_precision_fields(child)

REFERENCE_FIELDS={'basePlane','planeId','sketchId','targetId','toolId','bodyId','sourceId',
                  'surfaceId','shellId','otherBodyId','partId','parentId','meshId','firstId','secondId','curveId','firstSurfaceId','secondSurfaceId'}
REFERENCE_LIST_FIELDS={'bodyIds','surfaceIds','occurrenceIds','occluderIds'}


def reference_id(value,features):
    if not isinstance(value,str): return value
    if value in BASE or any(feature.get('id')==value for feature in features): return value
    matches=[feature['id'] for feature in features if feature.get('name')==value]
    if len(matches)>1:
        raise ModelError('AMBIGUOUS_REFERENCE','The feature name matches multiple IDs. Select a stable ID or rename the features.',name=value,candidateIds=matches)
    return matches[0] if matches else value


def resolve_references(value,features):
    if not isinstance(value,dict): return value
    resolved={}
    for key,item in value.items():
        if key in ('values','parameters','entities','constraints','mesh'):
            resolved[key]=item
        elif key in REFERENCE_FIELDS or (key=='plane' and isinstance(item,str)):
            resolved[key]=reference_id(item,features)
        elif key in REFERENCE_LIST_FIELDS and isinstance(item,list):
            resolved[key]=[reference_id(ident,features) for ident in item]
        elif isinstance(item,dict): resolved[key]=resolve_references(item,features)
        elif isinstance(item,list): resolved[key]=[resolve_references(child,features) for child in item]
        else: resolved[key]=item
    return resolved


def canonicalize_references(doc):
    for feature in doc['features']:
        feature['spec']=resolve_references(feature['spec'],doc['features'])


def exact_primitives(raw,params):
    """Restore exact native primitives stored as json_exact strings."""
    def walk(value):
        if isinstance(value,str): return number(value,params)
        if isinstance(value,list): return [walk(item) for item in value]
        if type(value) is int: return number(value,params)
        if isinstance(value,dict):
            return {key:(item if key=='type' else walk(item)) for key,item in value.items()}
        return value
    return [walk(primitive) for primitive in raw]


def build_key(item,params,keys):
    dependencies=set(); used_parameters=set()
    def inspect(value):
        if isinstance(value,dict):
            for child in value.values(): inspect(child)
        elif isinstance(value,list):
            for child in value: inspect(child)
        elif isinstance(value,str):
            if value in keys: dependencies.add(value)
            try:
                names={node.id for node in ast.walk(ast.parse(value,mode='eval')) if isinstance(node,ast.Name)}
                used_parameters.update(names & params.keys())
            except (SyntaxError,ValueError,RecursionError):
                pass
    inspect(item['spec'])
    data={'type':item['type'],'spec':item['spec'],'suppressed':item.get('suppressed',False),
          'dependencies':{key:keys[key] for key in sorted(dependencies)},
          'parameters':{key:params[key] for key in sorted(used_parameters)}}
    return hashlib.sha256(json.dumps(json_exact(data),sort_keys=True,separators=(',',':')).encode('utf8')).hexdigest()


def build(doc,previous=None):
    if not isinstance(doc,dict) or doc.get('format')!='t3bp' or type(doc.get('version')) is not int or doc['version']!=1 or doc.get('units')!='mm':
        raise ModelError('INVALID_PROJECT','Expected a version 1, millimetre .t3bp project.')
    reject_precision_fields({k:v for k,v in doc.items() if k!='parameters'})
    params=parameters(doc['parameters']); nodes={}; active={}; meshes={}; occurrences={}; clean=[]
    features=doc['features']
    old_cache=previous.get('cache',{}) if previous else {}
    cache={}; keys={}; rebuilt=[]; reused=[]
    if not isinstance(features,list) or len(features)>300: raise ModelError('MODEL_LIMIT','Projects support at most 300 features.')
    for item in features:
        fid=item.get('id'); kind=item['type']; s=item['spec']; name=item['name']
        if not isinstance(fid,str) or not fid or fid in nodes or fid in BASE or not isinstance(name,str) or not (1<=len(name)<=160):
            raise ModelError('INVALID_PROJECT','Invalid feature ID or name.')
        try:
            if 'densityKgPerM3' in item:
                density=number(item['densityKgPerM3'],params)
                if density<=0 or kind in ('occurrence','mesh','mesh_transform','sketch','plane','drawing','spatial_curve','spatial_curve_transform'):
                    raise ModelError('INVALID_MATERIAL','Assign a positive density to a native body only.')
            color=item.get('color')
            if color is not None and (not isinstance(color,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',color) or kind in ('plane','sketch','spatial_curve','spatial_curve_transform')):
                raise ModelError('INVALID_COLOR','Use #RRGGBB on a body, mesh or occurrence.')
            if not item.get('suppressed',False):
                if kind in ('cap_shell','fill_shell') and s.get('shellId') not in active:
                    raise ModelError('INVALID_REFERENCE','Select an active surface shell.')
                if kind in ('trim_surface','thicken','surface_extrude','reverse_surface','offset_surface','surface_boundary_curve') and s.get('surfaceId') not in active:
                    raise ModelError('INVALID_REFERENCE','Select an active source surface.')
                if kind=='sew_surfaces' and any(ident not in active for ident in s.get('surfaceIds',[])):
                    raise ModelError('INVALID_REFERENCE','Sewing needs active patches.')
                if kind=='bridge_surfaces' and any(s.get(field) not in active for field in ('firstSurfaceId','secondSurfaceId')):
                    raise ModelError('INVALID_REFERENCE','Bridge needs two active exact surface patches.')
                if kind=='transform_geometry' and s.get('sourceId') not in active and 'curve' not in nodes.get(s.get('sourceId'),{}):
                    raise ModelError('INVALID_REFERENCE','Select active geometry or a spatial curve.')
                if kind=='project_curve' and s.get('surfaceId') is not None and s.get('surfaceId') not in active:
                    raise ModelError('INVALID_REFERENCE','Select an active exact surface patch.')
                if kind in ('linear_pattern','mirror') and s.get('bodyId') not in active and 'curve' not in nodes.get(s.get('bodyId'),{}):
                    raise ModelError('INVALID_REFERENCE','Feature requires an active source body.')
                if kind=='mirror':
                    replace_source=s.get('replaceSource',False)
                    if type(replace_source) is not bool:
                        raise ModelError('INVALID_ARGUMENT','replaceSource must be boolean.',path='spec.replaceSource')
                    if replace_source and s.get('bodyId') not in active:
                        raise ModelError('INVALID_REFERENCE','replaceSource requires an active native geometry body; curves cannot be consumed.')
            key=build_key(item,params,keys)
            prior=old_cache.get(fid)
            cached=prior is not None and prior['key']==key
            node=prior['node'] if cached else {}
            if item.get('suppressed',False): pass
            elif cached:
                if kind in ('boolean','fillet','chamfer','linear_pattern','split_body','shell_body') or (kind=='mirror' and s.get('replaceSource',False)):
                    refs=[s['targetId'],s['toolId']] if kind=='boolean' else [s['bodyId']]
                    if any(ref not in active for ref in refs):
                        raise ModelError('INVALID_REFERENCE','Feature requires active, unconsumed bodies.')
                    for ref in set(refs): del active[ref]
                if 'shape' in node: active[fid]=node['shape']
                if 'mesh' in node: meshes[fid]=node['mesh']
                if 'occurrence' in node: occurrences[fid]=node['occurrence']
            elif kind=='plane':
                if 'basePlane' in s:
                    f=lookup_plane(s['basePlane'],nodes); offset=number(s.get('offset',0),params)
                    node['frame']={**f,'origin':add(f['origin'],mul(f['normal'],offset))}
                else: node['frame']=framespec(s,params)
            elif kind=='sketch':
                node['frame']=lookup_plane(s['planeId'],nodes); node['solved']=solve(s,params)
            elif kind=='spatial_curve':
                node['curve']=spatial_curve.make(s,params)
            elif kind=='spatial_curve_transform':
                source=nodes.get(s['sourceId'],{}).get('curve')
                if source is None: raise ModelError('INVALID_REFERENCE','Select an active spatial curve.')
                node['curve']=spatial_curve.transform(source,s,params)
            elif kind=='mirror' and 'curve' in nodes.get(s.get('bodyId'),{}):
                frame=lookup_plane(s['planeId'],nodes); axis=frame['normal']
                matrix=[[Q(int(i==j))-2*axis[i]*axis[j] for j in range(3)] for i in range(3)]
                translation=mul(axis,2*dot(frame['origin'],axis))
                node['curve']=spatial_curve.transform(nodes[s['bodyId']]['curve'],json_exact({'matrix':matrix,'translation':translation}),params)
            elif kind=='transform_geometry' and 'curve' in nodes.get(s.get('sourceId'),{}):
                matrix,_,translation,_=g.affine._transform(g.affine.resolve_spec(s,nodes,params),params)
                node['curve']=spatial_curve.transform(nodes[s['sourceId']]['curve'],json_exact({'matrix':matrix,'translation':translation}),params)
            elif kind=='project_curve':
                source=nodes.get(s.get('sourceId'),{}).get('curve')
                if source is None: raise ModelError('INVALID_REFERENCE','Select an existing 3D curve.')
                if 'faceId' in s or 'faceKey' in s:
                    body=s.get('bodyId')
                    if body not in active: raise ModelError('INVALID_REFERENCE','Select an active native solid for face projection.',path='bodyId')
                    topology=native_topology.describe(active[body],body)
                    requested=s.get('faceId',s.get('faceKey'))
                    face=next((entry for entry in topology['faces'] if entry['id']==requested or entry.get('key')==requested),None)
                    if face is None:
                        raise ModelError('INVALID_REFERENCE','Select a face id or key from list_topology/query_topology.',path='faceId')
                    surface_data=face['geometry']
                    if surface_data.get('type')!='plane':
                        unsupported('Curve projection onto a solid face currently supports planar faces only.')
                    polygon=surface_data['boundary']; normal=surface_data['normal']; origin=polygon[0]
                    from prism import location
                    turns=[dot(cross(sub(polygon[index],polygon[index-1]),sub(polygon[(index+1)%len(polygon)],polygon[index])),normal)
                           for index in range(len(polygon))]
                    nonzero=[value for value in turns if value]
                    if len(nonzero)>=2 and any(value*nonzero[0]<0 for value in nonzero):
                        unsupported('Curve projection onto a concave planar face requires exact face-curve intersection splitting.')
                    squared=dot(normal,normal)
                    matrix=[[Q(int(i==j))-normal[i]*normal[j]/squared for j in range(3)] for i in range(3)]
                    translation=mul(normal,dot(normal,origin)/squared)
                    result=spatial_curve.transform(source,json_exact({'matrix':matrix,'translation':translation}),params)
                    # In-plane linear coordinates for exact containment in the convex face polygon.
                    reference=(Q(1),Q(0),Q(0)) if normal[0]==0 else ((Q(0),Q(1),Q(0)) if normal[1]==0 else (Q(0),Q(0),Q(1)))
                    x_axis=cross(normal,reference); y_axis=cross(normal,x_axis)
                    x_squared=dot(x_axis,x_axis); y_squared=dot(y_axis,y_axis)
                    def flat(point):
                        delta=sub(point,origin)
                        return (dot(delta,x_axis)/x_squared, dot(delta,y_axis)/y_squared)
                    face_loop=[flat(point) for point in polygon]
                    if any(location(face_loop,flat(point))=='outside' for point in result['controlPoints']):
                        raise ModelError('CURVE_OUTSIDE_TRIM','Projected curve control hull is not wholly inside the selected convex planar face.',
                                         path='faceId',targetBodyId=body,targetFaceId=face['id'],
                                         suggestion='Choose a larger convex face or split the curve at exact boundary intersections.')
                    node['curve']=result
                    node['projection']={'targetBodyId':body,'targetFaceId':face['id'],'targetFaceKey':face.get('key'),
                                        'trimStatus':'exact_control_hull_inside_convex_face','normalSemantics':'orthogonal_to_face_plane'}
                elif 'surfaceId' in s:
                    node['curve']=g.surface_ops.project_curve_to_patch(source,active[s['surfaceId']],params)
                    node['projection']={'targetSurfaceId':s['surfaceId'],'trimStatus':'exact_control_hull_inside_convex_trim',
                                        'normalSemantics':'orthogonal_to_supporting_plane'}
                else:
                    reference=s['plane']
                    frame=lookup_plane(reference,nodes) if isinstance(reference,str) else framespec(reference,params)
                    normal=frame['normal']; origin=frame['origin']
                    squared=dot(normal,normal)
                    matrix=[[Q(int(i==j))-normal[i]*normal[j]/squared for j in range(3)] for i in range(3)]
                    translation=mul(normal,dot(normal,origin)/squared)
                    node['curve']=spatial_curve.transform(source,json_exact({'matrix':matrix,'translation':translation}),params)
            elif kind=='surface_boundary_curve':
                node['curve']=g.surface_ops.boundary_curve(active[s['surfaceId']],s,params)
            elif kind=='fit_surface':
                fit_spec=s
                if 'meshId' in s:
                    if 'samples' in s: raise ModelError('INVALID_FIT','Supply samples or meshId with vertexUV, not both.')
                    mesh=meshes.get(s['meshId'])
                    if mesh is None: raise ModelError('INVALID_REFERENCE','Select an active imported mesh.')
                    mapping=s.get('vertexUV')
                    if not isinstance(mapping,list) or not 1<=len(mapping)<=512:
                        raise ModelError('INVALID_FIT','vertexUV must contain 1..512 {vertexIndex,u,v,weight?} entries.')
                    samples=[]
                    for entry in mapping:
                        if not isinstance(entry,dict) or not {'vertexIndex','u','v'}<=entry.keys():
                            raise ModelError('INVALID_FIT','Each vertexUV entry needs vertexIndex, u and v.')
                        index=entry['vertexIndex']
                        if type(index) is not int or not 0<=index<len(mesh['vertices']): raise ModelError('INVALID_REFERENCE','Mesh vertex index is outside its vertex array.')
                        samples.append({'u':entry['u'],'v':entry['v'],'point':list(mesh['vertices'][index]),'weight':entry.get('weight',1)})
                    fit_spec={**s,'samples':samples}
                fitted=surface_fit.fit(fit_spec,params)
                node['shape']={'primitives':[{'type':'exact_surface','surface':fitted['surface']}]}
                node['fit']=fitted['fit']; active[fid]=node['shape']
            elif kind=='ellipsoid':
                node['shape']=g.feature(kind,s,nodes,params); active[fid]=node['shape']
            elif kind=='bezier_surface':
                node['shape']=g.feature(kind,s,nodes,params); active[fid]=node['shape']
            elif kind=='drawing':
                node['drawing']=drawing_view(s,{'nodes':nodes,'active':active})
            elif kind=='imported_solid':
                node['shape']={'primitives':exact_primitives(s.get('primitives'),params)}
                if not node['shape']['primitives']: raise ModelError('INVALID_PROJECT','An imported exact solid has no primitives.')
                active[fid]=node['shape']
            elif kind in ('mesh','mesh_transform'):
                if kind=='mesh': node['mesh']=mx.build(s)
                else:
                    source=meshes.get(s['sourceId'])
                    if source is None: raise ModelError('INVALID_REFERENCE','Source must be an active imported or derived mesh.')
                    node['mesh']=mx.transform(source,s,params)
                meshes[fid]=node['mesh']
            elif kind=='occurrence':
                node['occurrence']=occurrences[fid]=assembly.instance(s,nodes,active,meshes,occurrences,params)
            else:
                if kind in ('boolean','fillet','chamfer','linear_pattern','split_body','shell_body') or (kind=='mirror' and s.get('replaceSource',False)):
                    refs=[s['targetId'],s['toolId']] if kind=='boolean' else [s['bodyId']]
                    if any(r not in active for r in refs): raise ModelError('INVALID_REFERENCE','Feature requires active, unconsumed bodies.')
                    for r in set(refs): del active[r]
                node['shape']=g.feature(kind,s,nodes,params); active[fid]=node['shape']
            nodes[fid]=node
            cache[fid]={'key':key,'node':node}; keys[fid]=key
            (reused if cached else rebuilt).append(fid)
            clean.append({k:v for k,v in item.items() if k!='spec'} | ({'geometryKind':'surface' if node['shape']['primitives'][0]['type']=='exact_surface' else 'shell' if node['shape']['primitives'][0]['type']=='surface_shell' else 'solid'} if 'shape' in node else {'geometryKind':'curve'} if 'curve' in node else {}) | ({'degreesOfFreedom':node['solved']['degreesOfFreedom'],'unboundInputCount':node['solved']['unboundInputCount']} if 'solved' in node else {}))
        except ModelError as e:
            e.details['featureId']=fid; raise
        except (KeyError,ValueError,TypeError,AttributeError,IndexError) as e:
            raise ModelError('INVALID_FEATURE',f'{kind}: {e}',featureId=fid) from e
        except Exception as e:
            raise ModelError('KERNEL_FAILURE',str(e) or f'{kind} failed.',featureId=fid) from e
    for node in nodes.values():
        if 'drawing' in node and node['drawing']['bodyId'] not in active:
            raise ModelError('INVALID_REFERENCE','A drawing references a consumed body; select its resulting feature.')
    if any(o['partId'] is not None and o['partId'] not in (active | meshes) for o in occurrences.values()):
        raise ModelError('INVALID_REFERENCE','A downstream feature consumed a body referenced by an occurrence.')
    return {'cache':cache,'buildStats':{'rebuiltFeatureIds':rebuilt,'reusedFeatureIds':reused},'nodes':nodes,'active':active,'meshes':meshes,'occurrences':occurrences,'parameters':params,'features':clean,'densities':{f['id']:number(f['densityKgPerM3'],params) for f in features if 'densityKgPerM3' in f},'colors':{f['id']:f['color'].upper() for f in features if f.get('color') is not None}}


def geometry_info(shape):
    if not shape: return None
    kinds={p['type'] for p in shape['primitives']}
    kind='surface' if kinds=={'exact_surface'} else 'shell' if kinds=={'surface_shell'} else 'solid'
    result={'geometryKind':kind,'closed':kind=='solid','representation':sorted(kinds)}
    if kind=='solid':
        try:
            result.update(g.measure(shape))
        except ModelError as error:
            if error.code!='UNSUPPORTED_EXACT_OPERATION': raise
            result.update({'volumeStatus':'unsupported',
                           'measurementStatus':{'code':error.code,'message':str(error)},
                           'disclosure':'closed solid whose exact closed-form mass properties are not available'})
            if len(shape['primitives'])==1 and shape['primitives'][0]['type']=='csg':
                import csg
                result['enclosureBounds']=csg.enclosure_bounds(shape['primitives'][0])
                result['disclosure']='closed solid from an exact CSG tree; closed-form mass properties are not available'
    elif kind=='shell': result.update(g.surface_ops.measure_shell(shape))
    elif kind=='surface' and 'continuity' in shape['primitives'][0]:
        result['continuity']=shape['primitives'][0]['continuity']
    return result


def lookup_plane(pid,nodes):
    f=BASE.get(pid) or nodes.get(pid,{}).get('frame')
    if f is None or (pid not in BASE and "solved" in nodes.get(pid,{})): raise ModelError('INVALID_REFERENCE',f'Unknown plane {pid}.')
    return f


def selected(args,built):
    bodies=built['active']; ids=args.get('bodyIds')
    if ids is None: return bodies
    if not isinstance(ids,list) or len(set(ids))!=len(ids) or any(k not in bodies for k in ids): raise ModelError('INVALID_REFERENCE','bodyIds must select unique active geometry IDs.')
    return {k:bodies[k] for k in ids}


def plane_query(a,built):
    plane=a['plane']; nodes=built['nodes']; f=lookup_plane(plane,nodes) if isinstance(plane,str) else framespec(plane,{})
    modes=a.get('modes',['sketch','section','projection'])
    if not isinstance(modes,list) or not modes or any(m not in ('sketch','section','projection') for m in modes): raise ModelError('INVALID_QUERY','Choose sketch, section and/or projection.')
    bodies=selected(a,built); result={'frame':f}
    if 'sketch' in modes:
        out=[]
        for pid,n in nodes.items():
            if 'solved' not in n: continue
            p=n['frame']
            if any(cross(f['normal'],p['normal'])) or dot(sub(p['origin'],f['origin']),f['normal'])!=0: continue
            orientation=dot(f['normal'],p['normal']); es=[]
            for e in n['solved']['entities']:
                value={**e,**{k:uv(f,world(p,e[k])) for k in ('center','start','end','at') if k in e}}
                if e['type']=='arc':
                    # A basis retains the exact angle defining the arc without computing an inverse trig value.
                    value['xAxis']=tuple(dot(p['xAxis'],f[k]) for k in ('xAxis','yAxis'))
                    value['yAxis']=tuple(dot(p['yAxis'],f[k]) for k in ('xAxis','yAxis'))
                if e['type'] in ('bezier','nurbs'): value['controlPoints']=[uv(f,world(p,q)) for q in e['controlPoints']]
                es.append(value)
            out.append({'sketchId':pid,'entities':es})
        result['sketches']=out
    errors={}
    if 'section' in modes:
        result['sections']=[]
        for k,s in bodies.items():
            try: result['sections'].append({'bodyId':k,**g.section_body(s,f)})
            except ModelError as e: errors.setdefault('section',[]).append({'bodyId':k,'code':e.code,'message':str(e)})
    if 'projection' in modes:
        result['projection']=[]
        if len(bodies)>1: errors['projection']=[{'code':'UNSUPPORTED_EXACT_OPERATION','message':'Choose one body for exact visible/hidden projection.'}]
        else:
            for k,s in bodies.items():
                try: result['projection'].extend(dict(c,bodyId=k) for c in g.projection(s,f))
                except ModelError as e: errors.setdefault('projection',[]).append({'bodyId':k,'code':e.code,'message':str(e)})
    if errors: result['unsupported']=errors
    return result


def drawing_view(spec,built):
    fid=spec['bodyId']; shape=built['active'].get(fid)
    if shape is None: raise ModelError('INVALID_REFERENCE','Drawing view requires an active native body.')
    reference=spec['plane']; mode=spec.get('mode','projection')
    f=lookup_plane(reference,built['nodes']) if isinstance(reference,str) else framespec(reference,{})
    if mode=='projection':
        entries=[{'layer':'HIDDEN' if c['visibility']=='hidden' else 'VISIBLE','curve':c} for c in g.projection(shape,f)]
    elif mode=='section':
        cut=g.section_body(shape,f)
        entries=[{'layer':'SECTION','curve':c} for c in cut['curves']]+[{'layer':'COPLANAR','curve':c} for c in cut['coplanar']]+[{'layer':'CONTACT','curve':{'type':'point','at':p}} for p in cut['points']]
    else: raise ModelError('INVALID_ARGUMENT','Drawing mode must be projection or section.')
    return {'bodyId':fid,'mode':mode,'frame':f,'entities':entries}


def topology(a,built):
    fid=a['bodyId']; shape=built['nodes'].get(fid,{}).get('shape')
    if shape is None: raise ModelError('INVALID_REFERENCE',f'{fid} provides no solid.')
    es=native_topology.describe(shape,fid)['edges']; offset=a.get('offset',0); limit=a.get('limit',100)
    if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=200: raise ModelError('INVALID_QUERY','Use offset >= 0 and limit between 1 and 200.')
    return {'bodyId':fid,'edgeCount':len(es),'edges':es[offset:offset+limit]}


def material_measure(result,built,id):
    density=built['densities'].get(id)
    if density is None or 'volumeMm3' not in result: return result
    volume=result['volumeMm3']; scale=density/10**9
    mass=g.affine._scaled(volume,scale)
    tensors={}
    for source,key in (('inertiaTensor','massInertiaTensorKgMm2'),('centralInertiaTensor','centralMassInertiaTensorKgMm2')):
        if source in result: tensors[key]=[[g.affine._scaled(value,scale) for value in row] for row in result[source]]
    return {**result,'densityKgPerM3':density,'massKg':mass,**tensors}


def distance_shape(ident,built):
    node=built['nodes'].get(ident,{})
    if 'occurrence' in node:
        occurrence=node['occurrence']; part_id=occurrence['partId']; frame=occurrence['worldPlacement']
        if part_id in built['meshes']:
            mesh=built['meshes'][part_id]
            return {'sourceKind':'mesh',
                    'vertices':[assembly.point(frame,point) for point in mesh['vertices']],
                    'faces':mesh['faces']}
        part=built['active'].get(part_id)
        if part is None: raise ModelError('INVALID_REFERENCE','Select an occurrence of native solid geometry.')
        if any(primitive['type']=='csg' for primitive in part['primitives']):
            unsupported('Exact distance for a general CSG solid occurrence is not available; query points or split the Boolean.')
        matrix=[[frame[key][axis] for key in ('xAxis','yAxis','normal')] for axis in range(3)]
        transform={'matrix':matrix,'translation':frame['origin']}
        if part.get('primitives') and all(p.get('type')=='exact_surface' for p in part['primitives']):
            return g.affine.transform_surface(part,transform,{})
        if part.get('primitives') and all(p.get('type')=='surface_shell' for p in part['primitives']):
            return {'primitives':[{'type':'surface_shell',
                    'faces':[[assembly.point(frame,point) for point in face] for face in primitive['faces']],
                    'openEdges':[[assembly.point(frame,point) for point in edge] for edge in primitive['openEdges']],
                    'closed':primitive['closed']} for primitive in part['primitives']]}
        return g.affine.make(part,transform,{})
    mesh=built['meshes'].get(ident)
    if mesh is not None:
        return {'sourceKind':'mesh','vertices':mesh['vertices'],'faces':mesh['faces']}
    shape=node.get('shape')
    if shape is None: raise ModelError('INVALID_REFERENCE','Select native solid, surface or mesh geometry.',bodyId=ident)
    return shape


def measure(a,built):
    ident=a['bodyId']; n=built['nodes'].get(ident,{})
    if 'curve' in n and 'otherBodyId' not in a:
        return with_units(a,{'sourceKind':'curve','geometryKind':'curve',
                             'closed':n['curve']['start']==n['curve']['end'],
                             'bounds':spatial_curve.bounds(n['curve']),
                             **spatial_curve.measure_length(n['curve'])})
    if 'otherBodyId' in a:
        first=distance_shape(ident,built); second=distance_shape(a['otherBodyId'],built)
        first_mesh=first.get('sourceKind')=='mesh'; second_mesh=second.get('sourceKind')=='mesh'
        first_surface=bool(first.get('primitives')) and all(part.get('type')=='exact_surface' for part in first['primitives'])
        second_surface=bool(second.get('primitives')) and all(part.get('type')=='exact_surface' for part in second['primitives'])
        first_planar_skin=bool(first.get('primitives')) and all(part.get('type') in ('exact_surface','surface_shell') for part in first['primitives'])
        second_planar_skin=bool(second.get('primitives')) and all(part.get('type') in ('exact_surface','surface_shell') for part in second['primitives'])
        if first_mesh or second_mesh:
            import mesh_distance
            if first_mesh and second_mesh:
                return mesh_distance.distance(first,second)
            if first_mesh and second_planar_skin:
                return mesh_distance.distance_to_planar_surface(first,second)
            if second_mesh and first_planar_skin:
                result=mesh_distance.distance_to_planar_surface(second,first)
            elif first_mesh:
                return mesh_distance.distance_to_planar_solid(first,second)
            else:
                result=mesh_distance.distance_to_planar_solid(second,first)
            if second_mesh:
                result['closestPoints']={'first':result['closestPoints']['second'],
                                         'second':result['closestPoints']['first']}
            return result
        first_shell=bool(first.get('primitives')) and any(part.get('type')=='surface_shell' for part in first['primitives'])
        second_shell=bool(second.get('primitives')) and any(part.get('type')=='surface_shell' for part in second['primitives'])
        if first_shell or second_shell:
            import mesh_distance
            if first_planar_skin and second_planar_skin:
                return mesh_distance.distance(mesh_distance.triangulate_planar_surface(first),
                                              mesh_distance.triangulate_planar_surface(second))
            if first_shell:
                return mesh_distance.distance_to_planar_solid(
                    mesh_distance.triangulate_planar_surface(first),second)
            result=mesh_distance.distance_to_planar_solid(
                mesh_distance.triangulate_planar_surface(second),first)
            result['closestPoints']={'first':result['closestPoints']['second'],
                                     'second':result['closestPoints']['first']}
            return result
        if first_surface and second_surface: return surface_intersection.distance(first,second)
        if first_surface: return surface_intersection.distance_to_planar_solid(first,second)
        if second_surface:
            result=surface_intersection.distance_to_planar_solid(second,first)
            if 'closestPoints' in result:
                result['closestPoints']={'first':result['closestPoints']['solid'],'second':result['closestPoints']['surface']}
            return result
        return planar_distance.distance(first,second)
    if 'mesh' in n:
        if 'otherBodyId' in a: unsupported('Use measure_points for distances between selected mesh vertices.')
        return mx.measure(n['mesh'])
    if 'occurrence' in n:
        if 'otherBodyId' in a: unsupported('Occurrence-to-body distance is not implemented.')
        o=n['occurrence']; pid=o['partId']; f=o['worldPlacement']
        if pid in built['meshes']:
            m=built['meshes'][pid]; return mx.measure(m,[assembly.point(f,p) for p in m['vertices']])
        if pid not in built['active']: raise ModelError('INVALID_REFERENCE','Select a component, not an assembly group.')
        part=built['active'][pid]
        matrix=[[f[key][axis] for key in ('xAxis','yAxis','normal')] for axis in range(3)]
        if part.get('primitives') and all(p.get('type')=='surface_shell' for p in part['primitives']):
            placed={'primitives':[{'type':'surface_shell',
                    'faces':[[assembly.point(f,point) for point in face] for face in shell['faces']],
                    'openEdges':[[assembly.point(f,point) for point in edge] for edge in shell['openEdges']],
                    'closed':shell['closed']} for shell in part['primitives']]}
            return {**g.surface_ops.measure_shell(placed),'coordinateSystem':'assembly','sourceBodyId':pid}
        placed=g.affine.make(part,{'matrix':matrix,'translation':f['origin']},{})
        measures=g.measure(placed)
        return material_measure(dict(measures,sourceKind='native',coordinateSystem='assembly'),built,pid)
    shape=n.get('shape')
    if shape is None: raise ModelError('INVALID_REFERENCE','Body does not exist.')
    if 'otherBodyId' in a: unsupported('Exact body-to-body minimum distance is not yet implemented.')
    if all(part['type']=='surface_shell' for part in shape['primitives']):
        return g.surface_ops.measure_shell(shape)
    if shape['primitives'][0]['type']=='csg':
        import csg
        try:
            measured=g.measure(shape)
        except ModelError as error:
            if error.code!='UNSUPPORTED_EXACT_OPERATION': raise
            return {'sourceKind':'native','geometryKind':'solid','representation':'csg',
                    'volumeStatus':'unsupported','measurementStatus':{'code':error.code,'message':str(error)},
                    'disclosure':'closed solid from an exact CSG tree; exact closed-form mass properties are not available',
                    'enclosureBounds':csg.enclosure_bounds(shape['primitives'][0])}
        return material_measure(dict(measured,sourceKind='native'),built,ident)
    if shape['primitives'][0]['type']=='exact_surface':
        surf=shape['primitives'][0]['surface']
        try: return g.surface_ops.measure_planar(shape)
        except ModelError as error:
            if error.code!='UNSUPPORTED_EXACT_OPERATION': raise
        return {'sourceKind':'exact_surface','boundsKind':'control_hull_only','controlBounds':exact_surface.surface_bounds(surf),
                'trueBoundsStatus':'unsupported','areaStatus':'unsupported','uDegree':surf['uDegree'],'vDegree':surf['vDegree'],'controlNet':surf['controlNet']}
    try:
        measured=g.measure(shape)
    except ModelError as error:
        if error.code!='UNSUPPORTED_EXACT_OPERATION': raise
        return {'sourceKind':'native','geometryKind':'solid',
                'representation':sorted({primitive['type'] for primitive in shape['primitives']}),
                'volumeStatus':'unsupported','measurementStatus':{'code':error.code,'message':str(error)},
                'disclosure':'closed solid whose exact closed-form mass properties are not available'}
    return material_measure(dict(measured,sourceKind='native'),built,ident)

def with_units(a,result):
    """Attach an exact converted measurement copy when units are requested."""
    spec=a.get('units') if isinstance(a,dict) else None
    if spec is None: return result
    import units
    return units.convert_measure(result,spec)


def model_consistency(data,built,minWallMm=None):
    return geometry_validation.model_consistency(data,built,minWallMm)


# Keep this whitelist explicit: historical reads must never reach file or edit
# branches, including aliases that may be added to the public dispatcher later.
_SNAPSHOT_READ_OPERATIONS=frozenset({
    'view','query_plane','query_space','list_topology','query_topology',
    'measure','get_feature','solve_sketch','classify_point','extract_edges',
    'snapshot','intersect_surfaces','get_drawing','get_bom','list_assembly',
    'catalog_interfaces','measure_points','list_mesh_vertices','display_mesh',
    'evaluate_surface','evaluate_curve','evaluate_spatial_curve','query_ray',
    'validate_geometry','inspect_geometry','check_interference','model_consistency',
    'catalog_parts_list','catalog_parts_describe','catalog_threads_list','catalog_thread_spec','catalog_thread_profile',
    'check_floating_cantilever',
})


class Session:
    def __init__(self,data=None,prepare_scene=True):
        self.data=empty() if data is None else deepcopy(data)
        if 'fdmFriendly' not in self.data: self.data['fdmFriendly']=True
        self.built=build(self.data); self.undo=[]; self.redo=[]
        self.pending=None; self.scene=display(self.built) if prepare_scene else None
        self.geometry_cache={}; self.mesh_cache={}; self._snapshot_readers={}

    def merge_write(self,a):
        """Rebase a canonical feature/parameter delta, then commit once."""
        import concurrent_merge

        if self.pending is not None:
            raise ModelError('REBUILD_REQUIRED','Commit or discard the pending draft before merging another write.')
        if not isinstance(a,dict) or set(a)!={'baseData','operation','args'} or not isinstance(a['args'],dict):
            raise ModelError('INVALID_ARGUMENT','merge_write requires baseData, operation and args.')
        operation=a['operation']; arguments=deepcopy(a['args'])
        allowed={'add','edit_feature','edit_sketch','delete_feature','suppress_feature',
                 'set_color','set_material','set_parameters'}
        if operation=='batch':
            edits=arguments.get('operations')
            if not isinstance(edits,list) or not 1<=len(edits)<=300:
                raise ModelError('INVALID_ARGUMENT','operations must contain 1..300 edits.',path='operations')
            defer=arguments.get('deferRebuild',False)
            if type(defer) is not bool:
                raise ModelError('INVALID_ARGUMENT','deferRebuild must be boolean.',path='deferRebuild')
        else:
            edits=[{'operation':operation,'args':arguments}]
            defer=False
        base=deepcopy(a['baseData'])
        if (not isinstance(base,dict) or base.get('format')!='t3bp' or type(base.get('version')) is not int or base['version']!=1
                or base.get('units')!='mm' or not isinstance(base.get('features'),list)
                or not isinstance(base.get('parameters'),dict)):
            raise ModelError('INVALID_PROJECT','The merge base must be a native committed document.')
        desired=deepcopy(base); affected_ids=[]
        for index,entry in enumerate(edits):
            if not isinstance(entry,dict) or entry.get('operation') not in allowed or not isinstance(entry.get('args'),dict):
                raise ModelError('WRITE_CONFLICT','This operation needs the current document revision.',
                                 path=f'operations[{index}]',suggestion='Read get_document_state and resubmit this operation at the current revision.')
            reject_precision_fields(entry['args'])
            try:
                ident=self.edit(desired,entry['operation'],entry['args'])
                if ident is not None: affected_ids.append(ident)
            except ModelError as error:
                error.details['operationIndex']=index
                raise
        canonicalize_references(desired)
        identifiers=set()
        for feature in desired['features']:
            ident=feature.get('id')
            if not isinstance(ident,str) or not ident or ident in identifiers or ident in BASE:
                raise ModelError('INVALID_PROJECT','Invalid feature ID or name.')
            identifiers.add(ident)
        merged=concurrent_merge.merge(base,self.data,desired)
        if defer and merged!=self.data:
            self.pending={'data':merged,'affectedIds':affected_ids,'operationCount':len(edits)}
            return self.result(None,affected_ids,False,draft_changed=True)
        affected=affected_ids[-1] if affected_ids else None
        return self.commit(merged,affected,affected_ids,'merge_write')

    def apply(self,op,a):
        if op=='merge_write': return self.merge_write(a)
        if op=='query_snapshot':
            if not isinstance(a,dict) or set(a)!={'data','operation','args'}:
                raise ModelError('INVALID_ARGUMENT','query_snapshot requires data, operation and args.')
            read_op=a['operation']
            if not isinstance(read_op,str) or read_op not in _SNAPSHOT_READ_OPERATIONS:
                raise ModelError('INVALID_OPERATION','Snapshot queries support whitelisted read operations only.',operation=read_op)
            if not isinstance(a['data'],dict):
                raise ModelError('INVALID_PROJECT','Snapshot data must be a native committed document.')
            if not isinstance(a['args'],dict):
                raise ModelError('INVALID_ARGUMENT','Snapshot read args must be an object.')
            try:
                canonical=json.dumps(json_exact(a['data']),sort_keys=True,ensure_ascii=False,
                                     allow_nan=False,separators=(',',':')).encode('utf-8')
                fingerprint=hashlib.sha256(canonical).hexdigest()
            except (TypeError,ValueError,UnicodeError,RecursionError) as error:
                raise ModelError('INVALID_PROJECT','Snapshot data must be a finite native JSON document.',reason=str(error)) from error
            reader=self._snapshot_readers.get(fingerprint)
            if reader is None:
                try:
                    reader=Session(data=a['data'],prepare_scene=False)
                except (KeyError,TypeError,ValueError,AttributeError,IndexError) as error:
                    raise ModelError('INVALID_PROJECT','Invalid snapshot document.',reason=str(error)) from error
                # Each process dispatches reads serially. Cached readers own all
                # model and presentation caches and never share the live state.
                if len(self._snapshot_readers)>=4:
                    self._snapshot_readers.pop(next(iter(self._snapshot_readers)))
                self._snapshot_readers[fingerprint]=reader
            return reader.apply(read_op,deepcopy(a['args']))
        if op=='restore':
            data=a['data']; built=build(data); scene=display(built)
            self.data,self.built,self.scene=data,built,scene
            self.undo=a['undo']; self.redo=a['redo']; self.pending=a.get('pending'); self.geometry_cache={}; self.mesh_cache={}
            return {}
        if op not in ('batch','restore','new','open'):
            a=resolve_references(a,self.data['features'])
            if op not in ('add','import') and 'id' in a:
                a['id']=reference_id(a['id'],self.data['features'])
        if self.pending is not None and op not in ('rebuild','discard_pending','new','open','get_transaction','view'):
            raise ModelError('REBUILD_REQUIRED','A transaction is staged. Call rebuild to validate and commit it, or discard_pending_transaction to cancel it.',pendingOperationCount=self.pending['operationCount'])
        if op=='set_fdm_friendly':
            reject_precision_fields(a)
            if type(a.get('value')) is not bool:
                raise ModelError('INVALID_ARGUMENT','value must be a boolean.',path='value',expected='boolean')
            candidate=deepcopy(self.data); candidate['fdmFriendly']=a['value']
            return self.commit(candidate,None,[],op)
        if op=='array':
            reject_precision_fields(a)
            edits=geometry_array.expand(a.get('spec'),self.built,self.data['features'])
            return self.apply('batch',{'operations':edits,'deferRebuild':a.get('deferRebuild',False)})
        if op=='catalog_part_insert':
            reject_precision_fields(a)
            import catalog_parts
            if not isinstance(a.get('sku'),str) or not a['sku']:
                raise ModelError('INVALID_REFERENCE','Select a catalog SKU.',path='sku')
            part=catalog_parts.build(a['sku'],a.get('idPrefix') or a['sku'],a.get('options'))
            if part.get('unsupported'):
                error=part['unsupported']
                raise ModelError(error.get('code','UNSUPPORTED_EXACT_OPERATION'),error.get('message','This catalog entry is reference-only.'),
                                 sku=part.get('sku'),suggestion=error.get('suggestion'),mode=part.get('mode'))
            edits=part.get('operations') or []
            if not edits:
                raise ModelError('NO_SOLID','The catalog part produced no native features.',sku=part.get('sku'))
            defer=a.get('deferRebuild',False)
            if type(defer) is not bool:
                raise ModelError('INVALID_ARGUMENT','deferRebuild must be boolean.',path='deferRebuild')
            result=self.apply('batch',{'operations':edits,'deferRebuild':defer})
            metadata={key:part[key] for key in ('sku','name','mode','geometryFidelity','idPrefix','summary','warnings','sources','revision','retrieved','exactness') if key in part}
            return {**result,'catalogPart':metadata}
        if op=='script':
            reject_precision_fields(a)
            edits=model_script.expand(a.get('statements'),self.data['parameters'])
            if not edits: return self.result(None,[],False)
            return self.apply('batch',{'operations':edits,'deferRebuild':a.get('deferRebuild',False)})
        if op=='classify_point':
            reject_precision_fields(a)
            return point_query.query(a,self.built)
        if op=='extract_edges':
            reject_precision_fields(a)
            return hidden_line.query(a,self.built)
        if op=='snapshot':
            reject_precision_fields(a)
            if self.scene is None: self.scene=display(self.built)
            try:
                return view_snapshot.render(self.scene,a.get('view',{}))
            except ValueError as error:
                raise ModelError('INVALID_SNAPSHOT',str(error),path='view',suggestion='Use a valid camera and reduce resolution or visible geometry if the display budget is exceeded.') from error
        if op=='intersect_surfaces':
            reject_precision_fields(a)
            return surface_intersection.query(a,self.built)
        if op=='get_transaction':
            return {'rebuildPending':self.pending is not None,
                    'pendingOperationCount':self.pending['operationCount'] if self.pending else 0,
                    'affectedIds':self.pending['affectedIds'] if self.pending else []}
        if op in ('export','display_mesh'): reject_precision_fields({k:v for k,v in a.items() if k not in ('deviationMm','angularToleranceDeg')})
        elif op not in ('set_parameters','check_floating_cantilever'): reject_precision_fields(a)
        if op=='display_mesh':
            ident=a['bodyId']; node=self.built['nodes'].get(ident,{})
            occurrence=node.get('occurrence'); placement=None; source_id=ident; source_node=node
            if occurrence is not None:
                part_id=occurrence.get('partId')
                if part_id is None:
                    raise ModelError('INVALID_REFERENCE','Select an occurrence with geometry; group occurrences have no display mesh.')
                placement=occurrence['worldPlacement']; source_id=part_id
                source_node=self.built['nodes'].get(part_id,{})
            shape=source_node.get('shape') or source_node.get('mesh')
            if shape is None: raise ModelError('INVALID_REFERENCE','Select native geometry, an imported mesh or a geometry occurrence.')
            deviation=number(a.get('deviationMm','0.02'),{})
            if not Q(1,10000)<=deviation<=100: raise ModelError('INVALID_PARAMETER','Display deviation must be between 0.0001 and 100 mm.')
            angular=None
            if a.get('angularToleranceDeg') is not None:
                angular=number(a['angularToleranceDeg'],{})
                if not Q(1,10)<=angular<=180:
                    raise ModelError('INVALID_PARAMETER','angularToleranceDeg must be between 0.1 and 180 degrees.')
            effective_deviation=float(deviation); angular_control=None
            if angular is not None:
                effective_deviation,angular_control=angular_effective_deviation(shape,deviation,float(angular))
            kind=a.get('pageKind','vertices'); limit=a.get('limit',1000)
            if kind not in ('vertices','triangles') or type(limit) is not int or not 1<=limit<=5000:
                raise ModelError('INVALID_QUERY','pageKind must be vertices or triangles; limit must be 1..5000.')
            fingerprint_payload={'bodyId':ident,'shape':shape,'deviation':deviation}
            if placement is not None:
                fingerprint_payload['placement']=placement
            if angular is not None:
                fingerprint_payload.update({'angularToleranceDeg':angular,'effectiveDeviation':repr(effective_deviation)})
            fingerprint=hashlib.sha256(json.dumps(json_exact(fingerprint_payload),sort_keys=True,separators=(',',':')).encode('utf8')).hexdigest()
            offset=0
            if a.get('cursor') is not None:
                try:
                    cursor=a['cursor']
                    if not isinstance(cursor,str) or len(cursor)>512: raise ValueError()
                    payload=json.loads(base64.urlsafe_b64decode(cursor.encode('ascii')))
                    if payload['fingerprint']!=fingerprint or payload['kind']!=kind:
                        raise ModelError('STALE_CURSOR','Geometry or display settings changed. Restart this mesh page stream.')
                    offset=payload['offset']
                    if type(offset) is not int or offset<0: raise ValueError()
                except (ValueError,TypeError,KeyError,UnicodeError):
                    raise ModelError('INVALID_CURSOR','Use the cursor from the preceding display mesh page.') from None
            rendered=self.mesh_cache.get(fingerprint)
            if rendered is None:
                if 'mesh' in source_node:
                    source=source_node['mesh']; rendered={'vertices':[tuple(map(float,point)) for point in source['vertices']],
                                                  'triangles':[index for face in source['faces'] for index in face]}
                else: rendered=display_mesh(shape,effective_deviation)
                if placement is not None:
                    origin=placement['origin']; axes=[placement[key] for key in ('xAxis','yAxis','normal')]
                    rendered['vertices']=[tuple(origin[axis]+sum(axes[j][axis]*vertex[j] for j in range(3)) for axis in range(3))
                                          for vertex in rendered['vertices']]
                normals=[[0.0,0.0,0.0] for _ in rendered['vertices']]
                for i in range(0,len(rendered['triangles']),3):
                    indices=rendered['triangles'][i:i+3]
                    x,y,z=[rendered['vertices'][index] for index in indices]
                    normal=cross(sub(y,x),sub(z,x))
                    for index in indices:
                        for axis in range(3): normals[index][axis]+=normal[axis]
                rendered['normals']=[tuple(value/length for value in normal) if (length:=math.hypot(*normal)) else (0.0,0.0,0.0) for normal in normals]
                if len(self.mesh_cache)>=4: self.mesh_cache.pop(next(iter(self.mesh_cache)))
                self.mesh_cache[fingerprint]=rendered
            total=len(rendered['vertices']) if kind=='vertices' else len(rendered['triangles'])//3
            if offset>total: raise ModelError('INVALID_CURSOR','Cursor lies outside this mesh.')
            end=min(offset+limit,total); cursor=None
            if end<total:
                cursor=base64.urlsafe_b64encode(json.dumps({'fingerprint':fingerprint,'kind':kind,'offset':end},separators=(',',':')).encode('utf8')).decode('ascii')
            values=({'vertices':rendered['vertices'][offset:end],'normals':rendered['normals'][offset:end]} if kind=='vertices' else {'indices':rendered['triangles'][3*offset:3*end]})
            return {'bodyId':ident,'sourceBodyId':source_id,
                    'coordinateSystem':'assembly' if occurrence is not None else 'part',
                    'sourceKind':'presentation_mesh','approximate':True,'precisionGuarantee':'source_family_dependent','units':'mm',
                    'pageKind':kind,'offset':offset,'vertexCount':len(rendered['vertices']),
                    'triangleCount':len(rendered['triangles'])//3,'nextCursor':cursor,
                    'angularToleranceDeg':angular,'effectiveDeviationMm':effective_deviation,
                    'angularControl':angular_control,'indicesAreGlobal':True,**values}
        if op=='validate_geometry':
            shape=self.built['nodes'].get(a['bodyId'],{}).get('shape')
            if shape is None: raise ModelError('INVALID_REFERENCE','Select native geometry.')
            return geometry_validation.inspect(shape,a['bodyId'],a.get('checks'))
        if op=='model_consistency':
            reject_precision_fields({key:value for key,value in a.items() if key!='minWallMm'})
            return model_consistency(self.data,self.built,a.get('minWallMm'))
        if op=='query_ray':
            return ray_query.query(a,self.built)
        if op=='check_floating_cantilever':
            import printability
            defs=self.built['active'] | self.built['meshes']
            requested=a.get('bodyIds')
            if requested is None:
                requested=list(defs)
            if not isinstance(requested,list) or len(set(requested))!=len(requested) or any(i not in defs for i in requested):
                raise ModelError('INVALID_REFERENCE','Select unique active body or mesh IDs.',path='bodyIds')
            entries=[]
            for ident in requested:
                shape=defs[ident]
                if shape.get('sourceKind')!='mesh' and all(
                        part.get('type') in ('surface_shell','exact_surface') for part in shape.get('primitives',[])):
                    continue
                entries.append((shape,None,ident))
            return printability.check(entries,a.get('options'))
        if op=='query_topology':
            ident=a['bodyId']; shape=self.built['nodes'].get(ident,{}).get('shape')
            if shape is None: raise ModelError('INVALID_REFERENCE','Select native geometry.')
            entities=a.get('entities','faces'); limit=a.get('limit',100)
            if entities not in ('faces','edges','vertices'):
                raise ModelError('INVALID_QUERY','entities must be faces, edges or vertices.')
            if type(limit) is not int or not 1<=limit<=200:
                raise ModelError('INVALID_QUERY','limit must be an integer between 1 and 200.')
            digest=hashlib.sha256(json.dumps(json_exact({'bodyId':ident,'shape':shape}),sort_keys=True,separators=(',',':')).encode('utf8')).hexdigest()
            offset=0; cursor=a.get('cursor')
            if cursor is not None:
                try:
                    if not isinstance(cursor,str) or len(cursor)>512: raise ValueError()
                    payload=json.loads(base64.urlsafe_b64decode(cursor.encode('ascii')))
                    if payload['fingerprint']!=digest or payload['entities']!=entities:
                        raise ModelError('STALE_CURSOR','Geometry or entity kind changed. Restart pagination without a cursor.')
                    offset=payload['offset']
                    if type(offset) is not int or offset<0: raise ValueError()
                except (ValueError,KeyError,TypeError,UnicodeError):
                    raise ModelError('INVALID_CURSOR','Use the opaque cursor returned by query_topology.') from None
            topology=native_topology.describe(shape,ident); values=topology[entities]
            if offset>len(values): raise ModelError('INVALID_CURSOR','Cursor lies outside this topology.')
            end=min(offset+limit,len(values)); next_cursor=None
            if end<len(values):
                next_cursor=base64.urlsafe_b64encode(json.dumps({'fingerprint':digest,'entities':entities,'offset':end},separators=(',',':')).encode('utf8')).decode('ascii')
            return {'bodyId':ident,'entityKind':entities,'totalCount':len(values),'items':values[offset:end],
                    'nextCursor':next_cursor,'counts':{key:len(topology[key]) for key in ('faces','edges','vertices')}}
        if op=='evaluate_spatial_curve':
            curve=self.built['nodes'].get(a['curveId'],{}).get('curve')
            if curve is None: raise ModelError('INVALID_REFERENCE','Select an active spatial curve.')
            parameter=number(a['parameter'],self.built['parameters'])
            return {'curveId':a['curveId'],'parameter':parameter,**spatial_curve.evaluate(curve,parameter)}
        if op=='inspect_geometry':
            curve=self.built['nodes'].get(a['id'],{}).get('curve')
            if curve is not None:
                return with_units(a,{'geometryKind':'curve','closed':curve['start']==curve['end'],
                                     'bounds':spatial_curve.bounds(curve),**spatial_curve.measure_length(curve)})
            shape=self.built['nodes'].get(a['id'],{}).get('shape')
            if shape is None: raise ModelError('INVALID_REFERENCE','Select a native geometry feature.')
            result=geometry_info(shape)
            if 'fit' in self.built['nodes'][a['id']]: result['fit']=self.built['nodes'][a['id']]['fit']
            return with_units(a,result)
        if op=='evaluate_curve':
            node=self.built['nodes'].get(a['sketchId'],{}).get('solved')
            e=next((e for e in node['entities'] if e['id']==a['curveId'] and e['type'] in ('bezier','nurbs')),None) if node else None
            if e is None: raise ModelError('INVALID_REFERENCE','Select a Bezier sketch curve.')
            t=number(a['parameter'],self.built['parameters']); return {'parameter':t,'point':exact_surface.evaluate_curve(e,t)}
        if op=='evaluate_surface':
            shape=self.built['active'].get(a['surfaceId'])
            if not shape or shape['primitives'][0]['type']!='exact_surface': raise ModelError('INVALID_REFERENCE','Select a Bezier surface patch.')
            u=number(a['u'],self.built['parameters']); vv=number(a['v'],self.built['parameters'])
            import surface_ops
            patch=shape['primitives'][0]; ur,vr=surface_ops.domains(patch)
            if not ur[0]<=u<=ur[1] or not vr[0]<=vv<=vr[1]: raise ModelError('INVALID_PARAMETER','Point lies outside the trimmed surface ranges.')
            if 'uvLoop' in patch:
                from prism import location
                if location(patch['uvLoop'],(u,vv))=='outside': raise ModelError('INVALID_PARAMETER','Point lies outside the surface trim loop.')
            return {'u':u,'v':vv,**exact_surface.normal(shape['primitives'][0]['surface'],u,vv)}
        if op=='list_assembly': return {'occurrences':self.built['occurrences']}
        if op=='catalog_interfaces': return {'guides':catalog.guide_interfaces(),'mode':'reference_dimensions_only'}
        if op=='catalog_parts_list':
            import catalog_parts
            return catalog_parts.list_parts()
        if op=='catalog_parts_describe':
            import catalog_parts
            return catalog_parts.describe_part(a.get('sku'))
        if op=='catalog_threads_list':
            import threads
            return threads.list_threads(a.get('kind','coarse'))
        if op=='catalog_thread_spec':
            import threads
            return threads.thread_spec(a.get('designation'))
        if op=='catalog_thread_profile':
            import threads
            return threads.thread_profile_loop(a.get('designation'),a.get('external',True),a.get('length'))
        if op=='check_interference':
            ids=[a['firstId'],a['secondId']]; occ=self.built['occurrences']
            if ids[0]==ids[1] or any(i not in occ or occ[i]['partId'] is None for i in ids):
                raise ModelError('INVALID_REFERENCE','Select two distinct component occurrences, not groups.')
            placed=[assembly_query.placed_planar_shape(occ[ident],self.built['active']) for ident in ids]
            return {'occurrenceIds':ids,**assembly_query.interference(*placed)}
        if op=='get_drawing':
            view=self.built['nodes'].get(a['id'],{}).get('drawing')
            if view is None: raise ModelError('INVALID_REFERENCE','Select an active associative drawing view.')
            return view
        if op=='get_bom': return {'items':assembly.bom(self.built['occurrences'],self.data['features'],a.get('occurrenceIds'))}
        if op=='measure_points':
            n=self.built['nodes'].get(a['meshId'],{}); o=n.get('occurrence'); frame=o['worldPlacement'] if o else None
            mesh=self.built['meshes'].get(o['partId']) if o else n.get('mesh')
            if mesh is None: raise ModelError('INVALID_REFERENCE','Select a mesh or mesh occurrence.')
            idx=(a['first'],a['second']); ps=mesh['vertices']
            if any(type(i) is not int or not 0<=i<len(ps) for i in idx): raise ModelError('INVALID_REFERENCE','Vertex index out of range.')
            p,q=(assembly.point(frame,ps[i]) if frame else ps[i] for i in idx); d=sub(p,q)
            return {'sourceKind':'mesh','first':p,'second':q,'distanceMm':{'sqrt':dot(d,d)}}
        if op=='list_mesh_vertices':
            mesh=self.built['meshes'].get(a['meshId']); offset=a.get('offset',0); limit=a.get('limit',100)
            if mesh is None: raise ModelError('INVALID_REFERENCE','Select a mesh definition ID.')
            if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=200: raise ModelError('INVALID_QUERY','Use offset >= 0 and limit between 1 and 200.')
            return {'sourceKind':'mesh','vertexCount':len(mesh['vertices']),'vertices':[{'index':i,'point':p} for i,p in enumerate(mesh['vertices'][offset:offset+limit],offset)]}
        if op in ('view','query_plane','query_space','list_topology','measure','get_feature','solve_sketch'):
            if op=='view': return display(self.built)
            if op=='query_plane': return plane_query(a,self.built)
            if op=='query_space':
                ids=a.get('bodyIds')
                if ids is None:
                    bodies={key:shape for key,shape in self.built['active'].items()
                            if all(part['type'] not in ('exact_surface','surface_shell') for part in shape['primitives'])}
                    meshes={}
                else:
                    available=self.built['active'] | self.built['meshes']
                    if not isinstance(ids,list) or any(not isinstance(key,str) for key in ids) or len(set(ids))!=len(ids) or any(key not in available for key in ids):
                        raise ModelError('INVALID_REFERENCE','bodyIds must select unique active geometry or mesh IDs.')
                    bodies={key:self.built['active'][key] for key in ids if key in self.built['active']}
                    meshes={key:self.built['meshes'][key] for key in ids if key in self.built['meshes']}
                if 'point' in a and 'min' not in a and 'max' not in a:
                    point=v(a['point'],3,{})
                    hits=[]
                    states=[]
                    for key in [*bodies,*meshes]:
                        result=point_query.query({'id':key,'point':point},self.built)
                        state=result['state']
                        states.append(state)
                        if state!='outside':
                            hits.append({'bodyId':key,'state':state,'geometryKind':result['geometryKind']})
                    overall='inside' if 'inside' in states else 'on' if 'on' in states else 'outside'
                    return {'state':overall,'hits':hits,'queryKind':'point'}
                if meshes:
                    raise ModelError('UNSUPPORTED_QUERY','AABB occupancy is not defined for imported triangle meshes. Use a point query.',path='bodyIds',suggestion='Pass point:[x,y,z] to classify a selected mesh.')
                if any(part['type'] in ('exact_surface','surface_shell') for shape in bodies.values() for part in shape['primitives']):
                    raise ModelError('UNSUPPORTED_QUERY','AABB occupancy requires filled solids. Use a point query to inspect a surface or shell.',path='bodyIds',suggestion='Pass point:[x,y,z] for exact on/outside classification.')
                return g.space(a,bodies)
            if op=='list_topology': return topology(a,self.built)
            if op=='measure': return with_units(a,measure(a,self.built))
            fid=a['id']; item=next((f for f in self.data['features'] if f['id']==fid),None)
            if item is None: raise ModelError('INVALID_REFERENCE',f'Unknown feature {fid}.')
            n=self.built['nodes'][fid]
            if op=='solve_sketch' and 'solved' not in n: raise ModelError('INVALID_REFERENCE','Sketch is suppressed or does not exist.')
            if 'mesh' in n:
                item={**item,'spec':{k:v for k,v in item['spec'].items() if k!='mesh'}}
                return {'feature':item,'mesh':mx.measure(n['mesh'])}
            return {'feature':item,**{k:n[k] for k in ('solved','frame','occurrence','shape','curve','fit') if k in n}}
        if op=='save': self.write(a['path'],lambda path: self.save(path)); return {'saved':True}
        if op in ('export_drawing','export_drawing_svg'):
            view=self.apply('get_drawing',{'id':a['id']})
            curves=((entry['layer'],entry['curve']) for entry in view['entities'])
            fmt='svg' if op=='export_drawing_svg' else 'dxf'
            data=drawing.svg(curves) if fmt=='svg' else drawing.dxf(curves)
            self.write(a['path'],lambda path:self.write_bytes(path,data))
            return {'exported':True,'format':fmt,'sourceBodyId':view['bodyId']}
        if op=='export':
            fmt=a['format']; ids=a.get('occurrenceIds'); coordinates=a.get('coordinates') or 'part'
            if coordinates not in ('assembly','part'): raise ModelError('INVALID_ARGUMENT','Use part or assembly coordinates.')
            if ids is not None:
                if a.get('bodyIds') is not None: raise ModelError('INVALID_ARGUMENT','Select occurrenceIds or bodyIds, not both.')
                occurrences=assembly.select(self.built['occurrences'],ids); defs=self.built['active'] | self.built['meshes']
                picks=[(i,o['partId'],o['worldPlacement'] if coordinates=='assembly' else None) for i,o in occurrences.items()]
            elif fmt in ('obj','3mf') and a.get('bodyIds') is None:
                occ=self.built['occurrences']; defs=self.built['active'] | self.built['meshes']; used={o['partId'] for o in occ.values()}
                picks=[(i,i,None) for i in defs if i not in used]+[(i,o['partId'],o['worldPlacement']) for i,o in occ.items() if o['partId'] is not None]
                if fmt=='3mf':
                    picks=[entry for entry in picks if defs[entry[1]].get('sourceKind')=='mesh' or
                           all(part['type'] not in ('exact_surface','surface_shell') for part in defs[entry[1]]['primitives'])]
            else:
                defs=self.built['active'] | self.built['meshes']; requested=a.get('bodyIds')
                if requested is not None and (not isinstance(requested,list) or len(set(requested))!=len(requested) or any(i not in defs for i in requested)):
                    raise ModelError('INVALID_REFERENCE','Select unique active body or mesh IDs.')
                picks=[(i,i,None) for i in (requested if requested is not None else self.built['active'])]
            shapes=[(defs[pid],frame) for _,pid,frame in picks]
            if fmt=='t3bp':
                if ids is None: raise ModelError('INVALID_ARGUMENT','Select occurrenceIds for a project subset export.')
                data=assembly.subset(self.data,ids,self.built['occurrences'],coordinates); build(data)
                self.write(a['path'],lambda p:self.save(p,data)); return {'exported':True,'approximate':False,'occurrenceIds':list(occurrences),'coordinates':coordinates}
            if not shapes: raise ModelError('NO_SOLID','Nothing to export.')
            skip_floating=a.get('skipFloatingCantileverCheck',False)
            if type(skip_floating) is not bool:
                raise ModelError('INVALID_ARGUMENT','skipFloatingCantileverCheck must be boolean.',path='skipFloatingCantileverCheck')
            floating_report={'skipped':True,'reason':'skipFloatingCantileverCheck was requested'}
            if fmt in ('stl','obj','3mf','step','iges') and not skip_floating:
                import printability
                entries=[]
                for _,pid,frame in picks:
                    shape=defs[pid]
                    if shape.get('sourceKind')!='mesh' and shape.get('primitives') and all(
                            part.get('type') in ('surface_shell','exact_surface') for part in shape['primitives']):
                        continue
                    entries.append((shape,frame,pid))
                floating_report=printability.check(entries)
                if floating_report.get('status')=='failed':
                    raise ModelError('PRINTABILITY_CHECK_FAILED',
                                     'Floating cantilever or unsupported overhang detected; export stopped before any file was written.',
                                     issues=floating_report.get('issues'), summary=floating_report.get('summary'),
                                     resolution=floating_report.get('resolution'), method=floating_report.get('method'),
                                     approximate=floating_report.get('approximate'),
                                     suggestion='Rotate/redesign the part or add support-friendly geometry; '
                                                'pass skipFloatingCantileverCheck=true to export despite the finding.')
            if fmt=='3mf':
                colors=self.built['colors']; objects=[(defs[pid],frame,colors.get(i,colors.get(pid,'#EF995F'))) for i,pid,frame in picks]
                self.write(a['path'],lambda path:mx.export_3mf(path,objects))
                return {'exported':True,'format':'3mf','approximate':True,'units':'mm','floatingCantileverCheck':floating_report,**({'occurrenceIds':list(occurrences),'coordinates':coordinates} if ids is not None else {})}
            if fmt=='obj':
                colors=self.built['colors']; objects=[(defs[pid],frame,colors.get(i,colors.get(pid,'#EF995F'))) for i,pid,frame in picks]
                text,materials=obj(objects)
                mat_name='t3d-materials-'+hashlib.sha256(materials).hexdigest()+'.mtl'
                mtl=os.path.join(os.path.dirname(a['path']),mat_name)
                self.write_material(mtl,materials)
                self.write(a['path'],lambda p:self.write_bytes(p,b'mtllib '+mat_name.encode('ascii')+b'\n'+text))
                return {'exported':True,'approximate':True,'materialFile':mat_name,'floatingCantileverCheck':floating_report,**({'occurrenceIds':list(occurrences),'coordinates':coordinates} if ids is not None else {})}
            def native_shapes(label):
                shapes=[]; exported_ids=[]
                for _,pid,frame in picks:
                    shape=defs[pid]
                    if 'primitives' not in shape:
                        raise ModelError('NO_SOLID',f'{label} export requires native solid bodies, not imported meshes.')
                    if frame is not None:
                        shape=g.rigid_shape(shape,frame)
                    shapes.append(shape); exported_ids.append(pid)
                return shapes, exported_ids
            if fmt=='step':
                if coordinates not in ('part','assembly'):
                    raise ModelError('INVALID_PARAMETER','coordinates must be part or assembly.',path='coordinates')
                if coordinates=='assembly' and (ids is None or any(frame is None for _,_,frame in picks)):
                    unsupported('STEP assembly coordinates require occurrence selection through occurrenceIds.')
                shapes,exported_ids=native_shapes('STEP')
                import step_exchange
                name=exported_ids[0] if len(exported_ids)==1 else 'multi-body'
                data=(step_exchange.text(shapes[0],name=name) if len(shapes)==1
                      else step_exchange.text_many(shapes,name=name)).encode('ascii')
                self.write(a['path'],lambda p:self.write_bytes(p,data))
                result={'exported':True,'format':'step','approximate':False,'units':'mm','coordinates':coordinates,
                        'bodyIds':exported_ids,'floatingCantileverCheck':floating_report,
                        'representation':'single_solid' if len(exported_ids)==1 else 'multi_body_solids',
                        **({'occurrenceIds':list(occurrences)} if ids is not None else {})}
                if len(exported_ids)==1: result['bodyId']=exported_ids[0]
                return result
            if fmt=='iges':
                if coordinates not in ('part','assembly'):
                    raise ModelError('INVALID_PARAMETER','coordinates must be part or assembly.',path='coordinates')
                if coordinates=='assembly' and (ids is None or any(frame is None for _,_,frame in picks)):
                    unsupported('IGES assembly coordinates require occurrence selection through occurrenceIds.')
                shapes,exported_ids=native_shapes('IGES')
                import iges_exchange
                name=exported_ids[0] if len(exported_ids)==1 else 'multi-body'
                data=(iges_exchange.text(shapes[0],name=name) if len(shapes)==1
                      else iges_exchange.text_many(shapes,name=name)).encode('ascii')
                self.write(a['path'],lambda p:self.write_bytes(p,data))
                result={'exported':True,'format':'iges','approximate':False,'units':'mm','coordinates':coordinates,
                        'bodyIds':exported_ids,'floatingCantileverCheck':floating_report,
                        'representation':'single_solid' if len(exported_ids)==1 else 'multi_body_solids',
                        **({'occurrenceIds':list(occurrences)} if ids is not None else {})}
                if len(exported_ids)==1: result['bodyId']=exported_ids[0]
                return result
            if fmt=='stl':
                deviation=number(a.get('deviationMm','0.01'),{})
                if not Q(1,10000)<=deviation<=100: raise ModelError('INVALID_PARAMETER','Choose STL deviation between 0.0001 and 100 mm.')
                self.write(a['path'],lambda p:stl(p,shapes,deviation))
                return {'exported':True,'approximate':True,'floatingCantileverCheck':floating_report,**({'occurrenceIds':list(occurrences),'coordinates':coordinates} if ids is not None else {})}
            raise ModelError('INVALID_FORMAT','Choose step, iges, stl, obj, 3mf or t3bp.')
        affected=None; affected_ids=[]
        if op=='discard_pending':
            had_pending=self.pending is not None
            self.pending=None
            return self.result(None,[],False,draft_changed=had_pending)
        if op=='batch':
            operations=a.get('operations')
            if not isinstance(operations,list) or not 1<=len(operations)<=300:
                raise ModelError('INVALID_ARGUMENT','operations must contain 1..300 edits.',path='operations',expected='array of 1..300 edits')
            if type(a.get('deferRebuild',False)) is not bool:
                raise ModelError('INVALID_ARGUMENT','deferRebuild must be boolean.',path='deferRebuild',expected='boolean')
            candidate=deepcopy(self.data)
            for index,entry in enumerate(operations):
                if not isinstance(entry,dict) or not isinstance(entry.get('args'),dict):
                    raise ModelError('INVALID_ARGUMENT','Each edit needs operation and args.',path=f'operations[{index}]',expected='{operation,args}')
                try:
                    ident=self.edit(candidate,entry.get('operation'),entry['args'])
                    if ident is not None: affected_ids.append(ident)
                except ModelError as error:
                    error.details['operationIndex']=index
                    raise
            canonicalize_references(candidate)
            if a.get('deferRebuild',False) and candidate!=self.data:
                # A draft is registered atomically and survives worker recovery. Geometry
                # remains at the committed revision until explicit rebuild succeeds.
                self.pending={'data':candidate,'affectedIds':affected_ids,'operationCount':len(operations)}
                return self.result(None,affected_ids,False,draft_changed=True)
            affected=affected_ids[-1] if affected_ids else None
        elif op=='rebuild' and self.pending is not None:
            candidate=self.pending['data']; affected_ids=self.pending['affectedIds']
            affected=affected_ids[-1] if affected_ids else None
        elif op=='new': candidate=empty()
        elif op=='open':
            if os.path.getsize(a['path'])>16*1024*1024: raise ModelError('MODEL_LIMIT','Project exceeds 16 MiB.')
            with open(a['path'],encoding='utf-8-sig') as fp: candidate=json.load(fp,parse_float=str,parse_constant=reject_constant)
            if 'fdmFriendly' not in candidate:
                # Older projects default to FDM-friendly modelling. Persist the
                # default immediately so the project file records the mode.
                candidate['fdmFriendly']=True
                self.save(a['path'],candidate)
        elif op=='import':
            candidate=deepcopy(self.data); fmt=a['format']; unit=a.get('unit'); affected=a['id']
            if fmt=='step':
                if unit is not None:
                    raise ModelError('UNSUPPORTED_FIELD','STEP files declare their own units; omit unit for STEP import.',path='unit')
                import step_import
                parsed=step_import.read(a['path'])
                imported={'id':affected,'type':'imported_solid','name':a.get('name') or parsed.get('name') or affected,
                          'spec':{'sourceFormat':'step','family':parsed['family'],'entityCount':parsed['entityCount'],
                                  'primitives':json_exact(parsed['shape']['primitives'])}}
                candidate['features'].append(imported)
            elif fmt=='iges':
                if unit is not None:
                    raise ModelError('UNSUPPORTED_FIELD','IGES files declare their own units; omit unit for IGES import.',path='unit')
                import iges_import
                parsed=iges_import.read(a['path'])
                imported={'id':affected,'type':'imported_solid','name':a.get('name') or parsed.get('name') or affected,
                          'spec':{'sourceFormat':'iges','family':parsed['family'],'entityCount':parsed['entityCount'],
                                  'primitives':json_exact(parsed['shape']['primitives'])}}
                candidate['features'].append(imported)
            elif fmt in ('stl','obj','3mf'):
                data=mx.import_mesh(a['path'],fmt,unit)
                imported={'id':affected,'type':'mesh','name':a['name'],'spec':{'sourceFormat':fmt,'mesh':json_exact(data)}}
                if data.get('appearance',{}).get('color') is not None:
                    imported['color']=data['appearance']['color']
                candidate['features'].append(imported)
            else:
                raise ModelError('INVALID_FORMAT','Import supports STL, OBJ, core 3MF and documented exact STEP/IGES subsets.',format=fmt)
        elif op=='undo':
            if not self.undo: raise ModelError('NO_HISTORY','Nothing to undo.')
            candidate=self.undo[-1]
        elif op=='redo':
            if not self.redo: raise ModelError('NO_HISTORY','Nothing to redo.')
            candidate=self.redo[-1]
        else:
            candidate=deepcopy(self.data)
            if op!='rebuild': affected=self.edit(candidate,op,a)
        return self.commit(candidate,affected,affected_ids,op)

    def commit(self,candidate,affected,affected_ids,op):
        canonicalize_references(candidate)
        if affected is not None and not affected_ids: affected_ids=[affected]
        if candidate==self.data and op not in ('new','open','undo','redo'):
            self.pending=None
            return self.result(affected,affected_ids,False)
        built=build(candidate,self.built)
        same_nodes=(built['nodes'].keys()==self.built['nodes'].keys() and
                    all(node is self.built['nodes'][key] for key,node in built['nodes'].items()))
        if same_nodes:
            scene={**self.scene,'bodies':[{**body,'color':built['colors'].get(body['id'],built['colors'].get(built['occurrences'].get(body['id'],{}).get('partId')))}
                                         for body in self.scene['bodies']]}
        else:
            scene=display(built)
        geometry=self.geometry(affected,built)
        if op in ('new','open'): self.undo.clear(); self.redo.clear()
        elif op=='undo': self.undo.pop(); self.redo.append(self.data)
        elif op=='redo': self.redo.pop(); self.undo.append(self.data)
        else: self.undo.append(self.data); self.undo=self.undo[-40:]; self.redo.clear()
        if op in ('new','open'):
            self.geometry_cache={}; self.mesh_cache={}; self._snapshot_readers={}
        self.data,self.built,self.scene=candidate,built,scene
        self.pending=None
        return self.result(affected,affected_ids,True,geometry=geometry)

    @staticmethod
    def edit(candidate,op,a):
        if op=='set_parameters':
            if not isinstance(a.get('values'),dict): raise ModelError('INVALID_PARAMETER','values must be an object.')
            for key,value in a['values'].items():
                if value is None: candidate['parameters'].pop(key,None)
                else: candidate['parameters'][key]=value
            return None
        if op=='add':
            feature={'id':a['id'],'name':a['name'],'type':a['type'],'spec':a['spec']}
            previous=next((f for f in candidate['features'] if f['id']==a['id']),None)
            if previous is not None and all(previous.get(key)==value for key,value in feature.items()): return a['id']
            candidate['features'].append(feature)
            return a['id']
        if op not in ('edit_feature','edit_sketch','delete_feature','suppress_feature','set_color','set_material','reorder_feature','rollback_feature'):
            raise ModelError('INVALID_OPERATION','Only feature, parameter and appearance edits may occur in a transaction.',operation=op)
        features=candidate['features']; affected=reference_id(a['id'],features); target=next((f for f in features if f['id']==affected),None)
        if target is None or (op=='edit_sketch' and target['type']!='sketch'):
            raise ModelError('INVALID_REFERENCE','Feature not found or type mismatch.',featureId=affected)
        if op=='rollback_feature':
            del features[features.index(target)+1:]
        elif op=='delete_feature': features.remove(target)
        elif op=='suppress_feature':
            if type(a.get('suppressed')) is not bool: raise ModelError('INVALID_FEATURE','suppressed must be boolean.')
            target['suppressed']=a['suppressed']
        elif op=='reorder_feature':
            index=a.get('index')
            if type(index) is not int or not 0<=index<len(features):
                raise ModelError('INVALID_ARGUMENT','index must address an existing feature position.',path='index',expected=f'integer 0..{len(features)-1}')
            features.remove(target); features.insert(index,target)
        elif op=='set_material':
            if target['type'] in ('occurrence','mesh','mesh_transform','sketch','plane','drawing','spatial_curve','spatial_curve_transform'):
                raise ModelError('INVALID_REFERENCE','Select a native geometry feature.')
            if a.get('densityKgPerM3') is None: target.pop('densityKgPerM3',None)
            else: target['densityKgPerM3']=a['densityKgPerM3']
        elif op=='set_color':
            if target['type'] in ('sketch','plane','drawing','spatial_curve','spatial_curve_transform') or (target['type']=='occurrence' and target['spec'].get('partId') is None):
                raise ModelError('INVALID_REFERENCE','Select geometry or a component occurrence.')
            color=a.get('color')
            if color is None: target.pop('color',None)
            elif isinstance(color,str) and re.fullmatch(r'#[0-9a-fA-F]{6}',color): target['color']=color.upper()
            else: raise ModelError('INVALID_COLOR','Use #RRGGBB or null to reset.')
        else:
            if 'name' in a: target['name']=a['name']
            if not isinstance(a.get('spec',{}),dict): raise ModelError('INVALID_ARGUMENT','spec must be an object.')
            target['spec'].update(a.get('spec',{}))
        return affected

    def geometry(self,ident,built):
        shape=built['nodes'].get(ident,{}).get('shape')
        if shape is None: return None
        cached=self.geometry_cache.get(ident)
        if cached is not None and cached[0] is shape: return cached[1]
        result=geometry_info(shape)
        if 'fit' in built['nodes'].get(ident,{}): result['fit']=built['nodes'][ident]['fit']
        self.geometry_cache[ident]=(shape,result)
        return result

    def result(self,affected,affected_ids,changed,geometry=None,draft_changed=False):
        built=self.built
        if geometry is None and affected is not None: geometry=self.geometry(affected,built)
        return {'features':built['features'],'bodyIds':list(built['active']),'meshIds':list(built['meshes']),'occurrenceIds':list(built['occurrences']),'parameters':built['parameters'],'parameterDefinitions':self.data['parameters'],
                'fdmFriendly':self.data.get('fdmFriendly',True),
                'affectedId':affected,'affectedIds':affected_ids,'geometry':geometry,'changed':changed,'draftChanged':draft_changed,
                'rebuildPending':self.pending is not None,'pendingOperationCount':self.pending['operationCount'] if self.pending else 0,
                'buildStats':built['buildStats'] if changed else {'rebuiltFeatureIds':[],'reusedFeatureIds':[]},
                'canUndo':bool(self.undo),'canRedo':bool(self.redo),'scene':self.scene,
                'checkpoint':{'data':self.data,'undo':self.undo,'redo':self.redo,'pending':self.pending}}

    @staticmethod
    def write_bytes(path,data):
        with open(path,'wb') as file: file.write(data)

    @classmethod
    def write_material(cls,path,data):
        # Immutable, content-addressed sidecars keep a prior OBJ valid if writing a new OBJ fails.
        fd,tmp=tempfile.mkstemp(prefix='.t3d-mtl-',dir=os.path.dirname(path))
        try:
            with os.fdopen(fd,'wb') as file: file.write(data); file.flush(); os.fsync(file.fileno())
            try:
                if os.name=='nt': os.rename(tmp,path)
                else: os.link(tmp,path)
            except FileExistsError:
                import stat
                meta=os.lstat(path)
                if not stat.S_ISREG(meta.st_mode) or getattr(meta,'st_file_attributes',0)&0x400 or meta.st_size!=len(data):
                    raise ModelError('FILE_ERROR','Cannot use existing OBJ material sidecar.')
                with open(path,'rb') as f:
                    if f.read(len(data)+1)!=data: raise ModelError('FILE_ERROR','OBJ material sidecar contents do not match.')
        finally:
            if os.path.exists(tmp): os.unlink(tmp)

    def save(self,path,data=None):
        data=json.dumps(self.data if data is None else data,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8')
        if len(data)>16*1024*1024: raise ModelError('MODEL_LIMIT','Project exceeds 16 MiB.')
        fd,tmp=tempfile.mkstemp(prefix='.t3d-project-',suffix='.tmp',dir=os.path.dirname(path))
        try:
            with os.fdopen(fd,'wb') as file: file.write(data); file.flush(); os.fsync(file.fileno())
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
    @staticmethod
    def write(path,write):
        fd,tmp=tempfile.mkstemp(prefix='.t3d-',suffix='.tmp',dir=os.path.dirname(path)); os.close(fd)
        try:
            write(tmp)
            with open(tmp,'r+b') as f: os.fsync(f.fileno())
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)


def main():
    session=Session()
    for line in sys.stdin.buffer:
        try:
            req=json.loads(line,parse_float=str,parse_constant=reject_constant); result=session.apply(req['operation'],req['args']); reply={'ok':True,'result':result}
        except ModelError as e: reply={'ok':False,'code':e.code,'message':str(e),'details':e.details}
        except (OSError,UnicodeError,json.JSONDecodeError) as e: reply={'ok':False,'code':'FILE_ERROR','message':str(e)}
        except (KeyError,TypeError,ValueError,AttributeError,IndexError) as e: reply={'ok':False,'code':'INVALID_ARGUMENT','message':str(e)}
        except Exception as e: reply={'ok':False,'code':'KERNEL_FAILURE','message':str(e) or type(e).__name__}
        print(json.dumps(json_exact(reply),allow_nan=False,ensure_ascii=False,separators=(',',':')),file=wire,flush=True)

if __name__=='__main__': main()
