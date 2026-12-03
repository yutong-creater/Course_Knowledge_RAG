"""Web 界面：给同学试用，同时记录每次问答和点赞/点踩，用于 bad case 分析。

运行：python app.py  →  浏览器打开 http://127.0.0.1:7860
局域网给同学用：python app.py --share（Gradio 生成临时公网链接，72 小时有效）
"""
import json
import sys
import time
from collections import Counter

import gradio as gr

import config
from rag import RAGBot, strip_citations

bot = RAGBot()
LOG = config.OUTPUT_DIR / "logs.jsonl"
LOG.parent.mkdir(parents=True, exist_ok=True)

# 知识库概况，展示在页眉和侧栏
N_CHUNKS = len(bot.retriever.chunks)
SOURCES = sorted({c["source"] for c in bot.retriever.chunks})
SRC_COUNTS = Counter(c["source"] for c in bot.retriever.chunks)
FILE_PATHS = [str(config.DATA_DIR / name) for name in SOURCES]

WELCOME = [{
    "role": "assistant",
    "content": "你好 👋 我是《操作系统》课程问答助手。\n\n"
               "我只会依据你的课程课件回答，每个结论都标注出处，资料里没有的会直接告诉你。\n\n"
               "👇 点下面的示例，或直接输入你的问题。"
}]

EXAMPLES = [
    "进程和线程有什么区别",
    "什么情况下会发生死锁",
    "银行家算法怎么判断系统处于安全状态",
    "LRU 和 FIFO 页面置换有什么区别",
    "分页和分段有什么区别",
    "什么是虚拟内存",
]


def build_hero():
    chips = "".join(
        f'<span class="kb-chip">{icon} {label}</span>'
        for icon, label in [
            ("📖", f"{len(SOURCES)} 份课件"),
            ("🧩", f"{N_CHUNKS} 个片段"),
            ("🔍", f"{config.RETRIEVE_MODE} 检索"),
            ("🤖", config.LLM_MODEL),
        ]
    )
    return f"""
<div class="kb-hero">
  <div class="kb-hero-row">
    <div class="kb-hero-icon">🎓</div>
    <div>
      <div class="kb-hero-title">操作系统 · 课程问答助手</div>
      <div class="kb-hero-sub">只依据你的课程课件回答，每个结论标注出处 · 资料里没有的会明确拒答</div>
    </div>
  </div>
  <div class="kb-hero-chips">{chips}</div>
</div>"""


def build_sidebar():
    return f"""
<div class="kb-sidebar">
  <div class="kb-sidebar-title">📚 课件直达</div>
  <div class="kb-sidebar-sub">共 {len(SOURCES)} 份课件 · {N_CHUNKS} 个片段，点击即可下载打开</div>
  <div class="kb-divider"></div>
  <div class="kb-sidebar-title">💡 使用提示</div>
  <ul class="kb-tips">
    <li>问题越具体，回答越准；可以追问「那它和 XXX 呢」</li>
    <li>回答下方能看到引用的课件和页码</li>
    <li>答错了点 👎，我会记录并改进</li>
  </ul>
  <div class="kb-divider"></div>
  <div class="kb-note">仅供复习参考，重要知识点请以教材和老师课件为准。</div>
</div>"""


CSS = """
.gradio-container {
  max-width: 1020px !important;
  margin: 0 auto !important;
  position: relative;
  z-index: 1;
  background: linear-gradient(180deg, #f5f6fb 0%, #eef0f8 100%) !important;
  font-family: "PingFang SC", "Microsoft YaHei", "Segoe UI", system-ui, sans-serif !important;
}

/* ── 两侧背景漂浮光斑 ── */
html, body { overflow-x: hidden; }
body::before, body::after {
  content: "";
  position: fixed;
  border-radius: 50%;
  filter: blur(90px);
  z-index: 0;
  pointer-events: none;
}
body::before {
  width: 420px; height: 420px;
  background: rgba(99, 102, 241, 0.32);
  top: 4%; left: -130px;
  animation: kb-float 16s ease-in-out infinite;
}
body::after {
  width: 470px; height: 470px;
  background: rgba(168, 85, 247, 0.28);
  bottom: 2%; right: -150px;
  animation: kb-float 20s ease-in-out infinite reverse;
}
@keyframes kb-float {
  0%, 100% { transform: translate(0, 0) scale(1); }
  50% { transform: translate(48px, -48px) scale(1.12); }
}

/* ── 顶部 hero（紧凑版） ── */
.kb-hero {
  background: linear-gradient(135deg, #4f46e5 0%, #7c3aed 60%, #9333ea 100%);
  border-radius: 14px;
  padding: 14px 20px;
  color: #fff;
  margin: 4px 0 12px;
  box-shadow: 0 8px 22px -12px rgba(79, 70, 229, 0.6);
}
.kb-hero-row { display: flex; align-items: center; gap: 14px; }
.kb-hero-icon {
  font-size: 32px; line-height: 1;
  width: 50px; height: 50px;
  display: flex; align-items: center; justify-content: center;
  background: rgba(255,255,255,0.16);
  border-radius: 12px;
  backdrop-filter: blur(4px);
}
.kb-hero-title { font-size: 20px; font-weight: 700; letter-spacing: 0.3px; }
.kb-hero-sub { font-size: 13px; opacity: 0.92; margin-top: 3px; }
.kb-hero-chips { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
.kb-chip {
  background: rgba(255,255,255,0.16);
  border: 1px solid rgba(255,255,255,0.25);
  padding: 3px 11px; border-radius: 999px;
  font-size: 12px; font-weight: 500;
  backdrop-filter: blur(4px);
}

/* ── 聊天区 ── */
#chatbot {
  border-radius: 16px !important;
  border: 1px solid #e6e8f0 !important;
  background: #fff !important;
  box-shadow: 0 6px 24px -14px rgba(30, 41, 59, 0.25);
}
#chatbot .message { font-size: 15px; line-height: 1.7; }
#chatbot .message.user .bubble,
#chatbot .message-row.user .bubble {
  background: linear-gradient(135deg, #6366f1, #7c3aed) !important;
  color: #fff !important;
  border-radius: 16px 16px 4px 16px !important;
}
#chatbot .message.bot .bubble,
#chatbot .message-row.bot .bubble {
  background: #f6f7fb !important;
  border: 1px solid #eceef4 !important;
  border-radius: 16px 16px 16px 4px !important;
}
#chatbot .message.user .bubble :is(p, li, td, th, strong, em, h1, h2, h3, h4),
#chatbot .message-row.user .bubble :is(p, li, td, th, strong, em, h1, h2, h3, h4) {
  color: #fff !important;
}
#chatbot .message.user .bubble code { background: rgba(255,255,255,0.22); color: #fff; }
#chatbot table { border-collapse: collapse; }
#chatbot th, #chatbot td { border: 1px solid #e2e5ee; padding: 6px 10px; }

/* ── 输入栏 ── */
#input-bar { gap: 10px !important; align-items: center !important; }
#input-bar input, #input-bar textarea {
  border-radius: 12px !important;
  border: 1px solid #dfe2ec !important;
  background: #fff !important;
}
#input-bar button { border-radius: 12px !important; }

/* ── 侧栏 ── */
.kb-sidebar {
  background: #fff;
  border: 1px solid #e6e8f0;
  border-radius: 16px;
  padding: 18px 18px 14px;
  box-shadow: 0 6px 24px -14px rgba(30, 41, 59, 0.25);
  position: sticky; top: 12px;
}
.kb-sidebar-title { font-size: 15px; font-weight: 700; color: #1f2430; }
.kb-sidebar-sub { font-size: 12px; color: #8a91a3; margin: 3px 0 4px; }
.kb-divider { height: 1px; background: #eceef4; margin: 12px 0; }
.kb-tips { margin: 8px 0 0; padding-left: 18px; font-size: 13px; color: #4a5060; }
.kb-tips li { margin: 6px 0; line-height: 1.5; }
.kb-note { font-size: 12px; color: #9aa0b1; line-height: 1.6; }

/* ── 课件下载列表 ── */
#kb-files { max-height: 250px; overflow-y: auto; font-size: 13px; }

footer { display: none !important; }

@media (max-width: 900px) {
  .kb-sidebar { position: static; }
}
"""


def log(record):
    record["ts"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def fmt_sources(sources):
    """精简版来源：去重后只保留「文件名 · 页码/标题」一行。"""
    seen, lines = set(), []
    for c in sources:
        key = (c["source"], c.get("title") or "")
        if key in seen:
            continue
        seen.add(key)
        title = c["title"] or "无标题"
        lines.append(f"{len(lines) + 1}. `{c['source']}` · {title}")
    return "\n".join(lines)


def fmt_meta(r):
    sim = f"{r['best_sim']:.2f}" if r.get("best_sim") is not None else "—"
    return f"🔍 意图 `{r['intent']}` · 最高相似度 {sim} · 耗时 {r['latency']}s"


def respond(message, history):
    if not message or not message.strip():
        return "", history
    try:
        r = bot.answer(message, history)
    except Exception as exc:
        reply = f"⚠️ 出错了：`{exc}`\n\n请确认 `.env` 里填了 API Key、网络正常，且已运行 `python ingest.py` 建好知识库。"
        log({"type": "error", "question": message, "error": str(exc)})
        history = history + [{"role": "user", "content": message}, {"role": "assistant", "content": reply}]
        return "", history

    reply = strip_citations(r["answer"])
    meta = fmt_meta(r)
    if r.get("sources"):
        reply = f"{reply}\n\n---\n*{meta}*\n\n**📚 参考来源**\n{fmt_sources(r['sources'])}"
    else:
        reply = f"{reply}\n\n---\n*{meta}*"

    log({"type": "qa", "question": message, "query": r["query"], "intent": r["intent"],
         "best_sim": r["best_sim"], "latency": r["latency"], "answer": r["answer"],
         "source_ids": [c["id"] for c in r["sources"]]})
    history = history + [{"role": "user", "content": message}, {"role": "assistant", "content": reply}]
    return "", history


def on_like(data: gr.LikeData):
    log({"type": "feedback", "liked": data.liked, "index": getattr(data, "index", None),
         "answer": str(data.value)[:300]})


def clear_chat():
    return WELCOME


theme = gr.themes.Soft(
    primary_hue="indigo",
    neutral_hue="slate",
    font=["PingFang SC", "Microsoft YaHei", "Segoe UI", "system-ui", "sans-serif"],
)

with gr.Blocks(theme=theme, css=CSS, title="操作系统课程问答助手") as demo:
    gr.HTML(build_hero())

    with gr.Row(equal_height=False):
        with gr.Column(scale=3):
            chatbot = gr.Chatbot(type="messages", value=WELCOME, height=380,
                                 elem_id="chatbot", show_label=False, show_copy_button=True)
            with gr.Row(elem_id="input-bar"):
                box = gr.Textbox(placeholder="问点什么，例如：LRU 和 FIFO 页面置换有什么区别？",
                                 show_label=False, scale=6, container=False)
                send = gr.Button("发送", variant="primary", scale=1)
                clear = gr.Button("清空", scale=1)
            gr.Examples(EXAMPLES, inputs=box, label="💡 试试这些问法")

        with gr.Column(scale=1):
            gr.File(value=FILE_PATHS, label="📚 课件直达（点击下载）", interactive=False,
                    file_count="multiple", elem_id="kb-files")
            gr.HTML(build_sidebar())

    box.submit(respond, [box, chatbot], [box, chatbot])
    send.click(respond, [box, chatbot], [box, chatbot])
    clear.click(clear_chat, None, chatbot)
    chatbot.like(on_like, None, None)

if __name__ == "__main__":
    port = 7860
    if "--port" in sys.argv:
        port = int(sys.argv[sys.argv.index("--port") + 1])
    demo.queue(default_concurrency_limit=4)
    demo.launch(server_port=port, share="--share" in sys.argv)
