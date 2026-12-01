"""v4 / v5 谱面前后对比 PNG：把两版的第 1 页 SVG（verovio 生成）上下排进一个 HTML，用无头 Edge 截图。
渲染方式同前几版成品（verovio SVG → 无头 Edge → PNG）。

用法（在 工作文件 目录下）：
  python -m bapu.compare_png --old runs/v4-val-20261125 --new runs/v5-20261201 --songs L6-03 L6-06 L6-08 --out ../最终成品/v5-20261201
"""
from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def find(run: Path, pre: str) -> Path:
    return next(p for p in run.iterdir() if p.is_dir() and p.name.startswith(pre))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", required=True)
    ap.add_argument("--new", required=True)
    ap.add_argument("--songs", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--old-label", default="v4")
    ap.add_argument("--new-label", default="v5")
    a = ap.parse_args()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    for pre in a.songs:
        do, dn = find(Path(a.old), pre), find(Path(a.new), pre)
        so = (do / "audio_score-p1.svg").read_text(encoding="utf-8")
        sn = (dn / "audio_score-p1.svg").read_text(encoding="utf-8")
        html = out / f"_{dn.name}_compare.html"
        html.write_text(
            "<!doctype html><meta charset='utf-8'><style>body{margin:0;background:#fff;font:20px sans-serif}"
            "h2{margin:8px 16px}div.s svg{width:1400px;height:auto;display:block}</style>"
            f"<h2>{dn.name} — {a.old_label}</h2><div class='s'>{so}</div>"
            f"<h2>{dn.name} — {a.new_label}</h2><div class='s'>{sn}</div>", encoding="utf-8")
        png = out / f"{dn.name}_{a.old_label}_vs_{a.new_label}.png"
        subprocess.run([EDGE, "--headless", "--disable-gpu", "--hide-scrollbars",
                        f"--screenshot={png}", "--window-size=1420,3600", html.as_uri()],
                       check=False, capture_output=True, timeout=120)
        html.unlink(missing_ok=True)
        print(png, png.exists())


if __name__ == "__main__":
    main()
