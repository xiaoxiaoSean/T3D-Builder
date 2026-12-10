"""Exact point membership with polynomial GCD/Sturm certificates for 3D curves."""
import spatial_curve
import surface_ops
import geometry
import polyhedron
import prism
from sketch import Q, ModelError, v, dot


def _trim(poly):
    while len(poly)>1 and not poly[-1]: poly.pop()
    return poly


def _remainder(a,b):
    a=list(a)
    while len(a)>=len(b) and any(a):
        scale=a[-1]/b[-1]
        offset=len(a)-len(b)
        for i,value in enumerate(b): a[offset+i]-=scale*value
        _trim(a)
    return a


def _gcd(a,b):
    while any(b): a,b=b,_remainder(a,b)
    return [value/a[-1] for value in a] if any(a) else [Q(0)]


def _open_root(poly):
    # Remove endpoint factors before evaluating Sturm variations at 0 and 1.
    poly=list(poly)
    while len(poly)>1 and not poly[0]: poly=poly[1:]
    while len(poly)>1 and spatial_curve._value(poly,Q(1))==0:
        quotient=[Q(0)]*(len(poly)-1)
        quotient[-1]=poly[-1]
        for i in range(len(quotient)-2,-1,-1): quotient[i]=poly[i+1]+quotient[i+1]
        poly=_trim(quotient)
    if len(poly)<=1: return False
    sequence=[poly,spatial_curve._derivative(poly)]
    while any(sequence[-1]):
        remainder=_remainder(sequence[-2],sequence[-1])
        if not any(remainder): break
        sequence.append([-value for value in remainder])
    def variation(at):
        signs=[1 if value>0 else -1 for member in sequence if (value:=spatial_curve._value(member,at))]
        return sum(a!=b for a,b in zip(signs,signs[1:]))
    return variation(Q(0))>variation(Q(1))


def curve_membership(curve,point):
    lo,hi=curve['domain']
    breaks=sorted({lo,hi}|{knot for knot in curve['knots'] if lo<knot<hi})
    for parameter in breaks:
        if spatial_curve.evaluate(curve,parameter)['point']==point:
            return {'state':'on','parameter':parameter,'proof':'exact_parameter_evaluation'}
    for left,right in zip(breaks,breaks[1:]):
        homogeneous=spatial_curve._span_polynomials(curve,left,right)
        equations=[spatial_curve._add(homogeneous[axis],homogeneous[3],-point[axis]) for axis in range(3)]
        common=[Q(0)]
        for equation in equations: common=_gcd(common,equation)
        if not any(common):
            return {'state':'on','parameter':(left+right)/2,'proof':'constant_homogeneous_span'}
        if _open_root(common):
            return {'state':'on','proof':'exact_polynomial_gcd_and_sturm_root_count',
                    'parameterSet':{'span':[left,right],'localPolynomialCoefficients':common,
                                    'definition':'t=span[0]+s*(span[1]-span[0]), common polynomial zero with 0<s<1'}}
    return {'state':'outside','proof':'exact_polynomial_gcd_and_sturm_root_count'}


def _on_polygon(points,point):
    normal,offset=polyhedron.plane(points)
    if dot(normal,point)!=offset: return False
    drop=max(range(3),key=lambda axis:abs(normal[axis]))
    axes=[axis for axis in range(3) if axis!=drop]
    return prism.location([tuple(vertex[axis] for axis in axes) for vertex in points],
                          tuple(point[axis] for axis in axes))!='outside'



def _polygon_location(points, point):
    normal, offset = polyhedron.plane(points)
    if dot(normal, point) != offset:
        return 'outside'
    drop = max(range(3), key=lambda axis: abs(normal[axis]))
    axes = [axis for axis in range(3) if axis != drop]
    projected = [tuple(vertex[axis] for axis in axes) for vertex in points]
    return prism.location(projected, tuple(point[axis] for axis in axes))


def _mesh_membership(mesh, point):
    faces = [[mesh['vertices'][index] for index in face] for face in mesh['faces']]
    if any(_polygon_location(face, point) != 'outside' for face in faces):
        return {'state': 'on', 'geometryKind': 'mesh', 'proof': 'exact_triangle_membership'}
    if not mesh['closed']:
        return {'state': 'outside', 'geometryKind': 'mesh', 'proof': 'open_mesh_has_no_interior'}

    import ray_query
    directions = ((Q(1), Q(7), Q(13)), (Q(3), Q(11), Q(19)),
                  (Q(5), Q(17), Q(23)), (Q(7), Q(19), Q(29)))
    for direction in directions:
        try:
            result = ray_query.intersect_planar_surface(mesh, point, direction)
        except ModelError as error:
            if error.code == 'UNSUPPORTED_EXACT_OPERATION':
                continue
            raise
        ambiguous = False
        for hit in result['hits']:
            hit_point = v(hit['point'], 3, {})
            if any(_polygon_location(faces[index], hit_point) != 'inside'
                   for index in hit['faceIndices']):
                ambiguous = True
                break
        if ambiguous:
            continue
        inside = len(result['hits']) % 2 == 1
        return {'state': 'inside' if inside else 'outside', 'geometryKind': 'mesh',
                'proof': 'exact_even_odd_ray_crossing', 'crossingCount': len(result['hits'])}
    raise ModelError('UNSUPPORTED_EXACT_OPERATION',
                     'Exact mesh point classification encountered edge-aligned rays in every deterministic direction.',
                     suggestion='Use a closed mesh with a different triangulation or query a nearby exact point.')


def query(args,built):
    ident=args.get('id'); point=v(args.get('point'),3,{})
    occurrence=built.get('occurrences',{}).get(ident)
    if occurrence is not None:
        part_id=occurrence['partId']
        if part_id is None:
            raise ModelError('INVALID_REFERENCE','A group occurrence has no point-classifiable geometry.')
        import assembly
        local_point=assembly.point(assembly.inverse(occurrence['worldPlacement']),point)
        result=query({'id':part_id,'point':local_point},built)
        return {**result,'id':ident,'point':point,'sourceBodyId':part_id,'coordinateSystem':'assembly'}
    node=built['nodes'].get(ident,{})
    if 'curve' in node: return {'id':ident,'point':point,**curve_membership(node['curve'],point)}
    mesh=built.get('meshes',{}).get(ident)
    if mesh is not None: return {'id':ident,'point':point,**_mesh_membership(mesh,point)}
    shape=node.get('shape')
    if shape is None: raise ModelError('INVALID_REFERENCE','Select native geometry or a spatial curve.')
    parts=shape['primitives']
    if all(part['type']=='exact_surface' for part in parts):
        membership=any(_on_polygon(surface_ops.planar_polygon(part),point) for part in parts)
        return {'id':ident,'point':point,'state':'on' if membership else 'outside','geometryKind':'surface'}
    if all(part['type']=='surface_shell' for part in parts):
        membership=any(_on_polygon(face,point) for part in parts for face in part['faces'])
        return {'id':ident,'point':point,'state':'on' if membership else 'outside','geometryKind':'shell'}
    result=geometry.union_box_point(parts,point)
    return {'id':ident,'point':point,'state':'on' if result=='boundary' else result,'geometryKind':'solid'}
