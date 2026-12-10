"""Sparse, exact elimination for the linear portion of a sketch constraint graph."""
from sketch import Q, ModelError, bounded, number

SUPPORTED={'fixed','horizontal','vertical','coincident','distance_x','distance_y','equal_radius','radius','diameter'}


def solve(items, sources, constraints, params):
    fields={}; values={}; definitions={}; rows={}; redundant=[]
    for src in sources:
        item=items[src['id']]
        if item['type'] in ('bezier','nurbs'):
            for key in ('controlPoints','weights','knots'):
                if key not in src or key not in item: continue
                initial=[x for point in src[key] for x in point] if key=='controlPoints' else src[key]
                current=[x for point in item[key] for x in point] if key=='controlPoints' else item[key]
                indices=[]
                for raw,value in zip(initial,current):
                    idx=len(values); indices.append(idx); values[idx]=value; definitions[idx]=raw
                fields[(src['id'],key)]=tuple(indices)
            continue
        for key,x in item.items():
            if key in ('id','type','construction'): continue
            initial=src[key]
            if isinstance(x,tuple):
                slots=[]
                for component,value in enumerate(x):
                    idx=len(values); slots.append(idx); values[idx]=value; definitions[idx]=initial[component]
                fields[(src['id'],key)]=tuple(slots)
            else:
                idx=len(values); values[idx]=x; definitions[idx]=initial; fields[(src['id'],key)]=(idx,)

    def submit(terms,rhs,cid):
        row={}
        for idx,n in terms: row[idx]=row.get(idx,Q(0))+n
        row={i:n for i,n in row.items() if n}
        # Higher indices pivot first, preserving earlier seed coordinates if the relation leaves a choice.
        while row:
            pivot=max(row); factor=row.pop(pivot)
            if pivot not in rows:
                rows[pivot]=({i:bounded(n/factor) for i,n in row.items()},bounded(rhs/factor)); return True
            prior,target=rows[pivot]; rhs=bounded(rhs-factor*target)
            for i,n in prior.items():
                change=bounded(row.get(i,Q(0))-factor*n)
                if change: row[i]=change
                else: row.pop(i,None)
        if rhs: raise ModelError('CONSTRAINT_CONFLICT',f'Inconsistent exact linear constraint {cid}.',constraintId=cid)
        return False

    def slots(ref,properties):
        eid,_,field=ref.partition('.')
        key=(eid,field or properties)
        if key not in fields: raise ModelError('INVALID_CONSTRAINT',f'Invalid sketch reference {ref}.')
        return fields[key]

    def coord(ref):
        result=slots(ref,'at')
        if items[ref.partition('.')[0]]['type'] in ('bezier','nurbs') or len(result)!=2: raise ModelError('INVALID_CONSTRAINT',f'{ref} is not a point.')
        return result

    for i,raw in definitions.items():
        if isinstance(raw,str): submit([(i,1)],values[i],'parameter binding')
    for c in constraints:
        typ=c['type']; a=c['a']; b=c.get('b'); cid=c['id']; rhs=Q(0); equations=[]
        if typ=='fixed':
            if '.' in a: locked=slots(a,'at')
            else: locked=[i for (eid,_),indices in fields.items() if eid==a for i in indices]
            if not locked: raise ModelError('INVALID_CONSTRAINT',f'Invalid fixed reference {a}.')
            equations=[([(i,1)],values[i]) for i in locked]
        elif typ in ('horizontal','vertical'):
            if items.get(a,{}).get('type')!='line': raise ModelError('INVALID_CONSTRAINT',f'{a} is not a line.')
            k=1 if typ=='horizontal' else 0
            equations=[([(fields[a,'end'][k],1),(fields[a,'start'][k],-1)],rhs)]
        elif typ in ('coincident','distance_x','distance_y'):
            x,y=coord(a),coord(b); axes=(0,1) if typ=='coincident' else (0,) if typ=='distance_x' else (1,)
            if typ!='coincident': rhs=number(c['value'],params)
            equations=[([(y[k],1),(x[k],-1)],rhs) for k in axes]
        elif typ in ('radius','diameter','equal_radius'):
            def radius(e):
                if (e,'radius') not in fields: raise ModelError('INVALID_CONSTRAINT',f'{e} has no radius.')
                return fields[e,'radius'][0]
            lhs=[(radius(a),1)]
            if typ=='equal_radius': lhs.append((radius(b),-1))
            else: rhs=number(c['value'],params)/(2 if typ=='diameter' else 1)
            equations=[(lhs,rhs)]
        elif typ=='angle':
            # Right angles have exact rational dot constraints, handled by the nonlinear checker.
            continue
        else: continue
        changed=False
        for terms,target in equations: changed=submit(terms,target,cid) or changed
        if not changed: redundant.append(cid)
    final={}
    for i in values:
        if i in rows:
            r,target=rows[i]; final[i]=bounded(target-sum(n*final[k] for k,n in r.items()))
        else: final[i]=values[i]
    for (eid,key),indices in fields.items():
        if items[eid]['type'] in ('bezier','nurbs'):
            resolved=[final[i] for i in indices]
            items[eid][key]=[tuple(resolved[i:i+2]) for i in range(0,len(resolved),2)] if key=='controlPoints' else resolved
        else:
            items[eid][key]=tuple(final[i] for i in indices) if len(indices)==2 else final[indices[0]]
    from nonlinear_constraints import drive
    drive(items,constraints,params,fields,rows,final)
    free=len(values)-len(rows)
    return free,redundant
