"""参考速度（ref_bpm）的独立测量工具：只用转写 MIDI 的起音包络自相关，不用 beat_this，也不用 midi2score 的节拍跟踪结果。

用法（在 工作文件 目录下）：
  python -m bapu.ref_tempo runs/v4-test-20261123/L6-03_big_fish/transcribed.mid --prior 70
输出自相关峰（候选速度）以及在先验速度 ±25% 内得分最高的峰。

先验速度来自乐谱速度标记（Rose 合集的乐谱 PDF 第 1 页）或曲目常见速度；
自相关只负责在先验所在的速度层级里给出录音实际的数值，层级（半速/倍速）由乐谱决定。
"""
from __future__ import annotations

import argparse

import numpy as np
import librosa
import pretty_midi
from scipy.ndimage import gaussian_filter1d

FPS = 100


def onset_env(midi_path: str, t_max: float | None = None) -> np.ndarray:
    pm = pretty_midi.PrettyMIDI(midi_path)
    ons = [(n.start, n.velocity, n.pitch) for i in pm.instruments if not i.is_drum for n in i.notes]
    if t_max is not None:
        ons = [o for o in ons if o[0] <= t_max]
    T = max(o[0] for o in ons) + 2.0
    env = np.zeros(int(T * FPS) + 1)
    for s, v, p in ons:
        env[int(round(s * FPS))] += (0.4 + v / 127.0) * (1.5 if p < 55 else 1.0)
    return gaussian_filter1d(env, 1.5)


def candidates(env: np.ndarray, lo_bpm: float = 25.0, hi_bpm: float = 320.0) -> list[tuple[float, float]]:
    ac = librosa.autocorrelate(env - env.mean())
    ac = ac / (ac[0] + 1e-9)
    lags = np.arange(len(ac))
    ok = (lags >= 60.0 * FPS / hi_bpm) & (lags <= 60.0 * FPS / lo_bpm)
    out = []
    for L in lags[ok]:
        if 1 <= L < len(ac) - 1 and ac[L] >= ac[L - 1] and ac[L] >= ac[L + 1] and ac[L] > 0:
            # 抛物线插值求亚帧滞后
            a, b, c = ac[L - 1], ac[L], ac[L + 1]
            den = a - 2 * b + c
            dl = 0.5 * (a - c) / den if abs(den) > 1e-12 else 0.0
            out.append((60.0 * FPS / (L + dl), float(b)))
    return sorted(out, key=lambda x: -x[1])


def measure(midi_path: str, prior: float, t_max: float | None = None, win: float = 1.25) -> dict:
    env = onset_env(midi_path, t_max)
    cands = candidates(env)
    near = [(b, s) for b, s in cands if prior / win <= b <= prior * win]
    if near:
        bpm, score = max(near, key=lambda x: x[1])
        return {"bpm": round(bpm, 1), "ac": round(score, 3), "prior": prior, "found": True,
                "top": [(round(b, 1), round(s, 3)) for b, s in cands[:6]]}
    return {"bpm": prior, "ac": None, "prior": prior, "found": False,
            "top": [(round(b, 1), round(s, 3)) for b, s in cands[:6]]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("midi")
    ap.add_argument("--prior", type=float, required=True)
    ap.add_argument("--tmax", type=float, default=None)
    a = ap.parse_args()
    print(measure(a.midi, a.prior, a.tmax))


if __name__ == "__main__":
    main()
