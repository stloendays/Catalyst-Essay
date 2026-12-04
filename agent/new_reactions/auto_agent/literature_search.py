"""Bounded metadata search with a small allowance for verified library PDFs."""

from datetime import date
from http.client import HTTPException
import json
import os
import re
import unicodedata
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import paper_library


_STOP = set("a an and as at by for from in of on or the to using with".split())


def _terms(text):
    text = unicodedata.normalize("NFKC", text or "").casefold()
    text = re.sub(r"[^a-z0-9]+", " ", text).replace("carbon dioxide", "co2")
    text = re.sub(r"\b(co|nh|ch|h)\s+([234])\b", r"\1\2", text)
    return {"catalyst" if word == "catalysts" else word
            for word in text.split() if word not in _STOP}


def _doi(value):
    return re.sub(r"^https?://(?:dx\.)?doi\.org/|^doi:\s*", "", (value or "").strip().lower())


def openalex_rows(works, *, primary_venue):
    out = []
    for w in works:
        ab = w.get("abstract_inverted_index") or {}
        abstract = " ".join(x for _, x in sorted((p, k) for k, ps in ab.items() for p in ps))[:350]
        loc = w.get("best_oa_location") or {}
        venue = ((w.get("primary_location") or {}).get("source") or {}) if primary_venue else {}
        out.append(dict(doi=(w.get("doi") or "").replace("https://doi.org/", ""), year=w.get("publication_year"),
                        title=w.get("title"), venue=venue.get("display_name") or (loc.get("source") or {}).get("display_name"),
                        cites=w.get("cited_by_count"), has_pdf=bool(loc.get("pdf_url")), abstract=abstract))
    return out


def crossref_rows(works):
    return [dict(doi=w["DOI"].lower(), year=(w.get("issued", {}).get("date-parts") or [[None]])[0][0],
                 title=(w.get("title") or [""])[0], venue=(w.get("container-title") or [""])[0],
                 cites=w.get("is-referenced-by-count"), has_pdf=None,
                 abstract=re.sub(r"<[^>]+>", " ", w.get("abstract") or "")[:350]) for w in works if w.get("DOI")]


def _request(url, field):
    try:
        with urlopen(Request(url, headers={"User-Agent": "catalysis-research-agent"}), timeout=12) as stream:
            payload = json.load(stream)
        for key in field:
            payload = payload[key]
        return (payload, "ok") if isinstance(payload, list) else ([], "invalid_metadata")
    except HTTPError as exc:
        return [], f"http_{exc.code}"
    except (OSError, HTTPException):
        return [], "unavailable"
    except (ValueError, KeyError, TypeError):
        return [], "invalid_metadata"


def discover(query, title_terms, n, from_year, allowed):
    """Return deduplicated candidate rows and provider counts, ready for screening."""
    count = min(n, 50)
    if count <= 0:
        return [], dict(openalex="skipped", crossref="skipped", local_pdfs=0)
    required = _terms(title_terms)
    keywords = _terms(query)

    def usable(rows):
        for row in rows:
            doi = _doi(row["doi"])
            if doi and row["title"] and required <= _terms(row["title"]) and allowed(row, doi):
                yield dict(row, doi=doi)

    filters = ["is_oa:true", "type:article", f"publication_year:{from_year}-{date.today().year}", "has_doi:true"]
    if title_terms.strip():
        filters.append(f"title.search:{title_terms}")
    params = dict(search=query, filter=",".join(filters), sort="cited_by_count:desc", per_page=count,
                  select="doi,title,publication_year,cited_by_count,best_oa_location,primary_location,abstract_inverted_index")
    if key := os.environ.get("OPENALEX_API_KEY"):
        params["api_key"] = key
    works, alex_status = _request("https://api.openalex.org/works?" + urlencode(params), ("results",))
    remote = list(usable(openalex_rows(works, primary_venue=True)))
    crossref_status = "skipped"
    if not remote:
        params = {"query.bibliographic": f"{title_terms} {query}", "rows": count,
                  "filter": f"from-pub-date:{from_year}-01-01,type:journal-article",
                  "select": "DOI,title,issued,container-title,is-referenced-by-count,abstract"}
        works, crossref_status = _request("https://api.crossref.org/works?" + urlencode(params), ("message", "items"))
        remote = list(usable(crossref_rows(works)))

    ranked, cached = {}, set()
    for row in remote:
        doi = row["doi"]
        if doi in ranked:
            continue
        if paper_library.has_pdf(doi):
            cached.add(doi)
            row = dict(row, has_pdf=True)
        ranked[doi] = row

    local = [r for r in usable(paper_library.catalog()) if r["doi"] not in ranked and r["year"] >= from_year
             and (required or keywords & _terms(r["title"])) and paper_library.has_pdf(r["doi"])]
    local.sort(key=lambda r: (-len(keywords & _terms(r["title"])), -r["year"], r["doi"]))
    local_quota = min(5, max(1, count // 5)) if ranked else count
    results = {}
    for row in local:
        results.setdefault(row["doi"], row)
        if len(results) == local_quota:
            break
    # Preserve provider order and give up lower-ranked records without a local copy first.
    extra = max(0, len(ranked) + len(results) - count)
    lowest = sorted(reversed(ranked), key=lambda doi: doi in cached)
    dropped = set(lowest[:extra])
    local_count = len(results) + len(cached - dropped)
    results.update((doi, row) for doi, row in ranked.items() if doi not in dropped)
    return list(results.values()), dict(openalex=alex_status, crossref=crossref_status, local_pdfs=local_count)
