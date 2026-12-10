"""Exact rational polynomial/rational B-spline curves and tensor-product patches."""
from math import comb
from sketch import Q, ModelError, number, v, cross


def bernstein(n,i,t): return Q(comb(n,i))*t**i*(1-t)**(n-i)
def bezier(points,t):
    n=len(points)-1
    return tuple(sum(bernstein(n,i,t)*p[k] for i,p in enumerate(points)) for k in range(len(points[0])))

def validate_degree(degree,count):
    if type(degree) is not int or not 1<=degree<count<=16: raise ModelError('INVALID_SPLINE','Degree must be positive and less than the 2..16 control-point count.')

def clamped_knots(degree,count):
    validate_degree(degree,count)
    interior=count-degree-1
    return [Q(0)]*(degree+1)+[Q(i,interior+1) for i in range(1,interior+1)]+[Q(1)]*(degree+1)


def validate(degree,count,knots):
    validate_degree(degree,count)
    if len(knots)!=count+degree+1 or any(a>b for a,b in zip(knots,knots[1:])): raise ModelError('INVALID_SPLINE','Knot vector length or order is invalid.')
    if any(knots[i]==knots[i+degree+1] for i in range(len(knots)-degree-1)): raise ModelError('INVALID_SPLINE','Knot multiplicity exceeds degree plus one.')
    if knots[degree]>=knots[count]: raise ModelError('INVALID_SPLINE','Spline parameter domain is empty.')

def span(degree,points,knots,t):
    n=len(points)-1; lo,hi=knots[degree],knots[n+1]
    if not lo<=t<=hi: raise ModelError('INVALID_PARAMETER','Spline parameter is outside its exact knot domain.')
    if t==hi:
        # The closed upper endpoint uses the last nonempty span's left limit.
        while knots[n]==hi: n-=1
        return n
    left,right=degree,n+1
    while right-left>1:
        mid=(left+right)//2
        if t<knots[mid]: right=mid
        else: left=mid
    return left

def de_boor(degree,points,knots,t):
    k=span(degree,points,knots,t); d=[tuple(p) for p in points[k-degree:k+1]]
    for r in range(1,degree+1):
        for j in range(degree,r-1,-1):
            i=k-degree+j; den=knots[i+degree-r+1]-knots[i]
            alpha=Q(0) if den==0 else (t-knots[i])/den
            d[j]=tuple((1-alpha)*x+alpha*y for x,y in zip(d[j-1],d[j]))
    return d[degree]

def rational_eval(degree,points,weights,knots,t):
    h=[tuple(x*w for x in p)+(w,) for p,w in zip(points,weights)]
    result=de_boor(degree,h,knots,t); w=result[-1]
    if not w: raise ModelError('SINGULAR_SPLINE','Rational spline has zero homogeneous weight.')
    return tuple(x/w for x in result[:-1])

def spline_derivative(degree,points,weights,knots,t):
    h=[tuple(x*w for x in p)+(w,) for p,w in zip(points,weights)]
    d=[tuple(degree*(b-a)/(knots[i+degree+1]-knots[i+1]) if knots[i+degree+1]!=knots[i+1] else Q(0) for a,b in zip(h[i],h[i+1])) for i in range(len(h)-1)]
    k=knots[1:-1]; val=de_boor(degree-1,d,k,t); base=de_boor(degree,h,knots,t)
    if not base[-1]: raise ModelError('SINGULAR_SPLINE','Rational spline has zero homogeneous weight.')
    return tuple((val[i]*base[-1]-base[i]*val[-1])/(base[-1]**2) for i in range(len(base)-1))

def curve(spec,params):
    points=spec.get('controlPoints')
    if not isinstance(points,list) or not 2<=len(points)<=16: raise ModelError('INVALID_CURVE','Use 2..16 control points.')
    points=[v(p,2,params) for p in points]
    raw_weights=spec.get('weights',[1]*len(points))
    if not isinstance(raw_weights,list) or len(raw_weights)!=len(points): raise ModelError('INVALID_SPLINE','Weights must match the control-point count.')
    weights=[number(x,params) for x in raw_weights]
    if any(w<=0 for w in weights): raise ModelError('INVALID_SPLINE','All rational weights must be positive.')
    kind=spec.get('type','bezier')
    if kind=='bezier':
        if len(set(points))<2: raise ModelError('INVALID_CURVE','A curve needs two distinct control points.')
        return {'id':spec['id'],'type':'bezier','construction':bool(spec.get('construction',False)),'degree':len(points)-1,'controlPoints':points,'weights':weights,'domain':[Q(0),Q(1)],'start':points[0],'end':points[-1]}
    if kind!='nurbs': raise ModelError('INVALID_CURVE','Curve type must be bezier or nurbs.')
    degree=spec.get('degree'); validate_degree(degree,len(points))
    raw_knots=spec['knots'] if 'knots' in spec else clamped_knots(degree,len(points))
    if not isinstance(raw_knots,list): raise ModelError('INVALID_SPLINE','Knots must be a list.')
    knots=[number(x,params) for x in raw_knots]
    validate(degree,len(points),knots)
    domain=[knots[degree],knots[len(points)]]
    return {'id':spec['id'],'type':'nurbs','construction':bool(spec.get('construction',False)),'degree':degree,'controlPoints':points,'weights':weights,'knots':knots,'domain':domain,
            'start':rational_eval(degree,points,weights,knots,domain[0]),'end':rational_eval(degree,points,weights,knots,domain[1])}

def surface(spec,params):
    rows=spec.get('controlNet')
    if not isinstance(rows,list) or not 2<=len(rows)<=16 or any(not isinstance(row,list) for row in rows): raise ModelError('INVALID_SURFACE','Use a 2..16 by 2..16 control net.')
    width=len(rows[0])
    if not 2<=width<=16 or any(len(row)!=width for row in rows): raise ModelError('INVALID_SURFACE','Control net must be rectangular.')
    net=[[v(p,3,params) for p in row] for row in rows]; pu=spec.get('uDegree',len(net)-1); pv=spec.get('vDegree',width-1)
    validate_degree(pu,len(net)); validate_degree(pv,width)
    raw_weights=spec.get('weights',[[1]*width for _ in net])
    if not isinstance(raw_weights,list) or len(raw_weights)!=len(net) or any(not isinstance(row,list) or len(row)!=width for row in raw_weights): raise ModelError('INVALID_SURFACE','Weight net must match control net dimensions.')
    weights=[[number(w,params) for w in row] for row in raw_weights]
    periodic_u=spec.get('periodicU',False); periodic_v=spec.get('periodicV',False)
    if type(periodic_u) is not bool or type(periodic_v) is not bool:
        raise ModelError('INVALID_SURFACE','periodicU and periodicV must be boolean.')
    for flag,degree,count,field in ((periodic_u,pu,len(net),'uKnots'),(periodic_v,pv,width,'vKnots')):
        if flag and (degree<2 or count+degree>16):
            raise ModelError('INVALID_SURFACE','C1 periodic directions need degree >=2 and independent count + degree <=16.')
        if flag and field in spec:
            raise ModelError('INVALID_SURFACE','Periodic directions generate a uniform cyclic knot vector. Omit its explicit knot field.')
    u_count=len(net); v_count=width
    if periodic_u:
        net=net+net[:pu]; weights=weights+weights[:pu]
    if periodic_v:
        net=[row+row[:pv] for row in net]; weights=[row+row[:pv] for row in weights]
    width=len(net[0])
    raw_ku=([Q(i) for i in range(-pu,u_count+pu+1)] if periodic_u else
            spec['uKnots'] if 'uKnots' in spec else clamped_knots(pu,len(net)))
    raw_kv=([Q(i) for i in range(-pv,v_count+pv+1)] if periodic_v else
            spec['vKnots'] if 'vKnots' in spec else clamped_knots(pv,width))
    if not isinstance(raw_ku,list) or not isinstance(raw_kv,list): raise ModelError('INVALID_SPLINE','Knots must be lists.')
    ku=[number(x,params) for x in raw_ku]; kv=[number(x,params) for x in raw_kv]
    validate(pu,len(net),ku); validate(pv,width,kv)
    for row in weights:
        if any(w<=0 for w in row): raise ModelError('INVALID_SURFACE','Rational weights must be positive.')
    return {'type':'nurbs_surface','uDegree':pu,'vDegree':pv,'controlNet':net,'weights':weights,'uKnots':ku,'vKnots':kv,
            'uDomain':[ku[pu],ku[len(net)]],'vDomain':[kv[pv],kv[width]],
            'periodicU':periodic_u,'periodicV':periodic_v,
            'independentUCount':u_count,'independentVCount':v_count}

def _homogeneous_rows(s): return [[tuple(x*w for x in p)+(w,) for p,w in zip(row,wr)] for row,wr in zip(s['controlNet'],s['weights'])]
def rational_homogeneous(s,u,vv):
    rows=[de_boor(s['vDegree'],row,s['vKnots'],vv) for row in _homogeneous_rows(s)]
    return de_boor(s['uDegree'],rows,s['uKnots'],u)
def evaluate_surface(s,u,vv):
    if not s['uDomain'][0]<=u<=s['uDomain'][1] or not s['vDomain'][0]<=vv<=s['vDomain'][1]: raise ModelError('INVALID_PARAMETER','Surface parameters are outside the exact knot domain.')
    h=rational_homogeneous(s,u,vv); w=h[-1]
    if not w: raise ModelError('SINGULAR_SURFACE','Surface homogeneous weight is zero.')
    return tuple(x/w for x in h[:-1])
def surface_bounds(s):
    pts=s['controlNet']; return {'min':tuple(min(p[k] for row in pts for p in row) for k in range(3)), 'max':tuple(max(p[k] for row in pts for p in row) for k in range(3))}
def _partial(s,u,vv,axis):
    hnet=_homogeneous_rows(s); pu,pv=s['uDegree'],s['vDegree']; ku,kv=s['uKnots'],s['vKnots']
    if axis=='u':
        deriv=[[tuple(pu*(b-a)/(ku[i+pu+1]-ku[i+1]) if ku[i+pu+1]!=ku[i+1] else Q(0) for a,b in zip(hnet[i][j],hnet[i+1][j])) for j in range(len(hnet[0]))] for i in range(len(hnet)-1)]
        rows=[de_boor(pv,row,kv,vv) for row in deriv]; dh=de_boor(pu-1,rows,ku[1:-1],u)
    else:
        deriv=[[tuple(pv*(b-a)/(kv[j+pv+1]-kv[j+1]) if kv[j+pv+1]!=kv[j+1] else Q(0) for a,b in zip(row[j],row[j+1])) for j in range(len(row)-1)] for row in hnet]
        rows=[de_boor(pv-1,row,kv[1:-1],vv) for row in deriv]; dh=de_boor(pu,rows,ku,u)
    base=rational_homogeneous(s,u,vv); w=base[-1]
    if not w: raise ModelError('SINGULAR_SURFACE','Surface homogeneous weight is zero.')
    return tuple((dh[k]*w-base[k]*dh[-1])/(w*w) for k in range(3))

def evaluate_curve(c,t):
    if not c['domain'][0]<=t<=c['domain'][1]: raise ModelError('INVALID_PARAMETER','Curve parameter is outside its exact knot domain.')
    if c['type']=='bezier':
        return rational_eval(c['degree'],c['controlPoints'],c.get('weights',[Q(1)]*len(c['controlPoints'])),clamped_knots(c['degree'],len(c['controlPoints'])),t)
    return rational_eval(c['degree'],c['controlPoints'],c['weights'],c['knots'],t)

def normal(s,u,vv):
    a,b=_partial(s,u,vv,'u'),_partial(s,u,vv,'v'); n=cross(a,b)
    if not any(n): raise ModelError('SINGULAR_SURFACE','Surface normal is undefined at this parameter.')
    return {'point':evaluate_surface(s,u,vv),'normal':n}

