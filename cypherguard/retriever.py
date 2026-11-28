"""Few-shot exemplar retriever over the CypherBench train split.

The corpus (case_base/train_records.jsonl) holds 8,534 question / gold-Cypher
pairs from the four train graphs (art, biology, soccer, terrorist_attack), none
of which is a test graph. Questions are embedded with text-embedding-3-small;
the embedding cache (case_base/train_embeddings.npy, about 52 MB) is built on
first use and then reused.
"""
import json
from pathlib import Path

import numpy as np


def _embed_all(texts, client, model, batch_size=256):
    vecs = []
    for i in range(0, len(texts), batch_size):
        resp = client.embeddings.create(model=model, input=texts[i:i + batch_size])
        for item in resp.data:
            vecs.append(np.asarray(item.embedding, dtype=np.float32))
    return np.vstack(vecs).astype(np.float32)


class TrainCaseRetriever:
    def __init__(self, case_base_dir, openai_client, embed_model="text-embedding-3-small"):
        case_base_dir = Path(case_base_dir)
        with open(case_base_dir / "train_records.jsonl", encoding="utf-8") as f:
            self.records = [json.loads(line) for line in f]

        emb_path = case_base_dir / "train_embeddings.npy"
        if emb_path.exists():
            embeddings = np.load(emb_path).astype(np.float32)
        else:
            print(f"[cypherguard] embedding {len(self.records)} train questions "
                  f"with {embed_model} (one-time) ...", flush=True)
            embeddings = _embed_all([r.get("Q", "") for r in self.records],
                                    openai_client, embed_model)
            np.save(emb_path, embeddings)
        assert len(self.records) == embeddings.shape[0], "records / embeddings mismatch"

        norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
        self.embeddings_norm = embeddings / np.clip(norms, 1e-8, None)
        self.client = openai_client
        self.embed_model = embed_model

    def _embed(self, text: str) -> np.ndarray:
        resp = self.client.embeddings.create(model=self.embed_model, input=[text])
        v = np.asarray(resp.data[0].embedding, dtype=np.float32)
        return v / max(np.linalg.norm(v), 1e-8)

    def topk(self, question: str, k: int = 3) -> list:
        """The k most similar train records (cosine similarity), most similar first."""
        if k <= 0:
            return []
        sims = self.embeddings_norm @ self._embed(question)
        kk = min(k, len(sims))
        idx = np.argpartition(-sims, kk - 1)[:kk]
        idx = idx[np.argsort(-sims[idx])]
        return [{**self.records[i], "sim": float(sims[i])} for i in idx]
