"""Exact multi-section disk/ellipse lofts on ordered parallel datum planes."""
import math
from sketch import Q, ModelError, number, v, add, sub, mul, dot, cross, world, unsupported


def _linear(a,b): return [a,b-a]
def _multiply(a,b):
    result=[Q(0)]*(len(a)+len(b)-1)
    for i,x in enumerate(a):
        for j,y in enumerate(b): result[i+j]+=x*y
    return result

def _sum(polynomials):
    result=[]
    for polynomial in polynomials:
        result.extend([Q(0)]*max(0,len(polynomial)-len(result)))
        for i,value in enumerate(polynomial): result[i]+=value
    return result

def _integral(polynomial): return sum(value/Q(i+1) for i,value in enumerate(polynomial))
def _eval(polynomial,t): return sum(value*t**i for i,value in enumerate(polynomial))
def _mix(first,second,t): return add(first,mul(sub(second,first),t))


def make(spec,nodes,params):
    sections=spec.get('sections')
    if not isinstance(sections,list) or not 2<=len(sections)<=64:
        raise ModelError('INVALID_LOFT','sections must contain 2..64 parallel circular profiles.',path='sections')
    if any(key in spec for key in ('guides','guideIds','guideCurves','guideCurveIds')):
        unsupported('Guide-constrained lofting requires a general exact loft solver.')
    frames=[]
    for index,section in enumerate(sections):
        node=nodes.get(section.get('sketchId'),{})
        if 'solved' not in node: raise ModelError('INVALID_REFERENCE','Each section must reference a sketch.',path=f'sections[{index}].sketchId')
        import geometry
        loops=geometry.profile(node,section.get('loops'))
        if len(loops)!=1 or len(loops[0])!=1 or loops[0][0]['type']!='circle':
            unsupported('Parallel elliptical loft currently needs one circle per section, optionally scaled into an ellipse.')
        circle=loops[0][0]; frame=node['frame']
        scale=section.get('scale',[1,1])
        if not isinstance(scale,list) or len(scale)!=2: raise ModelError('INVALID_LOFT','Section scale must contain two positive exact values.')
        sx,sy=(number(value,params) for value in scale)
        if sx<=0 or sy<=0: raise ModelError('INVALID_LOFT','Section scale values must be positive.')
        frames.append({'center':world(frame,circle['center']),
                       'u':mul(frame['xAxis'],circle['radius']*sx),
                       'v':mul(frame['yAxis'],circle['radius']*sy),
                       'normal':frame['normal']})
    axis=frames[0]['normal']
    first_height=dot(sub(frames[1]['center'],frames[0]['center']),axis)
    if not first_height: raise ModelError('INVALID_LOFT','Consecutive sections must have distinct plane offsets.')
    if first_height<0: axis=mul(axis,-1)
    for frame in frames:
        if any(cross(axis,frame.pop('normal'))): unsupported('Elliptical loft section planes must be parallel.')
        if dot(cross(frame['u'],frame['v']),axis)<0: frame['v']=mul(frame['v'],-1)
    for left,right in zip(frames,frames[1:]):
        height=dot(sub(right['center'],left['center']),axis)
        if height<=0: raise ModelError('INVALID_LOFT','Section planes must be strictly ordered in one axial direction.')
        du,dv=sub(right['u'],left['u']),sub(right['v'],left['v'])
        jacobian=[dot(axis,cross(left['u'],left['v'])),
                  dot(axis,add(cross(du,left['v']),cross(left['u'],dv))),dot(axis,cross(du,dv))]
        candidates=[Q(0),Q(1)]
        if jacobian[2]:
            extremum=-jacobian[1]/(2*jacobian[2])
            if 0<extremum<1: candidates.append(extremum)
        if min(_eval(jacobian,t) for t in candidates)<=0:
            raise ModelError('SELF_INTERSECTING_LOFT','Interpolated ellipse frame collapses or reverses orientation. Add intermediate section frames.')
    return {'type':'parallel_loft','axis':axis,'sections':frames,
            'regularityProof':'ordered_parallel_planes_and_strict_positive_quadratic_cross_section_determinant'}


def contains(primitive,point):
    frames=primitive['sections']; axis=primitive['axis']
    for index,(left,right) in enumerate(zip(frames,frames[1:])):
        height=dot(sub(right['center'],left['center']),axis)
        position=dot(sub(point,left['center']),axis)
        if not 0<=position<=height: continue
        t=position/height
        center,u,vv=(_mix(left[key],right[key],t) for key in ('center','u','v'))
        q=sub(point,center)
        uu,uv,vv2=dot(u,u),dot(u,vv),dot(vv,vv)
        determinant=uu*vv2-uv*uv
        x=(dot(q,u)*vv2-dot(q,vv)*uv)/determinant
        y=(dot(q,vv)*uu-dot(q,u)*uv)/determinant
        radial=x*x+y*y
        if radial>1: return 'outside'
        cap=(index==0 and position==0) or (index==len(frames)-2 and position==height)
        return 'boundary' if radial==1 or cap else 'inside'
    return 'outside'


def bounds(primitive,matrix=None,translation=None):
    from affine import IDENTITY,_apply,_offset_root,_extremum
    matrix=IDENTITY if matrix is None else matrix
    translation=(Q(0),)*3 if translation is None else translation
    frames=[{'center':add(_apply(matrix,frame['center']),translation),
             'u':_apply(matrix,frame['u']),'v':_apply(matrix,frame['v'])} for frame in primitive['sections']]
    # Support of each interpolated disk is bounded by the endpoint supports
    # because a norm of affine vectors is convex. All endpoint extrema occur.
    return {key:tuple(_extremum(key,[_offset_root(frame['center'][i],sign,frame['u'][i]**2+frame['v'][i]**2)
                                   for frame in frames]) for i in range(3))
            for key,sign in (('min',-1),('max',1))}


def measure(primitive):
    frames=primitive['sections']; axis=primitive['axis']
    volume=Q(0); first=[Q(0)]*3; second=[[Q(0)]*3 for _ in range(3)]
    for left,right in zip(frames,frames[1:]):
        height=dot(sub(right['center'],left['center']),axis)
        u=[_linear(left['u'][i],right['u'][i]) for i in range(3)]
        vv=[_linear(left['v'][i],right['v'][i]) for i in range(3)]
        center=[_linear(left['center'][i],right['center'][i]) for i in range(3)]
        terms=[]
        for i,j,k in ((0,1,2),(1,2,0),(2,0,1)):
            terms.extend([[axis[i]*value for value in _multiply(u[j],vv[k])],
                          [-axis[i]*value for value in _multiply(u[k],vv[j])]])
        area=_sum(terms)
        volume+=height*_integral(area)
        for i in range(3):
            first[i]+=height*_integral(_multiply(area,center[i]))
            for j in range(3):
                cross_section=_sum([_multiply(center[i],center[j]),
                                    [value/4 for value in _multiply(u[i],u[j])],
                                    [value/4 for value in _multiply(vv[i],vv[j])]])
                second[i][j]+=height*_integral(_multiply(area,cross_section))
    centroid=tuple(value/volume for value in first)
    central=[[second[i][j]-volume*centroid[i]*centroid[j] for j in range(3)] for i in range(3)]
    def wrap(tensor): return [[{'piFactor':value} for value in row] for row in tensor]
    def inertia(tensor):
        trace=sum(tensor[i][i] for i in range(3))
        return [[(trace if i==j else Q(0))-tensor[i][j] for j in range(3)] for i in range(3)]
    return {'volumeMm3':{'piFactor':volume},'centroid':centroid,'bounds':bounds(primitive),
            'secondMoment':wrap(second),'centralSecondMoment':wrap(central),
            'inertiaTensor':wrap(inertia(second)),'centralInertiaTensor':wrap(inertia(central)),'momentUnits':'mm^5',
            'areaMm2':{'type':'surfaceIntegral','domain':{'sideSpans':frames,'t':[0,1],'theta':[0,{'piFactor':2}]},
                       'parameterization':'S(t,theta)=(1-t)*C0+t*C1+((1-t)*U0+t*U1)*cos(theta)+((1-t)*V0+t*V1)*sin(theta)',
                       'integrand':'norm(cross(dS/dt,dS/dtheta))','includeCaps':True,
                       'capAreaPiFactor':dot(axis,cross(frames[0]['u'],frames[0]['v']))+dot(axis,cross(frames[-1]['u'],frames[-1]['v']))}}


def mesh(primitive,deviation):
    limit=Q(deviation)
    if limit<=0: raise ModelError('INVALID_PARAMETER','Display deviation must be positive.')
    frames=primitive['sections']
    radius=max(sum(abs(value) for value in frame['u'])+sum(abs(value) for value in frame['v']) for frame in frames)
    required=16*Q(355,113)**2*radius/limit
    count=math.isqrt(required.numerator//required.denominator)
    if count*count<required: count+=1
    count=max(12,count)
    subdivisions=[]
    for left,right in zip(frames,frames[1:]):
        change=sum(abs(value) for value in sub(right['u'],left['u'])+sub(right['v'],left['v']))
        required_t=8*Q(355,113)*change/(limit*count)
        steps=max(1,(required_t.numerator+required_t.denominator-1)//required_t.denominator)
        subdivisions.append(steps)
    triangles_needed=2*count*(sum(subdivisions)+1)
    if triangles_needed>262144: raise ModelError('MESH_TOO_LARGE','Loft display mesh exceeds the triangle budget.',requiredTriangles=triangles_needed)
    scale=max(abs(float(value)) for frame in frames for value in frame['center'])+float(radius)
    if Q.from_float(256*math.ulp(scale))>limit/2:
        raise ModelError('DISPLAY_PRECISION_LOSS','Loft mesh precision is below floating coordinate resolution.')
    angles=[(math.cos(math.tau*j/count),math.sin(math.tau*j/count)) for j in range(count)]
    vertices=[]; triangles=[]; rings=[]
    def ring(frame):
        center,u,vv=(tuple(map(float,frame[key])) for key in ('center','u','v'))
        offset=len(vertices)
        vertices.extend(tuple(center[i]+u[i]*cosine+vv[i]*sine for i in range(3)) for cosine,sine in angles)
        rings.append(offset)
    ring(frames[0])
    for left,right,steps in zip(frames,frames[1:],subdivisions):
        for index in range(1,steps+1): ring({key:_mix(left[key],right[key],Q(index,steps)) for key in ('center','u','v')})
    for low,high in zip(rings,rings[1:]):
        for j in range(count):
            k=(j+1)%count
            triangles.extend((low+j,low+k,high+k,low+j,high+k,high+j))
    for frame,offset,reverse in ((frames[0],rings[0],True),(frames[-1],rings[-1],False)):
        center_index=len(vertices); vertices.append(tuple(map(float,frame['center'])))
        for j in range(count):
            k=(j+1)%count
            triangles.extend((center_index,offset+k,offset+j) if reverse else (center_index,offset+j,offset+k))
    return {'vertices':vertices,'triangles':triangles}


def section(primitive,frame):
    axis=primitive['axis']
    if any(cross(axis,frame['normal'])):
        unsupported('Parallel elliptical loft sections currently require a plane parallel to the loft profiles.')
    from sketch import uv
    for index,(left,right) in enumerate(zip(primitive['sections'],primitive['sections'][1:])):
        height=dot(sub(right['center'],left['center']),axis)
        position=dot(sub(frame['origin'],left['center']),axis)
        if not 0<=position<=height: continue
        t=position/height
        center,u,vv=(_mix(left[key],right[key],t) for key in ('center','u','v'))
        basis=[[dot(u,frame[key]),dot(vv,frame[key])] for key in ('xAxis','yAxis')]
        determinant=basis[0][0]*basis[1][1]-basis[0][1]*basis[1][0]
        inverse=[[basis[1][1]/determinant,-basis[0][1]/determinant],
                 [-basis[1][0]/determinant,basis[0][0]/determinant]]
        quadratic=[[sum(inverse[k][i]*inverse[k][j] for k in range(2)) for j in range(2)] for i in range(2)]
        local=uv(frame,center)
        linear=[-sum(quadratic[i][j]*local[j] for j in range(2)) for i in range(2)]
        constant=sum(local[i]*quadratic[i][j]*local[j] for i in range(2) for j in range(2))-1
        matrix=[[quadratic[0][0],quadratic[0][1],linear[0]],
                [quadratic[1][0],quadratic[1][1],linear[1]],[linear[0],linear[1],constant]]
        curve={'type':'ellipse','center':local,'worldCenter':center,'quadratic':quadratic,
               'radiusLevel':Q(1),'matrix':matrix,'frame':frame}
        cap=(index==0 and t==0) or (index==len(primitive['sections'])-2 and t==1)
        return {'curves':[] if cap else [curve],'coplanar':[curve] if cap else [],'points':[],
                'filledRegions':[{'boundary':curve,'interior':'quadratic_form_at_most_radiusLevel'}]}
    return {'curves':[],'coplanar':[],'points':[],'filledRegions':[]}


def topology(primitive,body_id):
    from native_topology import _Boundary
    boundary=_Boundary(body_id)
    frames=primitive['sections']; axis=primitive['axis']
    rings=[boundary.edge({'type':'ellipse','center':frame['center'],'uVector':frame['u'],'vVector':frame['v'],
                          'parameterDomain':[0,{'piFactor':2}],'closed':True}) for frame in frames]
    boundary.face({'type':'plane','origin':frames[0]['center'],'normal':mul(axis,-1),
                   'ellipseBoundary':{'u':frames[0]['u'],'v':frames[0]['v']}},[rings[0]],token='cap-start')
    for index,(left,right) in enumerate(zip(frames,frames[1:])):
        boundary.face({'type':'ruled_ellipse_loft','firstSection':left,'secondSection':right,
                       'regularityProof':primitive['regularityProof'],
},[rings[index],rings[index+1]],token=f'side-{index}')
    boundary.face({'type':'plane','origin':frames[-1]['center'],'normal':axis,
                   'ellipseBoundary':{'u':frames[-1]['u'],'v':frames[-1]['v']}},[rings[-1]],token='cap-end')
    return boundary.finish(closed=True)
