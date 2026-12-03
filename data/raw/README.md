# 课件目录

本目录已放置《操作系统》课程课件作为示例，开箱即可建库试用。你可以随意**替换 / 增删**为自己的资料，不影响程序运行。

支持格式：

| 格式 | 说明 |
|---|---|
| `.md` / `.txt` | 纯文本 / Markdown，直接读取 |
| `.pdf` | 有文字层的 PDF；**扫描版（图片型）读不出文字，需要先 OCR 成文字** |
| `.pptx` | PowerPoint 新格式，直接解析 |
| `.ppt` | 老格式，会自动用 LibreOffice 或 PowerPoint（Windows）转成 `.pptx` 再解析 |

替换后重新建索引即可：

```bash
python ingest.py --strategy heading --size 500
```

索引会生成到 `output/`（已被 `.gitignore` 排除，不入库）。

> 若上传到公开仓库，请确认课件内容你有权分享（例如老师课件可能涉及版权）。
