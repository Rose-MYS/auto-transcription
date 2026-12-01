# TASK-008 Antigravity 交接单

- 发布：Claude（claude-host），2026-12-01
- 执行：宿主机 Antigravity（`agy`）
- 验收：Claude
- 主任务说明：`任务\TASK-008-速度层级与强拍相位.md`（先完整读一遍，本文件只补充执行细节）
- 本单取代 `任务\TASK-008-Codex交接.md`（Codex 那次没跑起来，没有任何产出，不用接它的进度）

## 0 必读背景

按顺序读：`交接文档.md` → `README.md` → `任务\TASK-008-速度层级与强拍相位.md` → `任务\TASK-007-验收记录.md` → `工作记录\antigravity-meter-v4.md`、`工作记录\antigravity-validate-v4.md` → `工作记录\lead-l7-collect.md`。核心代码 `工作文件\bapu\midi2score.py`、`beats.py`、`evaluate.py`，入口 `run_all.py`。

## 1 硬性规则

1. 只在 `D:\Claude\share\projects\20261120-全自动扒谱\` 内读写（主任务里写的 `Z:\...` 是 VM 上的同一个目录）。临时文件也放这个目录里。
2. git：从 **`claude/l7-collect`** 切出 **`antigravity/tempo-phase-v5`**（这个分支已含 L7 素材和最新交接文档）。所有提交都在新分支上，**只 commit，不要 push**。提交身份：`git -c user.name=host-antigravity -c user.email=host-antigravity@local commit ...`。commit 信息用中文，前缀 `TASK-008:`。
3. **不要覆盖旧文件**：新 runs 目录、新成品目录、新笔记文件。旧的 `runs\*`、`最终成品\*` 一律不改。
4. 工作区里已有别人留下的未跟踪文件（`工作文件\runs\review-v4-val*`、`工作记录\acl-recovery-20261126\`）。不要提交、不要删除、不要修改；`git add` 只加你自己的路径，不要 `git add -A` / `git add .`。
5. Python 用 `C:\Users\Rose_MYS\venvs\bapu\Scripts\python.exe`（不要新建环境，不要升级已有包）。
6. 同一时间只跑一个重模型（Transkun、beat_this）。调谱面一律用 `--midi-cache`：L1–L5 用 `runs\v4-test-20261123`，L6 用 `runs\v4-val-20261125`，不要重新转写这些曲子。
7. 调参不得硬编码曲名、曲目 id 或等级。
8. 不要声称完成了没有实际跑过的步骤。

## 2 执行顺序

### 阶段 1：主任务 A、B 两部分（只用 L1–L6 调参）

- **A1 速度合理性**：给 L4/L5/L6 每首 `meta.json` 加 `ref_bpm` 和 `ref_bpm_basis`（依据：乐谱标记 / ASAP 标注 / 听感 + 起音间隔），新增指标 `tempo_octave_ok`（估计速度 / 参考速度 在 0.75–1.35 之间为真）。L1–L3 若无可靠参考，就从生成源（MIDI/合成参数）取，取不到要在报告里说明并给出 `null` 的理由。
- **A2 强拍相位**：新增代理指标 `downbeat_bass_ratio`；为 L6-06、L6-08 各标 4–8 个强拍时间点写进 `ref_downbeats`，并算命中率。容差：±70 ms 或 ±1/8 拍取较大者，写进报告。标注方法要可复核：写明听的是哪一段、用了什么辅助（如 beat_this 原始拍点 + 低音起音），**不能直接把本算法的输出当答案**。
- **B3 半速修正**、**B4 退回音符判断时的强拍相位 + 中途重新对齐**：按主任务第 2 节实现。
- **回归**：完整跑 L1–L6，输出到 `工作文件\runs\v5-<当天日期>\`（已存在就加 `-b`、`-c`），生成 `report.md` + `results.json`；与 `runs\v4-test-20261123`、`runs\v4-val-20261125` 的 results.json 逐项对比，列出所有变化的曲目和指标并逐条解释。
- 阶段 1 结束时**先 commit**（代码冻结点），记下这个 commit hash。

### 阶段 2：L7 最终验证（不得调参）

- 用阶段 1 冻结的代码，`--songs L7 --beats auto` 单独跑一次，输出到同一个 v5 runs 目录下的 L7 子结果（或 `runs\v5-<日期>-L7\`，二选一，报告里写清楚）。
- **跑完 L7 后不得再改算法参数**。如果 L7 暴露了问题，只记录在笔记"遗留问题"里，不要回头调。
- 若 L7 结果让你认为必须改代码，停下来，在最终回复里说明，由 Claude 决定。

## 3 完成标准（同主任务第 3 节）

- L6-03 大鱼 `tempo_octave_ok` 为真；L6-06、L6-08 手工强拍命中率 ≥ 80%。
- L5 严格拍号 ≥ 14/15、调号 ≥ 13/15；L6 严格拍号 8/8、调号 8/8；L1–L4 其他指标与 v4 一致（有变化必须逐条解释）。
- L7（4 首）严格拍号 ≥ 3/4，报告里单独一节。
- 所有曲子都有 `tempo_octave_ok`、`downbeat_bass_ratio` 值。
- 运行无报错。

## 4 交付物

1. 分支 `antigravity/tempo-phase-v5` 上的提交（代码 + meta.json 标注 + runs 结果）。
2. `工作文件\runs\v5-<日期>\report.md`、`results.json`（含 L7 部分）。
3. `最终成品\v5-<日期>\测评报告.md`：v4 vs v5 对比表、L7 单独一节；大鱼 / Lemon / 你离开的事实 前后对比 PNG（渲染方法照前几版成品）。
4. 笔记 `工作记录\antigravity-tempo-phase-v5.md`：改了什么、为什么、试过但放弃的方案、遗留问题。
5. 在 `任务\TASK-008-速度层级与强拍相位.md` 末尾"领取记录 / 完成记录"里填写（只追加，不改原文）。开工时先填领取记录。

## 5 结束时

最后一条回复给出：分支名、阶段 1 冻结 commit、最后一个 commit hash、runs 目录、各完成标准逐项是否达成（附数字）、任何没做完或有疑问的地方。
