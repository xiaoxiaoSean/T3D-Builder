"""Exact full-turn and angular-sector revolutions of polygonal meridian regions.

Coordinates in each profile are (radius, axial height). Surface meshes are a
presentation only. Membership evaluates polygon predicates in Q(sqrt(rho^2)).
"""
from math import comb, isqrt
from sketch import Q, ModelError, number, v, add, sub, mul, dot, cross, planar_unit_direction, unsupported
import prism
import polygon_solid


def make(frame, loops, spec, params):
    sweep=_sweep(spec,params)
    origin=v(spec.get('axisOrigin'),3,params)
    axis=planar_unit_direction(frame,spec.get('axisDirection'),params,path='spec.axisDirection')
    if dot(sub(origin,frame['origin']),frame['normal']):
        raise ModelError('INVALID_AXIS','The revolution axis must lie in the sketch plane.',path='spec.axisOrigin')
    radial=cross(axis,frame['normal'])
    polygons=[]
    from sketch import world
    for loop in loops:
        if any(edge['type']!='line' for edge in loop):
            unsupported('Polygonal revolve accepts closed straight-line profiles. Circular profiles use the analytic torus path.')
        points=prism.profile_polygon(loop)
        polygons.append([(dot(sub(world(frame,point),origin),radial),
                          dot(sub(world(frame,point),origin),axis)) for point in points])
    radii=[point[0] for polygon in polygons for point in polygon]
    if all(radius<=0 for radius in radii):
        radial=mul(radial,-1)
        polygons=[[(-radius,height) for radius,height in polygon] for polygon in polygons]
    elif any(radius<0 for radius in radii):
        raise ModelError('AXIS_CROSSES_PROFILE','The profile must lie entirely on one closed side of the revolution axis.')
    profiles=polygon_solid._profiles(polygons)
    polygon_solid._validate_holes(profiles)
    for index,(radius,height) in enumerate(profiles[0]):
        if radius==0 and profiles[0][index-1][0]>0 and profiles[0][(index+1)%len(profiles[0])][0]>0:
            raise ModelError('NON_MANIFOLD_REVOLUTION','An isolated axis contact creates a pinched revolution boundary.',profileVertex=index)
    if any(radius==0 for polygon in profiles[1:] for radius,height in polygon):
        raise ModelError('INVALID_PROFILE','A hole must stay strictly away from the revolution axis.')
    if _moment(profiles,1,0)<=0:
        raise ModelError('NO_SOLID','The revolved region has zero volume.')
    if spec.get('symmetric',False) and not sweep['fullTurn']:
        half_cosine,half_sine=_half_sweep(sweep)
        tangent=cross(axis,radial)
        radial=add(mul(radial,half_cosine),mul(tangent,-sweep['sweepDirection']*half_sine))
    return {'type':'polygon_revolve','origin':origin,'axis':axis,'radial':radial,
            'tangent':cross(axis,radial),'profiles':profiles,**sweep}



def _sweep(spec,params):
    symmetric=spec.get('symmetric',False)
    if type(symmetric) is not bool:
        raise ModelError('INVALID_PARAMETER','symmetric must be boolean.',path='spec.symmetric')
    explicit='sweepCos' in spec or 'sweepSin' in spec
    if explicit:
        cosine=number(spec.get('sweepCos'),params)
        sine=number(spec.get('sweepSin'),params)
        if cosine*cosine+sine*sine!=1 or (cosine==1 and sine==0):
            raise ModelError('INVALID_ANGLE','Supply a nonzero rational unit-circle sweep endpoint.')
        direction=spec.get('sweepDirection',1)
        if type(direction) is not int or direction not in (-1,1):
            raise ModelError('INVALID_ANGLE','sweepDirection must be +1 or -1.')
        angle=None
        full=False
    else:
        angle=number(spec.get('angle',360),params)
        if not 0<abs(angle)<=360:
            raise ModelError('INVALID_ANGLE','Revolve angle must be nonzero with magnitude at most 360 degrees.')
        direction=1 if angle>0 else -1
        full=abs(angle)==360
        turns={Q(90):(Q(0),Q(1)),Q(180):(Q(-1),Q(0)),Q(270):(Q(0),Q(-1)),Q(360):(Q(1),Q(0))}
        if abs(angle) not in turns:
            unsupported('Supply a rational sweepCos/sweepSin endpoint for a non-quarter-turn polygonal revolution.')
        cosine,sine=turns[abs(angle)]
    return {'angleDegrees':angle,'fullTurn':full,'sweepCos':cosine,
            'sweepSin':sine,'sweepDirection':direction}



def _half_sweep(sweep):
    """Positive sweep half-angle on (0, pi), with rational roots only."""
    roots=[]
    for squared in ((1+sweep['sweepCos'])/2,(1-sweep['sweepCos'])/2):
        numerator,denominator=isqrt(squared.numerator),isqrt(squared.denominator)
        if numerator*numerator!=squared.numerator or denominator*denominator!=squared.denominator:
            unsupported('Symmetric partial polygonal turns require rational half-angle cosine and sine; a required square root is irrational.')
        roots.append(Q(numerator,denominator))
    cosine,sine=roots
    # sin(theta/2) stays positive. cos(theta/2) changes sign for reflex sweeps.
    if sweep['sweepSin']<0:
        cosine=-cosine
    return cosine,sine

def _full(part):
    # Projects created before angular sectors recorded only angleDegrees.
    return part.get('fullTurn',abs(part.get('angleDegrees',360) or 0)==360)


def _in_sector(part,x,y):
    if _full(part): return True
    cosine,sine=part['sweepCos'],part['sweepSin']
    last=cosine*y-sine*x
    return (y>=0 and last<=0) if sine>=0 else (y>=0 or last<=0)


def _sweep_radians(part):
    angle=part.get('angleDegrees')
    if angle is not None: return {'piFactor':abs(angle)/180}
    return {'type':'atan2Positive','sin':part['sweepSin'],'cos':part['sweepCos']}


def _moment(profiles,r_power,z_power):
    # Green's theorem: integral r^p*z^q dA = integral r^(p+1)*z^q dz/(p+1).
    total=Q(0)
    for index,polygon in enumerate(profiles):
        loop=Q(0)
        for (r,z),(other_r,other_z) in prism.pairs(polygon):
            dr,dz=other_r-r,other_z-z
            for i in range(r_power+2):
                for j in range(z_power+1):
                    loop += (Q(comb(r_power+1,i)*comb(z_power,j),
                                (r_power+1)*(i+j+1))*
                             r**(r_power+1-i)*dr**i*z**(z_power-j)*dz**j*dz)
        total += loop if index==0 else -loop
    return total


def _profile_location(polygon,radius,height):
    # radius is an exact quadratic value. Height and polygon coordinates are rational.
    parity=False
    for a,b in prism.pairs(polygon):
        turn=(b[0]-a[0])*(height-a[1])-(radius-a[0])*(b[1]-a[1])
        if turn.sign()==0 and min(a[1],b[1])<=height<=max(a[1],b[1]) and radius.compare(min(a[0],b[0]))>=0 and radius.compare(max(a[0],b[0]))<=0:
            return 'boundary'
        if (a[1]>height)!=(b[1]>height):
            intersection=a[0]+(height-a[1])*(b[0]-a[0])/(b[1]-a[1])
            parity ^= radius.compare(intersection)<0
    return 'inside' if parity else 'outside'


def contains(part,point):
    from ray_query import _Quadratic
    delta=sub(point,part['origin'])
    height=dot(delta,part['axis'])
    radial=sub(delta,mul(part['axis'],height))
    squared=dot(radial,radial)
    radius=_Quadratic(0,1,squared)
    profiles=part['profiles']
    state=_profile_location(profiles[0],radius,height)
    if state=='outside': return state
    for hole in profiles[1:]:
        hole_state=_profile_location(hole,radius,height)
        if hole_state=='inside': return 'outside'
        if hole_state=='boundary': return 'boundary'
    if not _full(part):
        x=dot(radial,part['radial'])
        y=part['sweepDirection']*dot(radial,part['tangent'])
        if not _in_sector(part,x,y): return 'outside'
        first_boundary=y==0 and x>=0
        last_cross=part['sweepCos']*y-part['sweepSin']*x
        last_boundary=last_cross==0 and part['sweepCos']*x+part['sweepSin']*y>=0
        if first_boundary or last_boundary: return 'boundary'
    if not squared and state=='boundary':
        # Revolving the relative interior of an axis edge fills a neighborhood
        # of the axis. Its endpoints can instead be real apices or cap points.
        if any(a[0]==b[0]==0 and min(a[1],b[1])<height<max(a[1],b[1])
               for a,b in prism.pairs(profiles[0])):
            return 'inside'
    return state


def bounds(part,matrix=None,translation=None):
    from ray_query import _Quadratic
    matrix=matrix or ((1,0,0),(0,1,0),(0,0,1))
    translation=translation or (Q(0),)*3
    result={'min':[],'max':[]}
    for coordinate,row in enumerate(matrix):
        offset=dot(row,part['origin'])+translation[coordinate]
        axial=dot(row,part['axis'])
        radial_squared=dot(row,part['radial'])**2+dot(row,part['tangent'])**2
        if _full(part):
            candidates=[_Quadratic(offset+axial*height,sign*radius,radial_squared)
                        for polygon in part['profiles'] for radius,height in polygon
                        for sign in (-1,1)]
        else:
            u=dot(row,part['radial'])
            w=part['sweepDirection']*dot(row,part['tangent'])
            endpoint=u*part['sweepCos']+w*part['sweepSin']
            candidates=[]
            for polygon in part['profiles']:
                for radius,height in polygon:
                    center=offset+axial*height
                    candidates.extend((_Quadratic(center+radius*u),_Quadratic(center+radius*endpoint)))
                    if _in_sector(part,u,w): candidates.append(_Quadratic(center,radius,radial_squared))
                    if _in_sector(part,-u,-w): candidates.append(_Quadratic(center,-radius,radial_squared))
        low=high=candidates[0]
        for value in candidates[1:]:
            if value.compare(low)<0: low=value
            if value.compare(high)>0: high=value
        result['min'].append(low.symbolic())
        result['max'].append(high.symbolic())
    return result


def measure(part):
    if not _full(part): return _measure_sector(part)
    from mass_properties import axial
    profiles=part['profiles']
    radial_integral=_moment(profiles,1,0)
    first_axial=_moment(profiles,1,1)
    center=add(part['origin'],mul(part['axis'],first_axial/radial_integral))
    volume=2*radial_integral
    radial_moment=_moment(profiles,3,0)
    axial_moment=2*(_moment(profiles,1,2)-first_axial**2/radial_integral)
    area_constant=Q(0)
    area_terms=[]
    for polygon in profiles:
        for a,b in prism.pairs(polygon):
            squared=dot(sub(b,a),sub(b,a))
            factor=a[0]+b[0]
            if not factor: continue
            numerator,denominator=isqrt(squared.numerator),isqrt(squared.denominator)
            if numerator*numerator==squared.numerator and denominator*denominator==squared.denominator:
                area_constant+=factor*Q(numerator,denominator)
            else:
                area_terms.append({'piFactor':factor,'sqrt':squared})
    area={'piFactor':area_constant}
    if area_terms: area={'type':'sum','terms':[area,*area_terms]}
    return {**axial(center,part['axis'],volume,radial_moment,axial_moment),
            'volumeMm3':{'piFactor':volume},'areaMm2':area,'centroid':center,
            'bounds':bounds(part),'geometryKind':'solid',
            'solidRepresentation':'analytic_polygon_meridian_revolution'}


def mesh(part,deviation):
    if not _full(part): return _mesh_sector(part,deviation)
    import math
    deviation=float(deviation)
    if not math.isfinite(deviation) or deviation<=0:
        raise ModelError('INVALID_PARAMETER','Revolve display deviation must be positive and finite.')
    radius=max(float(point[0]) for polygon in part['profiles'] for point in polygon)
    count=max(12,math.ceil(math.pi/(2*math.asin(math.sqrt(min(1,deviation/(2*radius)))))))
    edges=sum(len(polygon) for polygon in part['profiles'])
    if count*edges>500000:
        raise ModelError('MESH_TOO_LARGE','Polygonal revolve display exceeds 500,000 meridian cells.')
    vertices=[]; triangles=[]
    def point(r,z,index):
        angle=math.tau*(index%count)/count
        return tuple(float(part['origin'][axis])+float(z*part['axis'][axis])+
                     float(r)*(float(part['radial'][axis])*math.cos(angle)+
                               float(part['tangent'][axis])*math.sin(angle)) for axis in range(3))
    for loop_index,polygon in enumerate(part['profiles']):
        loop=list(reversed(polygon)) if loop_index else polygon
        for a,b in prism.pairs(loop):
            if a[0]==b[0]==0: continue
            for index in range(count):
                quad=[point(*a,index),point(*a,index+1),point(*b,index+1),point(*b,index)]
                unique=[]
                for vertex in quad:
                    if vertex not in unique: unique.append(vertex)
                if len(unique)<3: continue
                offset=len(vertices); vertices.extend(unique)
                for j in range(1,len(unique)-1): triangles.extend((offset,offset+j,offset+j+1))
    return {'vertices':vertices,'triangles':triangles}


def topology(part,body_id):
    if not _full(part): return _topology_sector(part,body_id)
    from native_topology import _Boundary
    boundary=_Boundary(body_id)
    for loop_index,polygon in enumerate(part['profiles']):
        rings={}; apices={}
        for index,(radius,height) in enumerate(polygon):
            center=add(part['origin'],mul(part['axis'],height))
            if radius:
                rings[index]=boundary.edge({'type':'circle','center':center,'radius':radius,
                                            'normal':part['axis'],'xAxis':part['radial'],
                                            'yAxis':part['tangent']})
            else:
                apices[index]=boundary.vertex(center)
        for index,(a,b) in enumerate(prism.pairs(polygon)):
            if a[0]==b[0]==0: continue
            next_index=(index+1)%len(polygon)
            edge_ids=[rings[j] for j in (index,next_index) if j in rings]
            vertex_ids=[apices[j] for j in (index,next_index) if j in apices]
            start=add(part['origin'],mul(part['axis'],a[1]))
            end=add(part['origin'],mul(part['axis'],b[1]))
            if a[1]==b[1]:
                orientation=(-1 if b[0]>a[0] else 1)*(-1 if loop_index else 1)
                geometry={'type':'plane','origin':start,'normal':mul(part['axis'],orientation),
                          'boundaryKind':'concentric_circles','innerRadius':min(a[0],b[0]),
                          'outerRadius':max(a[0],b[0])}
                # Disk centers are interior points rather than boundary vertices.
                vertex_ids=[]
            else:
                geometry={'type':'cylinder' if a[0]==b[0] else 'cone',
                          'start':start,'end':end,'radius':a[0],'endRadius':b[0],
                          'axis':part['axis'],'orientation':'meridian_outer' if loop_index==0 else 'meridian_hole'}
            boundary.face(geometry,edge_ids,vertex_ids,token=f'meridian-{loop_index}-{index}')
    # Remove axis vertices used only as the interior center of a planar disk.
    for ident in list(boundary.vertices):
        if not boundary.vertices[ident]['faceIds']: del boundary.vertices[ident]
    return boundary.finish(closed=True)


def section(part,frame):
    """Emit exact circular section boundaries for planes normal to the axis."""
    if any(cross(part['axis'],frame['normal'])):
        unsupported('Polygonal-revolve sections currently require a plane perpendicular to the revolution axis.')
    height=dot(sub(frame['origin'],part['origin']),part['axis'])
    crossings=set()
    coplanar_ranges=[]
    for loop in part['profiles']:
        for a,b in prism.pairs(loop):
            if a[1]==b[1]:
                if height==a[1]:
                    crossings.update((a[0],b[0]))
                    coplanar_ranges.append(tuple(sorted((a[0],b[0]))))
            elif min(a[1],b[1])<=height<=max(a[1],b[1]):
                crossings.add(a[0]+(height-a[1])*(b[0]-a[0])/(b[1]-a[1]))
    from sketch import uv
    center=uv(frame,add(part['origin'],mul(part['axis'],height)))
    radii=sorted(crossings)
    if not _full(part):
        return _section_sector(part,frame,center,height,radii,coplanar_ranges)
    regions=[]
    for low,high in zip(radii,radii[1:]):
        midpoint=((low+high)/2,height)
        if prism.location(part['profiles'][0],midpoint)=='outside': continue
        if any(prism.location(hole,midpoint)=='inside' for hole in part['profiles'][1:]): continue
        regions.append({'type':'annulus' if low else 'disk','center':center,
                        'innerRadius':low,'outerRadius':high,
                        'areaMm2':{'piFactor':high**2-low**2}})
    curves=[]; coplanar=[]; points=[]
    for radius in radii:
        if radius==0:
            if not any(region['innerRadius']==0 for region in regions): points.append(center)
            continue
        entry={'type':'circle','center':center,'radius':radius}
        (coplanar if any(radius in interval for interval in coplanar_ranges) else curves).append(entry)
    return {'curves':curves,'coplanar':coplanar,'points':points,'filledRegions':regions}



def _section_sector(part,frame,center,height,radii,coplanar_ranges):
    """Section a closed angular sector in plane-local rational coordinates.

    A meridian hole removes open radial intervals. At a horizontal hole edge
    its boundary remains part of the closed section, like an outer end cap.
    Each remaining radial band is a separate simply connected sector region.
    """
    from exact_expr import multiply

    x=tuple(dot(part['radial'],frame[key]) for key in ('xAxis','yAxis'))
    y=tuple(dot(part['tangent'],frame[key]) for key in ('xAxis','yAxis'))
    cosine,sine=part['sweepCos'],part['sweepSin']
    direction=part['sweepDirection']
    end_x=add(mul(x,cosine),mul(y,direction*sine))
    end_y=add(mul(x,-direction*sine),mul(y,cosine))

    def at(radius,end=False):
        return add(center,mul(end_x if end else x,radius))

    def arc(radius,reverse=False):
        return {'type':'circular_arc','center':center,'radius':radius,
                'xAxis':end_x if reverse else x,'yAxis':end_y if reverse else y,
                'start':at(radius,reverse),'end':at(radius,not reverse),
                'sweepCos':cosine,'sweepSin':sine,
                'sweepDirection':-direction if reverse else direction}

    def line(start,end):
        return {'type':'line','start':start,'end':end}

    # Split at every meridian event before merging fill bands. The split is
    # retained for radial curves so coplanar portions keep their own layer.
    intervals=[]
    bands=[]
    for low,high in zip(radii,radii[1:]):
        sample=((low+high)/2,height)
        if prism.location(part['profiles'][0],sample)=='outside':
            continue
        if any(prism.location(hole,sample)=='inside' for hole in part['profiles'][1:]):
            continue
        intervals.append((low,high))
        if bands and bands[-1][1]==low:
            bands[-1]=(bands[-1][0],high)
        else:
            bands.append((low,high))

    curves=[]; coplanar=[]; points=[]; regions=[]
    # Circular contacts include isolated tangent rings even without any fill.
    # Internal event radii are omitted unless they bound a coplanar face.
    endpoints={radius for band in bands for radius in band}
    covered={low for low,high in intervals} & {high for low,high in intervals}
    for radius in radii:
        if not radius:
            if not bands or bands[0][0]>0:
                points.append(center)
            continue
        on_cap=any(radius in interval for interval in coplanar_ranges)
        if radius in covered and radius not in endpoints and not on_cap:
            continue
        (coplanar if on_cap else curves).append(arc(radius))
    for low,high in intervals:
        on_cap=any(a<=(low+high)/2<=b for a,b in coplanar_ranges)
        target=coplanar if on_cap else curves
        target.append(line(at(low),at(high)))
        target.append(line(at(high,True),at(low,True)))

    for low,high in bands:
        boundary=[arc(high),line(at(high,True),at(low,True))]
        if low:
            boundary.append(arc(low,True))
        boundary.append(line(at(low),at(high)))
        regions.append({'type':'annular_sector' if low else 'circular_sector',
                        'center':center,'innerRadius':low,'outerRadius':high,
                        'xAxis':x,'yAxis':y,'sweepCos':cosine,'sweepSin':sine,
                        'sweepDirection':direction,'boundaryLoops':[boundary],
                        'holes':[],
                        'areaMm2':multiply((high**2-low**2)/2,_sweep_radians(part))})
    return {'curves':curves,'coplanar':coplanar,'points':points,'filledRegions':regions}

def _measure_sector(part):
    from exact_expr import add as scalar_add, multiply, divide
    from mass_properties import from_local_moments

    full_part={**part,'fullTurn':True,'angleDegrees':Q(360)}
    full_measure=measure(full_part)
    profiles=part['profiles']
    radial_integral=_moment(profiles,1,0)
    radians=_sweep_radians(part)
    cosine,sine=part['sweepCos'],part['sweepSin']
    direction=part['sweepDirection']
    volume=multiply(radial_integral,radians)
    fraction=divide(radians,{'piFactor':2})
    curved=multiply(full_measure['areaMm2'],fraction)
    cap_area=2*_moment(profiles,0,0)

    # Exact angular integrals on [0,theta], with signed tangent orientation.
    cos_integral=sine
    sin_integral=direction*(1-cosine)
    cos_squared_integral=scalar_add(multiply(Q(1,2),radians),sine*cosine/2)
    sin_squared_integral=scalar_add(multiply(Q(1,2),radians),-sine*cosine/2)
    cos_sin_integral=direction*sine*sine/2
    radial_first=_moment(profiles,2,0)
    radial_second=_moment(profiles,3,0)
    radial_axial=_moment(profiles,2,1)
    first=[multiply(radial_first,cos_integral),
           multiply(radial_first,sin_integral),
           multiply(_moment(profiles,1,1),radians)]
    rr=multiply(radial_second,cos_squared_integral)
    tt=multiply(radial_second,sin_squared_integral)
    rt=multiply(radial_second,cos_sin_integral)
    rz=multiply(radial_axial,cos_integral)
    tz=multiply(radial_axial,sin_integral)
    zz=multiply(_moment(profiles,1,2),radians)
    second=[[rr,rt,rz],[rt,tt,tz],[rz,tz,zz]]
    tensors=from_local_moments(part['origin'],
                              [part['radial'],part['tangent'],part['axis']],
                              volume,first,second)
    return {**tensors,'geometryKind':'solid',
            'solidRepresentation':'analytic_polygon_meridian_sector',
            'volumeMm3':volume,'areaMm2':scalar_add(curved,cap_area),
            'bounds':bounds(part),'massPropertyRepresentation':'exact_closed_form',
            'angleRadians':radians}


def _cap_triangles(part):
    import polyhedron
    from sketch import BASE
    cells=polygon_solid.make(BASE['XY'],part['profiles'],(Q(0),Q(0),Q(1)))['primitives']
    faces=[face for cell in cells for face in cell['faces'] if all(point[2]==0 for point in face)]
    faces=polyhedron.subdivide_edges(faces)
    triangles=[]
    for face in faces:
        center=tuple(sum(point[axis] for point in face)/len(face) for axis in (0,1))
        for a,b in zip(face,face[1:]+face[:1]):
            triangle=[center,a[:2],b[:2]]
            sign=prism.orient(*triangle)
            if not sign: continue
            if sign<0: triangle.reverse()
            triangles.append(triangle)
    return triangles


def _mesh_sector(part,deviation):
    import math
    deviation=float(deviation)
    if not math.isfinite(deviation) or deviation<=0:
        raise ModelError('INVALID_PARAMETER','Revolve display deviation must be finite and positive.')
    angle=math.atan2(float(part['sweepSin']),float(part['sweepCos']))%math.tau
    radius=max(float(r) for loop in part['profiles'] for r,z in loop)
    step=4*math.asin(math.sqrt(min(1,deviation/(2*radius))))
    if not 0<angle<math.tau or not step:
        raise ModelError('DISPLAY_PRECISION_LOSS','Partial revolve angle or sampling step is below floating-point resolution.')
    segments=angle/step
    if not math.isfinite(segments) or segments>500000:
        raise ModelError('MESH_TOO_LARGE','Partial polygonal revolve exceeds 500,000 display cells.')
    count=max(2,math.ceil(segments))
    caps=_cap_triangles(part)
    cap_points={tuple(point) for triangle in caps for point in triangle}
    profiles=[]
    for polygon in part['profiles']:
        refined=[]
        for a,b in prism.pairs(polygon):
            direction=sub(b,a)
            axis=next(index for index,value in enumerate(direction) if value)
            points={a,b}|{point for point in cap_points if prism.on(a,b,point)}
            ordered=sorted(points,key=lambda point:(point[axis]-a[axis])/direction[axis])
            refined.extend(ordered[:-1])
        profiles.append(refined)
    if count*sum(len(loop) for loop in profiles)+len(caps)>500000:
        raise ModelError('MESH_TOO_LARGE','Partial polygonal revolve exceeds 500,000 display cells.')
    vertices=[]; triangles=[]
    def point(r,z,index):
        if index==0: cosine,sine=1.0,0.0
        elif index==count: cosine,sine=float(part['sweepCos']),float(part['sweepSin'])
        else: cosine,sine=math.cos(angle*index/count),math.sin(angle*index/count)
        sine*=part['sweepDirection']
        return tuple(float(part['origin'][i])+float(z*part['axis'][i])+float(r)*(
            cosine*float(part['radial'][i])+sine*float(part['tangent'][i])) for i in range(3))
    def face(points,expected_vertices=3):
        # Axis apices repeat consecutively in the swept quad. Collapse those
        # corners without turning a valid fan into zero-area triangles.
        unique=[]
        for point in points:
            if not unique or point!=unique[-1]: unique.append(point)
        if len(unique)>1 and unique[0]==unique[-1]: unique.pop()
        if len(unique)!=expected_vertices or len(set(unique))!=expected_vertices:
            raise ModelError('DISPLAY_PRECISION_LOSS','Partial revolve display vertices collapse at floating-point resolution.')
        for index in range(1,len(unique)-1):
            normal=cross(sub(unique[index],unique[0]),sub(unique[index+1],unique[0]))
            if not all(math.isfinite(value) for value in normal) or not any(normal):
                raise ModelError('DISPLAY_PRECISION_LOSS','Partial revolve display triangle collapses at floating-point resolution.')
        offset=len(vertices); vertices.extend(unique)
        for index in range(1,len(unique)-1): triangles.extend((offset,offset+index,offset+index+1))
    for loop_index,polygon in enumerate(profiles):
        loop=list(reversed(polygon)) if loop_index else polygon
        for a,b in prism.pairs(loop):
            if a[0]==b[0]==0: continue
            expected_vertices=3 if a[0]==0 or b[0]==0 else 4
            for index in range(count):
                quad=[point(*a,index),point(*a,index+1),point(*b,index+1),point(*b,index)]
                face(quad if part['sweepDirection']>0 else list(reversed(quad)),expected_vertices)
    for triangle in caps:
        first=[point(*vertex,0) for vertex in triangle]
        last=[point(*vertex,count) for vertex in triangle]
        face(first if part['sweepDirection']>0 else list(reversed(first)))
        face(list(reversed(last)) if part['sweepDirection']>0 else last)
    return {'vertices':vertices,'triangles':triangles}


def _topology_sector(part,body_id):
    from native_topology import _Boundary
    boundary=_Boundary(body_id)
    end_radial=add(mul(part['radial'],part['sweepCos']),
                   mul(part['tangent'],part['sweepDirection']*part['sweepSin']))
    def point(vertex,end):
        radius,height=vertex
        return add(part['origin'],add(mul(part['axis'],height),mul(end_radial if end else part['radial'],radius)))
    cap_edges=[[],[]]; cap_loops=[[],[]]
    for loop_index,polygon in enumerate(part['profiles']):
        arcs={}
        for index,(radius,height) in enumerate(polygon):
            if radius==0: continue
            start,end=point((radius,height),False),point((radius,height),True)
            edge=boundary.edge({'type':'circular_arc','center':add(part['origin'],mul(part['axis'],height)),
                                'radius':radius,'normal':part['axis'],'xAxis':part['radial'],
                                'yAxis':part['tangent'],'start':start,'end':end,
                                'sweepCos':part['sweepCos'],'sweepSin':part['sweepSin'],
                                'sweepDirection':part['sweepDirection']})
            vertex_ids=[boundary.vertex(vertex) for vertex in (start,end)]
            boundary.edges[edge]['vertexIds']=vertex_ids
            for ident in vertex_ids: boundary.vertices[ident]['edgeIds'].append(edge)
            arcs[index]=edge
        loops=[[point(vertex,end) for vertex in polygon] for end in (False,True)]
        for end in (0,1): cap_loops[end].append(loops[end])
        for index,(a,b) in enumerate(prism.pairs(polygon)):
            following=(index+1)%len(polygon)
            lines=[]
            for end in (0,1):
                edge=boundary.edge({'type':'line','start':loops[end][index],'end':loops[end][following]})
                lines.append(edge); cap_edges[end].append(edge)
            # Both caps meet on the same directed axis line. It has no swept
            # lateral face, and Boundary.edge shares its two cap incidences.
            if a[0]==b[0]==0: continue
            center_a=add(part['origin'],mul(part['axis'],a[1]))
            center_b=add(part['origin'],mul(part['axis'],b[1]))
            if a[1]==b[1]:
                geometry={'type':'plane','origin':center_a,'normal':part['axis'],
                          'boundaryKind':'annular_sector','innerRadius':min(a[0],b[0]),
                          'outerRadius':max(a[0],b[0])}
            else:
                geometry={'type':'cylinder' if a[0]==b[0] else 'cone',
                          'start':center_a,'end':center_b,'radius':a[0],'endRadius':b[0],
                          'axis':part['axis']}
            geometry.update(startRadial=part['radial'],endRadial=end_radial,
                            sweepCos=part['sweepCos'],sweepSin=part['sweepSin'],
                            sweepDirection=part['sweepDirection'])
            edge_ids=([arcs[index]] if index in arcs else [])+[lines[1]]
            if following in arcs: edge_ids.append(arcs[following])
            edge_ids.append(lines[0])
            boundary.face(geometry,edge_ids,token=f'sector-band-{loop_index}-{index}')
    for end in (0,1):
        normal=mul(part['tangent'],-part['sweepDirection']) if not end else mul(cross(part['axis'],end_radial),part['sweepDirection'])
        boundary.face({'type':'plane','origin':part['origin'],'normal':normal,
                       'boundaryLoops':cap_loops[end]},cap_edges[end],token=f'sector-cap-{end}')
    return boundary.finish(closed=True)
