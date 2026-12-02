# Just a Simple Reader

本地运行的「分栏溯源阅读器」，也是个人 AI 学习助手的阅读与检索主干：左侧读 PDF 或 EPUB 原文，右侧向 AI 提问；回答中的 `[c1]` 角标可以悬停预览原文，点击后跨资料切换并高亮原始段落或 EPUB CFI 位置。

当前版本（0.2.0）在原有引用闭环之上，把解析与索引移出请求路径，换上了持久化任务队列、LanceDB 混合检索、EPUB 阅读器、图表渲染与 W3C 标准定位。

## 0.2 版做了什么

- **后台解析**：上传立即返回，文档进入 SQLite 任务队列；独立 Worker 进程（重型任务再放进一次性子进程）负责解析和建索引。损坏文件或内存问题只会结束这一批任务，API 不受影响。
- **可恢复**：解析按页提交，任务记录检查点；重试从断点继续，不重复劳动。
- **中文检索**：LanceDB 原生全文索引使用 ICU 分词器。「梯度」「周末」这类中文双字词能命中——默认分词器会静默返回零结果，这是回归测试项。
- **混合检索**：配置了向量模型时自动升级为「向量 + 全文 + RRF」；未配置时纯全文照常可用，索引故障时回退内存 BM25。
- **EPUB**：foliate-js 阅读器，按章节懒加载；引用跳转使用 EPUB CFI，文本引文作为备用锚点。
- **图表**：回答里的 ```mermaid 与 ```markmap 围栏由本地库渲染。Mermaid 固定 strict 安全级别，失败时把源码交给轻量模型修复一次，仍失败则显示源码并可重试。
- **W3C 定位**：每个分块与用户标注都按 W3C Web Annotation Data Model 存储定位（PDF：页码 + 归一化 SVG 矩形；EPUB：epubcfi），并冗余保存 TextQuoteSelector。
- **内容安全**：生产页面由 FastAPI 下发内容安全策略，阻断书本内联脚本与外联请求；已验证含恶意脚本的 EPUB 无法执行脚本或外发数据。
- **依赖与运行时**：后端改用 uv 管理（`backend/pyproject.toml` + `uv.lock`），API 运行时与 Worker 重型依赖分组；启动脚本同时拉起 API 与 Worker。

## 功能

### 阅读与引用

- 支持文本层 PDF 与 EPUB；上传后排队解析，资料状态在资料库中可见（解析中 / 失败 / 可用）。
- PDF 使用 PyMuPDF 原生文本层（毫秒级）或 Docling 版面模型两条通道；每个文本块保留自己的归一化坐标，双栏页不会合并成一个跨栏大矩形。
- EPUB 按 spine 顺序抽取章节，标题层级成为分块上下文；表格保留单元格、代码保留换行与缩进、图片与 MathML 保留替代文本。
- 检索默认取 Top-6 片段，编号 `c1`–`c6`；每段都带页码（EPUB 为章节号）与原文定位。
- 引用闭环：
  - 流式 Markdown 中的 `[c1]` 解析为可悬停预览、可键盘聚焦的角标；
  - 点击后 PDF 滚动到对应页并按归一化 bbox 高亮 1.8 秒后保留淡色；EPUB 用 CFI 定位并高亮对应文本；
  - 引用属于另一份资料时，左侧自动切换资料并定位，聊天记录保留。
- PDF 支持缩放与适合宽度；视口外的页面会卸载画布并主动释放位图。
- API 配置保存在浏览器 `localStorage`，不重启后端即可切换服务。

### 框选提问（Snip-to-Ask，PDF）

- 工具栏「框选提问」或按 `S` 进入框选模式；拖拽矩形后从当前页 canvas 裁剪 PNG，并提取整页文字。
- 发送时把 `image_base64`、`page`、`page_text`、`snip_doc_id` 与问题一起交给视觉模型，适合解释公式、图表、电路与架构图。
- 截图只在请求中使用，不写入后端磁盘。

### 多资料双色溯源

- 资料库可同时上传、切换、勾选多份 PDF / EPUB，并显示解析状态。
- `textbook`（课本）引用角标与高亮为蓝色 `#2563EB`；`reference`（论文 / 现实资料）为琥珀橙 `#D97706`。
- 提问只检索当前勾选且已解析完成的资料；点击跨资料引用会自动切换左侧资料。

### 图表

- ```mermaid：流程图、时序图、状态图等；首词校验 → 解析 → 一次轻量模型修复 → 源码兜底。
- ```markmap：用 Markdown 标题层级渲染思维导图。
- 流式输出时未闭合的图表围栏不会对半截代码调用解析。

### 标注数据

- `GET/POST/DELETE /api/documents/{id}/annotations` 提供 W3C Web Annotation 格式的标注读写；校验动机、页码、CFI 与 SVG 结构。
- 标注按资料持久化在 SQLite，SVG 选择器只接受规范化的 `<svg>` + `<rect>` 形式。

### Obsidian Markdown 卡片

- 每条完成的回答底部可复制 Markdown 卡片：问题、回答、实际引用到的来源清单（文件名、页码、`[cN]`、`> [!quote]` 原文摘录）。

## 技术栈

| 层 | 技术 |
| --- | --- |
| 后端控制面 | Python 3.14、FastAPI 0.165、Uvicorn、SQLite（WAL）、PyMuPDF |
| 后台 Worker | 独立进程 + 每批次一次性子进程；Docling 2.155（版面模型）、LanceDB 0.42 |
| 检索 | LanceDB 原生全文（ICU 分词）+ 可选向量混合（RRF）；回退 jieba + BM25 |
| 模型接入 | LiteLLM（统一走 OpenAI 兼容协议）、可选嵌入模型 |
| 前端 | Vite 7、React 19、TypeScript 5.9、Tailwind 3、pdfjs-dist 6、foliate-js 1.0、Mermaid 12、Markmap 0.18 |
| 存储 | SQLite `app.db`（元数据 / 分块 / 标注 / 任务）+ LanceDB 目录 + 原始文件 |

## 目录结构

```text
justasimple-reader/
├── start.sh                    # 构建前端，启动 API + 解析 Worker
├── dev.sh                      # 开发模式：Vite + FastAPI + Worker
├── check.sh                    # 回归门禁：后端测试 + 依赖一致性 + 前端类型/构建
├── CLAUDE.md                   # 不可破坏的契约与迭代纪律
├── docs/MAINTENANCE.md         # 维护、回滚与手动回归手册
├── backend/
│   ├── pyproject.toml          # 依赖真相源（API 依赖 / dev 组 / worker 组）
│   ├── uv.lock
│   ├── .env.example
│   └── app/
│       ├── main.py             # API、SSE 问答、标注、静态资源与 CSP
│       ├── worker.py           # 监督进程 + 一次性批次子进程
│       ├── handlers.py         # parse / index / reindex / unindex
│       ├── jobs.py             # 持久化任务队列（租约、检查点、重试）
│       ├── db.py               # SQLite（WAL）与版本化迁移
│       ├── store.py            # 文档、分块、标注、旧版 JSON 导入
│       ├── index.py            # LanceDB 全文 / 混合检索
│       ├── retrieval.py        # 索引优先、BM25 兜底
│       ├── embeddings.py       # 可选的向量化
│       ├── llm.py              # LiteLLM 接入、提示词、错误信息
│       ├── annotations.py      # W3C 选择器与校验
│       ├── ingest.py           # PDF 原生文本层抽取与分块
│       └── parsers/            # adapter 路由：pymupdf / docling / epub
├── frontend/
│   ├── src/
│   │   ├── App.tsx             # 资料状态轮询、阅读器切换、删除/重解析
│   │   ├── components/
│   │   │   ├── PdfViewer.tsx
│   │   │   ├── EpubViewer.tsx  # foliate-js，CFI 跳转与高亮
│   │   │   ├── DiagramBlock.tsx
│   │   │   ├── DocumentLibrary.tsx
│   │   │   └── ...
│   │   └── foliate-js.d.ts
│   └── ...
└── tools/ocr/                  # 可选：扫描版 PDF → 不可见文字层
```

## 环境要求

- macOS / Linux（Windows 建议 WSL）；Node.js 24。
- uv（`brew install uv`）。后端 Python 由 uv 管理，首次 `uv sync` 会准备 3.14 解释器。
- 首次解析 PDF 时 Docling 会下载版面模型（约 0.6 GB）到 `~/.cache/huggingface`，随后离线可用。

## 安装

```bash
cd backend && uv sync          # API + 开发依赖 + Worker（Docling）
cd ../frontend && npm install
cp backend/.env.example backend/.env   # 可选
```

只想要快速文本层解析、不装 Docling 时：

```bash
cd backend && uv sync --no-group worker
echo "PDF_PARSER=pymupdf" >> .env
```

## 启动

```bash
./start.sh                # 构建前端，API 与 Worker 一起启动
PORT=8001 ./start.sh      # 自定义端口
./dev.sh                  # Vite 5173 + FastAPI 8000 + Worker
```

`./start.sh` 是最终入口：只开 API 而不开 Worker 时，上传的资料会一直停在「排队中」，页面顶部会给出提示。

## 配置模型

右上角「API 设置」填写 Base URL、API Key、Model（可选「轻量模型」，用于图表修复等后台小任务）。配置只写入浏览器 `localStorage`，请求时通过请求头发给本机后端。

任意兼容 OpenAI Chat Completions 且支持流式响应的服务都可以使用：

| 服务 | Base URL 示例 | Model 示例 |
| --- | --- | --- |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| 通义千问兼容模式 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| Ollama | `http://localhost:11434/v1` | `qwen2.5:7b` |

> 框选提问需要模型支持 `image_url` 视觉输入；普通文本问答无此限制。

后端 `.env` 可提供的默认值（前端填写优先）：

```dotenv
OPENAI_API_KEY=
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4o-mini
OPENAI_LIGHT_MODEL=

# 可选：向量化。不配置就是纯全文检索，不会产生任何向量调用。
EMBEDDING_MODEL=
EMBEDDING_BASE_URL=          # 默认沿用 OPENAI_BASE_URL
EMBEDDING_API_KEY=           # 默认沿用 OPENAI_API_KEY

# PDF 解析通道：auto（装了 Docling 就用）/ docling / pymupdf
PDF_PARSER=auto
# 公式转 LaTeX：默认关闭（额外 ~600MB 模型，实测慢约 12 倍）
DOCLING_FORMULA=false
DOCLING_THREADS=8
DOCLING_TIMEOUT_SECONDS=1800

# Worker 行为
WORKER_POLL_SECONDS=0.5
WORKER_JOBS_PER_CHILD=10
JOB_TIMEOUT_SECONDS=1800

# 可选：数据目录（默认 backend/data）
READER_DATA_DIR=
```

## 数据与存储

```text
backend/data/                    # 可整体删除重建（会连原始文件一起删除）
├── app.db                       # SQLite：文档、分块、标注、任务、设置
├── docs/<doc_id>/source.pdf|source.epub
└── lancedb/                     # 检索索引，可由 app.db 重建
```

- 分块字段保持 `id`、`doc_id`、`doc_name`、`page`、`text`、`bboxes`；EPUB 分块额外带 `cfi` 与 `heading`。
- 0.1 版的 `meta.json` / `chunks.json` 目录会在启动时自动导入一次；旧文件原样保留，不原地改写。
- 从 0.1 升级：直接启动即可自动导入。想彻底重来时，停服务后删除 `backend/data/app.db*`、`backend/data/lancedb/` 与 `backend/data/docs/*`，重新上传。

## API

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/health` | 健康检查 |
| `GET /api/status` | Worker 心跳、排队任务数、嵌入与解析器状态 |
| `GET /api/documents` | 资料列表（含 `format`、`status`、`error`、`index_state`） |
| `POST /api/documents` | 上传 PDF / EPUB（multipart：`file`、`kind`），立即返回 `queued` 元数据 |
| `GET /api/documents/{doc_id}` | 元数据 + EPUB 目录（`toc`） |
| `GET /api/documents/{doc_id}/file` | 原始文件 |
| `POST /api/documents/{doc_id}/reparse` | 重新排队解析（202） |
| `DELETE /api/documents/{doc_id}` | 删除资料及其原始文件（204） |
| `GET/POST /api/documents/{doc_id}/annotations` | W3C 标注列表 / 新建 |
| `DELETE /api/documents/{doc_id}/annotations/{id}` | 删除标注 |
| `POST /api/chat` | 跨勾选资料检索 + 可选视觉输入 + 流式回答 |
| `POST /api/diagrams/repair` | 图表语法的一次修复尝试（轻量模型） |

`/api/chat` 的 SSE 事件顺序不变：

```text
data: {"type":"citations","data":{"c1":{...chunk...},"c2":{...chunk...}}}
data: {"type":"delta","content":"根据资料，……"}
data: {"type":"error","message":"模型调用失败：……"}
data: {"type":"done"}
```

`citations` 永远是第一条事件；失败时保留已输出内容并发送 `error`，最后仍发送 `done`。所选资料全部未就绪时返回 409。

## 检索说明

- 全文索引使用 LanceDB 原生索引与 ICU 分词；查询里的引号、括号、`+`、反斜杠等符号会先被清洗为普通文本。
- 配置 `EMBEDDING_MODEL` 后，解析完成会顺带写入向量，检索升级为混合 + RRF；更换模型（名称或维度变化）会使旧向量作废并自动重建。
- LanceDB 不可用、索引未就绪或查询出错时，回退到内存 jieba + BM25；两条通道返回同一种分块结构。

## 安全说明

- 生产页面由 FastAPI 下发内容安全策略：`script-src 'self'`，`connect-src 'self'`，`frame-src 'self' blob:`，`object-src 'none'`。
- EPUB 内容在 foliate-js 的同源沙箱 iframe 中渲染。该库明确要求配合 CSP 使用；浏览器测试已验证含恶意脚本的 EPUB 无法执行脚本、无法访问父页面、无法外发 `localStorage`。
- 服务只监听 `127.0.0.1`，单用户本地使用，没有登录与传输加密；请勿直接暴露到公网。
- API Key 保存在浏览器 `localStorage`，不写入后端。

## 自检

```bash
./check.sh
```

它依次运行后端 pytest、`uv pip check`、前端 typecheck/生产构建与 OCR 纯函数测试。后端测试覆盖：坐标与分块契约、任务队列语义、ICU 中文检索、跨进程可见性、EPUB CFI（独立校验器）、标注校验、API 生命周期与 SSE 顺序。

## 已知边界

- 公式默认不转 LaTeX：Docling 的公式模型额外约 600 MB，实测从 0.48 秒/页降到 5.8 秒/页。公式区域仍有坐标；用框选提问阅读公式。需要 LaTeX 时设 `DOCLING_FORMULA=true`。
- EPUB 的 CFI 由独立校验器与浏览器实测覆盖，但极端排版（固定版式、脚注弹层）尚未逐本验证；引文选择器用于兜底重定位。
- 标注目前是数据与 API 层，界面只展示由引用触发的临时高亮；标注的创建/管理界面在后续版本。
- 扫描版 PDF 仍走 `tools/ocr` 离线预处理，不进入主服务依赖。
- 依赖模型服务的功能（问答、图表修复、向量化）在未配置模型时不可用；全文检索与阅读不受影响。

## 常见问题

**资料一直显示「解析中 / 排队中」**

确认 Worker 在跑：`./start.sh` 会同时启动；`/api/status` 的 `worker_alive` 为 `false` 时页面顶部会提示。

**中文双字词搜不到**

检查 LanceDB 索引是否就绪（`/api/status`、资料 `index_state`）。索引缺失时会回退 BM25；如果两条通道都为空，说明资料没有解析出文字。

**EPUB 打开是空白**

0.2 已修复 foliate 打开后需要显式渲染第一页的问题。若仍空白，先看 `/api/documents/{id}` 的 `status` 与 `error`，再在浏览器控制台查看 CSP 拦截记录。

**图表显示源码与错误**

说明自动修复没有成功。检查「轻量模型」配置；也可以直接复制源码修改后重问。

**PDF 空白或 worker 报 404**

PDF.js 派生资源需要生成：

```bash
cd frontend && npm run copy-pdf-assets && npm run build
```

## 下一步（与产品路线图对齐）

Phase 1 的承重柱已经立住：解析不丢坐标、中文混合检索、引用可回跳高亮、图表稳定渲染、后台任务可恢复。后续按路线图推进：苏格拉底导师状态机与快查/深学双轨（Phase 2）、FSRS 记忆与卡片分诊（Phase 2）、上下文检索与重排（Phase 3）、播客与空间白板（Phase 3）、Zotero / Obsidian / Anki 桥接（Phase 4）。
