# Project Rules — Just a Simple Reader

本地单机「分栏溯源阅读器」。改动前先读完本文件；这里写的是不能被顺手改坏的契约。

## 常用命令

```bash
# 生产式启动：先构建前端，再由 FastAPI 同时服务页面与 API
./start.sh

# 开发模式：Vite 5173 + FastAPI 8000
./dev.sh

# 最小回归检查：后端 pytest + pip check + 前端 typecheck/build
./check.sh

# 仅后端测试
cd backend && .venv/bin/python -m pytest tests -q

# 仅前端检查
cd frontend && npm run typecheck && npm run build
```

- 数据目录：`backend/data/docs/`，是**可重建缓存**，不提交 Git。
- 依赖锁：`frontend/package-lock.json`、`backend/requirements.lock`；升级依赖必须同步更新锁文件。
- 测试样例：`backend/tests/fixtures/reader-smoke.pdf`；不要修改它而不更新测试。

## 架构契约（DO NOT BREAK）

### 1. 坐标与 Chunk

- 所有 `bboxes` 坐标以页面左上角为原点，按页面宽高归一化到 `0.0 ~ 1.0`，保留 4 位小数。
- 一个 Chunk 的每个原始文本块保留一个独立矩形；**绝不能**把双栏内容合并成一个跨栏大矩形。
- Chunk 只在页内合并，不跨页。抽取只使用 `page.get_text("blocks")` 的文本块（`block_type == 0`）。
- `chunks.json` 的字段名保持向后兼容：`id`、`doc_id`、`doc_name`、`page`、`text`、`bboxes`。
- 前端高亮、引用跳转和缩放对齐都依赖这个结构；改坐标定义等于破坏核心卖点。

### 2. 文档元数据与资料类型

- `meta.json` 关键字段：`id`、`name`、`kind`、`pages`、`chunk_count`、`size`、`created_at`。
- `kind` 只允许 `textbook` / `reference`，缺失时按 `textbook` 兼容读取。
- 颜色契约：
  - `textbook` → 引用角标与高亮框 `#2563EB`（蓝）
  - `reference` → 引用角标与高亮框 `#D97706`（琥珀橙）
- 原始 PDF 保存为每个文档目录下的 `source.pdf`；不要依赖外部数据库。
- 资料库的“勾选”决定检索范围；“当前展示”是独立状态。点击跨文档引用时必须自动切换展示文档、保留聊天记录并定位高亮。

### 3. `/api/chat` SSE 协议

事件顺序固定：

```text
citations → delta* → (error?) → done
```

- `citations` 必须是第一条事件，`data` 为 `{ "c1": {chunk}, ... }` 映射；编号从 `c1` 开始。
- 文本增量使用 `delta`；失败时可以在已输出内容后发 `error`；最后仍必须发 `done`。
- 禁止改变事件顺序、字段名或把引用映射拆成另一个接口；前端流解析器和 [c1] 角标依赖这个协议。
- 请求使用 `doc_ids` 表示勾选范围；`doc_id` 仅保留单资料兼容。Snip 使用可选字段 `image_base64`、`page`、`page_text`、`snip_doc_id`。
- 模型配置可以来自请求体、`X-Base-URL`/`X-API-Key`/`X-Model` 或后端 `.env`，优先级为请求体 → 请求头 → `.env`。不要记录 API Key。
- `POST /api/documents` 使用 multipart `file` + `kind`；`kind` 的取值和持久化字段不要改名。其余文档 / 文件读取接口保持现状。

### 4. PDF 渲染与离线资源

- `pdfjs-dist` worker 必须通过 Vite 从本地包导入（`pdf.worker.min.mjs?url`）；**禁止 CDN**。
- 扫描版 OCR 是 `tools/ocr/` 下的**可选离线工具**；禁止把 PaddleOCR/PaddlePaddle 导入 FastAPI 运行时或写入主 requirements。OCR 产物是普通可检索 PDF，公式仍走 Snip。
- CMap、标准字体、WASM、ICC 资源由 `frontend/scripts/copy-pdf-assets.mjs` 复制到 `frontend/public/pdfjs/`，运行时只走本地静态服务。
- 页面以 `<canvas>` 渲染，高亮层用归一化百分比叠加；缩放后 overlay 必须与 canvas 同步，不能出现坐标漂移。
- 不要换成 `react-pdf-highlighter` 或引入外部 PDF 查看器。

### 5. Snip-to-Ask

- 裁剪必须来自当前页已渲染的 canvas，输出原始 PNG Base64（不带 `data:` 前缀）；同时提取整页文字。
- 前端发送 `image_base64`、`page`、`page_text`、`snip_doc_id`、`question`；后端用 OpenAI Vision 的 `image_url` 消息与页面文字一起发给模型。
- 图片只随请求使用，不写入后端磁盘；不要悄悄改成持久化图片库。
- Snip 需要视觉模型；错误服务端返回清晰错误，不让前端崩溃。

### 6. Markdown 引用与复制卡片

- Markdown 里的 `[c1]` 必须渲染为可悬停预览、可点击跳转、可键盘聚焦的角标；流式未闭合的 `[c` 不能报错或闪烁。
- 引用角标、标点和流式光标的行为视为 UI 契约；改动后必须测试流式、Hover Peek、点击跳转。
- “复制 Markdown 卡片”只在浏览器端生成，来源清单只包含本次回答实际引用到的 `[cN]`；格式保持 `> [!quote]` callout。不要加编辑器。
- `localStorage` 只存 API 配置和上次展示文档；不要把 API Key 写入仓库或后端数据。

## 迭代纪律

- 只修改当前任务严格需要的文件；加后端逻辑时不要顺手重写不相关 UI。
- 每个可用状态提交一次。较大功能先开分支；连续 2–3 次修不好就回到干净提交，换清晰描述重来，不在烂补丁上继续叠。
- 涉及坐标、SSE、缩放或引用链路的改动：先跑 `./check.sh`，再手测：
  1. 上传 `backend/tests/fixtures/reader-smoke.pdf`；
  2. 将 PDF 放大到约 150%，点击 `[c1]`，确认高亮框与段落对齐；
  3. 刷新浏览器，确认已上传资料列表和 API 设置仍在；
  4. 涉及 Snip/多资料/复制时，再走对应路径。
- 单文件过大或 AI 频繁改错时，单独开“纯重构”任务，明确禁止新增功能。
- 数据 schema 变更必须有兼容读取或迁移说明；否则把 `backend/data/docs` 当缓存清空并重新导入，不能静默破坏旧 JSON。
- 新增依赖必须更新锁文件并通过离线/本地资源检查；不要新增 CDN、Docker、外部数据库、向量数据库或服务端会话存储。
- 不提交 `backend/data/`、`.env`、`node_modules/`、`dist/`、缓存、`__pycache__`、测试临时文件。
- 保持冷启动即可用：`./start.sh` 是最终入口；不要让测试或开发进程成为运行前提。
