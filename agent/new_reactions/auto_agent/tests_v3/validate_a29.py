"""Search, download, design-basis and unit-operation regressions for A29."""

import csv
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import basis_gate
import literature_search
import paper_library
import registry
import runner


def make_run(ws, amendment="A29"):
    h = object.__new__(runner.Run)
    h.ws, h.amendment, h.build_version = ws, amendment, "V3.6-hybrid-workflow"
    h.holdout = {}
    h.log = lambda event: None
    ws.mkdir()
    (ws / "pdf").mkdir()
    return h


def metadata(doi, title):
    return dict(DOI=doi, title=[title], issued={"date-parts": [[2023]]}, abstract="<p>Activity was measured.</p>")


class SearchTests(unittest.TestCase):
    def test_catalogue_displaces_low_ranking_items_without_a_local_pdf_first(self):
        works = [dict(doi=f"https://doi.org/10.9999/remote{x}", title=f"CO2 methanation {x}",
                      publication_year=2023) for x in range(5)]
        local = dict(doi="10.9999/local", title="CO₂ methanation on Ni", year=2022,
                     venue="Journal", cites=None, has_pdf=True, abstract="")
        copies = {local["doi"], "10.9999/remote4"}
        with patch.object(literature_search, "_request", return_value=(works, "ok")) as provider, \
             patch.object(paper_library, "catalog", return_value=[local]), \
             patch.object(paper_library, "has_pdf", side_effect=copies.__contains__):
            result, status = literature_search.discover("Ni CO2 methanation", "CO2 methanation", 5, 2000,
                                                       lambda row, doi: True)
        provider.assert_called_once()
        self.assertEqual([r["doi"] for r in result],
                         [local["doi"], "10.9999/remote0", "10.9999/remote1", "10.9999/remote2", "10.9999/remote4"])
        self.assertEqual(status["local_pdfs"], 2)

    def test_search_combines_eligible_local_pdf_with_provider_fallback(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            lib = root / "library"
            (lib / "catalog").mkdir(parents=True)
            (lib / "pdf").mkdir()
            rows = [
                ("10.9999/local", "Ni catalysts for carbon dioxide methanation", 2022, "Journal"),
                ("10.9999/blocked", "CO2 methanation catalyst", 2023, "Journal"),
                ("10.9999/old", "CO2 methanation over nickel", 1988, "Journal"),
                ("10.9999/missing", "CO2 methanation of nickel catalysts", 2023, "Journal"),
            ]
            with (lib / "catalog" / "test.csv").open("w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(("doi", "title", "year", "venue"))
                writer.writerows(rows)
            for doi, *_ in rows[:3]:
                (lib / "pdf" / (paper_library.slug(doi) + ".pdf")).write_bytes(b"%PDF-" + b" " * 2000)
            h = make_run(root / "run")
            h.holdout = dict(dois=["10.9999/blocked"], keyword_sets=[["reserved", "benchmark"]])
            requested = []

            def request(req, timeout):
                endpoint = urlsplit(req.full_url)
                requested.append((endpoint.hostname, timeout))
                if endpoint.hostname == "api.openalex.org":
                    self.assertEqual(parse_qs(endpoint.query)["per_page"], ["5"])
                    raise HTTPError(req.full_url, 429, "quota", {}, None)
                works = [
                    metadata("10.9999/LOCAL", "CO₂ methanation on Ni"),
                    metadata("10.9999/other", "Methanation of CO 2 over cobalt"),
                    metadata("10.9999/bad-title", "A reserved benchmark for CO2 methanation"),
                    metadata("10.9999/unrelated", "CO2 methanational noise"),
                ]
                return io.StringIO(json.dumps({"message": {"items": works}}))

            with patch.object(paper_library, "ROOT", lib), patch.object(literature_search, "urlopen", side_effect=request):
                result = json.loads(h.b_search_papers("Ni CO2 methanation", "CO2 methanation", 5, 2000))
                downloaded = json.loads(h.t_download_papers(["10.9999/local"]))
            self.assertEqual(requested, [("api.openalex.org", 12), ("api.crossref.org", 12)])
            self.assertEqual(result["search_status"], dict(openalex="http_429", crossref="ok", local_pdfs=1))
            self.assertEqual([r["doi"] for r in result["results"]], ["10.9999/local", "10.9999/other"])
            self.assertTrue(result["results"][0]["has_pdf"])
            self.assertEqual(result["total_candidates"], 2)
            self.assertEqual(downloaded[0]["route"], "paper library")
            with (h.ws / "candidates.csv").open(encoding="utf-8", newline="") as f:
                self.assertEqual(list(csv.DictReader(f))[0]["abstract"], " Activity was measured. ")

    def test_partial_response_and_empty_search_keep_one_header(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            h = make_run(root / "run")
            with patch.object(paper_library, "ROOT", root / "library"), \
                 patch.object(literature_search, "urlopen", side_effect=[
                     io.StringIO('{"results":null}'), URLError("offline"),
                     io.StringIO('{"results":[]}'), io.StringIO('{"message":{"items":[]}}')]):
                first = json.loads(h.b_search_papers("CO2 methanation", "", 10, 2000))
                second = json.loads(h.b_search_papers("CO2 methanation", "", 10, 2000))
            self.assertEqual(first["search_status"]["openalex"], "invalid_metadata")
            self.assertEqual(first["search_status"]["crossref"], "unavailable")
            self.assertEqual(second["search_status"]["crossref"], "ok")
            self.assertEqual(len((h.ws / "candidates.csv").read_text(encoding="utf-8").splitlines()), 1)
            self.assertEqual(json.loads(h.b_screen_papers("kinetic measurement"))["screened_now"], 0)

    def test_downloader_reuses_candidate_title_and_resolves_unknown_doi(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            h = make_run(root / "run")
            (h.ws / "candidates.csv").write_text("doi,title\n10.1016/test.1,Title from search\n", encoding="utf-8")
            with patch.object(paper_library, "ROOT", root / "library"), \
                 patch.object(paper_library, "find_local", return_value=False) as local, \
                 patch.object(paper_library, "want"), \
                 patch.object(h, "_title", return_value="Title from DOI lookup") as lookup:
                results = json.loads(h.t_download_papers(["10.1016/test.1", "10.1016/test.2"]))
            lookup.assert_called_once_with("10.1016/test.2")
            self.assertEqual([call.args[1] for call in local.call_args_list], ["Title from search", "Title from DOI lookup"])
            self.assertEqual([r["status"] for r in results], ["user_download", "user_download"])


class ModelTests(unittest.TestCase):
    def test_basis_reports_each_missing_evidence_field(self):
        ev = dict(type="assumption", low=0, high=10000)
        ok = lambda value: dict(value=value, evidence=ev)
        basis = dict(battery_limit="reactor and separation", capacity_t_per_y=ok(800),
                     operating_hours_per_y=ok(8000), utilities={},
                     feeds={"CO2": dict(T_K=ok(293), P_bar=ok(2), purity_mol_frac=ok(.95))},
                     product={"CH4": dict(P_bar=ok(15), purity_mol_frac=ok(.99))})
        basis["feeds"]["CO2"]["T_K"]["evidence"] = dict(type="published", source="room temperature", location="Table 2")
        basis["product"]["CH4"]["P_bar"]["evidence"] = dict(type="measured", source="10.9999/example", location=None)
        with TemporaryDirectory() as work:
            path = Path(work) / "basis.json"
            path.write_text(json.dumps(basis), encoding="utf-8")
            findings = basis_gate.check_basis(path)
            self.assertEqual(len(findings), 2)
            self.assertIn("basis.feeds.CO2.T_K.evidence", findings[0])
            self.assertIn("source (URL or DOI)", findings[0])
            self.assertIn("basis.product.CH4.P_bar.evidence", findings[1])
            self.assertIn("location (page, table, figure or section)", findings[1])
            basis["feeds"]["CO2"]["T_K"]["evidence"] = ev
            basis["product"]["CH4"]["P_bar"]["evidence"] = ev
            path.write_text(json.dumps(basis), encoding="utf-8")
            self.assertEqual(basis_gate.check_basis(path), [])

    def test_reactor_heat_partition_and_operating_limits(self):
        compute = registry.resolve("unitops.reaction_heat_allocation")
        spec = registry.describe_module("unitops.reaction_heat_allocation")
        expected = compute(-11.104053328190746, .584658943654986, .95)
        self.assertEqual(set(expected), set(spec["outputs"]))
        self.assertAlmostEqual(expected["cooling_duty_GJ_per_t"], .5259697192267883, places=12)
        self.assertAlmostEqual(sum(expected[k] for k in ("reaction_preheat_GJ_per_t", "steam_heat_GJ_per_t",
                                                        "cooling_duty_GJ_per_t")), 11.104053328190746, places=12)
        self.assertEqual(compute(-5., 1., 0.)["cooling_duty_GJ_per_t"], 4.)
        self.assertEqual(compute(-5., 1., 1.)["cooling_duty_GJ_per_t"], 0.)
        self.assertEqual(compute(-5., 6., .5)["unmet_preheat_GJ_per_t"], 1.)
        self.assertEqual(compute(5., 1., .5)["reactor_heating_duty_GJ_per_t"], 5.)
        with self.assertRaises(ValueError):
            compute(-5., 1., 1.01)


if __name__ == "__main__":
    unittest.main()
