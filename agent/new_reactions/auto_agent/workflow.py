"""Append-only progressive DAG revisions over the existing build stages."""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path

MANDATORY = {'evidence', 'basis', 'flowsheet', 'model_check', 'interface_check', 'independent_validation', 'report'}
STATUSES = {'planned', 'ready', 'running', 'validated', 'blocked', 'failed', 'skipped'}


def latest(ws):
    paths = list((Path(ws)/'workflow').glob('rev_*.json'))
    if not paths:
        return None
    path = max(paths, key=lambda p: int(p.stem.split('_')[1]))
    return json.loads(path.read_text(encoding='utf-8'))


FIELDS = ('node_id', 'node_type', 'stage', 'depends_on', 'inputs', 'outputs', 'validation_policy', 'status', 'skip_reason')


def node_schema(stages):
    """JSON schema of one workflow node for the tool definition (A15): every required field, its type and the allowed
    values are stated up front. ch4_v36_t14 spent 51 of 221 turns on plan/revise_workflow and finish retries because the
    tool only said 'typed fields' and validation reported one missing field per call."""
    return {'type': 'object', 'additionalProperties': True, 'required': list(FIELDS), 'properties': {
        'node_id': {'type': 'string', 'description': 'unique id'},
        'node_type': {'type': 'string', 'description': 'one each of the mandatory types ' + ', '.join(sorted(MANDATORY))
                      + '; any other name marks an optional computational node, which needs module_id + module_version '
                        '(from list_modules) or experimental (a modules/<name>.py name)'},
        'stage': {'type': 'string', 'enum': list(stages)},
        'depends_on': {'type': 'array', 'items': {'type': 'string'}, 'description': 'node_ids; must form a DAG'},
        'inputs': {'type': 'object', 'description': 'mapping name -> file or value, e.g. {"records": "records.csv"}; {} if none'},
        'outputs': {'type': 'object', 'description': 'mapping name -> file, e.g. {"model": "model.py"}; {} if none'},
        'validation_policy': {'type': 'string', 'description': 'nonempty: how the node is validated'},
        'status': {'type': 'string', 'enum': sorted(STATUSES),
                   'description': 'ready/running/validated need every dependency validated'},
        'skip_reason': {'type': 'string', 'description': '"" unless status is skipped; then >= 30 characters; mandatory nodes cannot be skipped'},
        'module_id': {'type': 'string'}, 'module_version': {'type': 'string'}, 'experimental': {'type': 'string'}}}


def validate(nodes, stages):
    """Raise one ValueError that lists every problem found (A15), with the allowed values, not only the first one."""
    from registry import MODULES
    if not isinstance(nodes, list) or not nodes:
        raise ValueError('nodes must be a nonempty list of node objects with fields ' + ', '.join(FIELDS))
    errors, by_id = [], {}
    for i, n in enumerate(nodes):
        if not isinstance(n, dict):
            errors.append(f'node[{i}] must be an object')
            continue
        label = f"node[{i}] {n.get('node_id', '?')}"
        missing = [f for f in FIELDS if f not in n]
        if missing:
            errors.append(f'{label}: missing ' + ', '.join(missing))
        unknown_alias = sorted({'id', 'type', 'validation', 'artifact'} & set(n))
        if unknown_alias:
            errors.append(f'{label}: unknown field(s) {unknown_alias}; use node_id, node_type, validation_policy, outputs')
        key = n.get('node_id')
        if not isinstance(key, str) or not key or key in by_id:
            errors.append(f'{label}: node_id must be a unique nonempty string')
        else:
            by_id[key] = n
        if 'stage' in n and n['stage'] not in stages:
            errors.append(f"{label}: stage {n['stage']!r} not in {list(stages)}")
        if 'status' in n and n['status'] not in STATUSES:
            errors.append(f"{label}: status {n['status']!r} not in {sorted(STATUSES)}")
        if 'validation_policy' in n and not n['validation_policy']:
            errors.append(f'{label}: validation_policy must be nonempty')
        if 'depends_on' in n and not isinstance(n['depends_on'], list):
            errors.append(f'{label}: depends_on must be a list of node_ids')
        for f in ('inputs', 'outputs'):
            if f in n and not isinstance(n[f], dict):
                errors.append(f'{label}: {f} must be a mapping name -> file/value ({{}} if none)')
        kind = n.get('node_type')
        if n.get('module_id'):
            if n['module_id'] not in MODULES or n.get('module_version') != MODULES[n['module_id']]['version']:
                errors.append(f'{label}: unknown module_id/module_version (see list_modules)')
        elif n.get('experimental'):
            from registry import experimental_path
            try:
                experimental_path(Path('.'), n['experimental'])
            except (ValueError, OSError) as exc:
                errors.append(f'{label}: {exc}')
        elif kind is not None and kind not in MANDATORY:
            errors.append(f'{label}: optional node_type {kind!r} needs module_id + module_version or experimental; '
                          f'mandatory types are {sorted(MANDATORY)}')
        if n.get('status') == 'skipped':
            if kind in MANDATORY:
                errors.append(f'{label}: mandatory node cannot be skipped')
            if len(str(n.get('skip_reason', '')).strip()) < 30:
                errors.append(f'{label}: skip_reason must have >=30 characters')
    for kind in sorted(MANDATORY):
        count = sum(isinstance(n, dict) and n.get('node_type') == kind for n in nodes)
        if count != 1:
            errors.append(f'exactly one mandatory node required: {kind} (found {count})')
    for n in by_id.values():
        for dep in n.get('depends_on') if isinstance(n.get('depends_on'), list) else []:
            if dep not in by_id:
                errors.append(f"node {n['node_id']}: dependency missing: {dep}")
            elif n.get('status') in ('ready', 'running', 'validated') and by_id[dep].get('status') != 'validated':
                errors.append(f"node {n['node_id']} is {n['status']} but dependency {dep} is {by_id[dep].get('status')}, not validated")
    visiting, done = set(), set()
    def visit(key):
        if key in visiting:
            raise ValueError('workflow must be a DAG (cycle through ' + key + ')')
        if key in done or key not in by_id:
            return
        visiting.add(key)
        deps = by_id[key].get('depends_on')
        for dep in deps if isinstance(deps, list) else []:
            visit(dep)
        visiting.remove(key)
        done.add(key)
    try:
        for key in by_id:
            visit(key)
    except ValueError as exc:
        errors.append(str(exc))
    if errors:
        raise ValueError(f'{len(errors)} problem(s): ' + '; '.join(errors))


def _write(ws, nodes, reason, changes, stages):
    validate(nodes, stages)
    ws = Path(ws)
    root = ws/'workflow'
    root.mkdir(exist_ok=True)
    old = latest(ws)
    number = old['revision']+1 if old else 1
    doc = dict(revision=number, parent_revision=old['revision'] if old else None, reason=reason, nodes=nodes)
    data = json.dumps(doc, ensure_ascii=False, indent=1)+'\n'
    path = root/f'rev_{number}.json'
    with path.open('x', encoding='utf-8') as f:
        f.write(data)
    (ws/'workflow.json').write_text(data, encoding='utf-8')   # A27.4: the current revision where agents look for it
    with (ws/'workflow_events.jsonl').open('a', encoding='utf-8') as f:
        for change in changes:
            f.write(json.dumps(dict(revision=number, reason=reason, change=change,
                                    revision_sha256=hashlib.sha256(data.encode()).hexdigest()), ensure_ascii=False)+'\n')
    return dict(revision=number, nodes=len(nodes), statuses={k:sum(n['status']==k for n in nodes) for k in STATUSES if any(n['status']==k for n in nodes)}, artifact=f'workflow/rev_{number}.json')


def plan(ws, nodes, stages):
    if latest(ws):
        doc = latest(ws)
        statuses = {n['node_id']: n['status'] for n in doc['nodes']}
        raise ValueError(f"workflow already exists (revision {doc['revision']}, workflow.json): {statuses}; "
                         "use revise_workflow")
    return _write(ws, nodes, 'initial plan', [dict(op='add', node=n) for n in nodes], stages)


def revise(ws, changes, reason, stages):
    if not isinstance(reason, str) or not reason.strip() or not changes:
        raise ValueError('nonempty changes and reason required')
    old = latest(ws)
    if not old:
        raise ValueError('plan_workflow first')
    nodes = {n['node_id']: copy.deepcopy(n) for n in old['nodes']}
    shape = []
    for i, change in enumerate(changes):
        if not isinstance(change, dict) or change.get('op') not in ('add', 'update', 'remove') or not change.get('node_id'):
            shape.append(f'change[{i}] needs op add|update|remove and node_id')
        elif change['op'] == 'add' and not isinstance(change.get('node'), dict):
            shape.append(f'change[{i}] add needs node (a full node object)')
        elif change['op'] == 'update' and not isinstance(change.get('fields'), dict):
            shape.append(f'change[{i}] update needs fields (mapping of node fields to new values)')
        elif change['op'] in ('update', 'remove') and change['node_id'] not in nodes:
            shape.append(f"change[{i}] node_id {change['node_id']!r} not in revision {old['revision']}; existing: {sorted(nodes)}")
    if shape:
        raise ValueError(f'{len(shape)} problem(s): ' + '; '.join(shape))
    for change in changes:
        op, key = change['op'], change['node_id']
        if op == 'add':
            if key in nodes or change['node']['node_id'] != key:
                raise ValueError('add needs a new matching node_id')
            nodes[key] = change['node']
        elif op == 'update':
            patch = change['fields']
            if 'node_id' in patch or 'node_type' in patch:
                raise ValueError('node identity/type immutable; add a replacement and skip optional old node')
            nodes[key].update(patch)
        elif op == 'remove':
            if nodes[key]['node_type'] in MANDATORY:
                raise ValueError('mandatory node cannot be removed')
            # Preserve the node and its reason in the current revision as well as history.
            nodes[key].update(status='skipped', skip_reason=change.get('skip_reason', ''))
        else:
            raise ValueError('unknown revision operation')
    return _write(ws, list(nodes.values()), reason, changes, stages)


def finish_errors(ws, stages):
    try:
        doc = latest(ws)
        if not doc:
            return ['plan_workflow required']
        validate(doc['nodes'], stages)
        return ['mandatory workflow node not validated: '+n['node_type'] for n in doc['nodes']
                if n['node_type'] in MANDATORY and n['status'] != 'validated']
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return ['invalid workflow: '+str(exc)]
