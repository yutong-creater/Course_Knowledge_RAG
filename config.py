"""集中读取配置。所有可调参数都在这里，做对比实验时只改 .env 或命令行参数。"""
import os
from pathlib import Path

ROOT = Path(__file__).parent
DATA_DIR = ROOT / "data" / "raw"
OUTPUT_DIR = ROOT / "output"


def _load_dotenv():
    """不依赖 python-dotenv 的简易 .env 读取，已存在的环境变量优先。"""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()

# 对话模型（OpenAI 兼容接口：DeepSeek / 智谱 / Kimi / 硅基流动都支持）
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-chat")

# 向量模型（默认硅基流动的 bge-m3，中文效果好、对学生免费额度够用）
EMB_BASE_URL = os.getenv("EMB_BASE_URL", "https://api.siliconflow.cn/v1")
EMB_API_KEY = os.getenv("EMB_API_KEY", "")
EMB_MODEL = os.getenv("EMB_MODEL", "BAAI/bge-m3")

# 切片参数
CHUNK_STRATEGY = os.getenv("CHUNK_STRATEGY", "heading")  # fixed | heading
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "500"))  # 单位：字符
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "80"))

# 检索参数
TOP_K = int(os.getenv("TOP_K", "4"))
RETRIEVE_MODE = os.getenv("RETRIEVE_MODE", "hybrid")  # vector | bm25 | hybrid
# 低于这个向量相似度认为"知识库里没有"，触发拒答。用评测集调出来，不要拍脑袋。
REFUSE_THRESHOLD = float(os.getenv("REFUSE_THRESHOLD", "0.55"))

# 重排序（精排）：混合召回 top20 后，用小模型 cross-encoder 重排，再取 top4 给 LLM。
# 召回只负责"别漏"，重排负责"排对"，高 star 项目（RAGFlow/QAnything）都这么做。
# bge-reranker-v2-m3 走硅基流动，和向量模型同一个 Key，当前免费。
RERANK_ENABLED = os.getenv("RERANK_ENABLED", "true").lower() in ("1", "true", "yes", "on")
RERANK_MODEL = os.getenv("RERANK_MODEL", "BAAI/bge-reranker-v2-m3")
