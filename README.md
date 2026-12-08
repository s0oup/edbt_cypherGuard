# CypherGuard

## Artifacts

| Item in the paper | Location |
|---|---|
| (i) Three-stage pipeline, incl. Schema Fixes and Execution Loop | [`cypherguard/pipeline.py`](cypherguard/pipeline.py) (`draft`, `apply_schema_fixes`, `repair_loop`), [`cypherguard/schema_fixes.py`](cypherguard/schema_fixes.py) |
| (ii) All prompts, incl. the Draft prompt and the rule-mining brief | [`cypherguard/prompts.py`](cypherguard/prompts.py), [`rule_mining/RULE_MINING_PROMPT.md`](rule_mining/RULE_MINING_PROMPT.md) |
| (iii) Mined rule library (14 rules) | [`rules/core_rules.md`](rules/core_rules.md) (A1–A5), [`rules/text2cypher_rules.md`](rules/text2cypher_rules.md) (B1–B3, C1–C6) |
| (iv) 32 error-taxonomy codes | [`taxonomy/error_taxonomy.md`](taxonomy/error_taxonomy.md) |

## Layout

```
cypherguard/
  pipeline.py           CypherGuard class: preparation, Draft, Schema Fixes, Execution Loop
  prompts.py            every prompt sent to the LLM
  schema_fixes.py       the three Schema Fixes (no LLM)
  cypher_utils.py       string helpers for Cypher text
  rules.py              loads rules/
  retriever.py          few-shot exemplar retrieval from case_base/
  llm_client.py         OpenAI and Anthropic clients
  neo4j_adapter.py      Neo4j access with a query timeout
rules/                  (iii) the rule library
rule_mining/            (ii) the rule-mining brief; validate_rules.py checks a library
taxonomy/               (iv) the error codes
case_base/              8,534 question / gold-Cypher pairs from the CypherBench train graphs
```

## Usage

```bash
pip install "openai>=1.0" "anthropic>=0.30" "numpy>=1.24" "tqdm>=4.65" "neo4j>=5.0"
```

```python
from cypherguard import CypherGuard, Neo4jAdapter

db = Neo4jAdapter("bolt://localhost:7687", "neo4j", "<password>").connect()
cg = CypherGuard({"model": "gpt-5.4-mini", "api_key": "sk-...",
                  "schema_path": "my_schema.txt"}, db=db)
print(cg.predict("Which movies did Christopher Nolan direct?"))
```

Embeddings always use OpenAI; for `claude-*` models pass the Anthropic key as
`api_key` and the OpenAI key as `embed_api_key`. The first run embeds the
case base once and caches it in `case_base/train_embeddings.npy`. All options
are in the `CypherGuard` docstring.

The schema file is plain text given to the model as is; relationship
directions are read from its `(:Source)-[:relType]->(:Target)` lines:

```
Node properties:
- **Movie**
  - `name`: STRING (REQUIRED)
- **Person**
  - `name`: STRING (REQUIRED)

The relationships:
(:Movie)-[:directedBy]->(:Person)
```

## Data

`case_base/` is derived from
[CypherBench](https://huggingface.co/datasets/megagonlabs/cypherbench)
(Apache License 2.0).
