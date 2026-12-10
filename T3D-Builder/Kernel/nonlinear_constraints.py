"""Convert supported sketch relations to exact rational polynomial equations."""
from sketch import Q,ModelError,number,sub,dot,unsupported
from polynomial_constraints import Polynomial,solve,evaluate

SUPPORTED={'parallel','perpendicular','equal_length','length','distance','tangent','point_on_line','symmetric','angle'}


def angle_data(raw,params):
    angle=number(raw,params)
    squared={Q(0):Q(1),Q(30):Q(3,4),Q(45):Q(1,2),Q(60):Q(1,4),Q(90):Q(0),
             Q(120):Q(1,4),Q(135):Q(1,2),Q(150):Q(3,4),Q(180):Q(1)}
    if angle not in squared:
        unsupported('Driving angles currently support 0,30,45,60,90,120,135,150,180 degrees with exact rational cosine squares.')
    return squared[angle],0 if angle==90 else 1 if angle<90 else -1


def drive(items,constraints,params,fields,rows,values):
    relations=[constraint for constraint in constraints if constraint['type'] in SUPPORTED]
    if not relations: return 0
    entities={constraint[key].partition('.')[0] for constraint in relations for key in ('a','b','axis') if isinstance(constraint.get(key),str)}
    dependencies={}
    for index in values:
        dependencies[index]=set().union(*(dependencies[key] for key in rows[index][0])) if index in rows else {index}
    needed=set().union(*(dependencies[index] for (ident,key),indices in fields.items() if ident in entities for index in indices))
    free=[index for index in values if index not in rows and index in needed]
    count=len(free); solved={}; seeds=[values[index] for index in free]
    for index in values:
        if index in rows:
            coefficients,target=rows[index]
            solved[index]=Polynomial.constant(target,count)-sum((coefficient*solved[key] for key,coefficient in coefficients.items()),Polynomial.constant(0,count))
        else: solved[index]=Polynomial.variable(free.index(index),count) if index in free else Polynomial.constant(values[index],count)
    symbolic={key:tuple(solved[index] for index in indices) for key,indices in fields.items()}
    def point(ref):
        ident,_,field=ref.partition('.')
        result=symbolic.get((ident,field or 'at'))
        if result is None or len(result)!=2: raise ModelError('INVALID_CONSTRAINT','Point reference must identify a sketch point.',reference=ref)
        return result
    def direction(ident):
        if items.get(ident,{}).get('type')!='line': raise ModelError('INVALID_CONSTRAINT','Expected a line entity.',reference=ident)
        return sub(symbolic[ident,'end'],symbolic[ident,'start'])
    def radius(ident):
        value=symbolic.get((ident,'radius'))
        if value is None: raise ModelError('INVALID_CONSTRAINT','Expected a circular entity.',reference=ident)
        return value[0]
    equations=[]
    def zero(value): equations.append(value.terms if isinstance(value,Polynomial) else Polynomial.constant(value,count).terms)
    def cross2(a,b): return a[0]*b[1]-a[1]*b[0]
    for constraint in relations:
        typ=constraint['type']; a=constraint['a']; b=constraint.get('b')
        if typ in ('parallel','perpendicular','equal_length','angle'):
            d,e=direction(a),direction(b)
            if typ=='parallel': zero(cross2(d,e))
            elif typ=='perpendicular': zero(dot(d,e))
            elif typ=='equal_length': zero(dot(d,d)-dot(e,e))
            else:
                squared,sign=angle_data(constraint['value'],params)
                if not squared: zero(dot(d,e))
                elif squared==1: zero(cross2(d,e))
                else: zero(dot(d,e)**2-squared*dot(d,d)*dot(e,e))
        elif typ in ('length','distance'):
            value=number(constraint['value'],params)
            if value<0: raise ModelError('INVALID_CONSTRAINT','Length and distance dimensions must be nonnegative.')
            d=direction(a) if typ=='length' else sub(point(b),point(a))
            zero(dot(d,d)-value*value)
        elif typ=='point_on_line': zero(cross2(sub(point(a),symbolic[b,'start']),direction(b)))
        elif typ=='symmetric':
            x,y=point(a),point(b); axis=constraint['axis']; d=direction(axis)
            zero(dot(sub(x,y),d))
            zero(cross2(sub(tuple((i+j)/2 for i,j in zip(x,y)),symbolic[axis,'start']),d))
        elif typ=='tangent':
            left,right=items[a],items[b]
            if left['type']=='line' or right['type']=='line':
                line_id,circle_id=(a,b) if left['type']=='line' else (b,a)
                d=direction(line_id); w=sub(symbolic[circle_id,'center'],symbolic[line_id,'start'])
                zero(cross2(d,w)**2-radius(circle_id)**2*dot(d,d))
            else:
                if left['type'] not in ('circle','arc') or right['type'] not in ('circle','arc'):
                    unsupported('Driving tangency currently supports lines and circles.')
                d=sub(symbolic[a,'center'],symbolic[b,'center'])
                r=radius(a)+(-1 if constraint.get('internal') else 1)*radius(b)
                zero(dot(d,d)-r*r)
    def accept(branch):
        for (ident,key),polynomials in symbolic.items():
            if key=='radius' and evaluate(polynomials[0].terms,branch)<=0: return False
        for ident,item in items.items():
            if item['type']=='line' and all(evaluate(value.terms,branch)==0 for value in direction(ident)): return False
        for relation in relations:
            if relation['type']=='angle':
                squared,sign=angle_data(relation['value'],params)
                product=evaluate(dot(direction(relation['a']),direction(relation['b'])).terms,branch)
                if sign and product*sign<=0: return False
            if relation['type']=='tangent' and items[relation['a']]['type']!='line' and items[relation['b']]['type']!='line':
                delta=sub(symbolic[relation['a'],'center'],symbolic[relation['b'],'center'])
                if all(evaluate(value.terms,branch)==0 for value in delta): return False
        return True
    if all(evaluate(equation,seeds)==0 for equation in equations) and accept(seeds): return 0
    if len(free)>12:
        unsupported('Driving nonlinear sketch solving currently supports at most twelve participating independent rational variables. Add fixed or driving dimensions.')
    branch=solve(equations,seeds,accept)
    for (ident,key),polynomials in symbolic.items():
        resolved=[evaluate(polynomial.terms,branch) for polynomial in polynomials]
        if items[ident]['type'] in ('bezier','nurbs'):
            items[ident][key]=[tuple(resolved[i:i+2]) for i in range(0,len(resolved),2)] if key=='controlPoints' else resolved
        else: items[ident][key]=tuple(resolved) if len(resolved)==2 else resolved[0]
    return len(relations)
