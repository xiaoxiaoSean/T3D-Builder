"""Exact orthographic hidden-line intervals for planar convex-cell unions."""
import native_topology
import polyhedron
from sketch import Q, ModelError, add, sub, mul, dot, v, unsupported


def _occlusion(start, delta, direction, cell):
    lower=[(Q(0),Q(0))]
    upper=[]
    conditions=[]
    for face in cell['faces']:
        normal, offset=polyhedron.plane(face)
        a,b,c=dot(normal,delta),dot(normal,direction),offset-dot(normal,start)
        if b>0: upper.append((-a/b,c/b))
        elif b<0: lower.append((-a/b,c/b))
        else: conditions.append((a,c,False))
    # Closed opaque cells form a union, including shared internal interfaces.
    # Only positive ray depth is strict; a zero-depth source contact is visible.
    conditions.extend((a-x,y-b,False) for a,b in lower[1:] for x,y in upper)
    conditions.extend((-x,y,True) for x,y in upper)
    lo,hi=Q(0),Q(1)
    for a,b,strict in conditions:
        if not a:
            if b<0 or (strict and b==0): return None
        elif a>0: hi=min(hi,b/a)
        else: lo=max(lo,b/a)
        if lo>=hi: return None
    return (lo,hi) if upper and lo<hi else None


def projection(shape, direction, frame):
    """Exact orthographic visible/hidden edge segments projected into ``frame``.

    Planar cell solids (box/polyhedron/prism and their unions) are handled by
    the same exact self-occlusion test as ``query``: positive view depth through
    the closed cells hides the segment interior, while silhouette/tangent
    contacts and zero-depth endpoints stay visible.  Edges are split only where
    visibility changes; edges projecting to a single point are omitted.
    """
    import sketch
    if not any(direction):
        raise ModelError('INVALID_VECTOR', 'View direction must be nonzero.')
    cells = [cell for part in shape['primitives'] for cell in polyhedron.from_primitive(part)]
    topology = native_topology.describe(shape, 'body')
    edges = topology['edges']
    if any(edge['geometry']['type'] != 'line' for edge in edges):
        unsupported('Projection currently requires planar line edges.')
    result = []
    for edge in edges:
        curve = edge['geometry']
        start, end = curve['start'], curve['end']
        delta = sub(end, start)
        intervals = sorted(interval for cell in cells if (interval := _occlusion(start, delta, direction, cell)) is not None)
        hidden = []
        for lo, hi in intervals:
            if hidden and lo <= hidden[-1][1]:
                hidden[-1] = (hidden[-1][0], max(hi, hidden[-1][1]))
            else:
                hidden.append((lo, hi))
        split = {Q(0), Q(1)}
        for lo, hi in hidden:
            split.update((lo, hi))
        values = sorted(split)
        for lo, hi in zip(values, values[1:]):
            midpoint = (lo + hi) / 2
            visibility = 'hidden' if any(a < midpoint < b for a, b in hidden) else 'visible'
            first = sketch.uv(frame, add(start, mul(delta, lo)))
            second = sketch.uv(frame, add(start, mul(delta, hi)))
            if first == second:
                continue
            result.append({'type': 'line', 'start': first, 'end': second, 'visibility': visibility})
    if not result:
        raise ModelError('UNSUPPORTED_EXACT_OPERATION',
                         'Projection produced only point-like edges in the selected view direction.')
    return result


def query(spec,built):
    ident=spec.get('bodyId')
    shape=built['active'].get(ident)
    if shape is None: raise ModelError('INVALID_REFERENCE','Select active native solid geometry.')
    direction=v(spec.get('direction',[1,-1,1]),3,{})
    if not any(direction): raise ModelError('INVALID_VECTOR','View direction must be nonzero.')
    ids=spec.get('occluderIds',[ident])
    if not isinstance(ids,list) or not ids or len(ids)>64 or any(body not in built['active'] for body in ids):
        raise ModelError('INVALID_REFERENCE','occluderIds must select 1..64 active native bodies.')
    if any(part['type'] not in ('box','polyhedron','prism')
           for body in ids for part in built['active'][body]['primitives']):
        unsupported('Hidden-line occluders currently require planar cell solids; general CSG or curved occluders need an exposed B-rep.')
    cells=[cell for body in ids for part in built['active'][body]['primitives'] for cell in polyhedron.from_primitive(part)]
    topology=native_topology.describe(shape,ident)
    edges=topology['edges']
    if len(edges)*sum(len(cell['faces'])**2 for cell in cells)>2000000:
        raise ModelError('MODEL_LIMIT','Hidden-line query exceeds exact half-space work budget.')
    if any(edge['geometry']['type']!='line' for edge in edges):
        unsupported('Hidden-line intervals currently require planar line edges.')
    result=[]
    for edge in edges:
        curve=edge['geometry']
        start,end=curve['start'],curve['end']
        delta=sub(end,start)
        intervals=sorted(interval for cell in cells if (interval:=_occlusion(start,delta,direction,cell)) is not None)
        hidden=[]
        for lo,hi in intervals:
            if hidden and lo<=hidden[-1][1]: hidden[-1]=(hidden[-1][0],max(hi,hidden[-1][1]))
            else: hidden.append((lo,hi))
        split={Q(0),Q(1)}
        for lo,hi in hidden: split.update((lo,hi))
        values=sorted(split)
        segments=[]
        for lo,hi in zip(values,values[1:]):
            midpoint=(lo+hi)/2
            visibility='hidden' if any(a<midpoint<b for a,b in hidden) else 'visible'
            segments.append({'parameterRange':[lo,hi],'start':add(start,mul(delta,lo)),
                             'end':add(start,mul(delta,hi)),'visibility':visibility})
        result.append({'edgeId':edge['id'],'segments':segments})
    return {'bodyId':ident,'direction':direction,'occluderIds':ids,'projection':'orthographic',
            'edges':result,'visibilityConvention':'positive view direction points toward viewer; segment interiors use positive-depth closed-solid contact, including tangent contacts; endpoints are shared interval boundaries'}
