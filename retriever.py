"""检索：向量检索、BM25 关键词检索、两者用 RRF 融合的混合检索。

为什么要混合：向量检索擅长"意思相近"（问"CPU 怎么分配给进程"能找到"进程调度"），
但对专有名词、缩写、编号不敏感（"PCB""LRU""银行家算法"）；BM25 正好相反。
"""
import json
import math
import re
from collections import Counter

import config
from ingest import index_dir

TOKEN_RE = re.compile(r"[a-zA-Z]+|\d+|[一-龥]")


def tokenize(text):
    """中文用字级 bigram，英文和数字按词。不依赖 jieba，效果对课程资料够用。"""
    units = TOKEN_RE.findall(text.lower())
    tokens = [u for u in units if not "一" <= u <= "龥"]
    han = [u for u in units if "一" <= u <= "龥"]
    tokens += [han[i] + han[i + 1] for i in range(len(han) - 1)]
    return tokens


class BM25:
    def __init__(self, docs, k1=1.5, b=0.75):
        self.k1, self.b = k1, b
        self.doc_tokens = [Counter(tokenize(d)) for d in docs]
        self.doc_len = [sum(t.values()) for t in self.doc_tokens]
        self.avg_len = sum(self.doc_len) / max(len(docs), 1)
        df = Counter(tok for t in self.doc_tokens for tok in t)
        n = len(docs)
        self.idf = {tok: math.log(1 + (n - f + 0.5) / (f + 0.5)) for tok, f in df.items()}

    def scores(self, query):
        q = tokenize(query)
        result = []
        for tf, dl in zip(self.doc_tokens, self.doc_len):
            s = 0.0
            for tok in q:
                if tok in tf:
                    f = tf[tok]
                    s += self.idf[tok] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avg_len))
            result.append(s)
        return result


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb + 1e-9)


def rrf(rank_lists, k=60):
    """Reciprocal Rank Fusion：score = Σ 1/(k + rank)。只看名次不看分数，两路分数量纲不同也能融合。"""
    fused = Counter()
    for ranks in rank_lists:
        for rank, idx in enumerate(ranks):
            fused[idx] += 1 / (k + rank + 1)
    return [idx for idx, _ in fused.most_common()]


class Retriever:
    def __init__(self, strategy=config.CHUNK_STRATEGY, size=config.CHUNK_SIZE, need_vectors=True):
        folder = index_dir(strategy, size)
        with open(folder / "chunks.jsonl", encoding="utf-8") as f:
            self.chunks = [json.loads(line) for line in f]
        self.bm25 = BM25([c["text"] for c in self.chunks])
        self.vectors = None
        if need_vectors:
            self.vectors = json.loads((folder / "vectors.json").read_text(encoding="utf-8"))

    def search(self, query, top_k=config.TOP_K, mode=config.RETRIEVE_MODE, candidates=20,
               query_vector=None, rerank=None):
        """返回 (命中的 chunk 列表, 最高向量相似度)。相似度用于判断是否拒答。
        query_vector：评测时预先批量算好问题向量传进来，避免重复调接口。
        rerank：None 用 config.RERANK_ENABLED；True/False 强制开关精排。"""
        bm25_scores = self.bm25.scores(query)
        bm25_rank = sorted(range(len(self.chunks)), key=lambda i: -bm25_scores[i])[:candidates]
        if mode == "bm25":
            order, best_sim = bm25_rank, None
        else:
            if query_vector is None:
                from llm import embed
                query_vector = embed([query])[0]
            sims = [cosine(query_vector, v) for v in self.vectors]
            vec_rank = sorted(range(len(self.chunks)), key=lambda i: -sims[i])[:candidates]
            best_sim = sims[vec_rank[0]]
            order = vec_rank if mode == "vector" else rrf([vec_rank, bm25_rank])

        if rerank is None:
            rerank = config.RERANK_ENABLED
        if rerank:
            order = self._rerank(query, order, top_k)
        return [self.chunks[i] for i in order[:top_k]], best_sim

    def _rerank(self, query, order, top_k):
        """对召回候选用 cross-encoder 重排，返回按相关度排序的 chunk 下标。"""
        from llm import rerank as rerank_fn
        docs = [self.chunks[i]["text"] for i in order]
        results = rerank_fn(query, docs, top_n=top_k)  # 已按 relevance_score 降序
        return [order[r["index"]] for r in results]
