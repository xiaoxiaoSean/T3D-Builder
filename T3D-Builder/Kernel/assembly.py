"""Rigid assembly placements. Frames and composition use exact orthonormal rationals."""
from copy import deepcopy
from sketch import BASE, ModelError, framespec, add, mul, cross, dot, sub
import sketch


def rotate(f,p): return add(add(mul(f['xAxis'],p[0]),mul(f['yAxis'],p[1])),mul(f['normal'],p[2]))
def point(f,p): return add(f['origin'],rotate(f,p))
def compose(a,b): return {'origin':point(a,b['origin']),**{k:rotate(a,b[k]) for k in ('xAxis','yAxis','normal')}}


def inverse(frame):
    """Invert a rigid orthonormal frame without leaving exact rational space."""
    axes = [frame[k] for k in ('xAxis', 'yAxis', 'normal')]
    origin = tuple(-dot(frame['origin'], axis) for axis in axes)
    return {'origin': origin,
            **{key: tuple(axis[index] for axis in axes)
               for key, index in zip(('xAxis', 'yAxis', 'normal'), range(3))}}


def _relative(parent, world):
    if parent is None:
        return world
    return compose(inverse(parent), world)


def _apply_matrix(matrix, vector):
    return tuple(dot(row, vector) for row in matrix)


def _quaternion_turn(w, x, y, z):
    norm = w*w + x*x + y*y + z*z
    if not norm:
        raise ModelError('INVALID_ROTATION', 'Angle mate quaternion must be nonzero.', path='angleMate.quaternion')
    return ((1-2*(y*y+z*z)/norm, 2*(x*y-z*w)/norm, 2*(x*z+y*w)/norm),
            (2*(x*y+z*w)/norm, 1-2*(x*x+z*z)/norm, 2*(y*z-x*w)/norm),
            (2*(x*z-y*w)/norm, 2*(y*z+x*w)/norm, 1-2*(x*x+y*y)/norm))


def _axis_turn(cosine_half, sine_half, axis):
    if cosine_half*cosine_half+sine_half*sine_half != 1:
        raise ModelError('INVALID_ROTATION', 'Angle mate half-angle must lie on the rational unit circle.',
                         path='angleMate')
    cosine, sine = cosine_half*cosine_half-sine_half*sine_half, 2*cosine_half*sine_half
    x, y, z = axis
    skew = ((0, -z, y), (z, 0, -x), (-y, x, 0))
    return tuple(tuple(cosine*int(i == j)+(1-cosine)*axis[i]*axis[j]+sine*skew[i][j]
                       for j in range(3)) for i in range(3))


def _turned(frame, turn):
    return {'origin': frame['origin'],
            **{key: _apply_matrix(turn, frame[key]) for key in ('xAxis', 'yAxis', 'normal')}}


def _distance_mate(mate, occ, parent, params):
    if not isinstance(mate, dict) or not {'targetId', 'frame', 'targetFrame', 'distance'} <= mate.keys():
        raise ModelError('INVALID_FEATURE', 'distanceMate requires targetId, frame, targetFrame and distance.')
    target = mate['targetId']
    if target not in occ or target == parent:
        raise ModelError('INVALID_REFERENCE', 'Distance mate requires a preceding target separate from the parent group.')
    distance = sketch.number(mate['distance'], params)
    local_frame = framespec(mate['frame'], params)
    target_frame = framespec(mate['targetFrame'], params)
    target_world = compose(occ[target]['worldPlacement'], target_frame)
    offset = {'origin': mul(target_world['normal'], distance),
              **{key: target_world[key] for key in ('xAxis', 'yAxis', 'normal')}}
    world_placement = compose(compose(target_world, offset), inverse(local_frame))
    return _relative(occ[parent]['worldPlacement'] if parent else None, world_placement)


def _angle_mate(mate, occ, parent, params, kind):
    if not isinstance(mate, dict) or not {'targetId', 'frame', 'targetFrame'} <= mate.keys():
        raise ModelError('INVALID_FEATURE', f'{kind} requires targetId, frame and targetFrame.')
    target = mate['targetId']
    if target not in occ or target == parent:
        raise ModelError('INVALID_REFERENCE', f'{kind} requires a preceding target separate from the parent group.')
    local_frame = framespec(mate['frame'], params)
    target_frame = framespec(mate['targetFrame'], params)
    target_world = compose(occ[target]['worldPlacement'], target_frame)
    if 'quaternion' in mate:
        raw = mate['quaternion']
        if not isinstance(raw, (list, tuple)) or len(raw) != 4:
            raise ModelError('INVALID_ROTATION', 'angleMate.quaternion must contain w,x,y,z.', path='angleMate.quaternion')
        turn = _quaternion_turn(*(sketch.number(value, params) for value in raw))
    else:
        if 'cosHalfAngle' not in mate or 'sinHalfAngle' not in mate:
            raise ModelError('INVALID_ROTATION', 'angleMate needs quaternion or cosHalfAngle/sinHalfAngle.',
                             path='angleMate')
        turn = _axis_turn(sketch.number(mate['cosHalfAngle'], params),
                          sketch.number(mate['sinHalfAngle'], params), target_world['normal'])
    world_placement = compose(_turned(target_world, turn), inverse(local_frame))
    return _relative(occ[parent]['worldPlacement'] if parent else None, world_placement)


def _mate_placement(mate, occ, parent, params, kind):
    if not isinstance(mate, dict) or not {'targetId', 'frame', 'targetFrame'} <= mate.keys():
        raise ModelError('INVALID_FEATURE', f'{kind} requires targetId, frame, and targetFrame.')
    target = mate['targetId']
    if target not in occ or target == parent:
        raise ModelError('INVALID_REFERENCE', f'{kind} requires a preceding target separate from the parent group.')
    local_frame = framespec(mate['frame'], params)
    target_frame = framespec(mate['targetFrame'], params)
    # Both mate kinds use explicit frame datums. Coaxial uses targetFrame's
    # xAxis as an exact roll datum, making the otherwise free rotation deterministic.
    target_world = compose(occ[target]['worldPlacement'], target_frame)
    world_placement = compose(target_world, inverse(local_frame))
    return _relative(parent, world_placement)


def instance(spec, nodes, active, meshes, occ, params):
    part = spec.get('partId')
    parent = spec.get('parentId')
    if part is not None and part not in active and part not in meshes:
        raise ModelError('INVALID_REFERENCE', 'partId must be an active body or imported mesh.')
    if parent is not None and (parent not in occ or occ[parent]['partId'] is not None):
        raise ModelError('INVALID_REFERENCE', 'parentId must be a preceding assembly group.')

    mate_fields = ('fixedMate', 'alignmentMate', 'coaxialMate', 'distanceMate', 'angleMate')
    supplied_mates = [field for field in mate_fields if field in spec]
    if len(supplied_mates) > 1 or (supplied_mates and 'placement' in spec):
        raise ModelError('INVALID_FEATURE', 'Supply exactly one of placement, fixedMate, alignmentMate, coaxialMate, distanceMate or angleMate.')

    placement = framespec(spec['placement'], params) if 'placement' in spec else BASE['XY']
    if supplied_mates:
        kind = supplied_mates[0]
        mate = spec[kind]
        if kind == 'fixedMate':
            if not isinstance(mate, dict) or 'targetId' not in mate:
                raise ModelError('INVALID_FEATURE', 'fixedMate requires targetId and optionally frame.')
            target = mate['targetId']
            if target not in occ or target == parent:
                raise ModelError('INVALID_REFERENCE', 'Fixed mate requires a preceding target separate from the parent group.')
            attachment = framespec(mate['frame'], params) if 'frame' in mate else BASE['XY']
            world = compose(occ[target]['worldPlacement'], attachment)
            placement = _relative(occ[parent]['worldPlacement'] if parent else None, world)
        elif kind == 'distanceMate':
            placement = _distance_mate(mate, occ, parent, params)
        elif kind == 'angleMate':
            placement = _angle_mate(mate, occ, parent, params, kind)
        else:
            placement = _mate_placement(mate, occ,
                                        occ[parent]['worldPlacement'] if parent else None,
                                        params, kind)
    world_placement = compose(occ[parent]['worldPlacement'], placement) if parent else placement
    return {'partId': part, 'parentId': parent, 'placement': placement,
            'worldPlacement': world_placement}


def select(occ,ids):
    if not isinstance(ids,list) or not ids or len(set(ids))!=len(ids) or any(i not in occ for i in ids):
        raise ModelError('INVALID_REFERENCE','Select unique, existing occurrence IDs.')
    wanted=set(ids); out={}
    for k,o in occ.items():
        cur=k
        while cur is not None and cur not in wanted: cur=occ[cur]['parentId']
        if cur is not None and o['partId'] is not None: out[k]=o
    if not out: raise ModelError('NO_SOLID','The selection contains no component instances.')
    return out


def subset(doc,ids,occ,coordinates):
    chosen=select(occ,ids); needed=set(); features={f['id']:f for f in doc['features']}
    def visit(i):
        if i in needed or i not in features: return
        needed.add(i); f=features[i]; s=f['spec']
        for field in ('basePlane','planeId','sketchId','targetId','toolId','bodyId','sourceId','surfaceId','shellId','firstSurfaceId','secondSurfaceId','curveId'):
            if field in s: visit(s[field])
        if isinstance(s.get('plane'),str): visit(s['plane'])
        for section in s.get('sections',[]): visit(section['sketchId'])
        for patch in s.get('surfaceIds',[]): visit(patch)
    for item in chosen.values(): visit(item['partId'])
    from sketch import json_exact
    imported=[]
    for i,o in chosen.items():
        placement=o['worldPlacement'] if coordinates=='assembly' else BASE['XY']
        imported.append({**({'color':features[i]['color']} if 'color' in features[i] else {}),'id':i,'name':features[i]['name'],'type':'occurrence','spec':{'partId':o['partId'],'placement':json_exact({k:placement[k] for k in ('origin','normal','xAxis')})}})
    return {**doc,'features':[deepcopy(f) for f in doc['features'] if f['id'] in needed]+imported}


def bom(occ,features,ids=None):
    from collections import Counter
    refs=occ if ids is None else select(occ,ids)
    quantities=Counter(o['partId'] for o in refs.values() if o['partId'] is not None)
    parts={f['id']:f for f in features}
    return [{'partId':pid,'name':parts[pid]['name'],'sourceKind':'mesh' if parts[pid]['type'] in ('mesh','mesh_transform') else 'native',
             'quantity':quantity} for pid,quantity in sorted(quantities.items())]
