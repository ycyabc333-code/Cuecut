# Cuecut · Apex 回放剪辑

Cuecut 是一个本地运行的 Apex 英雄回放剪辑工具。给它一份完整的排位录像，它会自动分局，筛出主播个人至少 12 杀的对局，并为每次识别到的击杀导出前 30 秒、后 5 秒的切片。

## 🧩 核心能力

| 功能 | 输出 |
| --- | --- |
| 自动分局与筛选 | 每局起止时间、个人击杀数和达标判定 |
| 逐次击杀切片 | 每次击杀单独导出 MP4，跨局的窗口截在本局边界 |
| 自动字幕 | 原文、纯译文或中英双语，输出同名 `.srt` 和烧录字幕的 MP4 |

## 🛠️ Windows 快速开始

准备 64 位 Python 3.11 或 3.12，在项目目录打开 PowerShell。首次安装需要联网。[Windows 版 Python](https://www.python.org/downloads/windows/)

```powershell
py -3.12 --version
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

如果用 Python 3.11，把 `-3.12` 改成 `-3.11`。也可以用 `uv venv --seed --python 3.12 .venv` 创建环境，再执行安装命令。

### 导出切片

使用包含选角、实战和结算或返回大厅的回放。优先选画面清晰的 720p 英文 16:9 排位录像。把示例中的输入路径换成你的文件，每次指定一个还未创建的输出目录。

```powershell
.\.venv\Scripts\python.exe -X utf8 -m cuecut "D:\Videos\replay.mp4" --output ".\work\replay-clips"
```

### 生成字幕

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[subtitles]"
.\.venv\Scripts\python.exe -X utf8 -m cuecut "D:\Videos\replay.mp4" --output ".\work\captioned-clips" --subtitles
```

Cuecut 用 faster-whisper 在本机转写第一条音轨。首次使用会联网下载 `small` 模型，缓存后可离线运行。默认自动识别语言，也可加 `--subtitle-language zh` 指定中文，或用 `en` 指定英文。[faster-whisper](https://github.com/SYSTRAN/faster-whisper)

### 自动翻译与双语字幕

安装翻译依赖后，指定 `--subtitle-mode bilingual` 输出双语字幕，每条字幕上行是原文，下行是译文。改用 `--subtitle-mode translated` 时只显示译文。英语自动译成中文，中文自动译成英文。

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[subtitles,translation]"
.\.venv\Scripts\python.exe -X utf8 -m cuecut "D:\Videos\replay.mp4" --output ".\work\bilingual-clips" --subtitles --subtitle-mode bilingual
```

翻译由 Argos Translate 在本机完成。首次使用某个翻译方向时会下载对应的模型，装好后可以离线运行。识别出其他语言时会保留原文，并在 `analysis.json` 的 `translation_status` 标记为 `unsupported_language`。个别字幕未得到译文时同样保留原文，状态为 `partial`。[Argos Translate](https://github.com/argosopentech/argos-translate)

### 先分析一段长回放

`--start` 和 `--end` 从输入文件开头计时，所选区间要覆盖完整对局。下面的命令只生成分析清单。正式导出时去掉 `--analyze-only`，再指定一个新的输出目录。

```powershell
.\.venv\Scripts\python.exe -X utf8 -m cuecut "D:\Videos\replay.mp4" --output ".\work\replay-check" --start 06:14:55 --end 06:46:50 --analyze-only
```

## 📂 输出与验证

- `match-02-kill-03.mp4` 是本次分析第 2 局的第 3 次击杀。重叠的击杀窗口各自导出。
- 同名 `.srt` 使用 UTF-8，时间从成片开头计算。无音轨或未识别到语音时，成片仍会导出，`subtitles.status` 会标记为 `no_audio` 或 `no_speech`。
- `analysis.json` 记录原片时间和判定。`keep` 表示达标，`skip` 表示低于门槛，`review` 表示需要人工复核。`missing_kill_numbers` 列出已达标但漏剪的击杀。

旧版英文 HUD 实测中，12 杀局导出了 12 段，随机复验的 14 杀局导出了 10 段。新版 HUD 样片出现过把助攻误读成击杀。字幕流程已通过模拟测试，实录转写和成片效果待验证。[开发方案](开发方案.md)

## 本地逻辑检查

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
