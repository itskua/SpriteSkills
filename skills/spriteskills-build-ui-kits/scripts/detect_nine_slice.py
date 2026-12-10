#!/usr/bin/env python3
"""Auto-detect 9-slice borders on a UI panel/button PNG and emit cutline + stretch previews.

Uses C-accelerated ImageChops differences tracking BOTH mean row/column deltas AND peak
single-pixel deltas so small high-contrast corner ornaments (e.g. brass rivets) and rail
cracks are never diluted by full-row averages.

Requires Pillow (PIL); makes no network calls.
"""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw


def _line_mean_and_peak_diffs(im: Image.Image) -> tuple[list[float], list[float], list[float], list[float]]:
    """Compute C-accelerated (col_means, col_peaks, row_means, row_peaks) between adjacent lines."""
    rgba = im.convert("RGBA")
    w, h = rgba.size

    # Adjacent column diffs: (w-1) x h
    dx = ImageChops.difference(rgba.crop((1, 0, w, h)), rgba.crop((0, 0, w - 1, h)))
    dr, dg, db, da = dx.split()
    dx_mean_rgb = [
        (r + g + b + a) / 4.0
        for r, g, b, a in zip(
            dr.resize((w - 1, 1), Image.Resampling.BOX).tobytes(),
            dg.resize((w - 1, 1), Image.Resampling.BOX).tobytes(),
            db.resize((w - 1, 1), Image.Resampling.BOX).tobytes(),
            da.resize((w - 1, 1), Image.Resampling.BOX).tobytes(),
        )
    ]
    dx_max_ch = ImageChops.lighter(ImageChops.lighter(dr, dg), ImageChops.lighter(db, da))
    dx_bytes = dx_max_ch.tobytes()
    cw = w - 1
    col_peaks = [float(max(dx_bytes[x::cw])) for x in range(cw)]

    # Adjacent row diffs: w x (h-1)
    dy = ImageChops.difference(rgba.crop((0, 1, w, h)), rgba.crop((0, 0, w, h - 1)))
    rr, rg, rb, ra = dy.split()
    dy_mean_rgb = [
        (r + g + b + a) / 4.0
        for r, g, b, a in zip(
            rr.resize((1, h - 1), Image.Resampling.BOX).tobytes(),
            rg.resize((1, h - 1), Image.Resampling.BOX).tobytes(),
            rb.resize((1, h - 1), Image.Resampling.BOX).tobytes(),
            ra.resize((1, h - 1), Image.Resampling.BOX).tobytes(),
        )
    ]
    dy_max_ch = ImageChops.lighter(ImageChops.lighter(rr, rg), ImageChops.lighter(rb, ra))
    dy_bytes = dy_max_ch.tobytes()
    row_peaks = [float(max(dy_bytes[y * w : (y + 1) * w])) for y in range(h - 1)]

    return dx_mean_rgb, col_peaks, dy_mean_rgb, row_peaks


def _find_uniform_span(
    means: list[float],
    peaks: list[float],
    length: int,
    tolerance: float,
    peak_tolerance: float,
) -> tuple[int, int]:
    """Find longest contiguous stretchable span where BOTH mean <= tolerance AND peak <= peak_tolerance."""
    if length < 6:
        return 1, 1

    best_s = length // 3
    best_e = length - (length // 3)
    best_len = 0

    cur_s = -1
    for i, (m, pk) in enumerate(zip(means, peaks)):
        if m <= tolerance and pk <= peak_tolerance:
            if cur_s < 0:
                cur_s = i
        else:
            if cur_s >= 0:
                span_len = i - cur_s + 1
                if span_len > best_len:
                    best_len = span_len
                    best_s = cur_s
                    best_e = i + 1
                cur_s = -1
    if cur_s >= 0:
        span_len = (length - 1) - cur_s + 1
        if span_len > best_len:
            best_len = span_len
            best_s = cur_s
            best_e = length

    if best_len < 2:
        # Fallback: relax peak check slightly if textured rails have micro-grain everywhere
        cur_s = -1
        for i, m in enumerate(means):
            if m <= tolerance:
                if cur_s < 0:
                    cur_s = i
            else:
                if cur_s >= 0:
                    span_len = i - cur_s + 1
                    if span_len > best_len:
                        best_len = span_len
                        best_s = cur_s
                        best_e = i + 1
                    cur_s = -1
        if cur_s >= 0:
            span_len = (length - 1) - cur_s + 1
            if span_len > best_len:
                best_len = span_len
                best_s = cur_s
                best_e = length

    if best_len < 2:
        inset = max(2, min(length // 3, (length - 2) // 2))
        return inset, inset

    left = max(1, min(best_s, length - 3))
    right = max(1, min(length - best_e, length - left - 2))
    return left, right


def render_nine_slice_stretch(
    im: Image.Image,
    left: int,
    top: int,
    right: int,
    bottom: int,
    target_w: int,
    target_h: int,
) -> Image.Image:
    w, h = im.size
    mid_w = max(1, target_w - left - right)
    mid_h = max(1, target_h - top - bottom)
    src_mid_w = max(1, w - left - right)
    src_mid_h = max(1, h - top - bottom)

    out = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
    out.paste(im.crop((0, 0, left, top)), (0, 0))
    out.paste(im.crop((w - right, 0, w, top)), (target_w - right, 0))
    out.paste(im.crop((0, h - bottom, left, h)), (0, target_h - bottom))
    out.paste(im.crop((w - right, h - bottom, w, h)), (target_w - right, target_h - bottom))
    out.paste(im.crop((left, 0, left + src_mid_w, top)).resize((mid_w, top), Image.Resampling.NEAREST), (left, 0))
    out.paste(im.crop((left, h - bottom, left + src_mid_w, h)).resize((mid_w, bottom), Image.Resampling.NEAREST), (left, target_h - bottom))
    out.paste(im.crop((0, top, left, top + src_mid_h)).resize((left, mid_h), Image.Resampling.NEAREST), (0, top))
    out.paste(im.crop((w - right, top, w, top + src_mid_h)).resize((right, mid_h), Image.Resampling.NEAREST), (target_w - right, top))
    out.paste(im.crop((left, top, left + src_mid_w, top + src_mid_h)).resize((mid_w, mid_h), Image.Resampling.NEAREST), (left, top))
    return out


def detect_nine_slice(
    input_path: Path,
    *,
    tolerance: float = 6.0,
    peak_tolerance: float = 55.0,
    symmetric: bool = True,
    preview_out: Path | None = None,
    preview_scale: int = 4,
) -> dict:
    if tolerance < 0:
        raise ValueError("--tolerance must be >= 0.")
    if peak_tolerance < 0:
        raise ValueError("--peak-tolerance must be >= 0.")
    if not 1 <= preview_scale <= 16:
        raise ValueError("--preview-scale must be between 1 and 16.")

    with Image.open(input_path) as raw:
        im = raw.convert("RGBA")
    w, h = im.size
    if w < 6 or h < 6:
        raise ValueError(f"UI component {im.size} is too small for 9-slice (minimum 6x6).")

    warnings: list[str] = []
    bbox = im.getchannel("A").getbbox()
    if not bbox:
        raise ValueError("UI component is completely transparent.")
    if bbox != (0, 0, w, h):
        warnings.append(
            f"Input has transparent outer padding (opaque bbox {list(bbox)} inside {w}x{h}); "
            "trim tightly first for minimal 9-slice border insets."
        )

    col_means, col_peaks, row_means, row_peaks = _line_mean_and_peak_diffs(im)

    left, right = _find_uniform_span(col_means, col_peaks, w, tolerance, peak_tolerance)
    top, bottom = _find_uniform_span(row_means, row_peaks, h, tolerance, peak_tolerance)

    if symmetric:
        h_in = min(max(left, right), (w - 2) // 2)
        v_in = min(max(top, bottom), (h - 2) // 2)
        left = right = max(1, h_in)
        top = bottom = max(1, v_in)

    # Check BOTH mean and localized peak diffs inside the stretchable center span
    mid_col_mean_max = max(col_means[left : max(left + 1, w - right - 1)], default=0.0)
    mid_row_mean_max = max(row_means[top : max(top + 1, h - bottom - 1)], default=0.0)
    mid_col_peak_max = max(col_peaks[left : max(left + 1, w - right - 1)], default=0.0)
    mid_row_peak_max = max(row_peaks[top : max(top + 1, h - bottom - 1)], default=0.0)
    if (
        mid_col_mean_max > tolerance * 2.5
        or mid_row_mean_max > tolerance * 2.5
        or mid_col_peak_max > peak_tolerance
        or mid_row_peak_max > peak_tolerance
    ):
        warnings.append(
            "Detected non-uniform detail inside the stretchable center rails (e.g., cracks or rivets); "
            "inspect the stretched preview for smearing or adjust borders manually."
        )

    preview_info = None
    if preview_out:
        sc = preview_scale
        tw = max(w + 16, int(round(w * 1.7)))
        th = max(h + 8, int(round(h * 1.3)))
        if (w + tw) * sc > 8192 or max(h, th) * sc > 8192:
            sc = max(1, min(8192 // max(1, w + tw), 8192 // max(1, max(h, th))))
        stretched = render_nine_slice_stretch(im, left, top, right, bottom, tw, th)

        orig_z = im.resize((w * sc, h * sc), Image.Resampling.NEAREST)
        draw = ImageDraw.Draw(orig_z)
        draw.line([(left * sc, 0), (left * sc, h * sc)], fill=(255, 0, 200, 255), width=1)
        draw.line([((w - right) * sc, 0), ((w - right) * sc, h * sc)], fill=(255, 0, 200, 255), width=1)
        draw.line([(0, top * sc), (w * sc, top * sc)], fill=(255, 0, 200, 255), width=1)
        draw.line([(0, (h - bottom) * sc), (w * sc, (h - bottom) * sc)], fill=(255, 0, 200, 255), width=1)

        stretch_z = stretched.resize((tw * sc, th * sc), Image.Resampling.NEAREST)
        pad = 16
        canvas = Image.new("RGBA", (orig_z.width + stretch_z.width + pad * 3, max(orig_z.height, stretch_z.height) + pad * 2), (34, 38, 46, 255))
        canvas.alpha_composite(orig_z, (pad, (canvas.height - orig_z.height) // 2))
        canvas.alpha_composite(stretch_z, (orig_z.width + pad * 2, (canvas.height - stretch_z.height) // 2))
        preview_out.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(preview_out, optimize=True)
        preview_info = {"path": str(preview_out), "scale": sc, "size": list(canvas.size)}

    return {
        "source": input_path.name,
        "size": [w, h],
        "nine_slice": {"left": left, "top": top, "right": right, "bottom": bottom},
        "css_border_image_slice": f"{top} {right} {bottom} {left} fill",
        "godot_patch_margins": {
            "patch_margin_left": left,
            "patch_margin_top": top,
            "patch_margin_right": right,
            "patch_margin_bottom": bottom,
        },
        "warnings": warnings,
        "preview": preview_info,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", "--source", dest="input", type=Path, required=True, help="UI panel or button PNG")
    parser.add_argument("--tolerance", type=float, default=6.0, help="Mean RGBA diff tolerance for repeatable rails (default: 6.0)")
    parser.add_argument("--peak-tolerance", type=float, default=55.0, help="Max single-pixel diff tolerance to protect localized rivets/cracks (default: 55.0)")
    parser.add_argument("--asymmetric", action="store_true", help="Allow asymmetric left/right and top/bottom borders")
    parser.add_argument("--preview-out", type=Path, help="Optional cutline + stretched preview PNG")
    parser.add_argument("--preview-scale", type=int, default=4, help="Zoom factor for --preview-out (1-16, default: 4)")
    args = parser.parse_args(argv)

    try:
        report = detect_nine_slice(
            args.input,
            tolerance=args.tolerance,
            peak_tolerance=args.peak_tolerance,
            symmetric=not args.asymmetric,
            preview_out=args.preview_out,
            preview_scale=args.preview_scale,
        )
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{exc}\n")

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
