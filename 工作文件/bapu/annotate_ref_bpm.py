"""TASK-008 A1：给 L4/L5/L6 的 meta.json 写参考速度 ref_bpm（可复现）。

口径（与 L7 一致）：ref_bpm 是“每分钟拍数”，拍的单位随参考拍号：
  x/4 → 四分音符；6/8、9/8、12/8 → 附点四分音符；3/8 → 八分音符。
来源：
  L4：ASAP 人工拍点（beats.json），取截取范围内的中位拍间隔。
  L5/L6：先验速度取乐谱速度标记（Rose 合集乐谱 PDF 第 1 页）或曲目常见速度/全曲时长折算，
         决定“哪个速度层级”；再用 bapu.ref_tempo 对 Transkun 转写 MIDI 的起音包络自相关，
         在先验 ±25% 内取峰，作为录音实际速度。全程不使用 beat_this，也不使用 midi2score 的节拍结果。
用法（在 工作文件 目录下）：python -m bapu.annotate_ref_bpm
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bapu.ref_tempo import measure  # noqa: E402

SONGS = ROOT / "test-songs"
CACHE_L5 = ROOT / "runs" / "v4-test-20261123"
CACHE_L6 = ROOT / "runs" / "v4-val-20261125"

UNIT = {"4": "quarter", "8c": "dotted_quarter", "8s": "eighth"}

# (曲目前缀, 先验 bpm, 先验依据, 覆盖值或 None)
PRIORS = [
    ("L5-A01", 44, "乐谱 Andante 4/4；全曲约 71 小节、常见演奏约 4′30″（Andante 26 小节 + Allegro 33 小节 + Tempo I 12 小节），按 ♩≈44 折算总长约 4.5 分钟吻合，♩≈88 只有约 2.8 分钟，故取 ♩≈40–45 层级", None),
    ("L5-A02", 110, "主题 2/4 Allegretto，常见演奏 ♩≈100–130", None),
    ("L5-A03", 240, "3/8 Presto，常见演奏每小节约 0.7 s（♪≈240–260）", None),
    ("L5-A04", 65, "乐谱 Andante 4/4，常见演奏 ♩≈55–70", None),
    ("L5-B01", 72, "Lent 3/4，常见演奏 ♩≈70–90；自相关最强峰 29.6 为小节层级（×3≈89），与拍层级一致", None),
    ("L5-B02", 130, "3/8 Poco moto，常见演奏 ♪≈125–145（最强峰 271 为 16 分音符层级）", None),
    ("L5-B03", 66, "4/4，全曲 24 小节＋前 8 小节反复共 32 小节，历史录音约 2′10″–2′30″，折算 ♩≈52–60", None),
    ("L5-B04", 150, "3/4 Tempo giusto，常见演奏 ♩≈130–170", None),
    ("L5-C01", 108, "乐谱 PDF 第 1 页 ♩=108（3/4）", None),
    ("L5-C02", 126, "乐谱 PDF 第 1 页 ♩.=126（12/8）", None),
    ("L5-C03", 100, "乐谱 PDF 第 1 页 ♩=100", None),
    ("L5-C04", 62, "乐谱 PDF 第 1 页 ♩=62（右手八分音符；最强峰 145 为八分音符层级）", None),
    ("L5-C05", 95, "乐谱 PDF 第 1 页 ♩=95", None),
    ("L5-C06", 60, "乐谱 PDF 第 1 页标 ♩=90、拍号 12/8，折算 ♩.=60", None),
    ("L5-C07", 75, "乐谱 PDF 第 1 页 ♩=75；录音为恒定速度，自相关在 100.0 / 50.0 / 200.0 出现尖峰，取与乐谱同一层级（75 的 0.75–1.35 倍内）的 100.0", 100.0),
    ("L6-01", 79, "乐谱无速度标记；第 1 页右手为连续 16 分音符，按中位起音间隔 0.19 s ≈ 16 分音符折算 ♩≈79", None),
    ("L6-02", 96, "乐谱 PDF 第 1 页 ♩=96", None),
    ("L6-03", 70, "乐谱 PDF 第 1 页 ♩=70", None),
    ("L6-04", 105, "乐谱无速度标记；第 1 页左手为连续八分音符伴奏，常见演奏 ♩≈100–110（中位起音间隔 0.14 s 为 16 分音符层级）", None),
    ("L6-05", 70, "乐谱 PDF 第 1 页 ♩=70", None),
    ("L6-06", 87, "乐谱 PDF 第 1 页 ♩=87（4/4，原曲速度）。注意该编配把时值写成原曲的 2 倍：录音里主题 D# B G#… 一个乐谱小节只占约 1.49 s；参考速度按原曲记谱层级（16 分音符旋律、一小节约 3 s）", None),
    ("L6-07", 65, "乐谱 PDF 第 1 页 ♩=65", None),
    ("L6-08", 130, "乐谱 PDF 第 1 页 ♩=130；录音左手低音按 E♭–F–G–G 每小节一换，4.22 s 到 73.36 s 共 30 个小节间隔，平均 2.305 s/小节，折算 ♩≈104.1，取此值（自相关峰 111.7 仅作参考）", 104.1),
]


def unit_of(ts: str) -> str:
    num, den = ts.split("/")
    if den == "4" or den == "2":
        return UNIT["4"]
    return UNIT["8c"] if int(num) in (6, 9, 12) else UNIT["8s"]

# L3：答案是演奏 MIDI（默认速度事件 120、默认 4/4，不可用），先验同 L5 做法，自相关在 answer.mid（合成音频的源）上做
L3_PRIORS = [
    ("L3-01", 66, "BWV 846 前奏曲 4/4，全曲 16 分音符分解和弦；自相关最强峰 242.1 为 16 分音符层级，÷4 得 ♩≈60.5（±25% 窗口内的 81.2 是三音小音型周期，不是拍），与 L4-01 同曲 ASAP 标注 64.1 一致", 60.5),
    ("L3-02", 140, "格里格 Op.38 No.7 圆舞曲 3/4，常见演奏 ♩≈130–160", None),
    ("L3-03", 220, "斯卡拉蒂 K.525 3/8 Allegro，常见演奏 ♪≈200–240", None),
    ("L3-04", 90, "舒伯特 Moment musical No.3 2/4 Allegro moderato，常见演奏 ♩≈90–100（L4-02 同曲 ASAP 标注 92.1）", None),
    ("L3-05", 44, "肖邦 Op.9 No.2 12/8 Andante（♪=132 → ♩.=44）；八分音符峰 145.5÷3=48.5 与所取峰一致", None),
]


def do_l3():
    from bapu.evaluate import META
    for pre, prior, basis, override in L3_PRIORS:
        d = next(SONGS.glob(pre + "_*"))
        r = measure(str(d / "answer.mid"), prior)
        mp = d / "meta.json"
        meta = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {"id": pre}
        ts = META[pre]["ts"]
        bpm = override if override is not None else r["bpm"]
        meta.update({"ref_key_sharps": META[pre]["key_sharps"], "ref_ts": ts,
                     "ref_basis": "调号/拍号同 evaluate.META（来自乐谱）",
                     "ref_bpm": bpm, "ref_bpm_unit": unit_of(ts),
                     "ref_bpm_basis": basis + f"；自相关（answer.mid，bapu.ref_tempo）在先验 {prior} 的 ±25% 内取峰 {r['bpm']}。不使用 beat_this。"})
        mp.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(d.name, ts, bpm)


def do_l4():
    for d in sorted(SONGS.glob("L4-*")):
        b = json.loads((d / "beats.json").read_text(encoding="utf-8"))
        beats = np.array(b["beats"])
        beats = beats[beats <= b.get("clip_seconds", 1e9)]
        ts = b["time_signatures"][0][1]
        bpm = round(60.0 / float(np.median(np.diff(beats))), 1)
        mp = d / "meta.json"
        meta = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {"id": d.name[:5]}
        meta.update({"ref_ts": ts, "ref_bpm": bpm, "ref_bpm_unit": unit_of(ts),
                     "ref_bpm_basis": f"ASAP 人工拍点（{b.get('asap_performance')}），截取前 {b.get('clip_seconds')} s 内中位拍间隔"})
        mp.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(d.name, ts, bpm)


def do_l56():
    for pre, prior, basis, override in PRIORS:
        d = next(SONGS.glob(pre + "_*"))
        cache = CACHE_L5 if pre.startswith("L5") else CACHE_L6
        r = measure(str(cache / d.name / "transcribed.mid"), prior)
        mp = d / "meta.json"
        meta = json.loads(mp.read_text(encoding="utf-8"))
        bpm = override if override is not None else r["bpm"]
        how = (f"；自相关（{cache.name} 的 Transkun 转写，bapu.ref_tempo）在先验 {prior} 的 ±25% 内取峰 {r['bpm']}"
               if r["found"] else f"；自相关在先验 ±25% 内无峰，直接取先验 {prior}")
        meta.update({"ref_bpm": bpm, "ref_bpm_unit": unit_of(meta["ref_ts"]),
                     "ref_bpm_basis": basis + how + "。不使用 beat_this。"})
        mp.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(d.name, meta["ref_ts"], bpm, r["found"])


# TASK-008 A2：手工参考强拍（录音时间，秒，以截取后的 audio.wav 为 0 点）
DOWNBEATS = {
    "L6-06": ([13.40, 16.39, 19.64, 22.64, 26.91, 29.87, 33.05],
              "按乐谱 PDF 第 1 页主题定位：Transkun 转写最高声部中找到主题 B C# | D# B G#–C# | A# F# D#–A# | G# F# B–F# | D#. C# D# | E … | E# …"
              "（录音与乐谱同为 B 大调），取乐谱第 2、4、6、8 小节首音（D#、G#、E、E#）的起音时间。该编配时值为原曲 2 倍，乐谱两小节=原曲一小节；"
              "句首和弦 G#m（vi）落在原曲强拍上，故取偶数小节。两次主题（13.40 s、26.91 s 起）各取 4/3 个点。"
              "只用转写音符与乐谱，不用 beat_this 或 bapu 的节拍结果。"),
    "L6-08": ([4.22, 13.74, 32.20, 41.73, 46.40, 50.92, 55.36, 68.89],
              "按乐谱 PDF 第 1 页左手：每小节第 1 拍是低音八分音符，和弦 E♭–F–G–G 四小节一循环。在 Transkun 转写低音线（≤D3）里按该循环定位，"
              "取循环中 E♭ 或 G 低音的起音时间（4.22 E♭2、13.74 E♭2、32.20 E♭2、41.73 E♭1、46.40 G1、50.92 E♭1、55.36 G1、68.89 E♭1）。"
              "只用转写音符与乐谱，不用 beat_this 或 bapu 的节拍结果。"),
}


def do_downbeats():
    for pre, (times, basis) in DOWNBEATS.items():
        d = next(SONGS.glob(pre + "_*"))
        mp = d / "meta.json"
        meta = json.loads(mp.read_text(encoding="utf-8"))
        meta.update({"ref_downbeats": times, "ref_downbeats_basis": basis,
                     "ref_downbeats_tol": "±max(70 ms, 1/8 拍)，拍长按 ref_bpm"})
        mp.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(d.name, "ref_downbeats", times)


if __name__ == "__main__":
    do_l3()
    do_l4()
    do_l56()
    do_downbeats()
