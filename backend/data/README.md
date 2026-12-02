# backend/data — 可重建缓存

这里不是源代码，也不是唯一真相源。原书 / 论文请保留在你的书库、Zotero 或固定资料目录中。

```text
backend/data/docs/<doc_id>/
├── source.pdf    # 上传时的原始 PDF
├── meta.json     # 文件名、资料类型、页码、Chunk 数
└── chunks.json   # 带归一化 bboxes 的检索片段
```

- 安全清空并重新上传即可重建：`rm -rf backend/data/docs/*`（保留 `.gitkeep`）。
- 升级解析器或修改 Chunk 结构时，优先做向后兼容读取；否则请明确清空缓存并重新导入，不能静默破坏旧 JSON。
- 绝不提交 `backend/data/docs/` 中的 PDF、用户的原始资料、`.env` 或 API Key。
- 该目录仅由本地服务使用，根目录 `.gitignore` 已将文档内容排除。
