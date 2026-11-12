"""`als-beacon` command-line tool.

Examples::

    # Render a 1 % FSK beacon on a real video (plus its reference and sidecar)
    als-beacon embed --id 228 --amp 1 --source experiments/videos/bbb_3min.mp4 \\
        --start 30 --out experiments/videos/generated/fsk_228_bbb.mp4

    # Decode a capture against the sidecar of the video that was played
    als-beacon decode capture.csv --meta experiments/videos/generated/fsk_228_bbb.json

    # Decode one of the first experiments (manual cut, make_id.py layout)
    als-beacon decode experiments/measurements/228_05_1.csv --legacy --amp 0.5 --expect 228

    # Print the frame layout of a parameter set
    als-beacon info --scheme pn --amp 1
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from beacon.analysis import analyze_capture, load_capture_csv
from beacon.protocol import SCHEMES, BeaconConfig


def _config_from_args(args: argparse.Namespace) -> BeaconConfig:
    if getattr(args, "legacy", False):
        return BeaconConfig.legacy(args.amp / 100.0)
    data = {
        "scheme": args.scheme,
        "amplitude": args.amp / 100.0,
        "id_bits": args.bits,
        "checksum": not args.no_checksum,
        "preamble": not args.no_preamble,
        "repeats": args.repeats,
        "slot_s": args.slot,
        "chip_rate": args.chip_rate,
        "pn_length": args.pn_length,
    }
    if args.freqs:
        data["freqs"] = [float(f) for f in args.freqs.split(",")]
    return BeaconConfig.from_dict(data)


def _add_protocol_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--scheme", choices=SCHEMES, default="fsk")
    p.add_argument("--amp", type=float, default=1.0, help="amplitude in %% (linear light)")
    p.add_argument("--bits", type=int, default=8, help="ID bits")
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--slot", type=float, default=20.0, help="FSK slot (s)")
    p.add_argument("--freqs", default=None, help="FSK frequencies, e.g. 0.5,0.8,1.1,1.4")
    p.add_argument("--chip-rate", type=float, default=2.0)
    p.add_argument("--pn-length", type=int, default=15)
    p.add_argument("--no-checksum", action="store_true")
    p.add_argument("--no-preamble", action="store_true")


def cmd_info(args: argparse.Namespace) -> None:
    cfg = _config_from_args(args)
    print(json.dumps(cfg.summary(), indent=2))
    for seg in cfg.segments(args.id if args.id is not None else 0):
        print(f"  {seg.kind:6s} {seg.start:7.2f} -> {seg.end:7.2f} s  "
              f"{'' if seg.index < 0 else f'unit {seg.index} = {seg.value}'}")


def cmd_embed(args: argparse.Namespace) -> None:
    from beacon.embed import embed_beacon_video

    cfg = _config_from_args(args)

    def progress(frac: float, msg: str) -> None:
        sys.stdout.write(f"\r[{frac * 100:5.1f} %] {msg:40s}")
        sys.stdout.flush()

    meta = embed_beacon_video(
        args.out, cfg, args.id, args.source, width=args.width, fps=args.fps,
        source_start_s=args.start, crf=args.crf, dither=args.dither,
        build_reference=not args.no_reference, progress=progress,
    )
    print()
    a = meta["analysis"]
    print(f"[+] {args.out} ({meta['video']['duration_s']} s)")
    print(f"    realized amplitude: {a['realized_amplitude']}  (ratio {a['realized_ratio']})")
    print(f"    content interference: {a['content_interference']}  mean luma: {a['mean_luma']}")


def cmd_decode(args: argparse.Namespace) -> None:
    t, x = load_capture_csv(Path(args.csv).read_text(encoding="utf-8"))
    meta = None
    expected = args.expect
    if args.meta:
        meta = json.loads(Path(args.meta).read_text(encoding="utf-8"))
        cfg = BeaconConfig.from_dict(meta["config"])
        expected = meta["beacon_id"] if expected is None else expected
    else:
        cfg = _config_from_args(args)
    start = None if args.start == "auto" else float(t[0]) + float(args.start)
    res = analyze_capture(t, x, cfg, expected, start, meta)
    if args.json:
        print(json.dumps(res, indent=1))
        return
    print(f"samples: {res['n_samples']}  rate: {res['sample_rate_hz']} Hz  lux mean: {res['lux_mean']}")
    for method in ("known_start", "lock"):
        for fr in res[method]["frames"]:
            units = " ".join(f"{u['value']}({u['ratio']})" for u in fr["units"])
            print(f"[{method:11s}] ID {fr['beacon_id']:>5}  correct={fr['correct']}  "
                  f"checksum={fr['checksum_ok']}  units: {units}")
        if res[method].get("combined"):
            c = res[method]["combined"]
            print(f"[{method:11s}] combined ID {c['beacon_id']} correct={c['correct']}")
    print("calibration:", json.dumps(res["calibration"]))


def main() -> None:
    parser = argparse.ArgumentParser(description="Luminance beacon toolkit")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("info", help="print the frame layout")
    _add_protocol_args(p)
    p.add_argument("--id", type=int, default=None)
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("embed", help="render a beacon video")
    _add_protocol_args(p)
    p.add_argument("--id", type=int, required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--source", default=None, help="source video (default: uniform gray)")
    p.add_argument("--start", type=float, default=0.0, help="start offset in the source (s)")
    p.add_argument("--width", type=int, default=1280)
    p.add_argument("--fps", type=float, default=30.0)
    p.add_argument("--crf", type=int, default=12)
    p.add_argument("--dither", default="block", choices=["block", "static", "random", "none"])
    p.add_argument("--no-reference", action="store_true")
    p.set_defaults(func=cmd_embed)

    p = sub.add_parser("decode", help="decode / analyze a capture CSV")
    _add_protocol_args(p)
    p.add_argument("csv")
    p.add_argument("--meta", help="sidecar JSON of the played video")
    p.add_argument("--legacy", action="store_true", help="layout of make_id.py videos")
    p.add_argument("--expect", type=int, default=None, help="expected ID")
    p.add_argument("--start", default="0",
                   help="beacon start in s after the first sample, or 'auto' (LOCK only)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_decode)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
