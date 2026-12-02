# 维护守则

这个仓库是本地单人使用的学习工具，不是要长期扩张的产品。维护的目标只有两个：真实阅读时能打开、引用能对得上。下面五条习惯都是为了以最低成本守住这两点。

## 1. 先读 `CLAUDE.md`，守住五条契约

根目录的 `CLAUDE.md` 是项目章程。它说明这个工具为谁做、哪些行为不能变。改代码前先读一遍；确实需要改契约时，先改章程并写清迁移方式，再动代码。它主要保护以下五件事：

| 契约 | 当前约定 |
| --- | --- |
| 归一化 bbox | `[left, top, right, bottom]`，以页面左上角为原点，按页宽/页高归一化到 `0.0–1.0`，保留 4 位小数。一个 Chunk 保留每个原始文本块的矩形，双栏页不能合并成一个跨栏大矩形；合并只在页内进行。 |
| SSE 顺序 | `citations` 永远是第一条事件；随后是若干 `delta`；模型失败时发 `error`；最后一定发 `done`，失败时也一样。前端和导出都依赖这个顺序。 |
| 本地 PDF worker | PDF.js worker 通过 Vite 的 `?url` 从本地包打进构建；CMap、标准字体、WASM、ICC 由 `frontend/scripts/copy-pdf-assets.mjs` 复制到 `frontend/public/pdfjs/`，页面从 `/pdfjs/` 读取。全部本地加载，不接 CDN。 |
| 数据布局 | `backend/data/docs/<doc_id>/` 下固定为 `source.pdf`、`meta.json`、`chunks.json`。`doc_id` 是 12 位小写十六进制；`kind` 只有 `textbook` / `reference`，缺失时按 `textbook` 兼容读取。 |
| 多资料与 Snip 字段 | `ChatRequest.doc_ids` 是当前检索范围，所有勾选资料合成一个 BM25 语料，Top-6 映射为 `c1`–`c6`；`doc_id` 只保留单资料兼容。Snip 请求字段固定为 `image_base64`、`page`、`page_text`、`snip_doc_id`，与 `question` 一起提交。前后端共用这些字段名。 |

如果章程和代码不一致，以当前代码行为为准，先把章程补正再继续开发，避免契约悄悄漂移。

## 2. Git：小步提交，先开分支，坏改动果断回退

每完成一个能跑通的小状态就提交一次，不要攒一天再提交：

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
# 开发并验证
./check.sh
git switch main
git merge --no-ff feat/<short-name>
```

同一个问题修了 2–3 轮还不对，停止继续打补丁，回到最后一个已知可用的提交：

```bash
git log --oneline --decorate -10        # 找最后一个通过检查的提交
git restore .                           # 丢弃未提交的修改（已跟踪文件）
git clean -fd                           # 丢弃未跟踪的新文件；执行前先看 git status
git reset --hard <good-sha>             # 本地回退到好提交，会丢弃之后的提交
git revert <bad-sha>                    # 已经推送到远端的坏提交，用 revert 保留历史
```

本仓库的基线是 initial commit：`95b3d38 chore: import working source-linked reader baseline`，并打了 annotated tag `baseline-2026-12-02`；后续的 `chore/maintenance-guardrails` 从它切出。回退时以基线 tag 或之后任一通过 `./check.sh` 的提交为锚点。

永远不要提交 `backend/data/docs/*`、`backend/.env`、虚拟环境、`node_modules`、`dist`。它们已在 `.gitignore` 中。

## 3. 最小回归线

自动检查一条命令：

```bash
./check.sh
```

它依次执行后端 pytest、后端 `pip check`、前端 `typecheck`、前端生产构建，以及 OCR 预处理纯函数测试（不需要 Paddle 模型）。单独执行对应命令：

```bash
cd backend && .venv/bin/python -m pytest tests -q
cd frontend && npm run typecheck
cd frontend && npm run build
```

测试固定样本是 `backend/tests/fixtures/reader-smoke.pdf`。pytest smoke 至少覆盖两件事：bbox 归一化结果，以及 BM25 在合并语料上的稳定召回；API 层的 `c1`–`c6` 编号仍由 `/api/chat` 契约保证。改动 `ingest.py`、`retrieval.py`、`store.py` 或 `schemas.py` 后必须过这条线。

大改之后，再手工走一遍：

- [ ] 用 `./start.sh` 或 `./dev.sh` 启动，上传 `backend/tests/fixtures/reader-smoke.pdf`，提一个能召回引用的问题。
- [ ] 浏览器缩放到 150%，点击回答里的 `[c1]`：左侧滚到正确页，高亮框与原文段落对齐；跨资料引用会自动切换左侧 PDF。
- [ ] 刷新页面：已上传的资料库仍在，API 设置仍在。勾选状态不持久化，刷新后默认回到全选，这是设计行为，不是数据丢失。
- [ ] 若动过 PDF.js 相关代码：开发者工具 Network 里 worker、CMap、字体、WASM 都来自本机 `/pdfjs/`，没有外部 CDN 请求。
- [ ] 若动过聊天/流式代码：确认 `citations` 先到、`done` 最后到；故意让模型报错时，仍应先收到 `error` 再收到 `done`。

PDF 空白或 worker 404 时，先重建本地资源，不要先怀疑坐标代码：

```bash
cd frontend
npm run copy-pdf-assets
npm run build
```

## 4. 数据是缓存，依赖锁是真相

`backend/data/docs/` 是可重建缓存：原始 PDF、`meta.json`、`chunks.json` 都是上传时生成的，不是需要备份的数据库。真正的原始 PDF 请自己另存；清空缓存会连同缓存里的 `source.pdf` 一起删掉。

- 不提交：`backend/data/docs/*`、`backend/.env`。保留 `backend/data/.gitkeep` 和 `backend/data/docs/.gitkeep`。
- 前端依赖以 `frontend/package-lock.json` 为准；重装用 `npm ci`，升级后把 lock 一起提交。
- 后端运行依赖在 `backend/requirements.txt`；完整锁定用 `backend/requirements.lock`；pytest 等开发/测试依赖在 `backend/requirements-dev.txt`。改依赖时一起更新并提交，不要只改其中一份。
- `frontend/public/pdfjs/` 和 `frontend/dist/` 是生成物，可随时重建。

数据迁移策略是「清缓存 + 重新上传」，不手写 JSON 转换脚本。先停掉服务，再执行：

```bash
cd ~/projects/justasimple-reader
find backend/data/docs -mindepth 1 -maxdepth 1 -type d -exec rm -rf {} +
```

这条命令只删除文档子目录，保留 `backend/data/docs/.gitkeep`。重启后重新上传原始 PDF 即可。修改 chunk 字段、bbox 约定或数据布局时，都走这条迁移路径，不要原地改旧 `chunks.json`。

## 5. 克制迭代：先真用，再加功能

- 先用一个真实章节跑完整闭环：上传、勾选、提问、点角标、复制 Markdown 卡片。记下哪里卡住、多久出现一次。
- 只有真实痛点反复出现时才升级。一次只改一个点，改完过第 3 节的回归线。
- 已经有的不要再造：`./start.sh` 和 `./dev.sh` 已经是一键启动；PDF.js 资源本地化、双色资料类型、Snip 框选、Markdown 导出都已可用。
- 刻意不做：自动 OCR/在线文档解析、MinerU、混合检索（BM25 + 向量）、账号与权限、对话历史上下文、数据库、容器化。扫描件的离线 OCR 预处理是独立的可选工具，不是主流程常驻依赖。
- 主流程只处理文本层 PDF；扫描版走可选的 `tools/ocr` 离线预处理（不进入 FastAPI 依赖），公式继续走 Snip。
- 想做新功能时先写一句「它解决哪个已观察到的痛点、怎么验证」。写不出来就不做。

## 不要在没有迁移方案时动的东西

| 对象 | 为什么 |
| --- | --- |
| Chunk 字段名：`id`、`doc_id`、`doc_name`、`page`、`text`、`bboxes` | store、ingest、retrieval、API、前端引用与导出都按这些名字读取。改名要同步所有层，并清缓存重新上传。 |
| 引用键 `c1`–`c6` | 它是提示词、Markdown 解析、角标组件和导出之间的协议；改数量或格式会改变模型行为与导出结果。 |
| SSE 事件顺序 | 前端流式解析依赖 `citations` 在前、`done` 在最后；失败时也必须以 `error` + `done` 收尾。 |
| 资料颜色 `#2563EB`（textbook）/ `#D97706`（reference） | 角标、高亮框和资料库共同表达「双色溯源」。改色要同时检查所有使用处，不能只改一个组件。 |
| 数据 schema：`meta.json` / `chunks.json` 字段、12 位 `doc_id`、`kind` 取值、4 位小数 bbox | 没有数据库迁移机制；改 schema 就要清空 `backend/data/docs` 并重新上传，或接受旧文档不可用。 |
| Snip 字段名与 localStorage 键 | `image_base64`、`page`、`page_text`、`snip_doc_id` 是前后端契约；`justasimple-reader.api-settings` 和 `justasimple-reader.last-document` 改名会丢用户设置。需要改时先读旧键并迁移。 |

## 命令速查

| 目的 | 命令 |
| --- | --- |
| 全部自动检查 | `./check.sh` |
| OCR 预处理纯函数测试 | `backend/.venv/bin/python -m pytest tools/ocr/tests -q` |
| 后端测试 | `cd backend && .venv/bin/python -m pytest tests -q` |
| 后端依赖一致性 | `cd backend && .venv/bin/python -m pip check` |
| 前端类型检查 | `cd frontend && npm run typecheck` |
| 前端生产构建 | `cd frontend && npm run build` |
| 重建 PDF.js 本地资源 | `cd frontend && npm run copy-pdf-assets` |
| 清空文档缓存（保留 `.gitkeep`） | `find backend/data/docs -mindepth 1 -maxdepth 1 -type d -exec rm -rf {} +` |
| 一键启动生产模式 | `./start.sh` |
| 开发模式 | `./dev.sh` |
