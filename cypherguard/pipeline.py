"""CypherGuard: the three-stage pipeline of the paper (Section 3, Algorithms 1-2).

    Stage 1  Draft            draft()               one LLM call
    Stage 2  Schema Fixes     apply_schema_fixes()  FixRelTypes, AlignDirections,
                                                    RedirectSelfLoops (no LLM)
    Stage 3  Execution Loop   repair_loop()         tier 1: reverse all arrows;
                                                    literal grounding: probe_literals();
                                                    tier 2: taxonomy_correct(), at most
                                                    `max_repair_iterations` LLM calls

Preparation done once per graph in __init__: parse the schema, measure the
storage reciprocity of self-loop relationship types on the database, assemble
the static prompt prefix (output discipline + rule library + reciprocity note),
and load the few-shot retriever.
"""
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from tqdm import tqdm

from . import prompts
from .cypher_utils import (extract_literal_bindings, parse_schema_edges,
                           parse_taxonomy_response, reverse_directions, strip_codefence)
from .llm_client import is_anthropic_model, make_chat_client, MIN_CACHEABLE_CHARS
from .retriever import TrainCaseRetriever
from .rules import load_rules, split_core_and_question_shape
from .schema_fixes import (align_directions, find_undeclared_rel_types, fix_rel_types,
                           redirect_self_loops)

RELEASE_ROOT = Path(__file__).resolve().parent.parent


class CypherGuard:
    """Natural-language question -> Cypher query for one graph.

    `config` keys (only the first three are required):
        model, api_key, schema_path
        base_url                    chat endpoint (default: provider default)
        embed_api_key, embed_base_url   OpenAI credentials for embeddings, needed
                                    when the chat model is Claude
        rules_dir                   default: <release>/rules
        case_base_dir               default: <release>/case_base
        few_shot_k = 3              retrieved train exemplars (0 = none)
        shape_k = 3                 shape exemplars
        use_shape_exemplars = True
        use_rules = True
        use_exec_loop = True
        use_literal_grounding = True
        max_repair_iterations = 3   loop budget L
        reciprocity_threshold = 0.9
        query_timeout = 15          seconds, for every database call
        max_workers = 10            parallel questions in predict_batch
        claude_max_tokens = 4096
        prompt_cache = True         Anthropic prompt caching (cost only)

    `db` is any object with `query(cypher, timeout) -> (rows, error)`, e.g. a
    connected Neo4jAdapter. Without a database the Execution Loop is skipped.
    """

    def __init__(self, config, db=None):
        self.model = config["model"]
        self.api_key = config["api_key"]
        self.base_url = config.get("base_url") or None
        self.max_tokens = int(config.get("claude_max_tokens", 4096))
        self.prompt_cache = bool(config.get("prompt_cache", True))
        self.max_workers = int(config.get("max_workers", 10))
        self.query_timeout = int(config.get("query_timeout", 15))
        self.few_shot_k = int(config.get("few_shot_k", 3))
        self.shape_k = int(config.get("shape_k", 3))
        self.use_shape_exemplars = bool(config.get("use_shape_exemplars", True))
        self.use_exec_loop = bool(config.get("use_exec_loop", True))
        self.use_literal_grounding = bool(config.get("use_literal_grounding", True))
        self.max_repair_iterations = int(config.get("max_repair_iterations", 3))
        self.reciprocity_threshold = float(config.get("reciprocity_threshold", 0.9))
        self.db = db

        with open(config["schema_path"], "r", encoding="utf-8-sig") as f:
            self.schema_text = f.read()

        edges = parse_schema_edges(self.schema_text)
        self._declared_rels = {rel.upper() for _, rel, _ in edges}
        self._direction_map = {}
        self._pair_rels = {}
        for src, rel, tgt in edges:
            self._direction_map.setdefault(rel.upper(), []).append((src.upper(), tgt.upper()))
            self._pair_rels.setdefault((src, tgt), []).append(rel)
            self._pair_rels.setdefault((tgt, src), []).append(rel)
        self._selfloop_rels = sorted({rel for src, rel, tgt in edges if src.upper() == tgt.upper()})

        self._reciprocal, self._one_way = [], []
        if self.db is not None and self._selfloop_rels:
            self._measure_reciprocity()
        unclassified = [r for r in self._selfloop_rels
                        if r not in set(self._reciprocal) | set(self._one_way)]
        selfloop_note = prompts.format_selfloop_note(
            self._selfloop_rels, self._reciprocal, self._one_way,
            add_default_line=bool(unclassified) or self.db is None)

        rules = {}
        if config.get("use_rules", True):
            rules = load_rules(str(config.get("rules_dir") or RELEASE_ROOT / "rules"))
        core_rules, shape_rules = split_core_and_question_shape(rules)
        self._static_prefix = prompts.build_static_prefix(core_rules, selfloop_note, shape_rules)
        self._correction_schema = prompts.correction_schema_block(self.schema_text, selfloop_note)
        self._split_system_prompt = (self.prompt_cache and is_anthropic_model(self.model)
                                     and len(self._static_prefix) >= MIN_CACHEABLE_CHARS)

        self._retriever = None
        if self.few_shot_k > 0:
            from openai import OpenAI
            embed_client = OpenAI(api_key=config.get("embed_api_key") or self.api_key,
                                  base_url=config.get("embed_base_url") or self.base_url)
            self._retriever = TrainCaseRetriever(
                config.get("case_base_dir") or RELEASE_ROOT / "case_base", embed_client)

        self.client = make_chat_client(self.api_key, self.base_url, self.model,
                                       max_tokens=self.max_tokens, prompt_cache=self.prompt_cache)

    # ── Preparation: storage reciprocity of self-loop types ─────────────────

    def _measure_reciprocity(self):
        """Fraction of each self-loop type's edges that are also stored in the
        reverse direction. >= threshold: reciprocal (rewritten by
        RedirectSelfLoops); <= 0.1: one-way (prompt note only)."""
        ratios = {}
        for rel in self._selfloop_rels:
            try:
                rows, err = self.db.query(f"MATCH ()-[r:`{rel}`]->() RETURN count(r) AS n",
                                          timeout=self.query_timeout)
                if err or not rows:
                    continue
                total = list(rows[0].values())[0]
                if not total:
                    continue
                rows, err = self.db.query(
                    f"MATCH (a)-[:`{rel}`]->(b) WHERE EXISTS {{ MATCH (b)-[:`{rel}`]->(a) }} "
                    f"RETURN count(*) AS n", timeout=self.query_timeout)
                if err:  # Neo4j < 4.4 has no EXISTS subquery
                    rows, err = self.db.query(
                        f"MATCH (a)-[:`{rel}`]->(b) WHERE (b)-[:`{rel}`]->(a) "
                        f"RETURN count(*) AS n", timeout=self.query_timeout)
                if err or not rows:
                    continue
                ratios[rel] = list(rows[0].values())[0] / total
            except Exception as exc:
                print(f"[cypherguard] reciprocity probe failed for {rel}: {exc}", file=sys.stderr)
        self._reciprocal = sorted(r for r, x in ratios.items() if x >= self.reciprocity_threshold)
        self._one_way = sorted(r for r, x in ratios.items()
                               if x < self.reciprocity_threshold and x <= 0.1)
        print(f"[cypherguard] reciprocity={ratios} reciprocal={self._reciprocal} "
              f"one_way={self._one_way}", file=sys.stderr)

    # ── Stage 1: Draft ───────────────────────────────────────────────────────

    def _per_question_block(self, question):
        block = ""
        if self._retriever is not None:
            try:
                block = prompts.format_fewshot_block(self._retriever.topk(question, k=self.few_shot_k))
            except Exception as e:
                print(f"[cypherguard] few-shot retrieval failed: {e}", file=sys.stderr)
        if not self.use_shape_exemplars:
            return block
        try:
            shapes = prompts.format_shape_block(
                prompts.select_shape_exemplars(question, k=self.shape_k))
        except Exception as e:
            print(f"[cypherguard] shape exemplar selection failed: {e}", file=sys.stderr)
            shapes = ""
        if not shapes:
            return block
        return block + "\n\n" + shapes if block else shapes

    def build_draft_messages(self, question):
        per_question = self._per_question_block(question)
        user = {"role": "user",
                "content": prompts.DRAFT_PROMPT.format(schema=self.schema_text,
                                                       question=question.strip())}
        if not per_question:
            return [{"role": "system", "content": self._static_prefix}, user]
        if self._split_system_prompt:
            # Same text as the joined form below, sent as two blocks so that the
            # static part can be cached by Anthropic.
            return [{"role": "system", "content": self._static_prefix.lstrip()},
                    {"role": "system", "content": per_question.rstrip()},
                    user]
        return [{"role": "system",
                 "content": (self._static_prefix + "\n\n" + per_question).strip()},
                user]

    def draft(self, question):
        messages = self.build_draft_messages(question)
        for _ in range(3):
            try:
                resp = self.client.chat.completions.create(
                    model=self.model, messages=messages, temperature=0.0, timeout=30)
                return strip_codefence(resp.choices[0].message.content)
            except Exception:
                time.sleep(1)
        return ""

    # ── Stage 2: Schema Fixes ────────────────────────────────────────────────

    def _fix_rel_types(self, query):
        if not query:
            return query
        undeclared = find_undeclared_rel_types(query, self._declared_rels)
        return fix_rel_types(query, undeclared, self._pair_rels) if undeclared else query

    def _redirect_self_loops(self, query, question):
        if not self._reciprocal:
            return query
        return redirect_self_loops(query, self._reciprocal, question)

    def apply_schema_fixes(self, question, query):
        query = self._fix_rel_types(query)
        query = align_directions(query, self._direction_map)
        return self._redirect_self_loops(query, question)

    # ── Stage 3: Execution Loop ──────────────────────────────────────────────

    def _try_reversed(self, query):
        """Tier 1: reverse every arrow; keep the result only if it returns rows."""
        flipped = reverse_directions(query)
        if flipped == query:
            return None
        try:
            rows, _ = self.db.query(flipped, timeout=self.query_timeout)
            if rows:
                return flipped
        except Exception:
            pass
        return None

    def probe_literals(self, query):
        """Literal grounding. For up to 3 (label, property, value) bindings: one
        exact-match probe; if it misses, one probe for stored values that contain
        the literal's longest token. Returns notes for the correction prompt."""
        if not self.db or not query:
            return []
        notes = []
        try:
            for label, prop, value in extract_literal_bindings(query)[:3]:
                try:
                    match = f"MATCH (n:`{label}`)" if label else "MATCH (n)"
                    esc = value.replace("\\", "\\\\").replace("'", "\\'")
                    rows, err = self.db.query(
                        f"{match} WHERE n.`{prop}` = '{esc}' RETURN 1 LIMIT 1",
                        timeout=self.query_timeout)
                    if err or rows:
                        continue
                    long_tokens = [t for t in re.findall(r'\w+', value) if len(t) >= 3]
                    token = max(long_tokens, key=len) if long_tokens else value
                    esc_token = token.replace("\\", "\\\\").replace("'", "\\'")
                    label_desc = label if label else "any label"
                    rows, err = self.db.query(
                        f"{match} WHERE toLower(toString(n.`{prop}`)) "
                        f"CONTAINS toLower('{esc_token}') "
                        f"RETURN DISTINCT n.`{prop}` AS v LIMIT 3",
                        timeout=self.query_timeout)
                    if rows and not err:
                        stored = [str(r.get("v", "")) for r in rows if r.get("v") is not None]
                        if stored:
                            notes.append(prompts.literal_note_near_match(
                                value, label_desc, prop, token, stored))
                            continue
                    notes.append(prompts.literal_note_no_match(value, label_desc, prop, token))
                except Exception:
                    continue
        except Exception:
            return []
        return notes

    def taxonomy_correct(self, question, query, error_signal):
        """Tier 2: one LLM call that names a taxonomy code and rewrites the query.
        The rewrite goes through FixRelTypes and RedirectSelfLoops again."""
        messages = [
            {"role": "system", "content": self._correction_schema},
            {"role": "system", "content": prompts.CORRECTION_SYSTEM},
            {"role": "user", "content": prompts.build_correction_user(question, query, error_signal)},
        ]
        for _ in range(2):
            try:
                resp = self.client.chat.completions.create(
                    model=self.model, messages=messages, temperature=0.0, timeout=30)
                code, corrected = parse_taxonomy_response(resp.choices[0].message.content)
                if corrected:
                    corrected = self._redirect_self_loops(self._fix_rel_types(corrected), question)
                return code, corrected
            except Exception:
                time.sleep(1)
        return None, None

    def repair_loop(self, question, query):
        """Algorithm 2. Runs only while the query errors or returns no rows."""
        seen = {query}
        prev_code = None
        for _ in range(self.max_repair_iterations):
            rows, error = self.db.query(query, timeout=self.query_timeout)
            if rows:
                return query
            if rows is not None:  # executed, 0 rows
                flipped = self._try_reversed(query)
                if flipped:
                    return flipped
                signal = prompts.EMPTY_RESULT_SIGNAL
                if self.use_literal_grounding:
                    notes = self.probe_literals(query)
                    if notes:
                        signal += prompts.format_literal_notes(notes)
            else:
                signal = prompts.EXEC_ERROR_SIGNAL.format(error=error)

            code, corrected = self.taxonomy_correct(question, query, signal)
            if not corrected or corrected == query or corrected in seen:
                return query  # no-change and ping-pong stopping rules
            seen.add(corrected)
            if code is not None and code == prev_code:
                return corrected  # same diagnosis twice: keep the newest rewrite
            prev_code = code
            query = corrected
        return query

    # ── End to end ───────────────────────────────────────────────────────────

    def predict(self, question):
        query = self.draft(question)
        if not query:
            return ""
        query = self.apply_schema_fixes(question, query)
        if self.use_exec_loop and self.db is not None:
            query = self.repair_loop(question, query)
        return query

    def predict_batch(self, items, question_field="nl_question", output_field="pred_cypher"):
        """Copy each item and add `output_field`; items keep their input order."""
        def process(item):
            out = dict(item)
            question = item.get(question_field, "")
            if question:
                out[output_field] = self.predict(question)
            return out

        results = [None] * len(items)
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = {pool.submit(process, it): i for i, it in enumerate(items)}
            for f in tqdm(as_completed(futures), total=len(futures), desc="CypherGuard"):
                results[futures[f]] = f.result()
        return results
