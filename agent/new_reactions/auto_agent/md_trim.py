"""A21 (user 2026-11-27): send the extraction model only the parts of a paper it can use (deterministic first).

Docling's parse is reading-order text with '=== PAGE n ===' markers, '[TABLE k]' blocks and '[PICTURE ...]' markers; section
headings are plain lines. Dropped: the reference list and the back matter (acknowledgements, author contributions,
competing interests, funding, data availability, abbreviations, notes). Inside a dropped section every page marker, table
block, table row, picture marker and caption is kept, because Docling's reading order can place a table or figure of the
last pages after the 'References' heading. Nothing in the body is removed. A dropped section ends at the next page marker
followed by a body heading, or at a heading of a kept section (e.g. Supporting Information).
"""
import re

TRIM_VERSION = "md_trim-1"
DROP = re.compile(r"^(?:\d+\.?\s*)?(references?(?: and notes)?|notes and references|bibliography|literature cited|"
                  r"acknowledge?ments?|author contributions?|credit authorship contribution statement|"
                  r"(?:declaration of )?(?:competing|conflicts?) (?:of )?interests?|conflict of interest statement|"
                  r"funding(?: sources)?|data availability(?: statement)?)\s*:?\s*$", re.I)
KEEP_HEAD = re.compile(r"^(?:\d+\.?\s*)?(supporting information|supplementary (?:information|material|data)|"
                       r"electronic supplementary information|appendix(?: [a-z])?|introduction|experimental(?: section)?|"
                       r"(?:materials and )?methods?|results(?: and discussion)?|discussion|conclusions?)\s*:?\s*$", re.I)
# a numbered section heading ('2.1. Catalyst preparation', '3 Results') also ends a dropped section
NUM_HEAD = re.compile(r"^\d+(?:\.\d+)*\.?\s+[A-Z][A-Za-z\-/ ]{2,60}$")
STRUCT = re.compile(r"^\s*(=== PAGE \d+ ===|\[TABLE|\[PICTURE|\||(?:Fig(?:ure)?\.?|Table|Scheme)\s*S?\d)", re.I)


def trim(text):
    """(trimmed text, dropped character count)."""
    out, drop, dropped = [], False, 0
    in_table = False
    for line in text.splitlines():
        s = line.strip()
        if DROP.match(s):
            drop = True
            dropped += len(line) + 1
            continue
        if drop and (KEEP_HEAD.match(s) or NUM_HEAD.match(s)):
            drop = False
        if not drop:
            out.append(line)
            continue
        # inside a dropped section: keep page markers, tables (block until a blank line), pictures and captions
        if s.startswith("[TABLE"):
            in_table = True
        if in_table or STRUCT.match(s):
            out.append(line)
            if in_table and not s:
                in_table = False
            continue
        dropped += len(line) + 1
    return "\n".join(out), dropped
