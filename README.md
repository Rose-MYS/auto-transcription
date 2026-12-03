# 全自动扒谱

输入一段钢琴或单旋律的录音，自动输出**五线谱（MusicXML）**、**MIDI** 和**简谱**。输出用的是通用格式，可以直接导入 MuseScore、Sibelius、Finale 等打谱软件继续编辑。

- 只在 CPU 上运行，不需要 NVIDIA 显卡。
- 非商用项目，用到的部分模型和数据是非商用许可。

## 现在能做到什么（v4，2026-11-25）

| 测试集 | 内容 | 结果 |
|---|---|---|
| L1–L2 | 合成音频：单旋律、双手钢琴、四声部众赞歌 | 调号、拍号、小节线全对 |
| L3–L4 | MAESTRO 真人钢琴录音 + ASAP 人工节拍标注 | 音符准确率 ≈0.99；小节线准确率 0.997；调号、拍号全对 |
| L5 | 训练集外的 15 首真人录音（Disklavier、公版老录音、B 站翻弹） | 音符准确率 ≈0.99（有 MIDI 的 4 首）；严格拍号 14/15，调号 13/15 |
| L6 | 没参与调参的 8 首 B 站翻弹 | 严格拍号 8/8，调号 8/8 |
| L7 | 4 首非 4/4 新曲：肖邦圆舞曲 2 首（3/4）、船歌 Op.60（12/8）、门德尔松威尼斯船歌（6/8） | 待 v5 验证（只做最终验证，不参与调参） |

**已知不足**（下一步见 `任务\TASK-008-速度层级与强拍相位.md`）：
- 个别慢曲会被识别成一半速度（如《大鱼》）。
- 强拍不清楚的曲子，部分段落小节线会偏一拍。
- 同一只手里有多个声部时，长音会被截短。
- 高音区的伴奏有时全部分给右手。
- 长笛等单旋律乐器还不够准（约 0.6）。

最新成品在 `最终成品\` 下按版本存放，每首曲子都有 .musicxml / .mid / _简谱.txt / 预览图。

## 流程

```
音频 ──► 音符转写 ──► 节拍/强拍 ──► 量化与出谱 ──► MusicXML / MIDI / 简谱 / SVG
         Transkun     beat_this      调号、拍号、左右手、
         (钢琴)       (真人录音)      时值整理、弱起小节
         pYIN         或音符节拍
         (单旋律)     (机械速度)
```

1. **音符转写**：钢琴用 Transkun v2；单旋律（小提琴、长笛、人声）用 pYIN。自动判断用哪一个。
2. **节拍**：真人录音用 beat_this（CPJKU）跟踪拍点和强拍；电脑合成的机械速度直接从音符推节拍。程序会根据起音规整度和力度变化自动选择。
3. **出谱**（`midi2score.py`）：
   - 识别拍号，包括 6/8、12/8、3/8 等复拍子；
   - 识别调号（Temperley-Kostka-Payne 调性模板，并区分同主音大小调）；
   - 分左右手；
   - 读取延音踏板整理时值，减少碎休止符和乱连音；
   - 生成弱起小节。
4. **输出**：MusicXML（大谱表）、MIDI、简谱文本、verovio 渲染的 SVG 预览。

## 目录结构

| 位置 | 内容 |
|---|---|
| `工作文件\bapu\` | 流水线代码（入口 `run_all.py`，核心 `midi2score.py`，说明见该目录的 README） |
| `工作文件\test-songs\` | 测试曲 L1–L7：音频、标准答案（answer.mid / musicxml / beats.json）、meta.json |
| `工作文件\test-songs\L5-rose\` | Rose 提供的 15 首 B 站钢琴翻弹和乐谱 PDF |
| `工作文件\runs\<名>\` | 每次运行的输出（report.md、results.json、每首曲子的谱子） |
| `最终成品\<版本>\` | 各版本成品和测评报告（v1 → v4、v4-test、v4-val） |
| `任务\` | 交给各 agent 的任务说明（TASK-xxx.md）和 Claude 的验收记录 |
| `工作记录\` | plan.md 和各 agent 的工作笔记 |

## 安装

机器要求：Windows，Python 3.13。不需要 GPU，也不需要 ffmpeg（m4a 用 PyAV 解码）。

```powershell
# 在 C 盘建 venv（网络盘上导入太慢）
powershell -ExecutionPolicy Bypass -File 工作文件\bapu\setup_env.ps1
```

默认 venv 位置是 `C:\Users\ClaudeVM2\venvs\bapu`。beat_this 的模型（final0，约 77MB）在第一次运行时自动下载。

## 使用

在 `工作文件` 目录下运行：

```powershell
$py = "C:\Users\ClaudeVM2\venvs\bapu\Scripts\python.exe"

# 跑全部测试曲，自动选择节拍来源
& $py -m bapu.run_all --out runs\<新名字> --beats auto

# 只跑某一级，例如 L5
& $py -m bapu.run_all --songs L5 --out runs\<新名字> --beats auto

# 只调出谱步骤：复用之前的转写结果（快很多）
& $py -m bapu.run_all --out runs\<新名字> --midi-cache runs\v4-test-20261123 --beats auto
```

常用参数：
- `--mode auto|piano|melody`：转写路线，默认自动判断。
- `--beats none|final0|auto`：节拍来源。`none` 只用音符推节拍，`final0` 只用 beat_this，`auto` 自动选择（推荐）。
- `--midi-cache <runs目录>`：复用该目录里的转写和节拍结果，只重跑出谱。

每次运行都写进新的 `runs\` 目录，不会覆盖旧结果。

## 测评指标

- **音符**：mir_eval 音符 F1（起音容差 50ms）。
- **节拍/小节线**：与 ASAP 人工标注比较的 F-measure。
- **拍号**：宽松（`meter_ok`，例如 2/4≈4/4）和严格（`meter_exact`，必须完全一致）两种。
- **调号**：升降号数一致即算对，等音调也算对。
- **可读性**：每小节休止符数、连音占比、16 分及更短音符占比。
- **谱面**：与标准谱比较音符、时值、左右手。

## 协作方式

本仓库由多个 AI agent 共同开发：
- Claude 负责拆任务、写任务说明（`任务\TASK-xxx.md`）和验收；Antigravity 等其他 agent 负责实现。
- 每个 agent 只提交到自己的分支（`<agent名>/<主题>`），每个阶段都提交一次。
- 所有文件都放在本目录内；每次修改都生成新文件，不覆盖旧输出。
- 所有音频和谱子都提交进 git。

主要分支按时间顺序：`claude/cowork-piano-pipeline`（v1）→ `antigravity/beats-v2` → `antigravity/readability-v3` → `antigravity/key-fix-v3.1` → `antigravity/heldout-test` → `antigravity/meter-v4` → `antigravity/validate-v4`。每次验收后对应一个 `claude/review-task-xxx` 分支，最新的是 `claude/review-task-007`。

## 用到的开源项目和数据

- [Transkun](https://github.com/Yujia-Yan/Transkun)：钢琴转写
- [beat_this](https://github.com/CPJKU/beat_this)：节拍与强拍跟踪
- [librosa](https://librosa.org/)（pYIN）、[music21](https://web.mit.edu/music21/)、[mir_eval](https://github.com/craffel/mir_eval)、[verovio](https://www.verovio.org/)、[PyAV](https://github.com/PyAV-Org/PyAV)
- 数据：[MAESTRO](https://magenta.tensorflow.org/datasets/maestro)、[ASAP](https://github.com/fosfrancesco/asap-dataset)、[Saarland Music Data](https://zenodo.org/records/10847280)、Internet Archive 公版录音、B 站翻弹（仅个人学习测试）

各数据的来源和许可写在每首测试曲的 `meta.json` 里。
