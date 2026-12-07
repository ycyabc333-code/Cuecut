# Cuecut

Cuecut 从本地 Apex 大逃杀回放识别对局与个人击杀，并为个人击杀达到 12 的对局导出击杀前 30 秒、后 5 秒的片段。

## 运行第一阶段

准备 Python 3.11 或更新版本。在项目目录创建虚拟环境并安装依赖。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -X utf8 -m cuecut "D:\Videos\replay.mp4" --output "D:\Cuecut\work\result"
```

输入回放应包含选角、实际游戏画面和结算或返回大厅。当前识别布局针对首轮验证素材使用的英文 16:9 排位 HUD。长录像可用 `--start` 和 `--end` 限定分析范围，例如 `--start 06:14:55 --end 06:46:50`。输入已经是截取片段时，时间从该输入文件起点计算。

输出目录应为新目录，其中的 `analysis.json` 记录每局边界、个人击杀证据、门槛判定、每个确认击杀的源时间和裁切区间。只想检查分析时，加上 `--analyze-only`。标记为 `review` 的局需要核查，`missing_kill_numbers` 标出达标局中未找到可靠时间点的击杀。跨局的切片会在本局边界缩短，重叠窗口各自导出。

## 本地逻辑检查

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

首轮素材与对照战绩见 [开发方案](开发方案.md)。
