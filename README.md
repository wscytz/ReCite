# Just a Simple Reader

一个本地运行的「分栏溯源阅读器」MVP。左侧读 PDF 原文，右侧向 AI 提问；回答中的 `[c1]` 角标可以悬停预览原文，点击后跨资料切换并高亮原始段落。

在基础阅读与引用闭环之上，增加了三项学习者向功能：PDF 区域框选提问、多资料双色溯源、一键复制 Obsidian Markdown 卡片。

## 功能

### 阅读与引用

- 上传 PDF 后自动抽取文本、按页切分成长度约 200–450 字的 Chunk，并保存每个原始文本块的归一化坐标。
- 使用 `jieba` 分词与 BM25 在**所有已勾选资料**组成的合并语料中召回 Top-6 片段，编号为 `c1`–`c6`。
- 任意兼容 OpenAI Chat Completions 的模型均可接入，回答通过 SSE 流式返回。
- 引用闭环：
  - 流式 Markdown 中自动把 `[c1]` 解析为可交互药丸角标；
  - 悬停或聚焦预览文件名、页码与原文；
  - 点击平滑滚动到对应页和段落，叠加半透明高亮并脉冲闪烁 1.8 秒，随后保留淡色高亮；
  - 引用属于另一份 PDF 时，左侧自动切换资料并定位。
- 左侧 PDF 支持缩放、适合宽度、页码跟随、懒渲染页面。
- API 配置保存在浏览器 `localStorage`，不重启后端即可切换服务。
- 零外部数据库；文档、PDF 与 Chunk JSON 都保存在 `backend/data/`。
- PDF.js worker、CMap、标准字体、WASM 资源全部从本地服务加载，无 CDN。

### 框选提问（Snip-to-Ask）

- PDF 工具栏的「框选提问」按钮，或按 `S` 开启/退出框选模式（焦点在输入框、设置弹窗或资料库内时快捷键不触发）。
- 在 PDF 页面拖拽矩形后：
  - 从当前页已渲染的 `<canvas>` 按实际像素裁剪 PNG（长边上限 1600 px，保持高清）；
  - 用 PDF.js 提取整页纯文本；
  - 在聊天输入框上方显示可移除的缩略图；
  - 发送时把 `image_base64`、`page`、`page_text`、`snip_doc_id` 和 `question` 一起发给后端。
- 后端用 OpenAI Vision 的 `image_url` 多模态消息，把截图与当页文字上下文一起交给模型，适合解释公式、图表、电路与架构图。
- 框选图只在请求中使用，不写入后端磁盘。

### 多资料双色溯源

- 左侧文件栏即「资料库」入口，可同时上传、切换和勾选多份 PDF。
- 上传时标记资料类型：
  - `textbook`（课本 / 主教材）：引用角标与高亮框为蓝色 `#2563EB`；
  - `reference`（现实资料 / 论文）：引用角标与高亮框为琥珀橙 `#D97706`。
- 提问只检索当前勾选的资料；取消勾选即可收窄检索范围。
- 点击任意角标时，若引用来自另一份 PDF，左侧会自动切换文档并滚动到对应页与 `bboxes` 高亮。

### Obsidian Markdown 卡片

- 每条完成的 AI 回答底部有「复制 Markdown 卡片」按钮。
- 导出结构：问题、回答、本次回答实际引用到的来源清单（文件名、页码、`[cN]`、`> [!quote]` 原文摘录）。
- 写入系统剪贴板后显示轻量 Toast；不引入笔记编辑器。

## 技术栈

| 层 | 技术 |
| --- | --- |
| 后端 | Python 3.11+、FastAPI、Uvicorn、PyMuPDF (`fitz`)、rank-bm25、jieba、openai SDK |
| 前端 | Vite 7、React 19、TypeScript、Tailwind CSS 3、pdfjs-dist 6、react-markdown、lucide-react |
| 存储 | 本地 JSON + 原始 PDF，无 SQLite / 向量数据库 |
| 传输 | REST + SSE；截图通过 Base64 JSON 传输 |

## 目录结构

```text
justasimple-reader/
├── start.sh                    # 构建前端并启动单端口生产服务
├── dev.sh                      # 同时启动 FastAPI 与 Vite 开发服务器
├── check.sh                    # 最小回归门禁：测试 + 类型 + 构建
├── CLAUDE.md                   # 底层契约与迭代纪律
├── docs/
│   └── MAINTENANCE.md          # 维护、回滚与手动回归手册
├── backend/
│   ├── requirements.txt
│   ├── requirements-dev.txt    # pytest 等开发依赖
│   ├── requirements.lock       # pip freeze 的完整环境锁
│   ├── pytest.ini              # pytest 根配置
│   ├── .env.example
│   ├── app/
│   │   ├── main.py             # API、多资料聊天、SSE、静态文件服务
│   │   ├── ingest.py           # PDF 文本块提取、合并、坐标归一化
│   │   ├── retrieval.py        # 跨勾选资料的 jieba + BM25 索引
│   │   ├── llm.py              # 文本/视觉提示词与 OpenAI 兼容流式调用
│   │   ├── schemas.py          # 请求模型（含 Snip 字段）
│   │   └── store.py            # JSON / PDF 本地持久化与资料类型
│   ├── tests/
│   │   ├── fixtures/reader-smoke.pdf
│   │   └── test_smoke.py       # bbox/BM25 冒烟回归
│   └── data/
│       ├── README.md           # 可重建缓存说明
│       └── docs/               # 上传后生成，git 忽略
│           └── <doc_id>/
│               ├── source.pdf
│               ├── meta.json
│               └── chunks.json
├── tools/
│   └── ocr/                    # 可选：扫描版 PDF → 不可见 OCR 文字层
│       ├── ocr_scan.py
│       ├── pdf_layer.py
│       └── requirements.lock
└── frontend/
    ├── package.json
    ├── vite.config.ts
    ├── tailwind.config.js
    ├── scripts/
    │   └── copy-pdf-assets.mjs # 复制 CMap/字体/WASM 到 public
    └── src/
        ├── App.tsx             # 资料库、勾选范围、跨资料跳转、Snip 状态
        ├── components/
        │   ├── PdfViewer.tsx
        │   ├── DocumentLibrary.tsx
        │   ├── ChatPanel.tsx
        │   ├── ChatMessage.tsx
        │   ├── CitationBadge.tsx
        │   ├── MarkdownAnswer.tsx
        │   ├── SettingsDialog.tsx
        │   ├── TopBar.tsx
        │   └── UploadScreen.tsx
        ├── lib/
        │   ├── api.ts
        │   ├── clipboard.ts
        │   ├── export.ts
        │   ├── markdown.ts
        │   ├── material.ts
        │   ├── settings.ts
        │   └── snip.ts
        ├── index.css
        ├── types.ts
        └── main.tsx
```

## 环境要求

- Node.js 24（或满足 pdfjs-dist 要求的 22.13+）
- Python 3.11+（实测 Python 3.14）
- macOS / Linux；Windows 建议在 WSL 中运行

## 安装

在项目根目录执行：

```bash
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
backend/.venv/bin/pip install -r backend/requirements-dev.txt  # 跑 pytest / check.sh 时需要

cd frontend
npm install                 # 需要严格复现时用 npm ci
cd ..

cp backend/.env.example backend/.env   # 可选：不配置也可以在前端里填写
```

## 启动

### 一键启动（推荐）

```bash
./start.sh
```

脚本会先构建前端，再在 `http://127.0.0.1:8000` 启动 FastAPI，同时提供前端页面与 API。自定义端口：

```bash
PORT=8001 ./start.sh
```

### 开发模式

```bash
./dev.sh
```

- 前端：<http://127.0.0.1:5173>
- 后端：<http://127.0.0.1:8000>
- Vite 将 `/api` 代理到后端。关闭脚本会同时停止两个进程。

## 配置模型

点击右上角「API 设置」，填写 Base URL、API Key、Model 后保存。配置只写入浏览器 `localStorage`，后续请求通过 `X-Base-URL`、`X-API-Key`、`X-Model` 请求头发给后端。

任意兼容 OpenAI Chat Completions 且支持流式响应的服务都可以使用，例如：

| 服务 | Base URL 示例 | Model 示例 |
| --- | --- | --- |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| 通义千问兼容模式 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| Ollama | `http://localhost:11434/v1` | `qwen2.5:7b` |

> 框选提问会发送 `image_url` 多模态内容，需选择支持视觉输入的模型；普通文本问答无此限制。

需要完全复现当前验证环境时，后端也可以直接从完整锁文件安装：

```bash
backend/.venv/bin/pip install -r backend/requirements.lock
```

留空的字段会回退到后端 `.env`：

```dotenv
OPENAI_API_KEY=...
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4o-mini
```

Ollama 不需要真实 Key，前端留空即可；后端会用占位 Key 发起请求。

## 数据与坐标

上传后的文档目录：

```text
backend/data/docs/<doc_id>/
├── source.pdf
├── meta.json
└── chunks.json
```

`meta.json` 中的资料类型：

```json
{
  "id": "doc1",
  "name": "textbook.pdf",
  "kind": "textbook",
  "pages": 3,
  "chunk_count": 6
}
```

`kind` 取值 `textbook` 或 `reference`；缺失时按 `textbook` 兼容读取。

Chunk 结构：

```json
{
  "id": "doc1_p3_0",
  "doc_id": "doc1",
  "doc_name": "textbook.pdf",
  "page": 3,
  "text": "...",
  "bboxes": [[0.1, 0.2, 0.8, 0.25], [0.1, 0.28, 0.48, 0.33]]
}
```

- 坐标以页面左上角为原点，按页宽/页高归一化到 `0.0–1.0`，保留 4 位小数。
- 一个 Chunk 会保留其包含的每个原始文本块矩形，而不是合并成一个覆盖双栏的大矩形。
- 合并只在页内进行，不会跨页。

## API

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/health` | 健康检查 |
| `GET /api/documents` | 已保存资料列表（含 `kind`） |
| `POST /api/documents` | 上传 PDF（`multipart/form-data`：`file`、`kind=textbook\|reference`，≤ 60 MB） |
| `GET /api/documents/{doc_id}` | 资料元数据 |
| `GET /api/documents/{doc_id}/file` | 原始 PDF |
| `POST /api/chat` | 跨勾选资料检索 + 可选视觉输入 + 流式回答 |

普通文本提问：

```json
{
  "doc_ids": ["doc1", "doc2"],
  "question": "两份资料对注意力部署的判断有什么差异？"
}
```

带框选图的提问：

```json
{
  "doc_ids": ["doc1", "doc2"],
  "question": "解释这张图里的数据流。",
  "image_base64": "<raw PNG base64>",
  "page": 1,
  "page_text": "该页 PDF.js 提取出的整页文字……",
  "snip_doc_id": "doc1"
}
```

`doc_id` 仍可作为单资料 / Snip 来源的兼容字段。模型配置支持请求体字段与 `X-Base-URL`、`X-API-Key`、`X-Model` 请求头，优先级为：请求体 → 请求头 → `.env`。

SSE 事件顺序：

```text
data: {"type":"citations","data":{"c1":{...chunk...},"c2":{...chunk...}}}

data: {"type":"delta","content":"根据资料，……"}

data: {"type":"error","message":"模型调用失败：……"}

data: {"type":"done"}
```

`citations` 永远是第一条事件；模型调用失败时，会在保留已输出内容的同时发送 `error`，最后仍发送 `done`。后端会校验 Base64 PNG、页码范围与至少一份检索资料。

## 自检

```bash
./check.sh
```

它会运行后端 pytest 冒烟、`pip check`、前端 typecheck/生产构建，以及 OCR 预处理纯函数测试。也可以分开执行：

```bash
cd backend && .venv/bin/python -m pytest tests -q
cd ../frontend && npm run typecheck && npm run build
```

当前实现已实际验证：

- 中文多页 PDF 上传、按 `textbook` / `reference` 标记、分页与 Chunk 生成，坐标均为 4 位小数归一值；
- 多资料合并 BM25 检索与 Top-6 引用映射；
- 浏览器中多份 PDF 上传、资料库切换、勾选检索范围、跨资料切换；
- `S` 快捷键、PDF 区域拖拽裁剪、Base64 PNG、整页文字提取、可移除的输入附件；
- 模拟 OpenAI 兼容视觉服务的多模态请求：文本块 + `image_url` + `<snip_page>` 均为预期结构；
- 引用角标与高亮的蓝色 / 琥珀橙双色渲染，跨资料点击定位；
- 复制 Markdown 卡片（问题、回答、引用文件名、页码、`> [!quote]` 原文摘录）与 Toast；
- 流式 Markdown、跨 delta 拆分的 `[c` 片段不会闪现；
- 后端 pytest 冒烟测试覆盖坐标归一化和固定关键词 BM25 召回；
- TypeScript 无类型错误，生产构建通过。

## 维护与回归

- 底层不可破坏的约定写在 [`CLAUDE.md`](CLAUDE.md)：坐标、Chunk 结构、SSE 顺序、PDF worker、Snip 协议、资料类型配色等；后续迭代先读它。
- 维护、Git 回滚、依赖升级和手动回归流程见 [`docs/MAINTENANCE.md`](docs/MAINTENANCE.md)。
- 最小回归命令为 `./check.sh`；标准测试书是 `backend/tests/fixtures/reader-smoke.pdf`。
- `backend/data/docs/` 是可重建缓存：升级解析器后允许清空并重新导入，不要把用户 PDF 或 `source.pdf` 提交进 Git。
- 前端由 `package-lock.json` 锁版本；后端由 `requirements.lock` 锁完整依赖。改依赖时同步更新锁文件。
- 每次完成可用状态都提交 Git；较大功能先开分支；连续多次修不好时回到干净提交重来，不在烂补丁上叠。

## 扫描版 PDF OCR（可选）

如果扫描版 PDF 的文字字符数为 0，需要先 OCR 才能进入当前检索链路。仓库提供独立的离线预处理工具：

```bash
# 仅首次；需要 Python 3.11，约 910 MB 环境，不进入主后端
python3.11 -m venv .venv-ocr
.venv-ocr/bin/pip install -r tools/ocr/requirements.lock

.venv-ocr/bin/python -m tools.ocr.ocr_scan \
  "/path/to/scanned.pdf" -o /tmp/chapter.ocr.pdf \
  --start 19 --end 30 --ocr-json /tmp/chapter.ocr.json
```

输出是保留原页图像的普通 PDF，带不可见文字层；直接上传到阅读器即可。公式/数学排版 OCR 不可靠，继续用 Snip 视觉提问。完整说明见 [`tools/ocr/README.md`](tools/ocr/README.md)。

## 已知边界

- 主应用只直接处理文本型 PDF；扫描版可用可选的 `tools/ocr` 预处理，公式仍建议走 Snip。OCR 工具未完成的产品化项：整书分章、公式结构化。
- 检索是 BM25 词法匹配，不是语义向量检索；高度改写的问法可能召回不足。
- 每轮问题独立检索，不把历史回答作为对话上下文；右侧历史和 Snip 附件仅用于当前会话查看与发送。
- 框选提问必须使用支持视觉输入的模型；框选区域本身没有独立的 `[cN]`，回答中的 `[cN]` 来自检索文字资料，截图与当页文字作为附加上下文。
- 引用编号依赖模型遵守提示词；`c1`–`c6` 中未映射到来源的角标会显示为不可点击的灰色角标，协议外编号保持原文。
- 单用户本地工具，没有登录、权限与传输加密。`start.sh`/`dev.sh` 均只监听本机回环地址，请勿直接暴露到公网。
- API Key 保存在浏览器 `localStorage`，会随后续请求发送到本机后端；请勿在公共电脑上保存。

## 常见问题

**PDF 空白或 worker 报 404**

PDF.js 派生资源需要先生成：

```bash
cd frontend
npm run copy-pdf-assets
npm run build
```

`frontend/public/pdfjs/` 与 `frontend/dist/` 是生成目录，已被 `.gitignore` 忽略。

**框选提问没有出现缩略图**

确认 PDF 页面已完成渲染（页面中央没有加载图标），拖拽距离不要过短；`S` 在输入框、设置弹窗和资料库打开时不会触发。若页面仍在渲染，会提示稍后再试。

**框选提问报模型调用失败**

当前模型可能不支持 `image_url` 多模态输入。请在「API 设置」中换用支持视觉的模型；普通文本问答不受影响。

**提问报模型调用失败**

依次检查 Base URL、API Key、Model 是否匹配；服务必须兼容 OpenAI Chat Completions 并支持 `stream: true`。如果使用 Ollama，确认服务监听在配置的地址。

**页面高亮位置不对**

确认上传的是带文本层的 PDF，而不是扫描图片；旋转页面的坐标归一化基于 PyMuPDF 的页面矩形，极少数异常裁切 PDF 可能需要单独适配。

**端口被占用**

生产模式可用 `PORT=8001 ./start.sh`；开发模式需要同时修改 `dev.sh` 与 `frontend/vite.config.ts` 的代理端口。
