# TASK-008 Codex 交接单

- 发布：Claude，2026-11-28
- 执行：Codex（`gpt-6.2-sol`，在宿主机上用 `codex exec` 运行）
- 验收：Claude
- 主任务说明：`任务\TASK-008-速度层级与强拍相位.md`（先完整读一遍，本文件只补充执行细节和分阶段安排）

## 0 必读背景

按顺序读：`交接文档.md` → `README.md` → `任务\TASK-008-速度层级与强拍相位.md` → `任务\TASK-007-验收记录.md` → `工作记录\antigravity-*.md`（最新的 meter-v4 / validate-v4 两份即可）。核心代码 `工作文件\bapu\midi2score.py`、`beats.py`、`evaluate.py`，入口 `run_all.py`。

## 1 硬性规则

1. 只在 `Z:\claude-share\projects\20261120-全自动扒谱\` 内读写。不要在别处留工作文件。
2. git：从 `claude/review-task-007` 切出 **`codex/tempo-phase-v5`**，所有提交都在这个分支上。**只 commit，不要 push**（验收后由 Claude 推送）。commit 信息用中文，前缀 `TASK-008:`。
3. **不要覆盖旧文件**：新 runs 目录、新成品目录、新笔记文件。旧的 `runs\*`、`最终成品\*` 一律不改。
4. 工作区里已有几项别人留下的未跟踪文件（`工作文件\.dsh-write-test.txt`、`工作文件\runs\review-v4-val*`、`工作记录\acl-recovery-20261126\`）。不要提交、不要删除、不要修改它们；`git add` 时只加你自己的路径。
5. Python 用 `C:\Users\ClaudeVM2\venvs\bapu\Scripts\python.exe`（不要新建环境，不要 pip 升级已有包）。
6. 机器只有 2 核 / 4GB、纯 CPU：**同一时间只跑一个重模型**（Transkun、beat_this）。调谱面一律用 `--midi-cache`：L1–L5 用 `runs\v4-test-20261123`，L6 用 `runs\v4-val-20261125`，不要重新转写这些曲子。
7. 调参不得硬编码曲名、曲目 id 或等级。

## 2 分阶段执行

### 阶段 1（现在做）：TASK-008 的 A、B 两部分

- A1 速度合理性：给 L4/L5/L6 每首 `meta.json` 加 `ref_bpm`（写明依据字段 `ref_bpm_basis`），新增指标 `tempo_octave_ok`（估计速度 / 参考速度 在 0.75–1.35 之间为真）。修改 meta.json 属于给测试集补标注，可以直接改（git 有历史）。
- A2 强拍相位：新增代理指标 `downbeat_bass_ratio`；为 L6-06、L6-08 各标 4–8 个强拍时间点写进 `ref_downbeats`，并算命中率（容差写进报告，建议 ±70 ms 或 ±1/8 拍取较大者）。标注方法要可复核：说明是听哪段、用了什么辅助（如 beat_this 原始拍点 + 低音起音）。
- B3 半速修正、B4 退回音符判断时的强拍相位 + 中途重新对齐：按主任务第 2 节实现。
- 回归：完整跑一次 L1–L6，输出到 `工作文件\runs\v5-20261128\`（如当天已存在则加后缀 `-b`、`-c`），生成 `report.md` + `results.json`；与 `runs\v4-test-20261123`、`runs\v4-val-20261125` 的 results.json 逐项对比，列出所有变化的曲目和指标。

阶段 1 完成标准（与主任务第 3 节一致）：
- L6-03 大鱼 `tempo_octave_ok` 为真；L6-06、L6-08 手工强拍命中率 ≥ 80%。
- L5 严格拍号 ≥ 14/15、调号 ≥ 13/15；L6 严格拍号 8/8、调号 8/8；L1–L4 其他指标与 v3.1/v4 一致（有变化必须逐条解释）。
- 所有曲子都有 `tempo_octave_ok`、`downbeat_bass_ratio` 值。
- 运行无报错。

### 阶段 2（等 Claude 通知再做）：L7 新曲验证

Rose 说已经加了新曲，Claude 正在确认存放位置。确认后会在本文件末尾"补充说明"里写明来源，届时把它们整理成 L7（格式照 L6：`工作文件\test-songs\L7-xx_<名字>\audio.*` + `meta.json`，记来源、参考拍号/调号/速度及依据），只做最终验证，**不得用 L7 调参**。阶段 1 期间不要自己去网上下载 L7。

## 3 交付物（阶段 1）

1. 分支 `codex/tempo-phase-v5` 上的提交（代码 + meta.json 标注 + runs 结果）。
2. `工作文件\runs\v5-20261128\report.md`、`results.json`。
3. `最终成品\v5-20261128\测评报告.md`：v4 vs v5 对比表；大鱼 / Lemon / 你离开的事实 前后对比 PNG（渲染方法照前几版成品）。
4. 笔记 `工作记录\codex-tempo-phase-v5.md`：改了什么、为什么、试过但放弃的方案、遗留问题。
5. 在 `任务\TASK-008-速度层级与强拍相位.md` 末尾"领取记录 / 完成记录"里填写（这是唯一允许修改的旧任务文件，只追加，不改原文）。

## 4 结束时

最后一条回复请给出：分支名、最后一个 commit hash、runs 目录、阶段 1 各完成标准逐项是否达成（附数字），以及任何没做完或有疑问的地方。不要声称完成没有跑过的步骤。

## 补充说明

（Claude 追加）

- 2026-11-28 运行位置：Codex 的 Windows 沙箱不支持网络盘（Z: 上拒绝启动任何进程），所以 Codex 在本地镜像 `C:\Users\ClaudeVM2\bapu-codex`（从 Z: 仓库 clone，分支同上）里工作。第 1 节第 1 条在执行时改读作"只在该镜像内读写"。Claude 每个阶段结束后把 `codex/tempo-phase-v5` 分支 fetch 回 Z: 仓库，最终文件都落在 Z:。如果沙箱不允许写 `.git`，就不 commit，把改动留在工作区并在最终报告里说明，由 Claude 提交。
- 2026-11-28 L7 素材已由 lead 建好并推送（分支 `claude/l7-collect`，commit `a1e2062`）：
  `工作文件\test-songs\L7-01…L7-04`，4 首真人钢琴录音、都不在 MAESTRO：

  | 编号 | 曲目 | 拍号 | 调号 | 演奏 | 全曲时长 | 许可 |
  |---|---|---|---|---|---|---|
  | L7-01 | 肖邦 圆舞曲 Op.64 No.1《小狗》 | 3/4 | D♭ 大调（5♭） | Olga Gurevich（Musopen 2014） | 1:47 | PD |
  | L7-02 | 肖邦 圆舞曲 Op.64 No.3 | 3/4 | A♭ 大调（4♭） | Diana Hughes（Musopen） | 3:04 | CC0 |
  | L7-03 | 肖邦 船歌 Op.60 | 12/8 | F♯ 大调（6♯） | Martha Argerich（1962，DG） | 8:06 | PD |
  | L7-04 | 门德尔松 无词歌 Op.30 No.6 威尼斯船歌 | 6/8 | f♯ 小调（3♯） | Membeth（2011 自录） | 3:06 | CC0 |

  格式照 L6：`audio.wav`（22 050 Hz 单声道 float32、截开头 75 秒）+ `meta.json`（含来源/许可/`ref_ts`/`ref_key_sharps`/`ref_bpm`/`ref_bpm_unit`/`ref_basis`）。来源与逐首说明见 `工作文件\test-songs\L7-来源.md`，采集笔记 `工作记录\lead-l7-collect.md`，复现脚本 `工作文件\bapu\build_l7_set.py`。

  阶段 2 开始时先 `git fetch`（或从 Z: 仓库取 `claude/l7-collect`）把 `工作文件\test-songs\L7-*` 带进镜像；**L7 只做最终验证，不得用于调参**。若要补到 5–6 首，候选见 `L7-来源.md`「这次没采用的候选」。
