"""Bounded exact rational polynomial systems for driving sketch constraints."""
from math import gcd,isqrt,lcm
from itertools import combinations
from sketch import Q,ModelError,unsupported

MAX_TERMS=1024
MAX_REDUCTIONS=20000


def clean(poly):
    result={power:value for power,value in poly.items() if value}
    if len(result)>MAX_TERMS or any(sum(power)>12 for power in result):
        raise ModelError('CONSTRAINT_LIMIT','Exact constraint polynomial exceeds its degree or term budget.')
    return result


class Polynomial:
    def __init__(self,terms,count): self.terms=clean(terms); self.count=count
    @classmethod
    def constant(cls,value,count): return cls({(0,)*count:Q(value)},count)
    @classmethod
    def variable(cls,index,count):
        power=[0]*count; power[index]=1
        return cls({tuple(power):Q(1)},count)
    def cast(self,other): return other if isinstance(other,Polynomial) else self.constant(other,self.count)
    def __add__(self,other):
        other=self.cast(other); terms=dict(self.terms)
        for power,value in other.terms.items(): terms[power]=terms.get(power,Q(0))+value
        return Polynomial(terms,self.count)
    __radd__=__add__
    def __neg__(self): return Polynomial({power:-value for power,value in self.terms.items()},self.count)
    def __sub__(self,other): return self+-self.cast(other)
    def __rsub__(self,other): return self.cast(other)+-self
    def __mul__(self,other):
        other=self.cast(other); terms={}
        for a,x in self.terms.items():
            for b,y in other.terms.items():
                power=tuple(i+j for i,j in zip(a,b)); terms[power]=terms.get(power,Q(0))+x*y
        return Polynomial(terms,self.count)
    __rmul__=__mul__
    def __truediv__(self,other): return self*(Q(1)/Q(other))
    def __pow__(self,power):
        if power!=2: raise ValueError('Only quadratic constraint powers are supported.')
        return self*self


def evaluate(poly,values):
    return sum(value*prod(values[i]**exponent for i,exponent in enumerate(power)) for power,value in poly.items())


def prod(values):
    result=Q(1)
    for value in values: result*=value
    return result


def _shift(poly,power,scale): return {tuple(a+b for a,b in zip(term,power)):value*scale for term,value in poly.items()}


def groebner(equations):
    basis=[]; steps=0
    def reduce(poly):
        nonlocal steps
        work=dict(poly); remainder={}
        while work:
            steps+=1
            if steps>MAX_REDUCTIONS: raise ModelError('CONSTRAINT_LIMIT','Exact polynomial reduction budget exceeded.')
            power=max(work); value=work[power]
            for divisor in basis:
                leading=max(divisor)
                if all(a>=b for a,b in zip(power,leading)):
                    shift=tuple(a-b for a,b in zip(power,leading))
                    for term,coefficient in _shift(divisor,shift,value/divisor[leading]).items():
                        work[term]=work.get(term,Q(0))-coefficient
                    work=clean(work)
                    break
            else: remainder[power]=work.pop(power)
        if not remainder: return {}
        leading=remainder[max(remainder)]
        return {power:value/leading for power,value in remainder.items()}
    for equation in equations:
        remainder=reduce(equation)
        if remainder: basis.append(remainder)
    pairs=list(combinations(range(len(basis)),2)); visited=0
    while pairs:
        i,j=pairs.pop(); visited+=1
        if visited>2048 or len(basis)>64: raise ModelError('CONSTRAINT_LIMIT','Exact Groebner basis budget exceeded.')
        a,b=max(basis[i]),max(basis[j])
        if all(min(x,y)==0 for x,y in zip(a,b)): continue
        common=tuple(max(x,y) for x,y in zip(a,b))
        first=_shift(basis[i],tuple(x-y for x,y in zip(common,a)),Q(1)/basis[i][a])
        second=_shift(basis[j],tuple(x-y for x,y in zip(common,b)),Q(1)/basis[j][b])
        for power,value in second.items(): first[power]=first.get(power,Q(0))-value
        remainder=reduce(clean(first))
        if remainder:
            index=len(basis); pairs.extend((old,index) for old in range(index)); basis.append(remainder)
    return basis


def _trim(poly):
    while len(poly)>1 and not poly[-1]: poly.pop()
    return poly


def _divide_root(poly,root):
    result=[Q(0)]*(len(poly)-1); result[-1]=poly[-1]
    for i in range(len(result)-2,-1,-1): result[i]=poly[i+1]+root*result[i+1]
    return _trim(result)


def rational_roots(coefficients):
    poly=_trim(list(coefficients)); roots=[]
    while len(poly)>1 and not poly[0]: roots.append(Q(0)); poly=poly[1:]
    if len(poly)==1: return roots
    if len(poly)==2: return roots+[-poly[0]/poly[1]]
    if len(poly)==3:
        c,b,a=poly; squared=b*b-4*a*c
        if squared<0: return roots
        n,d=isqrt(squared.numerator),isqrt(squared.denominator)
        if n*n!=squared.numerator or d*d!=squared.denominator: return roots
        radical=Q(n,d)
        return sorted(set(roots+[(-b-radical)/(2*a),(-b+radical)/(2*a)]))
    denominator=lcm(*(value.denominator for value in poly))
    integers=[int(value*denominator) for value in poly]
    divisor=gcd(*integers); integers=[value//abs(divisor) for value in integers]
    if abs(integers[0])>1000000 or abs(integers[-1])>1000000:
        unsupported('Higher-degree rational-root isolation exceeds the current exact constraint branch solver.')
    def divisors(value):
        result=set()
        for i in range(1,isqrt(abs(value))+1):
            if value%i==0: result.update((i,abs(value)//i))
        return result
    candidates={Q(sign*a,b) for a in divisors(integers[0]) for b in divisors(integers[-1]) for sign in (-1,1)}
    if len(candidates)>4096: raise ModelError('CONSTRAINT_LIMIT','Rational root candidate budget exceeded.')
    for candidate in sorted(candidates):
        if sum(value*candidate**i for i,value in enumerate(poly))==0:
            roots.append(candidate)
            while len(poly)>1 and sum(value*candidate**i for i,value in enumerate(poly))==0: poly=_divide_root(poly,candidate)
    return sorted(set(roots))


def solve(equations,seeds,accept):
    """Return a valid rational branch. Positive-dimensional free values use seeds."""
    if all(evaluate(equation,seeds)==0 for equation in equations) and accept(seeds): return list(seeds)
    basis=groebner(equations); count=len(seeds); branches=0
    if any(len(poly)==1 and next(iter(poly))==(0,)*count for poly in basis):
        raise ModelError('CONSTRAINT_CONFLICT','The exact polynomial constraints are inconsistent.')
    def search(known):
        nonlocal branches
        branches+=1
        if branches>512: raise ModelError('CONSTRAINT_LIMIT','Exact rational branch budget exceeded.')
        if len(known)==count:
            values=[known[i] for i in range(count)]
            return values if all(evaluate(equation,values)==0 for equation in equations) and accept(values) else None
        reduced=[]
        for polynomial in basis:
            current={}
            for power,value in polynomial.items():
                new=list(power)
                for index,assigned in known.items(): value*=assigned**new[index]; new[index]=0
                key=tuple(new); current[key]=current.get(key,Q(0))+value
            current=clean(current)
            if current:
                active={i for power in current for i,value in enumerate(power) if value}
                if not active: return None
                reduced.append((current,active))
        univariate=[(poly,next(iter(active))) for poly,active in reduced if len(active)==1]
        if univariate:
            polynomial,index=max(univariate,key=lambda item:item[1])
            degree=max(power[index] for power in polynomial)
            coefficients=[Q(0)]*(degree+1)
            for power,value in polynomial.items(): coefficients[power[index]]+=value
            candidates=rational_roots(coefficients)
        else:
            index=max(i for i in range(count) if i not in known)
            candidates=[seeds[index],Q(0),Q(1),Q(-1)]
        for value in sorted(set(candidates),key=lambda value:(abs(value-seeds[index]),value)):
            result=search({**known,index:value})
            if result is not None: return result
        return None
    result=search({})
    if result is None:
        unsupported('No admissible rational branch was found. Algebraic coordinates or broader free-parameter branch selection may be required.')
    return result
