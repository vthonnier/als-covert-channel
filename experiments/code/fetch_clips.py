"""Fetch freely licensed films and cut test clips with contrasting content.

The beacon has only been tested on the first 3 minutes of Big Buck Bunny. To
know whether a result holds on *other* footage, this script downloads Blender
open movies (Creative Commons Attribution, credits in ``experiments/videos/CLIPS.md``)
and cuts one 3-minute clip per content profile, chosen automatically from the
luminance of the whole film:

- ``bright``  : highest mean light (most lux, best case for the beacon)
- ``dark``    : lowest mean light that is not black (worst case: the beacon is
  a gain, so a dark scene carries little of it)
- ``fastcut`` : most scene cuts per minute (largest content interference)
- ``static``  : fewest cuts and least luminance change in the beacon band
  (closest to a still ad panel)

Each profile is taken from a different film when possible. Usage (on the PC
that runs the web app, from the repo root)::

    uv run python experiments/code/fetch_clips.py            # download + cut
    uv run python experiments/code/fetch_clips.py --dry-run  # only print the choice
    uv run python experiments/code/fetch_clips.py --input my_film.mp4  # use local files
    uv run python experiments/code/fetch_clips.py --bbb-3min  # restore bbb_3min.mp4 from git history

Downloads go to ``experiments/videos/_sources/`` (ignored by git, ~2 GB);
clips (720p, H.264, no audio) to ``experiments/videos/clip_<profile>_<film>.mp4``.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
VIDEOS = ROOT / "experiments" / "videos"
SOURCES = VIDEOS / "_sources"

# Blender open movies, CC BY (3.0 / 4.0). Several candidate URLs per film:
# the first that answers is used.
FILMS = {
    "tears_of_steel": {
        "title": "Tears of Steel (2012), (c) Blender Foundation | mango.blender.org, CC BY 3.0",
        "urls": [
            "https://download.blender.org/demo/movies/ToS/tears_of_steel_720p.mov",
            "https://download.blender.org/demo/movies/ToS/tears_of_steel_1080p.webm",
        ],
    },
    "sintel": {
        "title": "Sintel (2010), (c) Blender Foundation | durian.blender.org, CC BY 3.0",
        "urls": [
            "https://download.blender.org/durian/movies/Sintel.2010.720p.mkv.zip",
            "https://download.blender.org/durian/movies/Sintel.2010.720p.mkv",
            "https://download.blender.org/durian/movies/sintel-1280-surround.mp4",
        ],
    },
    "big_buck_bunny": {
        "title": "Big Buck Bunny (2008), (c) Blender Foundation | bigbuckbunny.org, CC BY 3.0",
        "urls": [
            "https://download.blender.org/peach/bigbuckbunny_movies/big_buck_bunny_720p_h264.mov.zip",
            "https://download.blender.org/peach/bigbuckbunny_movies/big_buck_bunny_720p_h264.mov",
            "https://download.blender.org/peach/bigbuckbunny_movies/BigBuckBunny_640x360.m4v",
        ],
    },
    "elephants_dream": {
        "title": "Elephants Dream (2006), (c) Blender Foundation | orange.blender.org, CC BY 2.5",
        "urls": [
            "https://download.blender.org/ED/ED_1024.avi",
            "https://archive.org/download/ElephantsDream/ed_1024_512kb.mp4",
        ],
    },
}

CLIP_S = 180.0  # clip length (s): fits a 113 s frame plus margin, or 3 × 28.5 s
ANALYSIS_FPS = 5.0
SKIP_HEAD = 0.06  # skip opening titles (fraction of the film)
SKIP_TAIL = 0.10  # and end credits
LIN = (np.arange(256) / 255.0) ** 2.2


def ffmpeg() -> str:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        exe = shutil.which("ffmpeg")
        if not exe:
            sys.exit("ffmpeg not found (pip install imageio-ffmpeg)")
        return exe


def unzip(path: Path, name: str) -> Path:
    """Extract the largest file of a .zip (some films are only served zipped)."""
    import zipfile

    with zipfile.ZipFile(path) as z:
        info = max(z.infolist(), key=lambda i: i.file_size)
        dest = SOURCES / f"{name}{Path(info.filename).suffix}"
        if not (dest.exists() and dest.stat().st_size == info.file_size):
            with z.open(info) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
    return dest


def download(name: str, film: dict) -> Path | None:
    SOURCES.mkdir(parents=True, exist_ok=True)
    for f in SOURCES.glob(f"{name}.*"):  # already downloaded (or unzipped) earlier
        if f.suffix.lower() not in (".zip", ".part") and f.stat().st_size > 10_000_000:
            return f
    for url in film["urls"]:
        suffix = ".zip" if url.endswith(".zip") else Path(url).suffix
        dest = SOURCES / f"{name}{suffix}"
        if dest.exists() and dest.stat().st_size > 10_000_000:
            return unzip(dest, name) if suffix == ".zip" else dest
        print(f"  {url}")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (research clip fetcher)"})
            with urllib.request.urlopen(req, timeout=60) as r, open(dest.with_suffix(".part"), "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                while chunk := r.read(1 << 20):
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        print(f"\r    {done / 1e6:.0f}/{total / 1e6:.0f} MB", end="", flush=True)
            print()
            dest.with_suffix(".part").replace(dest)
            return unzip(dest, name) if suffix == ".zip" else dest
        except Exception as exc:  # noqa: BLE001 - try the next mirror
            print(f"    failed: {exc}")
    return None


def analyse(path: Path) -> dict:
    """Per-frame mean linear luma and frame-difference score at ANALYSIS_FPS."""
    cmd = [ffmpeg(), "-v", "error", "-i", str(path), "-vf", f"fps={ANALYSIS_FPS},scale=64:36:flags=area",
           "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, 36 * 64)
    luma = LIN[frames].mean(axis=1)
    diff = np.r_[0.0, np.abs(np.diff(frames.astype(np.int16), axis=0)).mean(axis=1)]
    local = np.convolve(diff, np.ones(9) / 9, mode="same")
    cut = (diff > 20) & (diff > 3 * local)
    return {"luma": luma, "cut": cut}


def windows(a: dict) -> list[dict]:
    """Score every CLIP_S window (5 s steps) of one film."""
    n = a["luma"].size
    w = int(CLIP_S * ANALYSIS_FPS)
    lo, hi = int(SKIP_HEAD * n), int((1 - SKIP_TAIL) * n) - w
    out = []
    for s in range(lo, max(lo, hi) + 1, int(5 * ANALYSIS_FPS)):
        L = a["luma"][s:s + w]
        if L.size < w:
            break
        # luminance change in the beacon band (0.2-2.5 Hz), relative to the mean
        X = np.fft.rfft(L - L.mean())
        f = np.fft.rfftfreq(L.size, 1 / ANALYSIS_FPS)
        X[(f < 0.2) | (f > 2.5)] = 0
        inband = float(np.std(np.fft.irfft(X, L.size)) / max(L.mean(), 1e-4))
        out.append({"start_s": s / ANALYSIS_FPS, "mean_luma": float(L.mean()),
                    "black_frac": float(np.mean(L < 0.01)),
                    "cuts_per_min": float(a["cut"][s:s + w].sum() / (CLIP_S / 60)),
                    "inband_pct": 100 * inband})
    return out


PROFILES = {
    # profile: (score to maximise, filter)
    "bright": (lambda w: w["mean_luma"], lambda w: True),
    "dark": (lambda w: -w["mean_luma"], lambda w: w["mean_luma"] > 0.03 and w["black_frac"] < 0.05),
    "fastcut": (lambda w: w["cuts_per_min"], lambda w: w["mean_luma"] > 0.05),
    "static": (lambda w: -(w["cuts_per_min"] + 2 * w["inband_pct"]), lambda w: w["mean_luma"] > 0.08),
}


def choose(per_film: dict[str, list[dict]]) -> dict[str, tuple[str, dict]]:
    """Best window per profile, preferring a film not used yet."""
    chosen: dict[str, tuple[str, dict]] = {}
    used: set[str] = set()
    for prof, (score, ok) in PROFILES.items():
        cands = [(score(w), film, w) for film, ws in per_film.items() for w in ws if ok(w)]
        if not cands:
            continue
        cands.sort(key=lambda c: c[0], reverse=True)
        fresh = [c for c in cands if c[1] not in used]
        _, film, w = (fresh or cands)[0]
        chosen[prof] = (film, w)
        used.add(film)
    return chosen


def cut(src: Path, start: float, dest: Path) -> None:
    cmd = [ffmpeg(), "-y", "-v", "error", "-ss", f"{start:.2f}", "-i", str(src), "-t", f"{CLIP_S:.0f}",
           "-an", "-vf", "scale=-2:720,fps=30", "-c:v", "libx264", "-crf", "16", "-preset", "medium",
           "-pix_fmt", "yuv420p", str(dest)]
    subprocess.run(cmd, check=True)


# bbb_3min.mp4 (first 3 min of Big Buck Bunny, 1080p60) was tracked in git until
# 2026-12-10. Every Big Buck Bunny trial before that date was recorded with it, and
# the content-aware decoder needs the exact frames, so it is restored from history.
BBB_3MIN = "bbb_3min.mp4"
BBB_3MIN_COMMIT = "57d1e74ac1dbedcfabb77bff39d7e07216f58597"


def restore_bbb_3min() -> None:
    dest = VIDEOS / BBB_3MIN
    if dest.exists():
        print(f"{dest} already there")
        return
    blob = subprocess.run(["git", "-C", str(ROOT), "show", f"{BBB_3MIN_COMMIT}:experiments/videos/{BBB_3MIN}"],
                          check=True, capture_output=True).stdout
    dest.write_bytes(blob)
    print(f"restored {dest} from git history ({len(blob) / 1e6:.0f} MB)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", action="append", default=[], help="local film(s) instead of downloading")
    ap.add_argument("--films", default=",".join(FILMS), help="films to download (comma-separated)")
    ap.add_argument("--dry-run", action="store_true", help="analyse and print, do not cut")
    ap.add_argument("--bbb-3min", action="store_true",
                    help=f"only restore {BBB_3MIN} (used by the early real-video runs) and exit")
    args = ap.parse_args()

    if args.bbb_3min:
        restore_bbb_3min()
        return

    sources: dict[str, Path] = {}
    titles: dict[str, str] = {}
    for p in args.input:
        sources[Path(p).stem] = Path(p)
        titles[Path(p).stem] = Path(p).name
    if not args.input:
        for name in [f for f in args.films.split(",") if f]:
            print(f"[{name}] downloading")
            path = download(name, FILMS[name])
            if path is None:
                print(f"[{name}] no mirror answered: download it by hand into {SOURCES}/ and rerun")
                continue
            sources[name] = path
            titles[name] = FILMS[name]["title"]
    if not sources:
        sys.exit("no source film")

    per_film = {}
    for name, path in sources.items():
        print(f"[{name}] analysing {path.name}")
        per_film[name] = windows(analyse(path))
    chosen = choose(per_film)

    lines = ["# Test clips (generated by experiments/code/fetch_clips.py)", "",
             "| Clip | Film | Start | Mean linear luma | Cuts/min | In-band luma change |",
             "|---|---|---|---|---|---|"]
    for prof, (film, w) in chosen.items():
        dest = VIDEOS / f"clip_{prof}_{film}.mp4"
        print(f"{prof:8s} {film:16s} @ {w['start_s']:6.0f} s  luma {w['mean_luma']:.3f}  "
              f"cuts/min {w['cuts_per_min']:.1f}  in-band {w['inband_pct']:.1f} %  -> {dest.name}")
        lines.append(f"| `{dest.name}` | {film} | {w['start_s']:.0f} s | {w['mean_luma']:.3f} | "
                     f"{w['cuts_per_min']:.1f} | {w['inband_pct']:.1f} % |")
        if not args.dry_run:
            cut(sources[film], w["start_s"], dest)
    lines += ["", "## Credits", ""] + [f"- {titles[f]}" for f in sorted({f for f, _ in chosen.values()})]
    if not args.dry_run:
        (VIDEOS / "CLIPS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (VIDEOS / "_sources" / "clips.json").parent.mkdir(parents=True, exist_ok=True)
        (VIDEOS / "_sources" / "clips.json").write_text(
            json.dumps({p: {"film": f, **w} for p, (f, w) in chosen.items()}, indent=1))
        print(f"wrote {VIDEOS / 'CLIPS.md'}")


if __name__ == "__main__":
    main()
