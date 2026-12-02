# backend/data — 可重建缓存

这里不是源代码，也不是唯一真相源。原书 / 论文请保留在你的书库、Zotero 或固定资料目录中。

```text
backend/data/
├── app.db                    # SQLite（WAL）：文档、分块、标注、任务、导师会话、卡片、复习日志
├── docs/<doc_id>/
│   └── source.pdf|source.epub
└── lancedb/                  # 检索索引，可由 app.db 与原始文件重建
```

- 旧版（0.1）的 `docs/<doc_id>/meta.json` + `chunks.json` 会在启动时自动导入一次，旧文件保留不动。
- 换机或留档：用「复习 → 统计 → 下载完整备份」，或 `GET /api/export/backup.zip`；包内含 `app.db` 与 `docs/`，不含可重建的 `lancedb/`。
- 安全清空并重新上传即可重建：先停服务，再删除 `app.db*`、`lancedb/` 与 `docs/` 下的文档目录（保留 `.gitkeep`）。
- 升级解析器或修改分块结构时，优先做向后兼容读取；否则请明确清空缓存并重新导入，不能静默破坏旧数据。
- 绝不提交 `backend/data/` 中的原文件、`.env` 或 API Key。
- 该目录仅由本地服务使用，根目录 `.gitignore` 已将内容排除。
