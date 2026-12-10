"""Associative vector views; no render meshes or raster data enter the drawing model."""
from sketch import Q, ModelError, unsupported


def decimal_exact(q):
    if not isinstance(q,(Q,int)): unsupported('This symbol cannot be represented as a DXF decimal without rounding.')
    q=Q(q); d=q.denominator; a=b=0
    while d%2==0: d//=2; a+=1
    while d%5==0: d//=5; b+=1
    if d!=1: unsupported('This drawing coordinate has a non-terminating decimal. Save .t3bp to retain it without rounding.')
    n=max(a,b); v=abs(q.numerator)*2**(n-a)*5**(n-b); raw=str(v).zfill(n+1)
    return ('-' if q<0 else '')+(raw if not n else raw[:-n]+'.'+raw[-n:])


def dxf(curves):
    out=[]
    def put(*args): out.extend(map(str,args))
    put(0,'SECTION',2,'HEADER',9,'$ACADVER',1,'AC1015',9,'$INSUNITS',70,4,0,'ENDSEC',0,'SECTION',2,'ENTITIES')
    for layer, c in curves:
        if c['type']=='line':
            a,b=c['start'],c['end']; put(0,'LINE',100,'AcDbEntity',8,layer,100,'AcDbLine',10,decimal_exact(a[0]),20,decimal_exact(a[1]),30,0,11,decimal_exact(b[0]),21,decimal_exact(b[1]),31,0)
        elif c['type']=='circle':
            o=c['center']; put(0,'CIRCLE',100,'AcDbEntity',8,layer,100,'AcDbCircle',10,decimal_exact(o[0]),20,decimal_exact(o[1]),30,0,40,decimal_exact(c['radius']))
        elif c['type']=='point':
            o=c['at']; put(0,'POINT',100,'AcDbEntity',8,layer,100,'AcDbPoint',10,decimal_exact(o[0]),20,decimal_exact(o[1]),30,0)
        else: unsupported('DXF writer currently supports exact LINE, CIRCLE and POINT entities.')
    put(0,'ENDSEC',0,'EOF'); return ('\r\n'.join(out)+'\r\n').encode('ascii')



def svg(curves):
    """Write exact-vector SVG entities without rasterization or decimal rounding."""
    from html import escape
    from sketch import number
    items=list(curves); bounds=[]
    def point(value):
        bounds.append((value[0],value[1]))
        return decimal_exact(value[0]),decimal_exact(-value[1])
    def arc_point(curve,angle):
        cosine=number(f'cos({angle})',{}); sine=number(f'sin({angle})',{})
        x,y=curve.get('xAxis',(Q(1),Q(0))),curve.get('yAxis',(Q(0),Q(1)))
        return tuple(curve['center'][i]+curve['radius']*(cosine*x[i]+sine*y[i]) for i in range(2))
    rendered=[]
    for layer,curve in items:
        layer=escape(str(layer),quote=True); kind=curve['type']
        if kind=='line':
            a,b=point(curve['start']),point(curve['end'])
            rendered.append(f'<path data-layer="{layer}" d="M {a[0]} {a[1]} L {b[0]} {b[1]}"/>')
        elif kind=='circle':
            center=curve['center']; radius=curve['radius']
            bounds.extend(((center[0]-radius,center[1]-radius),(center[0]+radius,center[1]+radius)))
            rendered.append(f'<circle data-layer="{layer}" cx="{decimal_exact(center[0])}" cy="{decimal_exact(-center[1])}" r="{decimal_exact(radius)}"/>')
        elif kind=='point':
            center=point(curve['at'])
            rendered.append(f'<circle data-layer="{layer}" cx="{center[0]}" cy="{center[1]}" r="0.5"/>')
        elif kind=='circular_arc':
            center=curve['center']; radius=curve['radius']
            x,y=curve['xAxis'],curve['yAxis']
            cosine,sine=curve['sweepCos'],curve['sweepSin']
            direction=curve['sweepDirection']
            if (dot2(x)!=1 or dot2(y)!=1 or x[0]*y[0]+x[1]*y[1]!=0 or
                    cosine*cosine+sine*sine!=1 or (cosine,sine)==(1,0) or
                    type(direction) is not int or direction not in (-1,1) or radius<=0):
                unsupported('Exact SVG circular arcs require a rational orthonormal basis and nonzero unit-circle sweep.')
            start=point(curve['start']); end=point(curve['end'])
            # World-coordinate extrema occur in the four world-axis radial
            # directions. Sector membership uses exact half-plane predicates.
            for coordinate in range(2):
                for sign in (-1,1):
                    u,v=sign*x[coordinate],direction*sign*y[coordinate]
                    last=cosine*v-sine*u
                    within=(v>=0 and last<=0) if sine>=0 else (v>=0 or last<=0)
                    if within:
                        candidate=list(center)
                        candidate[coordinate]+=sign*radius
                        point(candidate)
            large=int(sine<0)
            orientation=x[0]*y[1]-x[1]*y[0]
            clockwise=int(orientation*direction<0)
            rendered.append(f'<path data-layer="{layer}" fill="none" d="M {start[0]} {start[1]} A {decimal_exact(radius)} {decimal_exact(radius)} 0 {large} {clockwise} {end[0]} {end[1]}"/>')
        elif kind=='arc':
            start_angle=Q(curve['startAngle']); sweep=Q(curve['sweepAngle']); radius=curve['radius']
            x,y=curve.get('xAxis',(Q(1),Q(0))),curve.get('yAxis',(Q(0),Q(1)))
            if dot2(x)!=1 or dot2(y)!=1 or x[0]*y[0]+x[1]*y[1]!=0:
                unsupported('Exact SVG arcs require a rational orthonormal view basis.')
            if radius<=0 or not 0<abs(sweep)<=360:
                unsupported('Exact SVG angular arcs require a positive radius and nonzero sweep at most one turn.')
            center=curve['center']
            # A circle's world bounds enclose a rotated arc without requiring
            # trigonometric evaluation at irrational extremum parameters.
            bounds.extend(((center[0]-radius,center[1]-radius),(center[0]+radius,center[1]+radius)))
            if abs(sweep)==360:
                rendered.append(f'<circle data-layer="{layer}" cx="{decimal_exact(center[0])}" cy="{decimal_exact(-center[1])}" r="{decimal_exact(radius)}"/>')
                continue
            start=point(arc_point(curve,start_angle)); end=point(arc_point(curve,start_angle+sweep))
            large=1 if abs(sweep)>180 else 0
            orientation=x[0]*y[1]-x[1]*y[0]
            clockwise=1 if orientation*sweep<0 else 0
            rendered.append(f'<path data-layer="{layer}" fill="none" d="M {start[0]} {start[1]} A {decimal_exact(radius)} {decimal_exact(radius)} 0 {large} {clockwise} {end[0]} {end[1]}"/>')
        else:
            unsupported(f'Exact SVG export does not yet support drawing entity {kind!r}.')
    if not bounds:
        unsupported('Cannot export an empty drawing view to SVG.')
    xmin=min(point[0] for point in bounds); xmax=max(point[0] for point in bounds)
    ymin=min(point[1] for point in bounds); ymax=max(point[1] for point in bounds)
    margin=Q(1,2); width=max(xmax-xmin,Q(1))+2*margin; height=max(ymax-ymin,Q(1))+2*margin
    body=''.join(rendered)
    document=(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{decimal_exact(xmin-margin)} '
              f'{decimal_exact(-ymax-margin)} {decimal_exact(width)} {decimal_exact(height)}" '
              f'width="{decimal_exact(width)}mm" height="{decimal_exact(height)}mm">'
              f'<g fill="none" stroke="#111" stroke-width="0.2">{body}</g></svg>')
    return document.encode('utf-8')


def dot2(vector):
    return vector[0]*vector[0]+vector[1]*vector[1]
