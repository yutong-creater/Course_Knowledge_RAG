"""问答主流程：意图识别 + 问题改写 → 分流 → 检索 → 拒答判断 → 带引用生成。

命令行试用：python rag.py "进程和线程有什么区别"
"""
import re
import sys
import time

import config
from llm import chat, chat_json
from retriever import Retriever

_CITE_RE = re.compile(r"\[[\d\s,，、]+\]")


def strip_citations(text):
    """去掉正文里的 [1][2] 引用角标，并清理删除后残留的空格。来源统一在末尾列出。"""
    text = _CITE_RE.sub("", text)
    text = re.sub(r"[ \t]+([，。；：、）])", r"\1", text)  # 去掉角标后标点前多余空格
    text = re.sub(r"[ \t]+", " ", text)  # 合并残留连续空格
    return text


INTENT_PROMPT = """你是《操作系统》课程问答助手的路由模块。根据对话历史和用户最新问题，输出 JSON：
{{"intent": "...", "query": "..."}}

intent 取值：
- concept：操作系统概念、原理、对比类问题（如：进程和线程的区别）
- calc：需要计算或推演的题（如：页面置换缺页次数、银行家算法安全序列、调度平均周转时间）
- chitchat：打招呼、问你是谁、感谢
- out_of_scope：与操作系统课程无关的问题（如：推荐电影、写作业以外的代码）

query：把用户问题改写成一个独立、完整、适合检索的问题。补全代词指代（"它""这个"），去掉口语。

对话历史：
{history}

用户最新问题：{question}
只输出 JSON。"""

ANSWER_PROMPT = """你是《操作系统》课程助教。只根据【参考资料】回答问题，遵守规则：
1. 资料里有的内容才能说，每个关键结论后用 [编号] 标出处，例如 "进程是资源分配的基本单位 [1]"。
2. 资料不足以回答时，直接说"资料中没有覆盖这一点"，不要用自己的知识补。
3. {style}
4. 用中文，先给一句话结论，再展开。

【参考资料】
{context}

问题：{question}"""

STYLE = {
    "concept": "概念题：先定义，再列 2~4 个要点；对比类问题用表格。",
    "calc": "计算题：写出已知条件、套用的规则、逐步推演过程，最后给结果。",
}

REPLY_CHITCHAT = "我是《操作系统》课程问答助手，可以问我进程、内存、文件系统、调度算法等课程内容。"
REPLY_OUT_OF_SCOPE = "这个问题超出了《操作系统》课程范围，我只回答课程相关的问题。"
REPLY_NOT_FOUND = "课程资料里没有找到相关内容。建议换个说法，或查阅教材对应章节、问老师。"


class RAGBot:
    def __init__(self, **retriever_kwargs):
        self.retriever = Retriever(**retriever_kwargs)

    def route(self, question, history):
        history_text = "\n".join(f"{m['role']}: {m['content'][:200]}" for m in history[-6:]) or "（无）"
        try:
            return chat_json([{"role": "user", "content": INTENT_PROMPT.format(history=history_text, question=question)}])
        except Exception as exc:  # 路由失败时降级：当作概念题直接检索，不让整个流程挂掉
            print(f"[route fallback] {exc}")
            return {"intent": "concept", "query": question}

    def answer(self, question, history=()):
        start = time.time()
        routed = self.route(question, list(history))
        intent, query = routed.get("intent", "concept"), routed.get("query") or question
        result = {"intent": intent, "query": query, "sources": [], "best_sim": None}

        if intent == "chitchat":
            result["answer"] = REPLY_CHITCHAT
        elif intent == "out_of_scope":
            result["answer"] = REPLY_OUT_OF_SCOPE
        else:
            chunks, best_sim = self.retriever.search(query)
            result["best_sim"] = best_sim
            if best_sim is not None and best_sim < config.REFUSE_THRESHOLD:
                result["intent"] = "not_found"
                result["answer"] = REPLY_NOT_FOUND
            else:
                context = "\n\n".join(f"[{i + 1}] （{c['source']}）{c['text']}" for i, c in enumerate(chunks))
                prompt = ANSWER_PROMPT.format(style=STYLE.get(intent, STYLE["concept"]), context=context, question=query)
                result["answer"], _, result["usage"] = chat([{"role": "user", "content": prompt}])
                result["sources"] = chunks
        result["latency"] = round(time.time() - start, 2)
        return result


if __name__ == "__main__":
    # Windows 控制台默认 GBK，课件里偶有私有区字符（如 ）会让 print 抛 UnicodeEncodeError；
    # 输出遇到无法编码的字符时用占位符替换，避免命令行在最后打印来源时崩溃。
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(errors="replace")
            except Exception:
                pass
    q = " ".join(sys.argv[1:]) or "进程和线程有什么区别"
    r = RAGBot().answer(q)
    print(f"意图：{r['intent']} | 改写：{r['query']} | 最高相似度：{r['best_sim']} | 耗时：{r['latency']}s\n")
    print(strip_citations(r["answer"]))
    for i, c in enumerate(r["sources"], 1):
        print(f"\n[{i}] {c['source']} {c['title']}\n{c['text'][:120]}...")
