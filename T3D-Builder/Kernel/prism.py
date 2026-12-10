"""Exact straight-sided profiles and prisms over rational coordinates."""
from sketch import Q, ModelError, add, sub, mul, dot, world, uv


def orient(a,b,c):
    x,y=sub(b,a); u,v=sub(c,a)
    return x*v-y*u


def on(a,b,p): return orient(a,b,p)==0 and all(min(x,y)<=z<=max(x,y) for x,y,z in zip(a,b,p))


def intersects(a,b,c,d):
    x,y,u,v=orient(a,b,c),orient(a,b,d),orient(c,d,a),orient(c,d,b)
    return x*y<0 and u*v<0 or on(a,b,c) or on(a,b,d) or on(c,d,a) or on(c,d,b)


def pairs(poly): return zip(poly,poly[1:]+poly[:1])


def profile_polygon(edges):
    if len(edges)<3: raise ModelError('INVALID_PROFILE','A polygon needs at least three edges.')
    poly=[edges[0]['start']]; current=edges[0]['end']
    for edge in edges[1:]:
        if current not in (edge['start'],edge['end']): raise ModelError('INVALID_PROFILE','Polygon segments must connect exactly in loop order.')
        poly.append(current); current=edge['end'] if current==edge['start'] else edge['start']
    if current!=poly[0] or len(set(poly))!=len(poly): raise ModelError('INVALID_PROFILE','Polygon must be closed and must not repeat vertices.')
    for i in range(len(poly)):
        if not orient(poly[i-1],poly[i],poly[(i+1)%len(poly)]): raise ModelError('INVALID_PROFILE','Remove consecutive collinear edges.')
    seg=list(pairs(poly)); n=len(seg)
    for i,(a,b) in enumerate(seg):
        for j in range(i+2,n):
            if i==0 and j==n-1: continue
            if intersects(a,b,*seg[j]): raise ModelError('INVALID_PROFILE','The profile crosses or touches itself.')
    area2=sum(a[0]*b[1]-a[1]*b[0] for a,b in seg)
    if not area2: raise ModelError('INVALID_PROFILE','Polygon area is zero.')
    return poly if area2>0 else list(reversed(poly))


def make(frame,edges,height):
    poly=profile_polygon(edges)
    bottom=frame if height>0 else {**frame,'origin':add(frame['origin'],mul(frame['normal'],height))}
    return {'type':'prism','frame':bottom,'height':abs(height),'polygon':poly}


def location(poly,p):
    if any(on(a,b,p) for a,b in pairs(poly)): return 'boundary'
    x,y=p; parity=False
    for a,b in pairs(poly):
        if (a[1]>y)!=(b[1]>y):
            hit=a[0]+(y-a[1])*(b[0]-a[0])/(b[1]-a[1]); parity ^= hit>x
    return 'inside' if parity else 'outside'


def contains(p,xyz):
    frame=p['frame']; h=dot(sub(xyz,frame['origin']),frame['normal']); length=p['height']
    if not 0<=h<=length: return 'outside'
    state=location(p['polygon'],uv(frame,xyz))
    return 'boundary' if state!='outside' and h in (0,length) else state


def vertices(p):
    f=p['frame']; lo=[world(f,xy) for xy in p['polygon']]; delta=mul(f['normal'],p['height'])
    return lo,[add(point,delta) for point in lo]


def measure(p):
    poly=p['polygon']; f=p['frame']; h=p['height']; weights=[a[0]*b[1]-a[1]*b[0] for a,b in pairs(poly)]
    twice=sum(weights); center=tuple(sum((a[i]+b[i])*w for (a,b),w in zip(pairs(poly),weights))/(3*twice) for i in range(2))
    from geometry import point_minmax
    lo,hi=vertices(p); a,b=point_minmax(lo+hi)
    lengths=[dot(sub(y,x),sub(y,x)) for x,y in pairs(poly)]
    import polyhedron
    exact=polyhedron.measure({'faces':polyhedron.boundary(polyhedron.from_primitive(p))})
    return {**exact,'volumeMm3':twice*h/2,'centroid':add(world(f,center),mul(f['normal'],h/2)),
            'bounds':{'min':a,'max':b},'areaMm2':radicals(twice,lengths,h),'lengthMm':radicals(len(poly)*h,lengths,Q(2))}


def radicals(constant,values,factor):
    from math import isqrt
    from collections import Counter
    terms=[]
    for x,count in sorted(Counter(values).items()):
        a,b=isqrt(x.numerator),isqrt(x.denominator)
        if a*a==x.numerator and b*b==x.denominator: constant+=factor*count*Q(a,b)
        else: terms.append({'factor':factor*count,'sqrt':x})
    return {'constant':constant,'terms':terms} if terms else constant


def triangulate(poly):
    # Ear clipping uses exact orientation: float conversion happens only after the mesh topology is fixed.
    remain=list(range(len(poly))); triangles=[]
    while len(remain)>3:
        for i,b in enumerate(remain):
            a,c=remain[i-1],remain[(i+1)%len(remain)]
            x,y,z=poly[a],poly[b],poly[c]
            if orient(x,y,z)<=0: continue
            if any(min(orient(x,y,poly[k]),orient(y,z,poly[k]),orient(z,x,poly[k]))>=0 for k in remain if k not in (a,b,c)): continue
            triangles.append((a,b,c)); remain.pop(i); break
        else: raise ModelError('INVALID_PROFILE','Could not triangulate the simple profile.')
    triangles.append(tuple(remain)); return triangles
