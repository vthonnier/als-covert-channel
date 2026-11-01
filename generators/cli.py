"""Unified CLI launcher for Luminance Code Generators."""

from __future__ import annotations

import argparse
import sys

from generators.registry import get_registry


def main() -> None:
    registry = get_registry()
    available = registry.list_all()

    parser = argparse.ArgumentParser(
        description="Luminance Code Generators - Scientific Experimentation CLI",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List all registered code generators",
    )
    parser.add_argument(
        "--gen",
        dest="generator_id",
        choices=[g.id for g in available],
        help="Selected generator ID",
    )
    parser.add_argument(
        "--code",
        help="Custom code string to encode. If omitted, a random code is generated.",
    )
    parser.add_argument(
        "--new-code",
        action="store_true",
        help="Generate and print a new random code sequence for the selected generator",
    )
    parser.add_argument(
        "--fps",
        type=float,
        help="Playback frame rate in Hz (defaults to generator default)",
    )
    parser.add_argument(
        "--export-gif",
        help="Path to export sequence as animated GIF (e.g. experiment.gif)",
    )
    parser.add_argument(
        "--export-dir",
        help="Directory to dump individual PNG frames",
    )
    parser.add_argument(
        "--mode",
        choices=["fullscreen", "patch"],
        default="fullscreen",
        help="Display mode (fullscreen solid or centered optical patch)",
    )

    args = parser.parse_args()

    if args.list or not args.generator_id:
        print("=" * 68)
        print("  Available Luminance Code Generators")
        print("=" * 68)
        for g in available:
            print(f"  * ID:          {g.id}")
            print(f"    Name:        {g.name}")
            print(f"    Default FPS: {g.default_fps} Hz")
            print(f"    Description: {g.description}")
            print("-" * 68)
        if not args.generator_id:
            sys.exit(0)

    gen = registry.get(args.generator_id)
    if not gen:
        print(f"[!] Generator '{args.generator_id}' not found.")
        sys.exit(1)

    if args.new_code:
        new_code = gen.generate_code()
        print(f"[*] Generated Code for '{gen.name}': {new_code}")
        if not (args.export_gif or args.export_dir):
            sys.exit(0)

    code = args.code or gen.generate_code()
    fps = args.fps or gen.default_fps

    print(f"[*] Rendering with '{gen.name}' (ID: {gen.id})")
    print(f"  * Code: {code}")
    print(f"  * FPS:  {fps} Hz")

    result = gen.generate_frames(code, fps=fps, mode=args.mode)
    print(
        f"[+] Successfully generated {result.frame_count} frames ({result.total_duration_ms} ms)"
    )

    if args.export_gif:
        out = result.export_gif(args.export_gif)
        print(f"[+] Saved GIF: {out.resolve()}")

    if args.export_dir:
        paths = result.export_images(args.export_dir)
        print(f"[+] Exported {len(paths)} PNG frames to: {args.export_dir}")


if __name__ == "__main__":
    main()
