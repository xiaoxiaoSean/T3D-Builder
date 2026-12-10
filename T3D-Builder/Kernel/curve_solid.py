"""Certified exact solids between two polynomial graph curves, extruded along a plane normal."""
from math import comb
from sketch import Q, ModelError, add, sub, mul, dot, world, uv, unsupported
from surface import bezier


def elevate(values,n):
    values=list(values)
    while len(values)-1<n:
        d=len(values)-1
        values=[values[0]]+[Q(i,d+1)*values[i-1]+(1-Q(i,d+1))*values[i] for i in range(1,d+1)]+[values[-1]]
    return values


def power(values):
    n=len(values)-1; result=[Q(0)]*(n+1)
    for i,c in enumerate(values):
        for k in range(n-i+1): result[i+k]+=c*comb(n,i)*comb(n-i,k)*(-1)**k
    return result


def plus(a,b,sign=1):
    return [(a[i] if i<len(a) else 0)+sign*(b[i] if i<len(b) else 0) for i in range(max(len(a),len(b)))]


def product(a,b):
    out=[Q(0)]*(len(a)+len(b)-1)
    for i,x in enumerate(a):
        for j,y in enumerate(b): out[i+j]+=x*y
    return out


def integral(values): return sum(v/Q(i+1) for i,v in enumerate(values))


def make(frame,edges,height):
    if not height: raise ModelError('INVALID_PARAMETER','Extrusion distance cannot be zero.')
    if not 2<=len(edges)<=4: unsupported('Curved sketch filling currently accepts two polynomial X-graph boundaries and optional vertical closing lines.')
    for e in edges:
        if e.get('weights') and len(set(e['weights']))!=1: unsupported('Rational weighted profiles need an exact rational-curve solid constructor; polynomial filling cannot discard the weights.')
        if e['type'] not in ('line','bezier'): unsupported('This exact curved fill requires polynomial Bezier or straight boundaries.')
    # The first edge may face either way. Its shared endpoint with the last
    # edge fixes the loop seam without reordering or discarding input edges.
    ordered=None
    for start in (edges[0]['start'],edges[0]['end']):
        if start not in (edges[-1]['start'],edges[-1]['end']): continue
        candidate=[]; current=start
        for e in edges:
            points=e.get('controlPoints',[e['start'],e['end']])
            if e['start']==current: points=list(points)
            elif e['end']==current: points=list(reversed(points))
            else: break
            if points[0]!=current or points[-1] not in (e['start'],e['end']): break
            candidate.append(points); current=points[-1]
        if len(candidate)==len(edges) and current==start:
            ordered=candidate
            break
    if ordered is None:
        raise ModelError('INVALID_PROFILE','Profile segments must join exactly in single closed loop order.')
    graphs=[]; vertical=[]
    for points in ordered:
        lo,hi=points[0][0],points[-1][0]
        if lo==hi:
            if len(points)!=2: unsupported('Closing edges must be straight.')
            vertical.append(points); continue
        if lo>hi: points=list(reversed(points)); lo,hi=hi,lo
        n=len(points)-1
        if any(p[0]!=lo+(hi-lo)*Q(i,n) for i,p in enumerate(points)):
            unsupported('The supported curved solid requires affine X in each polynomial boundary; no inverse parameter approximation is used.')
        graphs.append(points)
    if len(graphs)!=2: raise ModelError('INVALID_PROFILE','A filled graph profile needs upper and lower nonvertical boundaries.')
    a,b=graphs
    if a[0][0]!=b[0][0] or a[-1][0]!=b[-1][0]: raise ModelError('INVALID_PROFILE','Upper/lower curves must span the same X interval.')
    # Every noncoincident graph endpoint needs exactly one direct closing
    # line. Matching whole endpoint pairs rejects overlapping return spikes.
    required=[(a[i],b[i]) for i in (0,-1) if a[i]!=b[i]]
    for points in vertical:
        pair=next((pair for pair in required if points==list(pair) or points==list(reversed(pair))),None)
        if pair is None:
            raise ModelError('INVALID_PROFILE','Closing edges must directly join distinct upper/lower endpoints exactly once.')
        required.remove(pair)
    if required:
        raise ModelError('INVALID_PROFILE','Upper/lower endpoints require direct closing edges.')
    n=max(len(a),len(b))-1; ya=elevate([p[1] for p in a],n); yb=elevate([p[1] for p in b],n)
    d=[x-y for x,y in zip(ya,yb)]
    if all(x<=0 for x in d): lower,upper=a,b
    elif all(x>=0 for x in d): lower,upper=b,a
    else: unsupported('Curve order could not be proved from exact Bernstein coefficients; split into ordered graph regions.')
    if not any(d): raise ModelError('DEGENERATE_GEOMETRY','The two profile boundaries coincide.')
    bottom=frame if height>0 else {**frame,'origin':add(frame['origin'],mul(frame['normal'],height))}
    return {'type':'curve_prism','frame':bottom,'height':abs(height),'lower':lower,'upper':upper}


def contains(p,point):
    f=p['frame']; h=dot(sub(point,f['origin']),f['normal']); x,y=uv(f,point)
    a,b=p['lower'],p['upper']; lo,hi=a[0][0],a[-1][0]
    if not 0<=h<=p['height'] or not lo<=x<=hi: return 'outside'
    t=(x-lo)/(hi-lo); low=bezier(a,t)[1]; high=bezier(b,t)[1]
    if not low<=y<=high: return 'outside'
    return 'boundary' if h in (0,p['height']) or x in (lo,hi) or y in (low,high) else 'inside'


def measure(p):
    from exact_expr import add as scalar_add, multiply
    from mass_properties import from_local_moments
    import affine

    a,b=p['lower'],p['upper']; lo,hi=a[0][0],a[-1][0]; width=hi-lo
    lower,upper=power([x[1] for x in a]),power([x[1] for x in b]); gap=plus(upper,lower,-1)
    area=width*integral(gap)
    if area<=0: raise ModelError('INVALID_SOLID','Curved profile has nonpositive exact area.')
    horizontal=[lo,width]
    squared_gap=plus(product(upper,upper),product(lower,lower),-1)
    cubed_gap=plus(product(product(upper,upper),upper),product(product(lower,lower),lower),-1)
    mx=width*integral(product(horizontal,gap))
    my=width*integral(squared_gap)/2
    xx=width*integral(product(product(horizontal,horizontal),gap))
    yy=width*integral(cubed_gap)/3
    xy=width*integral(product(horizontal,squared_gap))/2
    height=p['height']; volume=area*height
    first=[mx*height,my*height,area*height**2/2]
    second=[[xx*height,xy*height,mx*height**2/2],
            [xy*height,yy*height,my*height**2/2],
            [mx*height**2/2,my*height**2/2,area*height**3/3]]
    frame=p['frame']
    tensors=from_local_moments(frame['origin'],[frame[key] for key in ('xAxis','yAxis','normal')],
                              volume,first,second)
    lengths=[]
    for polynomial in (lower,upper):
        derivative=[Q(i)*coefficient for i,coefficient in enumerate(polynomial) if i]
        if not derivative:
            lengths.append(width)
            continue
        squared=plus([width**2],product(derivative,derivative))
        lengths.append({'type':'definiteIntegral',
                        'variables':[{'name':'t','lower':Q(0),'upper':Q(1)}],
                        'integrand':'sqrt(sum(coefficients[k]*t^k,k=0..degree))',
                        'parameters':{'coefficients':squared,'degree':len(squared)-1}})
    perimeter=scalar_add(b[0][1]-a[0][1],b[-1][1]-a[-1][1],*lengths)
    return {**tensors,'volumeMm3':volume,'profileAreaMm2':area,
            'profilePerimeterMm':perimeter,
            'bounds':affine._curve_bounds(p,affine.IDENTITY,(Q(0),)*3),
            'areaMm2':scalar_add(2*area,multiply(height,perimeter)),
            'geometryKind':'solid','solidRepresentation':'exact_polynomial_curve_extrusion',
            'massPropertyRepresentation':'exact_closed_form'}


def section(p,frame):
    from sketch import cross
    if any(cross(frame['normal'],p['frame']['normal'])): unsupported('Curved profile section currently requires a plane parallel to its sketch.')
    h=dot(sub(frame['origin'],p['frame']['origin']),p['frame']['normal'])
    if not 0<=h<=p['height']: return {'curves':[],'coplanar':[],'points':[]}
    delta=mul(p['frame']['normal'],h)
    curves=[]
    for points in (p['lower'],list(reversed(p['upper']))):
        controls=[uv(frame,add(world(p['frame'],q),delta)) for q in points]
        curves.append({'type':'bezier','degree':len(controls)-1,'controlPoints':controls,'start':controls[0],'end':controls[-1],'domain':[0,1]})
    for a,b in ((p['lower'][-1],p['upper'][-1]),(p['upper'][0],p['lower'][0])):
        if a!=b: curves.append({'type':'line','start':uv(frame,add(world(p['frame'],a),delta)),'end':uv(frame,add(world(p['frame'],b),delta))})
    boundary=h in (0,p['height'])
    return {'curves':[] if boundary else curves,'coplanar':curves if boundary else [],'points':[]}
