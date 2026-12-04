# backend/data — 本地数据目录

这里存放本机运行时的资料库与学习数据，**不要提交 Git**，也不要把 `app.db` 当成可随意清空的临时缓存。

```text
backend/data/
├── app.db                    # SQLite（WAL）：用户数据真相源（文档元数据、分块、标注、卡片、牌组、复习日志、导师会话、白板、播客脚本、设置）
├── docs/<doc_id>/
│   └── source.pdf|source.epub # 导入的原始文件副本（原书/论文建议仍自行保留一份）
├── lancedb/                  # 检索索引（可随时删除，启动后自动从 app.db 重建）
└── podcasts/                 # 生成的双人播客 MP3（可重建产物）
```

- **不可随意删除的文件**：`app.db` 保存了全部标注、卡片、FSRS 复习日志、白板、播客脚本与设置；删除前务必先做完整备份。
- **换机或留档**：用「复习 → 统计 → 下载完整备份」，或 `GET /api/export/backup.zip`；包内含 `app.db` 与 `docs/`，不含可重建的 `lancedb/` 与播客音频。
- **只重建检索索引**：停服务后仅删除 `lancedb/`，重新启动即可自动排队重建，不会丢失标注、卡片与复习记录。
- **彻底清库重来**（会永久丢失全部学习记录）：确认已备份后停服务，再删除 `app.db*`、`lancedb/`、`podcasts/` 与 `docs/` 下的文档目录（保留 `.gitkeep`）。
- 旧版（0.1）的 `docs/<doc_id>/meta.json` + `chunks.json` 会在启动时自动导入一次，旧文件保留不动。
- 绝不提交 `backend/data/` 中的原文件、`.env` 或 API Key；根目录 `.gitignore` 已排除该目录内容。
