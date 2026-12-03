"""大模型调用封装：对话、JSON 输出、向量化。换模型只改 .env，不改代码。"""
import json
import time

import config

_clients = {}


def _client(base_url, api_key):
    from openai import OpenAI  # 延迟导入：不调模型的模块（切片、BM25）不装 openai 也能跑

    key = (base_url, api_key)
    if key not in _clients:
        if not api_key:
            raise RuntimeError("缺少 API Key：复制 .env.example 为 .env 并填写")
        _clients[key] = OpenAI(base_url=base_url, api_key=api_key)
    return _clients[key]


def chat(messages, model=None, temperature=0.2, base_url=None, api_key=None, retries=3):
    """返回 (回复文本, 耗时秒, usage)。usage 用来算成本。"""
    client = _client(base_url or config.LLM_BASE_URL, api_key or config.LLM_API_KEY)
    for attempt in range(retries):
        try:
            start = time.time()
            resp = client.chat.completions.create(
                model=model or config.LLM_MODEL,
                messages=messages,
                temperature=temperature,
            )
            usage = resp.usage.model_dump() if resp.usage else {}
            return resp.choices[0].message.content, time.time() - start, usage
        except Exception as exc:  # 网络抖动、限流时退避重试
            if attempt == retries - 1:
                raise
            print(f"[retry {attempt + 1}] {exc}")
            time.sleep(2 ** attempt)


def chat_json(messages, **kwargs):
    """要求模型输出 JSON，并做容错解析（去掉 ```json 包裹）。"""
    text, _, _ = chat(messages, temperature=0, **kwargs)
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"模型没有返回 JSON：{text[:200]}")
    return json.loads(text[start:end + 1])


def embed(texts, batch_size=32):
    """批量向量化，返回 list[list[float]]。"""
    client = _client(config.EMB_BASE_URL, config.EMB_API_KEY)
    vectors = []
    for i in range(0, len(texts), batch_size):
        batch = texts[i:i + batch_size]
        resp = client.embeddings.create(model=config.EMB_MODEL, input=batch)
        vectors.extend(item.embedding for item in resp.data)
        print(f"embedded {min(i + batch_size, len(texts))}/{len(texts)}")
    return vectors


def rerank(query, documents, top_n=None, model=None, base_url=None, api_key=None, retries=3):
    """cross-encoder 重排序。走硅基流动的 /rerank 接口（OpenAI SDK 没有 rerank，直接用 httpx）。
    返回 [{"index": 在 documents 里的下标, "relevance_score": 分数}]，已按分数降序。"""
    import httpx  # 延迟导入：不精排的模块不依赖 httpx

    url = (base_url or config.EMB_BASE_URL).rstrip("/") + "/rerank"
    payload = {"model": model or config.RERANK_MODEL, "query": query, "documents": documents}
    if top_n:
        payload["top_n"] = top_n
    headers = {"Authorization": f"Bearer {api_key or config.EMB_API_KEY}"}
    for attempt in range(retries):
        try:
            resp = httpx.post(url, json=payload, headers=headers, timeout=60)
            resp.raise_for_status()
            return resp.json().get("results", [])
        except Exception as exc:  # 网络抖动时退避重试
            if attempt == retries - 1:
                raise
            print(f"[rerank retry {attempt + 1}] {exc}")
            time.sleep(2 ** attempt)
