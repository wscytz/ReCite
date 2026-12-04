# ReCite

本地运行的「分栏溯源阅读器」，也是个人 AI 学习助手的阅读与检索主干：左侧读 PDF 或 EPUB 原文，右侧向 AI 提问；回答中的 `[c1]` 角标可以悬停预览原文，点击后跨资料切换并高亮原始段落或 EPUB CFI 位置。

当前版本（0.4.4）在引用闭环与学习闭环之上，包含原生 PDF / EPUB / Markdown 阅读与锚定式 AI 伴读边注，Phase 3 的上下文检索、可选重排、空间白板与双人播客，Phase 4 的 Zotero 本机导入与自动导入、AnkiConnect 手动推卡、MCP 回原文链接、Obsidian 隔离导出与多格式导出，以及基于 Tauri v2 + 受管 `uv` 运行时的桌面薄壳封装。

## 命名与兼容标识

产品名为 **ReCite**。为保证已有数据继续可用，少量持久化标识保留旧前缀，不随品牌名变化：

- 浏览器本地设置键：`justasimple-reader.api-settings`、`justasimple-reader.last-document`；
- 标注 ID：`urn:justasimple-reader:annotation:...`；
- Obsidian 导出文件名 `jsr-<doc_id>.md` 与 Frontmatter 中的 `jsr_*` 字段；
- Anki 同步标签 `jsr::card::<card_id>`（Anki 牌组与笔记类型已原地改名为 ReCite）；
- npm / uv 包名与仓库目录名仍是 `justasimple-reader*`（重命名目录不影响运行）。

这些是技术标识；界面、文档与新建的 Anki 内容使用 ReCite。

## 0.4 版做了什么

- **Zotero 本机导入与可选自动导入**：通过本机 `127.0.0.1:23119` 导入 `imported_file` / `imported_url` / `linked_file` 附件（严格路径与符号链接校验、只读），可选开启「新存文献自动导入」（严格以开启时刻为基线）；导入后的 PDF 支持 `zotero://open-pdf` 按页跳回。
- **AnkiConnect 手动推卡**：在「复习 → 统计」显式推送已启用卡片到本机 AnkiConnect（`8765`），按 `jsr::card::<card_id>` 幂等更新，不改写本地 FSRS 日志。
- **Obsidian 隔离导出**：配置 `OBSIDIAN_EXPORT_DIR` 后按资料一键导出 `jsr-<doc_id>.md`（含 YAML Frontmatter、回跳链接与防覆盖标记），绝不读写目录之外的任何文件。
- **深链接与多格式导出**：支持 `?doc=&chunk=&page=` 回原文深链接（PDF 页码与 EPUB 章节）；MCP 结果附带 `reader_url` 与 `zotero_url`（纯本地检索，不发网络请求）；新增标注 Markdown 与单事务全量 `library.json` 导出。
- **桌面壳与收束加固**：提供 Tauri v2 薄壳 + 受管 `uv` 运行时（macOS 14+ Apple Silicon）及全端矢量图标；0.4.3 修复桌面 `.env` 路径、旧版并发导入安全、请求自定义 `base_url` 凭据隔离、`/index.html` CSP 补全与多项前后端生命周期边界问题。

## 0.3 版做了什么

- **声明式组件**：回答里的 ```chart、```compare、```quiz 围栏按固定 JSON schema 校验后交给本地组件渲染；统计图用 ECharts 按需加载，非法数据只显示校验错误与原始源码，不会抛错或渲染半成品。
- **上下文检索（Phase 3 起步）**：可选地在索引阶段为每个片段生成一段背景摘要，与正文分开存储；摘要只进入全文索引与向量，不会进入回答提示词。摘要按「文档 + 片段文本哈希」缓存，重解析后文本未变的片段直接复用；前端「API 设置」里能看到就绪比例与提供方回报的缓存命中率。
- **可选重排**：配置 Jina / Cohere 兼容的 `/rerank` 接口后，检索先召回 Top-30，再精排取 Top-6；未配置、超时或报错时自动回退原召回顺序。
- **空间白板**：从任意回答点「加入白板」，把回答要点与本轮引用生成概念卡和原文卡；画布用 React Flow 拖拽、连线，ELK 自动布局，节点文本与来源卡可编辑并自动保存。白板存 SQLite，来源卡可跳回原文。
- **双人播客**：选资料生成一期双人对谈；脚本是严格 JSON（含行式降级），逐条 TTS 后由 ffmpeg 以 44.1kHz 单声道拼接，说话人之间插入 400ms 停顿并做响度归一化；每句台词带毫秒时间轴，播放器字幕随音频高亮、点击定位。
- **备份与导出**：卡片可导出为 Markdown 与 Anki `.apkg`；完整备份用 SQLite 在线备份 API 生成一致性快照，包含 `app.db` 与原始资料，排除可重建的 LanceDB。
- **MCP Server**：通过 stdio 向支持 MCP 的客户端暴露检索、原文、卡片与薄弱点；只读，`create_card` 只建待审卡片。

- **交互实验沙箱**：回答里的 ```artifact 围栏由本地渲染为隔离 iframe（只开 `allow-scripts`）；模型 HTML 不进入主页面 DOM，包装文档带零外联 CSP，链接与表单被拦截，ResizeObserver 回传高度由父页面校验并限制在 120–900px。

- **深学模式**：问答面板可切换「快查 / 深学」。深学把教学法写进后端状态机，而不是只赌一段提示词；状态固定为 `diagnostic → scaffolding → retrieval_check → consolidation`，另有 `complete` 终态。
- **硬约束在代码里**：尝试次数由后端计数；未满 2 次且未主动查看解析时，系统提示禁止透露结论。模型用回复首行的控制行报告判定，后端在流式输出中剥掉它，浏览器永远看不到。
- **误区沉淀**：答错且模型点出误区时，自动生成待审卡片草稿；点「查看解析并记入错题」后，完整解析会升级草稿而不是再建一张。卡片先进入分诊收件箱，人工保存/编辑/启用后才参与调度。
- **FSRS-6**：`py-fsrs` 6.3 调度，评分 Again/Hard/Good/Easy。复习日志只追加；撤销是追加一条 `undo` 指向被撤销的记录，卡片状态永远由日志重放得出。
- **考期感知**：给牌组设置考试日期后，距考试 30 天内自动改用 90% 目标保留率，并把最大间隔截断为剩余天数的一半；常规知识仍用 85%。顶部「复习」面板显示准备度、待审与到期数量。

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

- 支持文本层 PDF、EPUB 与 Markdown（`.md` / `.markdown`，支持多选批量上传）；上传后排队解析，资料状态在资料库中可见（解析中 / 失败 / 可用）。
- PDF 使用 PyMuPDF 原生文本层（毫秒级）或 Docling 版面模型两条通道；每个文本块保留自己的归一化坐标，双栏页不会合并成一个跨栏大矩形。
- EPUB 按 spine 顺序抽取章节，标题层级成为分块上下文；表格保留单元格、代码保留换行与缩进、图片与 MathML 保留替代文本。
- Markdown 按 `#`–`######` 标题层级生成大纲与小节（`page` 为 1 基小节号），代码块整块保留，大表格切片自动复带表头；左侧完整渲染 GFM 表格、代码块与 LaTeX 公式。针对高密度或 AI 整理的 `.md` 笔记，支持划选段落/表格行或点小节操作条，就地生成锚定式 **AI 伴读边注**（`渐进提示` 分层不剧透、`展开补全` 补齐原理与易混点、`对照核查` 交叉核验库内其他原书并标出疑点与结论）；边注由用户主动确认才钉为持久标注或转待审复习卡，也可将任意 AI 回答一键「存为 MD 资料」入库形成闭环。
- 检索默认取 Top-6 片段，编号 `c1`–`c6`；每段都带页码（EPUB 为章节号）与原文定位。
- 引用闭环：
  - 流式 Markdown 中的 `[c1]` 解析为可悬停预览、可键盘聚焦的角标；
  - 点击后 PDF 滚动到对应页并按归一化 bbox 高亮 1.8 秒后保留淡色；EPUB 用 CFI 定位并高亮对应文本；
  - 引用属于另一份资料时，左侧自动切换资料并定位，聊天记录保留。
- PDF 支持缩放、适合宽度、页码直达输入与内嵌目录（Outline）跳转；视口外的页面会卸载画布并主动释放位图。
- 顶部「搜索」（快捷键 `/` 或 `⌘K` / `Ctrl+K`）直接走本地全文/混合索引即时搜索勾选资料或全库，不调用对话模型，点击命中片段直接跨资料跳转并高亮原文。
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

### 空间白板

- 任意回答下方点「加入白板」：把回答要点生成为概念卡，把本轮实际引用的片段生成为原文卡，并自动连线。
- 画布用 React Flow：拖动节点、从节点右侧圆点拖到另一个节点连线、选中后按 Delete / Backspace 删除。
- 右侧检查器编辑节点标题与正文；原文卡显示资料名与页码，可「跳到原文」复用引用高亮链路。
- 「自动布局」用 elkjs 分层排列；改动 700ms 后自动保存，也可手动保存。白板与节点存 SQLite，刷新页面后仍在。
- 顶部「白板」可随时打开最近编辑的白板；支持新建、切换与删除，单板上限 200 节点 / 400 连线。

### 双人播客

- 顶部「播客」选择最多 10 份已解析资料，可填标题与本期重点；生成任务进入 Worker 队列。
- 脚本由模型写成「核心悬念 → 直觉类比 → 关键论据 → 常见误区 → 收束」的双人对谈 JSON；解析失败会先尝试去围栏 / 截取 JSON / `A：`、`B：` 行式降级，再失败才报错，不会伪造脚本。
- 逐条调用 OpenAI 兼容的 `/audio/speech` 合成两位主持人的语音；每条解码为 44.1kHz 单声道，说话人之间插入 400ms 停顿，最后做响度归一化并编码 MP3。
- 每句台词保存毫秒级 `start_ms` / `end_ms`；播放器字幕随 `audio.currentTime` 高亮，点字幕定位但不自动播放。
- 脚本与时间轴存 SQLite，音频在 `backend/data/podcasts/` 可重新生成；删除播客会同时删除音频。

### 深学与复习

- 问答面板右上角切换「快查 / 深学」。快查保持原行为；深学先诊断，再逐步引导。
- 四个教学状态由后端维护：
  - `diagnostic`：针对当前知识点出一道轻量探测题，判断基线。
  - `scaffolding`：用户作答后给提示或拆小问题；尝试次数未满 2 次且未主动查看解析时，代码强制禁止透露最终答案。
  - `retrieval_check`：答对后换边界条件或反例再追一次，区分「碰巧猜对」与真正理解。
  - `consolidation`：用户主动查看解析后给出完整解释，并把误区送进卡片收件箱。
- 模型的判定写在回复首行（`<<TUTOR verdict=correct|partial|wrong misconception=...>>`），后端在流式输出中剥离；解析不到时按「未判定」处理，状态不前进。
- 答错且点出误区会自动生成待审卡片；「查看解析并记入错题」会用完整解析升级同一张草稿，不会重复建卡。
- 顶部「复习」打开复习面板：
  - 牌组：新建 / 切换 / 删除空牌组；每个牌组独立设置考期与目标保留率；卡片可在收件箱中移组，今日复习只显示所选牌组；
  - 待审收件箱：按正面/背面搜索，编辑正反面，保存并启用、仅保存或弃用；来源带片段时可「跳到原文」；
  - 今日复习：显示答案后按 重来 / 困难 / 良好 / 简单 评分，可撤销上一次评分；键盘支持空格显示答案、1–4 评分、U 撤销；
  - 统计：近 30 天每日复习量（按四档评分堆叠）、记得率、活跃卡片、今日到期与未来 7 天到期预测；
  - 考期与准备度：设置考试日期后展示距考天数、目标保留率与全牌组平均预测召回率。
- FSRS 状态由只追加日志重放得到；撤销不会改历史行，而是追加一条 `undo`。误评、未来换参数都可以无损重算。

### 交互实验（沙箱）

- 用户明确要求「交互实验 / 可调参演示 / 动态模拟」时，模型输出 ```artifact 围栏；前端把它渲染进隔离 iframe，而不是主页面 DOM。
- iframe 固定 `sandbox="allow-scripts"`，不带 `allow-same-origin`，因此没有同源权限、读不到主页面 DOM、`localStorage` 与 API 配置。
- 包装文档带零外联 CSP：`default-src 'none'`、`connect-src 'none'`、`img-src data: blob:`、`frame-src 'none'`、`object-src 'none'`、`form-action 'none'`。
- 模型 HTML 里的 `<meta>`（含 refresh）、`<base>`、`<link>` 与 frame/object/embed 标签会被剥掉；链接点击与表单提交在沙箱内被阻止。
- 内联脚本可用：滑块、按钮、canvas / 内联 SVG 都可以；ResizeObserver 把内容高度回传，父页面只接受 `event.source` 匹配的 `artifact-resize` 消息，并限制在 120–900px。
- 流式输出时未闭合的围栏只显示「交互实验生成中」，不会对半截 HTML 建 iframe；「重置」会重新载入实验。

### 声明式组件（统计图 / 对比 / 测验）

- 模型在用户明确要求时输出严格 JSON：
  - ```chart：柱状图 / 折线图 / 饼图，字段为 `type`、`x`、`series`，可选 `title`、`yLabel`；
  - ```compare：对比矩阵，字段为 `columns` 与 `rows`；
  - ```quiz：小测验，字段为 `question`、`options`、`answer`（0 基下标），可选 `explanation`。
- 前端用 Zod `strictObject` 校验字段、长度与下标；不合格时显示「组件数据未通过校验」和原始 JSON，不吞错误、不渲染半成品。
- 统计图从 `echarts/core` 按需注册 bar/line/pie，独立懒加载 chunk，不进入主包；对比表与测验卡是普通 React 组件。
- 测验卡支持选择、检查答案、显示解析与再试一次；「加入复习」会创建一张待审卡片（来源取当前回答的第一条引用），审核启用后才进入 FSRS 队列。

### 持久标注与笔记

- `GET/POST/PATCH/DELETE /api/documents/{id}/annotations` 提供 W3C Web Annotation 格式的标注读写与备注更新；校验动机、页码、CFI 与规范化 `<svg>` + `<rect>` 结构。
- PDF 阅读器按 `H` 或点「高亮」可拖拽框选原文，自动提取区域文字与行级矩形并保存为持久高亮（纯扫描图无文字层时可手填摘录），高亮持久叠加在页面上，点击可查看/编辑备注、一键加入待审复习卡片或删除。
- PDF 与 EPUB 均提供工具栏「标注」列表，支持筛选、点击跳回原文（复用引用高亮/CFI 链路），以及将当前高亮的 AI 引用一键收藏为持久标注。

### MCP Server（给外部 Agent）

- `backend/app/mcp_server.py` 通过 stdio 暴露本地资料库，供支持 MCP 的客户端调用；读取同一份 SQLite，不调用模型、不发网络请求。
- 工具：
  - `search_library(query, limit, doc_ids?)`：检索并返回带页码的片段；查询没有命中时返回空结果，不拿无关片段充数；
  - `list_documents()` / `get_chunk(chunk_id)` / `get_document_text(doc_id, page_from, page_to)`：资料列表、单块原文（含 W3C selector）、页范围原文；
  - `list_cards(status?, limit?)` / `create_card(front, back, doc_id?, page?)` / `get_weak_cards(limit?)` / `get_review_summary()`：卡片与复习状态。
- 除 `create_card` 外全部只读；`create_card` 只创建待审卡片，仍需在应用里审核启用。
- 回到原文：
  - 每条检索结果、`get_chunk` 的片段与 `list_documents` 的每个资料都带 `reader_url`，形如 `http://127.0.0.1:8000/?doc=<资料 id>&chunk=<片段 id>&page=<页码>`。在浏览器打开即切到该资料、滚到该页并高亮该段，走的是与引用角标相同的定位链路；只带 `page` 时打开该页并高亮页首片段。
  - 从 Zotero 导入的 PDF 另带 `zotero_url`（`zotero://open-pdf/library/items/<attachmentKey>?page=<页码>`），可在 Zotero 中打开同一页。
  - 阅读器工具栏的「复制本页链接」生成同一种链接，可粘贴进笔记或对话：PDF 取当前页码，EPUB 取当前章节（链接里的片段是该章的第一个片段，打开后按 CFI 定位到该处）。
- `reader_url` 的前缀取自 `READER_URL`（默认 `http://127.0.0.1:8000`，即 `./start.sh` 的地址）；只接受本机回环地址，配置成其他主机、带凭据或带查询串时不输出链接。开发模式页面由 Vite 提供，需要设为 `http://localhost:5173`。
- 配置示例（把 `<仓库绝对路径>` 换成实际路径）：

```json
{
  "mcpServers": {
    "recite": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "<仓库绝对路径>/backend",
        "python",
        "-m",
        "app.mcp_server"
      ],
      "env": {
        "READER_URL": "http://127.0.0.1:8000"
      }
    }
  }
}
```

- 默认读取 `backend/data`；换过 `READER_DATA_DIR` 时，在配置的 `env` 里一起设置。

### 备份与导出

- 「复习 → 统计」提供五个只读下载：
  - 下载卡片 Markdown：按待审 / 已启用 / 已暂停分组，包含正反面、来源与下次到期；
  - 下载完整备份 `.zip`：用 SQLite 在线备份 API 生成一致性快照，包含 `app.db`、`docs/` 原始文件、`manifest.json` 与恢复说明；`lancedb/` 不进包，启动时会自动重建。
  - 下载 Anki 卡片 `.apkg`：默认导出已启用卡片的正面、背面与来源；GUID 固定为卡片 id，重复导入不会重复建卡；FSRS 调度状态留在本应用，Anki 会按新卡处理。
  - 下载标注 Markdown：按资料分组，每条标注带页码、引文、备注与标签；文字按原文输出（HTML 与列表/标题符号会被转义，不会被当成 Markdown 结构），末尾附「回到原文」链接，Zotero 导入的 PDF 另有「在 Zotero 中打开」。"回到原文" 的地址取下载请求所在的地址。
  - 下载全量 JSON：`format` / `version` / `counts` 开头，包含资料元数据与目录、全部 W3C 标注、牌组、卡片及其重放后的 FSRS 状态、只追加的复习日志、导师会话、白板图与播客脚本；不含原文分块（可由原始文件重建）、设置与用量计数。适合备份到自己的存储或喂给其他工具。
- 备份接口只读，不触发解析、索引或模型调用。恢复时停服务、把包内 `app.db` 与 `docs/` 解压覆盖 `backend/data/`，再运行 `./start.sh`。
- 备份包含个人资料与学习数据，请妥善保管，不要上传到公开位置。

### 本地生态桥接（Phase 4，可选加法）

- **Zotero 本机导入（`127.0.0.1:23119`）**：资料库下拉菜单或上传页可打开「从本机 Zotero 导入」，只访问本机 Zotero API（不引入远程 API Key），同时兼容 `imported_file`、`imported_url`（浏览器保存的本地副本）与 `linked_file`（支持 `attachments:` 相对前缀，严格校验允许根目录与符号链接边界，绝不移动或改写 Zotero 原文件）。重复导入同一 `attachmentKey` 幂等返回；导入后的 PDF 在工具栏提供按附件自身 `attachmentKey` 生成的 `zotero://open-pdf/library/items/{attachmentKey}?page={n}` 跳回链接。
- **Zotero 新存文献自动导入（可选开关，默认关闭）**：在「从本机 Zotero 导入」对话框里打开后，只有**开启之后**新存入 Zotero 的 PDF / EPUB 会被自动导入并排队解析；开启时库里的现有附件记为基线，不会被动。应用运行期间每 20 秒检查一次，应用没开时新存的文献在下次启动后补上；每轮最多导入 3 篇，尚未下载到本地的附件会再等几轮，仍不行则在对话框里列出原因并停止重试（可手动导入）。在阅读器里删除自动导入的资料后它不会再次出现。开关与基线存 SQLite；对 Zotero 始终只读。
- **AnkiConnect 手动推卡（`127.0.0.1:8765`）**：在「复习 → 统计」提供可选的手动推送到 AnkiConnect（只在用户显式点击时执行，不做后台自动同步，不改写本地 FSRS 日志）；通过每张卡片唯一标签 `jsr::card::<card_id>` 幂等去重更新，来源来自 Zotero 的卡片背面会附带 `zotero://open-pdf` 深度链接；首次推送会在 Anki 自动创建笔记类型「ReCite」（可用 `ANKI_NOTE_TYPE` 指定已有类型，按前两个字段映射正反面），更换目标牌组时会把已推送卡片一起移动，失败时逐卡显示原因。未启动 Zotero 或 Anki 时所有核心功能照常可用。
- **Obsidian 隔离导出（可选）**：在 `backend/.env` 配置 `OBSIDIAN_EXPORT_DIR`（必须是已存在的绝对路径）后，阅读器工具栏出现「Obsidian」按钮；点一下把当前资料的持久标注与关联卡片写成该目录下的 `jsr-<doc_id>.md`。文件带 YAML Frontmatter（`jsr_doc_id`、`jsr_reader_url`、`jsr_annotation_count`、`jsr_card_count` 等），正文包含引文、备注、卡片正反面、来源页码与「回到原文」链接。重复导出按资料 ID 覆盖同一文件；同名文件若不是本工具生成（缺少 `jsr_generated: true` 标记）会拒绝覆盖；导出目录之外的文件一律不读不写。未配置时按钮隐藏，其余功能不受影响。

### Obsidian Markdown 卡片

- 每条完成的回答底部可复制 Markdown 卡片：问题、回答、实际引用到的来源清单（文件名、页码、`[cN]`、`> [!quote]` 原文摘录）。

## 技术栈

| 层 | 技术 |
| --- | --- |
| 后端控制面 | Python 3.14、FastAPI 0.165、Uvicorn、SQLite（WAL）、PyMuPDF |
| 后台 Worker | 独立进程 + 每批次一次性子进程；Docling 2.155（版面模型）、LanceDB 0.42 |
| 检索 | LanceDB 原生全文（ICU 分词）+ 可选向量混合（RRF）；回退 jieba + BM25；可选上下文索引前缀与外部 rerank |
| 学习闭环 | 后端苏格拉底四态状态机；py-fsrs 6.3（FSRS-6）、只追加复习日志、考期感知调度 |
| 交互实验 | 独立 sandbox iframe（仅 `allow-scripts`）+ 零外联 CSP + 来源校验的 ResizeObserver 高度回传 |
| 声明式组件 | Zod 4 严格 JSON 校验；ECharts 6 按需注册 bar/line/pie，独立懒加载 chunk |
| 空间白板 | React Flow（@xyflow/react）+ elkjs 自动布局；图 JSON 存 SQLite，按需懒加载 |
| 双人播客 | 脚本 JSON + OpenAI 兼容 TTS（`/audio/speech`）+ ffmpeg 拼接 / 响度归一化；逐句毫秒时间轴 |
| 外部集成 | MCP 2.3（stdio）：检索、原文、卡片与薄弱点工具 |
| 模型接入 | LiteLLM（统一走 OpenAI 兼容协议）、可选嵌入模型 |
| 前端 | Vite 7、React 19、TypeScript 5.9、Tailwind 3、pdfjs-dist 6、foliate-js 1.0、Mermaid 12、Markmap 0.18 |
| 存储 | SQLite `app.db`（元数据 / 分块 / 标注 / 任务）+ LanceDB 目录 + 原始文件 |

## 目录结构

```text
justasimple-reader/
├── start.sh                    # 构建前端，启动 API + 解析 Worker
├── dev.sh                      # 开发模式：Vite + FastAPI + Worker
├── check.sh                    # 回归门禁：后端 pytest + uv pip check + 前端 typecheck/build/vitest + OCR 测试
├── doctor.sh                   # 后台能力与外部桥接只读自检
├── desktop.sh                  # Tauri 桌面壳调试 / 暂存 / 打包脚本
├── LICENSE                     # Apache-2.0
├── AGENTS.md                   # 不可破坏的契约与迭代纪律
├── docs/MAINTENANCE.md         # 维护、回滚与手动回归手册
├── src-tauri/                  # 可选桌面薄壳（Tauri v2 + 受管 uv 运行时 + 矢量图标构建）
├── backend/
│   ├── pyproject.toml          # 依赖真相源（API 依赖 / dev 组 / worker 组）
│   ├── uv.lock
│   ├── .env.example
│   └── app/
│       ├── main.py             # API、SSE 问答、标注、静态资源与 CSP
│       ├── worker.py           # 监督进程 + 一次性批次子进程
│       ├── handlers.py         # parse / index / reindex / unindex / contextualize
│       ├── jobs.py             # 持久化任务队列（租约、检查点、重试）
│       ├── db.py               # SQLite（WAL）与版本化迁移
│       ├── store.py            # 文档、分块、标注、旧版 JSON 导入
│       ├── index.py            # LanceDB 全文 / 混合检索
│       ├── retrieval.py        # 索引优先、BM25 兜底、可选重排
│       ├── contextual.py       # 上下文检索摘要生成与文本哈希缓存
│       ├── rerank.py           # 可选 Jina / Cohere 兼容重排
│       ├── embeddings.py       # 可选的向量化
│       ├── tutor.py            # 苏格拉底状态机与控制行剥离
│       ├── cards.py            # 卡片、牌组、FSRS 只追加日志与重放
│       ├── boards.py           # 空间白板图校验与存取
│       ├── podcast.py          # 播客脚本解析、TTS 与 ffmpeg 音频流水线
│       ├── podcasts.py         # 播客持久化与 Worker 生成编排
│       ├── export.py           # 备份 zip、卡片/标注 Markdown、Anki .apkg 与全量 library.json 导出
│       ├── mcp_server.py       # MCP stdio 工具（只读 + 待审卡片；结果带 reader_url / zotero_url）
│       ├── zotero.py           # Zotero 本地 API 桥接：路径解析、跳回链接、附件扫描
│       ├── zotero_sync.py      # Zotero 导入路径与「新存文献自动导入」（可选开关）
│       ├── obsidian.py         # Obsidian 隔离导出（单一目录、按资料幂等）
│       ├── links.py            # 回环阅读器深链接（MCP 与导出共用）
│       ├── markdown.py         # 导出用 Markdown 文本转义
│       ├── ankiconnect.py      # AnkiConnect 手动推卡（幂等，不依赖界面语言）
│       ├── doctor.py           # 后台能力自检快照
│       ├── llm.py              # LiteLLM 接入、提示词、错误信息
│       ├── annotations.py      # W3C 选择器与校验
│       ├── ingest.py           # PDF 原生文本层抽取与分块
│       └── parsers/            # adapter 路由：pymupdf / docling / epub
├── frontend/
│   ├── public/sandbox.html     # 交互实验宿主（零外联 CSP，只接受一次渲染命令）
│   ├── src/
│   │   ├── App.tsx             # 资料状态轮询、阅读器切换、删除/重解析、深链接落地
│   │   ├── components/
│   │   │   ├── PdfViewer.tsx
│   │   │   ├── EpubViewer.tsx  # foliate-js，CFI 跳转与高亮
│   │   │   ├── DiagramBlock.tsx
│   │   │   ├── ChartBlock.tsx  # ECharts 统计图（按需懒加载）
│   │   │   ├── CompareTable.tsx
│   │   │   ├── QuizCard.tsx
│   │   │   ├── ReviewDialog.tsx # 待审收件箱、今日复习、考期与准备度
│   │   │   ├── BoardDialog.tsx  # React Flow + ELK 空间白板（按需懒加载）
│   │   │   ├── PodcastDialog.tsx # 双人播客生成、播放与字幕同步（按需懒加载）
│   │   │   ├── DocumentLibrary.tsx
│   │   │   └── ...
│   │   └── foliate-js.d.ts
│   └── ...
└── tools/ocr/                  # 可选：扫描版 PDF → 不可见文字层
```

## 桌面应用（可选）

macOS（14.0+ Apple Silicon）上可以打成独立窗口的应用，不再依赖浏览器标签页：

```bash
./desktop.sh dev     # 调试壳：需先构建 frontend/dist，运行时复用仓库的 backend/.venv 与 backend/data
./desktop.sh build   # 构建 .app / .dmg（会先构建前端、暂存运行时）
```

产物在 `src-tauri/target/release/bundle/macos/`。桌面壳只做三件事：启动时检查受管 Python 环境、拉起本地 API 与 Worker、退出时优雅停掉它们（超时升级强杀）；PDF/EPUB 仍由 FastAPI 提供页面，壳内加载 `http://127.0.0.1:8000`。

- 构建桌面包除 Node 与 uv 外，还需要本机安装 Rust 工具链与 `cargo-tauri`（`cargo install tauri-cli`）。
- 安装包不包含 Python、Docling 或 PaddleOCR，只带后端源码、`uv` 二进制和构建好的前端；每次启动执行 `uv sync --frozen --no-dev` 对齐受管环境（首次启动需要联网下载依赖与默认 `worker` 组，之后命中本地缓存秒级完成；`uv.lock` 当前仅含 macOS 14+ Apple Silicon 轮子）。
- 应用数据目录（macOS `~/Library/Application Support/ReCite/`，Windows `%APPDATA%\ReCite\`）：
  - `data/`：资料库（`app.db`、`docs/`、`lancedb/`、`podcasts/`）；
  - `runtime/venv/`：uv 管理的 Python 环境；
  - `logs/`：`api.log`、`worker.log`、`runtime.log`；
  - `.env`：模型与桥接配置（首次启动会生成注释模板，桌面壳通过 `READER_ENV_FILE` 交给 API 与 Worker 读取）。
- 迁移现有资料：退出应用，把仓库 `backend/data/` 的内容复制到上述 `data/` 目录。
- 退出时壳会调用带一次性令牌的 `/api/internal/shutdown`，等待 API 停止后再结束 Worker（Unix 进程组超时升级 `SIGKILL`）；端口固定 8000。
- 图标源文件是 `src-tauri/icons/recite.svg`；改图后运行 `node src-tauri/icons/build.mjs`（需要 `rsvg-convert`）重新生成全部平台图标，再 `./desktop.sh build`。
- 构建产物未签名；macOS 首次打开可右键「打开」，Windows 会经过 SmartScreen 提示。
- Windows 构建脚本与壳代码已做兼容（需本机安装 Rust、`cargo-tauri`、Node 与 uv，可在 Git Bash 中执行 `./desktop.sh build`），但尚未在真实 Windows 机器上实测验证。

## 环境要求

- Web 模式：macOS / Linux（Windows 建议 WSL）；Node.js 24。
- 桌面构建：macOS 14+（Apple Silicon）或原生 Windows；需额外安装 Rust 与 `cargo-tauri`。
- uv（`brew install uv`）。后端 Python 由 uv 管理，首次 `uv sync` 会准备 3.14 解释器。
- 首次解析 PDF 时 Docling 会下载版面模型（约 0.6 GB）到 `~/.cache/huggingface`，随后离线可用。

## 安装

```bash
cd backend && uv sync          # API + 开发依赖 + Worker（Docling）
cd ../frontend && npm install
cd .. && cp backend/.env.example backend/.env   # 可选
```

只想要快速文本层解析、不装 Docling 时：

```bash
cd backend && uv sync --no-group worker
echo "PDF_PARSER=pymupdf" >> .env
```

## 启动

```bash
./start.sh                                        # 构建前端，API 与 Worker 一起启动
PORT=8001 READER_URL=http://127.0.0.1:8001 ./start.sh  # 自定义端口（同步 READER_URL 以保持导出/MCP 链接正确）
./dev.sh                                          # Vite 5173 + FastAPI 8000 + Worker
```

`./start.sh` 是最终入口：只开 API 而不开 Worker 时，上传的资料会一直停在「排队中」，页面顶部会给出提示。

## 后台能力自检

```bash
./doctor.sh            # 打印上下文检索 / 重排 / 双人播客 / ffmpeg 与本地桥接（Zotero / Obsidian / AnkiConnect）状态
./doctor.sh --strict   # 任一后台能力处于回退态时返回非零，适合上线前检查
```

它读取与 API / Worker 相同的 `.env` 与进程环境（若 `app.db` 已存在，还会只读查询 Zotero 自动导入开关状态），不启动服务、不调用模型、不写数据库。输出会明确区分「已启用」「回退（未开启）」「配置不一致」：例如 `CONTEXTUAL_RETRIEVAL=1` 但缺少 `OPENAI_*`、只配了 `RERANK_BASE_URL` 没配 `RERANK_MODEL`、配了 `TTS_MODEL` 但缺 `ffmpeg`，或 `OBSIDIAN_EXPORT_DIR` / `READER_URL` / Zotero / AnkiConnect 配置无效，都会以非零退出并说明原因。前端「API 设置」不影响这些后台能力。

## 配置模型

右上角「API 设置」填写 Base URL、API Key、Model（可选「轻量模型」，用于图表修复等后台小任务）。配置只写入浏览器 `localStorage`，请求时通过请求头发给本机后端。

任意兼容 OpenAI Chat Completions 且支持流式响应的服务都可以使用：

| 服务 | Base URL 示例 | Model 示例 |
| --- | --- | --- |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| 通义千问兼容模式 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| Ollama | `http://localhost:11434/v1` | `qwen2.5:7b` |

> 框选提问需要模型支持 `image_url` 视觉输入；普通文本问答无此限制。可用 `OPENAI_VISION_MODEL` 单独指定更便宜的视觉模型（仅在使用后端端点时生效，主模型保持不变）。没有真实 Key 且 Base URL 仍是默认 OpenAI 地址时，聊天会直接提示未配置，不会把资料发到云端。

后端 `.env` 可提供的默认值（前端填写优先）：

```dotenv
OPENAI_API_KEY=
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4o-mini
OPENAI_LIGHT_MODEL=
OPENAI_VISION_MODEL=         # 框选提问的视觉模型；留空使用请求/主模型

# 可选：向量化。不配置就是纯全文检索，不会产生任何向量调用。
EMBEDDING_MODEL=
EMBEDDING_BASE_URL=          # 默认沿用 OPENAI_BASE_URL
EMBEDDING_API_KEY=           # 默认沿用 OPENAI_API_KEY

# 上下文检索（Phase 3）：索引阶段为每个片段生成背景摘要。
# 关闭时完全不产生模型调用；开启后由 Worker 使用上面的 OPENAI_*，
# 并优先使用 OPENAI_LIGHT_MODEL。大文档按 4.8 万字符窗口截取。
CONTEXTUAL_RETRIEVAL=0
CONTEXTUAL_MAX_CHUNKS=2000
# 设为 0 时只保留手动生成，避免索引完成后自动消耗大量 token。
CONTEXTUAL_AUTO=1

# 可选重排：Jina / Cohere 兼容的 /rerank 接口。两项都填才启用。
RERANK_BASE_URL=             # 例：https://api.jina.ai/v1
RERANK_API_KEY=
RERANK_MODEL=                # 例：jina-reranker-v3

# 双人播客：TTS_MODEL 是开关；缺省沿用 OPENAI_BASE_URL / OPENAI_API_KEY。
# 需要本机安装 ffmpeg 与 ffprobe。
TTS_MODEL=                   # 例：qwen3-tts-flash / tts-1 / kokoro
TTS_BASE_URL=                # 留空沿用 OPENAI_BASE_URL
TTS_API_KEY=                 # 留空沿用 OPENAI_API_KEY
TTS_VOICE_A=alloy
TTS_VOICE_B=verse
TTS_FORMAT=mp3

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
WORKER_LOG_LEVEL=INFO

# 可选：数据目录与阅读器回环地址（完整 bridge / OCR 变量见 backend/.env.example）
READER_DATA_DIR=
READER_URL=http://127.0.0.1:8000
```

## 数据与存储

```text
backend/data/                    # 含用户学习数据，不提交 Git；清理前请先备份
├── app.db                       # SQLite（真相源）：文档、分块、标注、任务、导师会话、卡片、牌组、复习日志、白板、播客脚本、设置
├── docs/<doc_id>/source.pdf|source.epub
├── lancedb/                     # 检索索引（可删除，启动时自动从 app.db 重建）
└── podcasts/                    # 生成的播客 MP3（可重建产物）
```

- **不要把 `app.db` 当临时缓存**：标注、卡片、FSRS 复习日志、白板、播客脚本与设置全部只在 `app.db` 中。换机或清库前请先用「复习 → 统计 → 下载完整备份」导出。
- 分块字段保持 `id`、`doc_id`、`doc_name`、`page`、`text`、`bboxes`；EPUB 分块额外带 `cfi` 与 `heading`。
- 0.1 版的 `meta.json` / `chunks.json` 目录会在启动时自动导入一次；旧文件原样保留，不原地改写。
- 0.3 的导师会话、卡片、牌组与复习日志通过 SQLite 版本迁移自动建表，已有资料与标注不受影响。
- 只想重建检索索引时，停服务后仅删除 `backend/data/lancedb/` 再启动即可；若确实要彻底清空重来（会丢失全部学习记录，请先备份），停服务后删除 `backend/data/app.db*`、`backend/data/lancedb/`、`backend/data/podcasts/` 与 `backend/data/docs/*`（保留 `.gitkeep`）。

## API

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/health` | 健康检查 |
| `GET /api/status` | Worker 心跳、排队任务数、嵌入、解析器、上下文检索与重排状态 |
| `GET /api/documents` | 资料列表（含 `format`、`status`、`error`、`index_state`） |
| `POST /api/documents` | 上传 PDF / EPUB（multipart：`file`、`kind`），立即返回 `queued` 元数据 |
| `GET /api/documents/{doc_id}` | 元数据 + EPUB 目录（`toc`） |
| `GET /api/documents/{doc_id}/file` | 原始文件 |
| `GET /api/chunks/{chunk_id}` | 单个文本片段（含 bboxes 与 W3C selectors） |
| `GET /api/search` | 本地即时全文/混合检索（`q`、`doc_ids`、`limit`），不调用对话模型 |
| `POST /api/documents/{doc_id}/reparse` | 重新排队解析（202） |
| `POST /api/documents/{doc_id}/contextualize` | 为单份资料排队生成检索上下文（202；未配置时 409） |
| `POST /api/contextual/run` | 为所有缺少上下文的资料排队（202；未配置时 409） |
| `GET /api/contextual/stats` | 上下文就绪比例、片段覆盖、token 用量与缓存命中率 |
| `GET /api/boards` | 白板列表（标题、节点/连线数与更新时间） |
| `POST /api/boards` | 新建白板 |
| `GET /api/boards/{id}` | 读取白板图 JSON |
| `PUT /api/boards/{id}` | 校验并保存白板标题与图 JSON |
| `DELETE /api/boards/{id}` | 删除白板 |
| `GET /api/podcasts` | 播客列表（状态、时长、可用音频） |
| `POST /api/podcasts` | 为所选资料排队生成双人播客（202） |
| `GET /api/podcasts/{id}` | 播客脚本、逐句时间轴与状态 |
| `POST /api/podcasts/{id}/retry` | 重新生成失败的播客（202） |
| `GET /api/podcasts/{id}/audio` | 播放 / 下载 MP3 |
| `DELETE /api/podcasts/{id}` | 删除播客与音频文件 |
| `DELETE /api/documents/{doc_id}` | 删除资料及其原始文件（204） |
| `GET/POST /api/documents/{doc_id}/annotations` | W3C 标注列表 / 新建 |
| `PATCH /api/documents/{doc_id}/annotations/{id}` | 更新标注备注与类型（保留原定位） |
| `DELETE /api/documents/{doc_id}/annotations/{id}` | 删除标注 |
| `POST /api/chat` | 跨勾选资料检索 + 可选视觉输入 + 流式回答；`mode=quick|socratic` |
| `POST /api/diagrams/repair` | 图表语法的一次修复尝试（轻量模型） |
| `POST /api/tutor/sessions` | 显式创建导师会话（聊天中也可隐式创建） |
| `GET /api/cards?status=` | 卡片列表（`pending` / `active` / `suspended`） |
| `POST /api/cards` | 新建卡片（默认进入待审收件箱） |
| `PATCH /api/cards/{id}` | 编辑正反面或切换状态（启用 / 暂停） |
| `DELETE /api/cards/{id}` | 删除待审卡片 |
| `POST /api/cards/{id}/review` | 提交评分 1–4（Again/Hard/Good/Easy） |
| `POST /api/cards/{id}/undo` | 追加撤销记录并重放卡片状态 |
| `GET /api/review/queue` | 当前到期卡片 |
| `GET /api/review/summary` | 待审、到期、活跃卡片、准备度与牌组信息 |
| `GET /api/review/stats?days=30` | 每日复习量、四档评分分布、记得率、到期预测 |
| `GET /api/export/cards.md` | 下载卡片 Markdown（只读） |
| `GET /api/export/annotations.md` | 下载全部标注的 Markdown，含引文、备注与回跳链接（只读） |
| `GET /api/export/library.json` | 下载全量学习数据 JSON（只读） |
| `GET /api/export/cards.apkg?status=active` | 下载 Anki 卡片包（只读） |
| `GET /api/export/backup.zip` | 下载含 `app.db` 与原始资料的备份 zip（只读） |
| `GET /api/integrations/status` | 探测本机 Zotero（23119）与 AnkiConnect（8765）可用性 |
| `GET /api/integrations/zotero/items` | 列出本机 Zotero 可导入的 PDF/EPUB 附件（含路径可解析状态） |
| `POST /api/integrations/zotero/import` | 按 `attachment_key` 只读导入 Zotero 附件并入队解析（幂等） |
| `GET /api/integrations/zotero/auto-import` | 「新存文献自动导入」的状态：开关、基线数量、已自动导入篇数、失败原因 |
| `PUT /api/integrations/zotero/auto-import` | 开关自动导入；开启时以当前库为基线（Zotero 未运行返回 503） |
| `POST /api/integrations/zotero/auto-import/check` | 立即检查一次新文献（未开启返回 409） |
| `GET /api/integrations/obsidian` | Obsidian 隔离导出是否已配置（只读） |
| `POST /api/documents/{id}/export/obsidian` | 把该资料的标注与卡片写入 `OBSIDIAN_EXPORT_DIR`（幂等覆盖本工具生成的文件） |
| `POST /api/integrations/anki/push` | 显式手动推送本地卡片到本机 AnkiConnect（按标签幂等更新） |
| `GET /api/decks` | 牌组列表 |
| `POST /api/decks` | 新建牌组 |
| `PATCH /api/decks/{id}` | 设置名称、考期与目标保留率 |
| `DELETE /api/decks/{id}` | 删除空牌组（默认牌组不可删） |

`/api/chat` 的 SSE 事件顺序：

```text
citations → tutor? → delta* → (error?) → done
```

```text
data: {"type":"citations","data":{"c1":{...chunk...},"c2":{...chunk...}}}
data: {"type":"tutor","data":{"session_id":"tut_...","state":"scaffolding","attempt_count":1,...}}
data: {"type":"delta","content":"根据资料，……"}
data: {"type":"error","message":"模型调用失败：……"}
data: {"type":"done"}
```

`citations` 永远是第一条事件。`tutor` 只在 `mode=socratic` 时出现，且一定在第一条 `delta` 之前；快查模式仍是原来的 `citations → delta* → (error?) → done`。失败时保留已输出内容并发送 `error`，最后仍发送 `done`。所选资料全部未就绪时返回 409。

## 检索说明

- 全文索引使用 LanceDB 原生索引与 ICU 分词；查询里的引号、括号、`+`、反斜杠等符号会先被清洗为普通文本。
- 配置 `EMBEDDING_MODEL` 且端点可用（真实 Key，或非默认 Base URL）后，解析完成会顺带写入向量，检索升级为混合 + RRF；更换模型（名称或维度变化）会使旧向量作废并自动重建。默认 OpenAI 地址没有真实 Key 时保持纯全文，`/api/status` 会说明原因。
- 开启 `CONTEXTUAL_RETRIEVAL=1` 后，每个片段会多一段 60–120 字的背景摘要。摘要进入全文索引与向量，但回答提示词只使用原始片段文字；摘要生成失败时退回「第 N 页 · 章节」式元数据。
- 配置 `RERANK_BASE_URL` 与 `RERANK_MODEL` 后，先取 Top-30 候选交给重排器，再取 Top-6；重排调用失败、超时或返回空结果时保持原召回顺序，不影响回答。
- LanceDB 不可用、索引未就绪或查询出错时，回退到内存 jieba + BM25；两条通道返回同一种分块结构，并且都会使用上下文摘要与章节标题。

## 安全说明

- 生产页面（含 `/` 与 `/index.html`）由 FastAPI 下发内容安全策略与 `X-Frame-Options: DENY`：`script-src 'self' 'wasm-unsafe-eval'`，`connect-src 'self'`，`frame-src 'self' blob:`，`frame-ancestors 'none'`，`object-src 'none'`。
- EPUB 内容在 foliate-js 的同源沙箱 iframe（`allow-same-origin allow-scripts`）中渲染。该库明确要求配合严格 CSP 使用；浏览器测试已验证含恶意脚本的 EPUB 无法执行脚本、无法访问父页面、无法外发 `localStorage`。
- `/api/*` 拒绝非本机 `Origin` 的跨站请求；请求自定义外部 `base_url` 时不会继承后端 `.env` 的 `OPENAI_API_KEY`。
- 服务只监听 `127.0.0.1`，单用户本地使用，没有登录与传输加密；请勿直接暴露到公网。
- 浏览器「API 设置」的 API Key 保存在浏览器 `localStorage`，不写入后端数据库或日志。

## 自检

```bash
./doctor.sh            # 后台能力与 ffmpeg 状态
./check.sh             # 完整回归门禁
cd backend && uv run python scripts/eval_retrieval.py --mode both  # 本地离线检索评测
```

它依次运行后端 pytest、`uv pip check`、前端 typecheck、生产构建、前端纯函数测试（vitest）与 OCR 纯函数测试。后端测试覆盖：坐标与分块契约、任务队列语义、ICU 中文检索、跨进程可见性、EPUB CFI（独立校验器）、标注校验、苏格拉底状态转移与控制行剥离、FSRS 只追加日志重放与撤销、复习统计口径、artifact / 声明式围栏提示词契约、上下文摘要生成与哈希复用、重排回退、白板图校验与 CRUD、播客脚本降级解析与时间轴、音频拼接与 API、MCP 工具注册与只读行为、chunk 定位接口、API 生命周期与 SSE 顺序。前端测试覆盖：引用链接转换与流式半截角标、围栏占位、声明式 JSON 校验与 artifact 包装/去标签、回答到白板的节点生成、播客字幕时间轴。

## 已知边界

- 公式默认不转 LaTeX：Docling 的公式模型额外约 600 MB，实测从 0.48 秒/页降到 5.8 秒/页。公式区域仍有坐标；用框选提问阅读公式。需要 LaTeX 时设 `DOCLING_FORMULA=true`。
- EPUB 的 CFI 由独立校验器与浏览器实测覆盖，但极端排版（固定版式、脚注弹层）尚未逐本验证；引文选择器用于兜底重定位。
- 标注目前支持 PDF 框选高亮、PDF/EPUB 收藏 AI 引用、列表管理、备注编辑与转待审复习卡；EPUB 跳转与持久高亮均支持 CFI 失效后按 `TextQuoteSelector` 在章节内重定位，EPUB 自由划词新建标注留待后续补充。
- 深学的判定依赖模型遵守首行控制行协议；模型不输出时后端按「未判定」处理，状态不会前进，用户仍可手动查看解析。
- 导师会话只保存教学状态（阶段、尝试次数、探测题、文档范围）；对话正文仍随请求携带，不写入数据库。
- 交互实验沙箱能阻断 fetch / XHR / WebSocket / beacon、远程图片 / 脚本 / 样式与嵌套 frame；但 JavaScript 主动改写 `location.href` 触发的文档导航不受 CSP 控制。沙箱是 opaque origin，读不到主页面 DOM、存储与 API 配置。实验内容由当前模型生成，请只运行你信任的模型输出。
- 交互实验与图表一样依赖模型遵循围栏协议；模型未按要求输出时，内容退回普通代码块显示。
- 声明式组件只接受约定的三种 JSON schema；模型输出不合法时回退到原始 JSON 与错误信息。统计图是静态数据快照，不提供缩放、联动或导出。
- 上下文摘要由 Worker 使用后端 `.env` 的模型配置生成，不会读取浏览器里的 API 设置，也不把 Key 写入任务载荷或数据库。摘要属于生成内容，可能出错；它只影响召回，不会作为回答依据展示给模型。
- 上下文检索默认关闭；大文档按 4.8 万字符窗口生成，单份资料默认最多 2000 个片段。开启前请估算模型费用，`GET /api/contextual/stats` 只统计提供方回报的 token 与缓存 token，不做估算。
- 重排器是可选外部服务；未配置时不产生任何重排请求，配置后只发送问题与候选片段文本，不发送本地路径或 API Key（Key 只放在请求头）。
- 白板图由浏览器生成与编辑，后端只做形状校验（节点/边上限、坐标有限、边端点存在）后存 SQLite；白板不会触发模型调用或索引写入。单板默认上限 200 个节点、400 条连线、节点文本 2000 字。
- 播客的脚本与 TTS 都由后端 `.env` 配置生成，不读取浏览器 API 设置，也不把 Key 写入任务载荷或数据库。音频写入 `backend/data/podcasts/`，属于可重建产物；脚本、时间轴与元数据随 SQLite 备份，音频不强制进备份。
- 播客脚本可能包含模型错误；它只用于生成音频与字幕，不会写回资料或卡片。TTS 与 ffmpeg 未配置时接口直接返回原因，不产生半成品。
- 学习统计的「每日复习量」包含后来撤销的记录（活动确实发生过），「记得率」只计有效复习；这是有意区分，不是口径漂移。
- 学习统计是全库口径；复习队列与准备度跟随所选牌组。删除牌组前必须先移走或删除其中的卡片。
- MCP Server 没有鉴权，只适合本机使用；stdio 被协议占用，服务端日志必须走 stderr，不能 print 到 stdout。
- APKG 只含卡片文本：换行转成 `<br>`、HTML 已转义；不含图片、LaTeX 与 FSRS 调度状态，Anki 侧会按新卡和自己的调度器处理。
- 复习调度目前使用 FSRS 默认参数（统计看板已在「复习 → 统计」提供）；积累 1,000 条复习记录后再按需接入个性化 FSRS 参数优化器。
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

Phase 1 的承重柱已经立住；Phase 2 的可见能力已落地：苏格拉底状态机、快查/深学双轨、FSRS-6 只追加日志、卡片分诊收件箱、考期就绪度、零外联交互实验沙箱，以及统计图 / 对比表 / 测验卡声明式组件；复习面板也已带上基础学习统计。AG-UI 事件协议仍有意沿用现有 SSE。MCP Server 已提供只读工具与待审卡片创建。Phase 3 的上下文检索、可选重排、React Flow 空间白板与双人播客已落地；Phase 4 第一块（Zotero 本机 23119 只读导入与 `zotero://open-pdf` 跳回、AnkiConnect 8765 手动幂等推卡）已落地；第二块已落地：MCP 检索结果带 `reader_url` / `zotero_url`，可在浏览器或 Zotero 中回到原文页，Zotero 新存文献可选自动导入，并补齐标注 Markdown 与全量 JSON 导出；Obsidian 隔离导出通道已落地（只写配置的单一目录）。后续按需推进：FSRS 个性化参数优化器（累计复习超 1,000 条后启用）、Obsidian 完整 Vault 桥接（需另行明确授权）、MCP-Apps 小部件导出及可选网页导入。
