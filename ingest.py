"""建索引：读取资料 → 清洗 → 切片 → 向量化 → 落盘。

用法：
    python ingest.py                          # 用 .env 里的默认切片策略
    python ingest.py --strategy fixed --size 500
    python ingest.py --strategy heading --size 500 --dry-run   # 只切片不调向量接口，看切片效果
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess

import config

HEADING_RE = re.compile(
    r"^(#{1,4}\s+.+"                      # Markdown 标题
    r"|第[一二三四五六七八九十百\d]+[章节].*"  # 第3章 / 第三节
    r"|\d+(\.\d+){1,2}\s+\S.*)$"           # 3.2 进程调度 / 3.2.1 xxx
)
SENTENCE_END = re.compile(r"(?<=[。！？；\n])")


def extract_pdf(path):
    """读取 PDF 文本，并合并中文句中断行。扫描版（无文字层）会返回空字符串。"""
    from pypdf import PdfReader
    pages = PdfReader(path).pages
    text = "\n".join(page.extract_text() or "" for page in pages)
    return re.sub(r"(?<=[一-龥，、])\n(?=[一-龥])", "", text)  # PDF 里常见的中文句中断行


def _collect_shape_text(shape, parts):
    """递归收集形状里的文字：文本框、表格、组合形状。"""
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
        for sub in shape.shapes:
            _collect_shape_text(sub, parts)
        return
    if getattr(shape, "has_text_frame", False):
        text = shape.text_frame.text.strip()
        if text:
            parts.append(text)
    if getattr(shape, "has_table", False):
        for row in shape.table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))


def extract_pptx(path):
    """读取 .pptx：每页一个 `# 标题` 段，标题取幻灯片标题（无标题用页码），备注一并带上。"""
    from pptx import Presentation
    prs = Presentation(str(path))
    slides = []
    for i, slide in enumerate(prs.slides, 1):
        title_shape = slide.shapes.title
        title_is_text = title_shape is not None and getattr(title_shape, "has_text_frame", False)
        title = title_shape.text_frame.text.strip() if title_is_text else ""
        parts = []
        for shape in slide.shapes:
            if title_is_text and shape.shape_id == title_shape.shape_id:
                continue  # 标题已单独取，避免重复
            _collect_shape_text(shape, parts)
        body = "\n".join(p for p in parts if p)
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                body = (body + "\n【备注】" + notes) if body else "【备注】" + notes
        if not body and title:
            body = title
        heading = title or f"第{i}页"
        slides.append(f"# {heading}\n{body}".rstrip())
    return "\n\n".join(slides)


def convert_ppt(path, cache_dir):
    """把老版 .ppt 转成 .pptx：优先 LibreOffice(soffice)，否则用 PowerPoint COM（Windows）。
    转换结果缓存在 cache_dir，避免每次重复转。"""
    cache_dir.mkdir(parents=True, exist_ok=True)
    out = cache_dir / (path.stem + ".pptx")
    if out.exists():
        return out
    soffice = shutil.which("soffice")
    if soffice:
        subprocess.run([soffice, "--headless", "--convert-to", "pptx", "--outdir", str(cache_dir), str(path)],
                       check=True, capture_output=True, timeout=300)
    else:
        try:
            import win32com.client as win32
        except ImportError:
            raise RuntimeError("解析 .ppt 需要 LibreOffice(soffice) 或 pywin32+PowerPoint；"
                               "或手动把 .ppt 另存为 .pptx 后放进 data/raw")
        app = win32.Dispatch("PowerPoint.Application")
        try:
            pres = app.Presentations.Open(str(path), ReadOnly=True, WithWindow=False)
            pres.SaveAs(str(out), 24)  # 24 = ppSaveAsOpenXMLPresentation(.pptx)
            pres.Close()
        finally:
            app.Quit()
    return out


def load_documents(data_dir=config.DATA_DIR):
    """读取 data/raw 下的 .md / .txt / .pdf / .pptx / .ppt，返回 [{source, text}]。
    读不了或没文本的文件会打印原因，而不是静默跳过。"""
    docs = []
    ppt_cache = config.OUTPUT_DIR / ".ppt_converted"
    seen_files = set()
    for path in sorted(data_dir.rglob("*")):
        if not path.is_file():
            continue
        ext = path.suffix.lower()
        if ext not in (".md", ".txt", ".pdf", ".pptx", ".ppt"):
            continue
        digest = hashlib.md5(path.read_bytes()).hexdigest()
        if digest in seen_files:
            print(f"[warn] {path.name}: 与已有文件内容重复，已跳过")
            continue
        seen_files.add(digest)
        try:
            if ext in (".md", ".txt"):
                text = path.read_text(encoding="utf-8", errors="ignore")
            elif ext == ".pdf":
                text = extract_pdf(path)
                if not text.strip():
                    print(f"[warn] {path.name}: PDF 无文字层（扫描版），已跳过，需 OCR 才能入库")
                    continue
            elif ext == ".pptx":
                text = extract_pptx(path)
            elif ext == ".ppt":
                text = extract_pptx(convert_ppt(path, ppt_cache))
        except Exception as exc:
            print(f"[skip] {path.name}: {exc}")
            continue
        if not text.strip():
            print(f"[warn] {path.name}: 未提取到文本，跳过")
            continue
        docs.append({"source": path.name, "text": clean(text)})
    return docs


def clean(text):
    """清洗：去页眉页码、压缩空白。PDF 的句中断行合并放在 extract_pdf 里单独处理。"""
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if re.fullmatch(r"(第\s*\d+\s*页|\d+|- \d+ -)", line):  # 纯页码行
            continue
        lines.append(line)
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_long(text, size, overlap):
    """把超长文本按句子边界切成 <= size 的块，相邻块重叠 overlap 个字符。"""
    sentences = [s for s in SENTENCE_END.split(text) if s.strip()]
    chunks, current = [], ""
    for sent in sentences:
        if len(current) + len(sent) > size and current:
            chunks.append(current.strip())
            current = current[-overlap:] if overlap else ""
        current += sent
    if current.strip():
        chunks.append(current.strip())
    return chunks


def chunk_fixed(doc, size, overlap):
    """基线策略：不看结构，按长度切。"""
    return [{"source": doc["source"], "title": "", "text": c}
            for c in split_long(doc["text"], size, overlap)]


def heading_level(line):
    """# → 1，## → 2；第X章 → 1，第X节 → 2；3.2 → 2，3.2.1 → 3。"""
    if line.startswith("#"):
        return len(line) - len(line.lstrip("#"))
    if line.startswith("第"):
        return 1 if "章" in line[:8] else 2
    return line.split()[0].count(".") + 1


def chunk_by_heading(doc, size, overlap):
    """按章节切：先按标题分段，段内超长再按句子切；每块带上标题路径，检索时语义更完整。"""
    sections, title_path, buf = [], [], []

    def flush():
        body = "\n".join(buf).strip()
        if body:
            sections.append((" > ".join(title_path), body))
        buf.clear()

    for line in doc["text"].splitlines():
        if HEADING_RE.match(line):
            flush()
            level = heading_level(line)
            title_path[:] = title_path[:level - 1] + [line.lstrip("# ").strip()]
        else:
            buf.append(line)
    flush()

    chunks = []
    for title, body in sections:
        for piece in split_long(body, size, overlap):
            text = f"【{title}】\n{piece}" if title else piece
            chunks.append({"source": doc["source"], "title": title, "text": text})
    return chunks


def build_chunks(strategy, size, overlap):
    fn = chunk_by_heading if strategy == "heading" else chunk_fixed
    chunks = []
    for doc in load_documents():
        chunks.extend(fn(doc, size, overlap))
    for i, c in enumerate(chunks):
        c["id"] = i
    return chunks


def index_dir(strategy, size):
    return config.OUTPUT_DIR / f"index_{strategy}_{size}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--strategy", default=config.CHUNK_STRATEGY, choices=["fixed", "heading"])
    parser.add_argument("--size", type=int, default=config.CHUNK_SIZE)
    parser.add_argument("--overlap", type=int, default=config.CHUNK_OVERLAP)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    chunks = build_chunks(args.strategy, args.size, args.overlap)
    if not chunks:
        raise SystemExit(f"没有读到资料，请把教材/课件放进 {config.DATA_DIR}")
    lengths = [len(c["text"]) for c in chunks]
    print(f"{len(chunks)} chunks, avg {sum(lengths) // len(lengths)} chars, max {max(lengths)}")

    out = index_dir(args.strategy, args.size)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "chunks.jsonl", "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    if args.dry_run:
        print(f"dry run：切片已写入 {out / 'chunks.jsonl'}，打开检查切得是否合理")
        return

    from llm import embed
    vectors = embed([c["text"] for c in chunks])
    (out / "vectors.json").write_text(json.dumps(vectors), encoding="utf-8")
    print(f"索引已保存到 {out}")


if __name__ == "__main__":
    main()
