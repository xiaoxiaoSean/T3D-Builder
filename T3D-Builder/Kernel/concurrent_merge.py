"""Static, exact optimistic merging of canonical same-base native documents.

No expressions or models are evaluated here. Lists are atomic fields. Existing
current feature order is retained; desired additions use surviving desired-order
successor anchors. The caller must build and commit the returned copy atomically.
"""
import ast
from copy import deepcopy

from sketch import ModelError


_MISSING = object()
_APPEARANCE_FIELDS = {'name', 'color', 'densityKgPerM3'}


def _equal(first, second):
    """Structural equality, including scalar types and field presence."""
    if first is _MISSING or second is _MISSING:
        return first is second
    if type(first) is not type(second):
        return False
    if isinstance(first, dict):
        return first.keys() == second.keys() and all(_equal(first[k], second[k]) for k in first)
    if isinstance(first, (list, tuple)):
        return len(first) == len(second) and all(_equal(a, b) for a, b in zip(first, second))
    return first == second


def _conflict(message, ids=(), parameters=()):
    raise ModelError(
        'WRITE_CONFLICT', message, conflictingIds=sorted(set(ids)),
        parameterNames=sorted(set(parameters)),
        suggestion='Reload the current document and reapply the edits against that revision.')


def _field(base, current, desired, ids=(), parameters=()):
    if _equal(current, desired) or _equal(base, desired):
        return current
    if _equal(base, current):
        return desired
    if (base is _MISSING or isinstance(base, dict)) and isinstance(current, dict) and isinstance(desired, dict):
        base = {} if base is _MISSING else base
        result = {}
        # Retain current key order, then append keys introduced by desired.
        for key in dict.fromkeys([*current, *desired, *base]):
            value = _field(base.get(key, _MISSING), current.get(key, _MISSING),
                           desired.get(key, _MISSING), ids, parameters)
            if value is not _MISSING:
                result[key] = value
        return result
    _conflict('Concurrent edits overlap on an incompatible field.', ids, parameters)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _strings(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _strings(child)


def _names(value):
    """Find expression reads without treating built-in call names as reads."""
    names = set()
    for text in _strings(value):
        try:
            expression = ast.parse(text, mode='eval')
        except (SyntaxError, ValueError, RecursionError):
            continue
        function_nodes = {id(node.func) for node in ast.walk(expression) if isinstance(node, ast.Call)}
        names.update(node.id for node in ast.walk(expression)
                     if isinstance(node, ast.Name) and id(node) not in function_nodes)
    return names


def _closure(roots, graph):
    visited = set()
    pending = list(roots)
    while pending:
        item = pending.pop()
        if item in visited:
            continue
        visited.add(item)
        pending.extend(graph.get(item, set()) - visited)
    return visited


def _geometry(feature):
    if feature is _MISSING:
        return _MISSING
    # Unknown optional fields are conservative geometric dependencies.
    return {**{key: value for key, value in feature.items()
               if key not in _APPEARANCE_FIELDS | {'id', 'suppressed'}},
            'suppressed': feature.get('suppressed', False)}


def _covered(base, branch, other):
    """Whether every branch write is already present in the other branch."""
    if _equal(base, branch) or _equal(branch, other):
        return True
    if all(isinstance(value, dict) for value in (base, branch, other)):
        return all(_covered(base.get(key, _MISSING), branch.get(key, _MISSING),
                            other.get(key, _MISSING)) for key in base.keys() | branch.keys())
    return False


def _changed(base, branch):
    return {key for key in base.keys() | branch.keys()
            if not _equal(base.get(key, _MISSING), branch.get(key, _MISSING))}


def _graphs(documents, feature_ids, parameter_names):
    ancestors = {ident: set() for ident in feature_ids}
    descendants = {ident: set() for ident in feature_ids}
    parameter_graph = {name: set() for name in parameter_names}
    geometry_reads = {ident: set() for ident in feature_ids}
    appearance_reads = {ident: set() for ident in feature_ids}
    consumed = {ident: set() for ident in feature_ids}
    for document in documents:
        for name, definition in document['parameters'].items():
            parameter_graph[name].update(_names(definition) & parameter_names)
        for feature in document['features']:
            ident = feature['id']
            spec = feature['spec']
            refs = set(_strings(spec)) & feature_ids
            # These native operations remove their source bodies from the active
            # set. Sibling operations can therefore conflict through a shared read.
            if not feature.get('suppressed', False):
                if feature['type'] == 'boolean':
                    consumed[ident].update({spec.get('targetId'), spec.get('toolId')} & feature_ids)
                elif (feature['type'] in ('fillet', 'chamfer', 'linear_pattern', 'split_body', 'shell_body')
                      or (feature['type'] == 'mirror' and spec.get('replaceSource', False))):
                    consumed[ident].update({spec.get('bodyId')} & feature_ids)
            ancestors[ident].update(refs)
            for ref in refs:
                descendants[ref].add(ident)
            geometry_reads[ident].update(_names(feature['spec']) & parameter_names)
            # Optional fields other than known appearance metadata are treated as
            # geometric writes below. Density expressions still read parameters.
            appearance_reads[ident].update(_names(feature.get('densityKgPerM3')) & parameter_names)
    return ancestors, descendants, parameter_graph, geometry_reads, appearance_reads, consumed


def _geometry_changes(base, branch, changed):
    return {ident for ident in changed
            if not _equal(_geometry(base.get(ident, _MISSING)),
                          _geometry(branch.get(ident, _MISSING)))}


def _dependency_conflicts(base, current, desired, maps, merged_features):
    b, c, d = maps
    feature_ids = b.keys() | c.keys() | d.keys()
    parameter_names = base['parameters'].keys() | current['parameters'].keys() | desired['parameters'].keys()
    ancestors, descendants, parameter_graph, geometry_reads, _appearance_reads, consumed = _graphs(
        (base, current, desired), feature_ids, parameter_names)
    own = _changed(b, d) & _changed(c, merged_features)
    external = _changed(b, c)
    own_geometry = {ident for ident in _geometry_changes(b, d, own)
                    if not _covered(_geometry(b.get(ident, _MISSING)),
                                    _geometry(d.get(ident, _MISSING)),
                                    _geometry(c.get(ident, _MISSING)))}
    external_geometry = _geometry_changes(b, c, external)
    # Matching concurrent writes have already achieved the intended value.
    residual_external = {ident for ident in external_geometry
                         if not _covered(_geometry(b.get(ident, _MISSING)),
                                         _geometry(c.get(ident, _MISSING)),
                                         _geometry(d.get(ident, _MISSING)))}
    conflicting_ids = set()
    for ident in own_geometry:
        neighborhood = _closure({ident}, ancestors) | _closure({ident}, descendants)
        overlap = neighborhood & residual_external
        own_reads = _closure({ident}, ancestors)
        for other in residual_external:
            if (consumed[other] & own_reads
                    or consumed[ident] & _closure({other}, ancestors)):
                overlap.add(other)
        if overlap:
            conflicting_ids.update({ident, *overlap})

    bp, cp, dp = (doc['parameters'] for doc in (base, current, desired))
    own_parameters = {name for name in _changed(bp, dp)
                      if not _equal(cp.get(name, _MISSING), dp.get(name, _MISSING))}
    external_parameters = _changed(bp, cp)
    unequal_parameters = {name for name in own_parameters | external_parameters
                          if not _equal(cp.get(name, _MISSING), dp.get(name, _MISSING))}
    parameter_conflicts = set()
    # Check both directions so merging cannot silently reinterpret either writer's
    # geometry or newly authored parameter expressions. Appearance-only writes
    # (name, color, density) do not read parameters: renaming a feature while a
    # concurrent commit changes a parameter is safe because the merged feature
    # keeps the current geometry. Density expressions are checked for missing
    # definitions separately; a concurrent parameter value change flows into the
    # retained appearance expression exactly as it did in the current branch.
    for changed_features, geometric, changed_parameters, other_parameters in (
        (own, own_geometry, own_parameters, external_parameters & unequal_parameters),
        (external, external_geometry, external_parameters, own_parameters & unequal_parameters),
    ):
        for ident in geometric:
            reads = set()
            neighborhood = _closure({ident}, ancestors) | _closure({ident}, descendants)
            for related in neighborhood:
                reads.update(geometry_reads[related])
            overlap = _closure(reads, parameter_graph) & other_parameters
            if overlap:
                conflicting_ids.add(ident)
                parameter_conflicts.update(overlap)
        for name in changed_parameters:
            overlap = _closure({name}, parameter_graph) & other_parameters
            if overlap:
                parameter_conflicts.update({name, *overlap})
    if conflicting_ids or parameter_conflicts:
        _conflict('Concurrent edits change dependent geometry or parameter reads.',
                  conflicting_ids, parameter_conflicts)
    return feature_ids, parameter_names


def _feature_order(base, current, desired, merged):
    base_ids = [f['id'] for f in base['features']]
    current_ids = [f['id'] for f in current['features'] if f['id'] in merged]
    desired_ids = [f['id'] for f in desired['features'] if f['id'] in merged]
    common = set(base_ids) & set(desired_ids)
    base_order = [ident for ident in base_ids if ident in common]
    desired_order = [ident for ident in desired_ids if ident in common]
    if base_order != desired_order:
        current_order = [ident for ident in current_ids if ident in common]
        if current_order != desired_order:
            _conflict('Desired feature reordering cannot preserve current feature order.', common)
    existing = set(current_ids)
    buckets = {}
    successor = None
    for ident in reversed(desired_ids):
        if ident in existing:
            successor = ident
        else:
            buckets.setdefault(successor, []).append(ident)
    order = []
    for ident in [*current_ids, None]:
        order.extend(reversed(buckets.get(ident, ())))
        if ident is not None:
            order.append(ident)
    additions = set(desired_ids) - existing
    if [ident for ident in order if ident in additions] != [ident for ident in desired_ids if ident in additions]:
        _conflict('Current order conflicts with desired addition order.', additions)
    return order


def _validate_dependencies(document, known_ids, known_parameters):
    positions = {feature['id']: index for index, feature in enumerate(document['features'])}
    for index, feature in enumerate(document['features']):
        refs = set(_strings(feature['spec'])) & known_ids
        invalid = {ref for ref in refs if ref not in positions or positions[ref] >= index}
        if invalid:
            _conflict('Merged feature dependencies are missing or follow their consumers.', {feature['id'], *invalid})
    parameters = document['parameters']
    graph = {name: _names(value) for name, value in parameters.items()}
    for name, refs in graph.items():
        missing = refs - parameters.keys()
        if missing:
            _conflict('Merged parameter definitions read missing parameters.', parameters={name, *missing})
    active, done = set(), set()

    def visit(name):
        if name in active:
            _conflict('Merged parameter definitions contain a dependency cycle.', parameters=active | {name})
        if name in done:
            return
        active.add(name)
        for ref in graph[name]:
            visit(ref)
        active.remove(name)
        done.add(name)

    for name in graph:
        visit(name)
    for feature in document['features']:
        reads = _names(feature['spec']) | _names(feature.get('densityKgPerM3'))
        missing = (reads & known_parameters) - parameters.keys()
        if missing:
            _conflict('Merged features read removed parameter definitions.', {feature['id']}, missing)


def merge(base, current, desired):
    """Return a detached merged native document or raise WRITE_CONFLICT.

    Inputs must be canonical native documents from the same base revision.
    Numeric expression strings are compared verbatim and never evaluated.
    This function does not perform geometric validation or commit any state.
    """
    maps = [{feature['id']: feature for feature in doc['features']}
            for doc in (base, current, desired)]
    b, c, d = maps
    merged_features = {}
    for ident in dict.fromkeys([*c, *d, *b]):
        if ident not in b and ident in c and ident in d and not _equal(c[ident], d[ident]):
            _conflict('Concurrent additions use the same feature ID for different features.', {ident})
        feature = _field(b.get(ident, _MISSING), c.get(ident, _MISSING),
                         d.get(ident, _MISSING), ids={ident})
        if feature is not _MISSING:
            merged_features[ident] = feature
    merged_parameters = {}
    for name in dict.fromkeys([*current['parameters'], *desired['parameters'], *base['parameters']]):
        value = _field(base['parameters'].get(name, _MISSING),
                       current['parameters'].get(name, _MISSING),
                       desired['parameters'].get(name, _MISSING), parameters={name})
        if value is not _MISSING:
            merged_parameters[name] = value
    order = _feature_order(base, current, desired, merged_features)
    merged = deepcopy(current)
    for key in dict.fromkeys([*current, *desired, *base]):
        if key in ('features', 'parameters'):
            continue
        value = _field(base.get(key, _MISSING), current.get(key, _MISSING), desired.get(key, _MISSING))
        if value is _MISSING:
            merged.pop(key, None)
        else:
            merged[key] = deepcopy(value)
    merged['features'] = [deepcopy(merged_features[ident]) for ident in order]
    merged['parameters'] = deepcopy(merged_parameters)
    if _equal(merged, current):
        return merged
    known_ids, known_parameters = _dependency_conflicts(base, current, desired, maps, merged_features)
    if len(merged['features']) > 300 or len(merged['parameters']) > 100:
        _conflict('Combined writes exceed native feature or parameter count limits.',
                  merged_features.keys() - b.keys(), merged_parameters.keys() - base['parameters'].keys())
    _validate_dependencies(merged, known_ids, known_parameters)
    return merged
