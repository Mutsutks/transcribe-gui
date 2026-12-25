# 音转稿 · Transcribe GUI

Windows 桌面端音视频转文字工具，CustomTkinter 界面。默认使用本地 SenseVoiceSmall int8，完全离线；也可以在设置里接入云端 ASR、可选的本地/云端 LLM 精校，并直接粘贴 B站 / YouTube 链接。

![界面](assets/screenshot.png)

## 下载便携版

GitHub Releases 提供 Windows x64 便携包（包含 Python 运行时、ffmpeg 和本地模型）：

**https://github.com/Mutsutks/transcribe-gui/releases/latest**

下载后解压，双击 `start.cmd` 即可使用，不需要另外安装 Python、ffmpeg 或模型。

## 功能

- **本地 / 云端 ASR**：默认本地 SenseVoice int8（CPU 可跑，离线）；可选择 OpenAI 兼容的云端转录 API。
- **B站 / YouTube 链接**：在左侧粘贴链接或 BV 号即可加入队列，使用 `yt-dlp` 下载音频。
- **LLM 精校（可选）**：用 OpenAI 兼容的 LLM 修正同音字、错别字和标点；默认指向本地 Ollama，也可指向云端接口。
- 拖拽 / 批量文件 / 文件夹导入、队列进度、取消、重试。
- 输出 Markdown、TXT、SRT、JSONL、meta，自动更新输出目录索引。
- 结果预览、复制、历史稿件、打开输出目录。

## 从源码运行 / 安装

如果你下载的是 Release 便携包，可以跳过本节。

### 要求

- Windows 10/11 x64
- Python 3.10+（推荐 3.12）
- ffmpeg（在 PATH 中，或在“设置”里填写 `ffmpeg.exe` 路径）
- 首次下载模型约 229 MB

### 步骤

```powershell
python -m pip install -r requirements.txt
python scripts/download_model.py
python app.py
```

`scripts/download_model.py` 会下载 `models/model.int8.onnx` 和 `models/tokens.txt`，优先 HuggingFace，失败时尝试 `hf-mirror.com`；已存在的文件会跳过。

也可以双击 `start.cmd` 启动（需要 `pythonw` 在 PATH，或使用环境变量 `TRANSCRIBE_GUI_PYTHON` 指定 Python）。如果安装了 DSH，本地目录也会使用 DSH 的 Python 运行时。

> 仓库不提交模型、第三方依赖和你的 `config.json`，所以克隆体积很小；模型由下载脚本获取，第三方依赖由 pip 安装。

## 使用

1. 添加本地音视频：拖拽到窗口、点击“选择文件”或“选择文件夹”。
2. 添加链接：在左侧输入框粘贴 B站 / YouTube 链接或 BV 号，点击“添加”。
3. 选择引擎：右上角“本地模型”或“云端 API”。
4. 需要精校时打开“LLM 精校（可选）”，先在设置里配置好 LLM。
5. 点击“开始转写”。失败/取消的任务再次点击“开始转写”会重试。

## 链接下载（yt-dlp）

- B站：通常不需要登录，直接粘贴 BV 号或视频链接即可。
- YouTube：部分网络环境会提示“Sign in to confirm you’re not a bot”。请在“设置 → 链接下载”里填写：
  - `cookies.txt` 文件路径，或
  - 浏览器名称（如 `chrome`、`edge`、`firefox`），让 yt-dlp 从浏览器读取 Cookies。
- 下载链接只在处理链接任务时联网；本地文件模式不会联网。

## 云端 ASR（可选）

设置 → 云端 API：

- **Base URL**：如 `https://api.openai.com/v1`
- **API Key**
- **模型**：如 `whisper-1`
- 超时时间

程序会向 `{Base URL}/audio/transcriptions` 上传 mp3，先请求 `verbose_json`，不支持时回退到 `json`。切换云端模式前程序会在提示中说明音频会上传；不配置也能完整离线使用本地模型。

## LLM 精校（可选）

主界面打开“LLM 精校（可选）”，在设置中填写 OpenAI 兼容的 `chat/completions` 接口。

默认适合本地 Ollama：

```powershell
ollama pull qwen2.5:3b
ollama serve
```

- Base URL：`http://127.0.0.1:11434/v1`
- 模型：`qwen2.5:3b`
- API Key：本地可留空

也可以填 LM Studio、llama.cpp server 或云端的 OpenAI 兼容接口。设置里有“测试连接”按钮。

精校只做同音字、错别字、标点和明显专有名词修正：程序会做相似度检查，失败时保留原始稿并在任务行显示提示；启用精校时还会额外保存 `transcript_raw.jsonl` 原始转写。

## 输出

默认输出到 `./transcripts/<ID>/`（在设置里可以修改）：

```text
<ID>_语音稿.md
<ID>_语音稿.txt
<ID>_字幕.srt
transcript.jsonl
transcript_raw.jsonl   # 仅启用 LLM 精校时
meta.json
```

同时更新 `transcripts/INDEX.md` 和 `transcripts/index.json`。

- 本地转写默认 ID 为文件名（去掉扩展名）。
- 链接任务默认使用 BV 号 / YouTube 视频 ID 作为 ID。
- 同一本地文件再次转写会覆盖它之前由本应用生成的稿件；如果 ID 已被其他来源占用，会自动加 `_2`、`_3` 后缀。

## 配置与隐私

- 设置保存在程序目录的 `config.json`（首次保存设置后生成）；运行日志在 `app.log`。
- 云端 API Key 当前以明文保存在 `config.json`，请不要把这个文件分享给别人。
- 本地模型、本地 LLM、URL 下载和云端 API 是独立开关：只有选择云端 ASR 或链接下载时才需要网络。

## 目录结构

```text
transcribe-gui/
  app.py                  # CustomTkinter 界面、队列、设置、历史
  core.py                 # 本地/云端 ASR、URL 下载、LLM 精校、输出与索引
  config.py               # 配置读写
  requirements.txt
  start.cmd
  scripts/download_model.py
  assets/                 # 图标与截图
```

## 常见问题

- **找不到 ffmpeg**：把 ffmpeg 加入 PATH，或在设置里填写 `ffmpeg.exe` 路径。
- **YouTube 需要登录**：在设置里配置 Cookies 文件或浏览器名称。
- **LLM 精校失败**：检查 Ollama / LM Studio 是否启动、Base URL 和模型名是否正确；失败时任务仍会完成并保留原始稿。
- **模型下载慢**：安装脚本会自动尝试 `hf-mirror.com`，也可以手动把 `model.int8.onnx`、`tokens.txt` 放进 `models/`。

## 许可

本仓库代码使用 MIT License，见 [LICENSE](LICENSE)。

本地语音识别使用 [SenseVoice](https://github.com/FunAudioLLM/SenseVoice) 的 sherpa-onnx 导出模型，推理库使用 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)；界面使用 [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter)；链接下载使用 [yt-dlp](https://github.com/yt-dlp/yt-dlp)；音视频处理使用 ffmpeg。这些第三方组件遵循各自许可证；本仓库不包含模型文件。

便携包中附带的第三方组件和许可证位置汇总见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## English

A Windows desktop app for audio/video transcription. It defaults to an offline SenseVoiceSmall int8 model, supports an optional OpenAI-compatible cloud ASR endpoint, optional LLM proofreading (local Ollama or any OpenAI-compatible chat endpoint), and Bilibili/YouTube URL downloads via yt-dlp. UI: CustomTkinter. Local mode requires no network; only URL download or cloud modes do.
