r"""构建 L7 非 4/4 拍号验证集（4 首：2 首 3/4、1 首 6/8、1 首 12/8，全部为真人钢琴录音、不在 MAESTRO）。

对应 `任务/TASK-008-速度层级与强拍相位.md` §2.C 第 5 条。

每首输出到 test-songs/L7-xx_<名>/：
  - audio.wav（22050Hz 单声道 float32，截取 75 秒；与 L6 一致）
  - meta.json（来源 URL、许可、演奏者、曲名、参考调号/拍号、参考速度 ref_bpm、弱起/rubato/音质、是否与 MAESTRO 重叠）

数据来源全部是 Wikimedia Commons 的自由许可录音（PD / CC0），下载地址写在 meta.json 的
download_url 里，可用本脚本重下。构建时先在本地缓存目录（默认 %TEMP%\l7src）里找同名文件，
找不到才联网下载。

用法（在 工作文件 目录下）：
  python -m bapu.build_l7_set
  python -m bapu.build_l7_set --src D:\临时\l7src --only L7-01
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import av
import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
CLIP_SEC = 75.0
TARGET_SR = 22050
UA = {"User-Agent": "bapu-l7-collect/1.0 (non-commercial research)"}

# 每首：本地缓存文件名、Commons 文件页、直链、许可、曲目信息、参考调号/拍号/速度、音质
SOURCES = [
    dict(
        id="L7-01",
        slug="chopin_waltz_op64_1",
        cache="waltz64_1_olga.flac",
        title="Waltz in D-flat major, Op. 64 No. 1 (Minute Waltz)",
        composer="Frédéric Chopin",
        performer="Olga Gurevich",
        source_page="https://commons.wikimedia.org/wiki/File:Chopin_-_Waltz_No._6_in_D-flat_major,_Op._64,_No._1_%27Minute%27_(Olga_Gurevich).flac",
        download_url="https://upload.wikimedia.org/wikipedia/commons/9/93/Chopin_-_Waltz_No._6_in_D-flat_major%2C_Op._64%2C_No._1_%27Minute%27_%28Olga_Gurevich%29.flac",
        license="Public domain（Musopen「Set Chopin Free」2014，演奏录音授权为 PD）",
        key_sharps=-5,
        key_name="D-flat major",
        ts="3/4",
        ref_bpm=190.0,
        ref_bpm_unit="quarter",
        ref_basis=(
            "拍号 3/4、调号 5♭（D♭ 大调）取自乐谱（Chopin Waltz Op.64 No.1，IMSLP 公有领域版）。"
            "参考速度：全曲 107.4 秒、约 115–140 小节，按 3/4 折算 ♩≈190（录音起音自相关测得 ♩≈215，"
            "取常见演奏速度偏慢一侧；不取自 beat_this）。"
        ),
        pickup=False,
        rubato=True,
        quality="studio",
    ),
    dict(
        id="L7-02",
        slug="chopin_waltz_op64_3",
        cache="waltz64_3_diana.ogg",
        title="Waltz in A-flat major, Op. 64 No. 3",
        composer="Frédéric Chopin",
        performer="Diana Hughes",
        source_page="https://commons.wikimedia.org/wiki/File:Chopin-waltz-in-a-flat-major-op-64-no-3-by-Diana-Hughes.ogg",
        download_url="https://upload.wikimedia.org/wikipedia/commons/9/96/Chopin-waltz-in-a-flat-major-op-64-no-3-by-Diana-Hughes.ogg",
        license="CC0（Musopen 录音，Commons 标注 CC0）",
        key_sharps=-4,
        key_name="A-flat major",
        ts="3/4",
        ref_bpm=180.0,
        ref_bpm_unit="quarter",
        ref_basis=(
            "拍号 3/4、调号 4♭（A♭ 大调）取自乐谱（Chopin Waltz Op.64 No.3，IMSLP 公有领域版）。"
            "参考速度：全曲 184.2 秒，3/4 折算 ♩≈180（录音起音自相关测得 ♩≈185；不取自 beat_this）。"
        ),
        pickup=False,
        rubato=True,
        quality="studio",
    ),
    dict(
        id="L7-03",
        slug="chopin_barcarolle_op60",
        cache="barcarolle_arg.flac",
        title="Barcarolle in F-sharp major, Op. 60",
        composer="Frédéric Chopin",
        performer="Martha Argerich（1962，Deutsche Grammophon）",
        source_page="https://commons.wikimedia.org/wiki/File:Fr%C3%A9d%C3%A9ric_Chopin_-_Barcarolle_in_F-sharp_major,_op._60_(Martha_Argerich,_1962).flac",
        download_url="https://upload.wikimedia.org/wikipedia/commons/f/f6/Fr%C3%A9d%C3%A9ric_Chopin_-_Barcarolle_in_F-sharp_major%2C_op._60_%28Martha_Argerich%2C_1962%29.flac",
        license="Public domain（Commons 标注 PD，1962 DG 录音）",
        key_sharps=6,
        key_name="F-sharp major",
        ts="12/8",
        ref_bpm=114.0,
        ref_bpm_unit="dotted_quarter",
        ref_basis=(
            "拍号 12/8、调号 6♯（F♯ 大调）取自乐谱（Chopin Barcarolle Op.60，IMSLP 公有领域版）；"
            "12/8 按附点四分音符计拍（同 TASK-006 里 Sparkle 的「附点四分≈125 BPM」口径）。"
            "参考速度：全曲 486.5 秒、约 226–240 小节，每小节 4 个附点四分拍，折算 ♩.≈110–118，取 114（不取自 beat_this）。"
        ),
        pickup=False,
        rubato=True,
        quality="historical_analog",
    ),
    dict(
        id="L7-04",
        slug="mendelssohn_gondellied_op30_6",
        cache="gondellied_membeth.ogg",
        title="Lieder ohne Worte Op. 30 No. 6 (Venetianisches Gondellied)",
        composer="Felix Mendelssohn Bartholdy",
        performer="Membeth（2011 自录）",
        source_page="https://commons.wikimedia.org/wiki/File:Mendelssohn.Venetianisches.Gondellied.opus.30.6.ogg",
        download_url="https://upload.wikimedia.org/wikipedia/commons/c/c7/Mendelssohn.Venetianisches.Gondellied.opus.30.6.ogg",
        license="CC0（Commons 标注 CC0，演奏者自录自释）",
        key_sharps=3,
        key_name="F-sharp minor",
        ts="6/8",
        ref_bpm=56.0,
        ref_bpm_unit="dotted_quarter",
        ref_basis=(
            "拍号 6/8、调号 3♯（f♯ 小调）取自 Commons 文件说明（Allegretto tranquillo in F-sharp minor）"
            "与 IMSLP 乐谱。6/8 按附点四分音符计拍。"
            "参考速度：全曲 185.8 秒，低音（和弦低音）周期约 2.14 秒/小节，每小节 2 个附点四分拍，折算 ♩.≈56（不取自 beat_this）。"
        ),
        pickup=False,
        rubato=True,
        quality="room",
    ),
]


def decode_clip(src: str, start_sec: float, dur_sec: float, sr: int = TARGET_SR) -> np.ndarray:
    """用 PyAV 解码任意音频（flac/ogg/wav/m4a），重采样到 sr 单声道 float32，截取 [start, start+dur)。"""
    c = av.open(src)
    rs = av.AudioResampler(format="flt", layout="mono", rate=sr)
    chunks = []
    for frame in c.decode(audio=0):
        for r in rs.resample(frame):
            chunks.append(r.to_ndarray().ravel())
    for r in rs.resample(None):  # flush
        chunks.append(r.to_ndarray().ravel())
    c.close()
    y = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
    n_skip = int(round(start_sec * sr))
    n_take = int(round(dur_sec * sr))
    return np.ascontiguousarray(y[n_skip:n_skip + n_take], dtype=np.float32)


def download(url: str, dst: Path) -> None:
    import requests

    for k in range(4):
        try:
            r = requests.get(url, headers=UA, timeout=120)
            r.raise_for_status()
            dst.write_bytes(r.content)
            return
        except Exception:
            if k == 3:
                raise
            time.sleep(2 ** k)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="构建 L7 非 4/4 拍号验证集")
    ap.add_argument("--src", default=os.path.join(os.environ.get("TEMP", "."), "l7src"),
                    help="本地音频缓存目录（默认 %%TEMP%%\\l7src），缺文件时才联网下载")
    ap.add_argument("--only", nargs="*", default=[], help="只建指定编号，如 L7-01 L7-03")
    a = ap.parse_args(argv)

    src_dir = Path(a.src)
    songs_root = ROOT / "test-songs"
    made = 0
    for s in SOURCES:
        if a.only and s["id"] not in a.only:
            continue
        out = songs_root / f"{s['id']}_{s['slug']}"
        out.mkdir(parents=True, exist_ok=True)
        cache = src_dir / s["cache"]
        if not cache.exists():
            print(f"[{s['id']}] 本地无缓存，下载 {s['cache']} ...", flush=True)
            cache.parent.mkdir(parents=True, exist_ok=True)
            download(s["download_url"], cache)
        print(f"[{s['id']}] {s['title']} <- {cache.name} ...", flush=True)
        y = decode_clip(str(cache), 0.0, CLIP_SEC, TARGET_SR)
        if len(y) < int(CLIP_SEC * TARGET_SR) * 0.99:
            raise RuntimeError(f"{s['id']} 解码后只有 {len(y)/TARGET_SR:.1f} 秒，不足 {CLIP_SEC} 秒")
        sf.write(str(out / "audio.wav"), y, TARGET_SR, format="WAV", subtype="FLOAT")
        meta = {
            "id": s["id"],
            "category": "L7_Meter_Validation",
            "title": s["title"],
            "composer": s["composer"],
            "performer": s["performer"],
            "source_url": s["source_page"],
            "download_url": s["download_url"],
            "license": s["license"],
            "ref_key_sharps": s["key_sharps"],
            "ref_key_name": s["key_name"],
            "ref_ts": s["ts"],
            "ref_bpm": s["ref_bpm"],
            "ref_bpm_unit": s["ref_bpm_unit"],
            "ref_basis": s["ref_basis"],
            "pickup": s["pickup"],
            "rubato": s["rubato"],
            "audio_quality": s["quality"],
            "clip_start": 0.0,
            "clip_end": round(len(y) / TARGET_SR, 2),
            "maestro_overlap": False,
            "collected": "2026-11-26 / 2026-11-28",
            "collector": "lead",
            "note": "L7 只用于最终验证，不得用于调参",
        }
        (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"  OK: {len(y)/TARGET_SR:.1f}s, {y.shape[0]} 采样", flush=True)
        made += 1
    print(f"完成：{made} 首 -> {songs_root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
