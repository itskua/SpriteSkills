#!/usr/bin/env python3
"""Assemble 2D animation frames into an aligned horizontal spritesheet, WebP, GIF, and JSON manifest.

Supports slicing a generated strip/grid sheet OR combining individual frame PNGs.
With --pixelize, locks ALL frames onto one consensus virtual pixel pitch and one shared
flat opponent-color palette. Supports --anchor-x body-lock (cross-correlation torso lock
for asymmetric attacks/walks) and cluster-guarded 1px temporal deflickering.

Requires Pillow (PIL); makes no network calls.
"""

import argparse
import hashlib
import json
import os
import sys
from collections import deque
from pathlib import Path

from PIL import Image


def _import_pixelize():
    candidates = [
        Path(__file__).resolve().parents[2] / "spriteskills-polish-sprites" / "scripts",
        Path(__file__).resolve().parent,
    ]
    env_dir = os.environ.get("SPRITESKILLS_SCRIPTS_DIR")
    if env_dir:
        candidates.insert(0, Path(env_dir))
    for d in candidates:
        if d.is_dir() and (d / "pixelize_sprite.py").is_file():
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))
            import pixelize_sprite as ps
            return ps
    raise RuntimeError(
        "Could not locate pixelize_sprite.py. Install the sibling 'spriteskills-polish-sprites' "
        "skill alongside this skill, or set SPRITESKILLS_SCRIPTS_DIR to its scripts/ directory."
    )


def sha12_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def flat_data(image: Image.Image) -> list:
    return list(image.get_flattened_data() if hasattr(image, "get_flattened_data") else image.getdata())


def validate_safe_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("--name cannot be empty.")
    if any(ch in cleaned for ch in ("/", "\\", "\x00")) or cleaned in (".", "..") or ".." in cleaned:
        raise ValueError(f"Unsafe --name {name!r}: path separators and '..' are forbidden.")
    return cleaned


def safe_output_path(output_dir: Path, filename: str) -> Path:
    base = output_dir.resolve()
    target = (output_dir / filename).resolve()
    if not target.is_relative_to(base):
        raise ValueError(f"Output path {filename!r} escapes output directory.")
    return target


def trim_frame(frame: Image.Image, alpha_threshold: int = 1) -> Image.Image:
    mask = frame.getchannel("A").point(lambda a: 255 if a >= alpha_threshold else 0)
    bbox = mask.getbbox()
    return frame.crop(bbox) if bbox else frame


def slice_grid_frames(
    sheet: Image.Image,
    cols: int,
    rows: int,
    *,
    inset: int = 0,
    max_frames: int | None = None,
    alpha_threshold: int = 1,
) -> list[Image.Image]:
    if cols < 1 or rows < 1:
        raise ValueError("--cols and --rows must be positive integers.")
    if inset < 0:
        raise ValueError("--inset must be >= 0.")
    w, h = sheet.size
    # Use uniform floor cell dimensions to avoid [33, 34, 33] 1px jitter on non-divisible sheets
    cw = w // cols
    ch = h // rows
    if cw - 2 * inset < 1 or ch - 2 * inset < 1:
        raise ValueError("Inset exceeds cell dimensions.")

    frames: list[Image.Image] = []
    for r in range(rows):
        for c in range(cols):
            x0 = c * cw + inset
            y0 = r * ch + inset
            x1 = x0 + cw - 2 * inset
            y1 = y0 + ch - 2 * inset
            cell = sheet.crop((x0, y0, x1, y1))
            if cell.getchannel("A").point(lambda a: 255 if a >= alpha_threshold else 0).getbbox():
                frames.append(cell)
            if max_frames and len(frames) >= max_frames:
                return frames
    return frames


def _best_body_lock_dx(ref_mask: list[int], rw: int, rh: int, cur_mask: list[int], cw: int, ch: int, align: str) -> int:
    """Find integer X offset placing cur_mask over ref_mask to maximize opaque silhouette overlap."""
    # Vertically align cur against ref using the chosen vertical anchor
    if align == "bottom":
        y_off = rh - ch
    elif align == "top":
        y_off = 0
    else:
        y_off = (rh - ch) // 2

    best_dx = (rw - cw) // 2
    best_overlap = -1
    # Search across all horizontal positions where silhouettes overlap
    for dx in range(-cw + 1, rw):
        overlap = 0
        for cy in range(ch):
            ry = cy + y_off
            if ry < 0 or ry >= rh:
                continue
            r_row = ry * rw
            c_row = cy * cw
            x_start = max(0, -dx)
            x_end = min(cw, rw - dx)
            for cx in range(x_start, x_end):
                if cur_mask[c_row + cx] and ref_mask[r_row + dx + cx]:
                    overlap += 1
        # Tie-break toward centering
        if overlap > best_overlap or (
            overlap == best_overlap and abs(dx - (rw - cw) // 2) < abs(best_dx - (rw - cw) // 2)
        ):
            best_overlap = overlap
            best_dx = dx
    return best_dx


def align_frames(
    frames: list[Image.Image],
    *,
    trim: bool = True,
    alpha_threshold: int = 1,
    align: str = "bottom",
    anchor_x: str = "center",
    padding: int = 0,
    target_size: tuple[int, int] | None = None,
) -> list[Image.Image]:
    if not frames:
        raise ValueError("No non-empty animation frames found.")
    if padding < 0:
        raise ValueError("--padding must be >= 0.")

    processed = [
        trim_frame(f.convert("RGBA"), alpha_threshold=alpha_threshold) if (trim and anchor_x != "cell") else f.convert("RGBA")
        for f in frames
    ]

    if anchor_x == "body-lock" and len(processed) > 1:
        # Lock every frame horizontally onto Frame 0's opaque body silhouette (eliminates attack/swing torso jitter!)
        ref = processed[0]
        rw, rh = ref.size
        ref_mask = [1 if a >= alpha_threshold else 0 for a in flat_data(ref.getchannel("A"))]
        offsets_x = [0]
        for f in processed[1:]:
            cmask = [1 if a >= alpha_threshold else 0 for a in flat_data(f.getchannel("A"))]
            offsets_x.append(_best_body_lock_dx(ref_mask, rw, rh, cmask, f.width, f.height, align))

        min_x = min(offsets_x)
        max_x = max(ox + f.width for ox, f in zip(offsets_x, processed))
        union_w = max_x - min_x
        max_h = max(f.height for f in processed)

        cw, ch = target_size if target_size else (union_w + padding * 2, max_h + padding * 2)
        if union_w > cw or max_h > ch:
            raise ValueError(f"Body-locked animation bounds {(union_w, max_h)} exceed target canvas {(cw, ch)}.")
        extra_x = (cw - union_w) // 2 - min_x

        aligned: list[Image.Image] = []
        for f, ox in zip(processed, offsets_x):
            canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            x = ox + extra_x
            if align == "bottom":
                y = ch - padding - f.height
            elif align == "top":
                y = padding
            else:
                y = (ch - f.height) // 2
            canvas.paste(f, (x, max(0, y)))
            aligned.append(canvas)
        return aligned

    if target_size:
        cw, ch = target_size
    else:
        cw = max(f.width for f in processed) + padding * 2
        ch = max(f.height for f in processed) + padding * 2

    aligned = []
    for f in processed:
        if f.width > cw or f.height > ch:
            raise ValueError(f"Frame size {f.size} exceeds target canvas {(cw, ch)}.")
        canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        if anchor_x == "left":
            x = padding
        elif anchor_x == "right":
            x = cw - padding - f.width
        else:
            # 'center' or 'cell' (untrimmed cells share identical size so centering preserves cell coords)
            x = (cw - f.width) // 2

        if align == "bottom":
            y = ch - padding - f.height
        elif align == "top":
            y = padding
        else:
            y = (ch - f.height) // 2
        canvas.paste(f, (max(0, x), max(0, y)))
        aligned.append(canvas)
    return aligned


def deflicker_frames(
    frames: list[Image.Image],
    *,
    loop: bool = True,
    max_blob: int = 1,
    allow_alpha: bool = False,
) -> tuple[list[Image.Image], int]:
    """Safely fix ONLY spatially isolated, non-moving 1-frame flicker specks (cluster area <= max_blob).

    Guards against destroying real motion:
    1. Alpha guard: never changes alpha unless allow_alpha=True.
    2. Cluster-size guard: ignores connected motion blobs larger than max_blob pixels.
    3. Spatial outlier guard: prev[x,y] must match >=2 cardinal neighbors in curr AND curr[x,y]
       must match <=1 cardinal neighbor in curr (prevents stamping cheek freckles or chipping outlines).
    4. Moving-feature guard: skips pixels whose color appears anywhere in the 3x3 neighborhood of
       prev or next (prevents erasing bobbing 1x1 eyes or moving highlights!).
    """
    n = len(frames)
    if n < 3 or max_blob < 1:
        return [f.copy() for f in frames], 0

    w, h = frames[0].size
    src_data = [flat_data(f) for f in frames]
    out_frames: list[Image.Image] = []
    fixed_total = 0

    def _color_in_3x3(buf: list, cx: int, cy: int, color) -> bool:
        for ny in range(max(0, cy - 1), min(h, cy + 2)):
            roff = ny * w
            for nx in range(max(0, cx - 1), min(w, cx + 2)):
                if buf[roff + nx] == color:
                    return True
        return False

    for i in range(n):
        if not loop and (i == 0 or i == n - 1):
            out_frames.append(frames[i].copy())
            continue
        prev_px = src_data[(i - 1) % n]
        curr_px = src_data[i]
        next_px = src_data[(i + 1) % n]

        diff_mask = bytearray(w * h)
        for y in range(h):
            row_off = y * w
            for x in range(w):
                idx = row_off + x
                if prev_px[idx] == next_px[idx] and curr_px[idx] != prev_px[idx]:
                    if not allow_alpha and not (prev_px[idx][3] == 255 and curr_px[idx][3] == 255):
                        continue
                    # Moving-feature guard: if curr color is present nearby in prev or next, it is a moving 1px feature (e.g. bobbing eye)!
                    if _color_in_3x3(prev_px, x, y, curr_px[idx]) or _color_in_3x3(next_px, x, y, curr_px[idx]):
                        continue
                    # Spatial outlier guard in curr: prev color must fit curr's local surroundings (>=2 cardinal matches)
                    cardinals = []
                    if x > 0:
                        cardinals.append(curr_px[idx - 1])
                    if x + 1 < w:
                        cardinals.append(curr_px[idx + 1])
                    if y > 0:
                        cardinals.append(curr_px[idx - w])
                    if y + 1 < h:
                        cardinals.append(curr_px[idx + w])
                    prev_matches = sum(1 for nb in cardinals if nb == prev_px[idx])
                    curr_matches = sum(1 for nb in cardinals if nb == curr_px[idx])
                    if prev_matches >= 2 and curr_matches <= 1:
                        diff_mask[idx] = 1

        visited = bytearray(w * h)
        new_px = list(curr_px)
        for y in range(h):
            row_off = y * w
            for x in range(w):
                idx0 = row_off + x
                if not diff_mask[idx0] or visited[idx0]:
                    continue
                comp = [idx0]
                visited[idx0] = 1
                q = deque([(x, y)])
                while q:
                    cx, cy = q.popleft()
                    for ny in range(max(0, cy - 1), min(h, cy + 2)):
                        noff = ny * w
                        for nx in range(max(0, cx - 1), min(w, cx + 2)):
                            nidx = noff + nx
                            if diff_mask[nidx] and not visited[nidx]:
                                visited[nidx] = 1
                                comp.append(nidx)
                                q.append((nx, ny))
                if len(comp) <= max_blob:
                    for cidx in comp:
                        new_px[cidx] = prev_px[cidx]
                        fixed_total += 1

        im = Image.new("RGBA", (w, h))
        im.putdata(new_px)
        out_frames.append(im)

    return out_frames, fixed_total


def _detect_consensus_frame_pitch(ps, frames: list[Image.Image]) -> float:
    """Detect ONE consensus virtual pixel pitch across ALL animation frames (not Frame 0 alone)."""
    candidates: list[tuple[float, float]] = []
    for im in frames:
        if min(im.width, im.height) < 8:
            continue
        g = ps.detect_square_grid(im)
        score = max(0.0, float(g.get("contrast_score") or 0.0))
        pitch = float(g["pitch"])
        if pitch >= 1.0 and score > 0:
            candidates.append((pitch, score))
    if not candidates:
        tallest = max(frames, key=lambda im: im.width * im.height)
        return float(ps.detect_square_grid(tallest)["pitch"])

    best_score = -1.0
    best_pitch = candidates[0][0]
    for p0, _ in candidates:
        s_sum = 0.0
        w_p = 0.0
        for p1, sc in candidates:
            if abs(p1 - p0) <= 0.35:
                s_sum += sc
                w_p += p1 * sc
        if s_sum > best_score:
            best_score = s_sum
            best_pitch = w_p / s_sum
    return round(best_pitch, 3)


def pixelize_frames_uniformly(
    frames: list[Image.Image],
    *,
    pitch: float | None = None,
    target_height: int | None = None,
    colors: int = 20,
    palette: list[tuple[int, int, int]] | None = None,
    lock_colors: list[tuple[int, int, int]] | None = None,
    alpha_cutoff: int = 128,
    despeckle: bool = False,
    trim: bool = True,
) -> tuple[list[Image.Image], dict]:
    """Rasterize every animation frame on ONE locked virtual pixel pitch and ONE flat palette.

    Honors trim=False by rasterizing every frame onto one shared cell-origin grid so
    in-cell character coordinates stay 100% locked across frames.
    """
    ps = _import_pixelize()

    cleaned_src: list[Image.Image] = []
    trimmed_for_pitch: list[Image.Image] = []
    for f in frames:
        rgba = ps.defringe_semi_transparent(f.convert("RGBA"))
        cleaned_src.append(rgba)
        mask = rgba.getchannel("A").point(lambda a: 255 if a >= alpha_cutoff else 0)
        bbox = mask.getbbox()
        trimmed_for_pitch.append(rgba.crop(bbox) if bbox else rgba)

    if target_height:
        max_h = max(im.height for im in trimmed_for_pitch)
        shared_pitch = max(1.0, max_h / target_height)
    elif pitch:
        shared_pitch = float(pitch)
    else:
        shared_pitch = _detect_consensus_frame_pitch(ps, trimmed_for_pitch)

    rasterized: list[Image.Image] = []
    if not trim:
        # Shared fixed-origin grid across untrimmed equal-sized cells (zero frame drift!)
        ref_w, ref_h = cleaned_src[0].size
        gw = max(1, int(round(ref_w / shared_pitch)))
        gh = max(1, int(round(ref_h / shared_pitch)))
        x_lines = [int(round(k * ref_w / gw)) for k in range(gw + 1)]
        y_lines = [int(round(k * ref_h / gh)) for k in range(gh + 1)]
        for im in cleaned_src:
            if im.size != (ref_w, ref_h):
                pad = Image.new("RGBA", (ref_w, ref_h), (0, 0, 0, 0))
                pad.paste(im, (0, 0))
                im = pad
            rasterized.append(ps.rasterize_on_grid(im, x_lines, y_lines, alpha_cutoff=alpha_cutoff))
    else:
        for im in trimmed_for_pitch:
            ex, ey = ps.gradient_energy_profiles(im)
            ex_n, ey_n = ps._cap_profile_spikes(ex), ps._cap_profile_spikes(ey)
            _, phx = ps._best_phase_score(ex_n, shared_pitch)
            _, phy = ps._best_phase_score(ey_n, shared_pitch)
            x_lines = ps.build_grid_lines(im.width, shared_pitch, phx, ex)
            y_lines = ps.build_grid_lines(im.height, shared_pitch, phy, ey)
            rasterized.append(ps.rasterize_on_grid(im, x_lines, y_lines, alpha_cutoff=alpha_cutoff))

    if palette:
        shared_palette = list(palette)
    elif colors > 0:
        shared_palette = ps.build_crisp_palette(rasterized, colors, locked_colors=lock_colors)
    else:
        shared_palette = []

    final_frames: list[Image.Image] = []
    for im in rasterized:
        mapped = ps.map_to_palette(im, shared_palette) if shared_palette else im
        cleaned, _ = ps.cleanup_pixel_art(mapped, remove_orphans=True, despeckle=despeckle, trim=trim)
        final_frames.append(cleaned)

    info = {
        "shared_pitch": round(shared_pitch, 3),
        "palette_hex": [ps.to_hex(c) for c in shared_palette],
        "unique_colors": len(shared_palette),
    }
    return final_frames, info


def _save_clean_gif(frames: list[Image.Image], path: Path, duration_ms: int, loop: bool) -> None:
    """Export animated GIF using one exact shared palette (zero per-frame RGB drift on pixel art)."""
    # Collect up to 255 exact opaque RGB colors across all frames
    unique_rgb: list[tuple[int, int, int]] = []
    seen: set[tuple[int, int, int]] = set()
    for f in frames:
        for r, g, b, a in flat_data(f):
            if a > 0 and (r, g, b) not in seen:
                seen.add((r, g, b))
                unique_rgb.append((r, g, b))

    if len(unique_rgb) <= 255:
        # Exact lossless palette indexing (index 0 = transparent, 1..N = exact RGB)
        pal_data = [0, 0, 0]
        color_to_idx: dict[tuple[int, int, int], int] = {}
        for idx, rgb in enumerate(unique_rgb, start=1):
            pal_data.extend(rgb)
            color_to_idx[rgb] = idx
        pal_data.extend([0] * (768 - len(pal_data)))

        p_frames: list[Image.Image] = []
        for f in frames:
            p_im = Image.new("P", f.size, 0)
            p_im.putpalette(pal_data)
            p_im.putdata([color_to_idx[(r, g, b)] if a > 0 else 0 for r, g, b, a in flat_data(f)])
            p_frames.append(p_im)

        p_frames[0].save(
            path,
            save_all=True,
            append_images=p_frames[1:],
            duration=duration_ms,
            loop=0 if loop else 1,
            transparency=0,
            disposal=2,
            optimize=False,
        )
    else:
        frames[0].save(
            path,
            save_all=True,
            append_images=frames[1:],
            duration=duration_ms,
            loop=0 if loop else 1,
            disposal=2,
        )


def assemble_animation(
    frames: list[Image.Image],
    output_dir: Path,
    name: str,
    *,
    trim: bool = True,
    alpha_threshold: int | None = None,
    align: str = "bottom",
    anchor_x: str = "center",
    padding: int = 0,
    target_size: tuple[int, int] | None = None,
    fps: float = 8.0,
    loop: bool = True,
    deflicker: bool = False,
    deflicker_max_blob: int = 1,
    deflicker_alpha: bool = False,
    export_gif: bool = True,
    export_webp: bool = True,
    pixelize: bool = False,
    pixel_pitch: float | None = None,
    pixel_height: int | None = None,
    colors: int = 20,
    palette: list[tuple[int, int, int]] | None = None,
    lock_colors: list[tuple[int, int, int]] | None = None,
    despeckle: bool = False,
    key_bg: bool = False,
    bg_tolerance: int = 24,
    preview_out: Path | None = None,
    preview_scale: int = 8,
) -> dict:
    validate_safe_name(name)
    if fps <= 0:
        raise ValueError("--fps must be positive.")
    eff_alpha = alpha_threshold if alpha_threshold is not None else (128 if pixelize else 1)
    if not 1 <= eff_alpha <= 255:
        raise ValueError("--alpha-threshold must be between 1 and 255.")

    ps = _import_pixelize() if (pixelize or key_bg) else None
    if key_bg:
        assert ps is not None
        frames = [ps.flood_remove_exterior_bg(f.convert("RGBA"), tolerance=bg_tolerance) for f in frames]

    pixelize_info = None
    eff_trim = trim and (anchor_x != "cell")
    if pixelize:
        frames, pixelize_info = pixelize_frames_uniformly(
            frames,
            pitch=pixel_pitch,
            target_height=pixel_height,
            colors=colors,
            palette=palette,
            lock_colors=lock_colors,
            alpha_cutoff=eff_alpha,
            despeckle=despeckle,
            trim=eff_trim,
        )

    aligned = align_frames(
        frames,
        trim=eff_trim,
        alpha_threshold=eff_alpha,
        align=align,
        anchor_x=anchor_x,
        padding=padding,
        target_size=target_size,
    )

    deflickered_pixels = 0
    if deflicker:
        aligned, deflickered_pixels = deflicker_frames(
            aligned,
            loop=loop,
            max_blob=deflicker_max_blob,
            allow_alpha=deflicker_alpha,
        )

    fw, fh = aligned[0].size
    count = len(aligned)
    sheet = Image.new("RGBA", (fw * count, fh), (0, 0, 0, 0))
    for i, frame in enumerate(aligned):
        sheet.paste(frame, (i * fw, 0))

    output_dir.mkdir(parents=True, exist_ok=True)
    sheet_path = safe_output_path(output_dir, f"{name}_sheet.png")
    sheet.save(sheet_path, optimize=True)

    duration_ms = max(20, int(round(1000.0 / fps)))
    outputs = {"spritesheet": sheet_path.name}

    if export_webp:
        webp_path = safe_output_path(output_dir, f"{name}.webp")
        aligned[0].save(
            webp_path,
            save_all=True,
            append_images=aligned[1:],
            duration=duration_ms,
            loop=0 if loop else 1,
            lossless=True,
        )
        outputs["webp"] = webp_path.name

    if export_gif:
        gif_path = safe_output_path(output_dir, f"{name}.gif")
        _save_clean_gif(aligned, gif_path, duration_ms, loop)
        outputs["gif"] = gif_path.name

    preview_info = None
    if preview_out:
        sc = max(1, preview_scale)
        prev = sheet.resize((sheet.width * sc, sheet.height * sc), Image.Resampling.NEAREST)
        preview_out.parent.mkdir(parents=True, exist_ok=True)
        prev.save(preview_out, optimize=True)
        preview_info = {"path": str(preview_out), "scale": sc, "size": list(prev.size)}

    audit = None
    if pixelize and ps is not None:
        frame_audits = [ps.audit_pixel_art(f) for f in aligned]
        all_colors = sorted(
            {h for a in frame_audits for h in a["palette_hex"]},
            key=lambda hx: ps.luminance(ps.parse_hex(hx)),
        )
        audit = {
            "frame_size": [fw, fh],
            "unique_colors": len(all_colors),
            "soft_alpha_pixels": sum(a["soft_alpha_pixels"] for a in frame_audits),
            "orphan_pixels": sum(a["orphan_pixels"] for a in frame_audits),
            "palette_hex": all_colors,
            "passes_pixel_art_gate": all(a["passes_pixel_art_gate"] for a in frame_audits),
        }

    metadata = {
        "name": name,
        "frame_count": count,
        "frame_width": fw,
        "frame_height": fh,
        "sheet_size": [fw * count, fh],
        "fps": fps,
        "frame_duration_ms": duration_ms,
        "loop": loop,
        "align": align,
        "anchor_x": anchor_x,
        "deflickered_pixels": deflickered_pixels,
        "pixelized": pixelize_info,
        "audit": audit,
        "preview": preview_info,
        "sha12": sha12_file(sheet_path),
        "outputs": outputs,
    }
    meta_path = safe_output_path(output_dir, f"{name}.json")
    meta_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return metadata


def parse_size(value: str) -> tuple[int, int]:
    parts = value.lower().split("x")
    if len(parts) != 2:
        raise ValueError(f"Expected WxH dimensions (e.g. 64x64), got {value!r}")
    w, h = int(parts[0]), int(parts[1])
    if w < 1 or h < 1:
        raise ValueError("Dimensions must be positive integers.")
    return w, h


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    src_group = parser.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--input", "--source", dest="input", type=Path, help="Input contact-sheet PNG/JPG to slice by grid")
    src_group.add_argument("--frames", type=Path, nargs="+", help="Ordered list of individual frame PNGs")
    parser.add_argument("--cols", type=int, help="Grid columns (required with --input)")
    parser.add_argument("--rows", type=int, default=1, help="Grid rows (default: 1 for horizontal strips)")
    parser.add_argument("--inset", type=int, default=0, help="Pixels to trim inside each grid cell")
    parser.add_argument("--max-frames", type=int, help="Optional cap on extracted frames (for partial last row)")
    parser.add_argument("--output-dir", type=Path, required=True, help="Output directory")
    parser.add_argument("--name", required=True, help="Base animation name (e.g. knight_walk)")
    parser.add_argument("--no-trim", action="store_true", help="Keep original cell/frame coordinates without trimming")
    parser.add_argument("--alpha-threshold", "--alpha-cutoff", dest="alpha_threshold", type=int, default=None, help="Alpha threshold (1-255; default 128 with --pixelize, 1 otherwise)")
    parser.add_argument("--align", choices=("bottom", "center", "top"), default="bottom", help="Vertical frame anchor")
    parser.add_argument("--anchor-x", choices=("center", "body-lock", "cell", "left", "right"), default="center", help="Horizontal anchor (use body-lock for asymmetric attacks/swings)")
    parser.add_argument("--padding", type=int, default=0, help="Transparent padding around aligned frames")
    parser.add_argument("--frame-size", help="Explicit uniform frame canvas WxH (e.g. 64x64)")
    parser.add_argument("--fps", type=float, default=8.0, help="Playback frame rate (default: 8.0)")
    parser.add_argument("--no-loop", action="store_true", help="Mark animation as one-shot (e.g. attack/death)")
    parser.add_argument("--deflicker", action="store_true", help="Safely revert isolated 1px interior temporal flicker specks")
    parser.add_argument("--deflicker-max-blob", type=int, default=1, help="Max connected pixel cluster area reverted by --deflicker (default: 1)")
    parser.add_argument("--deflicker-alpha", action="store_true", help="Allow --deflicker to touch alpha pixels (off by default)")
    parser.add_argument("--pixelize", action="store_true", help="Rasterize all frames on one locked 1:1 pixel grid & flat palette")
    parser.add_argument("--pixel-pitch", "--pitch", dest="pixel_pitch", type=float, help="Optional fixed virtual pixel pitch when using --pixelize")
    parser.add_argument("--pixel-height", type=int, help="Optional target 1:1 pixel height when using --pixelize")
    parser.add_argument("--colors", type=int, default=20, help="Shared flat palette size when using --pixelize (default: 20)")
    parser.add_argument("--palette", help="Exact comma-separated #RRGGBB hex palette when using --pixelize")
    parser.add_argument("--lock-colors", help="Comma-separated #RRGGBB hex colors forced into shared palette")
    parser.add_argument("--despeckle", action="store_true", help="Clean isolated 8-connected low-contrast noise when using --pixelize")
    parser.add_argument("--key-bg", action="store_true", help="Flood-fill remove exterior solid background before processing")
    parser.add_argument("--bg-tolerance", type=int, default=24, help="Color tolerance for --key-bg (default: 24)")
    parser.add_argument("--preview-out", type=Path, help="Optional crisp NEAREST-zoomed horizontal strip preview PNG")
    parser.add_argument("--preview-scale", type=int, default=8, help="Zoom factor for --preview-out (default: 8)")
    parser.add_argument("--no-gif", action="store_true", help="Skip GIF preview export")
    parser.add_argument("--no-webp", action="store_true", help="Skip animated WebP export")
    args = parser.parse_args(argv)

    try:
        eff_alpha = args.alpha_threshold if args.alpha_threshold is not None else (128 if args.pixelize else 1)
        if args.input:
            if not args.cols:
                raise ValueError("--cols is required when slicing --input.")
            with Image.open(args.input) as raw:
                src_sheet = raw.convert("RGBA")
                if args.key_bg:
                    ps = _import_pixelize()
                    src_sheet = ps.flood_remove_exterior_bg(src_sheet, tolerance=args.bg_tolerance)
                frames = slice_grid_frames(
                    src_sheet,
                    args.cols,
                    args.rows,
                    inset=args.inset,
                    max_frames=args.max_frames,
                    alpha_threshold=eff_alpha,
                )
            already_keyed = args.key_bg
        else:
            frames = []
            for p in args.frames:
                with Image.open(p) as im:
                    frames.append(im.convert("RGBA"))
            already_keyed = False

        target_size = parse_size(args.frame_size) if args.frame_size else None
        pal = None
        if args.palette is not None:
            ps = _import_pixelize()
            raw_p = [c.strip() for c in args.palette.split(",") if c.strip()]
            if not raw_p:
                raise ValueError("--palette cannot be empty.")
            pal = [ps.parse_hex(c) for c in raw_p]
        lock = None
        if args.lock_colors is not None:
            ps = _import_pixelize()
            raw_l = [c.strip() for c in args.lock_colors.split(",") if c.strip()]
            if not raw_l:
                raise ValueError("--lock-colors cannot be empty.")
            lock = [ps.parse_hex(c) for c in raw_l]

        report = assemble_animation(
            frames,
            args.output_dir,
            args.name,
            trim=not args.no_trim,
            alpha_threshold=eff_alpha,
            align=args.align,
            anchor_x=args.anchor_x,
            padding=args.padding,
            target_size=target_size,
            fps=args.fps,
            loop=not args.no_loop,
            deflicker=args.deflicker,
            deflicker_max_blob=args.deflicker_max_blob,
            deflicker_alpha=args.deflicker_alpha,
            export_gif=not args.no_gif,
            export_webp=not args.no_webp,
            pixelize=args.pixelize,
            pixel_pitch=args.pixel_pitch,
            pixel_height=args.pixel_height,
            colors=args.colors,
            palette=pal,
            lock_colors=lock,
            despeckle=args.despeckle,
            key_bg=args.key_bg and not already_keyed,
            bg_tolerance=args.bg_tolerance,
            preview_out=args.preview_out,
            preview_scale=args.preview_scale,
        )
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(2, f"{exc}\n")

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
