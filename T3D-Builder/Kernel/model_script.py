"""Bounded declarative composition for one atomic modeling transaction.

Statements expand to ordinary edits. Conditions inspect exact named parameters,
so they do not trigger intermediate geometric rebuilding. All edits are validated
by the normal final transaction. No Python source, file I/O or tool execution is
accepted. Numeric loop bindings use the existing exact number representation.
"""
import ast
import re
from copy import deepcopy
from sketch import ModelError, number, parameters, json_exact

ALLOWED_EDITS={'add','edit_feature','edit_sketch','delete_feature','suppress_feature',
               'reorder_feature','rollback_feature','set_parameters','set_color','set_material'}


def expand(statements,definitions):
    edits=[]; values=deepcopy(definitions); visited=0

    def substitute(value,bindings):
        if isinstance(value,dict):
            if set(value)=={'$var'}:
                name=value['$var']
                if not isinstance(name,str) or name not in bindings:
                    raise ModelError('INVALID_SCRIPT','Unknown loop variable.',variable=name)
                return deepcopy(bindings[name])
            return {key:substitute(child,bindings) for key,child in value.items()}
        if isinstance(value,list): return [substitute(child,bindings) for child in value]
        if isinstance(value,str):
            def replace(match):
                name=match.group(1)
                if name not in bindings or isinstance(bindings[name],(dict,list)):
                    raise ModelError('INVALID_SCRIPT','String substitution needs a scalar loop variable.',variable=name)
                scalar=bindings[name]
                if scalar is None or type(scalar) is bool:
                    raise ModelError('INVALID_SCRIPT','String loop values must be strings or exact numbers.',variable=name)
                return str(scalar)
            return re.sub(r'\$\{([A-Za-z_][A-Za-z_0-9]*)\}',replace,value)
        return value

    def condition(expression):
        if type(expression) is bool: return expression
        if not isinstance(expression,str) or len(expression)>400:
            raise ModelError('INVALID_SCRIPT','condition must be a boolean or exact comparison expression.')
        resolved=parameters(values)
        def evaluate(node):
            if isinstance(node,ast.BoolOp) and isinstance(node.op,(ast.And,ast.Or)):
                decisions=(evaluate(child) for child in node.values)
                return all(decisions) if isinstance(node.op,ast.And) else any(decisions)
            if isinstance(node,ast.UnaryOp) and isinstance(node.op,ast.Not): return not evaluate(node.operand)
            if isinstance(node,ast.Constant) and type(node.value) is bool: return node.value
            if isinstance(node,ast.Compare):
                left=number(ast.unparse(node.left),resolved)
                for operator,right_node in zip(node.ops,node.comparators):
                    right=number(ast.unparse(right_node),resolved)
                    if isinstance(operator,ast.Eq): decision=left==right
                    elif isinstance(operator,ast.NotEq): decision=left!=right
                    elif isinstance(operator,ast.Lt): decision=left<right
                    elif isinstance(operator,ast.LtE): decision=left<=right
                    elif isinstance(operator,ast.Gt): decision=left>right
                    elif isinstance(operator,ast.GtE): decision=left>=right
                    else: raise ModelError('INVALID_SCRIPT','Use numeric comparison operators.')
                    if not decision: return False
                    left=right
                return True
            raise ModelError('INVALID_SCRIPT','condition needs comparisons, and/or/not or a boolean.')
        try: return evaluate(ast.parse(expression,mode='eval').body)
        except (SyntaxError,ValueError,RecursionError) as error:
            raise ModelError('INVALID_SCRIPT','Invalid condition expression.') from error

    def visit(block,bindings,depth):
        nonlocal visited
        if depth>8: raise ModelError('MODEL_LIMIT','Script nesting exceeds eight levels.')
        if not isinstance(block,list): raise ModelError('INVALID_SCRIPT','Each script block must be an array.')
        for raw in block:
            visited+=1
            if visited>10000: raise ModelError('MODEL_LIMIT','Script expansion exceeds 10000 visited statements.')
            if not isinstance(raw,dict): raise ModelError('INVALID_SCRIPT','Each statement must be an object.')
            if 'if' in raw:
                expression=substitute(raw['if'],bindings)
                visit(raw.get('then',[]) if condition(expression) else raw.get('else',[]),bindings,depth+1)
            elif 'repeat' in raw:
                count=number(substitute(raw['repeat'],bindings),parameters(values))
                if count.denominator!=1 or not 0<=count<=64:
                    raise ModelError('INVALID_SCRIPT','repeat must be an integer from zero to 64.')
                name=raw.get('index','index')
                if not isinstance(name,str) or not name.isascii() or not name.isidentifier():
                    raise ModelError('INVALID_SCRIPT','index must be an ASCII identifier.')
                for index in range(int(count)): visit(raw.get('do',[]),{**bindings,name:index},depth+1)
            elif 'forEach' in raw:
                specification=raw['forEach']
                if not isinstance(specification,dict): raise ModelError('INVALID_SCRIPT','forEach needs {variable,values}.')
                name=specification.get('variable'); items=substitute(specification.get('values'),bindings)
                if not isinstance(name,str) or not name.isascii() or not name.isidentifier():
                    raise ModelError('INVALID_SCRIPT','forEach.variable must be an ASCII identifier.')
                if not isinstance(items,list) or len(items)>64:
                    raise ModelError('INVALID_SCRIPT','forEach.values needs an array of at most 64 entries.')
                for item in items: visit(raw.get('do',[]),{**bindings,name:item},depth+1)
            else:
                entry=substitute(raw,bindings); operation=entry.get('operation'); args=entry.get('args')
                if operation not in ALLOWED_EDITS or not isinstance(args,dict):
                    raise ModelError('INVALID_SCRIPT','Edit statements need an allowed operation and args.')
                edits.append({'operation':operation,'args':args})
                if len(edits)>300: raise ModelError('MODEL_LIMIT','Script expands beyond 300 edits.')
                if operation=='set_parameters':
                    changes=args.get('values')
                    if not isinstance(changes,dict): raise ModelError('INVALID_SCRIPT','set_parameters requires values.')
                    for key,value in changes.items():
                        if value is None: values.pop(key,None)
                        else: values[key]=value
    visit(statements,{},0)
    return json_exact(edits)
