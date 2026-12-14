"""Presentation-only tessellation. No float data is returned to the model."""
import math
import struct
from sketch import ModelError, Q



MAX_CURVE_SEGMENTS = 16384


def _curve_prism_samples(p, deviation):
    try:
        limit=Q(deviation)
    except (ValueError,TypeError,OverflowError,ZeroDivisionError):
        raise ModelError('INVALID_PARAMETER','Curve mesh deviation must be a finite positive number.') from None
    if limit<=0:
        raise ModelError('INVALID_PARAMETER','Curve mesh deviation must be a finite positive number.')

    def within_bound(points):
        degree=len(points)-1
        a,b=points[0],points[-1]
        # The parameter-matched chord has degree-elevated controls L_i.
        # B(t)-L(t) lies in the convex hull of P_i-L_i, so this bounds
        # the entire curve, including inflections and coincident endpoints.
        return all(sum((point[k]-a[k]-(b[k]-a[k])*Q(i,degree))**2
                       for k in range(2))<=limit**2
                   for i,point in enumerate(points))

    def split(points):
        row=list(points); left=[row[0]]; right=[row[-1]]
        while len(row)>1:
            row=[tuple((a+b)/2 for a,b in zip(u,v)) for u,v in zip(row,row[1:])]
            left.append(row[0]); right.append(row[-1])
        return left,list(reversed(right))

    low=[p['lower'][0]]; high=[p['upper'][0]]
    pending=[(p['lower'],p['upper'],0)]
    while pending:
        lower,upper,depth=pending.pop()
        # A lens needs an interior sample even when its whole chord meets
        # deviation, otherwise both sampled boundaries collapse to one line.
        collapsed=lower[0]==upper[0] and lower[-1]==upper[-1]
        if not collapsed and within_bound(lower) and within_bound(upper):
            low.append(lower[-1]); high.append(upper[-1])
            continue
        # Accepted leaves plus pending leaves are the minimum final count.
        if len(low)-1+len(pending)+2>MAX_CURVE_SEGMENTS or depth>=32:
            raise ModelError('MODEL_LIMIT','Curve mesh deviation exceeds the adaptive subdivision budget.')
        ll,lr=split(lower); ul,ur=split(upper)
        pending.append((lr,ur,depth+1)); pending.append((ll,ul,depth+1))
    return low,high

def angular_effective_deviation(shape, deviation, angle_deg):
    """Conservative chord deviation for an angular display tolerance.

    For curved analytic families whose tessellation is deviation-driven, a
    maximum angular step theta is converted to the sagitta of a circle with the
    largest characteristic radius present in the shape.  Using the largest
    radius is conservative for smaller radii of the same family.  Fixed-grid
    families (generic tensor-product patches, CSG display and some derived
    solid meshes) keep their source-family-dependent resolution; callers
    receive the scope so the approximation is never overclaimed.
    """
    radius = 0.0
    families = set()

    def note(name, values):
        nonlocal radius
        families.add(name)
        for value in values:
            if value is not None:
                radius = max(radius, abs(float(value)))

    for part in shape.get('primitives', []):
        kind = part.get('type')
        if kind == 'capsule':
            note(kind, [part.get('radius')])
        elif kind == 'cylinder':
            note(kind, [part.get('radius'), part.get('innerRadius')])
        elif kind == 'frustum':
            note(kind, [part.get('radius'), part.get('endRadius')])
        elif kind == 'ellipsoid':
            note(kind, list(part.get('radii', [])))
        elif kind == 'elliptic_rounded_box':
            note(kind, list(part.get('radii', [])))
        elif kind == 'rounded_box':
            note(kind, [part.get('size')])
        elif kind in ('torus', 'torus_sector'):
            major = part.get('majorRadiusSquared')
            note(kind, [part.get('minorRadius'), math.sqrt(float(major)) if major is not None else None])
    if not families or radius <= 0:
        return float(deviation), {'scope': 'no_deviation_driven_curved_family', 'applied': False,
                                  'families': sorted(families)}
    sagitta = radius * (1 - math.cos(math.radians(angle_deg) / 2))
    effective = max(min(float(deviation), sagitta), 0.0001)
    return effective, {'scope': 'deviation_driven_analytic_families', 'applied': True,
                       'families': sorted(families), 'conservativeRadiusMm': radius,
                       'angleStepDeg': float(angle_deg)}


def mesh(shape, deviation=.02):
    points, triangles = [], []
    def face(*ps):
        off=len(points); points.extend(tuple(float(v) for v in p) for p in ps)
        for i in range(1,len(ps)-1): triangles.extend((off,off+i,off+i+1))
    from geometry import exterior_box_faces
    if shape['primitives'][0]['type']=='box':
        for quad,_ in exterior_box_faces(shape['primitives']): face(*quad)
        return {'vertices':points,'triangles':triangles}
    if all(p['type']=='polyhedron' for p in shape['primitives']):
        from polyhedron import boundary
        for poly in boundary(shape['primitives']):
            # Interior fan preserves edge subdivisions shared with adjacent faces.
            center=tuple(sum(p[k] for p in poly)/len(poly) for k in range(3))
            for a,b in zip(poly,poly[1:]+poly[:1]): face(center,a,b)
        return {'vertices':points,'triangles':triangles}
    for p in shape['primitives']:
        if p['type']=='csg':
            import csg
            rendered=csg.display(p,deviation)
            for i in range(0,len(rendered['triangles']),3):
                face(*(rendered['vertices'][rendered['triangles'][i+j]] for j in range(3)))
        elif p['type']=='polygon_revolve':
            from polygon_revolve import mesh as revolve_mesh
            rendered=revolve_mesh(p,deviation)
            for i in range(0,len(rendered['triangles']),3):
                face(*(rendered['vertices'][rendered['triangles'][i+j]] for j in range(3)))
        elif p['type']=='parallel_loft':
            from parallel_loft import mesh as loft_mesh
            rendered=loft_mesh(p,str(deviation))
            for i in range(0,len(rendered['triangles']),3):
                face(*(rendered['vertices'][rendered['triangles'][i+j]] for j in range(3)))
        elif p['type']=='elliptic_rounded_box':
            from rounded_box import mesh as rounded_mesh
            rendered=rounded_mesh(p,str(deviation))
            for i in range(0,len(rendered['triangles']),3):
                face(*(rendered['vertices'][rendered['triangles'][i+j]] for j in range(3)))
        elif p['type']=='capsule':
            from capsule import mesh as capsule_mesh
            rendered=capsule_mesh(p,str(deviation))
            for i in range(0,len(rendered['triangles']),3):
                face(*(rendered['vertices'][rendered['triangles'][i+j]] for j in range(3)))
        elif p['type']=='affine_solid':
            # Frobenius norm bounds amplification of the source tessellation error.
            matrix=p['matrix']; stretch=math.sqrt(sum(float(value)**2 for row in matrix for value in row))
            rendered=mesh(p['source'],deviation/stretch)
            vertices=[tuple(sum(float(row[j])*point[j] for j in range(3))+float(offset) for row,offset in zip(matrix,p['translation'])) for point in rendered['vertices']]
            for i in range(0,len(rendered['triangles']),3):
                indices=rendered['triangles'][i:i+3]
                if p['determinant']<0: indices=list(reversed(indices))
                face(*(vertices[index] for index in indices))
        elif p['type']=='curve_prism':
            from sketch import world,add,mul
            low,high=_curve_prism_samples(p,deviation)
            bottom=[world(p['frame'],q) for q in low]; top=[world(p['frame'],q) for q in high]; shift=mul(p['frame']['normal'],p['height'])
            for i in range(len(low)-1):
                a,b,c,d=bottom[i],bottom[i+1],top[i+1],top[i]
                # Triangulate each convex vertical-in-profile strip; endpoints may collapse at a lens tip.
                for triangle in ((a,c,b),(a,d,c)):
                    from sketch import cross,sub
                    if any(cross(sub(triangle[1],triangle[0]),sub(triangle[2],triangle[0]))):
                        face(*triangle); face(*(add(q,shift) for q in reversed(triangle)))
            boundary=bottom+list(reversed(top))
            for a,b in zip(boundary,boundary[1:]+boundary[:1]):
                if a!=b: face(a,b,add(b,shift),add(a,shift))
        elif p['type'] in ('polyhedron','surface_shell'):
            for poly in p['faces']: face(*poly)
        elif p['type'] in ('exact_surface','graph_solid'):
            from surface import evaluate_surface
            from surface_ops import domains
            from sketch import add
            patch=p if p['type']=='exact_surface' else p['patch']; surf=patch['surface']
            if 'uvLoop' in patch:
                from surface_ops import planar_polygon
                from prism import triangulate
                xyz=planar_polygon(patch)
                for i,j,k in triangulate(patch['uvLoop']): face(xyz[i],xyz[j],xyz[k])
                continue
            n=max(12,min(32,max(surf['uDegree'],surf['vDegree'])*8)); ur,vr=domains(patch)
            grid=[[evaluate_surface(surf,ur[0]+(ur[1]-ur[0])*Q(i,n),vr[0]+(vr[1]-vr[0])*Q(j,n)) for j in range(n+1)] for i in range(n+1)]
            if p['type']=='exact_surface':
                for i in range(n):
                    for j in range(n): face(grid[i][j],grid[i+1][j],grid[i+1][j+1],grid[i][j+1])
            else:
                from surface_ops import certify_graph
                _,_,_,det=certify_graph(patch); d=p['displacement']; reverse=det*d<0
                def oriented(*pts): face(*reversed(pts)) if reverse else face(*pts)
                delta=(0,0,d)
                for i in range(n):
                    for j in range(n):
                        a,b,c,e=grid[i][j],grid[i+1][j],grid[i+1][j+1],grid[i][j+1]
                        oriented(a,e,c,b); oriented(add(a,delta),add(b,delta),add(c,delta),add(e,delta))
                boundary=grid[0][::-1]+[grid[i][0] for i in range(1,n+1)]+grid[n][1:]+[grid[i][n] for i in range(n-1,0,-1)]
                for a,b in zip(boundary,boundary[1:]+boundary[:1]): oriented(a,b,add(b,delta),add(a,delta))
        elif p['type']=='frustum':
            from cone import mesh as cone_mesh
            rendered=cone_mesh(p,str(deviation))
            for i in range(0,len(rendered['triangles']),3):
                face(*(rendered['vertices'][rendered['triangles'][i+j]] for j in range(3)))
        elif p['type']=='ellipsoid':
            from ellipsoid import mesh as ellipsoid_mesh
            rendered=ellipsoid_mesh(p,str(deviation))
            for i in range(0,len(rendered['triangles']),3):
                face(*(rendered['vertices'][rendered['triangles'][i+j]] for j in range(3)))
        elif p['type']=='rounded_box':
            b=p['base']; r=float(p['size']); selected=set(p['corners']); outline=[]
            corners=[(b['min'][0],b['min'][1],-1,-1),(b['max'][0],b['min'][1],1,-1),(b['max'][0],b['max'][1],1,1),(b['min'][0],b['max'][1],-1,1)]
            starts=[math.pi,-math.pi/2,0,math.pi/2]
            for (cx,cy,sx,sy),start in zip(corners,starts):
                if (cx,cy) in selected and p['mode']=='fillet':
                    center=(float(cx-sx*p['size']),float(cy-sy*p['size']))
                    for j in range(8):
                        angle=start+math.pi*j/16
                        outline.append((center[0]+r*math.cos(angle),center[1]+r*math.sin(angle)))
                elif (cx,cy) in selected:
                    if sx<0 and sy<0: outline.extend([(float(cx),float(cy+p['size'])),(float(cx+p['size']),float(cy))])
                    elif sx>0 and sy<0: outline.extend([(float(cx-p['size']),float(cy)),(float(cx),float(cy+p['size']))])
                    elif sx>0 and sy>0: outline.extend([(float(cx),float(cy-p['size'])),(float(cx-p['size']),float(cy))])
                    else: outline.extend([(float(cx+p['size']),float(cy)),(float(cx),float(cy-p['size']))])
                else: outline.append((float(cx),float(cy)))
            from prism import triangulate
            z0,z1=map(float,(b['min'][2],b['max'][2])); low=[(x,y,z0) for x,y in outline]; high=[(x,y,z1) for x,y in outline]
            for a,bp,c in triangulate(outline): face(low[c],low[bp],low[a]); face(high[a],high[bp],high[c])
            for i in range(len(outline)):
                j=(i+1)%len(outline); face(low[i],low[j],high[j],high[i])
        elif p['type']=='prism':
            from prism import vertices, triangulate
            a,b=vertices(p)
            for i,j,k in triangulate(p['polygon']): face(a[k],a[j],a[i]); face(b[i],b[j],b[k])
            for i in range(len(a)):
                j=(i+1)%len(a); face(a[i],a[j],b[j],b[i])
        elif p['type']=='torus_sector':
            from torus_sector import mesh as torus_sector_mesh
            rendered=torus_sector_mesh(p,str(deviation))
            for i in range(0,len(rendered['triangles']),3):
                face(*(rendered['vertices'][rendered['triangles'][i+j]] for j in range(3)))
        elif p['type']=='torus':
            def unit(v):
                v=tuple(map(float,v)); length=math.hypot(*v); return tuple(x/length for x in v)
            from sketch import cross
            w=unit(p['axisDirection']); x=unit(p['radialDirection']); y=cross(w,x); o=tuple(map(float,p['center'])); R=math.sqrt(float(p['majorRadiusSquared'])); r=float(p['minorRadius'])
            world_scale=max(abs(value) for value in o)+R+r
            if 256*math.ulp(world_scale)>deviation/2:
                raise ModelError('DISPLAY_PRECISION_LOSS','Requested torus display precision is below floating-coordinate resolution.')
            # Reserve half the budget for floating evaluation. Independent
            # angular chord bounds share the rest, including mixed curvature.
            angular_deviation=deviation/8
            def count(rad): return max(12,math.ceil(math.pi/(2*math.asin(math.sqrt(min(1,angular_deviation/(2*rad)))))))
            m,n=count(R+r),count(r)
            if m*n>500000: raise ModelError('MESH_TOO_LARGE','Requested torus mesh exceeds 500,000 cells.')
            def point(i,j):
                u,v=math.tau*(i%m)/m,math.tau*(j%n)/n; d=R+r*math.cos(v); h=r*math.sin(v)
                return tuple(o[k]+d*(x[k]*math.cos(u)+y[k]*math.sin(u))+w[k]*h for k in range(3))
            for i in range(m):
                for j in range(n): face(point(i,j),point(i+1,j),point(i+1,j+1),point(i,j+1))
        else:
            R,r=float(p['radius']),float(p['innerRadius']); a,b=tuple(map(float,p['start'])),tuple(map(float,p['end'])); x,y=p['xAxis'],p['yAxis']
            # Sagitta = 2R sin²(pi/(2n)); this avoids cancellation for fine settings.
            S=float(p.get('endRadius',R)); n=max(12,math.ceil(math.pi/(2*math.asin(math.sqrt(min(1,deviation/(2*max(R,S))))))))
            if n>65536: raise ModelError('MESH_TOO_LARGE','The selected mesh precision requires over 65,536 segments per circle.')
            def point(c,rad,i):
                t=math.tau*(i%n)/n; u,w=math.cos(t)*rad,math.sin(t)*rad
                return tuple(c[j]+float(x[j])*u+float(y[j])*w for j in range(3))
            for i in range(n):
                A,B,C,D=point(a,R,i),point(a,R,i+1),point(b,S,i+1),point(b,S,i)
                face(A,B,C,D)
                if not r: face(a,B,A); face(b,D,C)
                else:
                    E,F,G,H=point(a,r,i),point(a,r,i+1),point(b,r,i+1),point(b,r,i)
                    face(F,E,H,G); face(A,E,F,B); face(D,C,G,H)
    return {'vertices':points,'triangles':triangles}


def display(built):
    from sketch import world
    lines=[]
    for n in built['nodes'].values():
        if 'curve' in n:
            from spatial_curve import sample
            lines.extend(sample(n['curve'])['polylines'])
        if 'solved' not in n: continue
        for e in n['solved']['entities']:
            if e.get('construction') or e['type']=='point': continue
            if e['type']=='line': ps=[e['start'],e['end']]
            elif e['type'] in ('bezier','nurbs'):
                from surface import evaluate_curve
                lo,hi=e['domain']; ps=[evaluate_curve(e,lo+(hi-lo)*Q(i,96)) for i in range(97)]
            else:
                start,sweep=map(float,(e.get('startAngle',0),e.get('sweepAngle',360))); r=float(e['radius']); x,y=map(float,e['center'])
                ps=[(x+r*math.cos(math.radians(start+sweep*i/72)),y+r*math.sin(math.radians(start+sweep*i/72))) for i in range(73)]
            lines.append([tuple(map(float,world(n['frame'],p))) for p in ps])
    bodies=[]
    from assembly import point
    def rendered(s):
        if s.get('sourceKind')=='mesh':
            result={'vertices':s['vertices'],'triangles':[i for f in s['faces'] for i in f]}
            appearance=s.get('appearance')
            if appearance:
                materials=appearance['materials']
                colors=[materials.get(name) if name is not None else None for name in appearance['faceMaterials']]
                if any(color is not None for color in colors): result['triangleColors']=colors
            return result
        def span(p):
            if p['type']=='csg':
                return max((span(part) for side in ('left','right') for part in p[side]['primitives']), default=1.0)
            if p['type']=='exact_surface': return 1
            if p['type']=='polygon_revolve': return max(float(r) for loop in p['profiles'] for r,z in loop)
            if p['type']=='parallel_loft': return max(sum(abs(float(value)) for value in section[key]) for section in p['sections'] for key in ('u','v'))
            if p['type'] in ('ellipsoid','elliptic_rounded_box'): return max(map(float,p['radii']))
            if p['type'] in ('torus','torus_sector'): return math.sqrt(float(p['majorRadiusSquared']))+float(p['minorRadius'])
            return float(max(p.get('radius',0),p.get('endRadius',0)))
        return mesh(s,max(.02,max((span(p)/2000 for p in s['primitives']),default=0)))
    defs=built.get('active',{}) | built.get('meshes',{})
    occurrences=built.get('occurrences',{})
    instance_parts={o['partId'] for o in occurrences.values()}
    cache={}; colors=built.get('colors',{})
    for k,s in defs.items():
        if k not in instance_parts: bodies.append({'id':k,'color':colors.get(k),'sourceKind':'exact_surface' if s.get('primitives',[{}])[0].get('type')=='exact_surface' else 'native',**rendered(s)})
    for k,o in occurrences.items():
        pid=o['partId']
        if pid is None: continue
        if pid not in cache: cache[pid]=rendered(defs[pid])
        m=cache[pid]
        body={'id':k,'color':colors.get(k,colors.get(pid)),'vertices':[point(o['worldPlacement'],p) for p in m['vertices']],'triangles':m['triangles']}
        if 'triangleColors' in m: body['triangleColors']=m['triangleColors']
        bodies.append(body)
    # Scene values are display numbers; exact strings belong to MCP and .t3bp only.
    for b in bodies: b['vertices']=[tuple(map(float,p)) for p in b['vertices']]
    return {'bodies':bodies,'lines':lines}


def stl(path,shapes,deviation):
    from assembly import point
    items=[]
    for s,frame in shapes:
        m={'vertices':s['vertices'],'triangles':[i for f in s['faces'] for i in f]} if s.get('sourceKind')=='mesh' else mesh(s,float(deviation))
        if frame is not None: m['vertices']=[point(frame,p) for p in m['vertices']]
        items.append(m)
    with open(path,'wb') as file:
        file.write(b'T3D Builder binary STL'.ljust(80,b'\0')); file.write(struct.pack('<I',sum(len(m['triangles'])//3 for m in items)))
        for m in items:
            pts,t=m['vertices'],m['triangles']
            for i in range(0,len(t),3):
                a,b,c=(pts[t[i+j]] for j in range(3))
                # Validate stored float32 coordinates, not just transient doubles.
                a,b,c=(struct.unpack('<3f',struct.pack('<3f',*p)) for p in (a,b,c))
                x,y,z=(b[j]-a[j] for j in range(3)); u,v,w=(c[j]-a[j] for j in range(3)); d=(y*w-z*v,z*u-x*w,x*v-y*u)
                length=math.hypot(*d)
                if not length: raise ModelError('EXPORT_PRECISION_LOSS','STL float32 cannot represent these triangles. Recenter or rescale the model.')
                file.write(struct.pack('<12fH',*(f/length for f in d),*a,*b,*c,0))


def _weld_mesh(vertices, triangles):
    """Share coincident display vertices so the OBJ carries welded topology.

    ``mesh`` emits independent vertices per face while tessellating.  That is
    fine for drawing but many OBJ consumers treat every face as an isolated
    shell island when indices are duplicated, which looks like an empty/hollow
    shell and breaks topology-aware import.  Welding by exact float position
    keeps the same geometry with watertight shared indices.
    """
    index={}; welded=[]; remap=[]
    for point in vertices:
        key=tuple(float(value) for value in point)
        slot=index.get(key)
        if slot is None:
            slot=len(welded); index[key]=slot; welded.append(key)
        remap.append(slot)
    return welded,[remap[i] for i in triangles]


def obj(objects):
    from assembly import point
    from io import StringIO
    geo,mtl=StringIO(),StringIO(); geo.write('# T3D Builder - units mm\n'); used=set()
    def material_name(color):
        name='rgb_'+color[1:]
        if name not in used:
            used.add(name); rgb=[int(color[j:j+2],16)/255 for j in (1,3,5)]
            mtl.write(f'newmtl {name}\nKd '+ ' '.join(format(k,'.17g') for k in rgb)+'\nillum 1\n\n')
        return name
    prepared=[]
    for i,(shape,frame,color) in enumerate(objects,1):
        if shape.get('sourceKind')=='mesh':
            m={'vertices':shape['vertices'],'faces':shape['faces']}
        else:
            m=mesh(shape,.01)
            m['vertices'],m['triangles']=_weld_mesh(m['vertices'],m['triangles'])
        positions=[point(frame,p) if frame is not None else p for p in m['vertices']]
        faces=m.get('faces')
        appearance=shape.get('appearance') if faces is not None else None
        materials=appearance['materials'] if appearance else {}
        assignments=appearance['faceMaterials'] if appearance else []
        triangles=faces if faces is not None else [m['triangles'][j:j+3] for j in range(0,len(m['triangles']),3)]
        prepared.append((i,positions,triangles,materials,assignments,color))
    # Standard OBJ ordering: every vertex first, then objects/faces. Some slicer
    # parsers (Orca-family) build their index array from the whole coordinate
    # stream before validating faces, so interleaved vertices/faces are fragile.
    for _,positions,_,_,_,_ in prepared:
        for p in positions:
            geo.write('v '+' '.join(format(float(k),'.17g') for k in p)+'\n')
    offset=1
    for i,positions,triangles,materials,assignments,color in prepared:
        geo.write(f'o component_{i}\n')
        active_material=None
        for face_index,face in enumerate(triangles):
            face_color=materials.get(assignments[face_index]) if face_index<len(assignments) and assignments[face_index] is not None else None
            name=material_name(face_color or color)
            if name!=active_material:
                geo.write(f'usemtl {name}\n'); active_material=name
            geo.write('f '+' '.join(str(offset+k) for k in face)+'\n')
        offset+=len(positions)
    return geo.getvalue().encode('ascii'),mtl.getvalue().encode('ascii')
