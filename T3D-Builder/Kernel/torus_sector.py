"""Exact partial ring-torus solids for rational quarter-turn sectors."""
import math
from sketch import Q,ModelError,number,dot,cross,add,sub,mul,v,unsupported


def make(center,axis,radial,minor_radius,angle,params,sweep_cos=None,sweep_sin=None,direction=1):
    axis=v(axis,3,params); radial=v(radial,3,params); center=v(center,3,params)
    minor=number(minor_radius,params)
    if not any(axis) or not any(radial) or minor<=0: raise ModelError('INVALID_PARAMETER','Rotation axis, radial vector and profile radius must be nonzero.')
    if dot(axis,radial): raise ModelError('INVALID_PARAMETER','Circle center offset must be perpendicular to the revolution axis.')
    squared=dot(radial,radial)
    if squared<=minor*minor: unsupported('Revolution profile must remain strictly outside the rotation axis.')
    if dot(axis,axis)!=1: unsupported('Partial torus currently requires an exact rational unit revolution axis.')
    if direction not in (-1,1): raise ModelError('INVALID_PARAMETER','sweepDirection must be +1 or -1.')
    if sweep_cos is not None or sweep_sin is not None:
        if sweep_cos is None or sweep_sin is None:
            raise ModelError('INVALID_PARAMETER','sweepCos and sweepSin must be supplied together.')
        cosine,sine=number(sweep_cos,params),number(sweep_sin,params)
        if cosine*cosine+sine*sine!=1 or (cosine==1 and sine==0):
            raise ModelError('INVALID_PARAMETER','sweepCos and sweepSin must define a nonzero exact rational unit-circle endpoint.')
        angle_degrees=None
        magnitude_sine=sine
        sine*=direction
    else:
        angle_degrees=number(angle,params)
        if angle_degrees==0 or abs(angle_degrees)>=360:
            raise ModelError('INVALID_PARAMETER','Partial sweep angle must be nonzero and strictly less than 360 degrees.')
        magnitude=abs(angle_degrees)
        exact={Q(90):(Q(0),Q(1)),Q(180):(Q(-1),Q(0)),Q(270):(Q(0),Q(-1))}
        if magnitude not in exact:
            unsupported('This angle is not exactly representable by rational sine/cosine. Supply sweepCos/sweepSin on the rational unit circle.')
        cosine,magnitude_sine=exact[magnitude]
        direction=1 if angle_degrees>0 else -1
        sine=magnitude_sine*direction
    end=tuple(cosine*radial[i]+(1-cosine)*axis[i]*dot(axis,radial)+sine*cross(axis,radial)[i] for i in range(3))
    return {'type':'torus_sector','center':center,'axisDirection':axis,'startRadial':radial,
            'endRadial':end,'majorRadiusSquared':squared,'minorRadius':minor,
            'sweepAngleDegrees':angle_degrees,'sweepCos':cosine,'sweepSin':magnitude_sine,
            'sweepDirection':direction}


def contains(p,point):
    delta=sub(point,p['center']); axis=p['axisDirection']; axis2=dot(axis,axis)
    axial=dot(delta,axis); radial=sub(delta,mul(axis,axial/axis2)); rho2=dot(radial,radial)
    major2=p['majorRadiusSquared']; minor2=p['minorRadius']**2
    q=rho2+axial**2/axis2+major2-minor2
    tube=q*q-4*rho2*major2
    if tube>0:return 'outside'
    start=cross(axis,p['startRadial']); end=cross(axis,p['endRadial'])
    first=dot(start,radial); last=dot(end,radial)
    sign=p['sweepDirection']
    first*=sign; last*=sign
    if p['sweepSin']>=0:
        sector=first>=0 and last<=0
    else:
        sector=first>=0 or last<=0
    if not sector:return 'outside'
    start_boundary=first==0 and dot(p['startRadial'],radial)>=0
    end_boundary=last==0 and dot(p['endRadial'],radial)>=0
    return 'boundary' if tube==0 or start_boundary or end_boundary else 'inside'


def measure(p):
    """Closed-form unit-density moments for a circular meridian sector."""
    from exact_expr import add as scalar_add, multiply, divide
    from mass_properties import from_local_moments

    major_squared=p['majorRadiusSquared']
    minor_squared=p['minorRadius']**2
    major={'sqrt':major_squared}
    if p['sweepAngleDegrees'] is not None:
        radians={'piFactor':abs(p['sweepAngleDegrees'])/180}
    else:
        radians={'type':'atan2Positive','sin':p['sweepSin'],'cos':p['sweepCos']}
    cosine,sine=p['sweepCos'],p['sweepSin']
    direction=p['sweepDirection']
    axis=p['axisDirection']; radial=p['startRadial']
    tangent=cross(axis,radial)
    axes=[[divide(component,major) for component in vector]
          for vector in (radial,tangent)]+[axis]

    # In unit radial/tangent/axial coordinates, s=R+u and z=w on
    # u*u+w*w <= r*r. The volume Jacobian is s. Disk integration gives
    # integral(s)=pi*R*r*r, integral(s*s)=pi*r*r*(R*R+r*r/4),
    # integral(s*s*s)=pi*R*r*r*(R*R+3*r*r/4), and
    # integral(s*z*z)=pi*R*r**4/4. Odd axial moments vanish.
    disk_volume=multiply({'piFactor':minor_squared},major)
    volume=multiply(disk_volume,radians)
    radial_first={'piFactor':minor_squared*(major_squared+minor_squared/4)}
    radial_second=multiply(disk_volume,major_squared+3*minor_squared/4)
    cos_squared=scalar_add(multiply(Q(1,2),radians),sine*cosine/2)
    sin_squared=scalar_add(multiply(Q(1,2),radians),-sine*cosine/2)
    cos_sin=direction*sine*sine/2
    first=[multiply(radial_first,sine),
           multiply(radial_first,direction*(1-cosine)),Q(0)]
    rr=multiply(radial_second,cos_squared)
    tt=multiply(radial_second,sin_squared)
    rt=multiply(radial_second,cos_sin)
    zz=multiply(volume,minor_squared/4)
    second=[[rr,rt,Q(0)],[rt,tt,Q(0)],[Q(0),Q(0),zz]]
    tensors=from_local_moments(p['center'],axes,volume,first,second)
    curved=multiply({'piFactor':2*p['minorRadius']},major,radians)
    caps={'piFactor':2*minor_squared}
    return {**tensors,'geometryKind':'solid',
            'solidRepresentation':'exact_analytic_partial_torus',
            'volumeMm3':volume,'areaMm2':scalar_add(curved,caps),
            'massPropertyRepresentation':'exact_closed_form','angleRadians':radians,
            'bounds':bounds(p),'boundsStatus':'exact_quadratic_extrema'}



def bounds(p,matrix=None,translation=None):
    """Exact endpoint/stationary support bounds of a regular torus sector.

    Ring regularity R>r makes both support derivatives have the sign of
    the centerline derivative. Interior extrema thus have zero projected
    tangent; no numerical angular optimization or sampling is required.
    """
    from math import isqrt
    from ray_query import _Quadratic
    from exact_expr import add as scalar_add
    import affine

    matrix=affine.IDENTITY if matrix is None else matrix
    translation=(Q(0),)*3 if translation is None else translation
    center=add(affine._apply(matrix,p['center']),translation)
    tangent=cross(p['axisDirection'],p['startRadial'])
    end_tangent=cross(p['axisDirection'],p['endRadial'])
    cosine,sine=p['sweepCos'],p['sweepSin']

    def within(x,y):
        y*=p['sweepDirection']
        last=cosine*y-sine*x
        return (y>=0 and last<=0) if sine>=0 else (y>=0 or last<=0)

    result={'min':[],'max':[]}
    for coordinate,row in enumerate(matrix):
        squared=dot(row,row)
        radial=dot(row,p['startRadial']); lateral=dot(row,tangent)
        end_radial=dot(row,p['endRadial']); end_lateral=dot(row,end_tangent)
        projected_squared=radial**2+lateral**2
        numerator,denominator=isqrt(squared.numerator),isqrt(squared.denominator)
        rational_norm=(Q(numerator,denominator)
                       if numerator*numerator==squared.numerator and denominator*denominator==squared.denominator
                       else None)
        for operation,sign in (('min',-1),('max',1)):
            candidates=[_Quadratic(center[coordinate]+offset,sign*p['minorRadius'],
                                   squared-side**2/p['majorRadiusSquared'])
                        for offset,side in ((radial,lateral),(end_radial,end_lateral))]
            symbolic=[]
            if projected_squared and within(sign*radial,sign*lateral):
                if rational_norm is not None:
                    candidates.append(_Quadratic(center[coordinate]+sign*p['minorRadius']*rational_norm,
                                                 sign,projected_squared))
                else:
                    symbolic.append(scalar_add(center[coordinate],
                                               {'factor':sign,'sqrt':projected_squared},
                                               {'factor':sign*p['minorRadius'],'sqrt':squared}))
            best=candidates[0]
            for candidate in candidates[1:]:
                if candidate.compare(best)*sign>0:
                    best=candidate
            result[operation].append(affine._extremum(operation,[best.symbolic(),*symbolic])
                                     if symbolic else best.symbolic())
    return {key:tuple(value) for key,value in result.items()}


def mesh(p,deviation):
    limit=Q(deviation)
    if limit<=0:raise ModelError('INVALID_PARAMETER','Display deviation must be positive.')
    major=math.sqrt(float(p['majorRadiusSquared'])); minor=float(p['minorRadius'])
    angle=math.atan2(float(p['sweepSin']),float(p['sweepCos'])) % math.tau
    def segments(radius,span):
        if span==0:return 1
        return max(1,math.ceil(span/(2*math.asin(math.sqrt(min(1,mesh_limit/(2*radius)))))))
    mesh_limit=float(limit)/8
    around=max(2,math.ceil(angle/(math.pi/2)),segments(major+minor,angle))
    tube=max(3,segments(minor,math.tau))
    if around*tube>500000:raise ModelError('MESH_TOO_LARGE','Partial torus display exceeds the cell budget.')
    axis=tuple(map(float,p['axisDirection'])); axis_norm=math.sqrt(sum(x*x for x in axis)); axis=tuple(x/axis_norm for x in axis)
    radial=tuple(map(float,p['startRadial'])); major_value=math.sqrt(sum(x*x for x in radial)); x=tuple(q/major_value for q in radial)
    y=tuple(axis[i]*x[j]-axis[j]*x[i] for i,j in ((1,2),(2,0),(0,1)))
    center=tuple(map(float,p['center'])); vertices=[]; triangles=[]
    world_scale=max(abs(value) for value in center)+major+minor
    if Q.from_float(256*math.ulp(world_scale))>limit/2:
        raise ModelError('DISPLAY_PRECISION_LOSS','Requested torus display precision is below floating-coordinate resolution.')
    for i in range(around+1):
        theta=angle*i/around*p['sweepDirection']
        for j in range(tube):
            phi=math.tau*j/tube; d=major+minor*math.cos(phi); h=minor*math.sin(phi)
            vertices.append(tuple(center[k]+d*(x[k]*math.cos(theta)+y[k]*math.sin(theta))+axis[k]*h for k in range(3)))
    for i in range(around):
        for j in range(tube):
            a=i*tube+j; b=i*tube+(j+1)%tube; c=(i+1)*tube+(j+1)%tube; d=(i+1)*tube+j
            faces=(a,d,c,a,c,b)
            triangles.extend(faces if p['sweepDirection']>0 else (faces[2],faces[1],faces[0],faces[5],faces[4],faces[3]))
    # The (radial, axial) disk basis has normal -tangent.
    for ring,reverse in ((0,False),(around,True)):
        theta=angle*ring/around*p['sweepDirection']
        reverse=reverse if p['sweepDirection']>0 else not reverse
        center_id=len(vertices)
        vertices.append(tuple(center[k]+major*(x[k]*math.cos(theta)+y[k]*math.sin(theta)) for k in range(3)))
        for j in range(tube):
            a=ring*tube+j; b=ring*tube+(j+1)%tube
            triangles.extend((center_id,b,a) if reverse else (center_id,a,b))
    return {'vertices':vertices,'triangles':triangles}


def topology(p,body_id):
    from native_topology import _Boundary
    boundary=_Boundary(body_id); rings=[]; axis=p['axisDirection']
    for radial in (p['startRadial'],p['endRadial']):
        boundary.edge({'type':'torus_sector_cap_loop','center':add(p['center'],radial),
                       'axisDirection':p['axisDirection'],'majorRadial':radial,'minorRadius':p['minorRadius']})
    faces=[]; edge_ids=list(boundary.edges)
    boundary.face({'type':'plane','origin':add(p['center'],p['startRadial']),'normal':mul(cross(p['axisDirection'],p['startRadial']),-1 if p['sweepDirection']>0 else 1),
                   'boundaryKind':'minor_circle','ellipseBoundary':{'type':'circle','center':add(p['center'],p['startRadial']),
                                  'radius':p['minorRadius'],'normal':cross(axis,p['startRadial'])}},[edge_ids[0]],token='start-cap')
    boundary.face({'type':'plane','origin':add(p['center'],p['endRadial']),'normal':mul(cross(p['axisDirection'],p['endRadial']),1 if p['sweepDirection']>0 else -1),
                   'boundaryKind':'minor_circle','ellipseBoundary':{'type':'circle','center':add(p['center'],p['endRadial']),
                                  'radius':p['minorRadius'],'normal':cross(axis,p['endRadial'])}},[edge_ids[1]],token='end-cap')
    boundary.face({'type':'torus_sector','center':p['center'],'axisDirection':p['axisDirection'],
                   'startRadial':p['startRadial'],'endRadial':p['endRadial'],'majorRadiusSquared':p['majorRadiusSquared'],
                   'minorRadius':p['minorRadius']},edge_ids,token='toroidal-band')
    return boundary.finish(closed=True)
