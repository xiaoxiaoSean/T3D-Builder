"""Exact rational model primitives. Floating point is used only by presentation/export."""
from fractions import Fraction as Q
import ast
import keyword
from math import isqrt
import operator
import re

class ModelError(Exception):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code, self.details = code, details


def unsupported(message):
    raise ModelError('UNSUPPORTED_EXACT_OPERATION', message)


def bounded(q):
    if max(q.numerator.bit_length(),q.denominator.bit_length())>240 or abs(q)>10**9:
        raise ModelError('INVALID_PARAMETER','Exact input/intermediate exceeds supported rational range.')
    return q


def number(value, params):
    if isinstance(value,Q): return bounded(value)
    if type(value) is int: return bounded(Q(value))
    if not isinstance(value,str) or len(value)>200: raise ModelError('INVALID_PARAMETER','Use a finite decimal or rational expression.')
    value=value.strip()
    def visit(node):
        if isinstance(node,ast.Constant) and type(node.value) in (int,float):
            raw=ast.get_source_segment(value,node)
            if not re.fullmatch(r'(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]{1,3})?', raw): raise ValueError('invalid decimal')
            return bounded(Q(raw))
        if isinstance(node,ast.Name): return params[node.id]
        if isinstance(node,ast.UnaryOp) and type(node.op) in (ast.USub,ast.UAdd):
            return visit(node.operand)*(-1 if isinstance(node.op,ast.USub) else 1)
        ops={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}
        if isinstance(node,ast.BinOp) and type(node.op) in ops: return bounded(ops[type(node.op)](visit(node.left),visit(node.right)))
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and not node.keywords:
            name=node.func.id
            if name in ('abs','sqrt') and len(node.args)==1:
                argument=visit(node.args[0])
                if name=='abs': return bounded(abs(argument))
                if argument<0: raise ValueError('sqrt requires a nonnegative real argument')
                numerator,denominator=isqrt(argument.numerator),isqrt(argument.denominator)
                if numerator*numerator!=argument.numerator or denominator*denominator!=argument.denominator:
                    unsupported('This expression requires an algebraic coordinate. Exact rational sqrt currently requires square numerator and denominator.')
                return bounded(Q(numerator,denominator))
            if name in ('sin','cos','tan') and len(node.args)==1:
                degrees=visit(node.args[0])%360
                if name=='tan' and degrees in (90,270):
                    raise ModelError('INVALID_PARAMETER','tan is undefined at this degree value.',function='tan',angleDegrees=degrees)
                table={
                    'sin':{0:Q(0),30:Q(1,2),90:Q(1),150:Q(1,2),180:Q(0),210:Q(-1,2),270:Q(-1),330:Q(-1,2)},
                    'cos':{0:Q(1),60:Q(1,2),90:Q(0),120:Q(-1,2),180:Q(-1),240:Q(-1,2),270:Q(0),300:Q(1,2)},
                    'tan':{0:Q(0),45:Q(1),135:Q(-1),180:Q(0),225:Q(1),315:Q(-1)},
                }[name]
                if degrees not in table:
                    unsupported(f'{name}({degrees} degrees) is not rationally representable in the exact rational kernel.')
                return table[degrees]
            if name in ('min','max') and 1<=len(node.args)<=32:
                arguments=[visit(argument) for argument in node.args]
                return (min if name=='min' else max)(arguments)
            raise ValueError('expected abs(x), sqrt(x), sin/cos/tan(x in degrees), or min/max with 1..32 arguments')
        raise ValueError('unsupported expression')
    try: return visit(ast.parse(value,mode='eval').body)
    except (SyntaxError,KeyError,ValueError,ZeroDivisionError,RecursionError) as ex:
        raise ModelError('INVALID_PARAMETER',f'Invalid exact expression {value!r}: {ex}') from ex


def parameters(defs):
    resolved,active={},set()
    class Lookup:
        def __getitem__(self,key): return resolve(key)
    def resolve(key):
        if key in active: raise ModelError('PARAMETER_CYCLE',f'Circular parameter: {key}')
        if key not in resolved:
            active.add(key); resolved[key]=number(defs[key],Lookup()); active.remove(key)
        return resolved[key]
    if not isinstance(defs,dict) or len(defs)>100 or not all(k.isidentifier() and k.isascii() and not keyword.iskeyword(k) for k in defs):
        raise ModelError('INVALID_PARAMETER','Use up to 100 ASCII identifiers.')
    for key in defs: resolve(key)
    return resolved


def json_exact(value):
    if isinstance(value,Q):
        if value.denominator==1: return value.numerator if abs(value.numerator)<=9007199254740991 else str(value.numerator)
        return f'{value.numerator}/{value.denominator}'
    if type(value) is int and abs(value)>9007199254740991: return str(value)
    if isinstance(value,dict): return {k:json_exact(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)): return [json_exact(v) for v in value]
    return value


def v(raw,n,params):
    if not isinstance(raw,(list,tuple)) or len(raw)!=n: raise ModelError('INVALID_VECTOR',f'Expected {n} coordinates.')
    return tuple(number(x,params) for x in raw)


def sub(a,b): return tuple(x-y for x,y in zip(a,b))
def add(a,b): return tuple(x+y for x,y in zip(a,b))
def mul(a,b): return tuple(x*b for x in a)
def dot(a,b): return sum(x*y for x,y in zip(a,b))
def cross(a,b): return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])


# --- exact rational frame normalization -------------------------------------
# Placements may arrive from floating-point CAD input, so axes are often only
# approximately orthonormal. The kernel projects them onto the rational unit
# sphere instead of rejecting them. A direction whose squared length is a
# rational square is normalized exactly; otherwise its length is approximated
# with a rational square root and the normalized direction is moved onto the
# unit sphere through the rational stereographic chart
#   (x,y,z) = (2a,2b,1-a^2-b^2)/(1+a^2+b^2),
# which is exactly on the unit sphere for every rational (a,b). The chart
# parameters are rounded to a fixed 2**-40 grid, so the chosen rational frame is
# deterministic and reproducible. The resulting frames are exact rational
# orthonormal frames: every downstream predicate, transform and measurement
# stays in exact arithmetic; only the approximate input frame is interpreted.
_UNIT_GRID = 1 << 40
_FRAME_COS_MIN = Q(99, 100)  # acos(0.99) is about 8.1 degrees.
_FRAME_COS_SQUARED = _FRAME_COS_MIN * _FRAME_COS_MIN


def _rational_sqrt(value):
    """Return the exact nonnegative square root of a Fraction, or None."""
    numerator, denominator = isqrt(value.numerator), isqrt(value.denominator)
    if numerator * numerator == value.numerator and denominator * denominator == value.denominator:
        return Q(numerator, denominator)
    return None


def _sqrt_approximation(value, bits=96):
    """A rational approximation of sqrt(value) with relative error below 2**-bits."""
    if value <= 0:
        raise ModelError('INVALID_VECTOR', 'A direction must have positive length.')
    bits = max(bits, value.denominator.bit_length() + 32)
    scale = 1 << bits
    scaled = (value.numerator * scale * scale) // value.denominator
    return Q(isqrt(scaled), scale)


def _round_grid(value):
    """Round a rational to the fixed rational grid used for frame normalization."""
    return Q(round(value * _UNIT_GRID), _UNIT_GRID)


def _unit_near(direction):
    """Exact rational unit vector close to a nearly-unit rational direction."""
    axis = max(range(3), key=lambda index: (abs(direction[index]), -index))
    flipped = direction[axis] < 0
    local = tuple(-value if flipped else value for value in direction)
    remaining = [index for index in range(3) if index != axis]
    first, second = remaining
    chord = 1 + local[axis]
    a = _round_grid(local[first] / chord)
    b = _round_grid(local[second] / chord)
    denominator = 1 + a * a + b * b
    result = [Q(0), Q(0), Q(0)]
    result[axis] = (1 - a * a - b * b) / denominator
    result[first] = 2 * a / denominator
    result[second] = 2 * b / denominator
    return tuple(-value if flipped else value for value in result)


def unit_direction(raw, params=None, path=None):
    """Normalize any nonzero exact rational direction onto the rational unit sphere.

    A rational-square length is normalized exactly; otherwise the direction is
    projected with the deterministic stereographic rounding used by framespec.
    """
    direction = v(raw, 3, {} if params is None else params)
    squared = dot(direction, direction)
    if squared == 0:
        raise ModelError('INVALID_VECTOR', 'Direction must be nonzero.', **({'path': path} if path else {}))
    root = _rational_sqrt(squared)
    if root is not None:
        return tuple(value / root for value in direction)
    scale = _sqrt_approximation(squared)
    return _unit_near(tuple(value / scale for value in direction))


def _perpendicular_unit(pole, direction):
    """Exact unit vector perpendicular to the exact unit vector pole near direction."""
    if pole[2] == -1:
        first, second = (Q(1), Q(0), Q(0)), (Q(0), Q(1), Q(0))
    else:
        w = 1 + pole[2]
        x, y = pole[0], pole[1]
        denominator = 2 * w
        first = ((w * w + y * y - x * x) / denominator, -x * y / w, -x)
        second = (-x * y / w, (w * w - y * y + x * x) / denominator, -y)
    alpha, beta = dot(direction, first), dot(direction, second)
    if alpha == -1:
        return mul(first, -1)
    t = _round_grid(beta / (1 + alpha))
    denominator = 1 + t * t
    return add(mul(first, (1 - t * t) / denominator), mul(second, 2 * t / denominator))


def planar_unit_direction(frame, raw, params=None, path=None):
    """Exact rational unit direction inside a frame plane, from any rational direction."""
    direction = v(raw, 3, {} if params is None else params)
    squared = dot(direction, direction)
    if squared == 0:
        raise ModelError('INVALID_VECTOR', 'Direction must be nonzero.', **({'path': path} if path else {}))
    normal = dot(direction, frame['normal'])
    if normal * normal > squared * _FRAME_COS_SQUARED:
        raise ModelError('INVALID_AXIS', 'Direction must lie approximately in the sketch plane.',
                         **({'path': path} if path else {}))
    planar = sub(direction, mul(frame['normal'], normal))
    u = dot(planar, frame['xAxis'])
    vv = dot(planar, frame['yAxis'])
    squared_planar = u * u + vv * vv
    if squared_planar == 0:
        raise ModelError('INVALID_AXIS', 'Direction must have a nonzero in-plane component.',
                         **({'path': path} if path else {}))
    root = _rational_sqrt(squared_planar)
    if root is not None:
        cosine, sine = u / root, vv / root
    else:
        scale = _sqrt_approximation(squared_planar)
        unit = (u / scale, vv / scale)
        if unit[0] == -1:
            cosine, sine = Q(-1), Q(0)
        else:
            t = _round_grid(unit[1] / (1 + unit[0]))
            denominator = 1 + t * t
            cosine, sine = (1 - t * t) / denominator, 2 * t / denominator
    return add(mul(frame['xAxis'], cosine), mul(frame['yAxis'], sine))


def _default_axis(normal):
    """Deterministically choose an exact unit in-plane xAxis for a given normal."""
    candidate = min((abs(normal[index]), index) for index in range(3))[1]
    source = [Q(1) if index == candidate else Q(0) for index in range(3)]
    # The least-aligned coordinate axis cannot be normal-parallel because a unit
    # normal has at least one component with magnitude at most 1/sqrt(3).
    projected = sub(source, mul(normal, dot(source, normal)))
    return _perpendicular_unit(normal, unit_direction(projected))


def framespec(s,params):
    """Exact rational orthonormal placement frame from approximately orthogonal input.

    Existing exactly orthonormal rational input is returned unchanged. Supplying
    only origin and normal selects a deterministic in-plane xAxis.
    """
    origin=v(s['origin'],3,params)
    raw_normal=v(s['normal'],3,params)
    squared_normal=dot(raw_normal,raw_normal)
    if squared_normal==0:
        raise ModelError('INVALID_VECTOR','The frame normal must be nonzero.',path='normal')
    if 'xAxis' in s:
        raw_x=v(s['xAxis'],3,params)
        squared_x=dot(raw_x,raw_x)
        if squared_x==0:
            raise ModelError('INVALID_VECTOR','The frame xAxis must be nonzero.',path='xAxis')
        if squared_x==1 and squared_normal==1 and dot(raw_x,raw_normal)==0:
            return {'origin':origin,'xAxis':raw_x,'normal':raw_normal,'yAxis':cross(raw_normal,raw_x)}
        x=unit_direction(raw_x,path='xAxis')
        perpendicular=sub(raw_normal,mul(raw_x,dot(raw_normal,raw_x)/squared_x))
        if not any(perpendicular):
            raise ModelError('INVALID_FRAME','xAxis and normal must not be parallel.',path='normal',
                             suggestion='Supply approximately perpendicular xAxis and normal vectors.')
        normal=_perpendicular_unit(x,unit_direction(perpendicular,path='normal'))
        if dot(x,raw_x)**2<_FRAME_COS_SQUARED*squared_x or dot(normal,raw_normal)**2<_FRAME_COS_SQUARED*squared_normal:
            raise ModelError('INVALID_FRAME','The frame axes must be nonzero and approximately orthogonal (within about 8 degrees).',
                             path='normal',suggestion='Use a unit xAxis approximately perpendicular to normal, or omit xAxis to select a deterministic in-plane axis.')
        return {'origin':origin,'xAxis':x,'normal':normal,'yAxis':cross(normal,x),'adjusted':True}
    normal=unit_direction(raw_normal,path='normal')
    x=_default_axis(normal)
    if dot(normal,raw_normal)**2<_FRAME_COS_SQUARED*squared_normal:
        raise ModelError('INVALID_FRAME','The frame normal could not be normalized near the requested direction.',path='normal')
    return {'origin':origin,'xAxis':x,'normal':normal,'yAxis':cross(normal,x),'adjusted':True}


BASE={k:framespec({'origin':[0,0,0],'normal':n,'xAxis':x},{}) for k,n,x in [('XY',[0,0,1],[1,0,0]),('XZ',[0,-1,0],[1,0,0]),('YZ',[1,0,0],[0,1,0])]}


def world(f,p): return add(f['origin'],add(mul(f['xAxis'],p[0]),mul(f['yAxis'],p[1])))
def uv(f,p): return tuple(dot(sub(p,f['origin']),f[k]) for k in ('xAxis','yAxis'))


def solve(spec,params):
    items={}
    for e in spec.get('entities',[]):
        eid,kind=e['id'],e['type']
        if not isinstance(eid,str) or not eid or '.' in eid or eid in items: raise ModelError('INVALID_ENTITY','Use unique nonempty entity IDs without dots.')
        keys={'point':('at',),'line':('start','end'),'circle':('center','radius'),'arc':('center','radius','startAngle','sweepAngle'),'bezier':('controlPoints',),'nurbs':('controlPoints',)}.get(kind)
        if keys is None: unsupported(f'Unsupported exact sketch entity {kind}.')
        if kind in ('bezier','nurbs'):
            import surface
            solved=surface.curve(e,params)
        else: solved={'id':eid,'type':kind,'construction':e.get('construction',False),**{k:v(e[k],2,params) if k in ('at','start','end','center') else number(e[k],params) for k in keys}}
        items[eid]=solved
    constraints=spec.get('constraints',[])
    originals={ident:{key:value for key,value in item.items()} for ident,item in items.items()}
    if len(items)>128 or len(constraints)>256: raise ModelError('SKETCH_LIMIT','Sketch is too large.')
    seen=set()
    for c in constraints:
        cid=c['id']
        if not isinstance(cid,str) or not cid or cid in seen: raise ModelError('INVALID_CONSTRAINT','Use unique nonempty constraint IDs.')
        seen.add(cid)
    from linear_constraints import solve as linear_solve, SUPPORTED as LINEAR
    free_inputs,redundancy=linear_solve(items,originals.values(),constraints,params)
    def get(ref):
        eid,_,field=ref.partition('.')
        return items[eid][field or 'at']
    def direction(e): return sub(items[e]['end'],items[e]['start'])
    for c in constraints:
        a,b,t=c['a'],c.get('b'),c['type']; result=True
        val=lambda: number(c['value'],params)
        if t in LINEAR: continue
        elif t=='parallel':
            d,e=direction(a),direction(b); result=d[0]*e[1]==d[1]*e[0]
        elif t=='perpendicular': result=dot(direction(a),direction(b))==0
        elif t=='equal_length': result=dot(direction(a),direction(a))==dot(direction(b),direction(b))
        elif t=='length': result=val()>=0 and dot(direction(a),direction(a))==val()**2
        elif t=='distance': result=val()>=0 and dot(sub(get(b),get(a)),sub(get(b),get(a)))==val()**2
        elif t=='point_on_line':
            d=direction(b); delta=sub(get(a),items[b]['start']); result=d[0]*delta[1]-d[1]*delta[0]==0
        elif t=='symmetric':
            x,y=get(a),get(b); axis=c['axis']; d=direction(axis)
            midpoint=mul(add(x,y),Q(1,2)); delta=sub(midpoint,items[axis]['start'])
            result=dot(sub(x,y),d)==0 and d[0]*delta[1]-d[1]*delta[0]==0
        elif t=='angle':
            from nonlinear_constraints import angle_data
            squared,sign=angle_data(c['value'],params); d,e=direction(a),direction(b)
            result=dot(d,e)**2==squared*dot(d,d)*dot(e,e) and (not sign or dot(d,e)*sign>0)
        elif t=='tangent':
            left,right=items[a],items[b]
            if left['type'] in ('bezier','nurbs') or right['type'] in ('bezier','nurbs'): unsupported('Spline tangency constraints require an exact nonlinear solver.')
            if left['type']=='line' or right['type']=='line':
                ln,cv=(left,right) if left['type']=='line' else (right,left)
                d=sub(ln['end'],ln['start']); w=sub(cv['center'],ln['start'])
                result=(d[0]*w[1]-d[1]*w[0])**2==cv['radius']**2*dot(d,d)
            else:
                d=sub(left['center'],right['center']); r=left['radius']+(-1 if c.get('internal') else 1)*right['radius']
                result=dot(d,d)==r*r and (any(d) or r!=0)
        else: unsupported(f'Constraint {t} is outside the exact solver subset.')
        if not result: raise ModelError('CONSTRAINT_CONFLICT',f"Exact coordinates do not satisfy {c['id']}; edit dimensions or coordinates.",constraintId=c['id'])
    for e in items.values():
        if ('radius' in e and e['radius']<=0) or (e['type']=='line' and e['start']==e['end']) or (e['type']=='arc' and not 0<abs(e['sweepAngle'])<360):
            raise ModelError('DEGENERATE_GEOMETRY',f"Degenerate entity {e['id']}.")
    all_linear=all(c['type'] in LINEAR for c in constraints)
    return {'entities':list(items.values()),'degreesOfFreedom':free_inputs if all_linear or free_inputs==0 else None,
            'linearDegreesOfFreedom':free_inputs,'unboundInputCount':free_inputs,
            'redundant':redundancy,'residuals':[{'id':c['id'],'residual':0} for c in constraints]}
