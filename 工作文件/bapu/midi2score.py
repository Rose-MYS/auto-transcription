"""MIDI（转写模型输出的音符事件）→ 可读的钢琴谱（MusicXML）。

步骤：
  1. 节拍跟踪：用音符起点构造 onset 包络，librosa 动态规划找拍点；速度稳定时拉直成匀速网格。
  2. 时间 → 拍位置：按拍点插值，每拍内在 16 分（4 等分）与三连音（3 等分）中选误差小的网格量化。
  3. 拍号与小节线：按每拍的“重音强度”（力度、低音、长音、和声变化）检验 2/3/4 拍周期和强拍相位。
  4. 调号：Krumhansl 调性分析（music21），并按调号拼写升降号。
  5. 左右手：逐个和弦动态切分，跟踪两手的音区中心，限制单手跨度。
  6. 输出：钢琴大谱表（高音/低音谱号 + 花括号），MusicXML。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

import numpy as np
import pretty_midi
import librosa
from scipy.ndimage import gaussian_filter1d
from music21 import (stream, note, chord, meter, key as m21key, tempo, clef,
                     instrument, pitch as m21pitch, layout, metadata, duration)


@dataclass
class QNote:
    onset: Fraction      # 以四分音符为单位
    dur: Fraction
    pitch: int
    vel: int
    hand: int = 0        # 0 = 右手, 1 = 左手


@dataclass
class Analysis:
    bpm: float
    beats_per_bar: int
    downbeat_phase: int
    key_name: str
    key_sharps: int
    single_staff: bool
    beat_regular: bool
    time_sig: str = "4/4"
    info: dict = field(default_factory=dict)


# ---------------------------------------------------------------- 读取
def load_notes(path: str) -> np.ndarray:
    pm = pretty_midi.PrettyMIDI(path)
    rows = [(n.start, n.end, n.pitch, n.velocity)
            for inst in pm.instruments if not inst.is_drum for n in inst.notes]
    rows.sort()
    return np.array(rows, dtype=float)


def load_notes_with_pedal(path: str) -> np.ndarray:
    """读取音符并结合 CC64 延音踏板延长实际发声时值（不越过同音高下一次起音）。"""
    pm = pretty_midi.PrettyMIDI(path)
    raw = [(n.start, n.end, n.pitch, n.velocity)
           for inst in pm.instruments if not inst.is_drum for n in inst.notes]
    raw.sort()
    if not raw:
        return np.array(raw, dtype=float)
    ccs = sorted(
        [(c.time, c.value) for inst in pm.instruments if not inst.is_drum
         for c in inst.control_changes if c.number == 64],
        key=lambda x: x[0],
    )
    if not ccs:
        return np.array(raw, dtype=float)
    max_end = max(r[1] for r in raw)
    ped_iv = []
    t_down = None
    for t, v in ccs:
        if v >= 64 and t_down is None:
            t_down = t
        elif v < 64 and t_down is not None:
            if t > t_down:
                ped_iv.append((t_down, t))
            t_down = None
    if t_down is not None and max_end > t_down:
        ped_iv.append((t_down, max_end + 1.0))
    if not ped_iv:
        return np.array(raw, dtype=float)

    by_pitch = {}
    for s, e, p, v in raw:
        by_pitch.setdefault(int(p), []).append(s)
    ped_starts = np.array([iv[0] for iv in ped_iv], dtype=float)

    out = []
    for s, e, p, v in raw:
        p_int = int(p)
        # 查找 e 是否落在某个踏板区间内
        idx = int(np.searchsorted(ped_starts, e, side="right")) - 1
        new_e = e
        if 0 <= idx < len(ped_iv):
            t0, t1 = ped_iv[idx]
            if t0 <= e <= t1:
                nxt_list = by_pitch[p_int]
                ni = int(np.searchsorted(nxt_list, s + 0.01, side="right"))
                cap = nxt_list[ni] - 0.01 if ni < len(nxt_list) else t1
                new_e = max(e, min(t1, cap, s + 4.0))
        out.append((s, new_e, p, v))
    return np.array(out, dtype=float)


# ---------------------------------------------------------------- 1. 节拍
FPS = 100


def onset_envelope(notes: np.ndarray) -> np.ndarray:
    T = notes[:, 1].max() + 2.0
    env = np.zeros(int(T * FPS) + 1)
    for s, e, p, v in notes:
        w = (0.4 + v / 127.0) * (1.6 if p < 55 else 1.0) * (1.0 + min(e - s, 1.0))
        env[int(round(s * FPS))] += w
    return gaussian_filter1d(env, 1.5)


def track_beats(notes: np.ndarray, start_bpm: float = 100.0):
    env = onset_envelope(notes)
    bpm, beats = librosa.beat.beat_track(onset_envelope=env, sr=FPS, hop_length=1,
                                         start_bpm=start_bpm, tightness=200, trim=False,
                                         units="time")
    beats = np.asarray(beats, dtype=float)
    if len(beats) < 4:
        b0 = float(np.atleast_1d(bpm)[0]) or 100.0
        ibi = 60.0 / b0
        beats = np.arange(0, notes[:, 1].max() + ibi, ibi)
    ibis = np.diff(beats)
    regular = bool(np.std(ibis) / np.mean(ibis) < 0.06)
    if regular:
        beats = straighten(beats)
    return extend_beats(beats, notes), regular


def straighten(beats):
    """匀速：用稳健线性拟合把拍点拉直，消除抖动。"""
    idx = np.arange(len(beats))
    a, b = np.polyfit(idx, beats, 1)
    resid = np.abs(beats - (a * idx + b))
    keep = resid < 0.25 * a
    a, b = np.polyfit(idx[keep], beats[keep], 1)
    return a * idx + b


def extend_beats(beats, notes):
    """前后补足拍点，覆盖第一个和最后一个音。"""
    first, last = notes[:, 0].min(), notes[:, 1].max()
    while beats[0] > first + 0.02:
        beats = np.insert(beats, 0, beats[0] - (beats[1] - beats[0]))
    while beats[-1] < last:
        beats = np.append(beats, beats[-1] + (beats[-1] - beats[-2]))
    return beats


def fix_tempo_octave(beats: np.ndarray, notes: np.ndarray) -> np.ndarray:
    """拍点太密（多数音间隔超过 2 拍）或太稀（多数音间隔不到 1/3 拍）时，减半/加倍。"""
    for _ in range(2):
        ibi = np.median(np.diff(beats))
        ioi = np.diff(np.unique(np.round(notes[:, 0], 2)))
        ioi = ioi[ioi > 0.03]
        if len(ioi) == 0:
            break
        med = np.median(ioi) / ibi
        bpm = 60 / ibi
        if (med < 0.3 and bpm < 160) or (bpm < 60 and med <= 0.6):   # 拍点太稀：插入中点
            mids = (beats[:-1] + beats[1:]) / 2
            beats = np.sort(np.concatenate([beats, mids]))
        elif (med > 1.6 and bpm > 50) or (bpm > 180 and med >= 0.9):  # 拍点太密：隔一取一
            beats = beats[::2]
        else:
            break
    return extend_beats(beats, notes)


# ---------------------------------------------------------------- 2. 量化
def to_beat_pos(t: np.ndarray, beats: np.ndarray) -> np.ndarray:
    idx = np.arange(len(beats), dtype=float)
    pos = np.interp(t, beats, idx)
    lo, hi = t < beats[0], t > beats[-1]
    pos[lo] = (t[lo] - beats[0]) / (beats[1] - beats[0])
    pos[hi] = len(beats) - 1 + (t[hi] - beats[-1]) / (beats[-1] - beats[-2])
    return pos


def _cluster_onsets(frac: np.ndarray, tol: float = 0.06) -> np.ndarray:
    """将一拍内时间相近（和弦/微偏移）的起音聚类，返回各簇中位位置。"""
    s = np.sort(frac)
    if len(s) == 0:
        return s
    clusters = [[s[0]]]
    for x in s[1:]:
        if x - clusters[-1][-1] <= tol:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    return np.array([float(np.median(c)) for c in clusters], dtype=float)


def quantize_onsets(pos: np.ndarray, triplets: bool = True, compound: bool = False,
                    expressive: bool = False, bpm: float = 120.0) -> list:
    out = [None] * len(pos)
    if compound:
        if not expressive:
            for i, p in enumerate(pos):
                b = int(np.floor(p + 1 / 12))
                f = p - b
                out[i] = Fraction(b) + Fraction(int(round(f * 6)), 6)
            return out
        beat_of = np.floor(pos + 1 / 12).astype(int)
        for b in np.unique(beat_of):
            sel = np.where(beat_of == b)[0]
            frac = pos[sel] - b
            uniq = _cluster_onsets(frac)
            grid = 3 if (len(uniq) <= 2 or (bpm >= 120.0 and len(uniq) <= 3)) else 6
            for i, f in zip(sel, frac):
                out[i] = Fraction(int(b)) + Fraction(int(round(f * grid)), grid)
        return out

    beat_of = np.floor(pos + 1 / 8).astype(int)
    for b in np.unique(beat_of):
        sel = np.where(beat_of == b)[0]
        frac = pos[sel] - b
        q4 = np.round(frac * 4) / 4
        e4 = np.abs(frac - q4).mean()
        q3 = np.round(frac * 3) / 3
        e3 = np.abs(frac - q3).mean()
        has_mid3 = np.any(np.isin(np.round(q3 * 3) % 3, [1, 2]))
        if not expressive:
            use3 = triplets and len(sel) >= 2 and has_mid3 and e3 < 0.55 * e4
            grid = 3 if use3 else 4
        else:
            uniq = _cluster_onsets(frac)
            slots3 = {int(round(u * 3)) % 3 for u in uniq}
            use3 = (triplets and len(uniq) >= 3 and slots3 == {0, 1, 2}
                    and e3 < 0.45 * e4 and e3 < 0.055)
            if use3:
                grid = 3
            elif bpm >= 180.0:
                grid = 4 if len(uniq) >= 4 else 2
            elif bpm >= 115.0:
                grid = 4 if len(uniq) >= 3 else 2
            else:
                grid = 2 if (len(uniq) == 1 and abs(uniq[0] - round(uniq[0] * 2) / 2) < 0.16) else 4
        for i, f in zip(sel, frac):
            out[i] = Fraction(int(b)) + Fraction(int(round(f * grid)), grid)
    return out


def quantize_dur(on_q: Fraction, end_pos: float, compound: bool = False,
                 expressive: bool = False, bpm: float = 120.0) -> Fraction:
    if not expressive:
        grid = 6 if compound else (3 if on_q.denominator == 3 else 4)
    elif compound:
        grid = 3 if on_q.denominator in (1, 3) else 6
    elif on_q.denominator == 3:
        grid = 3
    elif bpm >= 115.0 and on_q.denominator in (1, 2):
        grid = 2
    else:
        grid = 4
    end_q = Fraction(int(round(end_pos * grid)), grid)
    d = end_q - on_q
    if d <= 0:
        d = Fraction(1, grid)
    return d


# ---------------------------------------------------------------- 3. 拍号
def _z(x):
    sd = x.std()
    return (x - x.mean()) / sd if sd > 1e-9 else x * 0


def beat_features(qnotes, nbeats: int) -> dict:
    """每拍的几种“强拍线索”。"""
    L = nbeats + 8
    onset = np.zeros(L)      # 该拍上的起音数量（带力度）
    bass = np.zeros(L)       # 低音换音
    land = np.zeros(L)       # 长音之后落下的音（长音通常在小节末结束）
    harm = np.zeros(L)       # 和声变化
    pcs = [set() for _ in range(L)]
    lowest = np.full(L, 999)
    for n in qnotes:
        b = int(np.floor(float(n.onset)))
        if not (0 <= b < L):
            continue
        pcs[b].add(n.pitch % 12)
        if n.onset.denominator == 1:
            onset[b] += 0.3 + n.vel / 127
            lowest[b] = min(lowest[b], n.pitch)
    ons = sorted({n.onset for n in qnotes})
    maxdur = {}
    for n in qnotes:
        maxdur[n.onset] = max(maxdur.get(n.onset, 0), n.dur)
    for i in range(len(ons) - 1):
        gap = ons[i + 1] - ons[i]
        nxt = ons[i + 1]
        if gap >= Fraction(3, 2) and nxt.denominator == 1 and int(nxt) < L:
            land[int(nxt)] += float(min(gap, 4))
    prev_low = None
    for b in range(L):
        if lowest[b] < 999:
            if prev_low is None or lowest[b] != prev_low:
                bass[b] += 1.0 if lowest[b] < 60 else 0.3
            prev_low = lowest[b]
    for b in range(1, L):
        if pcs[b] and pcs[b - 1]:
            harm[b] = len(pcs[b] ^ pcs[b - 1]) / max(len(pcs[b] | pcs[b - 1]), 1)
    return {"onset": onset, "bass": bass, "land": land, "harm": harm}


def detect_meter(feats: dict, first_beat: int):
    W = {"onset": 0.5, "bass": 1.0, "land": 1.2, "harm": 1.0}
    strength = sum(W[k] * _z(v) for k, v in feats.items())
    scores = {}
    for M in (2, 3, 4):
        for ph in range(M):
            on = strength[ph::M]
            off = np.delete(strength, np.arange(ph, len(strength), M))
            c = (on.mean() - off.mean()) / (strength.std() + 1e-9)
            # 先验：乐曲多从强拍开始（或弱起），给“第一个音在强拍”的相位加一点分
            if (first_beat - ph) % M == 0:
                c += 0.15
            scores[(M, ph)] = float(c)
    # 2/4 与 4/4 难分：统一按 4 拍比较，再看前后半小节是否一样强
    c3 = max((scores[(3, p)], p) for p in range(3))
    c4 = max((scores[(4, p)], p) for p in range(4))
    c2 = max((scores[(2, p)], p) for p in range(2))
    if c3[0] > max(c4[0], c2[0]) * 1.1:
        return 3, c3[1], scores
    if c2[0] > c4[0] * 1.15:
        # 4 拍里取与 2 拍相位一致、且更强的那个
        cands = [p for p in range(4) if p % 2 == c2[1]]
        # 两个候选只差半小节，证据通常很弱：再偏向“第一个音落在强拍”的那个
        p = max(cands, key=lambda q: scores[(4, q)] + 0.25 * ((first_beat - q) % 4 == 0))
        return 4, p, scores
    return 4, c4[1], scores


# ---------------------------------------------------------------- 4. 调号
def detect_key(notes_in):
    """基于未经延音/记谱整理的原始音符做调性分析（Temperley-Kostka-Payne），并结合开头乐句消歧同主音大小调。"""
    s = stream.Stream()
    if isinstance(notes_in, np.ndarray) and len(notes_in) > 0:
        t0 = float(notes_in[:, 0].min())
        t1 = float(notes_in[:, 1].max())
        for st, en, p, _ in notes_in:
            x = note.Note(int(p))
            x.quarterLength = float(min(max(en - st, 0.05), 4.0))
            s.insert(float(st), x)
        k = s.analyze("key.temperleykostkapayne")

        # 开头乐句通常建立主调：若开头与全曲同主音但大小调相反，且三度音程明确，则取开头大小调
        span = max(t1 - t0, 1.0)
        open_end = t0 + min(15.0, 0.25 * span)
        open_notes = notes_in[notes_in[:, 0] <= open_end]
        if len(open_notes) >= 8:
            so = stream.Stream()
            for st, en, p, _ in open_notes:
                x = note.Note(int(p))
                x.quarterLength = float(min(max(en - st, 0.05), 4.0))
                so.insert(float(st), x)
            ko = so.analyze("key.temperleykostkapayne")
            if k.tonic.pitchClass == ko.tonic.pitchClass and k.mode != ko.mode:
                tc = k.tonic.pitchClass
                op10 = notes_in[notes_in[:, 0] <= t0 + min(10.0, 0.2 * span)]
                pcs = op10[:, 2].astype(int) % 12
                maj3 = int(np.sum(pcs == (tc + 4) % 12))
                min3 = int(np.sum(pcs == (tc + 3) % 12))
                if ko.mode == "major" and maj3 >= 4 and maj3 >= 2 * min3:
                    k = ko
                elif ko.mode == "minor" and min3 >= 4 and min3 >= 2 * maj3:
                    k = ko
    else:
        for n in notes_in:
            x = note.Note(n.pitch)
            x.quarterLength = float(min(n.dur, 4))
            s.insert(float(n.onset), x)
        k = s.analyze("key.temperleykostkapayne")

    if abs(k.sharps) > 6:
        k = m21key.Key(k.tonic.getEnharmonic(), k.mode)
    return k


def _set_name(midi: int, name: str) -> m21pitch.Pitch:
    p = m21pitch.Pitch(name)
    p.octave = 4
    p.octave = 4 + (midi - p.midi) // 12
    if p.midi != midi:  # 舍入误差兜底
        p = m21pitch.Pitch(midi=midi)
    return p


def spell(midi: int, k) -> m21pitch.Pitch:
    scale = {pp.pitchClass: pp.name for pp in k.getScale(k.mode).getPitches("C4", "C5")}
    pc = midi % 12
    if pc in scale:
        return _set_name(midi, scale[pc])
    if k.mode == "minor" and pc == (k.tonic.pitchClass + 11) % 12:
        return _set_name(midi, k.tonic.transpose(-1).name)     # 小调导音
    p = m21pitch.Pitch(midi=midi)
    if k.sharps < 0 and p.accidental is not None and p.accidental.name == "sharp":
        p = p.getEnharmonic()
    elif k.sharps > 0 and p.accidental is not None and p.accidental.name == "flat":
        p = p.getEnharmonic()
    return p


# ---------------------------------------------------------------- 5. 左右手
def is_monophonic(qnotes) -> bool:
    by_on = {}
    for n in qnotes:
        by_on.setdefault(n.onset, []).append(n)
    multi = sum(1 for v in by_on.values() if len(v) > 1)
    return multi / max(len(by_on), 1) < 0.1


def split_hands(qnotes):
    groups = {}
    for n in qnotes:
        groups.setdefault(n.onset, []).append(n)
    rh_c, lh_c = 67.0, 48.0
    active = []                                  # 仍在发声的已分配音
    for on in sorted(groups):
        active = [n for n in active if n.onset + n.dur > on]
        held_l = [n.pitch for n in active if n.hand == 1]
        held_r = [n.pitch for n in active if n.hand == 0]
        g = sorted(groups[on], key=lambda n: n.pitch)
        ps = [n.pitch for n in g]
        best = None
        for j in range(len(g) + 1):
            lo, hi = ps[:j], ps[j:]
            L, R = lo + held_l, hi + held_r       # 同一时刻两手实际要按的音
            cost = 0.0
            if lo:
                cost += abs(np.mean(lo) - lh_c) + 0.5 * max(0, max(lo) - 64)
            if hi:
                cost += abs(np.mean(hi) - rh_c) + 0.5 * max(0, 55 - min(hi))
            for H in (L, R):
                if H:
                    cost += 30 * (max(H) - min(H) > 14) + 30 * (len(H) > 5) + 3 * max(0, len(H) - 3)
            # 优先在音程空隙最大的地方分手（旋律与伴奏之间通常隔得最开）
            if lo and hi:
                cost -= 0.6 * (hi[0] - lo[-1])
            # 整组都给左手时，最高音若明显高于左手音区，多半是右手旋律
            if lo and not hi:
                cost += 0.8 * max(0, max(lo) - lh_c - 5)
            if hi and not lo:
                cost += 0.8 * max(0, rh_c - min(hi) - 5)
            # 声部交叉：新给左手的音高于右手正在按的音，或反之
            if lo and held_r:
                cost += 4 * sum(1 for p in lo if p > min(held_r))
            if hi and held_l:
                cost += 4 * sum(1 for p in hi if p < max(held_l))
            if best is None or cost < best[0]:
                best = (cost, j)
        j = best[1]
        for i, n in enumerate(g):
            n.hand = 1 if i < j else 0
        active += g
        if j > 0:
            lh_c = 0.7 * lh_c + 0.3 * np.mean(ps[:j])
        if j < len(g):
            rh_c = 0.7 * rh_c + 0.3 * np.mean(ps[j:])
        if rh_c - lh_c < 7:
            mid = (rh_c + lh_c) / 2
            rh_c, lh_c = mid + 3.5, mid - 3.5


# ---------------------------------------------------------------- 6. 生成谱面
def hand_to_events(notes, expressive: bool = False, beat_ql: Fraction = Fraction(1),
                   total_len: Fraction | None = None, bpm: float = 120.0):
    """同一手内：同起点的音合成和弦；时值截到下一个起点，避免声部重叠，并清理碎休止符。"""
    groups = {}
    for n in notes:
        groups.setdefault(n.onset, []).append(n)
    ons = sorted(groups)
    ev = []
    for i, on in enumerate(ons):
        g = groups[on]
        d = max(n.dur for n in g)
        if i + 1 < len(ons):
            ioi = ons[i + 1] - on
            d = min(d, ioi)
            if not expressive:
                # 连奏假设：与下一个音之间的小空隙（< 半拍且 < 间隔的一半）补满，避免满屏碎休止符
                if ioi - d <= Fraction(1, 2) and (ioi - d) * 2 <= ioi:
                    d = ioi
            else:
                if bpm >= 115.0 and d < Fraction(1, 2) and ioi >= Fraction(1, 2):
                    d = Fraction(1, 2)
                if ioi - d < beat_ql:
                    d = ioi
                else:
                    end_snap = Fraction(int(np.ceil(float((on + d) / beat_ql)))) * beat_ql
                    d = min(ioi, end_snap - on)
        elif expressive and total_len is not None and total_len > on:
            rem = total_len - on
            d = min(d, rem)
            if rem - d < beat_ql:
                d = rem
            else:
                end_snap = Fraction(int(np.ceil(float((on + d) / beat_ql)))) * beat_ql
                d = min(rem, end_snap - on)
        ev.append((on, d, sorted({n.pitch for n in g})))
    return ev


def build_part(events, k, time_sig: str, total_len, part_clef, name, mark_bpm=None,
               beat_ql: Fraction = Fraction(1), bar_ql: Fraction = Fraction(4),
               pickup_ql: Fraction = Fraction(0)):
    p = stream.PartStaff()
    p.partName = name
    p.insert(0, part_clef)
    p.insert(0, m21key.KeySignature(k.sharps))
    p.insert(0, meter.TimeSignature(time_sig))
    if mark_bpm:
        mm = tempo.MetronomeMark(number=round(mark_bpm), referent=duration.Duration(float(beat_ql)))
        p.insert(0, mm)
    for on, d, ps in events:
        if len(ps) == 1:
            x = note.Note(spell(ps[0], k))
        else:
            x = chord.Chord([spell(q, k) for q in ps])
        x.duration = duration.Duration(d)
        p.insert(on, x)
    # 用休止符补满所有空隙（含开头和结尾），否则谱面上会“缺拍”
    t = Fraction(0)
    for on, d, _ in sorted(events) + [(total_len, Fraction(0), None)]:
        if on > t:
            r = note.Rest()
            r.duration = duration.Duration(on - t)
            p.insert(t, r)
        t = max(t, on + d)
    p.makeMeasures(inPlace=True)
    if pickup_ql > 0:
        pad = float(bar_ql - pickup_ql)
        ms = list(p.getElementsByClass(stream.Measure))
        if ms:
            m0 = ms[0]
            for el in list(m0):
                if isinstance(el, (note.Note, chord.Chord, note.Rest)):
                    off = float(el.offset)
                    dur = float(el.quarterLength)
                    if off + dur <= pad + 1e-6:
                        m0.remove(el)
                    elif off < pad - 1e-6:
                        el.duration = duration.Duration(off + dur - pad)
                        el.offset = 0.0
                    else:
                        el.offset = off - pad
            m0.paddingLeft = pad
            m0.number = 0
            m0.showNumber = stream.enums.ShowNumber.NEVER
            for idx, m in enumerate(ms[1:], start=1):
                m.number = idx
                m.offset = float(pickup_ql) + (idx - 1) * float(bar_ql)
    return p


def choose_clef(events):
    ps = [q for _, _, g in events for q in g]
    return clef.TrebleClef() if not ps or np.median(ps) >= 57 else clef.BassClef()


def is_mechanical_tempo(notes: np.ndarray, note_beats: np.ndarray, beat_regular: bool) -> tuple[bool, dict]:
    """判断乐曲是否为机械/合成恒定速度（全程紧锁单一直线节拍网格），不依赖文件名或路径。"""
    straight = straighten(note_beats.copy()) if len(note_beats) >= 2 else note_beats
    pos = to_beat_pos(notes[:, 0], straight)
    r4 = np.abs(pos - np.round(pos * 4) / 4)
    r3 = np.abs(pos - np.round(pos * 3) / 3)
    res = np.minimum(r4, r3)
    med_r = float(np.median(res))
    p75_r = float(np.percentile(res, 75))
    n_seg = 4 if len(pos) >= 40 else 3
    segs = np.array_split(pos, n_seg)
    offsets = [float(np.median(s - np.round(s))) for s in segs if len(s)]
    drift = max(offsets) - min(offsets) if offsets else 0.0
    # 统计是否单旋律（与 is_monophonic 一致）
    on_r = np.round(notes[:, 0], 2)
    _, counts = np.unique(on_r, return_counts=True)
    mono = float(np.mean(counts > 1)) < 0.1 if len(counts) else True
    vels = notes[:, 3] if len(notes) else np.array([64.0])
    vel_std = float(np.std(vels))
    vel_iqr = float(np.percentile(vels, 75) - np.percentile(vels, 25))
    mechanical = bool(
        (beat_regular and med_r < 0.032 and p75_r < 0.055 and vel_std < 5.0 and vel_iqr <= 6.5)
        or (mono and len(notes) < 100 and med_r < 0.055 and drift < 0.08)
    )
    info = {
        "mechanical": mechanical, "beat_regular": bool(beat_regular),
        "med_r": round(med_r, 4), "p75_r": round(p75_r, 4),
        "drift": round(drift, 4), "mono": mono, "n_notes": int(len(notes)),
        "vel_std": round(vel_std, 2), "vel_iqr": round(vel_iqr, 2),
    }
    return mechanical, info


def _best_bar_subdivision(d_times: np.ndarray, notes: np.ndarray) -> int:
    """当强拍间隔以 gap==1 为主（如华尔兹一拍一小节）时，在 k∈{2,3,4} 中选最贴合音符起音的细分数。"""
    dpos = np.interp(notes[:, 0], d_times, np.arange(len(d_times), dtype=float))
    mask = (notes[:, 0] >= d_times[0]) & (notes[:, 0] <= d_times[-1])
    if not np.any(mask):
        return 3
    dp = dpos[mask] - np.floor(dpos[mask])
    w = 0.4 + notes[mask, 3] / 127.0
    best_k, best_s = 3, -1.0
    for k in (2, 3, 4):
        pts = np.arange(1, k) / k
        hits = np.array([np.sum(w[np.abs(dp - p) < 0.065]) for p in pts])
        s = float(hits.mean() / (w.sum() + 1e-9))
        if s > best_s:
            best_s, best_k = s, k
    return best_k


def _detect_compound(beats: np.ndarray, notes: np.ndarray) -> tuple[bool, float, dict]:
    """检测拍内是否呈三等分/六等分复拍子律动（如 6/8、12/8 或快一拍一小节 3/8），基于三连音节拍占比而非固定 bpm 上限。"""
    bpm = 60.0 / float(np.median(np.diff(beats)))
    pos = to_beat_pos(notes[:, 0], beats)
    beat_of = np.floor(pos + 1 / 12).astype(int)
    n_multi = 0
    n_tri = 0
    for b in np.unique(beat_of):
        sel = np.where(beat_of == b)[0]
        if len(sel) < 2:
            continue
        fb = pos[sel] - b
        uniq = _cluster_onsets(fb)
        if len(uniq) < 2:
            continue
        n_multi += 1
        if len(uniq) >= 3:
            slots3 = {int(round(u * 3)) % 3 for u in uniq}
            if slots3 == {0, 1, 2}:
                ee3 = float(np.mean(np.abs(fb - np.round(fb * 3) / 3)))
                ee4 = float(np.mean(np.abs(fb - np.round(fb * 4) / 4)))
                if ee3 < 0.55 * ee4:
                    n_tri += 1
    tf = n_tri / max(1, n_multi)

    frac = pos - np.floor(pos)
    non_on = np.abs(frac - np.round(frac)) > 0.1
    if np.sum(non_on) < 8:
        return False, 1.0, {"tf": round(tf, 3), "r3": 1.0, "r6": 1.0, "bpm": round(bpm, 1)}
    f = frac[non_on]
    e4 = float(np.mean(np.abs(f - np.round(f * 4) / 4)))
    e3 = float(np.mean(np.abs(f - np.round(f * 3) / 3)))
    e6 = float(np.mean(np.abs(f - np.round(f * 6) / 6)))
    r6 = e6 / (e4 + 1e-9)
    r3 = e3 / (e4 + 1e-9)
    is_comp = bool(n_multi >= 4 and tf >= 0.20 and r3 < 1.0 and r6 < 0.60 and bpm < 160.0)
    return is_comp, round(r6, 3), {"tf": round(tf, 3), "r3": round(r3, 3), "r6": round(r6, 3), "bpm": round(bpm, 1)}


def refine_audio_beats(beats_ext, downbeats_ext, notes: np.ndarray):
    """清洗 beat_this 输出：去伪峰、处理一拍一小节(gap==1)、锁定强拍避免相位漂移、并做不破坏强拍的倍频修正。"""
    beats = np.sort(np.asarray(beats_ext, dtype=float))
    downs = np.sort(np.asarray(downbeats_ext, dtype=float)) if downbeats_ext is not None else np.array([], dtype=float)
    # 1. 过滤间隔过小的伪节拍峰（< 0.35 * med_ibi）
    if len(beats) >= 4:
        med_ibi = float(np.median(np.diff(beats)))
        kept = [beats[0]]
        for b in beats[1:]:
            if b - kept[-1] < 0.35 * med_ibi:
                if len(downs) and np.min(np.abs(downs - b)) < np.min(np.abs(downs - kept[-1])):
                    kept[-1] = b
            else:
                kept.append(b)
        beats = np.array(kept, dtype=float)

    med_ibi = float(np.median(np.diff(beats))) if len(beats) >= 2 else 0.5
    db_idx = np.unique([int(np.argmin(np.abs(beats - d))) for d in downs]) if len(downs) else np.array([], dtype=int)
    gaps = np.diff(db_idx) if len(db_idx) >= 2 else np.array([], dtype=int)
    gap1_frac = float(np.mean(gaps == 1)) if len(gaps) else 0.0

    # 2. 处理 gap==1 主导的情况
    #    - 若非复拍子慢拍且 med_ibi < 1.5s（如华尔兹一拍一小节或慢速 4/4），按小节间隔细分出拍点（k=2/3/4）并保留强拍位置
    #    - 若本身已是复拍子慢拍（如 12/8），保留强拍作慢拍，交由后续复拍子 + detect_meter 处理
    subdivided_from_bar = False
    sub_k = None
    raw_comp = False
    if len(gaps) >= 4 and gap1_frac >= 0.40 and med_ibi < 1.5:
        raw_comp, _, _ = _detect_compound(beats, notes)
    if len(gaps) >= 4 and gap1_frac >= 0.40 and med_ibi < 1.5 and not raw_comp:
        d_times = beats[db_idx]
        k = _best_bar_subdivision(d_times, notes)
        new_beats = []
        for i in range(len(d_times) - 1):
            t0, t1 = d_times[i], d_times[i + 1]
            for j in range(k):
                new_beats.append(t0 + j * (t1 - t0) / k)
        new_beats.append(d_times[-1])
        beats = np.array(new_beats, dtype=float)
        db_idx = np.arange(0, len(beats), k, dtype=int)
        subdivided_from_bar = True
        sub_k = k

    # 计算强拍周期纯度：纯度太低说明 beat_this 强拍不稳定，不宜强行锁死小节线
    raw_gaps = np.diff(db_idx) if len(db_idx) >= 2 else np.array([], dtype=int)
    valid_raw = raw_gaps[(raw_gaps >= 2) & (raw_gaps <= 6)]
    dom_m = None
    if subdivided_from_bar:
        purity = 1.0
        dom_m = sub_k
    elif len(valid_raw):
        dom_m = int(np.bincount(valid_raw).argmax())
        purity = float(np.sum(raw_gaps == dom_m) / max(1, len(raw_gaps)))
    else:
        purity = 0.0

    # 3. 清洗强拍序列并按每小节锁定 M 拍（仅当强拍纯度 >= 0.55 时锁定，否则交由 detect_meter 联合打分）
    M_ext, ph_ext = None, None
    bar_locked = False
    if len(db_idx) >= 3 and not (gap1_frac >= 0.40 and not subdivided_from_bar) and (subdivided_from_bar or purity >= 0.55):
        d_times = beats[db_idx]
        med_bar = float(np.median(np.diff(d_times)))
        clean_d = [d_times[0]]
        for t in d_times[1:]:
            if t - clean_d[-1] >= 0.55 * med_bar:
                clean_d.append(t)
        # 补全漏掉的强拍（双倍小节间隔）
        filled_d = [clean_d[0]]
        for t in clean_d[1:]:
            dt = t - filled_d[-1]
            if 1.6 * med_bar <= dt <= 2.4 * med_bar:
                mid = (filled_d[-1] + t) / 2.0
                cand = beats[int(np.argmin(np.abs(beats - mid)))]
                if 0.65 * med_bar <= (cand - filled_d[-1]) <= 1.35 * med_bar:
                    filled_d.append(float(cand))
                else:
                    filled_d.append(float(mid))
            filled_d.append(t)
        d_times = np.array(filled_d, dtype=float)

        db_idx = np.unique([int(np.argmin(np.abs(beats - d))) for d in d_times])
        valid_gaps = np.diff(db_idx)
        valid_gaps = valid_gaps[(valid_gaps >= 2) & (valid_gaps <= 6)]
        if len(valid_gaps):
            M_cand = int(np.bincount(valid_gaps).argmax())
            if M_cand in (2, 3, 4, 6):
                # 逐小节锁定：若该小节内刚好有 M_cand 个拍点则原样保留，否则线性重采样为 M_cand 拍
                locked_beats = []
                for i in range(len(d_times) - 1):
                    t0, t1 = d_times[i], d_times[i + 1]
                    inner = beats[(beats > t0 + 0.05 * med_ibi) & (beats < t1 - 0.05 * med_ibi)]
                    if len(inner) == M_cand - 1:
                        locked_beats.append(t0)
                        locked_beats.extend(inner.tolist())
                    else:
                        for j in range(M_cand):
                            locked_beats.append(t0 + j * (t1 - t0) / M_cand)
                locked_beats.append(float(d_times[-1]))
                beats = np.array(locked_beats, dtype=float)
                M_ext = 3 if M_cand == 6 else M_cand
                ph_ext = 0
                bar_locked = True

    beats = extend_beats(beats, notes)
    if bar_locked and len(d_times):
        ph_ext = int(np.argmin(np.abs(beats - d_times[0]))) % M_ext

    # 4. 补足前后拍点后，再检查前后是否需要调整（不破坏强拍位置）
    if not bar_locked and len(db_idx) >= 3 and not (gap1_frac >= 0.40 and not subdivided_from_bar) and purity >= 0.55:
        ext = meter_from_downbeats(beats, d_times if len(downs) else None)
        if ext:
            M_ext, ph_ext = ext

    # 5. 复拍子与倍频修正（保持强拍位置不变）
    is_comp, comp_ratio, comp_meta = _detect_compound(beats, notes)
    if is_comp and M_ext == 2 and 115.0 <= comp_meta["bpm"] < 175.0 and comp_meta["r3"] < 0.65:
        start = ph_ext % 2
        beats = beats[start::2]
        M_ext = 1
        ph_ext = 0
        compound = "compound_38"
    else:
        compound = is_comp

    bpm = 60.0 / float(np.median(np.diff(beats)))
    ioi = np.diff(np.unique(np.round(notes[:, 0], 2)))
    ioi = ioi[ioi > 0.03]
    med_ioi_ratio = float(np.median(ioi) / np.median(np.diff(beats))) if len(ioi) else 1.0

    if not compound and M_ext is not None:
        if M_ext == 2 and ((med_ioi_ratio < 0.22 and bpm < 80) or (bpm < 58 and med_ioi_ratio <= 0.5)):
            mids = (beats[:-1] + beats[1:]) / 2.0
            beats = np.sort(np.concatenate([beats, mids]))
            M_ext = 4
            ph_ext = (2 * ph_ext) % 4
        elif M_ext in (4, 6) and ((med_ioi_ratio > 1.3 and bpm > 100) or (bpm > 210 and med_ioi_ratio >= 0.9)):
            start = ph_ext % 2
            beats = beats[start::2]
            M_ext = M_ext // 2
            ph_ext = (ph_ext - start) // 2

    ref_info = {
        "purity": round(purity, 3),
        "dom_m": dom_m,
        "subdivided_from_bar": subdivided_from_bar,
        "sub_k": sub_k,
        "comp_meta": comp_meta,
    }
    return beats, M_ext, ph_ext, compound, comp_ratio, ref_info


# ---------------------------------------------------------------- v5：速度层级与强拍相位（TASK-008）
V5_DB_WEIGHT = 0.8     # beat_this 强拍作为相位弱证据的权重
V5_JUMP_COST = 5.0     # 中途重新对齐（相位跳变）的代价（z 分单位；L5/L6 上试过 3.0 与 5.0，5.0 跳变更少、命中相同）
def _env_at(env: np.ndarray, t: np.ndarray) -> np.ndarray:
    idx = np.clip(np.round(np.asarray(t) * FPS).astype(int), 0, len(env) - 1)
    return env[idx]


def normalize_beat_level(beats: np.ndarray, notes: np.ndarray):
    """beat_this 在强拍不稳的曲子里，拍点会在曲中跳层级（一段 0.75 s、一段 1.5 s、一段 0.38 s）。
    以“按时长加权的中位拍距”为准，把 2/3/4 倍拍距的段落插入中间拍，约 1/2 拍距的段落隔拍保留
    （保留哪一组按音符起音强度选）。返回新拍点与说明。"""
    b = np.asarray(beats, dtype=float)
    if len(b) < 6:
        return b, {"changed": False}
    ibi = np.diff(b)
    # 基准拍距：先把各拍距按八度折叠，求公共周期（加权圆均值），再取按时长加权的中位八度
    lg = np.log2(np.maximum(ibi, 1e-3))
    ang = 2 * np.pi * (lg % 1.0)
    c = (np.angle(np.sum(ibi * np.exp(1j * ang))) / (2 * np.pi)) % 1.0
    octv = np.round(lg - c)
    order = np.argsort(octv)
    cw = np.cumsum(ibi[order])
    T = float(2.0 ** (c + octv[order][np.searchsorted(cw, cw[-1] / 2)]))
    env = onset_envelope(notes)
    # 1) 拍距过长：插入中间拍
    out = [b[0]]
    n_ins = 0
    for i in range(len(ibi)):
        k = int(round(ibi[i] / T))
        if k >= 2 and abs(ibi[i] / T - k) < 0.35:
            for j in range(1, k):
                out.append(b[i] + j * ibi[i] / k)
            n_ins += k - 1
        out.append(b[i + 1])
    b = np.array(out)
    # 2) 拍距过短（≈T/2）：成段隔拍保留
    ibi = np.diff(b)
    short = ibi < 0.7 * T
    keep = np.ones(len(b), dtype=bool)
    n_del = 0
    i = 0
    while i < len(short):
        if not short[i]:
            i += 1
            continue
        j = i
        while j < len(short) and short[j]:
            j += 1
        seg = np.arange(i, j + 1)              # 这一段里的拍点下标（含两端）
        if len(seg) >= 3:
            if i > 0:
                # 段前有正常拍点：保留与它相距一整拍的那一组（段首拍点），保持连续
                drop = seg[1::2]
            else:
                s0 = _env_at(env, b[seg[0::2]]).mean()
                s1 = _env_at(env, b[seg[1::2]]).mean()
                drop = seg[1::2] if s0 >= s1 else seg[0::2]
            keep[drop] = False
            n_del += len(drop)
        i = j
    b = b[keep]
    return b, {"changed": bool(n_ins or n_del), "T": round(T, 3), "inserted": n_ins, "deleted": n_del}


def half_tempo_evidence(beats: np.ndarray, notes: np.ndarray) -> dict:
    """半速证据：一拍内起音簇的数量、音符起音包络在半拍与整拍滞后的自相关比。"""
    ibi = float(np.median(np.diff(beats)))
    on = np.unique(np.round(notes[:, 0], 2))
    clusters = [on[0]] if len(on) else []
    for t in on[1:]:
        if t - clusters[-1] > 0.06:
            clusters.append(t)
    per_beat = len(clusters) / max(1.0, (beats[-1] - beats[0]) / ibi)
    env = onset_envelope(notes)
    env = env - env.mean()
    ac = np.correlate(env, env, mode="full")[len(env) - 1:]
    ac = ac / (ac[0] + 1e-9)
    L = int(round(ibi * FPS))

    def peak(lag):
        lo, hi = max(1, int(lag * 0.9)), min(len(ac) - 1, int(lag * 1.1) + 1)
        return float(ac[lo:hi].max()) if hi > lo else 0.0
    return {"bpm": round(60.0 / ibi, 1), "onsets_per_beat": round(per_beat, 2),
            "ac_half": round(peak(L / 2), 3), "ac_full": round(peak(L), 3)}


def fix_half_tempo(beats: np.ndarray, notes: np.ndarray):
    """TASK-008 B3：强拍退回音符判断的非复拍子慢曲，若同时满足
    ① 速度 < 50；② 一拍内平均 ≥ 3 个起音簇；③ 起音包络在半拍滞后的周期性不弱于整拍的 0.8 倍
    则把拍点加倍（插入中点）。不只看单一 bpm 阈值。"""
    ev = half_tempo_evidence(beats, notes)
    double = bool(ev["bpm"] < 50.0 and ev["onsets_per_beat"] >= 3.0 and ev["ac_half"] >= 0.8 * ev["ac_full"])
    if double:
        mids = (beats[:-1] + beats[1:]) / 2.0
        beats = extend_beats(np.sort(np.concatenate([beats, mids])), notes)
    ev["doubled"] = double
    return beats, ev


def downbeat_prox_feature(beats: np.ndarray, downbeats, nbeats: int, offset_beats: int = 0) -> np.ndarray:
    """beat_this 强拍（即使纯度低）作为弱证据：离某个强拍最近的拍记 1。"""
    L = nbeats + 8
    f = np.zeros(L)
    if downbeats is None or len(downbeats) == 0:
        return f
    ibi = float(np.median(np.diff(beats)))
    for d in downbeats:
        i = int(np.argmin(np.abs(beats - d)))
        if abs(beats[i] - d) < 0.35 * ibi and 0 <= i + offset_beats < L:
            f[i + offset_beats] = 1.0
    return f


def viterbi_phase(strength: np.ndarray, M: int, jump_cost: float = 3.0, first_beat: int = 0):
    """逐拍求“小节内位置”路径：正常时位置 +1（模 M），允许跳变但每次付 jump_cost。
    强拍位置（pos==0）得 strength 分，其余位置得 -strength/(M-1)。返回每拍位置与跳变列表。"""
    n = len(strength)
    reward_on = strength
    reward_off = -strength / max(1, M - 1)
    score = np.full((n, M), -1e18)
    back = np.zeros((n, M), dtype=int)
    for p in range(M):
        score[0, p] = (reward_on[0] if p == 0 else reward_off[0]) + (0.15 if (p == 0 and first_beat == 0) else 0.0)
    for b in range(1, n):
        for p in range(M):
            emit = reward_on[b] if p == 0 else reward_off[b]
            best, arg = -1e18, 0
            for q in range(M):
                c = score[b - 1, q] - (0.0 if (q + 1) % M == p else jump_cost)
                if c > best:
                    best, arg = c, q
            score[b, p] = best + emit
            back[b, p] = arg
    pos = np.zeros(n, dtype=int)
    pos[-1] = int(np.argmax(score[-1]))
    for b in range(n - 1, 0, -1):
        pos[b - 1] = back[b, pos[b]]
    jumps = [b for b in range(1, n) if (pos[b - 1] + 1) % M != pos[b]]
    return pos, jumps


def meter_from_downbeats(beats: np.ndarray, downbeats: np.ndarray):
    """用音频模型给的强拍时间推出每小节几拍、强拍落在第几拍。"""
    if downbeats is None or len(downbeats) < 3:
        return None
    idx = np.array([int(np.argmin(np.abs(beats - d))) for d in downbeats])
    idx = np.unique(idx)
    gaps = np.diff(idx)
    gaps = gaps[(gaps >= 2) & (gaps <= 6)]
    if len(gaps) == 0:
        return None
    M = int(np.bincount(gaps).argmax())
    if M not in (2, 3, 4, 6):
        return None
    if M == 6:              # 6 拍一小节多半是 6/8 或 2 个 3 拍，记成 3 拍、相位不变
        M = 3
    ph = int(np.bincount(idx % M, minlength=M).argmax())
    return M, ph


def transcribe_to_score(midi_path: str, title: str = "", triplets: bool = True,
                        beats_ext=None, downbeats_ext=None, beats_mode: str = "ext"):
    """beats_ext / downbeats_ext：音频节拍模型（beat_this）给出的节拍、强拍时间（秒）。
    beats_mode: 'none' = 从音符推断；'ext' = 强制使用外部节拍；'auto' = 机械速度用音符节拍，真人演奏用 beat_this。"""
    notes = load_notes(midi_path)
    note_beats, regular = track_beats(notes)
    note_beats = fix_tempo_octave(note_beats, notes)

    use_ext = False
    auto_info = {}
    if beats_mode != "none" and beats_ext is not None and len(beats_ext) >= 8:
        if beats_mode == "auto":
            mech, auto_info = is_mechanical_tempo(notes, note_beats, regular)
            use_ext = not mech
        else:
            use_ext = True

    compound = False
    comp_ratio = 1.0
    M_ext = ph_ext = None
    ref_info = {}
    if use_ext:
        beats, M_ext, ph_ext, compound, comp_ratio, ref_info = refine_audio_beats(beats_ext, downbeats_ext, notes)
        ibis = np.diff(beats)
        regular = bool(np.std(ibis) / np.mean(ibis) < 0.06)
        beat_src = "beat_this"
        notes_q = load_notes_with_pedal(midi_path)
    else:
        beats = note_beats
        beat_src = "notes"
        notes_q = notes

    is_comp = bool(compound)
    # v5（TASK-008）：强拍退回音符判断（没有锁定小节）的非复拍子曲子，先统一拍点层级，再做半速修正
    fallback = bool(use_ext and M_ext is None and not is_comp)
    v5 = {}
    if fallback:
        beats, v5["level"] = normalize_beat_level(beats, notes)
        beats = extend_beats(beats, notes)
        beats, v5["half_tempo"] = fix_half_tempo(beats, notes)
        ibis = np.diff(beats)
        regular = bool(np.std(ibis) / np.mean(ibis) < 0.06)

    def _quantize(beats):
        bpm = 60.0 / float(np.median(np.diff(beats)))
        pos_on = to_beat_pos(notes_q[:, 0], beats)
        pos_off = to_beat_pos(notes_q[:, 1], beats)
        on_q = quantize_onsets(pos_on, triplets=triplets, compound=is_comp, expressive=use_ext, bpm=bpm)
        qn = [QNote(o, quantize_dur(o, e, compound=is_comp, expressive=use_ext, bpm=bpm), int(p), int(v))
              for o, e, p, v in zip(on_q, pos_off, notes_q[:, 2], notes_q[:, 3])]
        seen, uniq = set(), []
        for n in qn:                       # 去重（同起点同音高）
            if (n.onset, n.pitch) not in seen:
                seen.add((n.onset, n.pitch))
                uniq.append(n)
        nb = int(max(n.onset for n in uniq)) + 1
        fb = int(np.floor(float(min(n.onset for n in uniq))))
        return uniq, nb, fb, beat_features(uniq, nb), bpm

    qnotes, nbeats, first_beat, feats, bpm = _quantize(beats)
    M, ph, mscores = detect_meter(feats, first_beat)
    meter_src = "notes"
    if use_ext and M_ext is not None:
        M, ph = M_ext, ph_ext
        meter_src = "audio_downbeats"
    elif use_ext and M_ext is None and ref_info.get("dom_m") == 3:
        c3 = max((mscores[(3, p)], p) for p in range(3))
        c4 = max((mscores[(4, p)], p) for p in range(4))
        if c3[0] >= c4[0] * 0.90:
            M, ph = 3, c3[1]
            meter_src = "audio_downbeats+notes"

    # 联合打分消歧 6/8 vs 12/8 与 2/4 vs 4/4（保持强拍相位对齐）
    if use_ext and is_comp and compound != "compound_38" and M == 2:
        ho = _z(feats["harm"]) + _z(feats["onset"])
        q0, q2 = ph % 4, (ph + 2) % 4
        s0, s2 = ho[q0::4], ho[q2::4]
        if len(s0) and len(s2):
            m0, m2 = float(s0.mean()), float(s2.mean())
            if abs(m0 - m2) >= 0.45:
                M = 4
                ph = q0 if m0 >= m2 else q2
                meter_src = "audio_downbeats+notes"
    elif use_ext and not is_comp and M == 2:
        if ref_info.get("subdivided_from_bar") or ref_info.get("purity", 1.0) < 0.85:
            M = 4
            ph = max([ph, (ph + 2) % 4], key=lambda q: mscores[(4, q)] + 0.15 * ((first_beat - q) % 4 == 0))
            meter_src = "audio_downbeats+notes"

    # v5（TASK-008 B4）：退回音符判断时，联合低音/和声/长音落点/起音 + beat_this 强拍（弱证据）逐拍求相位，
    # 允许中途重新对齐（跳变要付代价，需要连续几小节的证据）；有跳变就在跳变处补/删拍点后重新量化一次。
    if fallback:
        for _round in range(2):
            Wv = {"onset": 0.5, "bass": 1.0, "land": 1.2, "harm": 1.0}
            strength = sum(Wv[k] * _z(v) for k, v in feats.items())
            dbf = downbeat_prox_feature(beats, downbeats_ext, nbeats)
            strength = strength + V5_DB_WEIGHT * _z(dbf[:len(strength)])
            if _round == 0 and M in (3, 4):
                # 每小节 3 拍还是 4 拍：用同一条强度序列（含 beat_this 强拍弱证据）比较，判据同 detect_meter
                cm = {}
                for Mc in (3, 4):
                    best = -1e9
                    for q in range(Mc):
                        on = strength[q::Mc]
                        off = np.delete(strength, np.arange(q, len(strength), Mc))
                        best = max(best, (on.mean() - off.mean()) / (strength.std() + 1e-9))
                    cm[Mc] = best
                M_new = 3 if cm[3] > cm[4] * 1.1 else 4
                v5["meter_contrast"] = {str(k): round(float(v), 3) for k, v in cm.items()}
                if M_new != M:
                    v5["meter_changed"] = f"{M}->{M_new}"
                    M = M_new
            n_use = min(len(strength), len(beats))
            st = strength[:n_use].copy()
            if 0 <= first_beat < n_use:
                st[first_beat] += 0.15
            pos, jumps = viterbi_phase(st, M, V5_JUMP_COST)
            if not jumps or _round == 1:
                downs = [b for b in range(n_use) if pos[b] == 0]
                if downs:
                    ph = downs[0] % M
                v5["phase_jumps"] = len(jumps) if _round == 0 else v5.get("phase_jumps", 0)
                v5["phase_jumps_left"] = len(jumps) if _round == 1 else 0
                break
            # 在跳变处补拍（漏拍）或删拍（多拍），使每小节恰好 M 拍
            new_b = [beats[0]]
            for b in range(1, n_use):
                if b in jumps:
                    delta = (pos[b] - (pos[b - 1] + 1)) % M
                    if delta <= M // 2:
                        for j in range(1, delta + 1):
                            new_b.append(beats[b - 1] + j * (beats[b] - beats[b - 1]) / (delta + 1))
                    else:
                        for _ in range(M - delta):
                            if len(new_b) > 1:
                                new_b.pop()
                new_b.append(beats[b])
            new_b.extend(beats[n_use:].tolist())
            beats = extend_beats(np.array(sorted(new_b)), notes)
            v5["phase_jumps"] = len(jumps)
            qnotes, nbeats, first_beat, feats, bpm = _quantize(beats)
        meter_src = meter_src + "+v5phase"

    # 小节线在原音频里的时间（测评用）
    bar_times = [float(beats[b]) for b in range(len(beats)) if (b - ph) % M == 0]
    # 让检测到的强拍落在小节线上，再去掉开头整小节的空白
    shift = Fraction((M - ph) % M)
    first = min(n.onset for n in qnotes)
    shift -= int((first + shift) // M) * M
    fast_38 = bool(use_ext and not is_comp and M == 3 and ref_info.get("subdivided_from_bar") and bpm >= 200.0)
    beat_ql = Fraction(3, 2) if is_comp else (Fraction(1, 2) if fast_38 else Fraction(1))
    for n in qnotes:
        n.onset = (n.onset + shift) * beat_ql
        n.dur = n.dur * beat_ql

    ts_num = 3 * M if is_comp else M
    ts_den = 8 if (is_comp or fast_38) else 4
    time_sig = f"{ts_num}/{ts_den}"
    bar_ql = Fraction(ts_num * 4, ts_den)

    k = detect_key(notes)
    single = is_monophonic(qnotes)
    if not single:
        split_hands(qnotes)

    first_on = min(n.onset for n in qnotes)
    pickup_ql = bar_ql - first_on if (Fraction(0) < first_on < bar_ql and (bar_ql - first_on) <= bar_ql * Fraction(3, 4)) else Fraction(0)
    total = max(n.onset + n.dur for n in qnotes)
    total_len = Fraction(int(np.ceil(float(total / bar_ql)))) * bar_ql

    sc = stream.Score()
    sc.insert(0, metadata.Metadata())
    sc.metadata.title = title or "Transcription"
    sc.metadata.composer = "auto-transcribed (bapu)"
    if single:
        ev = hand_to_events(qnotes, expressive=use_ext, beat_ql=beat_ql, total_len=total_len, bpm=bpm)
        part = build_part(ev, k, time_sig, total_len, choose_clef(ev), "Melody", bpm,
                          beat_ql=beat_ql, bar_ql=bar_ql, pickup_ql=pickup_ql)
        part.insert(0, instrument.Piano())
        sc.insert(0, part)
    else:
        rh = [n for n in qnotes if n.hand == 0]
        lh = [n for n in qnotes if n.hand == 1]
        p1 = build_part(hand_to_events(rh, expressive=use_ext, beat_ql=beat_ql, total_len=total_len, bpm=bpm),
                        k, time_sig, total_len, clef.TrebleClef(), "Piano", bpm,
                        beat_ql=beat_ql, bar_ql=bar_ql, pickup_ql=pickup_ql)
        p2 = build_part(hand_to_events(lh, expressive=use_ext, beat_ql=beat_ql, total_len=total_len, bpm=bpm),
                        k, time_sig, total_len, clef.BassClef(), "",
                        beat_ql=beat_ql, bar_ql=bar_ql, pickup_ql=pickup_ql)
        p1.insert(0, instrument.Piano())
        sc.insert(0, p1)
        sc.insert(0, p2)
        sc.insert(0, layout.StaffGroup([p1, p2], name="Piano", abbreviation="Pno.",
                                       symbol="brace", barTogether=True))
    ana = Analysis(bpm=bpm, beats_per_bar=ts_num if is_comp else M, downbeat_phase=ph,
                   key_name=f"{k.tonic.name} {k.mode}", key_sharps=k.sharps,
                   single_staff=single, beat_regular=regular, time_sig=time_sig,
                   info={"meter_scores": {f"{a}/{b}": round(c, 3) for (a, b), c in mscores.items()},
                         "n_notes": len(qnotes), "n_beats": int(len(beats)),
                         "beat_source": beat_src, "meter_source": meter_src,
                         "compound": is_comp, "comp_ratio": comp_ratio,
                         **({"downbeat_purity": ref_info["purity"]} if "purity" in ref_info else {}),
                         **({"beat_auto_info": auto_info} if auto_info else {}),
                         **({"v5": v5} if v5 else {}),
                         "beat_times": [round(float(b), 3) for b in beats],
                         "bar_times": [round(t, 3) for t in bar_times]})
    return sc, qnotes, ana
