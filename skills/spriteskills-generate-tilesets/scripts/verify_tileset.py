#!/usr/bin/env python3
"""Verify tileset seam continuity, opacity coverage, gridline borders, and dual-grid test maps offline.

Requires Pillow (PIL); makes no network calls.
"""

import argparse
import json
from pathlib import Path

from PIL import Image

# Canonical 4x4 15-piece dual-grid frame lookup by 4-bit mask (TL=1, TR=2, BL=4, BR=8)
FRAME_BY_MASK = [-1, 15, 8, 9, 0, 11, 14, 7, 13, 4, 1, 10, 3, 2, 5, 6]
COUNTER_SURFACE_CELL = (0, 3)  # Frame 12 (col 0, row 3)
FULL_INTERIOR_CELL = (2, 1)    # Frame 6 (mask 15 -> col 2, row 1)

TEST_MAP = [
    [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [0, 1, 1, 1, 1, 0, 0, 1, 1, 0],
    [0, 1, 1, 1, 1, 1, 0, 1, 1, 0],
    [0, 1, 1, 0, 1, 1, 1, 1, 0, 0],
    [0, 1, 1, 1, 1, 1, 1, 0, 0, 0],
    [0, 0, 1, 1, 1, 0, 0, 0, 1, 0],
    [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
]


def _luma(rgba: tuple[int, int, int, int]) -> float:
    return 0.299 * rgba[0] + 0.587 * rgba[1] + 0.114 * rgba[2]


def edge_diagnostics(tile: Image.Image) -> dict:
    """Measure opposite-edge RGB+alpha wrap deltas, edge/interior opacity, and border gridlines."""
    rgba = tile.convert("RGBA")
    w, h = rgba.size
    px = rgba.load()

    h_diff = 0.0
    v_diff = 0.0
    left_opaque = right_opaque = top_opaque = bottom_opaque = 0

    for y in range(h):
        l = px[0, y]
        r = px[w - 1, y]
        if l[3] >= 128:
            left_opaque += 1
        if r[3] >= 128:
            right_opaque += 1
        # Penalize alpha mismatches heavily (opaque vs transparent is a hard seam!)
        rgb_d = (abs(l[0] - r[0]) + abs(l[1] - r[1]) + abs(l[2] - r[2])) / 3.0
        a_d = abs(l[3] - r[3])
        h_diff += max(rgb_d, float(a_d))

    for x in range(w):
        t = px[x, 0]
        b = px[x, h - 1]
        if t[3] >= 128:
            top_opaque += 1
        if b[3] >= 128:
            bottom_opaque += 1
        rgb_d = (abs(t[0] - b[0]) + abs(t[1] - b[1]) + abs(t[2] - b[2])) / 3.0
        a_d = abs(t[3] - b[3])
        v_diff += max(rgb_d, float(a_d))

    opaque_total = sum(1 for y in range(h) for x in range(w) if px[x, y][3] >= 128)
    interior_coverage = round(opaque_total / max(1, w * h), 4)

    edge_opacity = {
        "left": round(left_opaque / max(1, h), 4),
        "right": round(right_opaque / max(1, h), 4),
        "top": round(top_opaque / max(1, w), 4),
        "bottom": round(bottom_opaque / max(1, w), 4),
    }

    # Penalize 100%-transparent opposite edge pairs unambiguously (255.0 instead of 0.0)
    h_delta = 255.0 if (left_opaque == 0 and right_opaque == 0) else round(h_diff / max(1, h), 2)
    v_delta = 255.0 if (top_opaque == 0 and bottom_opaque == 0) else round(v_diff / max(1, w), 2)

    # Detect 1px OR 2px dark/bright AI border frames by comparing outer rings vs deeper inset interior ring
    border_ring_delta = 0.0
    if w >= 8 and h >= 8 and min(edge_opacity.values()) >= 0.9:
        def _ring_mean(inset: int) -> float:
            vals = (
                [_luma(px[x, inset]) for x in range(inset, w - inset)]
                + [_luma(px[x, h - 1 - inset]) for x in range(inset, w - inset)]
                + [_luma(px[inset, y]) for y in range(inset + 1, h - 1 - inset)]
                + [_luma(px[w - 1 - inset, y]) for y in range(inset + 1, h - 1 - inset)]
            )
            return sum(vals) / max(1, len(vals))

        r0 = _ring_mean(0)
        r1 = _ring_mean(1)
        r2 = _ring_mean(2)
        r3 = _ring_mean(3)
        border_ring_delta = round(max(abs(r0 - r1), abs(r0 - r2), abs(r1 - r3)), 2)

    return {
        "horizontal_edge_delta": h_delta,
        "vertical_edge_delta": v_delta,
        "interior_coverage": interior_coverage,
        "edge_opacity": edge_opacity,
        "border_ring_delta": border_ring_delta,
    }


def edge_delta(tile: Image.Image) -> dict:
    """Backward-compatible wrapper returning horizontal & vertical edge deltas."""
    d = edge_diagnostics(tile)
    return {
        "horizontal_edge_delta": d["horizontal_edge_delta"],
        "vertical_edge_delta": d["vertical_edge_delta"],
    }


def render_wrap_3x3(tile: Image.Image) -> Image.Image:
    w, h = tile.size
    canvas = Image.new("RGBA", (w * 3, h * 3), (0, 0, 0, 0))
    for r in range(3):
        for c in range(3):
            canvas.paste(tile, (c * w, r * h))
    return canvas


def extract_cell(atlas: Image.Image, col: int, row: int, tile_w: int, tile_h: int) -> Image.Image:
    return atlas.crop((col * tile_w, row * tile_h, (col + 1) * tile_w, (row + 1) * tile_h))


def render_dual_grid_test_map(atlas: Image.Image, *, two_surfaces: bool = False) -> Image.Image:
    w, h = atlas.size
    if w % 4 != 0 or h % 4 != 0:
        raise ValueError(f"Dual-grid 4x4 atlas dimensions {atlas.size} must be divisible by 4.")
    tw, th = w // 4, h // 4
    rows = len(TEST_MAP)
    cols = len(TEST_MAP[0])
    canvas = Image.new("RGBA", ((cols + 1) * tw, (rows + 1) * th), (34, 38, 46, 255))

    def filled(cx: int, cy: int) -> bool:
        return 0 <= cx < cols and 0 <= cy < rows and TEST_MAP[cy][cx] == 1

    if two_surfaces:
        base_tile = extract_cell(atlas, COUNTER_SURFACE_CELL[0], COUNTER_SURFACE_CELL[1], tw, th)
        for y in range(rows + 1):
            for x in range(cols + 1):
                canvas.alpha_composite(base_tile, (x * tw, y * th))

    for y in range(rows + 1):
        for x in range(cols + 1):
            mask = 0
            if filled(x - 1, y - 1):
                mask |= 1
            if filled(x, y - 1):
                mask |= 2
            if filled(x - 1, y):
                mask |= 4
            if filled(x, y):
                mask |= 8
            frame = FRAME_BY_MASK[mask]
            if frame < 0:
                continue
            cell = extract_cell(atlas, frame % 4, frame // 4, tw, th)
            canvas.alpha_composite(cell, (x * tw, y * th))

    return canvas


def verify_tileset(
    input_path: Path,
    output_dir: Path,
    *,
    mode: str = "dual-grid",
    two_surfaces: bool = False,
    warn_threshold: float = 18.0,
    preview_scale: int | None = None,
) -> dict:
    if preview_scale is not None and not 1 <= preview_scale <= 16:
        raise ValueError("--preview-scale must be between 1 and 16.")
    with Image.open(input_path) as raw:
        atlas = raw.convert("RGBA")

    output_dir.mkdir(parents=True, exist_ok=True)
    outputs: dict[str, str] = {}
    warnings: list[str] = []
    empty_cells: list[list[int]] = []

    if mode == "dual-grid":
        if atlas.width % 4 != 0 or atlas.height % 4 != 0:
            raise ValueError(f"Dual-grid 4x4 atlas dimensions {atlas.size} must be divisible by 4.")
        tw, th = atlas.width // 4, atlas.height // 4
        scale = preview_scale if preview_scale is not None else (4 if max(tw, th) <= 32 else (2 if max(tw, th) <= 64 else 1))
        interior = extract_cell(atlas, FULL_INTERIOR_CELL[0], FULL_INTERIOR_CELL[1], tw, th)

        # Verify all 15 FRAME_BY_MASK cells contain opaque pixels
        for mask in range(1, 16):
            frame = FRAME_BY_MASK[mask]
            col, row = frame % 4, frame // 4
            cell = extract_cell(atlas, col, row, tw, th)
            if not cell.getchannel("A").point(lambda a: 255 if a >= 128 else 0).getbbox():
                empty_cells.append([col, row])
        if empty_cells:
            warnings.append(f"Empty dual-grid cell(s) detected at [col,row]: {empty_cells}.")

        if two_surfaces:
            counter = extract_cell(atlas, COUNTER_SURFACE_CELL[0], COUNTER_SURFACE_CELL[1], tw, th)
            c_diag = edge_diagnostics(counter)
            if c_diag["interior_coverage"] < 0.95:
                warnings.append(
                    f"Two-surface counter-terrain cell (0,3) has low opacity coverage ({c_diag['interior_coverage']:.2%})."
                )

        preview = render_dual_grid_test_map(atlas, two_surfaces=two_surfaces)
        if scale > 1:
            preview = preview.resize((preview.width * scale, preview.height * scale), Image.Resampling.NEAREST)
        preview.save(output_dir / "dual_grid_preview.png", optimize=True)
        outputs["dual_grid_preview"] = "dual_grid_preview.png"
        tile_size = [tw, th]
    elif mode == "seamless":
        interior = atlas
        tile_size = list(atlas.size)
        scale = preview_scale if preview_scale is not None else (4 if max(tile_size) <= 32 else (2 if max(tile_size) <= 64 else 1))
    else:
        raise ValueError(f"Unknown mode: {mode!r}")

    wrap = render_wrap_3x3(interior)
    if scale > 1:
        wrap = wrap.resize((wrap.width * scale, wrap.height * scale), Image.Resampling.NEAREST)
    wrap.save(output_dir / "wrap_3x3.png", optimize=True)
    outputs["wrap_3x3"] = "wrap_3x3.png"

    diag = edge_diagnostics(interior)

    if diag["interior_coverage"] < 0.95:
        warnings.append(
            f"Full interior tile coverage is only {diag['interior_coverage']:.1%} (expected >= 95%); "
            "the interior tile has transparent gaps or gutters."
        )
    for side, ratio in diag["edge_opacity"].items():
        if ratio < 1.0:
            warnings.append(
                f"Interior tile {side} edge is only {ratio:.1%} opaque (transparent gap/gutter causes visible cracks)."
            )
    if diag["horizontal_edge_delta"] > warn_threshold:
        warnings.append(
            f"Left/right interior edge delta ({diag['horizontal_edge_delta']}) exceeds {warn_threshold}; "
            "inspect wrap_3x3.png for horizontal seams."
        )
    if diag["vertical_edge_delta"] > warn_threshold:
        warnings.append(
            f"Top/bottom interior edge delta ({diag['vertical_edge_delta']}) exceeds {warn_threshold}; "
            "inspect wrap_3x3.png for vertical seams."
        )
    if diag["border_ring_delta"] > 22.0:
        warnings.append(
            f"Detected a sharp 1px outer border/gridline around interior tile (border_ring_delta={diag['border_ring_delta']}); "
            "strip cell borders with pixelize_sprite.py --grid-cells 4x4 --cell-inset N."
        )

    report = {
        "source": input_path.name,
        "mode": mode,
        "two_surfaces": two_surfaces,
        "atlas_size": list(atlas.size),
        "tile_size": tile_size,
        "preview_scale": scale,
        **diag,
        "empty_cells": empty_cells,
        "warn_threshold": warn_threshold,
        "passes_tileset_gate": len(warnings) == 0,
        "warnings": warnings,
        "outputs": outputs,
    }
    (output_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", "--source", dest="input", type=Path, required=True, help="Tileset atlas or seamless texture PNG")
    parser.add_argument("--output-dir", type=Path, required=True, help="Directory for verification previews and report.json")
    parser.add_argument("--mode", choices=("dual-grid", "seamless"), default="dual-grid")
    parser.add_argument("--two-surfaces", action="store_true", help="Render cell (0,3) as base layer for two-surface dual-grid")
    parser.add_argument("--warn-threshold", type=float, default=18.0, help="Mean RGB/alpha edge-delta warning threshold")
    parser.add_argument("--preview-scale", type=int, default=None, help="Integer NEAREST zoom factor for wrap & dual-grid previews")
    args = parser.parse_args(argv)

    try:
        report = verify_tileset(
            args.input,
            args.output_dir,
            mode=args.mode,
            two_surfaces=args.two_surfaces,
            warn_threshold=args.warn_threshold,
            preview_scale=args.preview_scale,
        )
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{exc}\n")

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
