"""Loader for the mined rule library (rules/core_rules.md + rules/text2cypher_rules.md).

File grammar (also checked by rule_mining/validate_rules.py):

    ## § <LETTER> — <section title>
    ### <ID> — <rule title>
    WHEN: <trigger, documentation only, not sent to the model>
    GATE: <always | schema | nl>
    <rule body>

Text before the first section header is ignored. Rules without a GATE line take
the file default: `always` for core_rules.md, `nl` for text2cypher_rules.md.
"""
import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

RULE_FILES = (("core_rules.md", "always"), ("text2cypher_rules.md", "nl"))
SECTION_ORDER = "ABCDEFGH"

_SECTION_RE = re.compile(r"^##\s+§\s+([A-Z])\s+—\s+(.*\S)\s*$")
_RULE_RE = re.compile(r"^###\s+([A-Z][0-9]+)\s+—\s+(.*\S)\s*$")
_WHEN_RE = re.compile(r"^WHEN:\s*(.*\S)\s*$")
_GATE_RE = re.compile(r"^GATE:\s*(\w+)\s*$")


def parse_rule_file(text: str, default_gate: str) -> Dict[str, dict]:
    """{id: {id, title, section_letter, section_title, when, gate, body}} in file order."""
    rules: Dict[str, dict] = {}
    letter: Optional[str] = None
    section_title: Optional[str] = None
    cur: Optional[dict] = None
    in_body = False
    body: List[str] = []

    def flush():
        nonlocal cur, body
        if cur is not None:
            cur["body"] = "\n".join(body).strip("\n")
            rules[cur["id"]] = cur
        cur, body = None, []

    for line in text.splitlines():
        m = _SECTION_RE.match(line)
        if m:
            flush()
            letter, section_title = m.group(1), m.group(2).strip()
            continue
        m = _RULE_RE.match(line)
        if m:
            flush()
            cur = {"id": m.group(1), "title": m.group(2).strip(),
                   "section_letter": letter, "section_title": section_title,
                   "when": "", "gate": default_gate}
            in_body = False
            continue
        if cur is None:
            continue
        if not in_body:
            m = _WHEN_RE.match(line)
            if m:
                cur["when"] = m.group(1).strip()
                continue
            m = _GATE_RE.match(line)
            if m:
                cur["gate"] = m.group(1).strip().lower()
                continue
            if not line.strip():
                continue
            in_body = True
        body.append(line)

    flush()
    return rules


@lru_cache(maxsize=None)
def load_rules(rules_dir: str) -> Dict[str, dict]:
    """Merge both files and order the rules by section letter (stable)."""
    merged: Dict[str, dict] = {}
    for fname, default_gate in RULE_FILES:
        path = Path(rules_dir) / fname
        merged.update(parse_rule_file(path.read_text(encoding="utf-8"), default_gate))

    def section_rank(item):
        i = SECTION_ORDER.find(item[1].get("section_letter") or "")
        return i if i >= 0 else len(SECTION_ORDER)

    return dict(sorted(merged.items(), key=section_rank))


def split_core_and_question_shape(rules: Dict[str, dict]) -> Tuple[List[dict], List[dict]]:
    """Universal (`always`) and schema-conditioned (`schema`) rules form the core
    block; question-shape rules (`nl`) form the second block. Both are injected
    on every question."""
    core = [r for r in rules.values() if r["gate"] in ("always", "schema")]
    shape = [r for r in rules.values() if r["gate"] not in ("always", "schema")]
    return core, shape
