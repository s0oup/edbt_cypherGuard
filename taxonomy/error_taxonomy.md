# CypherGuard error taxonomy: 8 families, 32 fine-grained codes

The tier-2 correction call of the Execution Loop lists all 32 codes and asks the
model to name one (`ERROR: [code]`), state the root cause in one sentence, and
then write the corrected query. The named code also drives a stopping rule: if
the model gives the same code twice in a row, the loop stops and keeps the newest
rewrite.

The exact text the model sees is `CORRECTION_SYSTEM` in
[`cypherguard/prompts.py`](../cypherguard/prompts.py). The descriptions below are
copied from it word for word.

## Families

| Family | Prefix | Codes | Failure mode | Primarily guarded by |
|---|---|---:|---|---|
| Syntax | `SYN` | 4 | unparsable Cypher | taxonomy fix |
| Direction | `DIR` | 2 | edge traversed backwards | self-loop gate; exec reversal |
| Schema | `SCH` | 4 | label/type absent from schema | Schema Fixes |
| Entity | `ENT` | 4 | literal ≠ stored value | literal grounding |
| Pattern | `PAT` | 5 | wrong path shape; a hop is missing | rule library |
| Aggregation | `AGG` | 6 | misuse inflates rows | rule library |
| Filter | `FIL` | 3 | wrong predicate or operator | rule library |
| Return | `RET` | 4 | spurious projection / order / limit | rule library |

## All 32 codes

| Code | Description |
|---|---|
| `SYN.1` | Invalid variable reference |
| `SYN.2` | Malformed MATCH pattern |
| `SYN.3` | Wrong property access |
| `SYN.4` | Invalid function |
| `DIR.1` | Reversed relationship direction |
| `DIR.2` | Missing direction (use -- instead of -> or <-) |
| `SCH.1` | Wrong node label (hallucinated) |
| `SCH.2` | Wrong relationship type |
| `SCH.3` | Wrong property name |
| `SCH.4` | Missing node label |
| `ENT.1` | Entity name mismatch (surface form vs stored value) |
| `ENT.2` | Case sensitivity error |
| `ENT.3` | Value domain mismatch (full name used where a code/abbreviation is stored) |
| `ENT.4` | Wrong filter property (value is correct but applied to the wrong property name) |
| `PAT.1` | Missing intermediate node in multi-hop |
| `PAT.2` | Wrong pattern topology |
| `PAT.3` | Disconnected patterns |
| `PAT.4` | Over-constrained relationship type in variable-length path (used [:TYPE*N] where [*N] is correct) |
| `PAT.5` | Missing UNION ALL for multi-length path combination |
| `AGG.1` | Missing aggregation function |
| `AGG.2` | Wrong grouping scope |
| `AGG.3` | Missing DISTINCT |
| `AGG.4` | Wrong WITH pipeline |
| `AGG.5` | Relationship-count vs stored-property ambiguity (COUNT(rel) preferred over stored counter) |
| `AGG.6` | Cartesian product from comma-separated MATCH inflating aggregation count |
| `FIL.1` | Wrong comparison operator |
| `FIL.2` | Type mismatch in WHERE |
| `FIL.3` | Wrong property in filter |
| `RET.1` | Wrong projection (wrong properties returned) |
| `RET.2` | Missing/extra DISTINCT |
| `RET.3` | Wrong ORDER BY or LIMIT |
| `RET.4` | Node/edge object vs property mismatch (returned full node when specific property needed, or vice versa) |
