"""逐项对比两次（或多次）运行的 results.json，列出所有变化的曲目和指标。

用法（在 工作文件 目录下）：
  python -m bapu.compare_runs --old runs/v4-20261123 runs/v4-val-20261125 --new runs/v5-20261201 [--md out.md]
--old 可给多个目录（按曲目合并）。忽略耗时、缓存来源等与结果无关的字段；新增指标（旧版没有的字段）单独计数，不算“变化”。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

SKIP = ("seconds", "transcribe.", "beat_model.", "render_error", "beat_auto_info.", "meter_scores.",
        "v5.", "tempo.", "downbeat.", "comp_meta.")


def load(dirs) -> dict:
    out = {}
    for d in dirs:
        f = Path(d) / "results.json"
        for r in json.loads(f.read_text(encoding="utf-8")):
            out[r["song"]] = r
    return out


def flat(d, p="") -> dict:
    o = {}
    for k, v in d.items():
        if isinstance(v, dict):
            o.update(flat(v, p + k + "."))
        else:
            o[p + k] = v
    return o


def diff(old: dict, new: dict) -> list:
    rows = []
    for s in sorted(new):
        if s not in old:
            rows.append((s, "(新曲目)", None, None))
            continue
        fo, fn = flat(old[s]), flat(new[s])
        for k in sorted(set(fo) | set(fn)):
            if any(x in k for x in SKIP):
                continue
            if k not in fo:          # 新增字段（新指标），不算变化
                continue
            if fo.get(k) != fn.get(k):
                rows.append((s, k, fo.get(k), fn.get(k)))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", nargs="+", required=True)
    ap.add_argument("--new", nargs="+", required=True)
    ap.add_argument("--md", default="")
    ap.add_argument("--audio-only", action="store_true", help="只列 audio.* 字段（完整流程）")
    a = ap.parse_args()
    rows = diff(load(a.old), load(a.new))
    if a.audio_only:
        rows = [r for r in rows if r[1].startswith("audio.") or r[1] == "(新曲目)"]
    lines = ["| 曲目 | 字段 | 旧 | 新 |", "|---|---|---|---|"] + \
            [f"| {s} | {k} | {o} | {n} |" for s, k, o, n in rows]
    songs = sorted({r[0] for r in rows})
    head = f"变化 {len(rows)} 项，涉及 {len(songs)} 首：{', '.join(songs) if songs else '无'}"
    print(head)
    print("\n".join(lines))
    if a.md:
        Path(a.md).write_text(head + "\n\n" + "\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
