"""Baseline Thai HR RAG chatbot (the system under test).

Retriever : BM25 over policy sections (PyThaiNLP newmm tokens)
Answerer  : offline = extractive (best-matching clauses inside the retrieved sections)
            llm     = generate an answer grounded only in the retrieved context
"""
from __future__ import annotations

import math
from collections import Counter

from grapheval.corpus import Corpus
from grapheval.thai import tokenize


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = docs
        self.N = len(docs)
        self.avgdl = sum(len(d) for d in docs) / max(1, self.N)
        df = Counter(t for d in docs for t in set(d))
        self.idf = {t: math.log(1 + (self.N - n + 0.5) / (n + 0.5)) for t, n in df.items()}
        self.tf = [Counter(d) for d in docs]
        self.len = [len(d) for d in docs]

    def score(self, query: list[str], i: int) -> float:
        s, tf, dl = 0.0, self.tf[i], self.len[i]
        for t in query:
            if t not in tf:
                continue
            f = tf[t]
            s += self.idf.get(t, 0.0) * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
        return s

    def scores(self, query: list[str]) -> list[float]:
        return [self.score(query, i) for i in range(self.N)]


ANSWER_PROMPT = """คุณคือ HR Chatbot ของบริษัท ตอบคำถามพนักงานเป็นภาษาไทยโดยใช้เฉพาะข้อมูลในเอกสารด้านล่างเท่านั้น
ถ้าข้อมูลไม่พอให้ตอบว่า "ไม่พบข้อมูลในระเบียบ" ห้ามเดา ตอบให้ครบทุกส่วนของคำถาม กระชับ และระบุตัวเลข/เอกสาร/ผู้อนุมัติให้ชัดเจน

เอกสารที่เกี่ยวข้อง:
{context}

คำถาม: {question}
คำตอบ:"""


class RagChatbot:
    def __init__(self, corpus: Corpus, top_k: int = 3, answer_clauses: int = 2, llm=None):
        self.corpus, self.top_k, self.answer_clauses, self.llm = corpus, top_k, answer_clauses, llm
        self.sec_ids = list(corpus.sections)
        self.sec_bm25 = BM25([tokenize(self._sec_text(s)) for s in self.sec_ids])
        self.cl_ids = list(corpus.clauses)
        self.cl_index = {c: i for i, c in enumerate(self.cl_ids)}
        self.cl_bm25 = BM25([tokenize(corpus.clauses[c].text) for c in self.cl_ids])

    def _sec_text(self, sid: str) -> str:
        s = self.corpus.sections[sid]
        return f"{self.corpus.docs[s.doc_id].title} {s.title}\n{s.text}"

    @property
    def mode(self) -> str:
        return f"llm:{self.llm.model}" if (self.llm is not None and self.llm.enabled) else "extractive"

    def retrieve(self, question: str, k: int | None = None) -> list[tuple[str, float]]:
        q = tokenize(question)
        sc = self.sec_bm25.scores(q)
        order = sorted(range(len(sc)), key=lambda i: -sc[i])[: (k or self.top_k)]
        return [(self.sec_ids[i], round(sc[i], 3)) for i in order]

    def answer(self, question: str, **_context) -> dict:
        """`_context` (e.g. emp_id for personal questions) is ignored: this prototype only knows the documents."""
        hits = self.retrieve(question)
        if self.llm is not None and self.llm.enabled:
            ctx = "\n\n".join(
                f"[{self.corpus.docs[self.corpus.sections[s].doc_id].title} — {self.corpus.sections[s].title}]\n"
                f"{self.corpus.sections[s].text}" for s, _ in hits)
            text = self.llm.complete(ANSWER_PROMPT.format(context=ctx, question=question)).strip()
            return {"answer": text, "retrieved": [s for s, _ in hits], "selected_clauses": [], "mode": self.mode}
        q = tokenize(question)
        rank_bonus = {s: (self.top_k - r) * 0.15 for r, (s, _) in enumerate(hits)}
        pool = [(c.id, self.cl_bm25.score(q, self.cl_index[c.id]) * (1 + rank_bonus[s]))
                for s, _ in hits for c in self.corpus.sections[s].clauses]
        pool.sort(key=lambda x: -x[1])
        chosen = [cid for cid, sc in pool[: self.answer_clauses] if sc > 0] or [cid for cid, _ in pool[:1]]
        parts = []
        for cid in chosen:
            d = self.corpus.doc_of(cid)
            parts.append(f"{self.corpus.clauses[cid].text} (ตาม{d.title} ข้อ {cid.split('#')[1]})")
        return {"answer": " / ".join(parts), "retrieved": [s for s, _ in hits], "selected_clauses": chosen,
                "mode": self.mode}
