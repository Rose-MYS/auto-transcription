"""测评：
  A. 音符级（转写准不准）：mir_eval，起点容差 50ms，F1（只看起点+音高）和 F1（含时值，offset_ratio=0.2）。
  B. 谱面级（谱子对不对，仅 L1/L2 有 answer.musicxml）：
     - 调号、拍号是否一致
     - 谱面音符 F1：按（第几拍、音高）匹配。允许整体平移（弱起处理不同）和拍速 2 倍/0.5 倍（记为“拍子层级错”）
     - 强拍对齐：最佳平移是否是整小节（= 小节线位置对不对）
     - 时值准确率、左右手准确率（在匹配上的音符里）
  C. L3 只有 MIDI 答案：调号/拍号对照 META 里的已知信息。
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import numpy as np
import mir_eval
import pretty_midi
from music21 import converter, key as m21key, meter, note

# L3 / L4 曲目的已知调号/拍号（来自乐谱）
META = {
    "L3-01": {"key_sharps": 0, "ts": "4/4"},     # BWV 846 C 大调
    "L3-02": {"key_sharps": 1, "ts": "3/4"},     # 格里格圆舞曲 e 小调
    "L3-03": {"key_sharps": -1, "ts": "3/8"},    # 斯卡拉蒂 K.525 F 大调
    "L3-04": {"key_sharps": -4, "ts": "2/4"},    # 舒伯特 f 小调
    "L3-05": {"key_sharps": -3, "ts": "12/8"},   # 肖邦 降 E 大调
    "L4-01": {"key_sharps": 0, "ts": "4/4"},     # BWV 846 C 大调
    "L4-02": {"key_sharps": -4, "ts": "2/4"},    # 舒伯特 f 小调
    "L4-03": {"key_sharps": -3, "ts": "3/4"},    # 舒伯特 Op.90-2 降 E 大调
    "L4-04": {"key_sharps": -1, "ts": "3/4"},    # 莫扎特 K332-1 F 大调
    "L4-05": {"key_sharps": -5, "ts": "6/8"},    # 肖邦 Op.57 降 D 大调（升 C 大调 +7 为等音调）
}


def _key_sharps_ok(est: int, ref: int) -> bool:
    return est == ref or {est, ref} in ({-5, 7}, {5, -7}, {-6, 6})


def _notes(path):
    pm = pretty_midi.PrettyMIDI(path)
    rows = [(n.start, max(n.end, n.start + 0.01), n.pitch)
            for i in pm.instruments if not i.is_drum for n in i.notes]
    a = np.array(sorted(rows), dtype=float).reshape(-1, 3)
    return a[:, :2], mir_eval.util.midi_to_hz(a[:, 2])


def note_metrics(ref_mid: str, est_mid: str) -> dict:
    ri, rp = _notes(ref_mid)
    ei, ep = _notes(est_mid)
    if len(ep) == 0:
        return {"P": 0.0, "R": 0.0, "F1": 0.0, "F1_with_offset": 0.0, "n_ref": len(rp), "n_est": 0}
    p, r, f, _ = mir_eval.transcription.precision_recall_f1_overlap(ri, rp, ei, ep, offset_ratio=None)
    p2, r2, f2, _ = mir_eval.transcription.precision_recall_f1_overlap(ri, rp, ei, ep)
    return {"P": round(p, 3), "R": round(r, 3), "F1": round(f, 3), "F1_with_offset": round(f2, 3),
            "n_ref": len(rp), "n_est": len(ep)}


def score_notes(sc):
    sc = sc.stripTies()
    parts = list(sc.parts)
    # 弱起小节：把位置换算成“从一个完整小节开头算起”，这样两份谱的小节线位置可以直接比
    pad = Fraction(0)
    ms = parts[0].getElementsByClass("Measure") if parts else []
    if len(ms) > 1:
        m1 = ms[0]
        short = Fraction(m1.barDuration.quarterLength).limit_denominator(48) - \
            Fraction(ms[1].offset - m1.offset).limit_denominator(48)
        if short > 0:
            pad = short
    out = []
    for si, p in enumerate(parts):
        for n in p.flatten().notes:
            for pp in n.pitches:
                out.append((Fraction(n.offset).limit_denominator(48) + pad, pp.midi, si,
                            Fraction(n.quarterLength).limit_denominator(48)))
    ks = sc.recurse().getElementsByClass(m21key.KeySignature).first()
    ts = sc.recurse().getElementsByClass(meter.TimeSignature).first()
    return out, (ks.sharps if ks else 0), (ts.ratioString if ts else "4/4"), len(parts)


def score_metrics(ref_xml: str, est_sc) -> dict:
    ref = converter.parse(ref_xml)
    rn, rks, rts, rparts = score_notes(ref)
    en, eks, ets, eparts = score_notes(est_sc)
    if rparts == 4 and eparts == 2:          # 四声部合唱谱：S/A → 右手，T/B → 左手
        rn = [(o, p, s // 2, d) for o, p, s, d in rn]
        rparts = 2
    rset = {(o, p) for o, p, _, _ in rn}
    rinfo = {(o, p): (s, d) for o, p, s, d in rn}
    best = (-1, None, None)
    for scale in (Fraction(1), Fraction(1, 2), Fraction(2)):
        for k in range(-64, 65):
            sh = Fraction(k, 4)
            m = sum(1 for o, p, _, _ in en if (o * scale + sh, p) in rset)
            if m > best[0] or (m == best[0] and scale == 1 and best[1] != 1):
                best = (m, scale, sh)
    m, scale, sh = best
    f1 = 2 * m / (len(rn) + len(en)) if rn and en else 0.0
    bar = Fraction(meter.TimeSignature(rts).barDuration.quarterLength).limit_denominator(48)
    dur_ok = hand_ok = 0
    for o, p, s, d in en:
        key = (o * scale + sh, p)
        if key in rinfo:
            rs, rd = rinfo[key]
            dur_ok += (d * scale == rd)
            if rparts == eparts:
                hand_ok += (s == rs)
    return {
        "key_ok": rks == eks, "ref_key_sharps": rks, "est_key_sharps": eks,
        "ts_ok": rts == ets, "meter_exact": rts == ets, "ref_ts": rts, "est_ts": ets,
        "score_note_F1": round(f1, 3),
        "beat_level": "ok" if scale == 1 else f"x{scale}",
        "downbeat_ok": bool(scale == 1 and rts == ets and (sh % bar) == 0),
        "dur_acc": round(dur_ok / m, 3) if m else 0.0,
        "hand_acc": (round(hand_ok / m, 3) if m and rparts == eparts else None),
        "staves_ref_est": f"{rparts}/{eparts}",
    }


def beat_metrics(beats_json: str, ana) -> dict:
    """对照人工标注（ASAP）：小节线 F 值（容差 ±70ms）、节拍 F 值、每小节拍数是否对。"""
    import json
    ref = json.loads(open(beats_json, encoding="utf-8").read())
    clip = ref.get("clip_seconds", 1e9)
    est_bars = np.array([t for t in ana.info["bar_times"] if t <= clip])
    est_beats = np.array([t for t in ana.info["beat_times"] if t <= clip])
    rb, rd = np.array(ref["beats"]), np.array(ref["downbeats"])
    ts = ref["time_signatures"][0][1] if ref["time_signatures"] else "4/4"
    num = int(ts.split("/")[0])
    accept = {num, {12: 4, 6: 2, 9: 3}.get(num, num)}
    if num in (2, 4):
        accept |= {2, 4}
    if num == 6:
        accept |= {3, 6}
    est_ts = getattr(ana, "time_sig", f"{ana.beats_per_bar}/4")
    out = {"ref_ts": ts, "est_ts": est_ts,
           "meter_ok": (est_ts == ts) or (ana.beats_per_bar in accept),
           "meter_exact": est_ts == ts,
           "beat_F": round(mir_eval.beat.f_measure(rb, est_beats), 3),
           "bar_F": round(mir_eval.beat.f_measure(rd, est_bars), 3),
           "meter_source": ana.info.get("meter_source")}
    song_id = Path(beats_json).parent.name
    meta = META.get(song_id[:5])
    if meta:
        out["key_ok"] = _key_sharps_ok(ana.key_sharps, meta["key_sharps"])
        out["ref_key_sharps"] = meta["key_sharps"]
        out["est_key_sharps"] = ana.key_sharps
    return out


def meta_metrics(song_id: str, ana, meta_json: str | None = None) -> dict:
    meta = None
    if meta_json and Path(meta_json).exists():
        import json
        d = json.loads(Path(meta_json).read_text(encoding="utf-8"))
        meta = {"key_sharps": d.get("ref_key_sharps"), "ts": d.get("ref_ts")}
    if meta is None:
        meta = META.get(song_id[:5])
    if not meta:
        return {}
    est_ts = getattr(ana, "time_sig", f"{ana.beats_per_bar}/4")
    ref_ks = meta.get("key_sharps")
    ref_ts = meta.get("ts")
    key_ok = _key_sharps_ok(ana.key_sharps, ref_ks) if isinstance(ref_ks, int) else None
    meter_ok = None
    meter_exact = None
    if ref_ts and ref_ts != "unknown":
        num = int(ref_ts.split("/")[0])
        accept = {num, {12: 4, 6: 2, 9: 3}.get(num, num)}
        if num in (2, 4):
            accept |= {2, 4}
        meter_ok = (est_ts == ref_ts) or (ana.beats_per_bar in accept)
        meter_exact = est_ts == ref_ts
    return {"key_ok": key_ok, "ref_key_sharps": ref_ks,
            "est_key_sharps": ana.key_sharps, "ref_ts": ref_ts, "est_ts": est_ts,
            "meter_ok": meter_ok, "meter_exact": meter_exact}


def _beat_unit_factor(ts: str) -> float:
    """四分音符/分 → 该拍号的“拍”/分：x/4 拍=四分；6/8、9/8、12/8 拍=附点四分；3/8 等拍=八分。"""
    num, den = (int(x) for x in ts.split("/"))
    if den in (2, 4):
        return 1.0
    return 2.0 / 3.0 if num in (6, 9, 12) else 2.0


def ref_tempo(song_dir: str) -> tuple[float | None, str]:
    """参考速度（每分钟拍数，拍的单位随参考拍号）。优先 meta.json 的 ref_bpm；
    否则 L1–L3 用生成源 answer.mid 的速度（这些曲子是由该 MIDI 合成的音频）。"""
    import json
    d = Path(song_dir)
    mj = d / "meta.json"
    if mj.exists():
        meta = json.loads(mj.read_text(encoding="utf-8"))
        if meta.get("ref_bpm"):
            return float(meta["ref_bpm"]), meta.get("ref_bpm_basis", "meta.json")
    am = d / "answer.mid"
    if am.exists():
        pm = pretty_midi.PrettyMIDI(str(am))
        _, tempi = pm.get_tempo_changes()
        if len(tempi):
            ts = None
            ax = d / "answer.musicxml"
            if ax.exists():
                t = converter.parse(str(ax)).recurse().getElementsByClass(meter.TimeSignature).first()
                ts = t.ratioString if t else None
            ts = ts or META.get(d.name[:5], {}).get("ts", "4/4")
            return round(float(tempi[0]) * _beat_unit_factor(ts), 1), f"answer.mid 速度 {round(float(tempi[0]), 1)} qpm（{ts}）"
    return None, ""


def est_beat_bpm(ana) -> float:
    """把 ana.bpm（节拍网格每分钟拍数）换算成“输出拍号的拍”每分钟拍数，口径与 ref_bpm 相同。
    只有 3/8 复拍子写法（网格一拍=一小节=附点四分）需要换算成八分音符：×3。"""
    ts = getattr(ana, "time_sig", "4/4")
    num, den = (int(x) for x in ts.split("/"))
    grid_ql = 1.5 if ana.info.get("compound") else (0.5 if den == 8 else 1.0)
    unit_ql = 1.0 if den in (2, 4) else (1.5 if num in (6, 9, 12) else 0.5)
    return ana.bpm * grid_ql / unit_ql


def tempo_metrics(song_dir: str, ana) -> dict:
    ref, basis = ref_tempo(song_dir)
    est = est_beat_bpm(ana)
    if not ref:
        return {"ref_bpm": None, "est_bpm": round(est, 1), "tempo_ratio": None, "tempo_octave_ok": None}
    ratio = est / ref
    return {"ref_bpm": ref, "est_bpm": round(est, 1), "tempo_ratio": round(ratio, 3),
            "tempo_octave_ok": bool(0.75 <= ratio <= 1.35)}


def _bass_onset_at(t: float, notes: np.ndarray, tol: float, half: float, mono: bool) -> bool:
    """t 附近（±tol）是否有“低音新起音”：该音是 ±半拍内所有起音里最低的，且在低音区（<60）或整首是单旋律。"""
    near = notes[np.abs(notes[:, 0] - t) <= tol]
    if not len(near):
        return False
    win = notes[np.abs(notes[:, 0] - t) <= half]
    low = near[:, 2].min()
    return bool(low <= win[:, 2].min() and (low < 60 or mono))


def downbeat_metrics(midi_path: str, ana, song_dir: str | None = None) -> dict:
    """强拍相位：
    downbeat_bass_ratio = 输出小节线（第 1 拍）上有低音新起音的比例；
    other_beat_bass_ratio = 其他拍上的同一比例（对照：强拍相位对时，前者通常明显更高）；
    若 meta.json 有 ref_downbeats，再算手工强拍命中率（容差 ±max(70ms, 1/8 拍)，拍长按 ref_bpm）。"""
    import json
    notes = np.array(sorted((n.start, n.end, n.pitch) for i in pretty_midi.PrettyMIDI(midi_path).instruments
                            if not i.is_drum for n in i.notes), dtype=float).reshape(-1, 3)
    beats = np.asarray(ana.info.get("beat_times", []), dtype=float)
    bars = np.asarray(ana.info.get("bar_times", []), dtype=float)
    out = {"downbeat_bass_ratio": None, "other_beat_bass_ratio": None}
    if len(notes) and len(beats) >= 2:
        t0, t1 = notes[:, 0].min() - 0.05, notes[:, 0].max() + 0.05
        ibi = float(np.median(np.diff(beats)))
        tol, half = max(0.07, ibi / 8), ibi / 2
        mono = bool(getattr(ana, "single_staff", False))
        is_bar = np.array([len(bars) and np.min(np.abs(bars - b)) < 1e-3 for b in beats], dtype=bool)
        inside = (beats >= t0) & (beats <= t1)
        hits = np.array([_bass_onset_at(b, notes, tol, half, mono) for b in beats])
        nb, no = int(np.sum(inside & is_bar)), int(np.sum(inside & ~is_bar))
        out["downbeat_bass_ratio"] = round(float(np.sum(hits & inside & is_bar)) / nb, 3) if nb else 0.0
        out["other_beat_bass_ratio"] = round(float(np.sum(hits & inside & ~is_bar)) / no, 3) if no else 0.0
    if song_dir:
        mj = Path(song_dir) / "meta.json"
        if mj.exists():
            meta = json.loads(mj.read_text(encoding="utf-8"))
            ref = meta.get("ref_downbeats")
            if ref:
                tol = max(0.07, 60.0 / float(meta.get("ref_bpm") or 120.0) / 8)
                hit = [bool(len(bars) and np.min(np.abs(bars - t)) <= tol) for t in ref]
                lo, hi = min(ref), max(ref)
                bar_len = 4 * 60.0 / float(meta.get("ref_bpm") or 120.0)
                n_est = int(np.sum((bars >= lo - bar_len / 2) & (bars <= hi + bar_len / 2)))
                out.update({"ref_downbeat_hits": int(sum(hit)), "ref_downbeat_n": len(ref),
                            "ref_downbeat_hit_rate": round(sum(hit) / len(ref), 3),
                            "ref_downbeat_tol_s": round(tol, 3),
                            "est_bars_in_ref_span": n_est})
    return out


def readability_metrics(sc) -> dict:
    """谱面可读性指标：每小节平均休止符数、连音占比、16 分及更短音符占比、是否真弱起。"""
    parts = list(sc.parts)
    n_bars = 0
    n_rests = 0
    n_notes = 0
    n_tuplets = 0
    n_short16 = 0
    has_pickup = False
    for pi, p in enumerate(parts):
        ms = list(p.getElementsByClass("Measure"))
        if not ms:
            p_m = p.makeMeasures()
            ms = list(p_m.getElementsByClass("Measure"))
        n_bars = max(n_bars, len(ms))
        if pi == 0 and ms and ms[0].barDurationProportion() < 0.99:
            has_pickup = True
        for el in p.flatten().notesAndRests:
            if isinstance(el, note.Rest):
                n_rests += 1
            else:
                n_notes += 1
                if el.duration.tuplets:
                    n_tuplets += 1
                if float(el.quarterLength) <= 0.25 + 1e-6:
                    n_short16 += 1
    n_bars = max(1, n_bars)
    return {
        "n_bars": n_bars,
        "n_rests": n_rests,
        "n_notes": n_notes,
        "rests_per_bar": round(n_rests / n_bars, 2),
        "tuplet_ratio": round(n_tuplets / max(1, n_notes), 3),
        "short16_ratio": round(n_short16 / max(1, n_notes), 3),
        "has_pickup": has_pickup,
    }
