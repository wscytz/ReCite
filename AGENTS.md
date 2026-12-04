# Project Rules — ReCite

本地「分栏溯源阅读器」，也是「个人 AI 学习助手」的阅读与检索主干。产品名是 ReCite；`jsr` / `justasimple-reader` 前缀属于持久化标识（本地设置键、标注 URN、Obsidian 导出前缀、Anki 同步标签、包名），**不要**为了品牌统一而改掉。改动前先读完本文件；这里写的是不能被顺手改坏的契约。

## 常用命令

```bash
# 生产式启动：构建前端，再同时拉起 FastAPI、解析 Worker，并服务页面与 API
./start.sh

# 开发模式：Vite 5173 + FastAPI 8000 + Worker
./dev.sh

# 最小回归检查：后端 pytest + 依赖一致性 + 前端 typecheck/build
./check.sh

# 后台能力自检：上下文检索 / 重排 / 播客 / ffmpeg（只读，不启动服务）
./doctor.sh
./doctor.sh --strict

# 仅后端测试
cd backend && uv run pytest tests -q

# 仅解析 Worker（API 已由别处启动时）
cd backend && uv run python -m app.worker

# 仅 MCP Server（stdio，供支持 MCP 的客户端调用）
cd backend && uv run python -m app.mcp_server

# 仅前端检查
cd frontend && npm run typecheck && npm run test && npm run build
```

- 桌面壳：`./desktop.sh dev` 调试、`./desktop.sh build` 构建 `.app/.dmg`（需本机安装 Rust、`cargo-tauri`、Node 与 uv；产物在 `src-tauri/target/release/bundle/macos/`）。壳只负责受管 `uv` 运行时、`READER_DATA_DIR`/`READER_ENV_FILE`、API/Worker 生命周期与窗口，不承载业务逻辑。

- 依赖由 uv 管理：`backend/pyproject.toml` + `backend/uv.lock` 是真相源。API 运行时依赖与 Worker 依赖（`worker` 组，含 Docling）分组声明。
- 数据目录 `backend/data/`，全部**不提交 Git**：
  - `docs/<doc_id>/source.pdf` 或 `source.epub`：上传的原始文件。
  - `app.db`：SQLite（WAL）。文档、Chunk、标注、任务队列的真相源。
  - `lancedb/`：检索索引，可随时由 `app.db` 重建。
- 测试样例：`backend/tests/fixtures/reader-smoke.pdf`；不要修改它而不更新测试。

## 架构契约（DO NOT BREAK）

### 1. 坐标与 Chunk

- 所有 `bboxes` 坐标以页面左上角为原点，按页面宽高归一化到 `0.0 ~ 1.0`，保留 4 位小数。
- 一个 Chunk 的每个原始文本块保留一个独立矩形；**绝不能**把双栏内容合并成一个跨栏大矩形。
- Chunk 只在页内合并，不跨页。PDF 快速通道的文本仍来自 `page.get_text("blocks")` 的文本块（`block_type == 0`）；同一个块被拆成多个 chunk 时，`bboxes` 改用 `page.get_text("dict")` 的 lines 级矩形按行归并，禁止让每个拆分块复用整块外包矩形。Docling 通道对拆分 item 也用 `parsers/lineboxes.py` 的文本对齐取行级矩形，对不上时回退 item bbox。
- 文件名含 `.ocr.pdf` 的扫描产物使用更细的分块（`OCR_CHUNK_MAX_CHARS`，默认 120 字），让引用只覆盖几行；普通 PDF 仍用 450 字。改这个值后要重新解析已有资料才生效。
- Chunk 的 API 字段名保持不变：`id`、`doc_id`、`doc_name`、`page`、`text`、`bboxes`；`id` 形如 `{doc_id}_p{page}_{序号}`。EPUB Chunk 额外带 `cfi`（EPUB CFI 定位）与 `heading`（所在章节标题），`page` 为章节序号。
- 前端高亮、引用跳转和缩放对齐都依赖这个结构；改坐标定义等于破坏核心卖点。
- Chunk 现存于 SQLite `chunks` 表，不再写 `chunks.json` / `meta.json`。旧目录在启动时自动导入一次，不原地改写旧 JSON。

### 2. 文档元数据与资料类型

- 文档元数据关键字段：`id`、`name`、`kind`、`format`、`pages`、`chunk_count`、`size`、`created_at`、`status`、`error`。
- `kind` 只允许 `textbook` / `reference`，缺失时按 `textbook` 兼容读取。`format` 只允许 `pdf` / `epub` / `md`。
- `status` 取 `queued`（已入队）→ `parsing`（解析中）→ `ready`；失败为 `failed`，原因写入 `error`。只有 `ready` 的资料参与问答与检索。
- 颜色契约：
  - `textbook` → 引用角标与高亮框 `#2563EB`（蓝）
  - `reference` → 引用角标与高亮框 `#D97706`（琥珀橙）
- 原始文件保存为每个文档目录下的 `source.pdf` / `source.epub` / `source.md`。
- 存储只有嵌入式本地文件：SQLite + LanceDB。不要引入需要单独部署的数据库服务。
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
- 模型配置可以来自请求体、`X-Base-URL`/`X-API-Key`/`X-Model` 或后端 `.env`，优先级为请求体 → 请求头 → `.env`。若请求显式指定了与后端 `.env` 不同的 `base_url`，**禁止**把后端 `.env` 的 `OPENAI_API_KEY` 继承给该外部地址。没有真实 Key（`local` / `ollama` 等占位值不算）也没有非默认 Base URL 时，必须在检索之前直接返回「未配置模型」，禁止用占位 Key 默认调用云端。不要记录 API Key，不要把 Key 写进数据库或任务载荷。
- `POST /api/documents` 使用 multipart `file` + `kind`；`kind` 的取值和持久化字段不要改名。上传接口只落盘并入队，立即返回 `status: "queued"` 的元数据，不同步解析。

### 4. 任务队列与 Worker

- 文档解析、向量化、重建索引一律不在 API 进程里执行；唯一入口是 SQLite `jobs` 表 + `app.worker`。
- Worker 是独立子进程；每个重型任务再放进单独的子进程运行，单个损坏文件崩溃或内存溢出不能拖垮 Worker，更不能影响 API。
- 任务必须可重入：同一文档同一类型的待处理任务只存在一条；失败重试从 `checkpoint` 续跑，已完成的部分不重做。
- 任务失败要把可读的原因写进 `documents.error`，不能留下永远 `parsing` 的资料。
- `./start.sh` / `./dev.sh` 必须同时拉起 Worker；API 进程要能通过心跳判断 Worker 是否在线并告诉前端。
- Docling、torch 等重型依赖只属于 `worker` 依赖组；**禁止**在 `app.main` 的导入路径里出现它们。

### 5. 检索

- 主通道是 LanceDB 全文检索，分词器固定 `base_tokenizer="icu"`；配置了向量模型时升级为「向量 + 全文 + RRF」混合检索。
- 未配置向量模型时必须照常可用（纯全文）；中文双字词（如「梯度」「周末」）必须能命中，这是回归测试项。
- LanceDB 不可用或查询出错时，回退到内存 jieba + BM25；两条通道返回同一种 Chunk 结构、同样的 Top-6 顺序语义。
- LanceDB 默认会把读句柄钉在旧版本；任何读取前必须 `checkout_latest()`，否则 Worker 刚写入的内容搜不到。
- 向量模型不配置就不产生任何向量调用；更换向量模型（维度或名称变化）后旧向量全部作废并重建。
- `GET /api/search` 直接复用同一条检索通道（LanceDB ICU / 混合 / BM25），只读且不调用对话模型；未配置对话模型时也必须可用。

### 6. PDF / EPUB 渲染与离线资源

- `pdfjs-dist` worker 必须通过 Vite 从本地包导入（`pdf.worker.min.mjs?url`）；**禁止 CDN**。EPUB 使用 foliate-js 渲染：该库因 WebKit 事件缺陷在内部 iframe 中同时设置 `allow-same-origin` 与 `allow-scripts`，因此 FastAPI 必须在 `/`、`/index.html` 及所有 SPA 回退入口下发严格 CSP（`script-src 'self' 'wasm-unsafe-eval'`、`connect-src 'self'`、`frame-ancestors 'none'`）与 `X-Frame-Options: DENY`，阻止书本脚本执行与外联。`/api/*` 拒绝非本机 `Origin`。
- 扫描版 OCR 是 `tools/ocr/` 下的**可选离线工具**；禁止把 PaddleOCR/PaddlePaddle 导入 FastAPI 运行时或写入主依赖。OCR 产物是普通可检索 PDF，公式仍走 Snip。
- CMap、标准字体、WASM、ICC 资源由 `frontend/scripts/copy-pdf-assets.mjs` 复制到 `frontend/public/pdfjs/`，运行时只走本地静态服务。
- 页面以 `<canvas>` 渲染，高亮层用归一化百分比叠加；缩放后 overlay 必须与 canvas 同步，不能出现坐标漂移。
- 视口缓冲区之外的页面必须卸载画布并释放位图（宽高置 0）；切换或关闭文档时必须销毁 PDF 文档实例。
- 不要换成 `react-pdf-highlighter` 或引入外部 PDF 查看器。

### 7. 定位标注（W3C Web Annotation）

- 每条 Chunk 的定位信息按 W3C Web Annotation Data Model 的 selector 组织，存 SQLite `chunks.selectors_json`；用户手动高亮存 `annotations` 表，整条注解 JSON 原样保存。
- PDF：`FragmentSelector`（`page=N`，`conformsTo` RFC 3778）+ `SVGSelector`（viewBox `0 0 1000 1000` 的归一化矩形）。
- EPUB：`FragmentSelector`（`epubcfi(...)`，`conformsTo` EPUB CFI 规范）。
- Markdown：`FragmentSelector`（`section=N` 或 `section=N;line=S-E`，`conformsTo` `urn:recite:markdown-section`）；`page` 对应 1 基小节序号。大表格切片必须在每个分块重复表头与分隔行，代码块不拆断，代码块内的 `#` 不得误判为标题。
- 伴读边注（`POST /api/explain`）支持 `hint` / `expand` / `verify` 三种分层模式；`verify` 对照检索时必须排除当前文档自身、仅引用库内其他已就绪资料；结果由用户显式确认才钉入 SQLite `annotations` 或转待审复习卡，禁止自动写入。
- **每条定位都必须冗余保存 `TextQuoteSelector`**（`exact` + `prefix` + `suffix`）；CFI 或版面失效时，前端用引文在章节内重新定位高亮。
- `PATCH /api/documents/{id}/annotations/{annotation_id}` 只更新 `body` 与 `motivation`（保留 `target` 与 `created`）。前端渲染 `SVGSelector` 时必须严格解析归一化 `<rect>` 坐标并用普通 React 元素叠加，**禁止**注入原始 SVG 或使用 `dangerouslySetInnerHTML`；从标注「加入复习」只能创建 `pending` 卡片。
- 不要给不同格式各建一套互不兼容的标注结构。

### 8. Snip-to-Ask

- 裁剪必须来自当前页已渲染的 canvas，输出原始 PNG Base64（不带 `data:` 前缀）；同时提取整页文字。
- 前端发送 `image_base64`、`page`、`page_text`、`snip_doc_id`、`question`；后端用 OpenAI Vision 的 `image_url` 消息与页面文字一起发给模型。
- 图片只随请求使用，不写入后端磁盘；不要悄悄改成持久化图片库。
- Snip 需要视觉模型；框选提问可单独配置 `OPENAI_VISION_MODEL`，仅当请求未提供自己的 Base URL / Key 时优先于主模型，避免把后端模型名发到浏览器选择的其他提供方。错误服务端返回清晰错误，不让前端崩溃。

### 9. Markdown 引用、复制卡片与图表

- Markdown 里的 `[c1]` 必须渲染为可悬停预览、可点击跳转、可键盘聚焦的角标；流式未闭合的 `[c` 不能报错或闪烁。
- 引用角标、标点和流式光标的行为视为 UI 契约；改动后必须测试流式、Hover Peek、点击跳转。
- “复制 Markdown 卡片”只在浏览器端生成，来源清单只包含本次回答实际引用到的 `[cN]`；格式保持 `> [!quote]` callout。不要加编辑器。
- 思维导图用 ```markmap 代码围栏，流程/时序/状态图用 ```mermaid 代码围栏；两者都由本地打包的库渲染，不走 CDN。
- Mermaid 固定 `securityLevel: 'strict'`、`startOnLoad: false`；渲染前清空容器旧 SVG。**禁止** `securityLevel: 'loose'`。
- 流式输出期间未闭合的图表围栏只显示占位，**绝不**对半截代码调用解析。
- Mermaid 渲染顺序固定：首词必须是合法图类型 → 解析 → 失败则把源码和报错交给轻量模型修复一次 → 仍失败则显示源码并可手动重试。
- `localStorage` 只存 API 配置和上次展示文档；不要把 API Key 写入仓库或后端数据。

### 9.5 交互实验沙箱（artifact 围栏）

- 只有 ```artifact 围栏进入沙箱渲染；普通 Markdown、代码围栏与 mermaid/markmap 不走这条路。
- 宿主固定为 `frontend/public/sandbox.html`；主页面用 `<iframe sandbox="allow-scripts" src="/sandbox.html">` 加载。**禁止**同时加 `allow-same-origin`，**禁止**把模型 HTML 注入主页面 DOM，**禁止**在主页面直接对模型输出用 `srcdoc`（会继承主页面的严格 CSP，且边界更差）。
- 沙箱文档与包装文档都必须带零外联 CSP：`default-src 'none'`、`script-src 'unsafe-inline' blob:`、`style-src 'unsafe-inline'`、`img-src data: blob:`、`connect-src 'none'`、`frame-src 'none'`、`form-action 'none'`、`base-uri 'none'`、`object-src 'none'`、`worker-src 'none'`。
- 注入的 bootstrap 只做三件事：拦截 `<a>` 点击、阻止表单提交、用 ResizeObserver 向父页面发送 `{type:'artifact-resize', height}`。
- 父页面必须校验 `event.source === iframe.contentWindow`、消息类型与有限数值高度，并把高度限制在 120–900px；其他消息一律忽略。**禁止**根据沙箱消息执行跳转、写存储或改全局状态。
- 模型输出必须自包含：无外部 URL / CDN / 远程图片 / 远程字体，无 localStorage / cookie / parent/top/opener / 表单 / 页面跳转，不依赖 `100vh`；引用角标写在围栏外的正文里。
- 流式输出时未闭合的 artifact 围栏只显示「交互实验生成中」占位，绝不对半截 HTML 建 iframe。

### 9.6 声明式组件（chart / compare / quiz）

- 只有 ```chart、```compare、```quiz 三种围栏进入声明式渲染；围栏内必须是严格 JSON，禁止 HTML、注释、尾逗号与额外说明。
- 字段契约：
  - `chart`：`{"type":"bar|line|pie","title?":"...","x":["..."],"series":[{"name":"...","data":[1,2]}],"yLabel?":"..."}`；bar/line 的 `x` 与每个 `series.data` 等长；pie 只能有一个 series，`x` 是扇区名。
  - `compare`：`{"title?":"...","columns":["..."],"rows":[["..."]]}`；每行单元格数必须等于 `columns`。
  - `quiz`：`{"question":"...","options":["..."],"answer":0,"explanation?":"..."}`；`answer` 是正确选项的 0 基下标。
- 前端用 Zod 严格校验（`strictObject`）；校验失败只能显示「组件数据未通过校验」与原始源码，**禁止**吞掉错误或渲染半成品。
- 组件由固定 React 组件渲染；禁止把围栏内容当代码执行，禁止 `dangerouslySetInnerHTML`。
- ECharts 只从 `echarts/core` 按需注册 bar/line/pie 与必要组件，并保持独立懒加载 chunk；禁止把完整 `echarts` 或图表库打进主包。
- 围栏内不出现 `[cN]`；引用角标写在围栏外。
- 流式输出时未闭合的这些围栏只显示「组件生成中」占位。
- 测验卡的「加入复习」只能创建 `pending` 卡片，**禁止**直接启用或写复习日志；来源取当前回答的第一条引用（没有引用就留空）。
- 学习统计的 `daily` / `ratings` 计入所有已发生的复习（含后来撤销的），`retention` 只计有效复习；日期按本地日历日分桶。这个口径写在 `/api/review/stats` 的实现与界面说明里，不要悄悄改成两套。

### 10. 苏格拉底导师与复习调度

- 问答有两种模式：`quick`（默认，与旧行为完全一致）与 `socratic`。只有 `socratic` 会读写导师会话。
- 导师状态机固定为 `diagnostic → scaffolding → retrieval_check → consolidation`，另有 `complete` 终态。状态与 `attempt_count` 由后端代码维护，**不允许**交给模型或前端自行判断。
- 硬约束写在代码里：`scaffolding` 且 `attempt_count < 2` 且未主动查看解析时，系统提示必须禁止透露最终结论；达到 2 次后只解除封锁，不强制揭示。
- 模型用回复首行的机器可读行报告判定：`<<TUTOR verdict=correct|partial|wrong misconception=...>>`。后端必须在流式输出中剥掉这一行；解析失败时按“未判定”处理，状态保持不变。
- SSE 顺序扩展为 `citations → tutor? → delta* → (error?) → done`。`tutor` 事件只在 `socratic` 模式出现，且必须排在第一条 `delta` 之前；`quick` 模式的事件序列不变。
- 导师会话只保存教学状态（阶段、尝试次数、当前探测题、文档范围），不保存 API Key，也不承担登录会话职责；对话正文仍由前端随请求携带（最多 20 条）。
- 卡片复习采用**只追加**日志：`reviews` 表只插入、不改写。误评撤销是追加一条 `op='undo'` 并指向被撤销的 `seq`；卡片当前 FSRS 状态永远由日志重放得出，不把重放结果当作唯一真相。
- 卡片状态只允许 `pending`（待审收件箱）→ `active`（参与调度）/ `suspended`。只有 `active` 卡片进入复习队列与就绪度统计。
- FSRS 参数：默认牌组追问保留率 0.85；距考试 30 天内自动改为 0.90，并把最大间隔截断为剩余天数的一半（至少 1 天）。学习/重学步长保持 1 天以内。
- 卡片来源带 `chunk_id` 时，复习面板可跳到原文：`GET /api/chunks/{chunk_id}` 只读返回该 chunk（含 bboxes 与 selectors），前端必须复用既有 highlight / 引用跳转链路，禁止另建一套定位。
- 牌组：`default` 不可删除；删除牌组前必须没有卡片；卡片通过 `PATCH /api/cards/{id}` 的 `deck_id` 移组。复习队列按 `deck_id` 过滤，学习统计仍是全库口径。
- 复习快捷键只在「今日复习」标签生效：空格 / Enter 显示答案，1–4 评分，U 撤销；焦点在 input / textarea / select 时不拦截。
- 考期、保留率与卡片内容属于用户数据，存 SQLite，不存 `localStorage`；`localStorage` 仍只放 API 配置与上次展示文档。

### 11. 导出与备份

- `GET /api/export/backup.zip` 必须用 SQLite 在线备份 API 生成一致性快照，不能直接复制可能处于 WAL 状态的 `app.db`；压缩包包含 `app.db`、`docs/` 原始文件与 `manifest.json`，排除 `lancedb/`（可重建）。
- 临时 zip 写到系统临时目录，响应后用 BackgroundTask 删除；不要把备份留在 `backend/data/`。
- `GET /api/export/cards.md` 只读：按状态分组导出卡片正反面、来源与到期时间；不修改任何表。
- `GET /api/export/cards.apkg` 只导出卡片文本（front / back / source），默认只含 `active`；GUID 固定用 card id，重复导入不会重复建卡；不得声称迁移 FSRS 调度状态（Anki 会把它们当新卡）。临时包同样用 BackgroundTask 删除。
- 导出接口只读，不写数据库、不改任务队列，也不得触发解析、索引或模型调用。
- `GET /api/export/annotations.md`：按资料分组导出全部标注，每条保留 `TextQuoteSelector` 引文、备注与标签，并附「回到原文」链接；链接前缀取下载请求的 `base_url`，**禁止**写死端口。用户文字必须转义 HTML 尖括号与行首的列表 / 标题 / 引用 / 围栏符号，不能让笔记变成 Markdown 结构或注入 HTML。
- `GET /api/export/library.json`：一份可移植的全量学习数据，含资料元数据与目录、标注（原始 W3C JSON）、牌组、卡片及重放后的 FSRS 状态、只追加的复习日志、导师会话、白板与播客脚本。**禁止**包含原文分块、`settings`、用量计数、绝对路径与任何密钥。多表读取放在同一事务里，保证是同一时刻的快照。`format` / `version` 是外部格式契约，改结构必须升版本。
- 新增的导出按钮放在「复习 → 统计」的下载区，和旧导出并排；不要另建入口。

### 12. MCP Server

- `app/mcp_server.py` 通过 stdio 暴露本地资料库；只读同一份 SQLite，不调用模型、不发网络请求（`search_library` 固定 `local_only=True`，跳过外部 embedding 与 rerank），也不改写检索索引。
- 工具名与参数是外部客户端契约：`search_library`、`list_documents`、`get_chunk`、`get_document_text`、`list_cards`、`create_card`、`get_weak_cards`、`get_review_summary`。改签名要同步 README 的配置示例。
- `create_card` 只能创建 `pending` 卡片，**禁止**直接启用或写复习日志；其余工具只读。
- MCP 服务不得导入 `app.main`、Docling 或任何 Worker 重型依赖；不得输出 API Key、`.env` 内容或绝对路径以外的私密信息。
- 回到原文的链接是契约的一部分：`search_library` 的每条结果、`get_chunk` 的片段与 `list_documents` 的每个资料都带 `reader_url`（`?doc=<id>&chunk=<chunk_id>&page=<n>`），从 Zotero 导入的 PDF 另带 `zotero_url`。前缀取自 `READER_URL`（默认 `http://127.0.0.1:8000`），**只允许本机回环地址**；配置成其他主机、带凭据或查询串时不输出链接，不得回退到任何远程地址。MCP 进程导入 `zotero` 只为拼链接，不向 Zotero 发请求。
- `search_library` 沿用 `/api/search` 的命中语义：查询没有命中时返回空结果，不返回零分片段。
- 前端深链接 `?doc=&chunk=&page=` 只接受严格的资料 id、片段 id 与正整数页码；`chunk` 不属于 `doc` 时忽略。落地只走既有 `handleJump` → `highlight` 链路，**禁止**另建一套定位；链接只消费一次，随后用 `replaceState` 清掉查询串。EPUB 的 `page` 是章节序号（与 chunk 的 `page` 一致），复制章节链接时取该章第一个片段，定位仍靠它的 CFI。
- 运行方式固定为 `cd backend && uv run python -m app.mcp_server`；依赖 `mcp` 已加入主依赖。

### 13. 上下文检索与重排（Phase 3）

- 上下文只在索引侧生成与使用：每个 Chunk 的 `context` 存在 SQLite 独立列，拼接进 LanceDB 全文与 embedding 的索引文本；送入回答模型的 `<sources>` 仍然只用 `text`，**禁止**把 `context` 拼进提示词。
- 上下文由 Worker 的 `contextualize` 任务生成，模型配置只读后端 `.env`（`OPENAI_*`，优先 `OPENAI_LIGHT_MODEL`）；**禁止**把 API Key 写进 job payload、数据库或前端可见字段。前端里的模型设置不参与后台索引。
- 未显式设置 `CONTEXTUAL_RETRIEVAL=1` 时不产生任何模型调用；没有后端模型配置时文档保持 `context_state=none`，接口返回清晰原因。
- `documents.context_state` 只允许 `none` / `queued` / `generating` / `ready` / `failed`；`context_error` 存可读失败原因。重解析把状态重置为 `none`，但不删除已有的上下文缓存。
- 每个 Chunk 的上下文按 `(doc_id, text_hash)` 缓存；重解析后文本未变的 Chunk 直接复用，不重复调用模型。
- 生成时必须把整篇文档（或窗口）作为稳定前缀、Chunk 作为可变尾部，以利用提供方的自动提示缓存；用量写入 `llm_usage`，`cached_tokens` 只从 provider usage 读取，**禁止**估算。
- 上下文摘要禁止复述原文、禁止回答问题、禁止引入资料外事实；模型输出空串或多余前缀时先清洗，清洗后为空则退回到「第 N 页 · 章节」式元数据上下文。
- 重排（rerank）可选：只有配置 `RERANK_BASE_URL` + `RERANK_MODEL` 时启用；先召回候选 Top-30，再按重排返回的 0 基下标取 Top-6。重排超时或报错必须回退原顺序，绝不阻断问答。
- `GET /api/contextual/stats` 的缓存命中率 = `cached_tokens / prompt_tokens`（没有输入 token 时为 0），只统计 `purpose='contextual'` 的调用。
- 自动触发：`handle_index` 成功后，若功能可用、`CONTEXTUAL_AUTO` 未设为 `0` 且 `context_state=none`，入队 `contextualize`；上下文就绪后重新入队 `index`。`CONTEXTUAL_AUTO=0` 只保留手动触发，避免大文档在后台自动消耗大量 token。`failed` 不自动重试，由用户显式触发。

### 14. 空间白板（Phase 3）

- 白板是用户数据，存 SQLite `boards` 表；`graph_json` 保存 React Flow 风格的 `{nodes, edges}`，后端只做校验与存取，**禁止**在服务端做布局。
- `graph_json` 约束：节点 id 唯一；节点坐标是有限数值；每条边的 `source` / `target` 必须指向同板节点；单板最多 200 个节点、400 条边；单节点文本最多 2000 字；白板标题最多 120 字。
- 自动布局在浏览器里用 `elkjs`；不要把布局库放进后端依赖，也不要在保存时重写用户拖动过的坐标。
- 来源节点只保存 `chunk_id`、`doc_id` 与摘录；「跳到原文」复用 `GET /api/chunks/{id}` 与既有 highlight / 文档切换链路，**禁止**另建定位协议。
- 白板不触发模型调用、不读写检索索引、不改资料与卡片状态；白板接口只读写 `boards`。
- 前端用 `@xyflow/react` 渲染，白板对话框按需懒加载，避免进入主包；白板内容是用户输入，禁止用 `dangerouslySetInnerHTML`。
- 白板标题与图 JSON 存 SQLite，不写 `localStorage`；`localStorage` 仍只放 API 配置与上次展示文档。

### 15. 多角色播客（Phase 3）

- 播客生成只在 Worker 里跑：脚本由后端 `.env` 的 `OPENAI_*` 生成，TTS 由 `TTS_*` 配置调用（缺省沿用 `OPENAI_BASE_URL` / `OPENAI_API_KEY`）；API Key 不写进 job payload、数据库或前端字段。
- 脚本 JSON 固定为 `{"title":"...","turns":[{"speaker":"A"|"B","text":"..."}]}`；`turns` 为 4–60 条，单条不超过 800 字。解析必须先剥代码围栏，再尝试整体 JSON、首个平衡花括号对象、`A：/B：` 行式降级；全部失败要给出可读错误，**禁止**伪造脚本。
- TTS 走 OpenAI 兼容的 `POST /audio/speech`（`model`、`input`、`voice`、`response_format`）；两个说话人用 `TTS_VOICE_A` / `TTS_VOICE_B`。没有 TTS 配置或 ffmpeg 时接口返回清晰原因，不产生调用。
- 音频拼接固定为：每条台词解码为 44.1kHz 单声道 WAV，说话人轮换之间插入 400ms 静音，最后用 ffmpeg 做响度归一化并编码 MP3；**禁止**把不同采样率直接硬拼。
- `podcasts.timeline_json` 保存每条的 `start_ms` / `end_ms`；停顿不计入任何一条台词的区间。前端字幕高亮必须由 `audio.currentTime` 驱动，点击字幕定位，不自动播放。
- 音频写到 `backend/data/podcasts/<podcast_id>.mp3`，属于可重建产物；`app.db` 里的脚本与时间轴随备份保存，音频不强制进备份。删除播客必须同时删除音频文件。
- 播客接口只读写 `podcasts` 与音频文件；不得读写检索索引、文档状态、卡片或复习日志，也不得在读取时调用模型。

### 16. Phase 4 外部桥接边界

- Zotero 只走本机 `127.0.0.1:23119` 的本地 API，不引入远程 API Key。附件必须同时兼容 `imported_file`、`imported_url`（浏览器保存副本）与 `linked_file`：**禁止**假定文件在 `storage/<attachmentKey>/`。
- `linked_file` 的路径解析必须读取 Zotero 的链接附件基础目录配置，并处理 `attachments:` 相对前缀；解析后的真实路径必须落在允许的根目录内，越界或缺失时给出可读错误，**禁止**静默复制、移动或改写 Zotero 文件。
- 跳回 Zotero 一律使用附件自身的 `attachmentKey`：`zotero://open-pdf/library/items/{attachmentKey}?page={n}`；不要用父条目 key。
- Obsidian 只做隔离导出：唯一可写目录是 `OBSIDIAN_EXPORT_DIR`（必须是已存在的绝对路径；未配置即禁用，接口返回可读原因，按钮隐藏），**禁止**扫描、索引、读取或修改该目录之外的任何 Vault 文件；完整 Vault 桥接需另行授权。
- 每份资料只写 `jsr-<doc_id>.md`（doc id 必须通过 `store.is_valid_doc_id`）；内容每次从 SQLite 重建，重复导出按 ID 覆盖同一文件，不产生第二个文件。临时文件写在同一目录并原子替换，失败必须清理。
- 覆盖前必须拒绝符号链接；已存在的目标文件必须带 `jsr_generated: true` 标记，否则保留原文件并返回可读冲突，**禁止**覆盖手写笔记。
- 导出的 Markdown 必须带 YAML Frontmatter（至少 `jsr_doc_id`、`jsr_reader_url`、`jsr_generated`）与回跳链接；用户文字（含备注、标签、牌组名）一律走 `app/markdown.py` 的转义，不得让备注变成 HTML 或 Markdown 结构。修改或删除既有笔记仍禁止。
- Anki 同时支持离线 `.apkg` 导出与可选的 AnkiConnect（`127.0.0.1:8765`）手动推卡；AnkiConnect 只在用户显式点击时执行，不做后台自动同步，不改写本地 FSRS 日志，按 `jsr::card::<card_id>` 标签幂等更新。
- 所有桥接都是加法：Zotero / Obsidian / Anki 未启动或未配置时，阅读、检索、复习、白板与播客必须照常可用。
- Zotero「新存文献自动导入」默认关闭，只能由用户在对话框里显式打开；开关、基线与失败记录存 SQLite `settings`（`zotero.auto_import.*`）。开启时先把当前库的附件 key 记为基线，之后**只导入基线之外、且添加或修改时间不早于开启时刻**的附件；在阅读器里删除自动导入的资料后不得重新导入。手动导入与自动导入共用 `zotero_sync.import_attachment` 一条路径与一把锁，按 `attachmentKey` 幂等。
- 自动导入的后台循环只在 API 进程的 lifespan 里运行，未开启时不得扫描网络或写库；Zotero 未运行时静默跳过并把原因写入状态，不得抛错或重试风暴。单轮最多导入 3 篇，解析照常走 `jobs` + Worker，**禁止**在 API 进程里解析。每 10 分钟强制全量扫描一次，用于兜底分页提前停止可能漏掉的条目；全量扫描不得越过「不早于开启时刻」这条线。

## 迭代纪律

- 只修改当前任务严格需要的文件；加后端逻辑时不要顺手重写不相关 UI。
- 每个可用状态提交一次。较大功能先开分支；连续 2–3 次修不好就回到干净提交，换清晰描述重来，不在烂补丁上继续叠。
- 涉及坐标、SSE、缩放、引用链路、检索或 Worker 的改动：先跑 `./check.sh`，再手测：
  1. 上传 `backend/tests/fixtures/reader-smoke.pdf`，等到资料状态变为可用；
  2. 将 PDF 放大到约 150%，点击 `[c1]`，确认高亮框与段落对齐；
  3. 搜一个中文双字词，确认能命中；
  4. 刷新浏览器，确认已上传资料列表和 API 设置仍在；
  5. 涉及 Snip/多资料/复制/图表/EPUB 时，再走对应路径。
- 单文件过大或 AI 频繁改错时，单独开“纯重构”任务，明确禁止新增功能。
- 数据 schema 变更走 `backend/app/db.py` 里的版本迁移；旧 JSON 只导入不迁移改写。不能静默破坏已有资料。
- 新增依赖必须更新锁文件并通过离线/本地资源检查；不要新增 CDN、Docker、独立数据库服务或服务端会话存储。
- 不提交 `backend/data/`、`.env`、`node_modules/`、`dist/`、缓存、`__pycache__`、测试临时文件。
- 保持冷启动即可用：`./start.sh` 是最终入口；不要让测试或开发进程成为运行前提。
