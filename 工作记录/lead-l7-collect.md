# lead — L7 素材采集笔记（2026-11-28）

## 做了什么

为 `任务\TASK-008-速度层级与强拍相位.md` §2.C 第 5 条准备 **L7 非 4/4 验证集**：去网上找 3/4 与 6/8（含 12/8）的新曲，下载原声、截 75 秒、写成 `工作文件\test-songs\L7-01…L7-04`，并把清单登记进 TASK-008。

## 结果（4 首，全部真人钢琴录音、不在 MAESTRO）

| 编号 | 曲目 | 拍号 | 调号 | 演奏 | 许可 |
|---|---|---|---|---|---|
| L7-01 | 肖邦 圆舞曲 Op.64 No.1《小狗》 | 3/4 | D♭ 大调 | Olga Gurevich（Musopen 2014） | PD |
| L7-02 | 肖邦 圆舞曲 Op.64 No.3 | 3/4 | A♭ 大调 | Diana Hughes（Musopen） | CC0 |
| L7-03 | 肖邦 船歌 Op.60 | 12/8 | F♯ 大调 | Martha Argerich（1962，DG） | PD |
| L7-04 | 门德尔松 无词歌 Op.30 No.6 威尼斯船歌 | 6/8 | f♯ 小调 | Membeth（2011 自录） | CC0 |

- 拍号/调号均来自乐谱或 Commons 文件说明；`ref_bpm` 用录音起音自相关/时长折算，**没有用 beat_this**（避免拿被测算法当答案）。
- 3/4 的 `ref_bpm` 按四分音符记，6/8、12/8 按附点四分音符记（跟 TASK-006 Sparkle 的口径一致）。

## 过程中的坑

- 当前机器（Rose 的 Windows）连 `upload.wikimedia.org` 很不稳定：连续 429 和连接重置，前两首重试几次才下来，另外两首靠后台重试。
- 想加的肖邦玛祖卡 Op.7 No.1（Gimpel 1948，PD）一直下不来；勃拉姆斯圆舞曲 Op.39 No.15 的文件页没写清是原声还是软音源，先放弃。两条都记在 `工作文件\test-songs\L7-来源.md` 的「没采用的候选」里，网络好了可以补成 L7-05/06。
- 本次会话开始时 DSH 沙箱的 Windows 文件权限坏了（`SetNamedSecurityInfoW` 拒绝访问），所有 shell 命令都跑不了；用 `diagnose-windows-sandbox-acl` 修好（只补了当前用户的完全控制项，备份在 `工作记录\acl-recovery-20261126\`）。

## 交给实现 TASK-008 的 agent

- L7 已可直接用：`python -m bapu.run_all --songs L7 --beats auto --out runs\<名字>`。
- **不要拿 L7 调参数**：调参用 L5，L7 只在最后跑一次验证。
- 若要补到 5–6 首，按 TASK-008 完成标准里的 ≥4/6 判定。
