"""Contract RAG: clause parsing + hybrid retrieval (BM25 + TF-IDF cosine, fused by reciprocal rank).

Contracts break tutorial-RAG assumptions (the meaning lives in the section structure and in
negations), so we chunk **by clause** (one chunk = one `## Clause C-xx - Title` section) and keep the
clause id as the citation key. Everything is plain Python: no model download, fully reproducible.
A dense encoder (e.g. BAAI/bge) can be fused in as a third ranker; that is future work (see report).
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ..config import DEFAULT_CONTRACT_PATH

_CLAUSE_RE = re.compile(r"^##\s+Clause\s+(?P<id>[A-Z]+-\d+)\s*[-–—:]\s*(?P<title>.+?)\s*$", re.M)
_STOP = set("a an the of to in on at by for with and or is are be as it its this that these those from when only not any "
            "shall must may can will than then there their they them which who whom whose into upon per".split())


@dataclass(frozen=True)
class Clause:
    clause_id: str
    title: str
    text: str

    @property
    def full(self) -> str:
        return f"{self.title}. {self.text}"


@dataclass(frozen=True)
class Hit:
    clause: Clause
    score: float        # fused (RRF) score
    similarity: float   # TF-IDF cosine in [0,1], used for the acceptance threshold
    bm25: float
    rank: int


def parse_clauses(markdown: str) -> list[Clause]:
    matches = list(_CLAUSE_RE.finditer(markdown))
    out = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(markdown)
        body = markdown[m.end():end].strip()
        out.append(Clause(clause_id=m["id"], title=m["title"].strip(), text=re.sub(r"\s+", " ", body)))
    return out


def _stem(w: str) -> str:
    for suf in ("ings", "ing", "edly", "ed", "es", "s", "ly"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def tokenize(text: str) -> list[str]:
    toks = re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))
    return [_stem(t) for t in toks if t not in _STOP]


class ContractIndex:
    """In-memory clause index. `ids()` is the authoritative set of citable clause ids."""

    def __init__(self, clauses: list[Clause], k1: float = 1.5, b: float = 0.75):
        if not clauses:
            raise ValueError("contract contains no clauses (expected '## Clause C-xx - Title' headings)")
        self.clauses = clauses
        self.k1, self.b = k1, b
        self._docs = [tokenize(c.full) for c in clauses]
        self._avgdl = sum(len(d) for d in self._docs) / len(self._docs)
        n = len(self._docs)
        df: Counter = Counter()
        for d in self._docs:
            df.update(set(d))
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self._tfidf = [self._vec(d) for d in self._docs]

    @classmethod
    def from_file(cls, path: Path = DEFAULT_CONTRACT_PATH) -> "ContractIndex":
        return cls(parse_clauses(Path(path).read_text(encoding="utf-8")))

    def ids(self) -> set[str]:
        return {c.clause_id for c in self.clauses}

    def get(self, clause_id: str) -> Optional[Clause]:
        return next((c for c in self.clauses if c.clause_id == clause_id), None)

    # -- scoring ------------------------------------------------------------------------
    def _vec(self, toks: list[str]) -> dict[str, float]:
        tf = Counter(toks)
        v = {t: (1 + math.log(c)) * self._idf.get(t, math.log(1 + (len(self.clauses) + 0.5) / 0.5)) for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    def _bm25(self, q: list[str], di: int) -> float:
        d = self._docs[di]
        tf = Counter(d)
        s = 0.0
        for t in set(q):
            if t not in tf:
                continue
            f = tf[t]
            s += self._idf.get(t, 0.0) * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * len(d) / self._avgdl))
        return s

    def search(self, query: str, k: int = 3) -> list[Hit]:
        q = tokenize(query)
        if not q:
            return []
        qv = self._vec(q)
        bm = [self._bm25(q, i) for i in range(len(self.clauses))]
        cos = [sum(w * dv.get(t, 0.0) for t, w in qv.items()) for dv in self._tfidf]
        rb = _ranks(bm)
        rc = _ranks(cos)
        rrf = [1 / (60 + rb[i]) + 1 / (60 + rc[i]) for i in range(len(self.clauses))]
        order = sorted(range(len(self.clauses)), key=lambda i: (-rrf[i], -cos[i], self.clauses[i].clause_id))
        return [Hit(self.clauses[i], rrf[i], max(0.0, min(1.0, cos[i])), bm[i], r + 1) for r, i in enumerate(order[:k])]


def _ranks(scores: list[float]) -> list[int]:
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    r = [0] * len(scores)
    for pos, i in enumerate(order, start=1):
        r[i] = pos
    return r
