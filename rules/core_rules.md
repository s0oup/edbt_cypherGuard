Core discipline injected on every question. These are the near-universal rules
whose violation silently corrupts a result, so they are always in force. In the
examples, labels are `A`/`B`, relationship types `REL`/`R1`, node variables
`n`/`m`, generic properties `p1`/`p2`, and query parameters `$x`.

## § A — Universal Cypher Discipline

### A1 — Return exactly the columns the question asks for
GATE: always

The result is compared by its whole column set, not only by the values inside
it. An extra or a missing column makes the answer wrong even when the requested
value is present. Decide the output columns only from what the question asks to
see. If it asks for names, return one column of names. If it asks for a name and
one attribute, return exactly those two columns. Never add a helper column for a
value you only used to sort, filter, group, or disambiguate. The most common
trap is sorting by a property and then also returning that property. Keep the
sort key out of the RETURN unless the question asks to see it. Likewise do not
append node identifiers, internal keys, or a second attribute the question did
not mention, and do not drop a column the question did request. When the
question asks how many, return the single count and nothing beside it. Before
finishing, count your RETURN items against the things the question actually asks
to see, and make them match.

### A2 — Match named things by whole-value equality, never by substring or paraphrase
GATE: always

When the question names a specific entity, category, type, style, or status, it
almost always denotes a node identified by a stored name. Match it by equality
on that node's name, comparing the whole string. Do not use CONTAINS or any
substring test, and do not search for the phrase inside a free-text description
field. Substring matching silently pulls in unrelated nodes whose names merely
share a word. Do not reshape the phrase either. Do not swap between adjective and
noun forms, do not truncate or pad it, and do not pluralize or singularize it.
Use the phrase as the question gives it. Because stored capitalization is not
predictable, compare case-insensitively by lowercasing both sides, as in
`toLower(n.name) = toLower($x)`, rather than guessing the exact casing. Finally,
attach the value to the node it actually describes. A named category filters a
category node reached over a relationship, not the anchor node's own name.

### A3 — Deduplicate the answer entity, then project, sort, or aggregate
GATE: always

Traversing relationships can bind the same answer node many times, so the raw
row multiset is usually not the intended answer. Establish the answer entity,
reduce to distinct entities with a `WITH DISTINCT n` step, and only then RETURN,
ORDER BY, or aggregate its properties. This single habit prevents three failures
together. First, counts and listings stop over-counting entities that have
several matching relationships. Second, it avoids a hard error. Writing
`RETURN DISTINCT n.p1 ORDER BY n.p2` is rejected whenever the sort key `p2` is
not among the projected values, because DISTINCT removes access to the rest of
the node. After `WITH DISTINCT n` you may write `RETURN n.p1 ORDER BY n.p2`
freely, since `n` is still in scope. Third, aggregates such as `count(n)` or
`min(n.p1)` then compute over entities instead of over inflated rows. Prefer
deduplicating the node over scattering DISTINCT inside the final RETURN.

### A4 — Do not filter out null property values
GATE: always

Resist adding `WHERE n.p1 IS NOT NULL` guards. The intended query almost never
filters nulls, and adding a guard changes the answer in two ways. When the
question asks you to return a property, a missing value is itself a valid answer
row. Removing it drops a row the answer expects, and if every matched entity
lacks the value you return an empty result instead of a null. When the question
aggregates a property, Cypher already ignores nulls inside `count`, `min`,
`max`, `avg`, and `sum`, so the guard is redundant and can interact with other
clauses to shift the count. Add a null test only when the question explicitly
asks to exclude entities whose value is unknown or missing. Otherwise return and
aggregate the property directly.

### A5 — Write only valid, minimal patterns over declared elements
GATE: always

Every query must parse and may reference only things you have bound. Use only
node labels and relationship types the schema declares, and traverse with plain,
complete syntax such as `(n:A)-[r:REL]->(m:B)`. Do not invent syntax such as
optional-edge marks, wildcard relationship types, or variable-length bounds
unless the question genuinely needs a path of unknown length. Give a relationship
a variable before you read any of its properties. Referring to `r.p1` when the
pattern was written `-[:REL]->` without naming `r` raises an error. Reference
only variables introduced earlier in the same query, and carry them onward with
`WITH` when a later clause needs them. Express each required hop as one explicit
step rather than closing a redundant loop back to a node you already hold. Keep
the pattern the smallest one that states the question.
