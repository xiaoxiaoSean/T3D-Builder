"""Exact setback chamfers of convex planar solids, including linearly tapered cuts."""
from math import isqrt
import polyhedron as ph
from sketch import Q, ModelError, number, add, sub, mul, dot, cross, unsupported


def _unit(direction):
    squared=dot(direction,direction)
    numerator,denominator=isqrt(squared.numerator),isqrt(squared.denominator)
    if not squared: raise ModelError('DEGENERATE_EDGE','Adjacent faces have no independent chamfer direction.')
    if numerator*numerator!=squared.numerator or denominator*denominator!=squared.denominator:
        unsupported('Metric edge setbacks require algebraic coordinates for this face angle. Supply a geometry with rational in-face unit directions.')
    return mul(direction,Q(denominator,numerator))


def make(shape,spec,params):
    import native_topology
    parts=shape.get('primitives',[])
    if not parts or any(part['type'] not in ('box','prism','polyhedron') for part in parts):
        unsupported('Planar chamfer requires a convex planar solid.')
    cells=[cell for part in parts for cell in ph.from_primitive(part)]
    # Convex boundary validation rejects concave input before any edit is committed.
    solid=ph.make(ph.boundary(cells))
    body_id=spec['bodyId']
    topology=native_topology.describe(shape,body_id)
    faces={face['id']:face for face in topology['faces']}
    aliases={ident:edge for edge in topology['edges'] for ident in (edge['id'],edge['key'])}
    selection=spec.get('edgeIds',spec.get('edgeKeys'))
    if not isinstance(selection,list) or not selection or len(selection)>128 or any(not isinstance(key,str) for key in selection):
        raise ModelError('INVALID_REFERENCE','Select 1..128 edge IDs or keys from native topology.',path='edgeIds')
    selected=[]
    for key in selection:
        edge=aliases.get(key)
        if edge is None: raise ModelError('EDGE_REFERENCE_LOST','Selected edge is absent from the current convex boundary.',edge=key)
        if edge['id'] in {prior['id'] for prior in selected}: raise ModelError('INVALID_REFERENCE','Edge selection contains duplicates.',edge=key)
        selected.append(edge)
    first=number(spec.get('distance'),params)
    last=number(spec.get('endDistance',spec.get('distance')),params)
    if first<=0 or last<=0: raise ModelError('INVALID_PARAMETER','distance and endDistance must be positive.',path='distance')
    face_id=spec.get('referenceFaceId')
    other_first=number(spec.get('secondDistance',spec.get('distance')),params)
    if other_first<=0: raise ModelError('INVALID_PARAMETER','secondDistance must be positive.',path='secondDistance')
    # Shared taper ratio keeps the four cut points on one exact plane.
    other_last=other_first*last/first
    cuts=[]
    for edge in selected:
        if len(edge['faceIds'])!=2: raise ModelError('NON_MANIFOLD_EDGE','Chamfer requires two adjacent faces.',edgeId=edge['id'])
        left,right=[faces[ident] for ident in sorted(edge['faceIds'])]
        if face_id is not None:
            if face_id not in edge['faceIds']: raise ModelError('INVALID_REFERENCE','referenceFaceId must be incident to every selected edge.',edgeId=edge['id'])
            if right['id']==face_id: left,right=right,left
        elif other_first!=first:
            raise ModelError('INVALID_REFERENCE','Unequal face setbacks require referenceFaceId.',path='referenceFaceId')
        n1,n2=left['geometry']['normal'],right['geometry']['normal']
        if not any(cross(n1,n2)): raise ModelError('SMOOTH_EDGE','Coplanar partitions have no chamfer wedge.',edgeId=edge['id'])
        d1=_unit(sub(mul(n1,dot(n1,n2)/dot(n1,n1)),n2))
        d2=_unit(sub(mul(n2,dot(n1,n2)/dot(n2,n2)),n1))
        a,b=edge['geometry']['start'],edge['geometry']['end']
        qa=add(a,mul(d1,first)); ra=add(a,mul(d2,other_first)); qb=add(b,mul(d1,last)); rb=add(b,mul(d2,other_last))
        normal=cross(sub(ra,qa),sub(qb,qa)); offset=dot(normal,qa)
        if not any(normal) or dot(normal,rb)!=offset: raise ModelError('DEGENERATE_CHAMFER','Chamfer cut points do not define a plane.')
        if dot(normal,a)<offset: normal,offset=mul(normal,-1),-offset
        if dot(normal,a)<=offset: raise ModelError('DEGENERATE_CHAMFER','Cut plane does not remove the selected edge.')
        cuts.append((normal,offset))
    for normal,offset in cuts:
        solid=ph.clip(solid,normal,offset)
        if solid is None: raise ModelError('NO_SOLID','Chamfer setbacks remove the complete solid. Reduce the distances.')
    return {'primitives':[ph.make(solid['faces'])]}
