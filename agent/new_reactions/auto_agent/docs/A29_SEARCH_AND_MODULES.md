# Search, evidence diagnostics and reaction heat allocation

A29 starts from the A28 harness. Development validation uses the existing PDH and CO₂ methanation development traces and reconstructed fixtures.

| Observed issue | Change | Development check |
| --- | --- | --- |
| DOI metadata was already in the search results when the downloader requested the title again | Reuse the workspace candidate table before an external DOI lookup | Replay known and unknown DOI inputs through the downloader and count title lookups |
| The OpenAlex open-access filter cannot discover every verified PDF already in the local library | Include relevant entries from the local bibliographic catalogue in the same candidate budget | Run the normal search entry point for both reactions and verify that returned local PDFs can be retrieved by DOI |
| A rate-limited OpenAlex search can wait 200 seconds before reaching Crossref | Use one bounded request per provider, with a fallback on failure or zero usable results | Exercise rate limits, empty results, inaccessible providers and withheld identifiers |
| Source errors in the design basis listed only a general rule | Return all recoverable evidence errors with the affected field paths in the same check | Reproduce the recorded failure class on copies of the development bases and verify the field locations |
| The CH₄ development model deducted the same preheat both from available reaction heat and from residual cooling | Expose preheat, steam and cooling allocation as one heat-conserving unit operation | Test the limits analytically and reproduce the corrected development calculation at 95% recovery |

A search still returns at most the requested candidate count, capped at 50. A provider search can also introduce up to five title-matched works from the local catalogue. The lowest-ranked provider results without a local PDF give up slots first. The local catalogue contains DOI, title, year and venue, with the corresponding PDF checked when the row is used. Every source passes the reaction's identifier guard before the candidate table, screening pool or agent context receives it. The search and heat-allocation changes add no LLM calls. Full-build costs and discovery recall require prospective measurement.

The metadata routes use the provider works endpoints. [OpenAlex search](https://help.openalex.org/api/searching/) · [Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/tips-for-using-the-crossref-rest-api/)
