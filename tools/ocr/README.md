# 扫描版 PDF OCR 预处理（可选工具）

这个工具把**纯图片扫描 PDF**转换成带不可见文字层的普通 PDF。转换后直接上传到阅读器即可复用现有的 BM25 检索、引用角标、页码跳转和 bbox 高亮，不需要修改 FastAPI 运行时。

它不是主服务的依赖：Paddle 环境约 910 MB，只在需要 OCR 时单独安装。公式识别不可靠，公式、电路图和复杂图表仍建议用阅读器的 Snip 视觉提问。

## 环境要求

- Python 3.11（PaddlePaddle 3.3.1 没有 macOS arm64 的 Python 3.14 wheel）
- macOS arm64 / Linux；本工具在 macOS arm64 + Python 3.11 上验证
- 首次运行会下载 PP-OCRv4 mobile 模型（约 17 MB）到 `~/.paddleocr`；可用 `PADDLE_OCR_BASE_DIR` 改变缓存位置

```bash
cd ~/projects/justasimple-reader
python3.11 -m venv .venv-ocr
.venv-ocr/bin/pip install -r tools/ocr/requirements.lock
```

`requirements.txt` 只列出直接依赖；**复现安装请用 `requirements.lock`**。锁文件来自实测环境，包含 PaddlePaddle 3.3.1、PaddleOCR 2.10、PyMuPDF 和完整传递依赖。

> PaddlePaddle 2.6.2 在 macOS arm64 上推理会 segfault；本项目已验证 3.3.1 + `enable_mkldnn=False`。PaddleOCR 2.10 的 oneDNN 路径与 Paddle 3.3.1 不兼容，不要打开 `mkldnn`。

## 使用

先只处理一个章节或一个页码范围，例如源书第 19–30 页：

```bash
.venv-ocr/bin/python -m tools.ocr.ocr_scan \
  "/path/to/scanned-book.pdf" \
  -o /tmp/book-p19-30.ocr.pdf \
  --start 19 --end 30 \
  --ocr-json /tmp/book-p19-30.ocr.json
```

- `--start` / `--end` 为源 PDF 的 1-based 页码，闭区间；默认整本。
- `--scale 4.0`：把 PDF 页渲染为约 300 DPI 的图给 OCR；默认值适合这本扫描书。
- `--det-limit 1600`：检测长边；目录密排可降到默认后再看效果。
- `--min-score 0.5`：低于置信度的行不写入文字层。
- `--ocr-json`：可恢复的 OCR 结果缓存；中断后重跑同一命令会复用已完成页。
- 输出 PDF 的页数从 1 开始重新编号；如果只输出第 19–30 页，输出第 1 页对应原书第 19 页。
- 生成的 PDF 是普通 PDF；在阅读器里正常上传即可。

## 质量与成本

在这本 300 DPI 电工学扫描教材上实测（PP-OCRv4 mobile）：

| 页面内容 | 单页耗时 | 识别表现 |
| --- | ---: | --- |
| 目录 | 5.4s | 章节名与页码可用，点线引导符丢失 |
| 正文 + 电路图标签 | 6.3s | 正文与标签很好 |
| 公式 + 正文 | 4.7s | 正文好，公式结构严重丢失 |
| 正文 + 电路图/练习题 | 6.0s | 正文好，图内短标签可用 |

单线程约 5.6 秒/页；500 页约 47 分钟。四线程没有明显收益。默认使用检测长边 1600、关闭 oneDNN、单线程，优先稳定。

- **适合**：正文、目录、图注、电路元件名、普通英文/中文；可支撑 BM25 检索和原文高亮。
- **不适合**：数学公式、上下标、矩阵、复杂表格。OCR 错误可能仍带高置信度，不能把置信度当正确率。
- 超过阅读器 60 MB 上传限制时，用页码范围分章输出，或压缩/拆分原 PDF。

## 文字层原理

1. 用 PyMuPDF 渲染每一页为图像，PaddleOCR 返回行级多边形+文本+置信度。
2. 按页面渲染尺寸把坐标归一化到 PDF 页面坐标。
3. 对每行用内置 CJK 字体以 `render_mode=3` 写入不可见文字；文字层不出现在渲染画面中，但可被 `get_text()` 提取。
4. 复制原始页面内容和图片到新 PDF，原有视觉不变；行文本会尽量避免超出 OCR 框，减少高亮漂移。

## 测试

纯文字层测试不需要 PaddleOCR 模型，使用主后端的 PyMuPDF/pytest：

```bash
cd ~/projects/justasimple-reader
backend/.venv/bin/python -m pytest tools/ocr/tests -q
```

`./check.sh` 也包含这一项。完整 OCR 需要单独安装上面的 `.venv-ocr` 环境。

## 不做的事

- 不把 PaddleOCR/PaddlePaddle 加入 `backend/requirements.txt` 或 FastAPI 进程。
- 不自动把整本书 OCR 后塞进资料库；先按章节/页码试跑，人工看高亮与检索质量。
- 不承诺公式变成 LaTeX；公式页继续使用 Snip。
