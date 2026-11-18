"""Offline checks for amendment A15 (no API or LLM call; network downloads replaced by stubs).

1 workflow tools: full node schema with enums; one error lists every problem; a valid plan passes
2 fixed tool list: the agent request carries the same tools in every stage; stage limits are checked on the call
3 web search: separate request, held-out contact withholds the whole result and the run goes on; tokens counted;
  the post-hoc audit does not count a withheld search as a leak
4 downloads in parallel threads; background OCR thread joined by ocr_papers
5 paper library: DOI hit copies the PDF without downloading; new PDFs and parses join it; OCR cache keyed by bytes
6 IDAES inlet states derived from flowsheet streams; one failing unit no longer fails the check (t14 read-only copy)
7 reactor extent check: t14 (CO with only the Sabatier reaction) blocked, passes with the side reaction declared
"""
import json
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))
import audit_holdout  # noqa: E402
import build_mode as bm  # noqa: E402
import idaes_adapter  # noqa: E402
import interfaces as ic  # noqa: E402
import lean_chem  # noqa: E402
import paper_library  # noqa: E402
import runner  # noqa: E402
import workflow  # noqa: E402

T14 = Path(r"D:\agent_runs\ch4_v36_t14")


def expect_error(fn, *needles):
    try:
        fn()
    except ValueError as exc:
        for n in needles:
            assert n in str(exc), (n, str(exc))
        return str(exc)
    raise AssertionError("no error")


def valid_nodes():
    kinds = ['evidence', 'basis', 'flowsheet', 'model_check', 'interface_check', 'independent_validation', 'report']
    return [dict(node_id=k, node_type=k, stage='report', depends_on=[kinds[i - 1]] if i else [], inputs={}, outputs={},
                 validation_policy='checked by the fixed tool', status='planned', skip_reason='') for i, k in enumerate(kinds)]


def test_workflow():
    schema = workflow.node_schema(bm.STAGES)
    assert schema['required'] == list(workflow.FIELDS)
    assert schema['properties']['stage']['enum'] == bm.STAGES
    assert set(schema['properties']['status']['enum']) == workflow.STATUSES
    tool = next(t for t in bm.hybrid_tools(bm.BUILD_TOOLS) if t.get('name') == 'plan_workflow')
    assert tool['parameters']['properties']['nodes']['items'] == schema and 'Example node' in tool['description']
    # the t14 turn-1 call: one error now names every problem (t14 needed 8 calls, one field each)
    bad = [{'node_id': 'literature_search', 'type': 'evidence', 'stage': 'search', 'depends_on': [], 'validation': 'x'}]
    msg = expect_error(lambda: workflow.validate(bad, bm.STAGES), 'missing node_type, inputs, outputs, validation_policy, status, skip_reason',
                       "unknown field(s) ['type', 'validation']", 'exactly one mandatory node required: basis')
    n = int(msg.split(' problem')[0])
    assert n >= 8, msg
    wrong = valid_nodes()
    wrong[0]['status'], wrong[1]['stage'], wrong[2]['inputs'] = 'complete', 'evidence', []
    expect_error(lambda: workflow.validate(wrong, bm.STAGES), "status 'complete' not in", "stage 'evidence' not in",
                 'inputs must be a mapping')
    workflow.validate(valid_nodes(), bm.STAGES)
    with tempfile.TemporaryDirectory() as tmp:
        workflow.plan(tmp, valid_nodes(), bm.STAGES)
        expect_error(lambda: workflow.revise(tmp, [{'op': 'update', 'node_id': 'nope', 'fields': {}}, {'op': 'bogus'}], 'r', bm.STAGES),
                     "node_id 'nope' not in revision 1", 'change[1] needs op')
        workflow.revise(tmp, [{'op': 'update', 'node_id': 'evidence', 'fields': {'status': 'validated'}}], 'done', bm.STAGES)
    print('1 workflow schema and all-problems-at-once errors: PASS')


def test_fixed_tools():
    src = (A / 'runner.py').read_text(encoding='utf-8')
    loop = src[src.index('for turn in range(self.max_turns):'):src.index('def compact_history')]
    assert 'stage_tools(' not in loop and 'request_tools = tools' in loop and 'stage_allowed(' in loop
    assert 'is not available in stage' in loop
    allowed = lean_chem.stage_allowed('model_code', hybrid=True)
    assert 'check_model' in allowed and 'idaes_check' in allowed and 'web_search' not in allowed
    assert 'web_search' in lean_chem.stage_allowed('parameters', hybrid=True)
    assert 'idaes_check' not in lean_chem.stage_allowed('search', hybrid=True)
    # old menu behaviour kept as the allowed set
    menu = bm.hybrid_tools(bm.BUILD_TOOLS)
    for stage in bm.STAGES:
        names = {t.get('name', t.get('type')) for t in lean_chem.stage_tools(menu, stage, hybrid=True)}
        assert names <= lean_chem.stage_allowed(stage, hybrid=True)
    print('2 one tool list for every stage; stage limits enforced on the call: PASS')


class FakeSearch(bm.BuildMixin):
    holdout = {"dois": ["10.1002/cite.202000187"], "url_fragments": ["storeandgo.info"], "keyword_sets": [["store&go", "methanation"]]}

    def __init__(self, ws, action, text):
        self.ws, self.tok, self.events, self._action, self._text = Path(ws), {}, [], action, text

    def log(self, rec):
        self.events.append(rec)

    def respond(self, items, instructions, tools, effort="medium", schema=None):
        assert tools == [{"type": "web_search"}] and schema == bm.SEARCH_SCHEMA and len(items) == 1
        out = [SimpleNamespace(type="web_search_call", action=self._action)]
        return out, self._text, SimpleNamespace(usage=SimpleNamespace(input_tokens=1200, output_tokens=300))


FakeSearch.__module__ = 'runner'   # b_web_search uses holdout_hit from the class's module, as for runner.Run


def test_web_search():
    assert bm.BUILD_TOOLS[0] is bm.WEB_SEARCH_TOOL and not any(t.get('type') == 'web_search' for t in bm.BUILD_TOOLS)
    clean_text = json.dumps({"sources": [{"url": "https://example.org/sng", "title": "SNG plant data",
                                          "excerpt": "Compressor power 0.55 GJ/t (2019)."}]})
    with tempfile.TemporaryDirectory() as tmp:
        h = FakeSearch(tmp, "search('methanation plant compressor power')", clean_text)
        out = json.loads(h.b_web_search("methanation plant compressor power"))
        assert out['sources'][0]['url'] == "https://example.org/sng" and h.tok['search_in'] == 1200 and h.tok['search_calls'] == 1
        leak = FakeSearch(tmp, "open_page('https://www.storeandgo.info/report.pdf')", clean_text)
        out = json.loads(leak.b_web_search("industrial methanation plant data"))
        assert out['sources'] == [] and leak.events[-1]['holdout_withheld'] == 'storeandgo.info'
        leak2 = FakeSearch(tmp, "search('x')", json.dumps({"sources": [{"url": "https://a.org", "title": "STORE&GO methanation",
                                                                        "excerpt": "..."}]}))
        assert json.loads(leak2.b_web_search("x"))['sources'] == []
        try:
            FakeSearch(tmp, "", "").b_web_search("10.1002/cite.202000187 data")
            raise AssertionError("query naming a held-out DOI must not be searched")
        except RuntimeError:
            pass
    assert abs(bm.usd_of(dict(agent_in=1e6, search_in=1e6, search_out=1e6 / 30)) - 11) < 1e-9
    # post-hoc audit: a withheld search is not agent content; an agent query naming the source still is
    with tempfile.TemporaryDirectory() as tmp:
        run = Path(tmp)
        hold = run / 'h.json'
        hold.write_text(json.dumps(FakeSearch.holdout), encoding='utf-8')
        trace = [dict(web_search="industrial methanation plant data", actions=["open_page('https://www.storeandgo.info/x')"],
                      n_sources=3, holdout_withheld="storeandgo.info")]
        (run / 'trace.jsonl').write_text('\n'.join(json.dumps(x) for x in trace) + '\n', encoding='utf-8')
        res = audit_holdout.audit(run, 'ch4', hold, run / 'out')
        assert not res['leak'] and res['searches_withheld'] == 1, res
        trace[0]['web_search'] = 'storeandgo.info report'
        (run / 'trace.jsonl').write_text(json.dumps(trace[0]) + '\n', encoding='utf-8')
        assert audit_holdout.audit(run, 'ch4', hold, run / 'out')['leak']
    print('3 web search screened in a separate request; held-out contact withholds the result, run continues: PASS')


class FakeDownloader:
    t_download_papers = runner.Run.t_download_papers

    def __init__(self, ws):
        self.ws = Path(ws)
        (self.ws / 'pdf').mkdir(parents=True, exist_ok=True)
        self.calls = []

    def _oa_download(self, doi):
        self.calls.append(doi)
        time.sleep(0.6)
        dst = self.ws / 'pdf' / (paper_library.slug(doi) + '.pdf')
        dst.write_bytes(b'%PDF-1.4 ' + doi.encode() * 200)
        return dict(doi=doi, status='ok', file=dst.name, pages=1, route='open access')


def test_downloads_and_library():
    with tempfile.TemporaryDirectory() as tmp:
        lib = Path(tmp) / 'lib'
        old_root = paper_library.ROOT
        paper_library.ROOT = lib
        try:
            d1 = FakeDownloader(Path(tmp) / 'run1')
            dois = [f'10.1000/test.{i}' for i in range(6)]
            t0 = time.time()
            res = json.loads(d1.t_download_papers(dois))
            dt = time.time() - t0
            assert [r['doi'] for r in res] == dois and all(r['status'] == 'ok' for r in res)
            assert dt < 2.0, f'six 0.6 s downloads took {dt:.1f} s: not parallel'
            assert len(list((lib / 'pdf').glob('*.pdf'))) == 6
            d2 = FakeDownloader(Path(tmp) / 'run2')
            res2 = json.loads(d2.t_download_papers(dois[:3] + ['10.1000/new.1']))
            assert d2.calls == ['10.1000/new.1'], d2.calls
            assert [r.get('route') for r in res2[:3]] == ['paper library'] * 3
            assert (d2.ws / 'pdf' / (paper_library.slug(dois[0]) + '.pdf')).read_bytes() == \
                   (d1.ws / 'pdf' / (paper_library.slug(dois[0]) + '.pdf')).read_bytes()
            # OCR cache: keyed by PDF bytes + script + scale; copied under the run's stem
            script = Path(tmp) / 'ocr.py'
            script.write_text('# v1', encoding='utf-8')
            pdf = d1.ws / 'pdf' / (paper_library.slug(dois[0]) + '.pdf')
            ocr = d1.ws / 'ocr'
            (ocr / (pdf.stem + '_figs')).mkdir(parents=True)
            (ocr / (pdf.stem + '_figs') / 'fig1_p2.png').write_bytes(b'png')
            (ocr / (pdf.stem + '_figs.json')).write_text('[{"file": "fig1_p2.png", "page": 2, "caption": "c"}]', encoding='utf-8')
            (ocr / (pdf.stem + '.md')).write_text('=== PAGE 1 ===\ntext', encoding='utf-8')
            assert paper_library.add_ocr(pdf, ocr, script, '4.0', 'run1')
            pdf2 = d2.ws / 'pdf' / pdf.name
            assert paper_library.get_ocr(pdf2, d2.ws / 'ocr', script, '4.0')
            assert (d2.ws / 'ocr' / (pdf.stem + '.md')).read_text(encoding='utf-8').endswith('text')
            assert (d2.ws / 'ocr' / (pdf.stem + '_figs') / 'fig1_p2.png').exists()
            script.write_text('# v2', encoding='utf-8')
            assert not paper_library.get_ocr(pdf2, Path(tmp) / 'ocr3', script, '4.0')   # new OCR script: no reuse
            # seeding from earlier runs: file names are DOI slugs; non-PDF files skipped
            runs = Path(tmp) / 'runs'
            (runs / 'old' / 'pdf').mkdir(parents=True)
            (runs / 'old' / 'pdf' / '10_1000_seed_1.pdf').write_bytes(b'%PDF-1.5 ' + b'x' * 2000)
            (runs / 'old' / 'pdf' / 'broken.pdf').write_bytes(b'<html>')
            out = paper_library.seed(runs, root=lib)
            assert out['pdf_added'] == 1 and paper_library.get_pdf('10.1000/seed.1', Path(tmp) / 's.pdf', root=lib)
        finally:
            paper_library.ROOT = old_root
    src = (A / 'build_mode.py').read_text(encoding='utf-8')
    assert 'self._start_background_ocr()' in src and 'def b_ocr_papers' in src
    print('4/5 parallel downloads, paper library (PDF and OCR cache, seeding), background OCR: PASS')


class FakeOCR(bm.BuildMixin):
    def __init__(self):
        self.n = 0
        self.lock = threading.Lock()

    def t_ocr_papers(self):
        with self.lock:
            self.n += 1
            k = self.n
        time.sleep(0.3)
        return json.dumps(dict(returncode=0, parsed_now=[f'pass{k}'], from_library=[], md_files=[]))


def test_background_ocr():
    h = FakeOCR()
    h._start_background_ocr()
    assert h._ocr_thread.is_alive()
    res = json.loads(h.b_ocr_papers())
    assert res['parsed_now'] == ['pass1', 'pass2'], res      # background pass, then the remainder
    print('4 background OCR joined by ocr_papers: PASS')


def t14_copy(tmp):
    for name in ('model.py', 'unitops.py', 'unitops_equipment.py', 'physics_gate.py', 'prices.json', 'flowsheet.json',
                 'basis.json', 'records.csv', 'sources.csv', 'design_opt.json'):
        if (T14 / name).exists():
            shutil.copyfile(T14 / name, Path(tmp) / name)
    if (T14 / 'modules').exists():
        shutil.copytree(T14 / 'modules', Path(tmp) / 'modules')
    sys.path.insert(0, str(tmp))
    import importlib
    for mod in ('model', 'unitops', 'unitops_equipment', 'physics_gate'):
        sys.modules.pop(mod, None)
    model = importlib.import_module('model')
    return model, json.loads((Path(tmp) / 'flowsheet.json').read_text(encoding='utf-8')), \
        json.loads((Path(tmp) / 'basis.json').read_text(encoding='utf-8'))


def test_t14_replay(run_idaes):
    if not T14.exists():
        print('6/7 t14 replay: SKIPPED (run folder absent)')
        return
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path.cwd()
        import os
        os.chdir(tmp)
        try:
            model, flow, basis = t14_copy(tmp)
            ref = model.reference()
            inf = idaes_adapter.infer_inlets(ref, flow, basis)
            assert inf['CO2 Feed Compressor']['T_in_K'] == 298.15 and inf['CO2 Feed Compressor']['P_in_bar'] == 1.1
            assert set(inf['Water Knockout']['feed']) == {'CO2', 'H2', 'CH4', 'H2O', 'CO'}
            case, _, skipped = idaes_adapter.reference_case(model, flow, basis)
            before, _, skipped0 = idaes_adapter.reference_case(model)
            assert len(case['units']) == 5 and len(before['units']) == 1, (len(case['units']), len(before['units']))
            problems = ic.extent_problems(model.REACTION, ref['physics']['reactor'])
            assert any("['CO']" in p for p in problems), problems
            fixed = dict(model.REACTION, side_reactions=[{'CO2': -1, 'H2': -1, 'CO': 1, 'H2O': 1}])
            assert ic.extent_problems(fixed, ref['physics']['reactor']) == []
            line = f'6/7 t14: mapped IDAES units {len(before["units"])} -> {len(case["units"])}; extent check blocks CO without a declared reaction'
            if run_idaes:
                r = idaes_adapter.idaes_check(model, flow, basis)
                assert r['ok'] and [f['name'] for f in r['failed']] == ['Methanation Reactor Train'] and len(r['comparisons']) >= 3, r
                line += f"; IDAES comparisons 0 -> {len(r['comparisons'])} (reactor failure isolated)"
            print(line + ': PASS')
        finally:
            os.chdir(cwd)


if __name__ == '__main__':
    test_workflow()
    test_fixed_tools()
    test_web_search()
    test_downloads_and_library()
    test_background_ocr()
    test_t14_replay(run_idaes='--no-idaes' not in sys.argv)
    print('A15: all groups passed')
