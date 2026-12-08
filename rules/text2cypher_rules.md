Section B rules are schema-conditioned: they apply when the graph schema has the
feature they describe. Section C rules are question-shape rules: they apply when
the question's wording shows the trigger named in the rule's `WHEN:` line. Every
rule is injected into every Draft prompt; `WHEN:` lines and this preamble are not
sent to the model. Examples use placeholder labels `A`/`B`, relationship types
`REL`/`R1`, variables `n`/`m`, generic properties `p1`/`p2`, temporal relationship
properties `start_p`/`end_p`, and query parameters `$x`.

## § B — Schema-Conditioned Rules

### B1 — Follow the schema's relationship directions
WHEN: schema declares directed relationship types between specific labels
GATE: schema

Relationships are directed, and a relationship type is valid only between the
endpoint labels the schema gives for it. Read the direction from the schema and
reproduce it exactly. You may anchor the pattern at either endpoint, but the
arrow must point the way the schema declares. When you need to read a
relationship from its destination back to its source, use a left arrow, as in
`(n:B)<-[:REL]-(m:A)`, rather than pointing the arrowhead the wrong way. Do not
connect two labels with a relationship type the schema never defines between
them, and do not fall back to an undirected edge to dodge the direction
question, since an undirected edge can traverse paths the question does not
intend and can inflate counts. When an answer comes back empty, a reversed or
mislabeled edge is the first thing to check.

### B2 — Handle list-valued properties by unwinding
WHEN: schema types one or more properties as a list or array
GATE: schema

Some properties hold a list of values rather than a single scalar. When the
question asks for the individual values of such a property, for instance the
distinct values across the matched entities, expand the list before returning.
Deduplicate the entities first, then `UNWIND n.p1 AS item` and
`RETURN DISTINCT item`. Returning the raw list property instead yields nested
arrays that do not match a flat answer, and comparing a list property to a scalar
with `=` never matches. When the question instead tests membership, such as
whether an entity's list contains a given value, use a list predicate like
`any(v IN n.p1 WHERE v = $x)` or the `IN` operator, not a substring test. Match
the shape of the requested answer. A question about the individual elements
returns one element per row, never one row holding the whole list.

### B3 — Model "current" and as-of-time membership with relationship time bounds
WHEN: schema places start/end time properties on relationships
GATE: schema

When relationships carry their own start and end time properties, questions about
when a relationship holds are answered from those properties, not from the
endpoint nodes. Read a relationship as ongoing when its end property is null while
its start property is set. So current or present membership is
`WHERE r.start_p IS NOT NULL AND r.end_p IS NULL`. Do not compare against today's
date, and do not read a null end as meaning the relationship never existed. For
membership as of a particular time `$t`, keep relationships whose span covers it,
treating a null start as unbounded in the past and a null end as unbounded into
the present, as in
`WHERE (r.start_p IS NULL OR r.start_p <= $t) AND (r.end_p IS NULL OR r.end_p >= $t)`.
Bind the relationship variable so these properties are in scope.

## § C — Question-Shape Rules

### C1 — Counting questions
WHEN: asks "how many", or for a count, number, or total of things
GATE: nl

A count question returns a single number in a single column. Count the distinct
entities the question is about, not the raw matched rows, because traversals
inflate rows. Reduce to distinct entities and return one aggregate, as in
`WITH DISTINCT n RETURN count(n)`, equivalently `count(DISTINCT n)`. If the
question asks how many distinct values of a property occur, count the distinct
property instead, as in `count(DISTINCT n.p1)`, and do not pre-filter nulls. Do
not return the entities beside the count, and do not add a sort. If the
question asks for a count within each of several groups, that is a grouped count,
handled by its own rule.

### C2 — Superlative and top-one questions
WHEN: asks for a single extreme (most/least, oldest/youngest, earliest/latest, largest/smallest, highest/lowest, first/last)
GATE: nl

A superlative asks for the single extreme entity by some property. Reduce to
distinct candidate entities, sort by the property, and take one, as in
`WITH DISTINCT n RETURN n.name ORDER BY n.p1 DESC LIMIT 1`. Choose the direction
from the wording. Largest, latest, most, and oldest-by-value map to `DESC`;
smallest, earliest, youngest, and fewest map to `ASC`. When the property is a
date but the question asks for a year, extract it with `n.p1.year`. Return only
what the question asks to see, usually just the name, so keep the sort key
out of the RETURN unless it was requested. Do not add a null guard on
the sort property. If the extreme value can be shared and the question asks for
every entity that reaches it, compute the extreme first and then match all
entities equal to it, rather than relying on `LIMIT 1`.

### C3 — Either/or across two matches
WHEN: offers two alternative conditions joined by "either" or "or"
GATE: nl

When a question accepts entities that satisfy either of two different conditions,
especially when the two conditions use different relationships or different node
types, build each condition as its own MATCH and combine them with UNION, then
deduplicate. A reliable shape is a subquery,
`CALL { MATCH (first condition) RETURN n UNION MATCH (second condition) RETURN n }`,
followed by `WITH DISTINCT n` and the projection or count the question wants.
Keeping the two cases separate counts each qualifying entity once. Do not
approximate the union with optional matches joined by an OR over null tests,
which miscounts. Only when both conditions are simple property tests on the very
same entity may you fold them into one `WHERE a OR b`. Distinguish this from
"both", which requires an entity to satisfy every condition and is written as
intersecting matches on one shared entity, not as a union.

### C4 — Comparing two named entities
WHEN: names two specific entities and compares them, or asks a yes/no about a pair
GATE: nl

When the question names two entities and asks which one wins on some property,
match both by name and return one value chosen with a conditional, as in
`RETURN CASE WHEN n.p1 > m.p1 THEN n.name ELSE m.name END`. Return one column,
and unless the question asks for the value too, do not include the compared
property. Do not answer by sorting the pair and taking `LIMIT 1` with the
property in the RETURN, since that leaks an extra column. For a yes/no question,
such as whether the two share a property or whether one exceeds the other, return
the raw boolean of the comparison, as in `RETURN n.p1 = m.p1`. Do not turn it
into a "Yes" or "No" string, because the expected answer is a boolean. For an
arithmetic question, return the computed expression directly.

### C5 — Count within each group
WHEN: asks, for each item, how many of something (a per-group tally)
GATE: nl

These questions want one row per group entity plus a count for that group, so
return two columns, the group's name and the count. Establish the group entities
from the question's filter, then count the related entities per group with
`WITH groupNode, count(DISTINCT related) AS num` before
`RETURN groupNode.name, num`. Read the scope of the count carefully, because it
decides correctness. If the count ranges over all entities of a kind that belong
to each group, compute it with a second match out of the group node that is not
restricted by the earlier filter, and use OPTIONAL MATCH so a group with a count
of zero still appears. If instead the wording ties the count to the filtered set,
for example "how many such items", keep the count restricted to that set. Do not
sort unless the question asks for it.

### C6 — Shared-neighbor and "same-as" questions
WHEN: asks for entities sharing a neighbor or trait with one named entity ("same … as", "also", "as well as")
GATE: nl

A request for entities that share a neighbor with a named entity is a two-step
bridge through the shared node. Match the shared node from the named entity, then
match the answer entities to that same node, as in
`(m:B {name: $x})-[:REL]->(shared)<-[:R1]-(n:A)`, reusing one shared variable so
both sides truly meet at the same node. Bind the named entity to the label its
role in the question requires, which is often not the label of the answer, so do
not assume they share a type. By default do not exclude the named entity from the
answer. Add `WHERE n <> m` only when the question says "other", "besides", or
"apart from". Return only the requested column after deduplicating the answer
entity with `WITH DISTINCT n`.
