"""Exact constructive geometry over rationals; unsupported predicates fail closed."""
import hashlib
import itertools
import math
import prism
import polyhedron as ph
import surface_ops
import curve_solid
import ellipsoid
import cone
import affine
import surface_bridge
import capsule
import polygon_solid
import rounded_box
import mass_properties
import parallel_loft
import torus_sector
import polygon_revolve
import surface
from sketch import Q, ModelError, unsupported, json_exact, number, v, add, sub, mul, dot, cross, world, uv, planar_unit_direction


def box(lo,hi): return {'type':'box','min':lo,'max':hi}
def axis_index(vector):
    return next((i for i in range(3) if abs(vector[i])==1 and sum(t!=0 for t in vector)==1),None)

def frame_point(f,p): return world(f,p)
def primitive(s): return {'primitives':[s]}

def profile(node,loops):
    items={e['id']:e for e in node['solved']['entities'] if not e.get('construction') and e['type']!='point'}
    if loops is None: loops=[list(items)]
    if not isinstance(loops,list) or not loops or any(not loop for loop in loops): raise ModelError('INVALID_PROFILE','Select closed loops.')
    used=[k for loop in loops for k in loop]
    if len(used)!=len(set(used)) or any(k not in items for k in used): raise ModelError('INVALID_PROFILE','Select existing, unique curve IDs.')
    return [[items[k] for k in loop] for loop in loops]


def outline_rect(es):
    if len(es)!=4 or any(e['type']!='line' for e in es): return None
    xs=sorted({p[0] for e in es for p in (e['start'],e['end'])}); ys=sorted({p[1] for e in es for p in (e['start'],e['end'])})
    if len(xs)!=2 or len(ys)!=2: return None
    a,b,c,d=(xs[0],ys[0]),(xs[1],ys[0]),(xs[1],ys[1]),(xs[0],ys[1])
    expected={frozenset(p) for p in ((a,b),(b,c),(c,d),(d,a))}
    return (a,c) if {frozenset((e['start'],e['end'])) for e in es}==expected else None


def extrude(node, loops, distance):
    f=node['frame']; ps=profile(node,loops)
    if not distance: raise ModelError('DEGENERATE_GEOMETRY','Distance must be nonzero.')
    if all(len(p)==1 and p[0]['type']=='circle' for p in ps):
        outer=ps[0][0]; o=world(f,outer['center']); radii=[p[0]['radius'] for p in ps[1:]]
        if len(radii)>1 or any(p[0]['center']!=outer['center'] for p in ps[1:]) or any(r>=outer['radius'] for r in radii):
            unsupported('The exact circular extrusion supports one concentric inner circle.')
        a,b=(o,add(o,mul(f['normal'],distance))) if distance>0 else (add(o,mul(f['normal'],distance)),o)
        return primitive({'type':'cylinder','start':a,'end':b,'axis':f['normal'],'xAxis':f['xAxis'],'yAxis':f['yAxis'],'height':abs(distance), 'radius':outer['radius'],'innerRadius':radii[0] if radii else Q(0)})
    corners=outline_rect(ps[0]); ax=axis_index(f['normal']); u=axis_index(f['xAxis'])
    if len(ps)==1 and corners and ax is not None and u is not None:
        p=world(f,corners[0]); q=add(world(f,corners[1]),mul(f['normal'],distance))
        return primitive(box(tuple(map(min,zip(p,q))),tuple(map(max,zip(p,q)))))
    if len(ps)==1 and any(e['type']=='bezier' for e in ps[0]): return primitive(curve_solid.make(f,ps[0],distance))
    if len(ps)==1 and all(e['type']=='line' for e in ps[0]):
        return primitive(prism.make(f,ps[0],distance))
    if all(all(edge['type']=='line' for edge in loop) for loop in ps):
        polygons=[prism.profile_polygon(loop) for loop in ps]
        return polygon_solid.make(f,polygons,mul(f['normal'],distance))
    unsupported('Exact extrusion requires closed polygonal loops, circular profiles or a supported polynomial graph profile.')


def boolean_boxes(kind, aa, bb):
    axes=[sorted({p[k][i] for p in aa+bb for k in ('min','max')}) for i in range(3)]
    if math.prod(len(x)-1 for x in axes)>50000: unsupported('Exact box partition exceeds 50,000 cells.')
    out=[]
    intervals=[list(zip(x,x[1:])) for x in axes]
    for cell in itertools.product(*intervals):
        lo=tuple(x[0] for x in cell); hi=tuple(x[1] for x in cell); center=mul(add(lo,hi),Q(1,2))
        a=any(contains(p,center)=='inside' for p in aa); b=any(contains(p,center)=='inside' for p in bb)
        if {'union':a or b,'subtract':a and not b,'intersect':a and b}[kind]: out.append(box(lo,hi))
    return out


def transform_primitive(p, point, vector, reverse=False):
    if p['type']=='box':
        a,b=point(p['min']),point(p['max'])
        return box(tuple(map(min,zip(a,b))),tuple(map(max,zip(a,b))))
    if p['type']=='ellipsoid':
        frame={**p['frame'],'origin':point(p['frame']['origin']),**{key:vector(p['frame'][key]) for key in ('xAxis','yAxis','normal')}}
        if reverse: frame['yAxis']=mul(frame['yAxis'],-1)
        return {**p,'center':point(p['center']),'frame':frame}
    if p['type']=='polyhedron': return ph.make([[point(q) for q in face] for face in p['faces']])
    if p['type'] in ('graph_solid','surface_shell','exact_surface'): unsupported('Use patch controls or mesh transforms for this geometry.')
    if p['type']=='prism':
        f=p['frame']; out={**p,'frame':{'origin':point(f['origin']),**{k:vector(f[k]) for k in ('normal','xAxis','yAxis')}}}
        if reverse:
            out['frame']['yAxis']=mul(out['frame']['yAxis'],-1)
            out['polygon']=[(x,-y) for x,y in reversed(p['polygon'])]
        return out
    if p['type']=='torus':
        return {**p,'center':point(p['center']),**{k:vector(p[k]) for k in ('axisDirection','radialDirection')}}
    axes={k:vector(p[k]) for k in ('axis','xAxis','yAxis')}
    if reverse: axes['yAxis']=mul(axes['yAxis'],-1)
    return {**p,'start':point(p['start']),'end':point(p['end']),**axes}



def _rigid_box_frame(poly):
    """Recognise one rectangular box polyhedron and return its local frame.

    A box that has been translated or rotated through transform_geometry is
    represented as an exact polyhedron.  This recovers an exact right-handed
    orthonormal box frame (all edge directions rational unit vectors with
    rational lengths), local box [0,l1]x[0,l2]x[0,l3] and origin so that local
    box-edge fillets can be mapped back through the same rigid placement.
    Non-rectangular convex polyhedra return None and fail closed.
    """
    faces=poly.get('faces',[])
    vertices=sorted({point for face in faces for point in face})
    if len(vertices)!=8 or len(faces)!=6:
        return None
    edges=set()
    for face in faces:
        if len(face)!=4:
            return None
        for a,b in zip(face,face[1:]+face[:1]):
            if a==b:
                return None
            edges.add(tuple(sorted((a,b))))
    if len(edges)!=12:
        return None
    groups={}
    for a,b in edges:
        vector=sub(b,a)
        pivot=next((value for value in vector if value),None)
        if pivot is None:
            return None
        key=tuple(value/Q(pivot) for value in vector)
        groups.setdefault(key,[]).append(vector)
    if len(groups)!=3:
        return None
    axes=[]; lengths=[]
    for key,vectors in groups.items():
        if len(vectors)!=4:
            return None
        vector=vectors[0]; squared=dot(vector,vector)
        numerator,denominator=math.isqrt(squared.numerator),math.isqrt(squared.denominator)
        if numerator*numerator!=squared.numerator or denominator*denominator!=squared.denominator:
            return None
        length=Q(numerator,denominator)
        if length<=0:
            return None
        axis=tuple(component/length for component in vector)
        if any(dot(axis,other)!=0 for other in axes):
            return None
        if any(dot(other,other)!=squared or any(cross(other,axis)) for other in vectors):
            return None
        axes.append(axis); lengths.append(length)
    if len(axes)!=3:
        return None
    determinant=dot(axes[0],cross(axes[1],axes[2]))
    if determinant==0:
        return None
    if determinant<0:
        axes[1],axes[2]=axes[2],axes[1]; lengths[1],lengths[2]=lengths[2],lengths[1]
    origin=min(vertices,key=lambda point: sum(dot(point,axis) for axis in axes))
    local_vertices={tuple(dot(sub(point,origin),axis) for axis in axes) for point in vertices}
    expected={(i*lengths[0],j*lengths[1],k*lengths[2]) for i in (0,1) for j in (0,1) for k in (0,1)}
    if local_vertices!=expected:
        return None
    local_box={'type':'box','min':(Q(0),Q(0),Q(0)),'max':tuple(lengths)}
    matrix=tuple(tuple(axes[column][row] for column in range(3)) for row in range(3))
    return local_box,matrix,origin,axes


def modify_box_edge(shape,s,params,kind):
    parts=shape.get('primitives',[])
    if len(parts)==1 and parts[0].get('type')=='affine_solid':
        # A rigidly placed/rotated box: select edges through world topology, map
        # them back to the local box edges, fillet locally and reapply the exact
        # rigid transform. The rounded result inherits affine_solid semantics.
        part=parts[0]
        source=part.get('source',{}).get('primitives',[])
        if part.get('determinant')!=1:
            unsupported('Placed-box fillet/chamfer currently requires a proper rotation affine box (determinant +1).')
        if len(source)!=1 or source[0].get('type')!='box':
            unsupported('Exact fillet/chamfer currently supports one box, directly or under a rigid placement.')
        base=source[0]
        matrix=part['matrix']; translation=part['translation']
        def map_point(point): return add(tuple(dot(row,point) for row in matrix),translation)
        world_line=lambda a,b: line(map_point(a),map_point(b))
        world_key=lambda a,b: hashlib.sha256(repr(json_exact(world_line(a,b))).encode()).hexdigest()[:24]
        local_by_world={}
        for a,b in box_edges(base):
            local_by_world[world_key(a,b)]=(a,b)
            local_by_world[world_key(b,a)]=(a,b)
        import native_topology
        native=native_topology.describe(shape,s['bodyId'])
        available={ident:edge for edge in native['edges'] for ident in (edge['key'],edge['id'])}
        selection=s.get('edgeIds',s.get('edgeKeys',[]))
        if not isinstance(selection,list) or not selection or any(not isinstance(key,str) for key in selection):
            raise ModelError('INVALID_REFERENCE','Select native line edges with edgeIds or edgeKeys.')
        local_pairs=[]
        for key in selection:
            edge=available.get(key)
            if edge is None: raise ModelError('EDGE_REFERENCE_LOST','Selected edge is absent.',edge=key)
            pair=local_by_world.get(edge['key'])
            if pair is None: raise ModelError('EDGE_REFERENCE_LOST','Selected edge is absent from the underlying local box.',edge=key)
            local_pairs.append(pair)
        if len(set(local_pairs))!=len(local_pairs):
            raise ModelError('INVALID_REFERENCE','Duplicate edge selection.')
        if any(a[0]!=b[0] or a[1]!=b[1] or a[2]==b[2] for a,b in local_pairs):
            raise ModelError('UNSUPPORTED_EDGE','Placed-box fillet/chamfer currently supports the local vertical (Z) edge set only.')
        local_keys=[hashlib.sha256(repr(json_exact(line(a,b))).encode()).hexdigest()[:24] for a,b in local_pairs]
        rounded=modify_box_edge(primitive(base),{**s,'edgeKeys':local_keys,'edgeIds':local_keys},params,kind)
        return affine.make(rounded,{'matrix':matrix,'translation':translation},params)
    if len(parts)==1 and parts[0].get('type')=='polyhedron':
        frame_data=_rigid_box_frame(parts[0])
        if frame_data is not None:
            base_local,matrix,origin,axes=frame_data
            import native_topology
            native=native_topology.describe(shape,s['bodyId'])
            available={ident:edge for edge in native['edges'] for ident in (edge['key'],edge['id'])}
            selection=s.get('edgeIds',s.get('edgeKeys',[]))
            if not isinstance(selection,list) or not selection or any(not isinstance(key,str) for key in selection):
                raise ModelError('INVALID_REFERENCE','Select native line edges with edgeIds or edgeKeys.')
            local_lookup={}
            for a,b in box_edges(base_local):
                for first,second in ((a,b),(b,a)):
                    local_lookup[hashlib.sha256(repr(json_exact(line(first,second))).encode()).hexdigest()[:24]]=(a,b)
            def local_point(point):
                return tuple(dot(sub(point,origin),axis) for axis in axes)
            local_pairs=[]
            for key in selection:
                edge=available.get(key)
                if edge is None:
                    raise ModelError('EDGE_REFERENCE_LOST','Selected edge is absent.',edge=key)
                curve=edge['geometry']
                if curve['type']!='line':
                    raise ModelError('EDGE_REFERENCE_LOST','Selected edge is not a straight box edge.',edge=key)
                mapped=line(local_point(curve['start']),local_point(curve['end']))
                lookup=hashlib.sha256(repr(json_exact(mapped)).encode()).hexdigest()[:24]
                pair=local_lookup.get(lookup)
                if pair is None:
                    raise ModelError('EDGE_REFERENCE_LOST','Selected edge is absent from the underlying rectangular box.',edge=key)
                if pair in local_pairs:
                    raise ModelError('INVALID_REFERENCE','Duplicate edge selection.')
                local_pairs.append(pair)
            local_keys=[hashlib.sha256(repr(json_exact(line(a,b))).encode()).hexdigest()[:24] for a,b in local_pairs]
            rounded=modify_box_edge(primitive(base_local),{**s,'edgeKeys':local_keys,'edgeIds':local_keys},params,kind)
            return affine.make(rounded,{'matrix':matrix,'translation':origin},params)
    if len(shape.get('primitives',[]))!=1 or shape['primitives'][0]['type']!='box':
        unsupported('Exact fillet/chamfer currently supports selected vertical edges of one axis-aligned box.')
    base=shape['primitives'][0]
    import native_topology
    native=native_topology.describe(shape,s['bodyId'])
    available={ident:edge for edge in native['edges'] for ident in (edge['key'],edge['id'])}
    selection=s.get('edgeIds',s.get('edgeKeys',[]))
    if not isinstance(selection,list) or not selection or any(not isinstance(key,str) for key in selection):
        raise ModelError('INVALID_REFERENCE','Select native line edges with edgeIds or edgeKeys.')
    selected=[]
    for key in selection:
        edge=available.get(key)
        if edge is None: raise ModelError('EDGE_REFERENCE_LOST','Selected edge is absent.',edge=key)
        if edge['id'] in {item['id'] for item in selected}: raise ModelError('INVALID_REFERENCE','Duplicate edge selection.')
        selected.append(edge)
    axes={next(i for i in range(3) if edge['curve']['start'][i]!=edge['curve']['end'][i]) for edge in selected}
    if len(axes)!=1: unsupported('Box edge fillets currently require a parallel edge set. Select one axis direction per feature.')
    axis=next(iter(axes))
    if axis!=2:
        order=((1,2,0) if axis==0 else (2,0,1))
        projected=box(tuple(base['min'][i] for i in order),tuple(base['max'][i] for i in order))
        keys=[]
        for edge in selected:
            curve=edge['curve']
            mapped=line(tuple(curve['start'][i] for i in order),tuple(curve['end'][i] for i in order))
            keys.append(hashlib.sha256(repr(json_exact(mapped)).encode()).hexdigest()[:24])
        rounded=modify_box_edge(primitive(projected),{**s,'edgeIds':keys,'edgeKeys':keys},params,kind)
        matrix=[[Q(int(order[j]==i)) for j in range(3)] for i in range(3)]
        return affine.make(rounded,{'matrix':matrix},{})
    s={**s,'edgeKeys':[edge['key'] for edge in selected]}
    keyname='radius' if kind=='fillet' else 'distance'; size=number(s[keyname],params)
    dims=sub(base['max'],base['min'])
    if size<=0 or size*2>=min(dims[0],dims[1]): raise ModelError('INVALID_PARAMETER',f'{keyname} must be positive and less than half the smaller box width.')
    edges=box_edges(base); keys=s.get('edgeKeys',[])
    if not keys or len(set(keys))!=len(keys): raise ModelError('INVALID_REFERENCE','Select unique vertical-edge keys from list_topology.')
    keyed={hashlib.sha256(repr(json_exact(line(a,b))).encode()).hexdigest()[:24]:(a,b) for a,b in edges}
    corners=[]
    for key in keys:
        pair=keyed.get(key)
        if pair is None: raise ModelError('EDGE_REFERENCE_LOST','Edge key is absent or ambiguous after the upstream edit.',edgeKey=key)
        a,b=pair
        if a[0]!=b[0] or a[1]!=b[1] or a[2]==b[2]:
            raise ModelError('UNSUPPORTED_EDGE','Only vertical box edges are supported by this exact operation.',edgeKey=key)
        corner=(a[0],a[1])
        if corner in corners: raise ModelError('INVALID_REFERENCE','Duplicate box corner selection.')
        corners.append(corner)
    return primitive({'type':'rounded_box','base':base,'corners':corners,'size':size,'mode':kind})


def straight_path(points, scales):
    """Reduce an exactly collinear, linearly scaled path to one straight segment.

    Returns (start, end, startScale, endScale) or None when the path is not a
    single straight segment with radius scales that are linear along it.
    """
    start, last = points[0], points[-1]
    direction = sub(last, start)
    squared = dot(direction, direction)
    if not squared:
        return None
    previous = Q(-1)
    for point, scale in zip(points, scales):
        offset = sub(point, start)
        if any(cross(offset, direction)):
            return None
        parameter = dot(offset, direction) / squared
        if not 0 <= parameter <= 1 or parameter <= previous:
            return None
        if scale != scales[0] * (1 - parameter) + scales[-1] * parameter:
            return None
        previous = parameter
    return start, last, scales[0], scales[-1]


def circular_sweep(frame, circle, points, scales):
    """Exact oblique sweep of one circle: a shear image of an analytic frustum.

    Cross-sections stay circles parallel to the sketch plane. A translation of
    the profile along a straight oblique path maps every right-frustum
    cross-section to the requested translated circle, so the result remains an
    exact analytic solid with exact classification, volume, moments, bounds,
    ray hits and display mesh. Off-axis path corners would require frame
    transport and are explicitly rejected.
    """
    reduced = straight_path(points, scales)
    if reduced is None:
        unsupported('A circular-profile sweep currently supports one exactly straight path segment with linearly '
                    'interpolated section scales. Split corners into separate sweeps or use a polygonal profile.')
    start, last, first_scale, last_scale = reduced
    displacement = sub(last, start)
    height = dot(displacement, frame['normal'])
    if not height:
        raise ModelError('ZERO_VOLUME_SWEEP_SEGMENT', 'The sweep segment must cross the fixed profile plane.')
    center = world(frame, circle['center'])
    first = add(center, sub(start, frame['origin']))
    final = add(center, sub(last, frame['origin']))
    if height < 0:
        first, final = final, first
        displacement = mul(displacement, -1)
        height = -height
        first_scale, last_scale = last_scale, first_scale
    normal = frame['normal']
    frustum = {'type': 'frustum', 'start': first, 'end': add(first, mul(normal, height)),
               'radius': circle['radius'] * first_scale, 'endRadius': circle['radius'] * last_scale,
               'innerRadius': Q(0), 'height': height, 'axis': normal,
               'xAxis': frame['xAxis'], 'yAxis': frame['yAxis']}
    # A(p) = projection_onto_sketch_plane(p) + (dot(normal,p-first)/height)*displacement
    # maps the source frustum cross-sections onto the swept circles. Its determinant
    # is dot(displacement,normal)/height = 1, so exact measures are preserved.
    matrix = tuple(tuple(Q(int(i == j)) - normal[i] * normal[j] + displacement[i] * normal[j] / height
                        for j in range(3)) for i in range(3))
    offset = dot(normal, first)
    translation = tuple(normal[i] * offset - displacement[i] * offset / height for i in range(3))
    return affine.make({'primitives': [frustum]}, {'matrix': matrix, 'translation': translation}, {})


def rigid_shape(shape, frame):
    """Map supported native primitives by a rigid orthonormal placement.

    Planar and axial primitives keep their exact analytic representation:
    boxes become transformed polyhedra, polyhedra/prisms map their defining
    points, and cylinders/frusta/cones keep radii and height while start/end and
    axis frames rotate. Other families fail closed.
    """
    axes = [frame[key] for key in ('xAxis', 'yAxis', 'normal')]
    def vector(value):
        return tuple(sum(axes[j][i] * value[j] for j in range(3)) for i in range(3))
    def point(value):
        mapped = vector(value)
        return add(mapped, frame['origin'])
    def mapped_frame(value):
        return {'origin': point(value['origin']),
                **{key: vector(value[key]) for key in ('xAxis', 'yAxis', 'normal')}}
    transformed = []
    for part in shape['primitives']:
        kind = part['type']
        if kind == 'box':
            faces = [[point(vertex) for vertex in quad] for quad, _ in exterior_box_faces([part])]
            transformed.append(ph.make(faces))
        elif kind == 'polyhedron':
            transformed.append(ph.make([[point(vertex) for vertex in face] for face in part['faces']]))
        elif kind == 'prism':
            transformed.append({**part, 'frame': mapped_frame(part['frame'])})
        elif kind in ('cylinder', 'frustum', 'cone'):
            transformed.append({**part, 'start': point(part['start']), 'end': point(part['end']),
                                **{key: vector(part[key]) for key in ('axis', 'xAxis', 'yAxis')}})
        else:
            unsupported(f'Rigid STEP export transformation does not support primitive {kind!r}.')
    return {'primitives': transformed}


def feature(kind,s,nodes,params):
    if kind=='rounded_box': return {'primitives':[rounded_box.make(s,params)]}
    def get(key,component):
        node=nodes.get(s[key],{})
        if component not in node: raise ModelError('INVALID_REFERENCE',f'{key} has no {component}.')
        return node
    n=lambda k:number(s[k],params)
    if kind=='polygon_prism':
        from sketch import BASE,framespec
        reference=s.get('planeId','XY')
        frame=framespec(s['placement'],params) if 'placement' in s else (BASE.get(reference) or nodes.get(reference,{}).get('frame'))
        if frame is None: raise ModelError('INVALID_REFERENCE','Select a datum plane or explicit placement.')
        if 'placement' in s and 'planeId' in s: raise ModelError('INVALID_PARAMETER','Supply planeId or placement.')
        loops=s.get('loops')
        if not isinstance(loops,list): raise ModelError('INVALID_PROFILE','loops must be outer polygon followed by hole polygons.')
        polygons=[[v(point,2,params) for point in loop] for loop in loops]
        if ('distance' in s)==('displacement' in s): raise ModelError('INVALID_PARAMETER','Supply exactly one of distance or displacement.')
        delta=v(s['displacement'],3,params) if 'displacement' in s else mul(frame['normal'],n('distance'))
        return polygon_solid.make(frame,polygons,delta,number(s.get('topScale',1),params),v(s.get('scaleOrigin',[0,0]),2,params))
    if kind=='bridge_surfaces':
        return surface_bridge.bridge(get('firstSurfaceId','shape')['shape'],get('secondSurfaceId','shape')['shape'],s,params)
    if kind=='split_body':
        from sketch import BASE,framespec
        source=get('bodyId','shape')['shape']['primitives']
        if 'toolId' in s:
            if 'plane' in s:
                raise ModelError('INVALID_PARAMETER','Supply either plane or toolId for split_body, not both.',path='toolId')
            side=s.get('keep')
            if side not in ('inside','outside'):
                raise ModelError('INVALID_PARAMETER','keep must be inside or outside when split_body uses toolId.',path='keep')
            tool=get('toolId','shape')['shape']['primitives']
            if any(part['type'] not in ('box','polyhedron','prism') for part in source+tool):
                unsupported('Exact body splitting currently supports planar cell solids; curved or CSG cutters need an exposed B-rep.')
            source_cells=[cell for part in source for cell in ph.from_primitive(part)]
            tool_cells=[cell for part in tool for cell in ph.from_primitive(part)]
            result=ph.boolean('intersect' if side=='inside' else 'subtract',source_cells,tool_cells)
            if not result: raise ModelError('NO_SOLID','The cutting body leaves no volume on the selected side.')
            return {'primitives':result}
        reference=s['plane']
        frame=(BASE.get(reference) or nodes.get(reference,{}).get('frame')) if isinstance(reference,str) else framespec(reference,params)
        if frame is None: raise ModelError('INVALID_REFERENCE','Select an existing datum plane.')
        side=s.get('keep','negative')
        if side not in ('positive','negative'): raise ModelError('INVALID_PARAMETER','keep must be positive or negative.')
        normal=mul(frame['normal'],-1) if side=='positive' else frame['normal']
        offset=dot(normal,frame['origin'])
        if any(part['type'] not in ('box','polyhedron','prism') for part in source):
            unsupported('Exact plane splitting currently supports planar cell solids; general CSG or curved solids need an exposed B-rep.')
        cells=[cell for part in source for cell in ph.from_primitive(part)]
        result=[clipped for cell in cells if (clipped:=ph.clip(cell,normal,offset)) is not None]
        if not result: raise ModelError('NO_SOLID','The selected plane side contains no volume.')
        return {'primitives':result}
    if kind=='shell_profile':
        sk=get('sketchId','solved')
        loops=profile(sk,s.get('loops'))
        if any(edge['type']!='line' for loop in loops for edge in loop):
            unsupported('Exact open-top shell_profile currently accepts straight polygon loops.')
        profiles=[prism.profile_polygon(loop) for loop in loops]
        return polygon_solid.hollow(sk['frame'],profiles,v(s['displacement'],3,params),n('wall'),number(s.get('topScale',1),params),v(s.get('scaleOrigin',[0,0]),2,params))
    if kind=='shell_body':
        from math import isqrt
        source=get('bodyId','shape')['shape']['primitives']
        if len(source)!=1 or source[0]['type'] not in ('box','polyhedron','prism'):
            unsupported('Exact planar shelling currently requires a single convex box, polyhedron or straight-sided prism.')
        thickness=n('thickness')
        if thickness<=0: raise ModelError('INVALID_PARAMETER','thickness must be positive.')
        part=source[0]
        if part['type']=='prism':
            boundary=ph.boundary(ph.from_primitive(part))
            try:
                outer=ph.make(boundary)
            except ModelError as error:
                if error.code=='UNSUPPORTED_EXACT_OPERATION':
                    unsupported('Exact prism shelling currently requires a convex straight-sided prism: '+str(error))
                raise
        else:
            outer=ph.from_primitive(part)[0]
        inner=outer
        for face in outer['faces']:
            normal,offset=ph.plane(face); squared=dot(normal,normal)
            numerator,denominator=isqrt(squared.numerator),isqrt(squared.denominator)
            if numerator*numerator!=squared.numerator or denominator*denominator!=squared.denominator:
                unsupported('Shell face normal needs exact algebraic coordinates for this wall thickness.')
            inner=ph.clip(inner,normal,offset-thickness*Q(numerator,denominator))
            if inner is None: raise ModelError('NO_CAVITY','Wall thickness removes the entire interior.')
        result=ph.difference(outer,inner)
        if not result: raise ModelError('NO_SOLID','Shelling produced no wall volume.')
        return {'primitives':result}
    if kind=='transform_geometry':
        s=affine.resolve_spec(s,nodes,params)
        source=get('sourceId','shape')['shape']
        if all(part['type']=='exact_surface' for part in source['primitives']):
            return affine.transform_surface(source,s,params)
        return affine.make(source,s,params)
    if kind in ('linear_pattern','mirror'):
        source=get('bodyId','shape')['shape']['primitives']
        if kind=='linear_pattern':
            count=n('count'); step=v(s['step'],3,params)
            if count.denominator!=1 or not 2<=count<=64 or not any(step):
                raise ModelError('INVALID_PARAMETER','Use integer count 2..64 and a nonzero step.')
            if any(p['type'] not in ('box','polyhedron','prism') for p in source): unsupported('Exact linear patterns currently require planar cell solids; curved union patterns are not available.')
            result=list(source)
            for i in range(1,int(count)):
                d=mul(step,i); more=[transform_primitive(p,lambda x:add(x,d),lambda x:x) for p in source]
                if all(p['type']=='box' for p in result+more):
                    result=boolean_boxes('union',result,more)
                else:
                    lhs=[cell for part in result for cell in ph.from_primitive(part)]
                    rhs=[cell for part in more for cell in ph.from_primitive(part)]
                    result=ph.boolean('union',lhs,rhs)
                    if len(result)>ph.MAX_CELLS: raise ModelError('MODEL_LIMIT','Linear pattern union exceeds the convex-cell budget.')
            return {'primitives':result}
        from sketch import BASE
        f=BASE.get(s['planeId']) or nodes.get(s['planeId'],{}).get('frame')
        if f is None or 'solved' in nodes.get(s['planeId'],{}): raise ModelError('INVALID_REFERENCE','Specify an existing datum plane.')
        axis=f['normal']; origin=f['origin']
        matrix=[[Q(int(i==j))-2*axis[i]*axis[j] for j in range(3)] for i in range(3)]
        transform={'matrix':matrix,'translation':mul(axis,2*dot(origin,axis))}
        shape={'primitives':source}
        if all(p['type']=='exact_surface' for p in source):
            return affine.transform_surface(shape,transform,params)
        return affine.make(shape,transform,params)
    if kind=='chamfer':
        shape=get('bodyId','shape')['shape']
        parts=shape.get('primitives',[])
        if len(parts)==1 and parts[0].get('type')=='affine_solid':
            return modify_box_edge(shape,s,params,kind)
        import planar_chamfer
        return planar_chamfer.make(shape,s,params)
    if kind=='fillet':
        return modify_box_edge(get('bodyId','shape')['shape'],s,params,kind)
    if kind=='capsule': return primitive(capsule.make(s,params))
    if kind=='cone': return primitive(cone.make(s,params))
    if kind=='ellipsoid': return primitive(ellipsoid.make(s,params))
    if kind=='bezier_surface':
        return {'primitives':[{'type':'exact_surface','surface':surface.surface(s,params)}]}
    if kind in ('fill_shell','cap_shell'):
        return surface_ops.fill_shell(get('shellId','shape')['shape'],cap=kind=='cap_shell')
    if kind=='reverse_surface': return surface_ops.reverse(get('surfaceId','shape')['shape'])
    if kind=='offset_surface': return surface_ops.offset(get('surfaceId','shape')['shape'],s,params)
    if kind=='trim_surface':
        source=get('surfaceId','shape')['shape']
        if 'plane' in s and 'planeId' in s:
            raise ModelError('INVALID_PARAMETER','Supply plane or planeId, not both.',path='plane')
        reference=s.get('plane',s.get('planeId'))
        if reference is not None:
            from sketch import BASE,framespec
            if isinstance(reference,str):
                frame=BASE.get(reference) or nodes.get(reference,{}).get('frame')
                if frame is None:
                    raise ModelError('INVALID_REFERENCE','Select an active datum plane or supply an explicit plane frame.',path='plane')
            else:
                frame=framespec(reference,params)
            return surface_ops.trim(source,{**s,'planeFrame':frame},params)
        return surface_ops.trim(source,s,params)
    if kind in ('thicken','surface_extrude'):
        return surface_ops.thicken(get('surfaceId','shape')['shape'],s,params)
    if kind=='sew_surfaces':
        ids=s['surfaceIds']
        if not isinstance(ids,list) or not 2<=len(ids)<=128 or len(set(ids))!=len(ids): raise ModelError('INVALID_REFERENCE','Select 2..128 distinct patches.')
        shapes=[]
        for fid in ids:
            shape=nodes.get(fid,{}).get('shape')
            if shape is None: raise ModelError('INVALID_REFERENCE','Sewing requires existing exact patches.')
            shapes.append(shape)
        return surface_ops.sew(shapes,s)
    if kind=='extrude':
        sk=get('sketchId','solved')
        if 'displacement' in s or 'topScale' in s:
            loops=profile(sk,s.get('loops'))
            if any(edge['type']!='line' for loop in loops for edge in loop):
                unsupported('Oblique/tapered extrusion currently uses closed polygonal loops.')
            if 'displacement' in s and 'distance' in s: raise ModelError('INVALID_PARAMETER','Supply distance or displacement, not both.')
            delta=v(s['displacement'],3,params) if 'displacement' in s else mul(sk['frame']['normal'],n('distance'))
            return polygon_solid.make(sk['frame'],[prism.profile_polygon(loop) for loop in loops],delta,number(s.get('topScale',1),params),v(s.get('scaleOrigin',[0,0]),2,params))
        return extrude(sk,s.get('loops'),n('distance'))
    if kind=='sweep':
        sk=get('sketchId','solved'); f=sk['frame']
        if 'pathPoints' in s:
            points=s['pathPoints']
            if not isinstance(points,list) or not 2<=len(points)<=128:
                raise ModelError('INVALID_PATH','pathPoints must contain 2..128 exact world points.',path='pathPoints')
            points=[v(point,3,params) for point in points]
        elif 'curveId' in s:
            curve=get('curveId','curve')['curve']
            curve_direction=sub(curve['end'],curve['start']); curve_length2=dot(curve_direction,curve_direction)
            if not curve_length2 or any(any(cross(sub(point,curve['start']),curve_direction))
                   or not 0<=dot(sub(point,curve['start']),curve_direction)<=curve_length2
                   for point in curve['controlPoints']):
                unsupported('A spatial-curve sweep path must be exactly contained in its endpoint segment. Supply explicit pathPoints otherwise.')
            points=[curve['start'],curve['end']]
        else:
            path=s.get('path')
            if not isinstance(path,list) or not 1<=len(path)<=127 or any(not isinstance(item,dict) or item.get('type')!='line' for item in path):
                unsupported('Exact sweep accepts pathPoints or an ordered sequence of 1..127 straight line segments.')
            points=[v(path[0]['start'],3,params)]+[v(item['end'],3,params) for item in path]
            if any(v(item['start'],3,params)!=points[index] for index,item in enumerate(path)):
                raise ModelError('DISCONNECTED_PATH','Each sweep line must start at the previous segment end.')
        if len(set(points))!=len(points): raise ModelError('INVALID_PATH','Repeated path points create a zero-length or closed path; split closed sweeps into explicit features.')
        if any(key in s for key in ('radii','radiusLaw','twist','twistLaw')):
            unsupported('Variable radius and twist sweep laws remain unsupported.')
        section_scales=s.get('sectionScales',[1]*len(points))
        if not isinstance(section_scales,list) or len(section_scales)!=len(points):
            raise ModelError('INVALID_PARAMETER','sectionScales must have one positive value per path point.',path='sectionScales')
        section_scales=[number(value,params) for value in section_scales]
        if any(scale<=0 for scale in section_scales): raise ModelError('INVALID_PARAMETER','section scales must be positive.',path='sectionScales')
        loops=profile(sk,s.get('loops'))
        if len(loops)==1 and len(loops[0])==1 and loops[0][0]['type']=='circle':
            return circular_sweep(f,loops[0][0],points,section_scales)
        if any(edge['type']!='line' for loop in loops for edge in loop):
            unsupported('Piecewise exact sweeps currently use polygonal closed profiles, including concavity and holes, '
                        'or one circle on an exactly straight path.')
        profiles=[[prism.profile_polygon(loop) for loop in loops]]
        scale_origin=v(s.get('scaleOrigin',[0,0]),2,params)
        pieces=[]
        for index,(start,end) in enumerate(zip(points,points[1:])):
            displacement=sub(end,start)
            if not dot(displacement,f['normal']):
                raise ModelError('ZERO_VOLUME_SWEEP_SEGMENT','Each straight segment must cross the fixed profile plane. Supply a transported profile frame to sweep around this path corner.',segmentIndex=index)
            current_scale,next_scale=section_scales[index:index+2]
            local_loops=[[add(scale_origin,mul(sub(point,scale_origin),current_scale)) for point in loop]
                         for loop in profiles[0]]
            frame={**f,'origin':add(f['origin'],sub(start,f['origin']))}
            segment=polygon_solid.make(frame,local_loops,displacement,next_scale/current_scale,scale_origin)['primitives']
            pieces=segment if not pieces else ph.boolean('union',pieces,segment)
            if len(pieces)>ph.MAX_CELLS: raise ModelError('MODEL_LIMIT','Piecewise sweep exceeds the convex-cell budget.')
        return {'primitives':pieces}
    if kind=='loft':
        sections=s['sections']
        if not isinstance(sections,list) or not 2<=len(sections)<=64 or any(not isinstance(section,dict) for section in sections):
            raise ModelError('INVALID_LOFT','sections must contain 2..64 section objects.',path='sections')
        if any(key in s for key in ('guides','guideIds','guideCurves','guideCurveIds')): return primitive(parallel_loft.make(s,nodes,params))
        polygon_sections=[]
        polygon_ok=not any('scale' in section for section in sections)
        if polygon_ok:
            for section in sections:
                sk=nodes.get(section.get('sketchId'),{})
                if 'solved' not in sk:
                    polygon_ok=False; break
                loops=profile(sk,section.get('loops'))
                if len(loops)!=1 or not loops[0] or any(edge['type']!='line' for edge in loops[0]):
                    polygon_ok=False; break
                try:
                    polygon=prism.profile_polygon(loops[0])
                except ModelError:
                    polygon_ok=False; break
                polygon_sections.append((sk['frame'],polygon))
        if polygon_ok and len(polygon_sections)==len(sections):
            import polygon_loft
            return primitive(polygon_loft.make(polygon_sections))
        if len(sections)!=2 or any('scale' in section for section in sections): return primitive(parallel_loft.make(s,nodes,params))
        cut=[]
        for section in sections:
            sk=nodes.get(section['sketchId'],{})
            if 'solved' not in sk: raise ModelError('INVALID_REFERENCE','Loft requires sketches.')
            loops=profile(sk,section.get('loops'))
            if len(loops)!=1 or len(loops[0])!=1 or loops[0][0]['type']!='circle': unsupported('Exact loft requires one circle per section.')
            e=loops[0][0]; f=sk['frame']; cut.append((world(f,e['center']),e['radius'],f))
        (a,r,f),(b,R,g)=cut; d=sub(b,a); h=dot(d,f['normal'])
        if not h or d!=mul(f['normal'],h) or any(cross(f['normal'],g['normal'])): return primitive(parallel_loft.make(s,nodes,params))
        if h<0: a,b,r,R,h=b,a,R,r,-h
        typ='cylinder' if r==R else 'frustum'
        return primitive({'type':typ,'start':a,'end':b,'radius':r,'endRadius':R,'innerRadius':Q(0),'height':h,**{k:f[k] for k in ('xAxis','yAxis')},'axis':f['normal']})
    if kind=='revolve':
        sk=get('sketchId','solved'); f=sk['frame']; loops=profile(sk,s.get('loops'))
        if loops and all(edge['type']=='line' for loop in loops for edge in loop):
            return primitive(polygon_revolve.make(f,loops,s,params))
        if len(loops)!=1 or len(loops[0])!=1 or loops[0][0]['type']!='circle':
            unsupported('Revolve accepts polygonal full-turn meridians or one off-axis circle.')
        e=loops[0][0]; a=v(s['axisOrigin'],3,params); d=planar_unit_direction(f,s['axisDirection'],params,path='spec.axisDirection'); center=world(f,e['center']); r=e['radius']
        if dot(sub(a,f['origin']),f['normal']): unsupported('Revolution axis must lie in the sketch plane.')
        o=add(a,mul(d,dot(sub(center,a),d)/dot(d,d))); offset=sub(center,o); R2=dot(offset,offset)
        angle=number(s.get('angle',360),params)
        if abs(angle)==360 and 'sweepCos' not in s and 'sweepSin' not in s:
            if R2<=r*r: unsupported('Exact revolve requires the profile circle to be strictly away from the rotation axis.')
            return primitive({'type':'torus','center':o,'axisDirection':d,'radialDirection':offset,'majorRadiusSquared':R2,'minorRadius':r})
        return primitive(torus_sector.make(o,d,offset,r,angle,params,s.get('sweepCos'),s.get('sweepSin'),s.get('sweepDirection',1)))
    if kind=='boolean':
        left=get('targetId','shape')['shape']['primitives']; right=get('toolId','shape')['shape']['primitives']; op=s['operation']
        if op not in ('union','subtract','intersect'): raise ModelError('INVALID_FEATURE','Unknown boolean operation.')
        if all(p['type']=='graph_solid' for p in left+right):
            result=surface_ops.graph_boolean(op,left,right)
            if not result: raise ModelError('NO_SOLID','Boolean result has no volume.')
            return {'primitives':result}
        if all(p['type']=='box' for p in left+right):
            out=boolean_boxes(op,left,right)
            if not out: raise ModelError('NO_SOLID','Boolean result has no volume.')
            return {'primitives':out}
        if op=='subtract' and len(left)==len(right)==1 and left[0]['type']==right[0]['type']=='cylinder':
            a,b=left[0],right[0]
            if all(a[k]==b[k] for k in ('start','end','axis')) and not b['innerRadius'] and a['innerRadius']<b['radius']<a['radius']:
                return primitive(dict(a,innerRadius=b['radius']))
        if all(p['type'] in ('polyhedron','prism','box') for p in left+right):
            lhs=[q for p in left for q in ph.from_primitive(p)]; rhs=[q for p in right for q in ph.from_primitive(p)]
            result=ph.boolean(op,lhs,rhs)
            if not result: raise ModelError('NO_SOLID','Boolean result has no volume.')
            return {'primitives':result}
        # General fallback: an exact CSG solid. Classification, enclosure bounds
        # and presentation remain available; exact closed-form mass properties
        # stay explicitly unsupported until an exposed-boundary B-rep exists.
        import csg
        return csg.make(op,get('targetId','shape')['shape'],get('toolId','shape')['shape'])
    unsupported(f'{kind} does not yet have a zero-tolerance construction.')


def contains(p,point):
    if p['type']=='csg':
        import csg
        return csg.contains(p,point)
    if p['type']=='polygon_revolve': return polygon_revolve.contains(p,point)
    if p['type']=='torus_sector': return torus_sector.contains(p,point)
    if p['type']=='parallel_loft': return parallel_loft.contains(p,point)
    if p['type']=='elliptic_rounded_box': return rounded_box.contains(p,point)
    if p['type']=='capsule': return capsule.contains(p,point)
    if p['type']=='affine_solid': return affine.contains(p,point)
    if p['type']=='ellipsoid': return ellipsoid.contains(p,point)
    if p['type']=='curve_prism': return curve_solid.contains(p,point)
    if p['type']=='polyhedron': return ph.contains(p,point)
    if p['type']=='graph_solid': return surface_ops.graph_contains(p,point)
    if p['type']=='surface_shell': unsupported('An unfilled shell cannot be classified as a solid volume.')
    if p['type']=='rounded_box':
        b=p['base']; x,y,z=point
        if any(k<a or k>d for k,a,d in zip(point,b['min'],b['max'])): return 'outside'
        boundary=any(coordinate in (lo,hi) for coordinate,lo,hi in zip(point,b['min'],b['max']))
        for cx,cy in p['corners']:
            dx=(x-cx) if cx==b['min'][0] else (cx-x)
            dy=(y-cy) if cy==b['min'][1] else (cy-y)
            r=p['size']
            if 0<=dx<r and 0<=dy<r:
                residual=dx+dy-r if p['mode']=='chamfer' else r*r-(dx-r)**2-(dy-r)**2
                if residual<0: return 'outside'
                boundary=boundary or residual==0
        return 'boundary' if boundary else 'inside'
    if p['type'] in ('exact_surface','exact_surface_solid'): unsupported('A zero-thickness surface has no inside volume.')
    if p['type']=='prism': return prism.contains(p,point)
    if p['type']=='box':
        loc=[-1 if x<a or x>b else 0 if x==a or x==b else 1 for x,a,b in zip(point,p['min'],p['max'])]
        return 'outside' if -1 in loc else 'boundary' if 0 in loc else 'inside'
    if p['type']=='torus':
        d=sub(point,p['center']); axis=p['axisDirection']; h2=dot(d,axis)**2/dot(axis,axis); rho2=dot(d,d)-h2; R2=p['majorRadiusSquared']; r2=p['minorRadius']**2
        q=rho2+h2+R2-r2; sign=q*q-4*rho2*R2
        return 'inside' if sign<0 else 'boundary' if sign==0 else 'outside'
    h=dot(sub(point,p['start']),p['axis']); r=sub(sub(point,p['start']),mul(p['axis'],h)); r2=dot(r,r)
    radius=p['radius'] if p['type']=='cylinder' else p['radius']+(p['endRadius']-p['radius'])*h/p['height']
    R,r=radius**2,p['innerRadius']**2
    if h<0 or h>p['height'] or r2>R or r2<r: return 'outside'
    return 'boundary' if h in (0,p['height']) or r2==R or (r and r2==r) else 'inside'


def union_box_point(shapes,p):
    if not shapes: return 'outside'
    states=[contains(k,p) for k in shapes]
    if 'inside' in states: return 'inside'
    if 'boundary' not in states: return 'outside'
    if all(k['type'] in ('polyhedron','box','prism') for k in shapes) and any(k['type']!='box' for k in shapes):
        if sum(x=='boundary' for x in states)==1: return 'boundary'
        parts=[q for shape in shapes for q in ph.from_primitive(shape)]
        for face in ph.boundary(parts):
            n,w=ph.plane(face)
            if dot(n,p)!=w: continue
            if all(dot(cross(sub(b,a),sub(p,a)),n)>=0 for a,b in zip(face,face[1:]+face[:1])): return 'boundary'
        return 'inside'
    if any(k['type']!='box' for k in shapes):
        if sum(x=='boundary' for x in states)>1: unsupported('Combined boundary classification for coincident curved solids is not implemented.')
        return 'boundary'
    # Each open octant incident to p must be covered for p to be in the union interior.
    for signs in itertools.product((-1,1),repeat=3):
        if not any(state!='outside' and all((x>lo if d<0 else x<hi) for x,lo,hi,d in zip(p,k['min'],k['max'],signs)) for k,state in zip(shapes,states)):
            return 'boundary'
    return 'inside'


def box_volume(b): return math.prod(sub(b['max'],b['min']))

def clip(p,b):
    lo=tuple(map(max,zip(p['min'],b['min']))); hi=tuple(map(min,zip(p['max'],b['max'])))
    if any(a>b for a,b in zip(lo,hi)): return 'empty',None
    if any(a==b for a,b in zip(lo,hi)): return 'touching',None
    return 'overlap',box(lo,hi)


def space_cylinder(c,b):
    ax=axis_index(c['axis'])
    if ax is None: unsupported('Box occupancy for oblique cylinders is not implemented.')
    i,j=[k for k in range(3) if k!=ax]; center=c['start']; lo,hi=sorted((center[ax],c['end'][ax]))
    x,y=max(lo,b['min'][ax]),min(hi,b['max'][ax]); R=c['radius']**2; r=c['innerRadius']**2
    nearest=sum(max(b['min'][k]-center[k],center[k]-b['max'][k],0)**2 for k in (i,j))
    farthest=sum(max(abs(b['min'][k]-center[k]),abs(b['max'][k]-center[k]))**2 for k in (i,j))
    if x>y or nearest>R or farthest<r: return 'empty',None
    if x==y or nearest==R or (r and farthest==r): return 'touching',None
    if nearest>=r and farthest<=R:
        lo,hi=list(b['min']),list(b['max']); lo[ax],hi[ax]=x,y
        return 'overlap',box(tuple(lo),tuple(hi))
    unsupported('Exact curved clipping volume is unavailable for this box; query points or select an axis-aligned box body.')


def space(a,bodies):
    if 'point' in a and 'min' not in a and 'max' not in a:
        p=v(a['point'],3,{}); hits=[{'bodyId':k,'state':s} for k,b in bodies.items() if (s:=union_box_point(b['primitives'],p))!='outside']
        return {'state':union_box_point([p for b in bodies.values() for p in b['primitives']],p),'hits':hits}
    if 'point' in a or 'min' not in a or 'max' not in a: raise ModelError('INVALID_QUERY','Use point or min/max.')
    b=box(v(a['min'],3,{}),v(a['max'],3,{})); V=box_volume(b)
    if any(x>=y for x,y in zip(b['min'],b['max'])): raise ModelError('INVALID_QUERY','Box limits must be strictly increasing.')
    if any(q['type'] not in ('box','cylinder','polyhedron','prism') for shape in bodies.values() for q in shape['primitives']):
        unsupported('Exact box occupancy is not implemented for this solid family; use a point query or select supported bodies.')
    if any(q['type'] in ('polyhedron','prism') for shape in bodies.values() for q in shape['primitives']):
        query=ph.from_primitive(b)[0]; hits=[]; occupied=[]
        for key,shape in bodies.items():
            polys=[q for p in shape['primitives'] for q in ph.from_primitive(p)]
            pieces=ph.boolean('intersect',polys,[query]); hit_volume=sum(ph.volume(q) for q in pieces)
            if pieces: occupied=ph.boolean('union',occupied,pieces)
            touched=not pieces and any(ph.contact(q,query)=='touching' for q in polys)
            if hit_volume or touched: hits.append({'bodyId':key,'state':'overlap' if hit_volume else 'touching','volumeMm3':hit_volume})
        volume=sum(ph.volume(q) for q in occupied)
        return {'state':'full' if volume==V else 'partial' if volume else 'touching' if hits else 'empty','hits':hits,'occupiedVolumeMm3':volume,'boxVolumeMm3':V}
    union=[]; hits=[]
    for key,shape in bodies.items():
        added=[]; touch=False
        for p in shape['primitives']:
            if p['type'] not in ('box','cylinder'): unsupported('Exact box occupancy for this curved solid is not implemented.')
            state,part=clip(p,b) if p['type']=='box' else space_cylinder(p,b)
            if part: added.append(part)
            if state=='touching': touch=True
        if added: union=added if not union else boolean_boxes('union',union,added)
        if added or touch: hits.append({'bodyId':key,'state':'overlap' if added else 'touching','volumeMm3':sum(map(box_volume,added))})
    occupied=sum(map(box_volume,union)); return {'state':'full' if occupied==V else 'partial' if occupied else 'touching' if hits else 'empty','hits':hits,'occupiedVolumeMm3':occupied,'boxVolumeMm3':V}


def exterior_box_faces(parts):
    # Boolean box cells share the same coordinate grid. Coincident interior faces cancel exactly.
    faces={}
    for p in parts:
        x,y,z=p['min']; X,Y,Z=p['max']; a,b,c,d=(x,y,z),(X,y,z),(X,Y,z),(x,Y,z); e,f,g,h=(x,y,Z),(X,y,Z),(X,Y,Z),(x,Y,Z)
        for quad, area in [((a,d,c,b),(X-x)*(Y-y)),((e,f,g,h),(X-x)*(Y-y)),((a,b,f,e),(X-x)*(Z-z)),((b,c,g,f),(Y-y)*(Z-z)),((c,d,h,g),(X-x)*(Z-z)),((d,a,e,h),(Y-y)*(Z-z))]:
            key=tuple(sorted(quad))
            if key in faces: del faces[key]
            else: faces[key]=(quad,area)
    return faces.values()


def box_edges(p):
    result=[]
    for axis in range(3):
        j,k=[i for i in range(3) if i!=axis]
        for v,w in itertools.product((0,1),repeat=2):
            a=list(p['min']); a[j]=p['max' if v else 'min'][j]; a[k]=p['max' if w else 'min'][k]; b=a.copy(); b[axis]=p['max'][axis]; result.append((tuple(a),tuple(b)))
    return result


def line(a,b): return {'type':'line','start':a,'end':b}


def circles(p):
    for cap,c in enumerate((p['start'],p['end'])):
        for r in ((p['endRadius'] if cap and p['type']=='frustum' else p['radius']),p['innerRadius']):
            if r: yield {'type':'circle','center':c,'radius':r,'xAxis':p['xAxis'],'yAxis':p['yAxis'],'normal':p['axis']}


def point_minmax(points): return tuple(map(min,zip(*points))),tuple(map(max,zip(*points)))

def measure(shape):
    if shape['primitives'][0]['type'] in ('exact_surface','surface_shell'): unsupported('Surface/shell geometry has no enclosed solid volume. Use thicken or sew_surfaces(asSolid=true).')
    parts=shape['primitives']; p=parts[0]
    if p['type']=='csg':
        import csg
        return csg.measure(p)
    if len(parts)==1 and p['type']=='polygon_revolve': return polygon_revolve.measure(p)
    if all(q['type']=='graph_solid' for q in parts):
        # Repeated Boolean operations retain disjoint vertical intervals.
        # Normalize the union before summing moments to avoid double counting.
        merged=[parts[0]]
        for part in parts[1:]:
            merged=surface_ops.graph_boolean('union',merged,[part])
        measured=[surface_ops.graph_measure(q) for q in merged]
        if len(measured)==1:
            return measured[0]
        volume=sum(m['volumeMm3'] for m in measured)
        first=[sum(m['volumeMm3']*m['centroid'][i] for m in measured) for i in range(3)]
        second=[[sum(m['secondMoment'][i][j] for m in measured) for j in range(3)] for i in range(3)]
        tensors=mass_properties.from_local_moments((Q(0),)*3,affine.IDENTITY,volume,first,second)
        from exact_expr import add as scalar_add
        return {**tensors,'geometryKind':'solid','solidRepresentation':'exact_polynomial_graph_extrusion',
                'volumeMm3':volume,'areaMm2':scalar_add(*(m['areaMm2'] for m in measured)),
                'massPropertyRepresentation':'exact_closed_form'}
    if p['type']=='torus_sector': return torus_sector.measure(p)
    if p['type']=='parallel_loft': return parallel_loft.measure(p)
    if p['type']=='elliptic_rounded_box': return rounded_box.measure(p)
    if p['type']=='capsule': return capsule.measure(p)
    if p['type']=='affine_solid': return affine.measure(p)
    if p['type']=='ellipsoid': return ellipsoid.measure(p)
    if p['type']=='curve_prism': return curve_solid.measure(p)
    if all(q['type']=='polyhedron' for q in parts):
        return ph.measure({'faces':ph.boundary(parts)})
    if p['type']=='prism': return prism.measure(p)
    if p['type']=='torus':
        from exact_expr import multiply

        r=p['minorRadius']; R2=p['majorRadiusSquared']
        volume={'piPower':2,'factor':2*r*r,'sqrt':R2}
        axis=p['axisDirection']; axis_squared=dot(axis,axis)
        # Disk moments weighted by cylindrical radius give the radial and
        # axial second moments about the torus center, per unit volume.
        radial=R2/2+3*r*r/8
        axial=r*r/4
        second=[[multiply(volume, radial*int(i==j)+(axial-radial)*axis[i]*axis[j]/axis_squared)
                 for j in range(3)] for i in range(3)]
        tensors=mass_properties.from_local_moments(
            p['center'],affine.IDENTITY,volume,[Q(0)]*3,second)
        return {**tensors,'volumeMm3':volume,
                'areaMm2':{'piPower':2,'factor':4*r,'sqrt':R2},
                'bounds':affine._primitive_bounds(p,affine.IDENTITY,(Q(0),)*3),
                'geometryKind':'solid','solidRepresentation':'exact_analytic_torus',
                'massPropertyRepresentation':'exact_closed_form'}
    if p['type']=='frustum':
        r,R,h=p['radius'],p['endRadius'],p['height']; sum2=r*r+r*R+R*R
        volume=h*sum2/3
        center_z=h*(r*r+2*r*R+3*R*R)/(4*sum2)
        centroid=add(p['start'],mul(p['axis'],center_z))
        slope=(R-r)/h
        axial_second=r*r*h**3/3+r*slope*h**4/2+slope*slope*h**5/5-volume*center_z**2
        radial=sum(Q(math.comb(4,k))*r**(4-k)*slope**k*h**(k+1)/(4*(k+1)) for k in range(5))
        tensors=mass_properties.axial(centroid,p['axis'],volume,radial,axial_second)
        return {**tensors,'volumeMm3':{'piFactor':volume},'areaMm2':{'piFactor':r*r+R*R,'plus':{'piFactor':r+R,'sqrt':h*h+(R-r)**2}},
                'centroid':centroid,'bounds':cone.bounds(p)}
    if p['type']=='cylinder':
        r,i,h=p['radius'],p['innerRadius'],p['height']; result={'volumeMm3':{'piFactor':(r*r-i*i)*h},'areaMm2':{'piFactor':2*(r*r-i*i)+2*(r+i)*h},
            'centroid':mul(add(p['start'],p['end']),Q(1,2)),'lengthMm':{'piFactor':4*(r+i)}}
        result.update(mass_properties.axial(result['centroid'],p['axis'],(r*r-i*i)*h,h*(r**4-i**4)/4,(r*r-i*i)*h**3/12))
        result['bounds']=cone.bounds(p)
        a=axis_index(p['axis'])
        if a is not None:
            lo,hi=point_minmax([p['start'],p['end']]); d=tuple(r if j!=a else 0 for j in range(3)); result['bounds']=box(sub(lo,d),add(hi,d))
        return result
    if p['type']=='rounded_box':
        b=p['base']; a,bx,cz=sub(b['max'],b['min']); r=p['size']; n=len(p['corners']); h=cz
        if p['mode']=='fillet':
            return {'volumeMm3':{'constant':a*bx*h-n*r*r*h,'terms':[{'piFactor':n*r*r*h/4}], 'piPower':0},'areaMm2':{'constant':2*(a*bx-n*r*r)+h*(2*(a+bx)-2*n*r),'terms':[{'piFactor':n*r*r/2+h*n*r/2}],'piPower':0},'bounds':{'min':b['min'],'max':b['max']},'cornerCount':n}
        area=a*bx-n*r*r/2
        return {'volumeMm3':area*h,'areaMm2':2*area+h*(2*(a+bx)-2*n*r),'bounds':{'min':b['min'],'max':b['max']},'cornerCount':n}
    weights=[box_volume(k) for k in parts]; vol=sum(weights)
    centroid=tuple(sum((p['min'][i]+p['max'][i])*w for p,w in zip(parts,weights))/(2*vol) for i in range(3))
    lo,hi=point_minmax([p[k] for p in parts for k in ('min','max')]); data={'volumeMm3':vol,'centroid':centroid,'bounds':box(lo,hi)}
    data['areaMm2']=sum(area for _,area in exterior_box_faces(parts))
    if len(parts)==1:
        x,y,z=sub(hi,lo); data['lengthMm']=4*(x+y+z)
    exact=ph.measure({'faces':ph.boundary([cell for part in parts for cell in ph.from_primitive(part)])})
    data.update({key:exact[key] for key in ('secondMoment','centralSecondMoment','inertiaTensor','centralInertiaTensor','momentUnits')})
    return data


def topology(shape):
    p=shape['primitives'][0]
    if len(shape['primitives'])!=1: unsupported('Combined box boundary topology is not yet implemented.')
    if p['type'] in ('surface_shell','graph_solid','curve_prism','affine_solid','elliptic_rounded_box','parallel_loft'): unsupported('Use get_feature for exact shell or graph boundary definitions.')
    if p['type']=='polyhedron':
        pairs={tuple(sorted((a,b))) for face in p['faces'] for a,b in zip(face,face[1:]+face[:1])}
        curves=[line(a,b) for a,b in sorted(pairs)]
        return [{'key':hashlib.sha256(repr(json_exact(c)).encode()).hexdigest()[:24],'unique':True,'curve':c} for c in curves]
    if p['type'] in ('torus_sector','polygon_revolve'):
        import native_topology
        return [{'key':edge['key'],'unique':True,'curve':edge['curve']} for edge in native_topology.describe(shape,'body')['edges']]
    if p['type'] in ('torus','ellipsoid','capsule'): return []
    if p['type']=='rounded_box': unsupported('Topology keys for trimmed fillet/chamfer boundaries are not yet exposed. Re-query topology on the upstream box before editing this feature.')
    if p['type']=='exact_surface': unsupported('Surface patches are not closed solid topology.')
    if p['type']=='prism':
        a,b=prism.vertices(p); curves=[line(x,y) for x,y in [*prism.pairs(a),*prism.pairs(b),*zip(a,b)]]
    else: curves=list(circles(p)) if p['type'] in ('cylinder','frustum') else [line(a,b) for a,b in box_edges(p)]
    return [{'key':hashlib.sha256(repr(json_exact(c)).encode()).hexdigest()[:24],'unique':True,'curve':c} for c in curves]



def _shell_section(shape, frame):
    from collections import Counter
    from prism import triangulate

    normal, origin = frame['normal'], frame['origin']
    signed = lambda point: dot(sub(point, origin), normal)
    segments, contacts, coplanar_edges = [], set(), Counter()

    def add_section_triangle(triangle):
        values = [signed(point) for point in triangle]
        points = {point for point, value in zip(triangle, values) if not value}
        for index, (first, second) in enumerate(zip(triangle, triangle[1:] + triangle[:1])):
            a, b = values[index], values[(index + 1) % 3]
            if a*b < 0:
                points.add(add(first, mul(sub(second, first), a/(a-b))))
        if len(points) >= 2:
            ordered = sorted(points)
            for first, second in zip(ordered, ordered[1:]):
                if first != second:
                    segments.append((first, second))
        elif points:
            contacts.update(points)

    for part in shape['primitives']:
        if part['type'] != 'surface_shell':
            unsupported('Shell sections require polygonal surface-shell geometry.')
        for face in part['faces']:
            values = [signed(point) for point in face]
            if all(value == 0 for value in values):
                for first, second in zip(face, face[1:] + face[:1]):
                    coplanar_edges[tuple(sorted((first, second)))] += 1
                continue
            base = face[0]
            face_normal = next((cross(sub(face[i], base), sub(face[j], base))
                                for i in range(1, len(face))
                                for j in range(i+1, len(face))
                                if any(cross(sub(face[i], base), sub(face[j], base)))), None)
            if face_normal is None or any(dot(face_normal, sub(point, base)) for point in face):
                raise ModelError('INVALID_SURFACE', 'Shell faces must be nondegenerate planar polygons.')
            drop = max(range(3), key=lambda axis: abs(face_normal[axis]))
            axes = [axis for axis in range(3) if axis != drop]
            loop = list(face)
            flat = [tuple(point[axis] for axis in axes) for point in loop]
            area = sum(a[0]*b[1]-a[1]*b[0] for a,b in zip(flat,flat[1:]+flat[:1]))
            if not area:
                raise ModelError('INVALID_SURFACE', 'Shell face has zero projected area.')
            if area < 0:
                loop.reverse()
                flat.reverse()
            simplified = []
            for index, point in enumerate(flat):
                previous, following = flat[index-1], flat[(index+1) % len(flat)]
                if (following[0]-point[0])*(point[1]-previous[1]) != (following[1]-point[1])*(point[0]-previous[0]):
                    simplified.append(index)
            loop = [loop[index] for index in simplified]
            flat = [flat[index] for index in simplified]
            if len(loop) < 3:
                raise ModelError('INVALID_SURFACE', 'Shell face collapses after exact collinear-edge removal.')
            for indices in triangulate(flat):
                add_section_triangle([loop[index] for index in indices])

    # Ear clipping splits one true section segment at internal diagonals. Merge
    # exactly collinear touching intervals back into their geometric boundary.
    merged = []
    for first, second in segments:
        direction = sub(second, first)
        changed = True
        while changed:
            changed = False
            for index, (a, b) in enumerate(merged):
                other_direction = sub(b, a)
                if any(cross(direction, other_direction)) or any(cross(direction, sub(a, first))):
                    continue
                axis = next(i for i, value in enumerate(direction) if value)
                lo, hi = sorted((first[axis], second[axis]))
                other_lo, other_hi = sorted((a[axis], b[axis]))
                if hi < other_lo or other_hi < lo:
                    continue
                endpoints = sorted({first, second, a, b})
                first, second = endpoints[0], endpoints[-1]
                direction = sub(second, first)
                merged.pop(index)
                changed = True
                break
        merged.append((first, second))
    unique = sorted({tuple(sorted(segment)) for segment in merged})
    coplanar = [edge for edge, count in coplanar_edges.items() if count == 1]
    def on_segment(point, segment):
        first, second = segment
        direction = sub(second, first)
        return not any(cross(direction, sub(point, first))) and all(
            min(a,b) <= value <= max(a,b) for value,a,b in zip(point,first,second))
    points = sorted(point for point in contacts
                    if not any(on_segment(point, segment) for segment in unique+coplanar))
    return {'curves':[line(uv(frame,a),uv(frame,b)) for a,b in unique],
            'coplanar':[line(uv(frame,a),uv(frame,b)) for a,b in coplanar],
            'points':[uv(frame,point) for point in points]}


def _planar_section_loops(segments, frame):
    """Chain exact section segments into oriented closed UV loops and regions.

    Only two-manifold point incidence is chained; touching loops at a point or
    ambiguous junctions leave ``loops``/``filledRegions`` empty while the
    unordered ``curves`` remain available.  Loops are normalised CCW, nesting
    is resolved by exact point-in-polygon tests, and even-depth loops become
    filled regions with their immediate odd-depth holes subtracted.
    """
    from prism import location
    adjacency={}
    for first,second in segments:
        adjacency.setdefault(first,[]).append(second)
        adjacency.setdefault(second,[]).append(first)
    if any(len(neighbors)!=2 for neighbors in adjacency.values()):
        return [],[]
    remaining={tuple(sorted(segment)) for segment in segments}
    raw_loops=[]
    while remaining:
        first,second=min(remaining)
        remaining.remove(tuple(sorted((first,second))))
        loop=[first,second]; previous,current=first,second
        while current!=first:
            following=[point for point in adjacency[current] if point!=previous]
            if len(following)!=1:
                return [],[]
            following=following[0]; edge=tuple(sorted((current,following)))
            if edge not in remaining:
                return [],[]
            remaining.remove(edge); loop.append(following); previous,current=current,following
        if len(loop)<4:
            return [],[]
        raw_loops.append(loop[:-1])
    raw_loops.sort(key=lambda polygon: (min(polygon),len(polygon)))
    polygons=[]
    for loop in raw_loops:
        uv_points=[tuple(uv(frame,point)) for point in loop]
        signed=sum(uv_points[index][0]*uv_points[(index+1)%len(uv_points)][1]
                   -uv_points[(index+1)%len(uv_points)][0]*uv_points[index][1]
                   for index in range(len(uv_points)))/2
        if signed<0:
            uv_points=list(reversed(uv_points)); signed=-signed
        if signed==0:
            return [],[]
        polygons.append((uv_points,signed))
    loops=[]; parents=[]
    for index,(points,area) in enumerate(polygons):
        containers=[other for other,(other_points,other_area) in enumerate(polygons)
                    if other!=index and other_area>area and location(other_points,points[0])=='inside']
        depth=len(containers)
        parent=min(containers,key=lambda other:polygons[other][1]) if containers else None
        loops.append({'points':[list(point) for point in points],'areaMm2':area,
                      'role':'outer' if depth%2==0 else 'hole','depth':depth,'parentIndex':parent})
        parents.append(parent)
    regions=[]
    for index,loop in enumerate(loops):
        if loop['role']!='outer':
            continue
        holes=[other for other in range(len(loops)) if loops[other]['role']=='hole' and parents[other]==index]
        area=loop['areaMm2']-sum(loops[other]['areaMm2'] for other in holes)
        entry={'type':'polygonWithHoles' if holes else 'polygon','outer':loop['points'],'areaMm2':area}
        if holes:
            entry['holes']=[loops[other]['points'] for other in holes]
        regions.append(entry)
    return loops,regions


def _planar_union_section(parts, frame):
    """Exact plane section of a union of planar convex cells.

    The union boundary is obtained from ``polyhedron.boundary`` (shared internal
    faces removed, T-junctions subdivided).  Each boundary polygon is convex, so
    its intersection with a plane is empty, one contact point, one coplanar
    face, or one exact segment; no triangulation diagonals appear in the output.
    """
    from collections import Counter

    normal, origin = frame['normal'], frame['origin']
    signed = lambda point: dot(sub(point, origin), normal)
    segments, contacts, coplanar_edges = [], set(), Counter()
    cells = [cell for part in parts for cell in ph.from_primitive(part)]
    for face in ph.boundary(cells):
        values = [signed(point) for point in face]
        if all(value == 0 for value in values):
            for first, second in zip(face, face[1:] + face[:1]):
                coplanar_edges[tuple(sorted((first, second)))] += 1
            continue
        points = {point for point, value in zip(face, values) if not value}
        for index, (first, second) in enumerate(zip(face, face[1:] + face[:1])):
            a, b = values[index], values[(index + 1) % len(face)]
            if a * b < 0:
                points.add(add(first, mul(sub(second, first), a / (a - b))))
        if len(points) >= 2:
            ordered = sorted(points)
            for first, second in zip(ordered, ordered[1:]):
                if first != second:
                    segments.append((first, second))
        elif points:
            contacts.update(points)
    unique = sorted({tuple(sorted(segment)) for segment in segments})
    coplanar = [edge for edge, count in coplanar_edges.items() if count == 1]

    def on_segment(point, segment):
        first, second = segment
        direction = sub(second, first)
        return not any(cross(direction, sub(point, first))) and all(
            min(a, b) <= value <= max(a, b) for value, a, b in zip(point, first, second))

    points = sorted(point for point in contacts
                    if not any(on_segment(point, segment) for segment in unique + coplanar))
    loops,regions=[],[]
    if unique and not coplanar:
        loops,regions=_planar_section_loops(unique,frame)
    return {'curves': [line(uv(frame, a), uv(frame, b)) for a, b in unique],
            'coplanar': [line(uv(frame, a), uv(frame, b)) for a, b in coplanar],
            'points': [uv(frame, point) for point in points],
            'loops': loops, 'filledRegions': regions}


def section_body(shape,f):
    if shape.get('primitives') and all(part.get('type')=='surface_shell' for part in shape['primitives']):
        return _shell_section(shape,f)
    parts=shape['primitives']; p=parts[0]; norm=f['normal']; org=f['origin']
    if p['type']=='csg': unsupported('General CSG solid sections require an exposed exact B-rep.')
    if all(part.get('type') in ('box','polyhedron','prism') for part in parts):
        oblique_prism = p['type']=='prism' and any(cross(norm,p['frame']['normal']))
        if len(parts)>1 or oblique_prism:
            return _planar_union_section(parts,f)
    if len(parts)!=1: unsupported('Exact combined box plane sections are not yet implemented.')
    if p['type']=='parallel_loft': return parallel_loft.section(p,f)
    if p['type']=='ellipsoid': return ellipsoid.section(p,f)
    if p['type']=='polygon_revolve': return polygon_revolve.section(p,f)
    if p['type']=='capsule':
        if any(cross(norm,p['axis'])):
            unsupported('Capsule sections currently require a plane perpendicular to the capsule axis; oblique sections are mixed cylindrical/spherical arcs.')
        denominator=dot(norm,p['axis'])
        if not denominator:
            unsupported('Capsule section plane normal must have a nonzero component along the capsule axis.')
        axial=dot(norm,sub(org,p['center']))/denominator
        half=p['segmentHalfLength']; radius_val=p['radius']
        if abs(axial)>half+radius_val:
            return {'curves':[],'coplanar':[],'points':[],'filledRegions':[]}
        center_point=add(p['center'],mul(p['axis'],axial)); center_uv=uv(f,center_point)
        excess=abs(axial)-half
        if excess>=radius_val:
            return {'curves':[],'coplanar':[],'points':[center_uv],'filledRegions':[]}
        radius_squared=radius_val**2 if excess<=0 else radius_val**2-excess**2
        square_numerator,square_denominator=math.isqrt(radius_squared.numerator),math.isqrt(radius_squared.denominator)
        radius=(Q(square_numerator,square_denominator)
                if square_numerator*square_numerator==radius_squared.numerator
                and square_denominator*square_denominator==radius_squared.denominator else {'sqrt':radius_squared})
        circle={'type':'circle','center':center_uv,'radius':radius}
        return {'curves':[circle],'coplanar':[],'points':[],
                'filledRegions':[{'type':'disk','center':center_uv,'radius':radius,'areaMm2':{'piFactor':radius_squared}}]}
    signed=lambda x:dot(sub(x,org),norm)
    if p['type']=='curve_prism': return curve_solid.section(p,f)
    if p['type']=='polyhedron':
        points=set()
        for face in p['faces']:
            for a,b in zip(face,face[1:]+face[:1]):
                x,y=signed(a),signed(b)
                if not x: points.add(a)
                if x*y<0: points.add(add(a,mul(sub(b,a),x/(x-y))))
        if len(points)<3: return {'curves':[],'coplanar':[],'points':[uv(f,q) for q in points]}
        poly=ph.hull(points,norm); lines=[line(uv(f,a),uv(f,b)) for a,b in zip(poly,poly[1:]+poly[:1])]
        coplanar=any(all(not signed(q) for q in face) for face in p['faces'])
        return {'curves':[] if coplanar else lines,'coplanar':lines if coplanar else [],'points':[]}
    if p['type'] in ('surface_shell','graph_solid','curve_prism','affine_solid','elliptic_rounded_box','parallel_loft'): unsupported('Generic shell and graph-solid sections are not yet exposed.')
    if p['type']=='prism':
        base=p['frame']; x=dot(sub(f['origin'],base['origin']),base['normal']); h=p['height']
        if any(cross(norm,base['normal'])): unsupported('Exact prism section currently requires a plane parallel to its profile.')
        if not 0<=x<=h: return {'curves':[],'coplanar':[],'points':[]}
        ds=mul(base['normal'],x); pts=[uv(f,add(world(base,q),ds)) for q in p['polygon']]
        lines=[line(a,b) for a,b in prism.pairs(pts)]; on=x in (0,h)
        return {'curves':[] if on else lines,'coplanar':lines if on else [],'points':[]}
    if p['type']=='rounded_box': unsupported('Rounded-box section curves are exact but are not yet emitted as a mixed line/circle loop.')
    if p['type']=='exact_surface': unsupported('Generic exact Bezier surface-plane intersections are not implemented.')
    if p['type']=='ellipsoid': unsupported('Ellipsoid orthographic projection requires an exact conic drawing representation.')
    if p['type']=='torus_sector': unsupported('Exact torus-sector section curves are not yet exposed.')
    if p['type']=='torus':
        if any(cross(norm,p['axisDirection'])): unsupported('Exact torus section requires a plane perpendicular to the axis.')
        distance=signed(p['center']); R2=p['majorRadiusSquared']; r2=p['minorRadius']**2-distance**2
        if r2<0: return {'curves':[],'coplanar':[],'points':[]}
        radii=[{'sqrt':R2}] if r2==0 else [{'sqrt':R2,'plus':{'factor':k,'sqrt':r2}} for k in (-1,1)]
        center=uv(f,p['center'])
        regions=[] if r2==0 else [{'type':'annulus','center':center,
                                  'innerRadius':radii[0],'outerRadius':radii[1],
                                  'areaMm2':{'piFactor':4,'sqrt':R2*r2}}]
        return {'curves':[{'type':'circle','center':center,'radius':radius} for radius in radii],
                'coplanar':[],'points':[],'filledRegions':regions}
    if p['type']=='cylinder' and any(cross(norm,p['axis'])):
        c=dot(norm,p['axis']); d=signed(p['start']); h=p['height']; R=p['radius']
        if not c:
            if d*d>R*R: return {'curves':[],'coplanar':[],'points':[]}
            o=uv(f,sub(p['start'],mul(norm,d))); w=cross(norm,p['axis']); t=tuple(dot(w,f[k]) for k in ('xAxis','yAxis'))
            vertical=tuple(dot(p['axis'],f[k]) for k in ('xAxis','yAxis')); cap=add(o,mul(vertical,h))
            def at(base,r2,side):
                from math import isqrt
                a,b=isqrt(r2.numerator),isqrt(r2.denominator)
                if a*a==r2.numerator and b*b==r2.denominator: return add(base,mul(t,side*Q(a,b)))
                return tuple({'constant':x,'factor':side*y,'sqrt':r2} if y else x for x,y in zip(base,t))
            outer=R*R-d*d; r=p['innerRadius']; inner=r*r-d*d
            if not outer: return {'curves':[line(o,cap)],'coplanar':[],'points':[]}
            intervals=[((-1,outer),(1,outer))] if not r or inner<=0 else [((-1,outer),(-1,inner)),((1,inner),(1,outer))]
            curves=[]
            for x,y in intervals:
                a,b=(at(o,sq,side) for side,sq in (x,y)); A,B=(at(cap,sq,side) for side,sq in (x,y))
                curves.extend([line(a,b),line(b,B),line(B,A),line(A,a)])
            return {'curves':curves,'coplanar':[],'points':[]}
        x=-d/c; variation2=R*R*(1-c*c)/(c*c)
        if (x<0 and x*x>variation2) or (x>h and (x-h)**2>variation2): return {'curves':[],'coplanar':[],'points':[]}
        if not 0<=x<=h or min(x,h-x)**2<variation2:
            unsupported('Exact clipped ellipse sections crossing the cylinder caps are not implemented.')
        center=uv(f,add(p['start'],mul(p['axis'],x)))
        direction=sub(p['axis'],mul(norm,c)); axis_vector=tuple(dot(direction,f[k]) for k in ('xAxis','yAxis'))
        # Direction is deliberately unnormalized; its rational square norm is exact.
        ellipses=[{'type':'ellipse','center':center,'majorDirection':axis_vector,'majorRadius':r/abs(c),'minorRadius':r}
                  for r in (R,p['innerRadius']) if r]
        return {'curves':ellipses,'coplanar':[],'points':[]}
    if p['type'] in ('cylinder','frustum'):
        if cross(norm,p['axis'])!=(0,0,0): unsupported('Exact cylinder sections currently require a plane parallel to the cylinder caps.')
        a,b=signed(p['start']),signed(p['end'])
        if a*b>0: return {'curves':[],'coplanar':[],'points':[]}
        c=add(p['start'],mul(sub(p['end'],p['start']),-a/(b-a)))
        rad=p['radius'] if p['type']=='cylinder' else p['radius']+(p['endRadius']-p['radius'])*(-a/(b-a))
        if rad==0 and not p['innerRadius']:
            return {'curves':[],'coplanar':[],'points':[uv(f,c)]}
        out=[{'type':'circle','center':uv(f,c),'radius':r} for r in (rad,p['innerRadius']) if r]
        return {'curves':out if a and b else [],'coplanar':out if not a or not b else [],'points':[]}
    points=set(); coplanar=[]
    for a,b in box_edges(p):
        x,y=signed(a),signed(b)
        if x==0: points.add(uv(f,a))
        if y==0: points.add(uv(f,b))
        if x==y==0: coplanar.append(line(uv(f,a),uv(f,b)))
        if x*y<0: points.add(uv(f,add(a,mul(sub(b,a),x/(x-y)))))
    pp=sorted(points)
    if len(pp)<=1: return {'curves':[],'coplanar':[],'points':pp}
    if len(pp)==2: return {'curves':[line(*pp)],'coplanar':[],'points':[]}
    def half(points):
        hull=[]
        for p in points:
            while len(hull)>=2:
                a,b=sub(hull[-1],hull[-2]),sub(p,hull[-1]); orient=a[0]*b[1]-a[1]*b[0]
                if orient>0: break
                hull.pop()
            hull.append(p)
        return hull
    hull=half(pp)[:-1]+half(reversed(pp))[:-1]
    lines=[line(a,b) for a,b in zip(hull,hull[1:]+hull[:1])]
    return {'curves':[] if len(coplanar)==4 else lines,'coplanar':lines if len(coplanar)==4 else [],'points':[]}


def projection(shape,f):
    if any(part['type']=='polygon_revolve' for part in shape['primitives']):
        unsupported('Polygonal-revolve orthographic outlines are not yet emitted.')
    if shape['primitives'] and all(part.get('type') in ('box','polyhedron','prism') for part in shape['primitives']):
        import hidden_line
        return hidden_line.projection(shape,f['normal'],f)
    if len(shape['primitives'])!=1: unsupported('Projection of compound box solids is not yet supported.')
    p=shape['primitives'][0]; ax=axis_index(f['normal'])
    if p['type']=='capsule': unsupported('Capsule projection requires a mixed analytic outline.')
    if p['type']=='ellipsoid': return [ellipsoid.projection(p,f)]
    if p['type'] in ('graph_solid','surface_shell','polyhedron','exact_surface','rounded_box','curve_prism','affine_solid','elliptic_rounded_box','parallel_loft'): unsupported('Analytic projection for this boundary representation is not yet available.')
    if p['type']=='prism' and not any(cross(f['normal'],p['frame']['normal'])):
        a,b=prism.vertices(p); front=dot(f['normal'],p['frame']['normal'])>0
        return [dict(line(uv(f,x),uv(f,y)),visibility=label) for cap,label in ((b if front else a,'visible'),(a if front else b,'hidden')) for x,y in prism.pairs(cap)]
    if p['type']=='box' and ax is not None:
        sign=f['normal'][ax]; high=p['max' if sign>0 else 'min'][ax]; low=p['min' if sign>0 else 'max'][ax]
        return [dict(line(uv(f,a),uv(f,b)),visibility='visible' if a[ax]==high else 'hidden') for a,b in box_edges(p) if a[ax]==b[ax] and a[ax] in (high,low)]
    if p['type']=='cylinder' and not any(cross(f['normal'],p['axis'])):
        hi='end' if dot(f['normal'],p['axis'])>0 else 'start'
        return [{'type':'circle','center':uv(f,c),'radius':r,'visibility':'visible' if c==p[hi] else 'hidden'} for c in (p['start'],p['end']) for r in (p['radius'],p['innerRadius']) if r]
    unsupported('Exact projection currently supports planar cell solids in arbitrary views and axial views of ellipsoids and cylinders.')

