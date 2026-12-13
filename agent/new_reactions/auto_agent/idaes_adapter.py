"""T1 reference-only IDAES subprocess bridge. No IDAES/Pyomo harness imports.

Case units are independent reference snapshots unless an explicit inlet_from
names an earlier outlet. Numeric basis: kmol/t -> mol/s with a synthetic
1 t/s throughput; solved watts / 1e9 returns GJ/t, with no annualization.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tempfile

DEFAULT_PYTHON = r'D:\Tools\idaes-env\Scripts\python.exe'
SUPPORTED = ('Compressor','PressureChanger','Heater','Flash','Mixer','Separator',
             'StoichiometricReactor','EquilibriumReactor','GibbsReactor')


def run(case: dict) -> dict:
    """Run a JSON case in the IDAES env, 300 s deadline; compact error or results."""
    python = os.environ.get('IDAES_PYTHON',DEFAULT_PYTHON)
    env = os.environ.copy()
    env.update(PYTHONUTF8='1', IDAES_DATA=env.get('IDAES_DATA',r'D:\Tools\idaes-env\idaes-data'),
               OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    env['PATH'] = env.get('IDAES_BIN',r'D:\Tools\idaes-env\idaes-bin')+os.pathsep+env.get('PATH','')
    try:
        deadline=time.monotonic()+300
        with tempfile.TemporaryDirectory(prefix='idaes-case-') as tmp:
            path=Path(tmp)/'case.json'; result=Path(tmp)/'result.json'
            path.write_text(json.dumps(case,allow_nan=False),encoding='utf-8')
            p=subprocess.run([python,'-B',str(Path(__file__).with_name('idaes_runner')/'run_case.py'),str(path),str(result)],
                             cwd=tmp,env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=300)
            recovered = False
            # Windows uv venvs can retain an inaccessible/moved base path. Use
            # the available same-version BASE interpreter in an isolated child,
            # exposing only the existing IDAES environment packages.
            if not result.exists() and 'Unable to create process' in (p.stderr+p.stdout):
                env_root=Path(python).resolve().parents[1]
                p=subprocess.run([sys._base_executable,'-I','-S','-B',
                                  str(Path(__file__).with_name('idaes_runner')/'bootstrap_env.py'),
                                  str(env_root),str(path),str(result)],cwd=tmp,env=env,
                                 capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=max(.01,deadline-time.monotonic()))
                recovered=True
            if result.exists():
                out=json.loads(result.read_text(encoding='utf-8'))
                out['environment_launcher']='isolated relocated-venv bootstrap' if recovered else 'IDAES venv python'
                if p.returncode and out.get('ok'): return dict(ok=False,error='runner failed after producing output')
                return out
            return dict(ok=False,error=('IDAES subprocess failed: '+(p.stderr or p.stdout))[-1500:],returncode=p.returncode)
    except subprocess.TimeoutExpired:
        return dict(ok=False,error='IDAES subprocess timeout (300 s)')
    except (OSError,ValueError,TypeError) as exc:
        return dict(ok=False,error=f'{type(exc).__name__}: {exc}')


COMPOSITION_KEEPING = {'compressor', 'heat_exchanger', 'pump', 'furnace'}


def infer_inlets(ref, flowsheet, basis=None):
    """A15: inlet states derived by the program from the submitted flowsheet streams and the model's own unit fields, so
    the IDAES check no longer depends on the agent writing every inlet (ch4_v36_t14: 8 of 12 units skipped for a missing
    feed). Rules, all generic by unit type:
      - boundary feed stream of one species: composition from that species, T and P from basis.feeds; the flow is the
        receiving unit's kmol_per_t when given;
      - reactor: outlet streams carry outlet_kmol_per_t at T_K, P_bar; its inlet stream carries inlet_kmol_per_t at P_bar;
      - compressor, pump, furnace and single-inlet heat exchanger keep the composition; outlet T from T_out_K or
        T_process_out_K, outlet P from P_out_bar, else the inlet P; a two-stream exchanger keeps each side's
        composition and pressure (sides paired by species set), its outlet temperatures stay unknown;
      - separation units: outlet compositions from the model's outlets list (matched by name, else by flowsheet order).
    A stream whose composition, T or P cannot be derived this way stays unknown and the unit is skipped as before.
    Returns {unit name: {"feed": {species: kmol/t}, "T_in_K": .., "P_in_bar": .., "inferred_from": stream name}}."""
    physics = ref.get('physics', {})
    units = {u.get('name'): u for u in physics.get('units', [])}
    reactor = physics.get('reactor', {})
    streams = flowsheet.get('streams', []) if flowsheet else []
    feeds = (basis or {}).get('feeds', {}) or {}
    val = lambda x: x.get('value') if isinstance(x, dict) else x
    state = {}                                    # stream name -> dict(comp, T, P)
    by_to = {}
    for st in streams:
        by_to.setdefault(st.get('to'), []).append(st)

    def outs(name):
        return [st for st in streams if st.get('from') == name]
    for st in streams:                            # boundary feeds
        sp = st.get('species') or []
        if st.get('from') == 'boundary' and len(sp) == 1 and sp[0] in feeds:
            f = feeds[sp[0]] or {}
            u = units.get(st.get('to'), {})
            state[st['name']] = dict(comp={sp[0]: u['kmol_per_t']} if 'kmol_per_t' in u else None,
                                     T=val(f.get('T_K')), P=val(f.get('P_bar')))
    for name, u in units.items():                 # reactor and separation outlets
        if u.get('type') == 'reactor':
            r = dict(reactor, **u)
            for st in outs(name):
                if r.get('outlet_kmol_per_t'):
                    state[st['name']] = dict(comp=r['outlet_kmol_per_t'], T=r.get('T_K'), P=r.get('P_bar'))
            for st in by_to.get(name, []):
                if r.get('inlet_kmol_per_t'):
                    state.setdefault(st['name'], dict(comp=r['inlet_kmol_per_t'], T=None, P=r.get('P_bar')))
        elif u.get('type') == 'separation' and isinstance(u.get('outlets'), list):
            o = outs(name)
            for k, so in enumerate(u['outlets']):
                if not isinstance(so, dict) or 'kmol_per_t' not in so or 'mol_frac' not in so:
                    continue
                st = next((x for x in o if x['name'] == so.get('name')),
                          o[k] if k < len(o) and len(o) == len(u['outlets']) else None)
                if st:
                    pressures = u.get('outlet_pressures') if isinstance(u.get('outlet_pressures'), dict) else {}
                    state[st['name']] = dict(comp={s: y * so['kmol_per_t'] for s, y in so['mol_frac'].items()},
                                             T=so.get('T_K'), P=so.get('P_bar', pressures.get(st['name'])))
    for _ in range(len(streams) + 1):             # propagate through composition-keeping units
        changed = False
        for name, u in units.items():
            ins = by_to.get(name, [])
            if u.get('type') == 'heat_exchanger' and len(ins) == 2 and len(outs(name)) == 2:
                # two-stream exchanger: each side keeps its composition (paired by species set); side T unknown
                for st_in in ins:
                    match = [o for o in outs(name) if set(o.get('species') or []) == set(st_in.get('species') or [])]
                    if st_in['name'] in state and len(match) == 1 and match[0]['name'] not in state:
                        state[match[0]['name']] = dict(comp=state[st_in['name']]['comp'], T=None, P=state[st_in['name']]['P'])
                        changed = True
                continue
            if u.get('type') not in COMPOSITION_KEEPING or len(ins) != 1 or ins[0]['name'] not in state:
                continue
            s_in = state[ins[0]['name']]
            for st in outs(name):
                if st.get('to') == 'boundary' and set(st.get('species') or []) != set(s_in['comp'] or {}):
                    continue                      # a side stream such as exported steam
                new = dict(comp=s_in['comp'], T=u.get('T_out_K', u.get('T_process_out_K')),
                           P=u.get('P_out_bar', s_in['P']))
                old = state.get(st['name'])
                merged = new if old is None else {k: old.get(k) if old.get(k) is not None else new[k] for k in new}
                if merged != old:
                    state[st['name']] = merged
                    changed = True
        if not changed:
            break
    result = {}
    for name, u in units.items():
        ins = by_to.get(name, [])
        if len(ins) != 1 or ins[0]['name'] not in state:
            continue
        s_in = state[ins[0]['name']]
        entry = dict(inferred_from=ins[0]['name'])
        if s_in['comp']:
            entry['feed'] = dict(s_in['comp'])
        if s_in['T'] is not None:
            entry['T_in_K'] = s_in['T']
        if s_in['P'] is not None:
            entry['P_in_bar'] = s_in['P']
        result[name] = entry
    return result


def reference_case(model_module_or_reference_out, flowsheet=None, basis=None):
    """Map explicit physics-unit states; never invent missing composition or state.

    Units may declare idaes_case with one of SUPPORTED types and feed/T/P;
    otherwise map recognized type plus explicit inlet_kmol_per_t or feed
    {kmol_per_t,mol_frac}. Unsupported/incomplete units are reported as skipped.
    """
    obj=model_module_or_reference_out
    ref=obj.reference() if hasattr(obj,'reference') else obj
    units=[]; skipped=[]; originals={}
    inferred=infer_inlets(ref,flowsheet,basis) if flowsheet else {}
    physics=ref.get('physics',{})
    engineering=(ref.get('accounting') or {}).get('engineering') is not None
    reactor_count=sum(u.get('type')=='reactor' for u in physics.get('units',[]))
    for u in physics.get('units',[]):
        if u.get('type')=='reactor' and reactor_count==1:
            u=dict(physics.get('reactor',{}),**u)
            if hasattr(obj,'REACTION') and 'nu_list' not in u:
                u['nu_list']=[obj.REACTION['nu']]+list(obj.REACTION.get('side_reactions') or [])
            if engineering and u.get('reaction_paths'):
                u['nu_list'] = [p['nu'] for p in u['reaction_paths']]
                u['extents_kmol_per_t'] = [p['extent_kmol_per_t'] for p in u['reaction_paths']]
        name=u.get('name','?')
        inf=inferred.get(name,{})
        if inf:
            u=dict(u)
            if 'inlet_kmol_per_t' not in u and 'feed' not in u and 'feed' in inf: u['inlet_kmol_per_t']=inf['feed']
            for k in ('T_in_K','P_in_bar'):
                if k not in u and k in inf: u[k]=inf[k]
        if 'T_out_K' not in u and 'T_process_out_K' in u: u=dict(u,T_out_K=u['T_process_out_K'])
        try:
            if name in originals: raise ValueError('duplicate unit name')
            spec=dict(u.get('idaes_case') or {})
            types=dict(compressor='Compressor',heat_exchanger='Heater',knockout='Flash',
                       reactor='EquilibriumReactor',mixer='Mixer',separator='Separator')
            if engineering and u.get('reaction_paths'):
                types['reactor'] = 'StoichiometricReactor'
            kind=spec.get('type',types.get(u.get('type')))
            if kind not in SUPPORTED: raise ValueError('no IDAES counterpart')
            spec.update(name=name,type=kind)
            if 'feed' not in spec:
                feed=u.get('inlet_kmol_per_t')
                if feed is None:
                    if 'feed' not in u: raise ValueError('missing inlet composition (not given and not derivable from the flowsheet streams)')
                    f=u['feed']; feed={s:y*f['kmol_per_t'] for s,y in f['mol_frac'].items()}
                spec['feed']=feed
            if name in inferred: spec['inferred_from']=inferred[name]['inferred_from']
            for target,candidates in [('T_in_K',('T_in_K','T_K')),('P_in_bar',('P_in_bar','P_bar'))]:
                if target not in spec:
                    value=next((u[k] for k in candidates if k in u),None)
                    if value is None and target=='P_in_bar': value=u.get('feed',{}).get('P_bar')
                    if value is None: raise ValueError('missing '+target)
                    spec[target]=value
            for k in ('T_out_K','P_out_bar','eta_isentropic','nu_list','extents_kmol_per_t','split_fraction','inlets'):
                if k in u and k not in spec: spec[k]=u[k]
            if kind in ('Compressor','PressureChanger') and 'P_out_bar' not in spec: raise ValueError('missing P_out_bar')
            if kind in ('Heater','Flash','EquilibriumReactor','GibbsReactor','StoichiometricReactor') and 'T_out_K' not in spec:
                if 'T_K' in u: spec['T_out_K']=u['T_K']
                else: raise ValueError('missing T_out_K')
            if engineering and u.get('reaction_paths') and 'idaes_case' not in u:
                # The A24 reactor ledger gives isothermal chemical heat. Feed preheat belongs to the unit ledger.
                spec['T_in_K'] = spec['T_out_K'] = u['T_K']
            if kind=='EquilibriumReactor' and 'nu_list' not in spec: raise ValueError('missing explicit reaction stoichiometry')
            units.append(spec); originals[name]=u
        except (KeyError,TypeError,ValueError) as exc: skipped.append(dict(name=name,reason=str(exc)))
    return dict(units=units),originals,skipped


def idaes_check(model_module_or_reference_out, flowsheet=None, basis=None, *, isolate_unit_failures=False):
    """T1 ideal-gas reference check; >5% WARNING, no scoring or model mutation. A15: inlet states the agent did not
    write are derived from the flowsheet streams (infer_inlets); a unit IDAES cannot solve is reported in 'failed' and
    the other units are solved without it (units are independent snapshots), instead of failing the whole check."""
    case,originals,skipped=reference_case(model_module_or_reference_out,flowsheet,basis)
    coverage = {u["name"]: dict(status="NOT_COVERED", reason=u["reason"]) for u in skipped}
    if not case['units']:
        return dict(ok=False, error='No units have complete IDAES states', skipped=skipped, comparisons=[], unit_coverage=coverage)
    failed=[]
    result={}
    if isolate_unit_failures:
        result = run(dict(case, isolate_unit_failures=True))
        for issue in result.get('unit_issues', []):
            name, status, reason = (issue[k] for k in ('name', 'status', 'reason'))
            coverage[name] = dict(status=status, reason=reason)
            (failed if status == 'FAILED' else skipped).append(dict(name=name, reason=reason))
        if not result.get('ok'):
            for spec in case['units']:
                coverage.setdefault(spec['name'], dict(status='NOT_COVERED', reason=result['error']))
            return dict(result, skipped=skipped, failed=failed, comparisons=[], unit_coverage=coverage)
    else:
        for _ in range(len(case['units'])):
            result=run(case)
            if result.get('ok'): break
            err=str(result.get('error',''))
            tail=err.split('Error: ',1)[-1]
            bad=next((u['name'] for u in case['units'] if tail.startswith(u['name']+':')), None)
            if bad is None: return dict(result,skipped=skipped,failed=failed,comparisons=[])
            failed.append(dict(name=bad,reason=err[-300:]))
            coverage[bad] = dict(status="FAILED", reason=err[-300:])
            case=dict(case,units=[u for u in case['units'] if u['name']!=bad])
            if not case['units']:
                return dict(ok=False, error='every mapped unit failed in IDAES', skipped=skipped, failed=failed,
                            comparisons=[], unit_coverage=coverage)
    if not result.get('ok'): return dict(result,skipped=skipped,failed=failed,comparisons=[])
    rows=[]
    specs = {u["name"]: u for u in case["units"]}
    for solved in result['units']:
        name = solved["name"]
        u, spec = originals[name], specs[name]
        inlet = u.get("inlet_kmol_per_t")
        if inlet is None and u.get("feed"):
            stream = u["feed"]
            inlet = {s: y * stream["kmol_per_t"] for s, y in stream["mol_frac"].items()}
        feed = spec["feed"]
        if inlet is not None and any(abs(inlet.get(s, 0) - feed.get(s, 0)) > max(1e-6, .01 * abs(inlet.get(s, 0)))
                                     for s in inlet.keys() | feed.keys()):
            coverage[name] = dict(status="INCOMPARABLE", reason="IDAES and the model use different inlet molar flows")
            continue
        if u.get("reaction_paths") and (spec["type"] != "StoichiometricReactor"
                                        or spec.get("nu_list") != u["nu_list"]
                                        or spec.get("extents_kmol_per_t") != u["extents_kmol_per_t"]
                                        or abs(spec["T_in_K"] - u["T_K"]) > .5 or abs(spec["T_out_K"] - u["T_K"]) > .5):
            coverage[name] = dict(status="INCOMPARABLE", reason="simulation uses different reaction extents or heat basis")
            continue
        first_row = len(rows)
        for field in ('power_GJ_per_t','heat_duty_GJ_per_t'):
            if field not in u or field not in solved: continue
            a,b=u[field],solved[field]; difference=abs(a-b)/max(abs(b),1e-10)
            rows.append(dict(unit=u['name'],field=field,harness=a,idaes=b,relative_difference=difference,
                             status='WARNING' if difference>.05 else 'PASS'))
        if 'cooling_duty_GJ_per_t' in u and 'heat_duty_GJ_per_t' not in u and 'heat_duty_GJ_per_t' in solved:
            # A15: units that record removed heat as a positive cooling duty (knockout drums, coolers)
            a,b=u['cooling_duty_GJ_per_t'],-solved['heat_duty_GJ_per_t']; difference=abs(a-b)/max(abs(b),1e-10)
            rows.append(dict(unit=u['name'],field='cooling_duty_GJ_per_t',harness=a,idaes=b,relative_difference=difference,
                             status='WARNING' if difference>.05 else 'PASS'))
        expected=u.get('outlet_kmol_per_t',{})
        for s,a in expected.items():
            if s not in solved.get('outlet_kmol_per_t',{}): continue
            b=solved['outlet_kmol_per_t'][s]; difference=abs(a-b)/max(abs(b),1e-8)
            rows.append(dict(unit=u['name'],field='outlet.'+s,harness=a,idaes=b,relative_difference=difference,
                             status='WARNING' if difference>.05 else 'PASS'))
        for phase in ('vapor','liquid'):
            key=phase+'_kmol_per_t'
            values=u.get(key,{})
            if not isinstance(values,dict): continue          # A34: a scalar phase total has no species to compare
            for s,a in values.items():
                if s not in solved.get(key,{}): continue
                b=solved[key][s]; difference=abs(a-b)/max(abs(b),1e-8)
                rows.append(dict(unit=u['name'],field=phase+'.'+s,harness=a,idaes=b,relative_difference=difference,
                                 status='WARNING' if difference>.05 else 'PASS'))
        checked = rows[first_row:]
        coverage[name] = dict(status=("WARNING" if any(r["status"] == "WARNING" for r in checked)
                                     else "PASS" if checked else "NOT_COVERED"),
                              fields=[r["field"] for r in checked], model=spec["type"])
        if 'normalised_feed_kmol_per_t' in solved:
            coverage[name]['normalised_feed_kmol_per_t'] = solved['normalised_feed_kmol_per_t']
    return dict(ok=True,comparisons=rows,skipped=skipped,failed=failed,solver_status=result['solver_status'],
                unit_coverage=coverage,
                inferred_inlets={u['name']:u['inferred_from'] for u in case['units'] if 'inferred_from' in u},
                status='WARNING' if not coverage or any(u['status'] != 'PASS' for u in coverage.values()) else 'PASS')
