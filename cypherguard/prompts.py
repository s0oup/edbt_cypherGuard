"""Every piece of text that CypherGuard sends to the LLM at inference time."""
import re
from typing import Dict, List

# ── Stage 1: Draft ──────────────────────────────────────────────────────────────

DRAFT_PROMPT = """Translate the question to Cypher query based on the schema of a Neo4j knowledge graph.
- Output the Cypher query in a single line, without any additional output or explanation. Do not wrap the query with any formatting like ```.
- Perform graph pattern matching in the `MATCH` clause if possible.
- Avoid listing the same entity multiple times in the results. However, if multiple distinct entities share the same name, their names should be repeated as separate entries.
- Do not return node objects. Instead, return entity names or properties.

Graph Schema:
{schema}

Question: {question}
Cypher: """


OUTPUT_DISCIPLINE = """## Output Discipline (STRICT)
1. Return ONLY the fields the question literally asks for. No extra ID columns, aliases, or computed scores beyond what is named.
2. Do NOT add ORDER BY unless the question says "sort", "order", "ranked", "top N", or "first N".
3. Do NOT add LIMIT unless the question says "top N", "first N", "limit to N", "up to N", or "at most N".
4. Do NOT add DISTINCT unless the question explicitly says "distinct", "unique", "different", or the join structure obviously inflates rows.
5. Do NOT add NULL filters (`WHERE x IS NOT NULL`) unless the question explicitly asks to exclude nulls or the filter is needed before AVG/SUM/MIN/MAX of an optional property.
6. Return native types: booleans as booleans (`RETURN a.x = b.x AS answer`), dates as date values. Do NOT wrap with `CASE WHEN ... THEN 'Yes' ELSE 'No'` unless the question explicitly asks for a string verdict.
"""

# Universal and schema-conditioned rules go under the first label, question-shape
# rules under the second. Every rule is injected on every question.
CORE_RULES_LABEL = "Core Constraints — always apply"
QUESTION_SHAPE_RULES_LABEL = "Situational Constraints — selected for this question"


def format_rules_block(rules: List[dict], label: str) -> str:
    """Render rules (in library order) as one prompt block, grouped by section."""
    if not rules:
        return ""
    parts = [f"## {label} (active: {', '.join(r['id'] for r in rules)})"]
    current_section = None
    for r in rules:
        if r["section_letter"] != current_section:
            parts.append(f"═══ § {r['section_letter']} — {r['section_title']} ═══")
            current_section = r["section_letter"]
        parts.append(f"  Rule {r['id']} — {r['title']}\n{r['body']}")
    return "\n\n".join(parts)


def format_selfloop_note(selfloop_rels: List[str], reciprocal: List[str],
                         one_way: List[str], add_default_line: bool) -> str:
    """Storage-reciprocity note for graphs that have self-loop relationship types
    (both endpoints share a label). Built from the schema and the measured
    reciprocity; empty when the schema has no self-loop type."""
    if not selfloop_rels:
        return ""
    lines = [
        "## Schema-derived relationship notes (computed from the live schema/database)",
        f"Self-loop relationship types (both endpoints share a label): {', '.join(selfloop_rels)}.",
    ]
    if reciprocal:
        lines.append(
            f"- Stored in BOTH directions: {', '.join(reciprocal)}. "
            "A directed pattern matches the same pairs regardless of arrow choice — "
            "always write a DIRECTED pattern; an undirected -[:R]- double-counts every pair."
        )
    if one_way:
        lines.append(
            f"- One-way directional facts: {', '.join(one_way)}. "
            "Write a DIRECTED pattern reading subject→object from the question; NEVER undirected."
        )
    if add_default_line:
        lines.append(
            "- For all other self-loop types, default to DIRECTED patterns "
            "(see the direction rules)."
        )
    return "\n".join(lines)


def build_static_prefix(core_rules: List[dict], selfloop_note: str,
                        question_shape_rules: List[dict]) -> str:
    """System-prompt part that is identical for every question of one graph."""
    blocks = [OUTPUT_DISCIPLINE]
    core = format_rules_block(core_rules, CORE_RULES_LABEL)
    if core:
        blocks.append(core)
    if selfloop_note:
        blocks.append(selfloop_note)
    shape = format_rules_block(question_shape_rules, QUESTION_SHAPE_RULES_LABEL)
    if shape:
        blocks.append(shape)
    return "\n\n".join(blocks).strip()


# ── Few-shot exemplars (retrieved from the train split) ────────────────────────

def format_fewshot_block(cases: List[dict], max_chars_per_case: int = 600) -> str:
    if not cases:
        return ""
    parts = [
        "## Few-Shot Examples (NL → Cypher, retrieved from train split)",
        "Each example shows a question and its correct Cypher. Use them as a "
        "guide for the SHAPE of the query, not the entity names.\n",
    ]
    for i, c in enumerate(cases, 1):
        gold = (c.get("Gold") or "").strip()
        if len(gold) > max_chars_per_case:
            gold = gold[:max_chars_per_case] + " ..."
        parts.append(
            f"### Example {i} (sim={c['sim']:.3f}, graph={c.get('graph','?')})\n"
            f"Q: {c.get('Q','')}\n"
            f"Cypher: {gold}\n"
        )
    return "\n".join(parts)


# ── Shape exemplars: 12 query skeletons in generic placeholders ────────────────

SHAPE_EXEMPLARS: List[Dict] = [
    {
        "shape": "arithmetic-difference-between-two-entities",
        "nl_pattern": "ask for a numeric difference between two named entities",
        "nl_example": "What is the difference in <prop> between <Entity A> and <Entity B>?",
        "cypher_example":
            "MATCH (n:NodeLabel {name: 'Entity A'}), (m0:NodeLabel {name: 'Entity B'}) "
            "RETURN n.prop - m0.prop AS answer",
        "trigger_keywords": ["difference", "between", "and"],
    },
    {
        "shape": "compare-which-has-greater-CASE-WHEN",
        "nl_pattern": "ask which of two entities has a greater/lesser numeric property",
        "nl_example": "Which entity has a greater <prop>, <A> or <B>?",
        "cypher_example":
            "MATCH (n:NodeLabel {name: 'A'}), (m0:NodeLabel {name: 'B'}) "
            "RETURN CASE WHEN n.prop > m0.prop THEN n.name ELSE m0.name END AS answer",
        "trigger_keywords": ["which", "greater", "larger", "longer", "taller",
                             "older", "younger", "more", "less", "shorter", "smaller", "or"],
    },
    {
        "shape": "boolean-equality-between-two-entities",
        "nl_pattern": "ask whether two named entities share a property value",
        "nl_example": "Do <A> and <B> share the same <prop>?",
        "cypher_example":
            "MATCH (n:NodeLabel {name: 'A'}), (m0:NodeLabel {name: 'B'}) "
            "RETURN n.prop = m0.prop AS answer",
        "trigger_keywords": ["do", "share", "same", "is", "are", "both"],
    },
    {
        "shape": "extremum-min-max-with-distinct",
        "nl_pattern": "ask for the min/max/earliest/latest of a numeric or date property over a class",
        "nl_example": "What is the earliest <prop> among all <Class>?",
        "cypher_example":
            "MATCH (n:NodeLabel) WITH DISTINCT n RETURN min(n.prop)",
        "trigger_keywords": ["earliest", "latest", "first", "last", "minimum",
                             "maximum", "smallest", "largest", "highest", "lowest", "oldest",
                             "most", "fewest", "longest", "shortest", "recently", "single"],
    },
    {
        "shape": "name-list-with-distinct-after-pattern",
        "nl_pattern": "ask for the names of entities reached via a pattern from a named anchor",
        "nl_example": "What are the names of <X> that <relate to> <Anchor>?",
        "cypher_example":
            "MATCH (n:NodeLabel)<-[r0:relType]-(m0:Other {name: 'Anchor'}) "
            "WITH DISTINCT n RETURN n.name",
        "trigger_keywords": ["names", "what", "who", "which"],
    },
    {
        "shape": "count-distinct-via-union-either-or",
        "nl_pattern": "count entities matching either of two alternative patterns (NL: 'either ... or')",
        "nl_example": "How many <X> have <pattern A> or <pattern B>?",
        "cypher_example":
            "CALL { MATCH (n:NodeLabel)-[r0:relA]->(m0:Other {name: 'A'}) "
            "RETURN n, m0 as m "
            "UNION "
            "MATCH (n:NodeLabel)-[r1:relB]->(m1:Other {name: 'B'}) "
            "RETURN n, m1 as m "
            "} WITH DISTINCT n RETURN count(n)",
        "trigger_keywords": ["how many", "either", "or", "count"],
    },
    {
        "shape": "groupby-count-with-name-pair",
        "nl_pattern": "for each grouping entity, return its name and count of related items",
        "nl_example": "What are the <X> and how many <Y> for each?",
        "cypher_example":
            "MATCH (n:NodeLabel)<-[r0:rel]-(m0:Other) "
            "WITH n, count(DISTINCT m0) AS num RETURN n.name, num",
        "trigger_keywords": ["how many", "each", "respectively", "and", "for"],
    },
    {
        "shape": "temporal-active-membership",
        "nl_pattern": "ask membership/role during a specific year — <start_prop> <= Y AND (<end_prop> >= Y OR <end_prop> IS NULL)",
        "nl_example": "Which <group> did <X> belong to during <year>?",
        "cypher_example":
            "MATCH (n:NodeLabel)<-[r0:memberRel]-(m0:Other {name: 'X'}) "
            "WHERE r0.start_prop <= YYYY AND (r0.end_prop >= YYYY OR r0.end_prop IS NULL) "
            "WITH DISTINCT n RETURN n.name",
        "trigger_keywords": ["during", "in", "year", "while", "between"],
    },
    {
        "shape": "average-per-group",
        "nl_pattern": "average of a numeric property over related entities (do not pre-filter nulls)",
        "nl_example": "On average, how many <Y> per <X>?",
        "cypher_example":
            "MATCH (n:NodeLabel)<-[r0:rel]-(m0:Other) "
            "WITH n, count(m0) AS c "
            "RETURN avg(c) AS answer",
        "trigger_keywords": ["average", "mean", "per", "on average"],
    },
    {
        "shape": "two-hop-relationship-chain",
        "nl_pattern": "follow a two-hop relationship chain from a named anchor",
        "nl_example": "Who are <X> that <r1> a <Y> who <r2> <Anchor>?",
        "cypher_example":
            "MATCH (n:NodeLabel)-[r0:relA]->(m0:Mid)-[r1:relB]->(m1:Other {name: 'Anchor'}) "
            "WITH DISTINCT n RETURN n.name",
        "trigger_keywords": ["who", "whose", "of the", "that"],
    },
    {
        "shape": "ordinal-ranking-top-n",
        "nl_pattern": "rank entities by a numeric property and take top N (NL explicitly says 'top N')",
        "nl_example": "What are the top <N> <X> with the highest <prop>?",
        "cypher_example":
            "MATCH (n:NodeLabel) WITH DISTINCT n RETURN n.name ORDER BY n.prop DESC LIMIT N",
        "trigger_keywords": ["top", "first", "highest", "lowest", "ranked", "by", "order"],
    },
    {
        "shape": "exists-or-membership-yes-no",
        "nl_pattern": "ask whether an entity has any related item matching a condition (yes/no)",
        "nl_example": "Has <X> any <Y> that <condition>?",
        "cypher_example":
            "MATCH (n:NodeLabel {name: 'X'}) "
            "RETURN EXISTS { MATCH (n)-[:rel]->(m:Other) WHERE m.cond = 'value' } AS answer",
        "trigger_keywords": ["has", "any", "does", "is there", "do"],
    },
]


def select_shape_exemplars(question: str, k: int = 3) -> List[Dict]:
    """Top-k shape exemplars by keyword overlap with the question (score > 0)."""
    q_lower = question.lower()
    q_tokens = set(re.findall(r"[a-z]+", q_lower))
    scored = []
    for ex in SHAPE_EXEMPLARS:
        kws = ex["trigger_keywords"]
        score = sum(1 for kw in kws if kw in q_lower)
        score += 0.3 * len(q_tokens & {w for kw in kws for w in kw.split() if len(w) > 2})
        scored.append((score, ex))
    scored.sort(key=lambda x: -x[0])
    return [ex for s, ex in scored[:k] if s > 0]


def format_shape_block(exemplars: List[Dict]) -> str:
    if not exemplars:
        return ""
    parts = [
        "## Idiomatic Cypher Shapes (consider these when the NL matches the pattern; adapt slots freely):"
    ]
    for i, ex in enumerate(exemplars, 1):
        parts.append(
            f"### Shape {i}: {ex['shape']}\n"
            f"Pattern: {ex['nl_pattern']}\n"
            f"NL: {ex['nl_example']}\n"
            f"Cypher: {ex['cypher_example']}"
        )
    return "\n\n".join(parts)


# ── Stage 3: Execution Loop, tier-2 taxonomy correction ────────────────────────
# The 32 fine-grained error codes (8 families) are listed in this prompt; the
# same list, with one line per code, is in taxonomy/error_taxonomy.md.

CORRECTION_SYSTEM = """You are an expert openCypher debugger.

## Error Taxonomy
[SYN.1] Invalid variable reference  [SYN.2] Malformed MATCH pattern  [SYN.3] Wrong property access  [SYN.4] Invalid function
[DIR.1] Reversed relationship direction  [DIR.2] Missing direction (use -- instead of -> or <-)
[SCH.1] Wrong node label (hallucinated)  [SCH.2] Wrong relationship type  [SCH.3] Wrong property name  [SCH.4] Missing node label
[ENT.1] Entity name mismatch (surface form vs stored value)  [ENT.2] Case sensitivity error  [ENT.3] Value domain mismatch (full name used where a code/abbreviation is stored)  [ENT.4] Wrong filter property (value is correct but applied to the wrong property name)
[PAT.1] Missing intermediate node in multi-hop  [PAT.2] Wrong pattern topology  [PAT.3] Disconnected patterns  [PAT.4] Over-constrained relationship type in variable-length path (used [:TYPE*N] where [*N] is correct)  [PAT.5] Missing UNION ALL for multi-length path combination
[AGG.1] Missing aggregation function  [AGG.2] Wrong grouping scope  [AGG.3] Missing DISTINCT  [AGG.4] Wrong WITH pipeline  [AGG.5] Relationship-count vs stored-property ambiguity (COUNT(rel) preferred over stored counter)  [AGG.6] Cartesian product from comma-separated MATCH inflating aggregation count
[FIL.1] Wrong comparison operator  [FIL.2] Type mismatch in WHERE  [FIL.3] Wrong property in filter
[RET.1] Wrong projection (wrong properties returned)  [RET.2] Missing/extra DISTINCT  [RET.3] Wrong ORDER BY or LIMIT  [RET.4] Node/edge object vs property mismatch (returned full node when specific property needed, or vice versa)

## Task
1. Identify the primary error category using the taxonomy code.
2. State the root cause in one sentence.
3. Generate the corrected openCypher query.

For [DIR.1] errors: verify the direction against "The relationships:" section in the schema.
For [SCH.*] errors: only use node/relationship/property names that exist in the schema.
For empty-result errors: check relationship types AND directions — both are common causes.

Output format (exactly):
ERROR: [taxonomy code]
CAUSE: [one-line root cause]
FIX:
```cypher
[corrected query]
```"""


def correction_schema_block(schema_text: str, selfloop_note: str) -> str:
    block = "## Graph Database Schema\n" + schema_text
    if selfloop_note:
        block += "\n\n" + selfloop_note
    return block


def build_correction_user(question: str, query: str, error_signal: str) -> str:
    return (
        f"## Question\n{question}\n\n"
        f"## Failed Query\n{query}\n\n"
        f"## Error Signal\n{error_signal}"
    )


EMPTY_RESULT_SIGNAL = (
    "Query executed but returned 0 rows. "
    "Check relationship types and directions against the schema, "
    "filter values (case-sensitive string literals like 'Completed' vs 'completed'), "
    "and property names."
)

EXEC_ERROR_SIGNAL = "Execution error: {error}"


# ── Literal-grounding notes, appended to EMPTY_RESULT_SIGNAL ───────────────────

def literal_note_near_match(value: str, label_desc: str, prop: str,
                            token: str, stored_values: List[str]) -> str:
    return (
        f"Filter value '{value}' does not exist for "
        f"{label_desc}.{prop}. "
        f"Stored values containing '{token}': {stored_values}. "
        f"If one matches the question's intent, "
        f"copy it EXACTLY as stored."
    )


def literal_note_no_match(value: str, label_desc: str, prop: str, token: str) -> str:
    return (
        f"Filter value '{value}' does not exist for "
        f"{label_desc}.{prop}, and nothing similar contains "
        f"'{token}' — the filter may target the wrong property "
        f"or entity type."
    )


def format_literal_notes(notes: List[str]) -> str:
    return "\nLive-database literal check:\n- " + "\n- ".join(notes)
