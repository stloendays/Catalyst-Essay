"""LLM spend at list price with cached input (A22, user 2026-11-27: "token缓存也算进入，价格要调整").

One function for the spend cap, ledger.json, stage_ledger.csv and the launchers' comparisons. Each token category is
priced at the model that serves it; cached input tokens (input_tokens_details.cached_tokens, recorded as
<category>_cached_in) are priced at the cached-input rate and the rest of the input at the input rate.

Prices, USD per 1M tokens, OpenAI standard tier, short context (OpenAI pricing for GPT-5.6, checked 2026-11-27; the
promotional Sol rate of 4 / 0.40 / 20 that ran to 2026-11-21 is not used):
    gpt-5.6-sol   input 5.00   cached input 0.50   output 30.00
    gpt-5.6-luna  input 0.20   cached input 0.02   output 1.20
Categories: agent, extract and search are served by the builder model (gpt-5.6-sol); critic and screen by the light
model (gpt-5.6-luna). Web-search tool call fees are not included (the gateway does not report them).
The earlier flat basis (gpt-5.5 list price, every input token at 5 USD/M, no cache discount) stays available as
usd_flat_gpt55 for comparison with runs before A22.
"""

PRICES = {"gpt-5.6-sol": (5.00, 0.50, 30.00), "gpt-5.6-luna": (0.20, 0.02, 1.20)}
CATEGORY_MODEL = {"agent": "gpt-5.6-sol", "extract": "gpt-5.6-sol", "search": "gpt-5.6-sol",
                  "critic": "gpt-5.6-luna", "screen": "gpt-5.6-luna"}
BASIS = "list price per model with cached input (cost_model.py, OpenAI GPT-5.6 standard tier, checked 2026-11-27)"


def usd(tok):
    total = 0.0
    for cat, model in CATEGORY_MODEL.items():
        p_in, p_cached, p_out = PRICES[model]
        tin = float(tok.get(cat + "_in", 0) or 0)
        cached = min(float(tok.get(cat + "_cached_in", 0) or 0), tin)
        tout = float(tok.get(cat + "_out", 0) or 0)
        total += ((tin - cached) * p_in + cached * p_cached + tout * p_out) / 1e6
    return total


def usd_flat_gpt55(tok):
    cats = ("agent", "extract", "critic", "search", "screen")
    return (sum(float(tok.get(k + "_in", 0) or 0) for k in cats) * 5
            + sum(float(tok.get(k + "_out", 0) or 0) for k in cats) * 30) / 1e6


def add_usage(tok, cat, usage, calls=True):
    """Add one response's usage to tok[cat_in / cat_cached_in / cat_out (/ cat_calls)]."""
    if usage is None:
        return
    tin = getattr(usage, "input_tokens", 0) or 0
    det = getattr(usage, "input_tokens_details", None)
    cached = (getattr(det, "cached_tokens", 0) or 0) if det is not None else 0
    tok[cat + "_in"] = tok.get(cat + "_in", 0) + tin
    tok[cat + "_cached_in"] = tok.get(cat + "_cached_in", 0) + cached
    tok[cat + "_out"] = tok.get(cat + "_out", 0) + (getattr(usage, "output_tokens", 0) or 0)
    if calls:
        tok[cat + "_calls"] = tok.get(cat + "_calls", 0) + 1
