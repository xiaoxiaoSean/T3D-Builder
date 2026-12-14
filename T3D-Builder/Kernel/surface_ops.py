"""Exact surface trimming, planar sewing, and certified surface-to-solid construction."""
from copy import deepcopy
from math import isqrt
from sketch import Q, ModelError, number, v, add, sub, mul, dot, cross, unit_direction, unsupported, world
import surface
import polyhedron as ph


def patch(shape):
    parts=shape.get('primitives',[])
    if len(parts)!=1 or parts[0]['type']!='exact_surface':
        raise ModelError('INVALID_REFERENCE','Select one active exact surface patch.')
    return parts[0]


def domains(p):
    s=p['surface']
    return p.get('uRange',s['uDomain']),p.get('vRange',s['vDomain'])


def _clip_uv_polygon(poly,axis,value,keep_greater):
    out=[]
    for a,b in zip(poly,poly[1:]+poly[:1]):
        x=(a[axis]-value)*(1 if keep_greater else -1); y=(b[axis]-value)*(1 if keep_greater else -1)
        if x>=0: out.append(a)
        if x*y<0: out.append(add(a,mul(sub(b,a),x/(x-y))))
    out=list(dict.fromkeys(out))
    from prism import on
    while len(out)>2:
        simplified=[point for i,point in enumerate(out)
                    if not on(out[i-1],out[(i+1)%len(out)],point)]
        if len(simplified)==len(out):
            break
        out=simplified
    return out


def _clip_uv_halfplane(poly, a, b, c, keep_greater):
    """Clip a 2D UV polygon by a*u + b*v + c >= 0 (or <= 0) exactly."""
    out=[]
    for first,second in zip(poly,poly[1:]+poly[:1]):
        x=a*first[0]+b*first[1]+c; y=a*second[0]+b*second[1]+c
        if not keep_greater: x,y=-x,-y
        if x>=0: out.append(first)
        if x*y<0: out.append(add(first,mul(sub(second,first),x/(x-y))))
    out=list(dict.fromkeys(out))
    from prism import on
    while len(out)>2:
        simplified=[point for i,point in enumerate(out)
                    if not on(out[i-1],out[(i+1)%len(out)],point)]
        if len(simplified)==len(out):
            break
        out=simplified
    return out


def trim(source,spec,params):
    p=deepcopy(patch(source)); old_u,old_v=domains(p)
    for key,old in (('uRange',old_u),('vRange',old_v)):
        raw=spec.get(key,old)
        if not isinstance(raw,(list,tuple)) or len(raw)!=2: raise ModelError('INVALID_TRIM','Parameter ranges need two endpoints.')
        lo,hi=(number(x,params) for x in raw)
        if not old[0]<=lo<hi<=old[1]: raise ModelError('INVALID_TRIM','Trim bounds must lie strictly within the current patch parameter domain.')
        p[key]=[lo,hi]
    if 'uvLoop' in p:
        polygon=p['uvLoop']
        for axis,(lo,hi) in enumerate((p['uRange'],p['vRange'])):
            polygon=_clip_uv_polygon(polygon,axis,lo,True); polygon=_clip_uv_polygon(polygon,axis,hi,False) if polygon else []
        if len(polygon)<3: raise ModelError('INVALID_TRIM','Trim has no nonzero area.')
        from prism import profile_polygon
        # The validator rejects disconnected or self-touching regions instead of filling across gaps.
        p['uvLoop']=profile_polygon([{'start':a,'end':b} for a,b in zip(polygon,polygon[1:]+polygon[:1])])
    if 'uvLoop' in spec:
        from prism import profile_polygon
        raw=spec['uvLoop']
        if not isinstance(raw,list) or not 3<=len(raw)<=128: raise ModelError('INVALID_TRIM','Use a 3..128 point UV loop without repeating the first vertex.')
        pts=[v(q,2,params) for q in raw]
        pts=profile_polygon([{'start':a,'end':b} for a,b in zip(pts,pts[1:]+pts[:1])])
        if any(not p['uRange'][0]<=a<=p['uRange'][1] or not p['vRange'][0]<=b<=p['vRange'][1] for a,b in pts):
            raise ModelError('INVALID_TRIM','Trim vertices lie outside the patch parameter domain.')
        affine(p['surface'])
        if 'uvLoop' in p:
            from prism import location
            if any(location(p['uvLoop'],q)=='outside' for q in pts): raise ModelError('INVALID_TRIM','A nested trim cannot grow outside the existing polygon region.')
            # Check entire segments, including exits through a concave boundary.
            for a,b in zip(pts,pts[1:]+pts[:1]):
                split={Q(0),Q(1)}; direction=sub(b,a)
                for c,d in zip(p['uvLoop'],p['uvLoop'][1:]+p['uvLoop'][:1]):
                    w=sub(d,c); determinant=direction[0]*w[1]-direction[1]*w[0]
                    if determinant:
                        offset=sub(c,a); t=(offset[0]*w[1]-offset[1]*w[0])/determinant; u=(offset[0]*direction[1]-offset[1]*direction[0])/determinant
                        if 0<t<1 and 0<=u<=1: split.add(t)
                values=sorted(split)
                if any(location(p['uvLoop'],add(a,mul(direction,(x+y)/2)))=='outside' for x,y in zip(values,values[1:])):
                    raise ModelError('INVALID_TRIM','A trim edge crosses outside the existing region.')
        p['uvLoop']=pts
    if spec.get('planeFrame') is not None:
        keep=spec.get('keep','positive')
        if keep not in ('positive','negative'):
            raise ModelError('INVALID_TRIM','keep must be positive or negative.',path='keep')
        a,u,vdir,normal=affine(p['surface'])
        s=p['surface']; u0,u1=s['uDomain']; v0,v1=s['vDomain']
        plane=spec['planeFrame']; frame_origin=v(plane['origin'],3,params); frame_normal=v(plane['normal'],3,params)
        d0=dot(frame_normal,sub(a,frame_origin))
        du=dot(frame_normal,u)/(u1-u0); dv=dot(frame_normal,vdir)/(v1-v0)
        if 'uvLoop' in p:
            polygon=list(p['uvLoop'])
        else:
            polygon=[(p['uRange'][0],p['vRange'][0]),(p['uRange'][1],p['vRange'][0]),
                     (p['uRange'][1],p['vRange'][1]),(p['uRange'][0],p['vRange'][1])]
        clipped=_clip_uv_halfplane(polygon,du,dv,d0-du*u0-dv*v0,keep=='positive')
        if len(clipped)<3:
            raise ModelError('EMPTY_TRIM','The trimming plane does not leave a positive-area region of the patch.',
                             suggestion='Move the trimming plane or choose the other keep side.')
        from prism import profile_polygon
        p['uvLoop']=profile_polygon([{'start':first,'end':second}
                                     for first,second in zip(clipped,clipped[1:]+clipped[:1])])
    return {'primitives':[p]}


def affine(s):
    """Certify polynomial affine patches through exact Greville reproduction."""
    net=s['controlNet']; pu,pv=s['uDegree'],s['vDegree']
    if any(w!=s['weights'][0][0] for row in s['weights'] for w in row):
        unsupported('Planar affine conversion currently requires constant rational weights.')
    u0,u1=s['uDomain']; v0,v1=s['vDomain']
    a=surface.evaluate_surface(s,u0,v0)
    u=sub(surface.evaluate_surface(s,u1,v0),a)
    vdir=sub(surface.evaluate_surface(s,u0,v1),a)
    gu=[sum(s['uKnots'][i+1:i+pu+1])/pu for i in range(len(net))]
    gv=[sum(s['vKnots'][j+1:j+pv+1])/pv for j in range(len(net[0]))]
    # B-spline partition of unity and linear precision make these coefficient
    # identities sufficient on every nonempty span, including repeated knots.
    for i,row in enumerate(net):
        for j,point in enumerate(row):
            expected=add(a,add(mul(u,(gu[i]-u0)/(u1-u0)),mul(vdir,(gv[j]-v0)/(v1-v0))))
            if point!=expected:
                unsupported('This patch has no certified affine parameterization. Use a supported curved construction.')
    normal=cross(u,vdir)
    if not any(normal): raise ModelError('DEGENERATE_GEOMETRY','The patch has zero planar area.')
    return a,u,vdir,normal


def uv_polygon(p):
    if 'uvLoop' in p: return p['uvLoop']
    (u0,u1),(v0,v1)=domains(p)
    return [(u0,v0),(u1,v0),(u1,v1),(u0,v1)]


def planar_polygon(p):
    affine(p['surface'])
    return [surface.evaluate_surface(p['surface'],a,b) for a,b in uv_polygon(p)]


def measure_planar(source):
    p=patch(source)
    points=planar_polygon(p)
    normal=cross(sub(points[1],points[0]),sub(points[2],points[0]))
    if not any(normal):
        for point in points[3:]:
            normal=cross(sub(points[1],points[0]),sub(point,points[0]))
            if any(normal): break
    if not any(normal): raise ModelError('DEGENERATE_GEOMETRY','The surface patch has zero area.')
    weights=[dot(cross(sub(points[i],points[0]),sub(points[i+1],points[0])),normal)
             for i in range(1,len(points)-1)]
    total=sum(weights)
    if not total: raise ModelError('DEGENERATE_GEOMETRY','The surface patch has zero area.')
    centroid=tuple(sum(weight*(points[0][axis]+points[i][axis]+points[i+1][axis])/3
                       for i,weight in enumerate(weights,1))/total for axis in range(3))
    vector=(Q(0),Q(0),Q(0))
    for a,b in zip(points,points[1:]+points[:1]): vector=add(vector,cross(a,b))
    squared=dot(vector,vector)/4
    numerator,denominator=isqrt(squared.numerator),isqrt(squared.denominator)
    area=Q(numerator,denominator) if numerator*numerator==squared.numerator and denominator*denominator==squared.denominator else {'sqrt':squared}
    return {'sourceKind':'exact_surface','geometryKind':'surface','areaMm2':area,'centroid':centroid,
            'boundsKind':'exact_affine_trim_boundary',
            'bounds':{key:tuple(function(point[axis] for point in points) for axis in range(3))
                      for key,function in (('min',min),('max',max))}}



def measure_shell(shape):
    """Measure polygonal shell area and exact bounds without inventing volume."""
    from collections import Counter
    from math import isqrt
    import polyhedron
    import prism

    parts = shape.get('primitives') if isinstance(shape, dict) else None
    if not isinstance(parts, list) or not parts or any(part.get('type') != 'surface_shell' for part in parts):
        raise ModelError('INVALID_REFERENCE', 'Select one or more polygonal surface shells.')
    area_terms = Counter()
    all_points = []
    face_count = 0
    boundary_edges = []
    for part in parts:
        if type(part.get('closed')) is not bool or not isinstance(part.get('openEdges'), list):
            raise ModelError('INVALID_SURFACE', 'Surface shell is missing its boundary metadata.')
        boundary_edges.extend(part['openEdges'])
        for face in part['faces']:
            if len(face) < 3:
                raise ModelError('INVALID_SURFACE', 'Shell faces require at least three vertices.')
            normal, _ = polyhedron.plane(face)
            drop = max(range(3), key=lambda axis: abs(normal[axis]))
            axes = [axis for axis in range(3) if axis != drop]
            projected = [tuple(point[axis] for axis in axes) for point in face]
            area_twice = sum(a[0]*b[1]-a[1]*b[0]
                             for a,b in zip(projected,projected[1:]+projected[:1]))
            if not area_twice:
                raise ModelError('INVALID_SURFACE', 'Shell face has zero projected area.')
            loop = list(face)
            if area_twice < 0:
                loop.reverse()
                projected.reverse()
            simplified = []
            for index, point in enumerate(projected):
                previous, following = projected[index-1], projected[(index+1) % len(projected)]
                if (following[0]-point[0])*(point[1]-previous[1]) != (following[1]-point[1])*(point[0]-previous[0]):
                    simplified.append(index)
            loop = [loop[index] for index in simplified]
            projected = [projected[index] for index in simplified]
            if len(loop) < 3:
                raise ModelError('INVALID_SURFACE', 'Shell face collapses after removing collinear boundary vertices.')
            for triangle in prism.triangulate(projected):
                first, second, third = (loop[index] for index in triangle)
                vector = cross(sub(second,first),sub(third,first))
                squared_area_times_four = dot(vector,vector)
                if not squared_area_times_four:
                    raise ModelError('INVALID_SURFACE', 'Shell triangulation produced a zero-area face.')
                area_terms[squared_area_times_four] += Q(1,2)
            all_points.extend(face)
            face_count += 1

    constant = Q(0)
    radicals = []
    for squared, factor in sorted(area_terms.items()):
        numerator, denominator = isqrt(squared.numerator), isqrt(squared.denominator)
        if numerator*numerator == squared.numerator and denominator*denominator == squared.denominator:
            constant += factor*Q(numerator,denominator)
        else:
            radicals.append({'factor':factor,'sqrt':squared})
    area = constant if not radicals else {'constant':constant,'terms':radicals}
    return {'geometryKind':'shell','closed':all(part['closed'] for part in parts),
            'openEdges':boundary_edges,'faceCount':face_count,'areaMm2':area,
            'bounds':{'min':tuple(map(min,zip(*all_points))),
                      'max':tuple(map(max,zip(*all_points)))},
            'volumeStatus':'undefined_for_surface_shell'}


def _polygon_prisms(points,direction):
    from prism import profile_polygon, triangulate
    n,_=ph.plane(points)
    if not dot(n,direction): raise ModelError('DEGENERATE_GEOMETRY','Thickness direction lies within the patch plane.')
    # Project on a rational coordinate plane solely for exact triangulation.
    drop=max(range(3),key=lambda i:abs(n[i])); axes=[i for i in range(3) if i!=drop]
    uv=[tuple(p[i] for i in axes) for p in points]
    ordered=profile_polygon([{'start':a,'end':b} for a,b in zip(uv,uv[1:]+uv[:1])])
    point_map=dict(zip(uv,points)); pts=[point_map[q] for q in ordered]; upper=[add(p,direction) for p in pts]
    from prism import orient
    if all(orient(ordered[i-1],ordered[i],ordered[(i+1)%len(ordered)])>0 for i in range(len(ordered))):
        faces=[list(reversed(pts)),upper]+[[pts[i],pts[(i+1)%len(pts)],upper[(i+1)%len(pts)],upper[i]] for i in range(len(pts))]
        return {'primitives':[ph.make(faces)]}
    out=[]
    for i,j,k in triangulate(ordered):
        out.append(ph.make([[pts[k],pts[j],pts[i]],[upper[i],upper[j],upper[k]],
                            [pts[i],pts[j],upper[j],upper[i]],
                            [pts[j],pts[k],upper[k],upper[j]],
                            [pts[k],pts[i],upper[i],upper[k]]]))
    return {'primitives':out}


def thicken(source,spec,params):
    p=patch(source); s=p['surface']; thickness=number(spec['thickness'],params)
    if not thickness: raise ModelError('INVALID_PARAMETER','Thickness must be nonzero.')
    mode=spec.get('mode','normal')
    if mode=='normal':
        _,_,_,n=affine(s); squared=dot(n,n); x,y=isqrt(squared.numerator),isqrt(squared.denominator)
        if x*x!=squared.numerator or y*y!=squared.denominator:
            unsupported('An exact normal offset with irrational unit normal needs algebraic coordinates; use an explicit directional displacement.')
        direction=mul(n,thickness/Q(x,y))
    elif mode=='directional':
        direction=mul(unit_direction(spec.get('direction',[0,0,1]),params,path='direction'),thickness)
    else: raise ModelError('INVALID_PARAMETER','Use mode normal or directional.')
    try:
        return _polygon_prisms(planar_polygon(p),direction)
    except ModelError as e:
        if e.code!='UNSUPPORTED_EXACT_OPERATION' or mode!='directional': raise
    # A graph extrusion is certified without tessellation or normal-offset approximation.
    if direction[0] or direction[1]: unsupported('Curved exact graph thickening currently needs a displacement along world Z.')
    certify_graph(p)
    return {'primitives':[{'type':'graph_solid','patch':deepcopy(p),'displacement':direction[2]}]}


def certify_graph(p):
    s=p['surface']; net=s['controlNet']; nu,nv=len(net)-1,len(net[0])-1
    if 'uvLoop' in p: unsupported('Curved graph thickening currently uses rectangular UV trims.')
    if s['uDegree']!=nu or s['vDegree']!=nv or len(set(s['uKnots']))!=2 or len(set(s['vKnots']))!=2:
        unsupported('Certified graph thickening currently requires a single Bezier span.')
    if any(w!=s['weights'][0][0] for row in s['weights'] for w in row):
        unsupported('Certified graph thickening currently requires equal weights; rational normal offsets remain unsupported.')
    a=net[0][0][:2]; du=sub(net[-1][0][:2],a); dv=sub(net[0][-1][:2],a)
    det=du[0]*dv[1]-du[1]*dv[0]
    if not det: raise ModelError('DEGENERATE_GEOMETRY','The patch is not a graph over XY.')
    for i,row in enumerate(net):
        for j,q in enumerate(row):
            if q[:2]!=add(a,add(mul(du,Q(i,nu)),mul(dv,Q(j,nv)))):
                unsupported('The curved patch must have an affine, injective XY parameterization for certified thickening.')
    return a,du,dv,det


def graph_parameters(p,point):
    a,du,dv,det=certify_graph(p); dx,dy=sub(point[:2],a); s=p['surface']
    u=(dx*dv[1]-dy*dv[0])/det; vv=(du[0]*dy-du[1]*dx)/det
    return (s['uDomain'][0]+u*(s['uDomain'][1]-s['uDomain'][0]),
            s['vDomain'][0]+vv*(s['vDomain'][1]-s['vDomain'][0]))


def graph_contains(solid,point):
    p=solid['patch']; u,vv=graph_parameters(p,point); (u0,u1),(v0,v1)=domains(p)
    if not u0<=u<=u1 or not v0<=vv<=v1: return 'outside'
    z=surface.evaluate_surface(p['surface'],u,vv)[2]; d=solid['displacement']; lo,hi=sorted((z,z+d))
    if not lo<=point[2]<=hi: return 'outside'
    return 'boundary' if u in (u0,u1) or vv in (v0,v1) or point[2] in (lo,hi) else 'inside'


def graph_measure(solid):
    """Integrate exact world moments of a certified polynomial graph extrusion."""
    from curve_solid import power
    from mass_properties import from_local_moments

    p=solid['patch']; a,du,dv,det=certify_graph(p); s=p['surface']
    (u0,u1),(v0,v1)=domains(p)
    domain_u0,domain_u1=s['uDomain']; domain_v0,domain_v1=s['vDomain']
    # The control net is Bernstein in normalized parameters, including when
    # knot domains and rectangular trim endpoints differ from [0, 1].
    u0,u1=((value-domain_u0)/(domain_u1-domain_u0) for value in (u0,u1))
    v0,v1=((value-domain_v0)/(domain_v1-domain_v0) for value in (v0,v1))
    displacement=Q(solid['displacement']); scale=abs(det*displacement)
    volume=scale*(u1-u0)*(v1-v0)
    if volume<=0:
        raise ModelError('INVALID_SOLID','Graph extrusion has nonpositive exact volume.')

    # Sparse bivariate powers use (u exponent, v exponent) keys.
    rows=[power([point[2] for point in row]) for row in s['controlNet']]
    z={}
    for j in range(len(rows[0])):
        for i,coefficient in enumerate(power([row[j] for row in rows])):
            if coefficient: z[i,j]=coefficient
    x={(0,0):a[0],(1,0):du[0],(0,1):dv[0]}
    y={(0,0):a[1],(1,0):du[1],(0,1):dv[1]}

    def product(left,right):
        result={}
        for (i,j),value in left.items():
            for (k,l),other in right.items():
                key=(i+k,j+l)
                result[key]=result.get(key,Q(0))+value*other
        return {key:value for key,value in result.items() if value}

    # All products have degree at most twice the surface degree per axis.
    u_integrals=[(u1**(i+1)-u0**(i+1))/Q(i+1)
                 for i in range(max(2,2*(len(rows)-1))+1)]
    v_integrals=[(v1**(j+1)-v0**(j+1))/Q(j+1)
                 for j in range(max(2,2*(len(rows[0])-1))+1)]

    def integral(polynomial):
        return scale*sum((value*u_integrals[i]*v_integrals[j]
                          for (i,j),value in polynomial.items()),Q(0))

    # Average z and z^2 over the vertical interval between z and z+d.
    mean_z=dict(z)
    mean_z[0,0]=mean_z.get((0,0),Q(0))+displacement/Q(2)
    mean_zz=product(z,z)
    for key,value in z.items():
        mean_zz[key]=mean_zz.get(key,Q(0))+displacement*value
    mean_zz[0,0]=mean_zz.get((0,0),Q(0))+displacement**2/Q(3)
    first=[integral(x),integral(y),integral(mean_z)]
    xx,xy,yy=(integral(product(left,right)) for left,right in ((x,x),(x,y),(y,y)))
    xz,yz=(integral(product(coordinate,mean_z)) for coordinate in (x,y))
    second=[[xx,xy,xz],[xy,yy,yz],[xz,yz,integral(mean_zz)]]
    identity=[(Q(1),Q(0),Q(0)),(Q(0),Q(1),Q(0)),(Q(0),Q(0),Q(1))]
    tensors=from_local_moments((Q(0),)*3,identity,volume,first,second)
    from exact_expr import add as scalar_add, multiply

    zu={(i-1,j):i*value for (i,j),value in z.items() if i}
    zv={(i,j-1):j*value for (i,j),value in z.items() if j}
    powers=zu.keys()|zv.keys()
    normal_x={key:du[1]*zv.get(key,Q(0))-dv[1]*zu.get(key,Q(0)) for key in powers}
    normal_y={key:dv[0]*zu.get(key,Q(0))-du[0]*zv.get(key,Q(0)) for key in powers}
    normal_squared={(0,0):det**2}
    for component in (normal_x,normal_y):
        for key,value in product(component,component).items():
            normal_squared[key]=normal_squared.get(key,Q(0))+value
    cap_area={'type':'definiteIntegral',
              'variables':[{'name':'u','lower':u0,'upper':u1},
                           {'name':'v','lower':v0,'upper':v1}],
              'integrand':'sqrt(sum(value*u^uPower*v^vPower for each coefficient))',
              'parameters':{'coefficients':[{'uPower':i,'vPower':j,'value':value}
                                             for (i,j),value in sorted(normal_squared.items()) if value]}}
    sides=scalar_add(multiply(2*abs(displacement)*(u1-u0),{'sqrt':dot(du,du)}),
                     multiply(2*abs(displacement)*(v1-v0),{'sqrt':dot(dv,dv)}))
    return {**tensors,'geometryKind':'solid',
            'solidRepresentation':'exact_polynomial_graph_extrusion',
            'volumeMm3':volume,'displacement':(0,0,displacement),
            'areaMm2':scalar_add(multiply(2,cap_area),sides),
            'massPropertyRepresentation':'exact_closed_form'}


def sew(shapes,spec):
    if not shapes: raise ModelError('INVALID_REFERENCE','Select at least two surface patches.')
    polygons=[]
    for shape in shapes:
        part=shape.get('primitives',[{}])[0]
        if part.get('type')=='surface_shell': polygons.extend(deepcopy(part['faces']))
        else: polygons.append(planar_polygon(patch(shape)))
    polygons=ph.subdivide_edges(polygons)
    face_keys=[tuple(sorted(polygon)) for polygon in polygons]
    if len(set(face_keys))!=len(face_keys):
        raise ModelError('NON_MANIFOLD_SHELL','Duplicate coincident faces cannot form a valid sewn shell.')
    from collections import Counter
    edges=Counter(tuple(sorted((a,b))) for poly in polygons for a,b in zip(poly,poly[1:]+poly[:1]))
    open_edges=[edge for edge,count in edges.items() if count!=2]
    as_solid=spec.get('asSolid',True)
    if type(as_solid) is not bool: raise ModelError('INVALID_ARGUMENT','asSolid must be boolean.')
    if as_solid:
        if open_edges: raise ModelError('OPEN_SHELL','Cannot create a solid: exact surface boundaries have gaps or non-manifold edges.',openEdges=open_edges[:20])
        return {'primitives':[ph.make(polygons)]}
    if any(count>2 for count in edges.values()): raise ModelError('NON_MANIFOLD_SHELL','More than two faces share an edge.')
    return {'primitives':[{'type':'surface_shell','faces':polygons,'closed':not open_edges,'openEdges':open_edges}]}

def graph_boolean(kind,left,right):
    """Exact interval set operations, closed under repeated compatible graph Booleans."""
    parts=left+right
    if not left or not right or any(p['type']!='graph_solid' for p in parts):
        unsupported('Curved graph Boolean requires graph extrusions in both operands.')
    if len(parts)>256:
        raise ModelError('MODEL_LIMIT','Graph Boolean exceeds 256 input intervals.')
    reference=parts[0]['patch']; base=reference['surface']
    base_z=base['controlNet'][0][0][2]
    intervals=[]
    for part in parts:
        p=part['patch']; s=p['surface']; certify_graph(p)
        if domains(p)!=domains(reference):
            unsupported('Graph Boolean needs identical XY trim domains.')
        if any(base[k]!=s[k] for k in ('uDegree','vDegree','uKnots','vKnots','weights')):
            unsupported('Graph Boolean requires the same polynomial height field.')
        net=s['controlNet']; reference_net=base['controlNet']
        if len(net)!=len(reference_net) or any(len(a)!=len(b) for a,b in zip(net,reference_net)):
            unsupported('Graph Boolean control nets differ.')
        z=net[0][0][2]
        for row,reference_row in zip(net,reference_net):
            for point,reference_point in zip(row,reference_row):
                if point[:2]!=reference_point[:2] or point[2]-z!=reference_point[2]-base_z:
                    unsupported('Graph Boolean requires height fields differing only by a constant Z shift.')
        intervals.append(tuple(sorted((z,z+part['displacement']))))
    cuts=sorted({value for interval in intervals for value in interval})
    left_intervals,right_intervals=intervals[:len(left)],intervals[len(left):]
    selected=[]
    for lo,hi in zip(cuts,cuts[1:]):
        mid=(lo+hi)/2
        ia=any(a<mid<b for a,b in left_intervals)
        ib=any(a<mid<b for a,b in right_intervals)
        keep={'union':ia or ib,'subtract':ia and not ib,'intersect':ia and ib}[kind]
        if keep:
            if selected and selected[-1][1]==lo:
                selected[-1]=(selected[-1][0],hi)
            else:
                selected.append((lo,hi))
    result=[]
    for lo,hi in selected:
        p=deepcopy(reference)
        p['surface']['controlNet']=[[add(point,(0,0,lo-base_z)) for point in row] for row in base['controlNet']]
        result.append({'type':'graph_solid','patch':p,'displacement':hi-lo})
    return result

def fill_shell(shape,cap=False):
    parts=shape.get('primitives',[])
    if len(parts)!=1 or parts[0]['type']!='surface_shell': raise ModelError('INVALID_REFERENCE','Select a sewn surface shell.')
    shell=parts[0]; faces=deepcopy(shell['faces']); open_edges=shell['openEdges']
    if open_edges and not cap: raise ModelError('OPEN_SHELL','Shell is not closed; add faces or use cap_shell for planar boundary loops.',openEdges=open_edges[:20])
    if cap:
        adjacency={}
        for a,b in open_edges:
            adjacency.setdefault(a,[]).append(b); adjacency.setdefault(b,[]).append(a)
        if any(len(neighbors)!=2 for neighbors in adjacency.values()): raise ModelError('NON_MANIFOLD_SHELL','Open shell boundary is not a collection of simple loops.')
        unused={tuple(sorted(edge)) for edge in open_edges}
        while unused:
            a,b=min(unused); loop=[a]; current,previous=b,a; unused.remove(tuple(sorted((a,b))))
            while current!=a:
                if current in loop: raise ModelError('NON_MANIFOLD_SHELL','Boundary loop crosses itself topologically.')
                loop.append(current); next_point=next(q for q in adjacency[current] if q!=previous)
                edge=tuple(sorted((current,next_point)))
                if edge not in unused: raise ModelError('NON_MANIFOLD_SHELL','Boundary repeats an edge.')
                unused.remove(edge); previous,current=current,next_point
            normal,_=ph.plane(loop); face=ph.hull(loop,normal)
            if any(dot(cross(sub(b,a),sub(point,a)),normal)<0
                   for a,b in zip(loop,loop[1:]+loop[:1]) for point in loop):
                unsupported('Automatic caps currently require convex planar boundary loops.')
            faces.append(face)
    return {'primitives':[ph.make(faces)]}


def reverse(source):
    """Reverse the U parameter and its trims, preserving the exact point set."""
    p=deepcopy(patch(source)); s=p['surface']; a,b=s['uDomain']; total=a+b
    s['controlNet']=list(reversed(s['controlNet']))
    s['weights']=list(reversed(s['weights']))
    s['uKnots']=[total-knot for knot in reversed(s['uKnots'])]
    if 'uRange' in p: p['uRange']=[total-p['uRange'][1],total-p['uRange'][0]]
    if 'uvLoop' in p: p['uvLoop']=[(total-u,vv) for u,vv in reversed(p['uvLoop'])]
    return {'primitives':[p]}


def offset(source,spec,params):
    """Exact normal translation for affine planar patches with rational unit normals."""
    p=deepcopy(patch(source)); _,_,_,normal=affine(p['surface'])
    length_squared=dot(normal,normal)
    numerator,denominator=isqrt(length_squared.numerator),isqrt(length_squared.denominator)
    if numerator*numerator!=length_squared.numerator or denominator*denominator!=length_squared.denominator:
        unsupported('This normal offset requires algebraic coordinates for its unit normal.')
    displacement=mul(normal,number(spec['distance'],params)/Q(numerator,denominator))
    p['surface']['controlNet']=[[add(point,displacement) for point in row] for row in p['surface']['controlNet']]
    return {'primitives':[p]}


def boundary_curve(source,spec,params):
    """Restrict one tensor-product patch to an exact isoparametric boundary curve.

    Rectangular trims return the requested exact isoparametric spline edge.
    Polygon UV trims (affine planar patches) return the whole closed boundary as
    one exact degree-1 clamped NURBS whose integer parameters hit the polygon
    vertices and whose final control point repeats the first vertex.
    """
    from spatial_curve import make
    p=patch(source); s=p['surface']; ur,vr=domains(p)
    if 'uvLoop' in p:
        edge=spec.get('edge','boundary')
        if edge not in ('boundary','loop',None):
            unsupported('Polygon-trim boundary extraction returns the whole closed loop; omit edge or use boundary.')
        affine(s)
        loop=uv_polygon(p)
        points=[surface.evaluate_surface(s,u,v) for u,v in loop]
        count=len(points)
        control=points+[points[0]]
        knots=[Q(0),Q(0)]+[Q(index) for index in range(1,count)]+[Q(count),Q(count)]
        return make({'type':'nurbs','degree':1,'knots':knots,'domain':[Q(0),Q(count)],
                     'controlPoints':control,'weights':[Q(1)]*(count+1)},params)
    edge=spec.get('edge')
    if edge not in ('uMin','uMax','vMin','vMax'):
        raise ModelError('INVALID_ARGUMENT','edge must be uMin, uMax, vMin or vMax.')
    hnet=surface._homogeneous_rows(s)
    if edge.startswith('u'):
        u=ur[0] if edge=='uMin' else ur[1]
        controls=[surface.de_boor(s['uDegree'],[row[j] for row in hnet],s['uKnots'],u) for j in range(len(hnet[0]))]
        degree,knots,domain=s['vDegree'],s['vKnots'],vr
    else:
        vv=vr[0] if edge=='vMin' else vr[1]
        controls=[surface.de_boor(s['vDegree'],row,s['vKnots'],vv) for row in hnet]
        degree,knots,domain=s['uDegree'],s['uKnots'],ur
    return make({'type':'nurbs','degree':degree,'knots':list(knots),'domain':list(domain),
                 'controlPoints':[[coordinate/control[-1] for coordinate in control[:3]] for control in controls],
                 'weights':[control[-1] for control in controls]},params)


def project_curve_to_patch(curve,source_shape,params):
    """Project a rational space curve onto a finite affine-planar patch exactly.

    Convex trims are certified by positive rational spline weights and their
    control-point hull. Curves crossing a trim boundary require exact roots of
    the trim equations and are rejected instead of silently clamped.
    """
    import spatial_curve
    from prism import location,orient
    p=patch(source_shape); surface_data=p['surface']; origin,u,vdir,normal=affine(surface_data)
    u0,u1=domains(p)[0]; v0,v1=domains(p)[1]
    uv_loop=uv_polygon(p)
    if 'uvLoop' in p:
        turns=[orient(uv_loop[index-1],uv_loop[index],uv_loop[(index+1)%len(uv_loop)])
               for index in range(len(uv_loop)) if orient(uv_loop[index-1],uv_loop[index],uv_loop[(index+1)%len(uv_loop)])]
        if turns and any(value*turns[0]<0 for value in turns):
            unsupported('Projecting curves onto concave trims requires exact trim-curve intersections.')
    uu,uv_value,vv=dot(u,u),dot(u,vdir),dot(vdir,vdir)
    determinant=uu*vv-uv_value*uv_value
    if not determinant: raise ModelError('DEGENERATE_GEOMETRY','Surface parameter directions are linearly dependent.')
    projected_matrix=[[Q(int(i==j))-normal[i]*normal[j]/dot(normal,normal) for j in range(3)] for i in range(3)]
    translation=mul(normal,dot(normal,origin)/dot(normal,normal))
    result=spatial_curve.transform(curve,{'matrix':projected_matrix,'translation':translation},params)
    projected_controls=[]
    for point in result['controlPoints']:
        delta=sub(point,origin); first,second=dot(delta,u),dot(delta,vdir)
        local_u=u0+(first*vv-second*uv_value)/determinant*(u1-u0)
        local_v=v0+(second*uu-first*uv_value)/determinant*(v1-v0)
        projected_controls.append((local_u,local_v))
    if any(location(uv_loop,point)=='outside' for point in projected_controls):
        raise ModelError('CURVE_OUTSIDE_TRIM','Projected curve control hull is not wholly inside the trimmed patch.',
                         path='surfaceId',suggestion='Choose a larger convex trim or split the curve at exact boundary intersections.')
    return result
