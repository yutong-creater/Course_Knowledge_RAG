"""端到端评测：同一批题，对比"直接问大模型"和"RAG 助手"的回答质量，LLM 当裁判打分。

运行（在项目根目录）：python eval/eval_answer.py
输出：output/eval_answer.md（汇总表）、output/eval_answer_detail.jsonl（逐题明细，做 bad case 分析用）

注意：LLM 裁判也会判错。正式写进简历前，随机抽 20 题自己人工复核，
算一下"人工和裁判一致的比例"，这个数字面试时很加分。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
from eval_retrieval import load_testset  # noqa: E402
from llm import chat, chat_json  # noqa: E402
from rag import REPLY_NOT_FOUND, REPLY_OUT_OF_SCOPE, RAGBot  # noqa: E402

JUDGE_PROMPT = """你是严格的《操作系统》阅卷老师。对照参考答案，给学生回答打分，输出 JSON：
{{"correct": 0或1或2, "hallucination": true或false, "reason": "一句话理由"}}

correct：2=要点完整且无错误；1=部分正确或有遗漏；0=错误或答非所问
hallucination：回答中是否出现了与参考答案或课程常识矛盾的错误陈述

题目：{question}
参考答案要点：{reference}
学生回答：{answer}
只输出 JSON。"""


def judge(item, answer):
    return chat_json([{"role": "user", "content": JUDGE_PROMPT.format(
        question=item["question"], reference=item["answer"], answer=answer)}])


def main():
    items = load_testset()
    bot = RAGBot()
    details = []
    for n, item in enumerate(items, 1):
        print(f"[{n}/{len(items)}] {item['question']}")
        baseline, base_latency, _ = chat([{"role": "user", "content": item["question"]}])
        r = bot.answer(item["question"])
        row = {"id": item["id"], "type": item.get("type"), "question": item["question"],
               "baseline": baseline, "rag": r["answer"], "rag_intent": r["intent"],
               "base_latency": round(base_latency, 2), "rag_latency": r["latency"]}
        if item.get("type") == "out_of_scope":
            # 课程外问题：RAG 应该拒答；baseline 不设拒答，不参与这一项比较
            row["rag_refused"] = r["answer"] in (REPLY_OUT_OF_SCOPE, REPLY_NOT_FOUND)
        else:
            row["base_judge"] = judge(item, baseline)
            row["rag_judge"] = judge(item, r["answer"])
            row["rag_cited"] = "[1]" in r["answer"] or "[2]" in r["answer"]
            row["rag_false_refuse"] = r["answer"] in (REPLY_OUT_OF_SCOPE, REPLY_NOT_FOUND)
        details.append(row)

    scored = [d for d in details if "rag_judge" in d]
    oos = [d for d in details if d.get("type") == "out_of_scope"]

    def rate(rows, key, value=2):
        return sum(r[key]["correct"] == value for r in rows) / max(len(rows), 1)

    def halluc(rows, key):
        return sum(bool(r[key]["hallucination"]) for r in rows) / max(len(rows), 1)

    def avg(rows, key):
        return sum(r[key] for r in rows) / max(len(rows), 1)

    lines = [
        "# 端到端评测结果", "",
        f"课程内 {len(scored)} 题，课程外 {len(oos)} 题；对话模型 {config.LLM_MODEL}", "",
        "| 指标 | 直接问模型 | RAG 助手 |", "|---|---|---|",
        f"| 完全正确率（2分） | {rate(scored, 'base_judge'):.0%} | {rate(scored, 'rag_judge'):.0%} |",
        f"| 错误率（0分） | {rate(scored, 'base_judge', 0):.0%} | {rate(scored, 'rag_judge', 0):.0%} |",
        f"| 幻觉率 | {halluc(scored, 'base_judge'):.0%} | {halluc(scored, 'rag_judge'):.0%} |",
        f"| 带出处比例 | - | {sum(d['rag_cited'] for d in scored) / max(len(scored), 1):.0%} |",
        f"| 课程内误拒答率 | - | {sum(d['rag_false_refuse'] for d in scored) / max(len(scored), 1):.0%} |",
        f"| 课程外正确拒答率 | - | {sum(d['rag_refused'] for d in oos) / max(len(oos), 1):.0%} |",
        f"| 平均耗时（秒） | {avg(details, 'base_latency'):.1f} | {avg(details, 'rag_latency'):.1f} |",
        "", "## RAG 得 0 分的题（逐条分析原因：没检索到？检索到了没用上？参考答案本身有问题？）",
        *[f"- {d['id']} {d['question']}：{d['rag_judge']['reason']}" for d in scored if d["rag_judge"]["correct"] == 0],
    ]
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (config.OUTPUT_DIR / "eval_answer.md").write_text("\n".join(lines), encoding="utf-8")
    with open(config.OUTPUT_DIR / "eval_answer_detail.jsonl", "w", encoding="utf-8") as f:
        for d in details:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    print("\n".join(lines[:14]))


if __name__ == "__main__":
    main()
