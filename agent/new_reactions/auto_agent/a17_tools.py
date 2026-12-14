"""Amendment A17 (user, 2026-11-23): fewer tokens per build.

1. lookup_api: a compact card of the fixed libraries (signature + first docstring line per public function) and the full
   docstring of one function, instead of reading unitops.py / unitops_equipment.py / physics_gate.py / mkm_solver.py.
2. lookup_price: one price-table entry and the exact sources.csv row that cites it, instead of reading prices.json.
3. replace_function: replace one top-level function, class, Class.method or assignment (PARAMS = ..., REACTION = ...)
   in a workspace Python file, instead of rewriting the whole file.
4. The prompt asks for several independent tool calls in one reply.

Evidence (development set, ch4_v36_t14): 59 read_file calls, 12 of them of unitops.py; tool outputs and written files stay
in the resent history for 10-30 turns. Generic: names of libraries, files and fields only.
"""
from __future__ import annotations

import ast
import difflib
import json
import re
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIBRARIES = ("unitops.py", "unitops_equipment.py", "physics_gate.py", "mkm_solver.py")
# the gate's own checks are run by check_model; the card lists the helpers a model calls
CARD_SKIP = {"check_flowsheet", "check_physics", "ledger_checks", "design_checks",
             # A36.1: oxidation-only functions, named in the A36.1 prompt (lookup_api gives the documentation)
             "flammability", "air_separation", "cooled_multitubular",
             # A36.2: deactivation and regeneration functions, named in the A36.2 prompt
             "mean_activity", "swing_beds", "coke_burn"}

PROMPT = """
A17 tools (use them to keep the conversation short):
- lookup_api(name): signature and documentation of one library function (unitops, unitops_equipment, physics_gate,
  mkm_solver); name "" returns the compact card of all of them. Do not read the library source files.
- lookup_price(item): the price-table entry and the exact sources.csv row that cites it. Do not read prices.json.
- replace_function(path, name, code): replace one top-level function, class, Class.method or assignment (for example
  PARAMS or REACTION) in a .py file of the workspace; a new name is appended. Use it instead of rewriting a whole file.
- Send several independent tool calls in one reply (for example two lookups and a read); they run in order.
"""


def _defs(path: Path):
    """(name, signature, first docstring line, full docstring) of the public top-level functions of one file."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return []
    out = []
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and not n.name.startswith("_"):
            sig = f"{n.name}({ast.unparse(n.args)})"
            doc = ast.get_docstring(n) or ""
            out.append((n.name, sig, doc.strip().splitlines()[0] if doc.strip() else "", doc))
    return out


def api_card(root: Path = HERE, libraries=LIBRARIES) -> str:
    lines = ["Library card (signature - purpose); lookup_api(name) gives the full documentation:"]
    for lib in libraries:
        defs = _defs(root / lib)
        if not defs:
            continue
        lines.append(f"[{lib[:-3]}]")
        lines += [f"  {_card_sig(sig)}" + (f" - {first[:70]}" if first else "") for n, sig, first, _ in defs
                  if n not in CARD_SKIP]
    return "\n".join(lines)


def _card_sig(sig):
    """Signature for the card: parameter names with their default values dropped (lookup_api shows them); keeps the
    card inside its 7000-character budget as the library grows."""
    head, _, rest = sig.partition("(")
    body = rest[:-1] if rest.endswith(")") else rest
    args, depth, cur, skip, quote = [], 0, "", False, None
    for ch in body:
        if quote:
            quote = None if ch == quote else quote
            if not skip:
                cur += ch
            continue
        if ch in "'\"":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            args.append(cur.strip())
            cur, skip = "", False
            continue
        if ch == "=" and depth == 0:
            skip = True
            cur += "="
            continue
        if not skip:
            cur += ch
    if cur.strip():
        args.append(cur.strip())
    return f"{head}({', '.join(args)})"


def lookup_api(name: str, root: Path = HERE, libraries=LIBRARIES) -> str:
    name = (name or "").strip()
    if not name:
        return api_card(root, libraries)
    mod, _, fn = name.rpartition(".")
    found, every = [], []
    for lib in libraries:
        if mod and lib[:-3] != mod:
            continue
        tree_src = (root / lib).read_text(encoding="utf-8") if (root / lib).exists() else ""
        for n, sig, _, doc in _defs(root / lib):
            every.append(f"{lib[:-3]}.{n}")
            if n == fn:
                body = ""
                if len(doc) < 200:      # thin docstring: show the head of the function itself
                    m = re.search(rf"^def {re.escape(n)}\(", tree_src, re.M)
                    if m:
                        body = "\n".join(tree_src[m.start():].splitlines()[:25])
                found.append(f"{lib[:-3]}.{sig}\n{doc}" + (f"\n--- source head ---\n{body}" if body else ""))
    if found:
        return "\n\n".join(found)
    near = difflib.get_close_matches(name, every, n=5, cutoff=.4) or difflib.get_close_matches(fn, [e.split('.')[-1] for e in every], n=5, cutoff=.4)
    return f"no library function {name!r}" + (f"; did you mean {', '.join(near)}?" if near else "; lookup_api('') lists all")


ELEMENT_NAMES = {
    "hydrogen": "H", "lithium": "Li", "boron": "B", "carbon": "C", "nitrogen": "N", "oxygen": "O", "sodium": "Na",
    "magnesium": "Mg", "aluminium": "Al", "aluminum": "Al", "silicon": "Si", "phosphorus": "P", "sulfur": "S",
    "potassium": "K", "calcium": "Ca", "scandium": "Sc", "titanium": "Ti", "vanadium": "V", "chromium": "Cr",
    "manganese": "Mn", "iron": "Fe", "cobalt": "Co", "nickel": "Ni", "copper": "Cu", "zinc": "Zn", "gallium": "Ga",
    "germanium": "Ge", "rubidium": "Rb", "strontium": "Sr", "yttrium": "Y", "zirconium": "Zr", "niobium": "Nb",
    "molybdenum": "Mo", "ruthenium": "Ru", "rhodium": "Rh", "palladium": "Pd", "silver": "Ag", "cadmium": "Cd",
    "indium": "In", "tin": "Sn", "antimony": "Sb", "caesium": "Cs", "cesium": "Cs", "barium": "Ba", "lanthanum": "La",
    "cerium": "Ce", "praseodymium": "Pr", "neodymium": "Nd", "hafnium": "Hf", "tantalum": "Ta", "tungsten": "W",
    "rhenium": "Re", "osmium": "Os", "iridium": "Ir", "platinum": "Pt", "gold": "Au", "mercury": "Hg",
    "thallium": "Tl", "lead": "Pb", "bismuth": "Bi"}


def lookup_price(item: str, prices_path: Path) -> str:
    """Price rows for an item. Matching is case-insensitive on the table keys ('metal_co' and 'metal_Co' are the same
    item), and an element name or symbol ('cobalt', 'Co', 'metal cobalt') maps to metal_<symbol>. A near spelling is
    only suggested, never returned with a value: the earlier lower-case-only match sent 'metal_Co' through difflib to
    metal_Sc and 'alumina' to ammonia (A20/A21 development builds, 2026-11-26)."""
    table = json.loads(Path(prices_path).read_text(encoding="utf-8"))["prices"]
    keys = list(table)
    low = {k.lower(): k for k in keys}
    raw = (item or "").strip()
    q = re.sub(r"[\s\-]+", "_", raw.lower())
    prefixed = bool(re.match(r"^(metal|price)[_.]", q))
    bare = re.sub(r"^(metal|price)[_.]", "", q)
    raw_bare = re.sub(r"^(metal|price)[_.\s]+", "", raw, flags=re.I)
    symbols = set(ELEMENT_NAMES.values())
    # an element name in any case; a bare symbol only in its own case ('Co' is cobalt, 'CO' is carbon monoxide), or
    # in any case after a metal_ prefix
    symbol = (ELEMENT_NAMES.get(bare) or (raw_bare if raw_bare in symbols else None)
              or (next((s for s in symbols if s.lower() == bare), None) if prefixed else None))
    if q in low:
        hits = [low[q]]
    elif symbol and f"metal_{symbol}".lower() in low:
        hits = [low[f"metal_{symbol}".lower()]]
    elif symbol or bare in ELEMENT_NAMES:
        hits = []                   # an element without a metal price: no substring guess ('carbon' is not CO2)
    else:
        hits = [k for k in keys if len(q) >= 4 and q in k.lower()]
    if not hits:
        near = difflib.get_close_matches(q, list(low), n=4, cutoff=.6)
        return (f"no price item {item!r}" + (f"; did you mean {', '.join(low[n] for n in near)}?" if near else "")
                + f"; items: {', '.join(keys)}")
    out = []
    for k in hits[:4]:
        t = table[k]
        row = f"price.{k},{t['value']},{t['unit']},price_table,prices.json:{k},prices.json,,"
        out.append(json.dumps(dict(item=k, value=t["value"], unit=t["unit"], low=t.get("low"), high=t.get("high"),
                                   source=t.get("source"), sources_csv_row=row), ensure_ascii=False))
    return "\n".join(out)


def _target(tree: ast.Module, name: str):
    """(node, indent) of a top-level def/class/assignment, or of Class.method."""
    cls, _, meth = name.rpartition(".")
    body, indent = tree.body, ""
    if cls:
        c = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls), None)
        if c is None:
            return None, None
        body, indent, name = c.body, " " * (c.body[0].col_offset if c.body else 4), meth
    for n in body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == name:
            return n, indent
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            if any(isinstance(t, ast.Name) and t.id == name for t in targets):
                return n, indent
    return None, indent


def replace_function(path: Path, name: str, code: str) -> str:
    """Replace or append one definition; the file must still parse. Returns a one-line summary or raises ValueError."""
    path = Path(path)
    if path.suffix != ".py":
        raise ValueError("replace_function edits .py files; use write_file for other files")
    src = path.read_text(encoding="utf-8") if path.exists() else ""
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        raise ValueError(f"{path.name} does not parse now (line {e.lineno}: {e.msg}); fix it with write_file first")
    try:
        ast.parse(textwrap.dedent(code))
    except SyntaxError as e:
        raise ValueError(f"code does not parse (line {e.lineno}: {e.msg}): {(e.text or '').strip()[:120]}")
    node, indent = _target(tree, name)
    if indent is None:
        raise ValueError(f"class {name.rpartition('.')[0]!r} not found in {path.name}")
    new_block = textwrap.indent(textwrap.dedent(code).rstrip("\n"), indent or "")
    lines = src.splitlines()
    if node is None:
        if indent:                      # new method: append at the end of the class
            cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name.rpartition(".")[0])
            at = cls.end_lineno
            lines[at:at] = [""] + new_block.splitlines()
        else:
            lines += ["", ""] + new_block.splitlines()
        action = "added"
        span = ""
    else:
        start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])]) - 1
        lines[start:node.end_lineno] = new_block.splitlines()
        action = "replaced"
        span = f" (was lines {start + 1}-{node.end_lineno})"
    new_src = "\n".join(lines) + "\n"
    try:
        ast.parse(new_src)
    except SyntaxError as e:
        raise ValueError(f"the edited file would not parse (line {e.lineno}: {e.msg}); nothing written")
    path.write_text(new_src, encoding="utf-8")
    return f"{action} {name} in {path.name}{span}; file now {len(new_src.splitlines())} lines"
