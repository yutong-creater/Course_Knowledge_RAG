# 操作系统课程知识问答助手（RAG）

用课程课件建知识库，让大模型"**只按课件回答、每个结论标注出处、资料里没有就明确拒答**"，并提供一个网页问答界面。

## 功能特性

- **只按课件回答**：每个结论都依据课件生成，界面末尾统一列出引用来源（课件名 + 标题/页码），正文不夹带角标
- **明确拒答**：闲聊、课程外问题、资料里没覆盖的内容走固定话术，不瞎编
- **混合检索**：BM25 关键词检索 + 向量语义检索（`bge-m3`）→ RRF 融合 → cross-encoder 重排（`bge-reranker-v2-m3`）
- **两种切片策略**：固定长度切 / 按章节切，可配置
- **分题型回答**：概念题/对比题给表格，计算题逐步推演
- **网页界面** + 点赞/点踩反馈 + 日志，方便收集 bad case
- **模型可换**：只改 `.env` 就能换对话 / 向量 / 重排模型

## 界面截图

**进入页**

![进入页](images/home.png)

**正常问答**

![正常问答（示例 1）](images/qa-1.png)

![正常问答（示例 2）](images/qa-2.png)

**问知识库以外的内容 → 拒绝回答**

![拒答示例（示例 1）](images/refuse-1.png)

![拒答示例（示例 2）](images/refuse-2.png)

## 系统架构

```
用户问题
  │
  ▼
意图识别 + 问题改写（LLM 输出 JSON）──► 闲聊 / 课程外 ──► 固定话术
  │ 概念题 / 计算题
  ▼
混合检索：BM25（关键词） + 向量检索（bge-m3）
  │   └── RRF 融合 ──► 召回 top20 ──► cross-encoder 重排 ──► 取 top4
  │
  ├── 最高相似度 < 阈值 ──► 拒答："课程资料里没有找到相关内容"
  ▼
分题型回答：概念题先定义再列要点、计算题逐步推演，回答带出处（界面在末尾统一列出引用）
  │
  ▼
Web 界面展示答案 + 来源；记录日志和 👍👎 反馈
```

## 快速开始

> 下面的命令都在**项目根目录**（`README.md` 所在的那一层）里执行，先 `cd` 进去。

### 1. 环境准备

需要 Python 3.9+。

Windows：

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

macOS / Linux：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 配置 API Key

```bash
# Windows
copy .env.example .env
# macOS / Linux
cp .env.example .env
```

编辑 `.env`，**至少填两个 Key，缺一不可**：

- `LLM_API_KEY` —— 对话模型（路由、生成），任选 OpenAI 兼容接口（DeepSeek / 智谱 / Kimi / 硅基流动）
- `EMB_API_KEY` —— 向量模型（默认硅基流动 `BAAI/bge-m3`），重排 `BAAI/bge-reranker-v2-m3` 也用它

### 3. 建索引

仓库已附带《操作系统》课件（在 `data/raw/`，已全部转为 `.pptx`，无需额外安装软件）作为示例，开箱即可用；想换成你自己的资料，直接替换 `data/raw/` 里的文件即可（支持 `.md` `.txt` `.pdf` `.pptx` `.ppt`，详见 `data/raw/README.md`）。

先只看切片效果（不调向量接口，无需 Key）：

```bash
python ingest.py --strategy heading --size 500 --dry-run
```

再正式建索引（会调向量接口，消耗额度）：

```bash
python ingest.py --strategy heading --size 500
```

### 4. 启动

网页界面（默认 http://127.0.0.1:7860）：

```bash
python app.py
# 生成临时公网链接给同学用
python app.py --share
# 指定端口
python app.py --port 8000
```

> 注：`--share` 生成公网链接需联网下载内网穿透组件，国内直连网络常会失败；本地访问 `python app.py` 不受影响。

命令行直接问：

```bash
python rag.py "进程和线程有什么区别"
```

## 使用说明

- 问题问得越具体，回答越准；可以追问"那它和 XXX 呢"
- 回答下方能看到引用的课件和出处
- 答错了点 👎，会被记进日志，方便后续分析改进

## 项目结构

| 文件 | 作用 |
|---|---|
| `config.py` | 所有参数（模型、切片、检索、阈值），改配置只动这里或 `.env` |
| `llm.py` | 对话 / JSON / 向量化 / 重排的封装，带重试；换模型只改 `.env` |
| `ingest.py` | 读课件 → 清洗 → 切片（fixed / heading 两种策略）→ 向量化 → 落盘 |
| `retriever.py` | 手写 BM25、余弦相似度、RRF 融合 |
| `rag.py` | 主流程：路由、拒答、生成 |
| `app.py` | Gradio 网页界面 + 日志 + 反馈 |
| `eval/` | 评测脚本 + 测试集（检索评测、端到端评测） |
| `data/raw/` | 放原始课件（已附带示例，可替换，见该目录 README） |
| `output/` | 生成的索引、日志、评测结果（运行后产生，不入库） |

## 评测

内置两套评测脚本，用自建测试集（`eval/testset.jsonl`，100 题）量化每一次优化的效果。

先确保要对比的索引已建好：

```bash
python ingest.py --strategy fixed --size 500
python ingest.py --strategy heading --size 500
```

**检索评测**（对比不同切片 × 检索方式的 Hit@k / MRR，并给出拒答阈值建议）：

```bash
python eval/eval_retrieval.py --configs fixed:500 heading:500
# 额外对比精排效果
python eval/eval_retrieval.py --configs heading:500 --rerank
```

结果写入 `output/eval_retrieval.md`。

**端到端评测**（同一批题对比"直接问大模型" vs "RAG 助手"，LLM 当裁判打分）：

```bash
python eval/eval_answer.py
```

结果写入 `output/eval_answer.md`（汇总表）和 `output/eval_answer_detail.jsonl`（逐题明细）。

> 提示：LLM 裁判也会判错，正式使用前建议随机抽一批题人工复核，算一下"人工与裁判一致率"。

## 核心实现

- **BM25 / 余弦相似度 / RRF 都是手写的**，没有调现成检索库。中文分词用字级 bigram + 英文数字按词，不依赖 jieba。
- **为什么混合检索**：向量检索擅长"意思相近"（问"CPU 怎么分配给进程"能命中"进程调度"），但对专有名词 / 缩写不敏感（"PCB""LRU"）；BM25 正好相反，两者互补。
- **为什么用 RRF 而不是分数加权**：BM25 分数无上限、余弦相似度在 0~1，量纲不同，直接加权要归一化调权重；RRF 只看名次，稳定无需调参。
- **为什么还要重排**：召回（top20）负责"别漏"，重排（cross-encoder）负责"排对"，这是高 star 项目（RAGFlow / QAnything）的常见做法。
- **拒答阈值**：向量最高相似度低于 `REFUSE_THRESHOLD` 就认为"知识库里没有"，走拒答话术，防止模型瞎编。

## 配置说明

`.env` 里可调的项（括号内为默认值）：

| 变量 | 默认 | 说明 |
|---|---|---|
| `LLM_BASE_URL` / `LLM_MODEL` | `https://api.deepseek.com` / `deepseek-chat` | 对话模型 |
| `EMB_BASE_URL` / `EMB_MODEL` | `https://api.siliconflow.cn/v1` / `BAAI/bge-m3` | 向量模型 |
| `RERANK_MODEL` | `BAAI/bge-reranker-v2-m3` | 重排模型 |
| `CHUNK_STRATEGY` | `heading` | 切片策略：`fixed` / `heading` |
| `CHUNK_SIZE` | `500` | 切片长度（字符） |
| `TOP_K` | `4` | 最终给 LLM 的片段数 |
| `RETRIEVE_MODE` | `hybrid` | `vector` / `bm25` / `hybrid` |
| `REFUSE_THRESHOLD` | `0.55` | 低于此相似度触发拒答 |
| `RERANK_ENABLED` | `true` | 是否开启重排 |

## 常见问题

- **扫描版 PDF 读不出文字？** 图片型 PDF 没有文字层，`ingest.py` 会自动跳过并打印警告，需要先用 OCR 转成文字再放入。
- **`.ppt` 老格式怎么解析？** Windows 下用 `pywin32` + PowerPoint COM 自动转换；Linux/Mac 可用 LibreOffice 的 `soffice`；或手动另存为 `.pptx`。
- **报错缺少 API Key？** 确认已复制 `.env.example` 为 `.env` 并填好 Key。
