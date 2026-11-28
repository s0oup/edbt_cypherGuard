"""Pure string helpers for Cypher text (no LLM, no database)."""
import re
from typing import Dict, List, Optional, Tuple


def strip_codefence(raw: str) -> str:
    if not raw or not isinstance(raw, str):
        return ""
    return raw.replace("```cypher", "").replace("```", "").strip()


def clean_query(pred: str) -> str:
    """Keep the last fenced code block if there is one, and flatten to one line."""
    if not pred or not isinstance(pred, str):
        return ""
    code_blocks = re.findall(
        r"```(?:cypher|gql|sql|iso-gql)\s*\n?(.*?)```",
        pred, re.IGNORECASE | re.DOTALL
    )
    if code_blocks:
        pred = code_blocks[-1].strip()
    else:
        pred = re.sub(r"^```(?:cypher|gql|sql|iso-gql|reasoning)?\s*", "", pred.strip(), flags=re.IGNORECASE)
        pred = re.sub(r"\s*```$", "", pred.strip())
    return pred.replace('\n', ' ').strip()


def parse_schema_edges(schema_text: str) -> List[Tuple[str, str, str]]:
    """All (source label, relationship type, target label) triples of the schema."""
    return re.findall(r'\(:(\w+)\)-\[:(\w+)\]->\(:(\w+)\)', schema_text)


def reverse_directions(query: str) -> str:
    """Reverse every explicit relationship arrow (tier 1 of the Execution Loop)."""
    marked = re.sub(r'-((\[(?:[^\[\]]*)\]))->', r'__FWDTMP__\2__ENDTMP__', query)
    marked = re.sub(r'<-((\[(?:[^\[\]]*)\]))-(?!>)', r'__REVTMP__\2__ENDTMP__', marked)
    result = re.sub(r'__FWDTMP__(.*?)__ENDTMP__', r'<-\1-', marked)
    result = re.sub(r'__REVTMP__(.*?)__ENDTMP__', r'-\1->', result)
    return result


def parse_taxonomy_response(response: str) -> Tuple[Optional[str], str]:
    """Reply of the tier-2 correction call -> (error code such as '[DIR.1]', query)."""
    error_code = None
    m = re.search(r'ERROR:\s*(\[\w[\w.]*\])', response)
    if m:
        error_code = m.group(1)
    return error_code, clean_query(response)


# ── Literal bindings for literal grounding ─────────────────────────────────────

_STR_LITERAL_RE = re.compile(r"""'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)" """.strip())
_PROP_VALUE_RE = re.compile(r"""(\w+)\s*:\s*(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")""")


def _unescape(s: str) -> str:
    return re.sub(r'\\(.)', r'\1', s)


def extract_literal_bindings(query: str) -> List[tuple]:
    """(label or None, property, value) triples for the string literals of a query.

    Covers inline property maps `(x:Label {prop: 'V'})`, equality `x.prop = 'V'`,
    `toLower(x.prop) = toLower('V')`, and `x.prop IN ['a', 'b']`. The label comes
    from the node pattern that declares the variable. At most 5 bindings are
    returned; values shorter than 2 characters are skipped.
    """
    if not query:
        return []

    var_label: Dict[str, str] = {}
    for m in re.finditer(r'\((\w+)\s*:\s*(\w+)', query):
        var_label[m.group(1)] = m.group(2)

    results: List[tuple] = []
    seen: set = set()

    def add(label, prop, raw_val):
        val = _unescape(raw_val)
        if len(val) < 2:
            return
        key = (label, prop, val)
        if key not in seen:
            seen.add(key)
            results.append(key)

    for nm in re.finditer(r'\((\w*)\s*:\s*(\w+)[^{)]*\{([^}]*)\}', query, re.DOTALL):
        label = nm.group(2)
        for pm in _PROP_VALUE_RE.finditer(nm.group(3)):
            val = pm.group(2) if pm.group(2) is not None else pm.group(3)
            if val is not None:
                add(label, pm.group(1), val)

    for m in re.finditer(
        r"""(\w+)\.(\w+)\s*=\s*(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")""",
        query,
    ):
        val = m.group(3) if m.group(3) is not None else m.group(4)
        if val is not None:
            add(var_label.get(m.group(1)), m.group(2), val)

    for m in re.finditer(
        r"""toLower\s*\(\s*(\w+)\.(\w+)\s*\)\s*=\s*toLower\s*\(\s*"""
        r"""(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")\s*\)""",
        query,
        re.IGNORECASE,
    ):
        val = m.group(3) if m.group(3) is not None else m.group(4)
        if val is not None:
            add(var_label.get(m.group(1)), m.group(2), val)

    for m in re.finditer(r'(\w+)\.(\w+)\s+IN\s+\[([^\]]*)\]', query, re.IGNORECASE | re.DOTALL):
        label = var_label.get(m.group(1))
        for sm in _STR_LITERAL_RE.finditer(m.group(3)):
            add(label, m.group(2), sm.group(1) if sm.group(1) is not None else sm.group(2))

    return results[:5]
