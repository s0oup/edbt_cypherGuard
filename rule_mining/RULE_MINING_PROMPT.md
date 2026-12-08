# Rule-mining brief

This is the complete brief given to the rule-mining agent; it is the agent's
only input. The agent's output is the rule library in [`../rules/`](../rules/),
which [`validate_rules.py`](validate_rules.py) checks.

The text between the two marker lines is the brief itself. Fill in the
placeholders before use:

| placeholder | what it points to |
|---|---|
| `{ERROR_DATASET}` | the failure set: zero-shot drafts on the train graphs that errored, returned nothing, or returned a different result than the gold query |
| `{N_FAILURES}` | the number of items in `{ERROR_DATASET}` |
| `{BASELINE_MODEL}` | the model that wrote the zero-shot drafts |
| `{N_TRAIN_GRAPHS}`, `{TRAIN_GRAPHS}` | the number and the names of the train graphs |
| `{TRAIN_SCHEMA_DIR}` | the schema text of the train graphs, one `<graph>/schema.txt` each |
| `{TRAIN_SCHEMA_TOKENS}` | every node label, relationship type and property name of the train graphs, comma-separated |
| `{EA_REPORT}` | the zero-shot baseline's execution-accuracy report on those graphs |
| `{OUTPUT_DIR}` | the agent's private output directory |
| `{FORBIDDEN_DIRS}` | directories that hold existing NL-to-Cypher code, prompts or rule libraries, which the agent must not read |

═══════════════════════════ PROMPT BEGINS ═══════════════════════════

You are building an **error-prevention rule library** for a natural-language-to-Cypher system,
by mining the real failures of a bare zero-shot LLM baseline. You work alone, from data. This
prompt is your complete specification.

## 1. Context: how your rules will be consumed

The target system translates one NL question into one Cypher query against a Neo4j property
graph. Every rule body is injected into the drafting LLM's prompt on every question. Each rule
belongs to one of three tiers:

- **`always` tier** — near-universal disciplines where a miss silently corrupts results. These
  rule bodies are concatenated into a static system-prompt prefix. This block should stay tight
  (it is paid on every call).
- **`schema` tier** — rules whose applicability is determined by the graph schema rather than
  the question's phrasing.
- **`nl` tier** — rules that apply when the question's wording shows a recognizable surface
  condition. The rule's one-line `WHEN:` hint names that condition ("asks for a count",
  "compares two named entities", "mentions a time period or year", "asks who/what without
  requesting any attribute", …).

Rule bodies are imperative instructions addressed to the Cypher-writing LLM. Bodies may use
anonymized micro-examples like `(:A)-[:REL]->(:B)` or `n.prop`. Bodies go into prompts verbatim.

## 2. Inputs (read-only)

- **`{ERROR_DATASET}`**
  — {N_FAILURES} failures of the baseline ({BASELINE_MODEL}, zero-shot) on {N_TRAIN_GRAPHS} property graphs. Per item:
  `nl_question`, `gold_cypher`, `pred_cypher`, `outcome` (`EXEC_OK_DIFF` = ran but wrong result
  multiset; `EXEC_OK_EMPTY` = ran, 0 rows, gold non-empty; `EXEC_ERROR` = raised), the executed
  result sample of the wrong prediction (`got_columns`, `got_sample`, `got_n_rows`), the gold
  answer sample (`expected_sample`, `expected_n_rows`), and template metadata
  (`match_category`, `return_pattern_id`).
- **Schemas** of the {N_TRAIN_GRAPHS} graphs:
  `{TRAIN_SCHEMA_DIR}/<graph>/schema.txt` for
  `<graph>` ∈ {TRAIN_GRAPHS}.
- **Aggregate accuracy tables**:
  `{EA_REPORT}`.

Scoring context you may rely on: a prediction is correct iff its executed result **multiset**
equals the gold answer — same rows, same **column count** (extra or missing returned columns are
wrong even when the asked-for values are present), order-insensitive, floats within 1e-6, dates
compared as strings.

## 3. Independence constraint (hard)

Derive everything from the inputs above. Do NOT read any other rule library, prompt file, or
NL-to-Cypher system code in this repository or elsewhere. Specifically forbidden: any path
under `{FORBIDDEN_DIRS}`, or any file named
`*rules*.md` outside your own `{OUTPUT_DIR}`. Do not write outside `{OUTPUT_DIR}`.

## 4. Method (do all of it, and document it)

1. **Read all {N_FAILURES} errors** — every item, not a sample. Use scripts to group and count, then read
   items in each group. The `got_*` vs `expected_*` fields tell you HOW each wrong answer was
   wrong (extra column / empty / wrong values / crash).
2. **Cluster by failure mechanism**, not by graph or by template id. A mechanism = the property
   of the prediction that made it wrong and that an instruction could have prevented.
3. **Quantify each cluster**: count, share of the {N_FAILURES}, 2–4 example qids.
4. **Write one rule per mechanism family.** Merge overlapping mechanisms into one rule when a
   single instruction prevents both. Drop clusters that are one-off accidents unless the failure
   is catastrophic and cheap to prevent.
5. **Assign tiers** by (frequency × harm × detectability): `always` for high-frequency or
   silent-corruption mechanisms; `schema` when applicability depends on the schema (e.g. rules
   that only matter when list-typed or date-typed properties exist); `nl` when a question-surface
   condition identifies the risk.
6. **Generality pass** (§6) and **format lint** (§5) on your drafts.
7. Write `MINING_NOTES.md`: your cluster table (mechanism, count, example qids, → rule ID or
   "dropped: <reason>"), tier rationale, an estimate of what fraction of the {N_FAILURES} errors your
   final library addresses, and your self-check results.

## 5. Output format (exact; a strict parser consumes this)

Produce exactly three files in `{OUTPUT_DIR}`:

**`core_rules.md`** — the `always` tier only. **`text2cypher_rules.md`** — the `nl` and
`schema` tiers. **`MINING_NOTES.md`** — as in §4.7 (free format).

Both rule files use this syntax, and only this syntax, for structure:

```
## § A — <Section Title>

### A1 — <Rule title>
WHEN: <one line — required for every nl rule; documentation-only elsewhere>
GATE: <always|schema|nl — optional; file defaults: core_rules.md → always, text2cypher_rules.md → nl>

<rule body: markdown prose, imperative voice, may span paragraphs>
```

Hard constraints (violations break the parser):
- Section header regex: `^## § <LETTER> — <title>$`; rule header regex: `^### <LETTER><NUM> — <title>$`.
  The dash is the em-dash `—`, not `-`.
- Section letters: consecutive from `A`, at most 8 sections (`A`–`H` only; downstream tooling
  rejects IDs outside `[A-H][0-9]+`). Invent your OWN section taxonomy from your clusters.
- Rule IDs: section letter + integer ≥ 1, **unique across both files together**. A section letter
  may appear in both files, but then its `## §` title must be byte-identical in both.
- `WHEN:` / `GATE:` lines, when present, sit immediately under the `### ` header, before the
  first body line. Body lines must never start with `## § `, `### `, `WHEN:`, or `GATE:`.
- Text before the first `## §` in a file is ignored (you may write a short preamble).

Budget: **12–22 rules total**; `always` tier 4–7 rules; keep each body ≤ ~200 words; every `nl`
rule gets a sharp one-line `WHEN:`.

## 6. Generality requirement (hard)

Rules must transfer to property graphs that do not exist yet. Therefore, in BOTH rule files:

- Never mention these dataset tokens (node labels, relationship types, property names of the
  {N_TRAIN_GRAPHS} training graphs) in any normative text or example:
  {TRAIN_SCHEMA_TOKENS}.
  (Generic words like "name", "date", "year", "country" MAY appear in ordinary prose — e.g.
  "temporal properties such as dates or years" — but never as a concrete `n.<prop>`/label/rel
  token in an example.)
- Never quote any entity name string from the dataset.
- Do not mention the benchmark, the graphs, the baseline model, or file names. A rule must read
  as a timeless instruction about writing Cypher from natural language.
- Use placeholder identifiers in examples: labels `A`/`B`, relationship `REL`/`R1`, properties
  `prop`/`p1`, variables `n`/`m`.
- MINING_NOTES.md is exempt (it is documentation, not injected): cite real qids, quote real
  queries there freely.

## 7. Quality bar

Optimize for: (a) coverage of the observed {N_FAILURES} failures weighted by frequency; (b) precision —
a rule must not push the model to over-apply a transform where it is wrong (state the boundary
conditions in the body); (c) prompt economy — the `always` block is paid on every question.
Prefer a rule that states the *decision procedure* ("decide X by looking at Y; default to Z when
ambiguous") over one that states only a prohibition.

Deliverables checklist before you finish: 3 files in `{OUTPUT_DIR}`; parser constraints of §5
verified against your own files (write a tiny checker script or check by hand, and say which in
MINING_NOTES.md); zero forbidden tokens (§6) in the two rule files; every nl rule has WHEN;
cluster→rule table complete.

═══════════════════════════ PROMPT ENDS ═══════════════════════════
