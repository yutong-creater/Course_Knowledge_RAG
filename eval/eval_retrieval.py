"""检索评测：对比不同切片策略 × 检索方式的 Hit@k 和 MRR，并给出拒答阈值建议。

前提：已用 ingest.py 建好要对比的索引，例如
    python ingest.py --strategy fixed --size 500
    python ingest.py --strategy heading --size 500
运行（在项目根目录）：
    python eval/eval_retrieval.py --configs fixed:500 heading:500
结果写入 output/eval_retrieval.md，直接贴进项目 README。

判定"命中"：检索到的某个片段同时包含该题全部 keywords。用关键词而不是 chunk id，
是因为换了切片策略 chunk id 就变了，关键词标注一次可以复用到所有实验。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
from retriever import Retriever  # noqa: E402

TESTSET = Path(__file__).parent / "testset.jsonl"


def load_testset(path=TESTSET):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def is_hit(chunk, keywords):
    text = chunk["text"].lower()
    return all(k.lower() in text for k in keywords)


def evaluate(retriever, items, mode, qvecs, ks=(1, 3, 5), rerank=False):
    hits = {k: 0 for k in ks}
    mrr, misses = 0.0, []
    for item in items:
        chunks, _ = retriever.search(item["question"], top_k=max(ks), mode=mode,
                                     query_vector=qvecs.get(item["id"]), rerank=rerank)
        rank = next((i + 1 for i, c in enumerate(chunks) if is_hit(c, item["keywords"])), None)
        for k in ks:
            hits[k] += bool(rank and rank <= k)
        mrr += 1 / rank if rank else 0
        if not rank:
            misses.append(item["id"])
    n = len(items)
    return {**{f"Hit@{k}": hits[k] / n for k in ks}, "MRR": mrr / n, "misses": misses}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--configs", nargs="+", default=[f"{config.CHUNK_STRATEGY}:{config.CHUNK_SIZE}"],
                        help="要对比的索引，格式 strategy:size")
    parser.add_argument("--modes", nargs="+", default=["bm25", "vector", "hybrid"])
    parser.add_argument("--rerank", action="store_true",
                        help="额外追加 vector+rerank / hybrid+rerank 两种方式，对比精排效果")
    args = parser.parse_args()

    modes = list(args.modes)
    if args.rerank:
        modes += ["vector+rerank", "hybrid+rerank"]
    modes = list(dict.fromkeys(modes))  # 去重保序

    items = load_testset()
    in_scope = [it for it in items if it.get("type") != "out_of_scope"]
    out_scope = [it for it in items if it.get("type") == "out_of_scope"]
    need_vec = any(m != "bm25" for m in modes)

    qvecs = {}
    if need_vec:
        from llm import embed
        vecs = embed([it["question"] for it in items])
        qvecs = {it["id"]: v for it, v in zip(items, vecs)}

    rows = ["| 切片 | 检索方式 | Hit@1 | Hit@3 | Hit@5 | MRR |", "|---|---|---|---|---|---|"]
    miss_notes, threshold_note = [], ""
    for cfg in args.configs:
        strategy, size = cfg.split(":")
        retriever = Retriever(strategy=strategy, size=int(size), need_vectors=need_vec)
        for mode in modes:
            use_rerank = mode.endswith("+rerank")
            base = mode[:-len("+rerank")] if use_rerank else mode
            r = evaluate(retriever, in_scope, base, qvecs, rerank=use_rerank)
            rows.append(f"| {strategy}-{size} | {mode} | {r['Hit@1']:.0%} | {r['Hit@3']:.0%} | {r['Hit@5']:.0%} | {r['MRR']:.3f} |")
            miss_notes.append(f"- {strategy}-{size}/{mode} 未命中：{', '.join(map(str, r['misses'])) or '无'}")
            print(rows[-1])

        if need_vec and out_scope and not threshold_note:
            # 拒答阈值：看课程内问题和课程外问题的最高相似度分布，阈值取在两者之间
            def best(it):
                return retriever.search(it["question"], mode="vector", query_vector=qvecs[it["id"]], rerank=False)[1]
            ins = sorted(best(it) for it in in_scope)
            outs = sorted(best(it) for it in out_scope)
            threshold_note = (f"课程内问题最高相似度：最小 {ins[0]:.3f}，中位 {ins[len(ins) // 2]:.3f}\n"
                              f"课程外问题最高相似度：最大 {outs[-1]:.3f}，中位 {outs[len(outs) // 2]:.3f}\n"
                              f"建议 REFUSE_THRESHOLD 取在 {outs[-1]:.3f} 和 {ins[0]:.3f} 之间；两者重叠说明单靠阈值分不开，需要靠意图识别兜底。")

    report = ["# 检索评测结果", "", f"测试集：课程内 {len(in_scope)} 题，课程外 {len(out_scope)} 题", "",
              *rows, "", "## 未命中题目（逐条看原因，写进 bad case 分析）", *miss_notes]
    if threshold_note:
        report += ["", "## 拒答阈值", threshold_note]
    out = config.OUTPUT_DIR / "eval_retrieval.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(report), encoding="utf-8")
    print(f"\n已写入 {out}")


if __name__ == "__main__":
    main()
