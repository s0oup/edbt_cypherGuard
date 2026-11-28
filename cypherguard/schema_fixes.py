"""Stage 2, Schema Fixes: deterministic rewrites decided by the schema (no LLM).

Applied in this order (paper, Algorithm 1): fix_rel_types, align_directions,
redirect_self_loops.
"""
import re


def find_undeclared_rel_types(query: str, declared_rels) -> list:
    """Relationship types used in the query that the schema does not declare.

    Only colon-typed forms (`[:R]`, `[r:R]`, `[:A|B]`) count as types; a bare
    `[var]` is a variable. Comparison is case-insensitive (`declared_rels` is
    upper-cased)."""
    if not query:
        return []
    undeclared = []
    for grp in re.findall(r'\[\s*\w*\s*:\s*(\w+(?:\s*\|\s*:?\w+)*)', query):
        for rel in re.split(r'\s*\|\s*:?', grp):
            if rel and rel.upper() not in declared_rels:
                undeclared.append(rel)
    return list(dict.fromkeys(undeclared))


def fix_rel_types(query: str, undeclared_rels, pair_rels) -> str:
    """FixRelTypes: replace an undeclared type with the first type the schema
    declares between the two endpoint labels written around it.

    pair_rels: {(label_a, label_b): [rel, ...]}, filled in both directions."""
    for bad in undeclared_rels:
        m = re.search(rf'\((\w+):(\w+)\)\s*-\[\w*:{re.escape(bad)}\]->\s*\((\w+):(\w+)\)', query)
        if m:
            candidates = pair_rels.get((m.group(2), m.group(4)), [])
            if candidates:
                query = query.replace(f':{bad}]', f':{candidates[0]}]')
                continue
        m = re.search(rf'\((\w+):(\w+)\)\s*<-\[\w*:{re.escape(bad)}\]-\s*\((\w+):(\w+)\)', query)
        if m:
            candidates = pair_rels.get((m.group(4), m.group(2)), [])
            if candidates:
                query = query.replace(f':{bad}]', f':{candidates[0]}]')
    return query


def align_directions(query: str, direction_map: dict) -> str:
    """AlignDirections: flip `(a:Src)-[:REL]->(b:Tgt)` when the schema declares
    REL only from Tgt to Src.

    direction_map: {REL_UPPER: [(SRC_UPPER, TGT_UPPER), ...]}."""
    if not direction_map or not query:
        return query
    corrections = []
    for m in re.finditer(r'\(\w+:(\w+)\)-\[:(\w+)\]->\(\w+:(\w+)\)', query):
        src, rel, tgt = m.group(1), m.group(2), m.group(3)
        if rel.upper() not in direction_map:
            continue
        valid_pairs = direction_map[rel.upper()]
        if (src.upper(), tgt.upper()) not in valid_pairs and (tgt.upper(), src.upper()) in valid_pairs:
            corrections.append((rel, src, tgt))
    for rel, src, tgt in corrections:
        query = re.sub(
            rf'\((\w+):{re.escape(src)}\)-\[(\w*:?{re.escape(rel)}[^\]]*)\]->\((\w+):{re.escape(tgt)}\)',
            rf'(\1:{src})<-[\2]-(\3:{tgt})',
            query,
        )
    return query


def redirect_self_loops(query: str, reciprocal_rels: list, question: str = "") -> str:
    """RedirectSelfLoops: rewrite an undirected pattern over a reciprocal
    self-loop type (`-[:R]-`, `-[r:R]-`, `-[r:R {..}]-`) into `-[:R]->`.

    Skipped when the question asks about mutuality ("each other", "mutual",
    "one another"). Directed patterns are left untouched."""
    if not reciprocal_rels or not query:
        return query
    q_lower = question.lower()
    if any(cue in q_lower for cue in ("each other", "mutual", "one another")):
        return query
    for rel in reciprocal_rels:
        pattern = r'(?<!<)-\[(\s*\w*\s*:' + re.escape(rel) + r'\b[^\]]*)\]-(?!>)'
        query = re.sub(pattern, r'-[\1]->', query)
    return query
