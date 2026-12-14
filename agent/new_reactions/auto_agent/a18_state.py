"""Amendment A18 (user 2026-11-24): fewer tokens in the feedback stage. Generic: no reaction, catalyst or plant names.

1 run_state.json: a deterministic state file in the workspace (run_id, stage, model_check, model_version, key_parameters,
  key_results, completed_tasks, unresolved_issues, last_iteration_changes, next_action), updated after every check_model,
  replace_function, check_atomic, stage change and every change of model.py.
2 From the feedback stage on, every stage change resets the conversation to run_state.json, a summary of model.py and the
  current check result (build_mode.stage_handoff).
3 Feedback stop: once model_check passes on the current inputs (and atomic_check, for runs with an atomic model), the run
  ends when (a) three feedback iterations in a row made no substantive model change, (b) the remaining feedback is only
  wording in report.md, or (c) the feedback stage has spent more than FEEDBACK_USD_LIMIT. The deterministic tools that
  need no model call (run_analysis, run_sensitivity, run_three_optima) are then run by the harness, report.md gets the
  lines the finish check requires from the tool outputs, and the reason is written into ledger.json (stop_reason).
"""
import ast
import csv
import hashlib
import json
from datetime import datetime
from pathlib import Path

FEEDBACK_USD_LIMIT = 15.0
FEEDBACK_USD_LIMIT_A22 = 7.5   # A22: list price with cached input (cost_model.py) counts about half of the flat gpt-5.5 basis
UNCHANGED_ITERATIONS = 3
ITERATION_TOOLS = ("check_model", "assess_assumptions", "request_critique", "check_atomic")
UPDATE_TOOLS = ("check_model", "replace_function", "check_atomic", "set_stage", "assess_assumptions", "request_critique",
                "resolve_debt", "resolve_debts", "respond_critique", "respond_critiques", "run_analysis", "run_sensitivity",
                "run_three_optima")
FEEDBACK_STAGE = "feedback"
# finish-check messages that concern only the wording of report.md, and those the harness itself clears at the stop
WORDING = ("report must list", "missing report.md")
TAIL = ("missing analysis.json", "missing sensitivity.json", "rerun run_sensitivity")

PROMPT = """

A18 (state file and feedback stop): the harness keeps run_state.json in the workspace (stage, model check, model version,
key parameters and results, completed tasks, unresolved issues, last changes, next action) and updates it after every
check and every change of model.py. From the feedback stage on, each set_stage replaces the conversation with
run_state.json, a summary of model.py and the current check result: keep decisions and reasons in files, decisions and
set_stage notes. Once check_model passes on the current inputs (and check_atomic, when an atomic model is required), the
run ends by itself when three feedback iterations in a row (check_model, assess_assumptions, request_critique,
check_atomic) bring no substantive model change, when the only remaining feedback is wording in report.md, or when the
feedback stage has spent more than 15 USD. The harness then runs run_analysis, run_sensitivity (and run_three_optima)
itself. So make each feedback iteration change the model where the feedback requires it, and write report.md early."""


# ------------------------------------------------------------------ helpers
def _json(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _strip_docstrings(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(getattr(first, "value", None), ast.Constant) \
                    and isinstance(first.value.value, str):
                node.body = node.body[1:] or [ast.Pass()]
    return tree


def definitions(path):
    """{top-level name: hash of its code without docstrings, comments or layout}; {} if the file is missing or does not parse."""
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return {}
    out = {}
    for node in _strip_docstrings(tree).body:
        names = ([node.name] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else
                 [t.id for t in getattr(node, "targets", []) if isinstance(t, ast.Name)]
                 + ([node.target.id] if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) else []))
        for n in names:
            out[n] = hashlib.sha256(ast.dump(node, include_attributes=False).encode()).hexdigest()[:12]
    return out


def model_fingerprint(ws):
    """Substantive model version: model.py without docstrings, comments and layout, plus atomic.py the same way."""
    h = hashlib.sha256()
    for name in ("model.py", "atomic.py"):
        d = definitions(Path(ws) / name)
        h.update(name.encode() + json.dumps(d, sort_keys=True).encode())
    return h.hexdigest()[:16]


def _params(ws):
    """PARAMS of model.py when it is a literal (first 25 entries), else the first 25 rows of sources.csv."""
    try:
        tree = ast.parse((Path(ws) / "model.py").read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PARAMS" for t in node.targets):
                val = ast.literal_eval(node.value)
                if isinstance(val, dict):
                    return dict(list(val.items())[:25]) | ({"...": f"{len(val) - 25} more in model.py PARAMS"} if len(val) > 25 else {})
    except (OSError, SyntaxError, ValueError):
        pass
    rows = {}
    try:
        with open(Path(ws) / "sources.csv", encoding="utf-8") as fh:
            for i, r in enumerate(csv.DictReader(fh)):
                if i >= 25:
                    rows["..."] = "more in sources.csv"
                    break
                rows[r.get("parameter", f"row{i}")] = f"{r.get('value')} {r.get('unit') or ''}".strip()
    except OSError:
        pass
    return rows


def model_summary(ws):
    """Summary of model.py: size, version, each top-level definition with its signature and first docstring line."""
    p = Path(ws) / "model.py"
    if not p.exists():
        return "model.py: not written yet"
    text = p.read_text(encoding="utf-8", errors="replace")
    lines = [f"model.py: {len(text.splitlines())} lines, version {model_fingerprint(ws)}"]
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return lines[0] + f"; does not parse: line {e.lineno}: {e.msg}"
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = (ast.get_docstring(node) or "").strip().splitlines()[:1]
            lines.append(f"- def {node.name}({', '.join(a.arg for a in node.args.args)}) lines {node.lineno}-{node.end_lineno}"
                         + (f": {doc[0][:120]}" if doc else ""))
        elif isinstance(node, ast.ClassDef):
            meths = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            lines.append(f"- class {node.name} lines {node.lineno}-{node.end_lineno}: methods {', '.join(meths[:12])}")
        elif isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if names:
                kind = type(node.value).__name__
                n = len(node.value.keys) if isinstance(node.value, ast.Dict) else None
                lines.append(f"- {', '.join(names)} = {kind}" + (f" with {n} keys" if n is not None else "")
                             + f" (line {node.lineno})")
    return "\n".join(lines)


def check_result(ws):
    """Current check results, short: passed, failing checks with their first two messages, reference plant."""
    out = {}
    mc = _json(Path(ws) / "model_check.json")
    if mc is not None:
        fails = mc.get("failures") or {}
        out["model_check"] = dict(passed=mc.get("passed"),
                                  failing={k: [str(x)[:200] for x in (v if isinstance(v, list) else [v])][:2] for k, v in fails.items()},
                                  error=str(mc.get("error", ""))[:300] or None, reference=mc.get("reference"))
    ac = _json(Path(ws) / "atomic_check.json")
    if ac is not None:
        fa = ac.get("failures") or ac.get("errors") or {}
        out["atomic_check"] = dict(passed=ac.get("passed"),
                                   failing=(list(fa)[:6] if isinstance(fa, (dict, list)) else str(fa)[:300]))
    return out


# ------------------------------------------------------------------ state
def _passed_current(h, name):
    d = _json(h.ws / name)
    if not d or not d.get("passed"):
        return False
    fp = d.get("input_fingerprint")
    return fp is None or fp == h._fingerprint()


def checks_passed(h):
    """model_check passed on the current inputs and, for a run with an atomic model, atomic_check passed."""
    ok = _passed_current(h, "model_check.json")
    if ok and getattr(h, "atomic", False) and not getattr(h, "atomic_report_only", False):
        ok = bool((_json(h.ws / "atomic_check.json") or {}).get("passed"))
    return ok


def _finish_errors(h):
    try:
        return list(h.build_finish_errors())
    except Exception as e:  # noqa: BLE001
        return [f"tool outputs unreadable ({type(e).__name__})"]


def completed_tasks(h):
    ws, done = h.ws, []
    if getattr(h, "flowsheet_ok_time", None):
        done.append("flowsheet accepted")
    if _passed_current(h, "model_check.json"):
        done.append("check_model passed on current inputs")
    if (_json(ws / "atomic_check.json") or {}).get("passed"):
        done.append("check_atomic passed")
    debt = _json(ws / "evidence_debt.json")
    if debt:
        items = debt.get("items", [])
        done.append(f"assess_assumptions: {len(items)} items, {sum(x.get('status') == 'open' for x in items)} open")
    crit = _json(ws / "critique.json")
    if crit and crit.get("rounds"):
        majors = [i for r in crit["rounds"] for i in r.get("issues", []) if i.get("severity") == "major"]
        done.append(f"critique: {len(crit['rounds'])} round(s), {sum('response' in i for i in majors)}/{len(majors)} major issues answered")
    for name, label in (("analysis.json", "run_analysis"), ("sensitivity.json", "run_sensitivity"),
                        ("three_optima.json", "run_three_optima"), ("report.md", "report.md written")):
        if (ws / name).exists():
            done.append(label)
    stages = [r["stage"] for r in getattr(h, "stage_rows", [])] + [getattr(h, "stage", "")]
    done.append("stages so far: " + " > ".join(dict.fromkeys(s for s in stages if s)))
    return done


def unresolved(h):
    out, cr = [], check_result(h.ws)
    for k, v in ((cr.get("model_check") or {}).get("failing") or {}).items():
        out.append(f"check_model {k}: {v[0] if v else ''}"[:240])
    if (cr.get("model_check") or {}).get("error"):
        out.append("check_model error: " + cr["model_check"]["error"][:200])
    if cr.get("atomic_check") and not cr["atomic_check"].get("passed"):
        out.append(f"check_atomic failing: {cr['atomic_check'].get('failing')}"[:240])
    crit = _json(h.ws / "critique.json") or {}
    for r in crit.get("rounds", []):
        for i in r.get("issues", []):
            if i.get("severity") in (("major", "minor") if crit.get("amendment") == "A20" else ("major",)) and "response" not in i:
                out.append(f"critique {i.get('id')} unanswered: {i.get('issue', '')}"[:240])
    seen = " ".join(out)
    for e in _finish_errors(h):
        if e not in seen:
            out.append("finish check: " + e[:200])
    return out[:15]


def next_action(h, issues):
    if not getattr(h, "flowsheet_ok_time", None):
        return "write flowsheet.json and basis.json, then submit_flowsheet"
    if not (h.ws / "model.py").exists():
        return "write model.py"
    if not _passed_current(h, "model_check.json"):
        return "fix model.py for the failing checks above, then check_model"
    if (getattr(h, "atomic", False) and not getattr(h, "atomic_report_only", False)
            and not (_json(h.ws / "atomic_check.json") or {}).get("passed")):
        return "fix atomic.py, then check_atomic"
    text = " ".join(issues)
    if "missing evidence_debt.json" in text or "rerun assess_assumptions" in text:
        return "assess_assumptions"
    if "open debt" in text:
        return "resolve the open evidence debt (resolve_debt), then check_model and assess_assumptions"
    if "request_critique required" in text or "missing critique.json" in text:
        return "request_critique"
    if "unanswered" in text:
        return "respond_critique to each unanswered major issue"
    if not (h.ws / "analysis.json").exists():
        return "run_analysis, then run_sensitivity"
    if not (h.ws / "report.md").exists():
        return "write report.md, then finish"
    return "finish (fix whatever the finish check lists)"


def update(h, event=""):
    """Write run_state.json from the workspace; deterministic, no model call."""
    ws = h.ws
    prev = _json(ws / "run_state.json") or {}
    defs = definitions(ws / "model.py")
    old_defs = prev.get("_definitions", {})
    changed = sorted(n for n in set(defs) | set(old_defs) if defs.get(n) != old_defs.get(n))
    cr = check_result(ws)
    ref = (cr.get("model_check") or {}).get("reference") or {}
    prev_ref = (prev.get("key_results") or {}).get("reference_cost_usd_per_t")
    changes = []
    if changed and old_defs:
        changes.append("model.py definitions changed: " + ", ".join(changed[:15]))
    elif changed:
        changes.append("model.py written: " + ", ".join(changed[:15]))
    if prev_ref is not None and ref.get("cost") is not None and prev_ref != ref.get("cost"):
        changes.append(f"reference cost {prev_ref} -> {ref.get('cost')}")
    was = (prev.get("model_check") or {}).get("passed")
    now = (cr.get("model_check") or {}).get("passed")
    if was is not None and was != now:
        changes.append(f"check_model passed {was} -> {now}")
    an = _json(ws / "analysis.json") or {}
    issues = unresolved(h)
    state = dict(
        run_id=ws.name, stage=getattr(h, "stage", None), updated=datetime.now().isoformat(timespec="seconds"), event=event,
        model_check=dict(passed=(cr.get("model_check") or {}).get("passed"),
                         passed_on_current_inputs=_passed_current(h, "model_check.json"),
                         failing=sorted(((cr.get("model_check") or {}).get("failing") or {})),
                         atomic_check_passed=(cr.get("atomic_check") or {}).get("passed")),
        model_version=dict(fingerprint=model_fingerprint(ws), n_versions=len(set(prev.get("_versions", [])) | {model_fingerprint(ws)}),
                           lines=len((ws / "model.py").read_text(encoding="utf-8", errors="replace").splitlines())
                           if (ws / "model.py").exists() else 0),
        key_parameters=_params(ws),
        key_results=dict(reference_name=ref.get("name"), reference_cost_usd_per_t=ref.get("cost"), reference_parts=ref.get("parts"),
                         reference_operating=ref.get("operating"),
                         **({"records_costed": an.get("n_usable"), "cheapest": an.get("cheapest"),
                             "below_reference": an.get("below_reference")} if an else {})),
        impact_map=__import__("a22_impact").summary(ws) or None,
        completed_tasks=completed_tasks(h), unresolved_issues=issues,
        last_iteration_changes=changes or ["no substantive change since the last update"],
        next_action=next_action(h, issues),
        _definitions=defs, _versions=sorted(set(prev.get("_versions", [])) | {model_fingerprint(ws)}))
    (ws / "run_state.json").write_text(json.dumps(state, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return state


def public_state(ws):
    """run_state.json without the internal bookkeeping fields (shown to the agent)."""
    s = _json(Path(ws) / "run_state.json") or {}
    return {k: v for k, v in s.items() if not k.startswith("_")}


def handoff(h, stage):
    """Context after a reset from the feedback stage on: run_state.json, model.py summary, current check result."""
    update(h, f"set_stage {stage}")
    nl = chr(10)
    return ("Context reset at the start of stage " + stage + " (A18): the conversation so far is replaced by the run state "
            "below; the full record is in the workspace files." + nl + "run_state.json:" + nl
            + json.dumps(public_state(h.ws), ensure_ascii=False, default=str) + nl + nl + "Summary of model.py:" + nl
            + model_summary(h.ws) + nl + nl + "Current check result:" + nl
            + json.dumps(check_result(h.ws), ensure_ascii=False, default=str)
            + nl + "Read a file (read_file) before editing it.")


# ------------------------------------------------------------------ hooks called by the runner
def after_tool(h, name):
    """Update run_state.json after a state-changing tool or a change of model.py; count feedback iterations."""
    ws = h.ws
    mp = ws / "model.py"
    sha = hashlib.sha256(mp.read_bytes()).hexdigest() if mp.exists() else None
    model_changed = sha != getattr(h, "_a18_model_sha", None)
    h._a18_model_sha = sha
    if name in UPDATE_TOOLS or model_changed:
        update(h, name)
    if getattr(h, "feedback_entered", False) and name in ITERATION_TOOLS and checks_passed(h):
        fp = model_fingerprint(ws) + "|" + str(((_json(ws / "model_check.json") or {}).get("reference") or {}).get("cost"))
        last = getattr(h, "_a18_last_fp", None)
        h._a18_unchanged = (getattr(h, "_a18_unchanged", 0) + 1) if fp == last else 0
        h._a18_last_fp = fp
        h.log({"a18_iteration": name, "unchanged_in_a_row": h._a18_unchanged})


def feedback_usd(h, usd_of):
    """Spend in the feedback stage over all its visits (closed rows of the stage ledger plus the open one)."""
    spent = sum(r.get("usd_gpt55", 0) for r in getattr(h, "stage_rows", []) if r.get("stage") == FEEDBACK_STAGE)
    if getattr(h, "stage", None) == FEEDBACK_STAGE:
        spent += usd_of({k: h.tok[k] - h.stage_tok0.get(k, 0) for k in h.tok})
    return spent


def stop_reason(h, usd_of):
    """Reason to end the run, or None. Only after the feedback stage was entered and the checks pass."""
    if not getattr(h, "feedback_entered", False) or not checks_passed(h):
        return None
    from build_mode import a19_on           # A19: answering the review changes no model line; count only once it is answered
    review_open = a19_on(h) and bool(__import__("a19").open_review(h.ws))
    if getattr(h, "_a18_unchanged", 0) >= UNCHANGED_ITERATIONS and not review_open:
        return f"feedback converged: {UNCHANGED_ITERATIONS} feedback iterations in a row without a substantive model change"
    errs = _finish_errors(h)
    rest = [e for e in errs if not e.startswith(TAIL)]
    if errs and all(e.startswith(WORDING) for e in rest) and (h.ws / "evidence_debt.json").exists() \
            and (h.ws / "critique.json").exists():
        return ("feedback reduced to wording: only report.md wording items remain (" + "; ".join(rest[:3])[:240] + ")" if rest
                else "feedback complete: only the deterministic analysis tools remain")
    spent = feedback_usd(h, usd_of)
    import a22
    limit = FEEDBACK_USD_LIMIT_A22 if a22.a22_on(h) else FEEDBACK_USD_LIMIT
    if spent > limit:
        return f"feedback stage spend {spent:.2f} USD above the {limit:g} USD limit"
    return None


def close(h):
    """Deterministic end after a feedback stop: tools that need no model call, then the report lines the finish check
    requires, taken from the tool outputs. Returns a log of what ran."""
    ws, log = h.ws, []
    steps = [("run_analysis", h.b_run_analysis)]
    steps.append(("run_sensitivity", h.b_run_sensitivity))
    if getattr(h, "atomic", False) and hasattr(h, "b_run_three_optima"):
        steps.append(("run_three_optima", h.b_run_three_optima))
    for name, fn in steps:
        try:
            out = fn()
            log.append(f"{name}: ok" if not str(out).startswith("refused") else f"{name}: {str(out)[:160]}")
        except Exception as e:  # noqa: BLE001
            log.append(f"{name}: {type(e).__name__}: {str(e)[:160]}")
    report = ws / "report.md"
    text = report.read_text(encoding="utf-8") if report.exists() else ""
    add = []
    if not text:
        add += ["# Report", "", "The agent had not written report.md when the run ended at the A18 feedback stop; this "
                "file lists the tool outputs only.", "", "Stop: " + str(getattr(h, "stop_reason", "")), ""]
        an = _json(ws / "analysis.json") or {}
        if an:
            add += ["## Analysis (run_analysis)", "", "```json", json.dumps(an, indent=1, default=str)[:6000], "```", ""]
    missing_unc, missing_warn = [], []
    for e in _finish_errors(h):
        if e.startswith("report must list uncertainty: "):
            missing_unc.append(e.split(": ", 1)[1])
        elif e.startswith("report must list WARNING: "):
            missing_warn.append(e.split(": ", 1)[1])
    if missing_unc:
        debt = {x["item"]: x for x in (_json(ws / "evidence_debt.json") or {}).get("items", [])}
        add += ["## Uncertainties kept (from evidence_debt.json)", ""]
        add += [f"- {i}: {debt.get(i, {}).get('note', '')}" for i in missing_unc] + [""]
    if missing_warn:
        add += ["## Check warnings (from check_model)", ""] + [f"- WARNING: {w}" for w in missing_warn] + [""]
    if add:
        report.write_text(text + ("\n\n" if text else "") + "\n".join(add) + "\n", encoding="utf-8")
        log.append("report.md: added " + ", ".join(x for x, c in (("tool-output report", not text), ("uncertainties", missing_unc),
                                                                   ("warnings", missing_warn)) if c))
    update(h, "feedback stop")
    return log
