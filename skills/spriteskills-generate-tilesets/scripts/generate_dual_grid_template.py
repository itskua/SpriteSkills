#!/usr/bin/env python3
"""Generate a zero-gutter, organic rounded-corner 4x4 15-piece dual-grid visual template PNG.

Pass the generated template as a reference image (--ref / ImagePaths) to Nano Banana 3
so every cell in the 4x4 atlas lands in the exact FRAME_BY_MASK slot with C1-continuous
rounded edges and zero AI cell gutters.

Requires Pillow (PIL); makes no network calls.
"""

import argparse
import json
import math
from pathlib import Path

from PIL import Image

# Canonical 4x4 15-piece dual-grid mapping: index = 4-bit mask (TL=1, TR=2, BL=4, BR=8)
FRAME_BY_MASK = [-1, 15, 8, 9, 0, 11, 14, 7, 13, 4, 1, 10, 3, 2, 5, 6]
COUNTER_SURFACE_CELL = (0, 3)  # Frame 12


def parse_hex(value: str) -> tuple[int, int, int]:
    s = value.strip().lstrip("#")
    if len(s) != 6:
        raise ValueError(f"Expected 6-digit hex color (#RRGGBB), got {value!r}")
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _signed_distance_for_mask(mask: int, u: float, v: float) -> float:
    """Return signed distance inside filled terrain (>0 inside, <0 outside) for u,v in [0,1].

    Uses exact radius-0.5 quarter-circles for outer/inner/diagonal corners and exact 0.5
    half-planes for straight edges, ensuring C1-smooth, pixel-exact joins across all 15 masks.
    """
    tl = bool(mask & 1)
    tr = bool(mask & 2)
    bl = bool(mask & 4)
    br = bool(mask & 8)
    bits = int(tl) + int(tr) + int(bl) + int(br)

    if bits == 4:
        return 1.0  # Full interior tile, inside everywhere.
    if bits == 0:
        return -1.0

    # Single outer corner (quarter-circle of radius 0.5 anchored at filled corner)
    if bits == 1:
        if tl:
            return 0.5 - math.hypot(u, v)
        if tr:
            return 0.5 - math.hypot(1.0 - u, v)
        if bl:
            return 0.5 - math.hypot(u, 1.0 - v)
        return 0.5 - math.hypot(1.0 - u, 1.0 - v)

    # Three filled corners = single empty inner corner (complement of quarter-circle)
    if bits == 3:
        if not tl:
            return math.hypot(u, v) - 0.5
        if not tr:
            return math.hypot(1.0 - u, v) - 0.5
        if not bl:
            return math.hypot(u, 1.0 - v) - 0.5
        return math.hypot(1.0 - u, 1.0 - v) - 0.5

    # Two filled corners: straight edge OR diagonal saddle
    if tl and tr:
        return 0.5 - v
    if bl and br:
        return v - 0.5
    if tl and bl:
        return 0.5 - u
    if tr and br:
        return u - 0.5
    if tl and br:
        return max(0.5 - math.hypot(u, v), 0.5 - math.hypot(1.0 - u, 1.0 - v))
    # tr and bl
    return max(0.5 - math.hypot(1.0 - u, v), 0.5 - math.hypot(u, 1.0 - v))


def generate_dual_grid_template(
    output_path: Path,
    *,
    tile_size: int = 256,
    rim_width: float = 0.14,
    fill_color: tuple[int, int, int] = (115, 189, 85),
    rim_color: tuple[int, int, int] = (34, 72, 28),
    two_surfaces: bool = False,
    counter_color: tuple[int, int, int] = (46, 134, 171),
) -> dict:
    if not 8 <= tile_size <= 1024:
        raise ValueError("--tile-size must be between 8 and 1024.")
    if not 0.0 <= rim_width <= 0.45:
        raise ValueError("--rim-width must be between 0.0 and 0.45.")

    atlas_w = tile_size * 4
    bg_rgba = (*counter_color, 255) if two_surfaces else (0, 0, 0, 0)
    fill_rgba = (*fill_color, 255)
    rim_rgba = (*rim_color, 255)

    atlas = Image.new("RGBA", (atlas_w, atlas_w), bg_rgba)
    dst = atlas.load()

    # Render each of the 15 dual-grid masks into its exact FRAME_BY_MASK cell
    for mask in range(1, 16):
        frame = FRAME_BY_MASK[mask]
        col = frame % 4
        row = frame // 4
        ox = col * tile_size
        oy = row * tile_size

        if mask == 15:
            # Full interior tile: 100% solid interior fill, zero rim, zero gutter
            for y in range(tile_size):
                for x in range(tile_size):
                    dst[ox + x, oy + y] = fill_rgba
            continue

        for y in range(tile_size):
            v = (y + 0.5) / tile_size
            for x in range(tile_size):
                u = (x + 0.5) / tile_size
                d = _signed_distance_for_mask(mask, u, v)
                if d >= 0.0:
                    dst[ox + x, oy + y] = rim_rgba if d < rim_width else fill_rgba
                else:
                    dst[ox + x, oy + y] = bg_rgba

    # Cell (0,3) (frame 12): counter surface in two-surface mode, transparent in single-surface mode
    cx0 = COUNTER_SURFACE_CELL[0] * tile_size
    cy0 = COUNTER_SURFACE_CELL[1] * tile_size
    for y in range(tile_size):
        for x in range(tile_size):
            dst[cx0 + x, cy0 + y] = bg_rgba

    output_path.parent.mkdir(parents=True, exist_ok=True)
    atlas.save(output_path, optimize=True)

    return {
        "output": str(output_path),
        "atlas_size": [atlas_w, atlas_w],
        "tile_size": tile_size,
        "two_surfaces": two_surfaces,
        "rim_width": rim_width,
        "frame_by_mask": FRAME_BY_MASK,
        "interior_cell": [2, 1],
        "counter_surface_cell": list(COUNTER_SURFACE_CELL),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Output template PNG path (default 1024x1024)")
    parser.add_argument("--tile-size", type=int, default=256, help="Pixels per tile cell in template (default: 256 -> 1024x1024)")
    parser.add_argument("--rim-width", type=float, default=0.14, help="Border rim width as fraction of tile size (0.0-0.45)")
    parser.add_argument("--fill-color", default="#73BD55", help="Interior terrain hex color cue (default: #73BD55)")
    parser.add_argument("--rim-color", default="#22481C", help="Outer rim/contour hex color cue (default: #22481C)")
    parser.add_argument("--two-surfaces", action="store_true", help="Fill exterior & cell (0,3) with counter-surface terrain cue")
    parser.add_argument("--counter-color", default="#2E86AB", help="Counter-surface hex color cue when --two-surfaces is set")
    args = parser.parse_args(argv)

    try:
        report = generate_dual_grid_template(
            args.output,
            tile_size=args.tile_size,
            rim_width=args.rim_width,
            fill_color=parse_hex(args.fill_color),
            rim_color=parse_hex(args.rim_color),
            two_surfaces=args.two_surfaces,
            counter_color=parse_hex(args.counter_color),
        )
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{exc}\n")

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
