"""Convex rational polyhedra and exact half-space Boolean decomposition.

No normalized float planes, geometric snapping, or display triangles enter predicates.
"""
from collections import Counter
from fractions import Fraction as Q
from itertools import combinations
from sketch import ModelError, add, sub, mul, dot, cross, unsupported

MAX_CELLS = 256


def fail(message, **details):
    raise ModelError('INVALID_SOLID', message, **details)


def vertices(faces):
    return sorted({tuple(p) for face in faces for p in face})


def plane(face):
    a = face[0]
    for b, c in combinations(face[1:], 2):
        n = cross(sub(b, a), sub(c, a))
        if any(n):
            if any(dot(n, sub(p, a)) for p in face):
                fail('Face is not exactly planar.')
            return n, dot(n, a)
    fail('Face has zero area.')


def hull(points, normal):
    """Exact convex hull on a plane; order follows its requested outward normal."""
    points = sorted(set(points))
    if len(points) < 3:
        return []
    drop = max(range(3), key=lambda k: abs(normal[k]))
    axes = [i for i in range(3) if i != drop]
    points.sort(key=lambda p: (p[axes[0]], p[axes[1]]))
    def turn(a, b, c):
        return ((b[axes[0]]-a[axes[0]])*(c[axes[1]]-a[axes[1]]) -
                (b[axes[1]]-a[axes[1]])*(c[axes[0]]-a[axes[0]]))
    def half(seq):
        out = []
        for p in seq:
            while len(out) >= 2 and turn(out[-2], out[-1], p) <= 0:
                out.pop()
            out.append(p)
        return out
    out = half(points)[:-1] + half(reversed(points))[:-1]
    if len(out) < 3:
        return []
    if dot(cross(sub(out[1], out[0]), sub(out[2], out[0])), normal) < 0:
        out.reverse()
    return out


def make(faces, *, require_closed=True):
    faces = [[tuple(p) for p in face] for face in faces]
    if not 4 <= len(faces) <= 512:
        fail('A convex solid needs 4..512 planar faces.')
    pts = vertices(faces)
    if len(pts) > 512:
        fail('Convex solid exceeds 512 vertices.')
    center = mul(tuple(sum(p[k] for p in pts) for k in range(3)), Q(1, len(pts)))
    result = []
    for face in faces:
        n, w = plane(face)
        if dot(n, center) > w:
            face.reverse(); n = mul(n, -1); w = -w
        if any(dot(cross(sub(b,a),sub(point,a)),n)<0
               for a,b in zip(face,face[1:]+face[:1]) for point in face):
            unsupported('A solid face must have a convex simple planar boundary.')
        face = hull(face, n)
        if not face:
            fail('Degenerate planar face.')
        if any(dot(n, p) > w for p in pts):
            unsupported('Sewing a non-convex shell requires a general exact B-rep validator.')
        result.append(face)
    result=subdivide_edges(result)
    if require_closed:
        directed = Counter((a, b) for face in result for a, b in zip(face, face[1:]+face[:1]))
        bad = [(a, b) for (a, b), count in directed.items() if count != 1 or directed[b, a] != 1]
        if bad:
            fail('Shell is open, duplicated or non-manifold; boundaries must match exactly.', openEdges=bad[:20])
    data = {'type': 'polyhedron', 'faces': result}
    if require_closed and volume(data) <= 0:
        fail('The closed boundary has zero enclosed volume.')
    return data


def volume(p):
    return sum(dot(face[0], cross(face[i], face[i+1])) for face in p['faces'] for i in range(1, len(face)-1)) / Q(6)


def measure(p):
    from prism import radicals
    sums = [Q(0)] * 3; total = Q(0); area_terms = []
    moment=[[Q(0) for _ in range(3)] for _ in range(3)]
    for face in p['faces']:
        a = face[0]
        area_vector = (Q(0), Q(0), Q(0))
        for i in range(1, len(face)-1):
            b, c = face[i:i+2]
            det = dot(a, cross(b, c)); total += det
            combined=add(add(a,b),c)
            for row in range(3):
                for column in range(3):
                    moment[row][column]+=det*(combined[row]*combined[column]+a[row]*a[column]+b[row]*b[column]+c[row]*c[column])/Q(120)
            for k in range(3):
                sums[k] += det*(a[k]+b[k]+c[k])
            area_vector = add(area_vector, cross(sub(b,a), sub(c,a)))
        area_terms.append(dot(area_vector,area_vector))
    pts = vertices(p['faces'])
    if not total: raise ModelError('DEGENERATE_GEOMETRY','Closed planar boundary has zero signed volume.')
    centroid=tuple(value/(4*total) for value in sums)
    central=[[moment[i][j]-total*centroid[i]*centroid[j]/6 for j in range(3)] for i in range(3)]
    def inertia(tensor):
        trace=sum(tensor[i][i] for i in range(3))
        return [[(trace if i==j else Q(0))-tensor[i][j] for j in range(3)] for i in range(3)]
    return {'volumeMm3': total/6, 'centroid': centroid,
            'secondMoment':moment,'centralSecondMoment':central,
            'inertiaTensor':inertia(moment),'centralInertiaTensor':inertia(central),'momentUnits':'mm^5',
            'areaMm2': radicals(Q(0), area_terms, Q(1,2)),
            'bounds': {'min': tuple(map(min,zip(*pts))), 'max': tuple(map(max,zip(*pts)))}}


def contains(p, point):
    boundary = False
    for f in p['faces']:
        n,w = plane(f); value = dot(n,point)-w
        if value > 0:
            return 'outside'
        boundary |= value == 0
    return 'boundary' if boundary else 'inside'


def clip(p, normal, offset):
    """Keep n.p <= offset. Return None for empty or zero-volume intersections."""
    pts = vertices(p['faces']); signs = [dot(normal, x)-offset for x in pts]
    if max(signs) <= 0:
        return p
    if min(signs) >= 0:
        return None
    faces = []; cut = set()
    for face in p['faces']:
        out = []
        for a,b in zip(face,face[1:]+face[:1]):
            x,y = dot(normal,a)-offset, dot(normal,b)-offset
            if x <= 0:
                out.append(a)
                if x == 0: cut.add(a)
            if x*y < 0:
                q = add(a,mul(sub(b,a),x/Q(x-y))); out.append(q); cut.add(q)
        unique = list(dict.fromkeys(out))
        if len(unique) >= 3:
            n,_ = plane(face); ordered = hull(unique,n)
            if ordered: faces.append(ordered)
    cap = hull(cut,normal)
    if cap: faces.append(cap)
    result = {'type':'polyhedron','faces':faces}
    return result if faces and volume(result) > 0 else None


def difference(a,b):
    remaining=a; result=[]
    for f in b['faces']:
        if remaining is None: break
        n,w=plane(f)
        outside=clip(remaining,mul(n,-1),-w)
        if outside is not None: result.append(outside)
        remaining=clip(remaining,n,w)
    return result


def intersect(a,b):
    for f in b['faces']:
        n,w=plane(f); a=clip(a,n,w)
        if a is None: break
    return a


def boolean(kind,left,right):
    if len(left)*len(right)>4096:
        raise ModelError('MODEL_LIMIT','Exact polyhedron pair limit exceeded.')
    if kind=='intersect':
        out=[p for a in left for b in right if (p:=intersect(a,b)) is not None]
    elif kind=='subtract':
        out=left
        for b in right:
            out=[piece for a in out for piece in difference(a,b)]
            if len(out)>MAX_CELLS: raise ModelError('MODEL_LIMIT','Exact Boolean exceeds 256 convex cells.')
    elif kind=='union':
        out=list(left)
        for b in right:
            pieces=[b]
            for a in out:
                pieces=[p for q in pieces for p in difference(q,a)]
                if len(pieces)+len(out)>MAX_CELLS: raise ModelError('MODEL_LIMIT','Exact Boolean exceeds 256 convex cells.')
            out.extend(pieces)
    else: raise ModelError('INVALID_FEATURE','Choose union, subtract, or intersect.')
    if len(out)>MAX_CELLS: raise ModelError('MODEL_LIMIT','Exact Boolean exceeds 256 convex cells.')
    return out


def from_primitive(p):
    if p['type']=='polyhedron': return [p]
    if p['type']=='box':
        from geometry import exterior_box_faces
        return [make([face for face,_ in exterior_box_faces([p])])]
    if p['type']=='prism':
        from prism import vertices as prism_vertices, triangulate
        a,b=prism_vertices(p); result=[]
        for i,j,k in triangulate(p['polygon']):
            result.append(make([[a[k],a[j],a[i]],[b[i],b[j],b[k]],
                                [a[i],a[j],b[j],b[i]],[a[j],a[k],b[k],b[j]],[a[k],a[i],b[i],b[k]]]))
        return result
    unsupported('This exact Boolean implementation accepts planar polyhedra, boxes and straight-sided prisms. Curved B-rep Booleans remain unsupported.')

def _clip_polygon(poly,n,w):
    """Planar polygon clipped by a half-space, retaining collinear boundary vertices."""
    out=[]
    for a,b in zip(poly,poly[1:]+poly[:1]):
        x,y=dot(n,a)-w,dot(n,b)-w
        if x<=0: out.append(a)
        if x*y<0: out.append(add(a,mul(sub(b,a),x/Q(x-y))))
    out=list(dict.fromkeys(out))
    if len(out)<3: return []
    if not any(any(cross(sub(out[i],out[0]),sub(out[j],out[0]))) for i,j in combinations(range(1,len(out)),2)): return []
    return out


def boundary(parts):
    """Remove exact shared faces and subdivide T-junctions for a watertight output mesh."""
    out=[]
    for i,p in enumerate(parts):
        for f in p['faces']:
            n,w=plane(f); remaining=[f]
            for j,q in enumerate(parts):
                if i==j: continue
                signs=[dot(n,x)-w for x in vertices(q['faces'])]
                if min(signs)!=0 or max(signs)<=0: continue
                next_remaining=[]
                for poly in remaining:
                    inside=poly
                    for qface in q['faces']:
                        if not inside: break
                        qn,qw=plane(qface)
                        values=[dot(qn,x)-qw for x in inside]
                        if min(values)>=0 and max(values)>0:
                            next_remaining.append(inside); inside=[]; break
                        if max(values)<=0: continue
                        outer=_clip_polygon(inside,mul(qn,-1),-qw)
                        if outer: next_remaining.append(outer)
                        inside=_clip_polygon(inside,qn,qw)
                remaining=next_remaining
                if len(remaining)>2048: raise ModelError('MODEL_LIMIT','Exact boundary partition limit exceeded.')
            out.extend(remaining)
    return subdivide_edges(out)


def subdivide_edges(faces):
    """Insert existing exactly collinear vertices so whole and split edges pair."""
    points=vertices(faces)
    if len(points)*sum(len(face) for face in faces)>2000000:
        raise ModelError('MODEL_LIMIT','Boundary subdivision limit exceeded.')
    result=[]
    for face in faces:
        polygon=[]
        for a,b in zip(face,face[1:]+face[:1]):
            direction=sub(b,a)
            squared_length=dot(direction,direction)
            if not squared_length:
                fail('Boundary contains a zero-length edge.')
            along=[]
            for point in points:
                offset=sub(point,a)
                if any(cross(offset,direction)):
                    continue
                distance=dot(offset,direction)
                if 0<=distance<squared_length:
                    along.append((distance,point))
            polygon.extend(point for _,point in sorted(along))
        result.append(polygon)
    return result

def contact(a,b):
    """Exact separating-axis classification for two convex polyhedra."""
    av,bv=vertices(a['faces']),vertices(b['faces'])
    def edge_dirs(p):
        return {sub(q,r) for f in p['faces'] for q,r in zip(f,f[1:]+f[:1])}
    axes=[plane(f)[0] for p in (a,b) for f in p['faces']]
    ae,be=edge_dirs(a),edge_dirs(b)
    if len(ae)*len(be)>100000: raise ModelError('MODEL_LIMIT','Contact-axis limit exceeded.')
    axes.extend(cross(x,y) for x in ae for y in be)
    touching=False
    for axis in axes:
        if not any(axis): continue
        ap=[dot(axis,p) for p in av]; bp=[dot(axis,p) for p in bv]
        if max(ap)<min(bp) or max(bp)<min(ap): return 'separate'
        touching |= max(ap)==min(bp) or max(bp)==min(ap)
    return 'touching' if touching else 'overlap'
