# 维护守则

这个仓库是本地单人使用的学习工具，不是要长期扩张的产品。维护目标只有两个：真实阅读时能打开，引用能对得上。下面五条习惯都是为了以最低成本守住这两点。

## 1. 先读 `AGENTS.md`，守住契约

根目录的 `AGENTS.md` 是项目章程。改代码前先读一遍；确实需要改契约时，先改章程并写清迁移方式，再动代码。当前受保护的部分：

| 契约 | 当前约定 |
| --- | --- |
| 归一化 bbox | `[left, top, right, bottom]`，左上角原点，按页宽/页高归一化到 `0.0–1.0`，4 位小数。每个原始文本块或块内被拆分的行组一个矩形，双栏页不能合并。 |
| 分块字段 | `id`、`doc_id`、`doc_name`、`page`、`text`、`bboxes`；EPUB 额外 `cfi`、`heading`。`id` 为 `{doc_id}_p{page}_{序号}`。 |
| SSE 顺序 | `citations` 第一条；随后 `delta`；失败时 `error`；最后一定 `done`。 |
| 任务队列 | 解析与建索引只在 Worker 里；任务可重入、按页检查点、失败写清原因。 |
| 检索 | LanceDB 全文固定 `base_tokenizer="icu"`；读前 `checkout_latest()`；不可用时回退 BM25。 |
| 内容安全 | 生产页面（含 `/` 与 `/index.html`）由 FastAPI 下发严格 CSP 与 `X-Frame-Options: DENY`；`foliate-js` 因 WebKit 事件要求在 EPUB iframe 中同时启用 `allow-same-origin` 与 `allow-scripts`，因此 FastAPI 的 CSP 是阻止书本脚本与外联的硬防线，绝不能在任何 HTML 入口漏发；`/api/*` 拒绝非本机 `Origin`。 |
| 定位 | 每个分块与标注都带 W3C selector，并冗余保存 TextQuoteSelector。 |
| 卡片跳原文 | 只通过 `GET /api/chunks/{id}` 取 chunk，再走既有 highlight / 文档切换链路；不要另建一套定位。 |
| 深学状态机 | 阶段固定 `diagnostic → scaffolding → retrieval_check → consolidation`（另有 `complete`）；尝试计数与答案封锁由后端维护；模型首行控制行 `<<TUTOR ...>>` 必须在流中剥离。 |
| 交互实验沙箱 | 只有 ```artifact 围栏进沙箱；iframe 只开 `allow-scripts`；包装文档带零外联 CSP；父页面只处理来源匹配的 `artifact-resize` 消息，高度限制 120–900px。 |
| 声明式组件 | 只有 ```chart / ```compare / ```quiz 进组件渲染；围栏内是严格 JSON，由 Zod `strictObject` 校验；不合法只显示错误与原始源码，禁止执行或半渲染。测验卡「加入复习」只创建 `pending` 卡片。 |
| 复习统计 | `/api/review/stats` 的 `daily` / `ratings` 计入所有已发生复习（含撤销），`retention` 只计有效复习；日期按本地日历日分桶。 |
| 牌组 | `default` 不可删；删除前必须没有卡片；复习队列按 `deck_id` 过滤；学习统计是全库口径。 |
| 导出与备份 | 备份必须用 SQLite 在线备份 API；包内 `app.db` + `docs/` + `manifest.json`，排除 `lancedb/`；APKG 只导出文本、GUID 固定为 card id、不迁移调度状态；接口只读。 |
| MCP Server | `app/mcp_server.py` 走 stdio；工具名与参数是外部客户端契约；除 `create_card`（只建待审卡）外全部只读；stdout 只能给协议，日志走 stderr。 |
| 上下文检索 | 摘要存 `chunks.context`，只进索引与向量，不进回答提示词；Worker 只读后端 `.env` 模型配置；`context_state` 与哈希缓存语义见 `AGENTS.md` §13。`CONTEXTUAL_AUTO=0` 时只允许手动生成，避免索引后自动消耗 token。 |
| 重排 | 只在 `RERANK_BASE_URL` + `RERANK_MODEL` 都配置时启用；先召回 Top-30 再取 Top-6；超时/报错必须回退原顺序。 |
| 空间白板 | 图 JSON 由浏览器生成；后端只校验（节点 id 唯一、坐标有限、边端点存在、200/400 上限）并存取；布局只在浏览器用 elkjs。 |
| 双人播客 | 脚本 JSON + OpenAI 兼容 TTS + ffmpeg；每条台词独立合成，轮换间 400ms 静音，时间轴毫秒级；音频是可重建产物，删除播客必须删音频。 |
| 复习日志 | SQLite `reviews` 只追加；撤销是追加 `op='undo'` 并指向被撤销的 `seq`；卡片 FSRS 状态由日志重放得出，不能把缓存当唯一真相。 |
| 存储 | SQLite `app.db` 是用户学习数据真相源（不可当临时缓存删除），`lancedb/` 与 `podcasts/` 可重建；不引入独立数据库服务。 |

如果章程和代码不一致，以当前代码行为为准，先把章程补正再继续开发。

## 2. Git：小步提交，先开分支，坏改动果断回退

每完成一个能跑通的小状态就提交一次：

```bash
cd ~/projects/justasimple-reader
git status
git add -A
git commit -m "fix: 说明改了什么，以及为什么"
```

较大功能先开分支，验证通过再合并：

```bash
git switch main
git switch -c feat/<short-name>
./check.sh
git switch main
git merge --no-ff feat/<short-name>
```

同一个问题修了 2–3 轮还不对，停止打补丁，回到最后一个通过检查的提交：

```bash
git log --oneline --decorate -10
git restore .
git clean -fd
git reset --hard <good-sha>
```

基线 tag 为 `baseline-2026-12-02`。永远不要提交 `backend/data/`、`.env`、虚拟环境、`node_modules/`、`dist/`。

## 3. 最小回归线

自动检查：

```bash
./check.sh
```

它依次执行后端 pytest、`uv pip check`、前端 typecheck、前端生产构建、前端纯函数测试（vitest）与 OCR 纯函数测试。测试固定样本是 `backend/tests/fixtures/reader-smoke.pdf`。

大改之后，再手工走一遍（约两分钟）：

- [ ] 先跑 `./doctor.sh`：后台能力状态应与 `backend/.env` 一致；没有「配置不一致」，也没有意外的静默回退。
- [ ] `./start.sh` 启动，页面顶部没有「解析 Worker 未运行」提示。
- [ ] 上传 `backend/tests/fixtures/reader-smoke.pdf`，等资料变为可用；问「候鸟迁徙」，回答带 `[c1]`。
- [ ] 放大到约 150%，点击 `[c1]`：左侧滚到正确页，高亮框与原文段落对齐。
- [ ] 按 `/`（或顶部「搜索」）输入中文双字词（如「候鸟」）：不配置对话模型也应即时返回结果，点击后跳到对应页并高亮。
- [ ] 点 PDF 工具栏页码旁的「复制本页链接」，在新标签页打开：应直接落到同一页。打开一本 EPUB，翻到第二章后点工具栏的链接按钮：复制出的地址应带该章页序号，在新标签页打开后应落到同一章。用 MCP 客户端调一次 `search_library`，结果里的 `reader_url` 打开后应切到对应资料并高亮该段；把链接里的资料 id 改成不存在的值，应只提示「资料已不在资料库中」，不白屏。
- [ ] 在 PDF 按 `H` 拖拽一段文字保存标注与备注：高亮应持久叠加在页面上，刷新浏览器后仍在；点高亮可编辑备注、加入待审复习卡或删除；PDF 页码输入与目录（若文档含大纲）跳转应正常。
- [ ] 上传一本 EPUB，等可用；问一个只在后一章出现的词，点击引用应换到对应章节。
- [ ] 切到「深学」，问一个知识点：先出诊断题；回答后出现「引导」与尝试次数；点「查看解析并记入错题」，出现「修复」且卡片进入收件箱。
- [ ] 打开「复习」：收件箱里保存并启用卡片，显示答案后评分一次，再撤销，确认卡片回到今日队列。
- [ ] 提一个会输出 ```mermaid / ```markmap 的问题（或让模型画图），图表应渲染；断网时 Mermaid 修复合乎预期地失败并显示源码。
- [ ] 提一个「可调参交互实验」问题：artifact 应渲染为带「沙箱运行 · 无外联」条的面板，滑块/按钮可用；Network 中没有外部请求，控制台只出现预期的 CSP 拦截记录。
- [ ] 提一个「统计图 + 对比表 + 测验卡」问题：三个组件都应渲染；测验可以检查答案并再试一次；故意让模型输出坏 JSON 时显示「组件数据未通过校验」而不是白屏或抛错。
- [ ] 在测验卡点「加入复习」：收件箱应出现对应卡片；启用并评分一次后，「统计」里的复习量与记得率应更新。
- [ ] 在收件箱点「跳到原文」：左侧应切换到来源页并高亮同一段落，弹窗关闭。
- [ ] 新建牌组并把卡片移入，设置考期后确认显示「保留率 90%」；删除非空牌组应被拒绝，移走卡片后可删除。
- [ ] 收件箱搜索能按正反面过滤；今日复习里空格显示答案、1–4 评分、U 撤销。
- [ ] 在「复习 → 统计」下载卡片 Markdown、标注 Markdown、全量 JSON、完整备份与 Anki `.apkg`；zip 内应有 `app.db`、`docs/`、`manifest.json`；APKG 应能被 Anki 正常导入。标注 Markdown 里每条笔记应保持为文字（不出现列表/标题/HTML 结构），「回到原文」链接应能打开对应页；全量 JSON 应能整体解析，`counts` 与库里数量一致。
- [ ] 在 `backend/.env` 打开 `CONTEXTUAL_RETRIEVAL=1` 并配置模型，上传资料后打开「API 设置」：检索增强应显示资料与片段就绪比例；点「生成缺失的上下文」后，资料的 `context_state` 变为 `ready`，回答仍正常。
- [ ] 配置 `RERANK_BASE_URL` / `RERANK_MODEL` 后提一个中文问题，回答应正常；临时把重排地址改错，回答仍应正常回退。
- [ ] 在一条带引用的回答下点「加入白板」：应生成概念卡与原文卡；拖动、连线、编辑正文后关闭再打开，内容仍在；原文卡「跳到原文」应定位到对应页并高亮。
- [ ] 白板「自动布局」应重新排列节点；新增概念卡、切换/新建白板、删除白板都应正常，控制台无 React Flow 报错。
- [ ] 在 `backend/.env` 配置 `TTS_MODEL`（及 TTS 服务）并确认 `ffmpeg` 可用；点顶部「播客」选资料生成一期：应出现脚本、播放器与逐句字幕；点字幕应跳转到对应秒，音频总时长应约等于各条时长加 400ms 停顿之和。
- [ ] 删除播客后 `GET /api/podcasts` 不再列出，`backend/data/podcasts/<id>.mp3` 应被删除；脚本与时间轴在 SQLite 备份中保留。
- [ ] 打开「从本机 Zotero 导入」，打开「自动导入新保存的文献」开关：应提示把库里现有附件记为已知，资料库不应多出任何旧文献。在 Zotero 里新存一篇 PDF，20 秒内顶部应提示「已从 Zotero 自动导入」，资料库出现它并开始解析；再存一篇后点「立即检查」应立刻导入。关掉开关后新存的文献不再进来，已导入的资料保留。Zotero 未运行时开关应不可打开，已开启时对话框显示未连上的原因且其他功能不受影响。
- [ ] 在 `backend/.env` 设置 `OBSIDIAN_EXPORT_DIR` 指向一个空目录并重启；给一份资料加一条标注后点工具栏「Obsidian」：应生成 `jsr-<doc_id>.md`，Frontmatter 含 `jsr_doc_id` 与阅读器链接，正文含引文、备注、卡片与「回到原文」；再点一次不新增文件。在目录里放一个同名的无标记文件，导出应被拒绝且原文件不变；清空配置后按钮消失。
- [ ] 刷新页面：资料库与 API 设置仍在。
- [ ] 开发者工具 Network 中 PDF worker、CMap、字体、WASM 都来自本机 `/pdfjs/`；页面响应头带 `Content-Security-Policy`。

改了坐标、SSE、缩放或引用链路，必须先过这条线。

## 4. 备份与缓存边界，依赖锁是真相

`backend/data/app.db` 保存了全部标注、卡片、FSRS 复习日志、导师会话、白板、播客脚本与设置，**不是可随意清空的临时缓存**；原始 PDF/EPUB 仍建议自行保留一份。

需要换机、留档或清库前，务必先通过「复习 → 统计 → 下载完整备份」导出备份，或执行：

```bash
curl -OJ http://127.0.0.1:8000/api/export/backup.zip
```

包内 `app.db` + `docs/` 是恢复单元，`lancedb/` 与 `podcasts/` 不进包；`lancedb/` 会在下次启动时自动检测并重建。恢复步骤：停服务，把包内 `app.db` 与 `docs/` 解压覆盖 `backend/data/`，再 `./start.sh`。

- **只重建检索索引**（保留全部学习记录）：停掉服务后只删 `backend/data/lancedb/`，再启动 `./start.sh` 即可自动重建。
- **彻底清空重来**（会永久删除所有标注、卡片与复习记录，请先确认已备份）：

```bash
cd ~/projects/justasimple-reader
# 先停掉正在运行的 ./start.sh / ./dev.sh 或桌面应用
rm -rf backend/data/app.db backend/data/app.db-* backend/data/lancedb backend/data/podcasts
find backend/data/docs -mindepth 1 -maxdepth 1 -type d -exec rm -rf {} +
```

启动后重新上传即可。0.1 版的 `meta.json` / `chunks.json` 目录会在启动时自动导入一次，旧文件保留不动。

- 前端依赖以 `frontend/package-lock.json` 为准；重装用 `npm ci`，升级后把 lock 一起提交。
- 后端依赖以 `backend/pyproject.toml` + `backend/uv.lock` 为准；改依赖用 `uv add` / `uv remove`（Worker 依赖加 `--group worker`），并提交 `uv.lock`。
- `frontend/public/pdfjs/` 与 `frontend/dist/` 是生成物，可随时重建。

## 5. 克制迭代：先真用，再加功能

- 先用一个真实章节跑完整闭环：上传、勾选、提问、点角标、复制 Markdown 卡片。记下哪里卡住、多久出现一次。
- 只有真实痛点反复出现时才升级。一次只改一个点，改完过第 3 节的回归线。
- 已经有的不要再造：一键启动、桌面薄壳、PDF.js 资源本地化、双色资料类型、Snip、EPUB、图表、Markdown 导出都已可用。
- 刻意不做：把重型解析放进 API 进程、同步上传解析、LightRAG 默认底座、把 Python/Docling 塞进单文件 PyInstaller 包、容器化。
- 想做新功能时先写一句「它解决哪个已观察到的痛点、怎么验证」。写不出来就不做。

## 真实检索评测

不要在开发时凭空编题。真实使用中遇到「书里有但没搜到」「排在后面被截断」「引用指错段落」时，追加一行到 `docs/eval_cases.jsonl`：

- `question`：当时的原问题；
- `source`：资料名与页/章节（扫描件注明 OCR 输出页与原始页）；
- `expected`：预期命中的页与原文短引文；
- `observed`：实际 Top-6 页序与预期名次；
- `issue`：一句话说明是召回、排序还是定位问题；
- `date`：记录日期。

攒到 15–20 条真实错题后再调检索，比人工编 50 题更能指导优化。

## 排障顺序

1. **资料停在排队 / 解析中**：看 `/api/status` 的 `worker_alive` 与 `pending_jobs`；Worker 日志在启动它的终端，或 `WORKER_LOG_LEVEL=DEBUG` 重跑。
2. **解析失败**：`GET /api/documents/{id}` 的 `error` 有可读原因；PDF 可试着 `PDF_PARSER=pymupdf` 重跑，或用 `reparse` 接口。
3. **搜不到**：确认资料 `index_state` 不为 `none`；全文检索需要 ICU 分词，中文双字词是回归测试项。索引坏了可调用一次全量重建（把 `lancedb/` 删掉后启动，或删除文档重新上传）。
4. **EPUB 空白**：先看 CSP 控制台记录与资料状态；foliate 需要显式 `goToTextStart()` 才会渲染第一页。
5. **图表不渲染**：Mermaid 会先首词校验，再尝试一次轻量模型修复；检查「轻量模型」配置与浏览器控制台。
6. **交互实验空白**：确认模型用了 ```artifact 围栏且内容是自包含 HTML；检查控制台 CSP 记录；`frontend/public/sandbox.html` 必须被构建到 `dist/sandbox.html`。
7. **深学状态不前进**：模型是否按首行输出 `<<TUTOR verdict=...>>`；没有控制行时后端按未判定处理，这是安全兜底。可先点「查看解析」继续，不要靠前端猜状态。
8. **复习面板没有卡片**：只有深学答错或查看解析才会生成待审草稿；草稿要在收件箱保存并启用后才进入今日队列。
9. **声明式组件显示原始 JSON**：围栏内不是合法 JSON 或字段不满足 schema；看提示里的字段路径（如 `x`、`series.0.data`），并检查模型是否把 `[cN]` 或注释写进了围栏。
10. **统计页没有图**：没有复习记录时只显示提示，不渲染空图；至少评分一次后再看，或确认 `GET /api/review/stats` 的 `reviews_in_window` 大于 0。
11. **MCP 客户端连不上 / 工具为空**：确认 `command` 是 `uv`、`--directory` 指向 `backend`、`READER_DATA_DIR` 与实际数据目录一致；服务端不能把日志 print 到 stdout，否则会污染协议。
12. **APKG 导入后没有复习进度**：APKG 只带卡片文本，FSRS 状态不迁移，Anki 会按新卡安排；重复导入不会重复建卡，因为 GUID 固定为 card id。
13. **卡片「跳到原文」无效**：确认卡片来源带 `chunk_id`、资料仍在库中；`GET /api/chunks/{id}` 应返回 200。没有来源片段的卡片不会显示这个按钮。
14. **删除牌组被拒绝**：牌组里还有卡片；先在收件箱把卡片移到别的牌组或删除。默认牌组永远不能删。
15. **检索增强一直「未开启 / 待配置」**：检查 `backend/.env` 的 `CONTEXTUAL_RETRIEVAL=1`，并确认有真实 `OPENAI_API_KEY`，或 `OPENAI_BASE_URL` 指向非默认 OpenAI 的可用网关；默认 OpenAI 地址本身不算已配置。改完要重启 API 与 Worker。`CONTEXTUAL_AUTO=0` 只关闭索引后的自动生成，手动点「生成缺失的上下文」仍可用。
16. **上下文生成卡在某份资料**：`GET /api/documents/{id}` 的 `context_state` 会显示 `queued` / `generating`；失败看 `context_error`。重解析会把状态重置为 `none`，未变文本会从 `chunk_context_cache` 复用。单份资料超过 `CONTEXTUAL_MAX_CHUNKS` 会直接失败，调大上限或拆分资料。
17. **回答里出现了摘要内容 / 检索变慢**：摘要只应该在 `chunks.context` 与索引里，`llm.build_messages` 只用 `text`；若回答出现摘要，先查是否有人把 `context` 拼进了 `text`。检索变慢时检查 `RERANK_BASE_URL` 是否不可达；正常应回退且不报错。
18. **白板保存失败（422）**：后端会拒绝空文本节点、重复节点 id、指向不存在节点的连线、超过 200/400 上限或非有限坐标。检查浏览器控制台的请求体与 `detail`，不要放宽校验来掩盖前端 bug。
19. **白板打开空白 / 自动布局没反应**：先确认 `GET /api/boards/{id}` 返回的 `graph.nodes` 非空；自动布局依赖 `elkjs` 懒加载 chunk，构建后应存在 `elk.bundled-*.js`。控制台如出现 CSP 拦截，检查 `worker-src` 是否仍包含 `blob:`。
20. **播客一直排队 / 生成失败**：`GET /api/podcasts/{id}` 的 `status` / `error` 有原因；确认 `TTS_MODEL` 与 `TTS_BASE_URL` / `TTS_API_KEY`、`ffmpeg` / `ffprobe` 都存在。脚本解析失败时先看模型是否只输出了 JSON；服务会先尝试围栏、JSON 截取与 `A：/B：` 行式降级。
21. **播客字幕与音频不同步**：时间轴来自每条 WAV 的实际帧数，轮换间固定 400ms；如果改了 `PAUSE_MS`，旧播客的时间轴不会自动迁移，需要重新生成。播放器只按 `audio.currentTime` 高亮，不要用 setTimeout 自己数。
22. **播客音频占用空间**：`backend/data/podcasts/` 是可重建产物，可在停止服务后删除；脚本与时间轴仍在 `app.db`，重新生成即可。备份 zip 不强制包含音频。
23. **doctor.sh 报告配置不一致**：按输出修 `backend/.env`。常见原因是开关已开但缺 `OPENAI_*`、`RERANK_*` 只配了一半、或 `TTS_MODEL` 已配但本机缺 ffmpeg。改完重启 API 与 Worker；`./doctor.sh --strict` 会把所有回退态也判为失败，适合上线前检查。
24. **普通 PDF 高亮框过大 / 连带下方 Listing（已修复 2026-12-02）**：旧根因是 `get_text("blocks")` 的块级外包矩形，且同一个 block 被拆成多个 chunk 时共享整块 bbox。现在 `app/ingest.py` 在块被 `split_long_text` 拆分时，用 `get_text("dict")` 的 lines 级矩形按文本区间归并；Docling 通道对拆分 item 用 `parsers/lineboxes.py` 的空白无关文本对齐取行级矩形，对不上时回退 item bbox。真实样本 `Chen2026-MetamoDecode.pdf` 第 2 页右栏的 PyMuPDF 拆分块已不再共享整段矩形。若再次出现，先检查 block/item 文本与 dict 行文本是否一致，并跑 `test_a_long_block_split_into_chunks_gets_line_level_bboxes` / `test_text_bbox_aligns_across_line_reflow_and_whitespace`。
25. **聊天返回「未配置模型」**：后端没有真实 `OPENAI_API_KEY`，且 `OPENAI_BASE_URL` 为空或仍是默认 OpenAI 地址（近似的默认写法与 `local` / `ollama` 等占位 Key 也不算配置）。聊天会在检索之前直接拒绝，避免先跑检索或 embedding。这是刻意的隐私保护：不再用占位 Key 把本地资料发到云端。配置 `backend/.env`，或在「API 设置」里填 Base URL / Key；本地无 Key 网关只需填非默认 Base URL。框选提问可用 `OPENAI_VISION_MODEL` 单独指定视觉模型（仅在使用后端端点时生效）。
26. **向量检索没有生效**：`EMBEDDING_MODEL` 已设置但 `GET /api/status` 的 `embedding.reason` 说明端点不可用；需要真实 Key，或把 `EMBEDDING_BASE_URL`（或 `OPENAI_BASE_URL`）指向非默认 OpenAI 的兼容网关。此时资料保持 `index_state=fts`，全文检索仍可用，不会静默把资料发到云端。
27. **OCR 引用高亮仍然是一大块**：确认文件名含 `.ocr.pdf`（扫描 OCR 产物），并检查 `OCR_CHUNK_MAX_CHARS`（默认 120）。改完要在资料库重新解析该资料，旧 chunk 不会自动变小；普通 PDF 仍是 450 字。

## 不要在没有迁移方案时动的东西

| 对象 | 为什么 |
| --- | --- |
| 分块字段名与 `id` 格式 | 前端引用、导出、测试都按这些读取。 |
| 引用键 `c1`–`c6` | 提示词、Markdown 解析、角标组件与导出之间的协议。 |
| SSE 事件顺序 | 前端流式解析依赖 `citations` 在前、`done` 在最后；`tutor` 只能出现在 `citations` 之后、第一条 `delta` 之前，且仅限深学模式。 |
| 导师阶段名与控制行 | 前端阶段标签、提示词拼装与状态迁移都按这些字符串判断；控制行必须在流中剥离。 |
| artifact 宿主与消息协议 | `sandbox.html`、CSP 指令、`artifact-render` / `artifact-resize` 消息名与 120–900px 上限共同构成隔离边界。 |
| MCP 工具名与参数 | MCP 客户端的配置与调用都按这些名字；stdout 被协议占用，不能混入日志。 |
| 声明式围栏名与 JSON schema | `chart` / `compare` / `quiz` 的字段名、长度关系与 0 基 `answer` 是提示词、Zod 校验与渲染组件之间的协议。 |
| `reviews` 的只追加语义 | 撤销必须是新行；改成 UPDATE/DELETE 会破坏无损重算与未来参数升级。 |
| 资料颜色 `#2563EB` / `#D97706` | 角标、高亮框和资料库共同表达双色溯源。 |
| SQLite schema | 走 `app/db.py` 的版本化迁移；不要原地改旧库结构。 |
| Snip 字段名与 localStorage 键 | `image_base64`、`page`、`page_text`、`snip_doc_id` 是前后端契约；`justasimple-reader.api-settings`、`justasimple-reader.last-document` 改名会丢用户设置。 |

## 命令速查

| 目的 | 命令 |
| --- | --- |
| 全部自动检查 | `./check.sh` |
| 后台能力自检 | `./doctor.sh`；严格模式 `./doctor.sh --strict` |
| 后端测试 | `cd backend && uv run pytest tests -q` |
| 后端依赖一致性 | `cd backend && uv pip check` |
| 前端类型检查 | `cd frontend && npm run typecheck` |
| 前端纯函数测试 | `cd frontend && npm run test` |
| 前端生产构建 | `cd frontend && npm run build` |
| 重建 PDF.js 本地资源 | `cd frontend && npm run copy-pdf-assets` |
| 只跑 Worker（前台） | `cd backend && uv run python -m app.worker` |
| 只跑 MCP Server（stdio） | `cd backend && uv run python -m app.mcp_server` |
| 跑完队列后退出（脚本 / 测试） | `cd backend && uv run python -m app.worker --drain` |
| 一键启动 | `./start.sh` |
| 开发模式 | `./dev.sh` |
