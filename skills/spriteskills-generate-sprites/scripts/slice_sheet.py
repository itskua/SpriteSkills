#!/usr/bin/env python3
"""Slice, rasterize, trim, normalize, and palette-quantize sprite sheets offline.

Supports regular NxM grid sheets and connected-alpha component sheets.
With --pixelize, recovers ONE consensus virtual pixel pitch and ONE equal-weighted
flat opponent-color palette across every sprite on the sheet (zero mixels, zero drift).

Requires Pillow (PIL). Makes no network calls.
"""

import argparse
import hashlib
import json
import math
import os
import sys
from collections import deque
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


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


def next_power_of_two(n: int) -> int:
    if n <= 1:
        return 1
    return 1 << (n - 1).bit_length()


def validate_safe_stem(name: str, label: str = "name") -> str:
    cleaned = name.strip()
    if not cleaned:
        raise ValueError(f"Empty {label} is not allowed.")
    if any(ch in cleaned for ch in ("/", "\\", "\x00")) or cleaned in (".", "..") or ".." in cleaned:
        raise ValueError(f"Unsafe {label} {name!r}: path separators and '..' are forbidden.")
    return cleaned


def safe_output_path(output_dir: Path, filename: str) -> Path:
    base = output_dir.resolve()
    target = (output_dir / filename).resolve()
    if not target.is_relative_to(base):
        raise ValueError(f"Output path {filename!r} escapes output directory.")
    return target


def parse_hex_color(value: str) -> tuple[int, int, int]:
    cleaned = value.strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Expected 6-digit hex color (#RRGGBB), got {value!r}")
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


def parse_size(value: str) -> tuple[int, int]:
    parts = value.lower().split("x")
    if len(parts) != 2:
        raise ValueError(f"Expected WxH dimensions (e.g. 32x32), got {value!r}")
    w, h = int(parts[0]), int(parts[1])
    if w < 1 or h < 1:
        raise ValueError("Dimensions must be positive integers.")
    return w, h


def _perceptual_dist_sq(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    dr = a[0] - b[0]
    dg = a[1] - b[1]
    db = a[2] - b[2]
    dl = 0.299 * dr + 0.587 * dg + 0.114 * db
    da = dr - dg
    db_op = 0.5 * (dr + dg) - db
    return 1.2 * dl * dl + 1.6 * da * da + 1.1 * db_op * db_op


def sort_boxes(boxes: list[tuple[int, int, int, int]], mode: str = "reading") -> list[tuple[int, int, int, int]]:
    """Order detected bounding boxes cleanly without bucket-boundary scrambling."""
    if not boxes:
        return []
    if mode == "top-left":
        return sorted(boxes, key=lambda b: (b[1], b[0]))
    if mode == "area":
        return sorted(boxes, key=lambda b: -((b[2] - b[0]) * (b[3] - b[1])))
    if mode == "columns":
        # Group boxes whose X intervals overlap significantly into columns, top-to-bottom within each column
        by_x = sorted(boxes, key=lambda b: (b[0], b[1]))
        cols: list[tuple[int, int, list[tuple[int, int, int, int]]]] = []
        for box in by_x:
            bx0, _, bx1, _ = box
            bw = max(1, bx1 - bx0)
            placed = False
            for idx, (cx0, cx1, items) in enumerate(cols):
                overlap = min(bx1, cx1) - max(bx0, cx0)
                if overlap >= 0.35 * min(bw, max(1, cx1 - cx0)):
                    items.append(box)
                    cols[idx] = (min(cx0, bx0), max(cx1, bx1), items)
                    placed = True
                    break
            if not placed:
                cols.append((bx0, bx1, [box]))
        cols.sort(key=lambda c: c[0])
        ordered: list[tuple[int, int, int, int]] = []
        for _, _, items in cols:
            ordered.extend(sorted(items, key=lambda b: (b[1], b[0])))
        return ordered

    if mode != "reading":
        raise ValueError(f"Unknown sort mode: {mode!r}")

    # Default 'reading': vertical interval-overlap row clustering immune to 1px Y-jitter & mixed heights!
    # Sort by bottom/vertical center so shorter sprites sitting on a shared baseline join their tall neighbor's row.
    by_y = sorted(boxes, key=lambda b: (b[1], b[0]))
    rows: list[tuple[int, int, list[tuple[int, int, int, int]]]] = []
    for box in by_y:
        _, by0, _, by1 = box
        bh = max(1, by1 - by0)
        best_row = -1
        best_overlap = 0.0
        for idx, (ry0, ry1, _) in enumerate(rows):
            overlap = min(by1, ry1) - max(by0, ry0)
            if overlap > 0:
                ratio = overlap / min(bh, max(1, ry1 - ry0))
                if ratio >= 0.30 and ratio > best_overlap:
                    best_overlap = ratio
                    best_row = idx
        if best_row >= 0:
            ry0, ry1, items = rows[best_row]
            items.append(box)
            rows[best_row] = (min(ry0, by0), max(ry1, by1), items)
        else:
            rows.append((by0, by1, [box]))

    rows.sort(key=lambda r: r[0])
    ordered = []
    for _, _, items in rows:
        ordered.extend(sorted(items, key=lambda b: (b[0], b[1])))
    return ordered


def find_alpha_components(
    image: Image.Image,
    *,
    alpha_threshold: int = 32,
    min_area: int = 16,
    merge_distance: int = 1,
    sort_mode: str = "reading",
) -> list[tuple[int, int, int, int]]:
    """Find connected opaque bounding boxes quickly using bbox cropping & flat alpha bytes."""
    rgba = image.convert("RGBA")
    alpha_ch = rgba.getchannel("A")
    mask = alpha_ch.point(lambda a: 255 if a >= alpha_threshold else 0)
    outer = mask.getbbox()
    if not outer:
        return []

    ox0, oy0, ox1, oy1 = outer
    sub_a = alpha_ch.crop(outer)
    w, h = sub_a.size
    a_bytes = sub_a.tobytes()
    visited = bytearray(w * h)
    boxes: list[tuple[int, int, int, int]] = []

    for y in range(h):
        row_off = y * w
        for x in range(w):
            idx0 = row_off + x
            if visited[idx0] or a_bytes[idx0] < alpha_threshold:
                continue
            q = deque([(x, y)])
            visited[idx0] = 1
            min_x = max_x = x
            min_y = max_y = y
            area = 0
            while q:
                cx, cy = q.popleft()
                area += 1
                if cx < min_x:
                    min_x = cx
                if cx > max_x:
                    max_x = cx
                if cy < min_y:
                    min_y = cy
                if cy > max_y:
                    max_y = cy
                y_lo = 0 if cy == 0 else cy - 1
                y_hi = h - 1 if cy == h - 1 else cy + 1
                x_lo = 0 if cx == 0 else cx - 1
                x_hi = w - 1 if cx == w - 1 else cx + 1
                for ny in range(y_lo, y_hi + 1):
                    noff = ny * w
                    for nx in range(x_lo, x_hi + 1):
                        nidx = noff + nx
                        if not visited[nidx] and a_bytes[nidx] >= alpha_threshold:
                            visited[nidx] = 1
                            q.append((nx, ny))
            if area >= min_area:
                boxes.append((ox0 + min_x, oy0 + min_y, ox0 + max_x + 1, oy0 + max_y + 1))

    if merge_distance > 0 and len(boxes) > 1:
        merged = True
        while merged:
            merged = False
            next_boxes: list[tuple[int, int, int, int]] = []
            used = [False] * len(boxes)
            for i in range(len(boxes)):
                if used[i]:
                    continue
                ax0, ay0, ax1, ay1 = boxes[i]
                used[i] = True
                for j in range(i + 1, len(boxes)):
                    if used[j]:
                        continue
                    bx0, by0, bx1, by1 = boxes[j]
                    if (
                        ax0 - merge_distance <= bx1
                        and bx0 - merge_distance <= ax1
                        and ay0 - merge_distance <= by1
                        and by0 - merge_distance <= ay1
                    ):
                        ax0 = min(ax0, bx0)
                        ay0 = min(ay0, by0)
                        ax1 = max(ax1, bx1)
                        ay1 = max(ay1, by1)
                        used[j] = True
                        merged = True
                next_boxes.append((ax0, ay0, ax1, ay1))
            boxes = next_boxes

    return sort_boxes(boxes, mode=sort_mode)


def find_grid_cells(
    image: Image.Image,
    cols: int,
    rows: int,
    inset: int = 0,
) -> list[tuple[int, int, int, int]]:
    if cols < 1 or rows < 1:
        raise ValueError("Grid cols and rows must be >= 1.")
    if inset < 0:
        raise ValueError("--inset must be >= 0.")
    w, h = image.size
    cell_w = w / cols
    cell_h = h / rows
    boxes: list[tuple[int, int, int, int]] = []
    for r in range(rows):
        for c in range(cols):
            x0 = int(round(c * cell_w)) + inset
            y0 = int(round(r * cell_h)) + inset
            x1 = int(round((c + 1) * cell_w)) - inset
            y1 = int(round((r + 1) * cell_h)) - inset
            if x1 <= x0 or y1 <= y0:
                raise ValueError("Inset is too large for cell size.")
            boxes.append((x0, y0, x1, y1))
    return boxes


def trim_sprite(sprite: Image.Image, mode: str, alpha_threshold: int = 1) -> Image.Image:
    if mode == "none":
        return sprite
    mask = sprite.getchannel("A").point(lambda a: 255 if a >= alpha_threshold else 0)
    bbox = mask.getbbox()
    if not bbox:
        return sprite
    cropped = sprite.crop(bbox)
    if mode == "tightest":
        return cropped
    if mode == "power_of_2":
        tw = next_power_of_two(cropped.width)
        th = next_power_of_two(cropped.height)
        canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        canvas.paste(cropped, ((tw - cropped.width) // 2, (th - cropped.height) // 2))
        return canvas
    raise ValueError(f"Unknown trim mode: {mode!r}")


def quantize_to_palette(sprite: Image.Image, palette: list[tuple[int, int, int]]) -> Image.Image:
    """Nearest opponent-color RGB mapping with zero dithering, preserving alpha channel."""
    if not palette:
        raise ValueError("Palette must contain at least one color.")
    rgba = sprite.convert("RGBA")
    pixels = flat_data(rgba)
    cache: dict[tuple[int, int, int], tuple[int, int, int]] = {}
    out_pixels = []
    for r, g, b, a in pixels:
        if a == 0:
            out_pixels.append((0, 0, 0, 0))
            continue
        rgb = (r, g, b)
        mapped = cache.get(rgb)
        if mapped is None:
            mapped = min(palette, key=lambda p: _perceptual_dist_sq(rgb, p))
            cache[rgb] = mapped
        out_pixels.append((mapped[0], mapped[1], mapped[2], a))
    result = Image.new("RGBA", rgba.size)
    result.putdata(out_pixels)
    return result


def normalize_sprites(sprites: list[Image.Image], align: str = "center", padding: int = 0) -> list[Image.Image]:
    if not sprites:
        return []
    max_w = max(im.width for im in sprites) + padding * 2
    max_h = max(im.height for im in sprites) + padding * 2
    normalized = []
    for im in sprites:
        canvas = Image.new("RGBA", (max_w, max_h), (0, 0, 0, 0))
        x = (max_w - im.width) // 2
        if align == "bottom":
            y = max_h - padding - im.height
        elif align == "top":
            y = padding
        else:
            y = (max_h - im.height) // 2
        canvas.paste(im, (x, y))
        normalized.append(canvas)
    return normalized


def _detect_consensus_pitch(ps, cells: list[Image.Image]) -> float:
    """Detect ONE shared virtual pixel pitch weighted by INTERIOR edge energy (ignores flat boxes)."""
    candidates: list[tuple[float, float]] = []
    for im in cells:
        if min(im.width, im.height) < 8:
            continue
        g = ps.detect_square_grid(im)
        score = max(0.0, float(g.get("contrast_score") or 0.0))
        pitch = float(g["pitch"])
        if pitch >= 1.0 and score > 0:
            # Weight by interior detail energy (exclude outer silhouette border + 1-cell rim)
            ex, ey = g["ex"], g["ey"]
            margin = max(2, int(round(pitch * 1.25)))
            int_ex = ex[margin:-margin] if len(ex) > margin * 2 else ex[1:-1]
            int_ey = ey[margin:-margin] if len(ey) > margin * 2 else ey[1:-1]
            int_density = (
                (sum(int_ex) / max(1, len(int_ex))) + (sum(int_ey) / max(1, len(int_ey)))
            )
            # Detailed sprites get strong weight; flat solid-fill shields get small weight!
            weight = score * (0.25 + int_density)
            candidates.append((pitch, weight))
    if not candidates:
        largest = max(cells, key=lambda im: im.width * im.height)
        return float(ps.detect_square_grid(largest)["pitch"])

    best_cluster_score = -1.0
    best_pitch = candidates[0][0]
    for p0, _ in candidates:
        c_sum = 0.0
        w_pitch = 0.0
        for p1, sc in candidates:
            if abs(p1 - p0) <= 0.35:
                c_sum += sc
                w_pitch += p1 * sc
        if c_sum > best_cluster_score:
            best_cluster_score = c_sum
            best_pitch = w_pitch / c_sum
    return round(best_pitch, 3)


def _render_contact_preview(sprites: list[Image.Image], scale: int, *, bg_mode: str = "dual") -> Image.Image:
    if not sprites:
        return Image.new("RGBA", (64, 64), (34, 34, 34, 255))
    try:
        font = ImageFont.load_default(size=12)
    except TypeError:
        font = ImageFont.load_default()

    cols = max(1, min(len(sprites), int(math.ceil(math.sqrt(len(sprites))))))
    rows = int(math.ceil(len(sprites) / cols))
    sw = max(im.width for im in sprites) * scale
    sh = max(im.height for im in sprites) * scale
    pad = 10
    label_h = 18

    if bg_mode == "dual":
        # Render light (#EEEEEE) + dark (#222222) side-by-side per sprite so dark outlines are always visible
        cell_w = sw * 2 + pad * 3
        cell_h = sh + pad * 2 + label_h
        sheet = Image.new("RGBA", (cols * cell_w, rows * cell_h), (68, 72, 80, 255))
        draw = ImageDraw.Draw(sheet)
        for i, im in enumerate(sprites):
            r, c = divmod(i, cols)
            z = im.resize((im.width * scale, im.height * scale), Image.Resampling.NEAREST)
            bx, by = c * cell_w, r * cell_h
            for side_idx, bg_col in enumerate(((238, 238, 238, 255), (34, 34, 34, 255))):
                px0 = bx + pad + side_idx * (sw + pad)
                py0 = by + pad
                panel = Image.new("RGBA", (sw, sh), bg_col)
                panel.alpha_composite(z, ((sw - z.width) // 2, (sh - z.height) // 2))
                sheet.paste(panel, (px0, py0))
            draw.text((bx + pad, by + pad + sh + 3), f"{i:02d} {im.width}x{im.height}", fill=(240, 240, 240, 255), font=font)
        return sheet

    bg_col = (238, 238, 238, 255) if bg_mode == "light" else (34, 34, 34, 255)
    txt_col = (25, 25, 25, 255) if bg_mode == "light" else (240, 240, 240, 255)
    cell_w = sw + pad * 2
    cell_h = sh + pad * 2 + label_h
    sheet = Image.new("RGBA", (cols * cell_w, rows * cell_h), bg_col)
    draw = ImageDraw.Draw(sheet)
    for i, im in enumerate(sprites):
        r, c = divmod(i, cols)
        z = im.resize((im.width * scale, im.height * scale), Image.Resampling.NEAREST)
        bx, by = c * cell_w, r * cell_h
        ox = bx + (cell_w - z.width) // 2
        oy = by + pad + (sh - z.height) // 2
        sheet.alpha_composite(z, (ox, oy))
        draw.text((bx + pad, by + pad + sh + 3), f"{i:02d} {im.width}x{im.height}", fill=txt_col, font=font)
    return sheet


def slice_sheet(
    input_path: Path,
    output_dir: Path,
    *,
    mode: str = "alpha",
    cols: int | None = None,
    rows: int | None = None,
    inset: int = 0,
    alpha_threshold: int | None = None,
    min_area: int = 16,
    merge_distance: int = 1,
    sort_mode: str = "reading",
    trim: str = "tightest",
    normalize: bool = False,
    align: str = "center",
    padding: int = 0,
    resize: tuple[int, int] | None = None,
    fit_inside: tuple[int, int] | None = None,
    target_height: int | None = None,
    palette: list[tuple[int, int, int]] | None = None,
    lock_colors: list[tuple[int, int, int]] | None = None,
    names: list[str] | None = None,
    prefix: str = "sprite",
    pixelize: bool = False,
    pixel_pitch: float | None = None,
    colors: int = 20,
    despeckle: bool = False,
    outline: str | None = None,
    outline_mode: str = "repair",
    key_bg: bool = False,
    bg_tolerance: int = 24,
    preview_out: Path | None = None,
    preview_scale: int = 6,
    preview_bg: str = "dual",
) -> dict:
    eff_alpha = alpha_threshold if alpha_threshold is not None else (128 if pixelize else 32)
    if not 1 <= eff_alpha <= 255:
        raise ValueError("--alpha-threshold must be between 1 and 255.")
    if padding < 0:
        raise ValueError("--padding must be >= 0.")
    if inset < 0:
        raise ValueError("--inset must be >= 0.")
    if min_area < 1:
        raise ValueError("--min-area must be >= 1.")
    if colors < 0:
        raise ValueError("--colors must be >= 0.")
    if resize and pixelize:
        raise ValueError(
            "Do not combine --resize with --pixelize (naive post-resize stretches aspect ratios and "
            "causes mixels). Use --fit-inside WxH or --target-height H instead."
        )

    validate_safe_stem(prefix, "prefix")
    validated_names: list[str] | None = None
    if names is not None:
        validated_names = [validate_safe_stem(n, "name") for n in names if n.strip()]
        if len(set(validated_names)) != len(validated_names):
            raise ValueError("Duplicate entries in --names are not allowed (would overwrite earlier slices).")

    with Image.open(input_path) as raw:
        sheet = raw.convert("RGBA")

    ps = _import_pixelize() if (pixelize or key_bg) else None
    if key_bg:
        assert ps is not None
        sheet = ps.flood_remove_exterior_bg(sheet, tolerance=bg_tolerance)

    if mode == "grid":
        if not cols or not rows:
            raise ValueError("--cols and --rows are required when --mode=grid.")
        boxes = find_grid_cells(sheet, cols, rows, inset=inset)
    elif mode == "alpha":
        boxes = find_alpha_components(
            sheet,
            alpha_threshold=eff_alpha,
            min_area=min_area,
            merge_distance=merge_distance,
            sort_mode=sort_mode,
        )
    else:
        raise ValueError(f"Unknown mode: {mode!r}")

    raw_cells: list[Image.Image] = []
    valid_boxes: list[tuple[int, int, int, int]] = []
    for box in boxes:
        cell = sheet.crop(box)
        if not cell.getchannel("A").point(lambda a: 255 if a >= eff_alpha else 0).getbbox():
            continue
        raw_cells.append(cell)
        valid_boxes.append(box)

    pixelize_info = None
    warnings: list[str] = []

    if pixelize and raw_cells:
        assert ps is not None
        trimmed_cells: list[Image.Image] = []
        kept_boxes: list[tuple[int, int, int, int]] = []
        for c, box in zip(raw_cells, valid_boxes):
            clean_c = ps.defringe_semi_transparent(c)
            bbox = clean_c.getchannel("A").point(lambda a: 255 if a >= eff_alpha else 0).getbbox()
            if not bbox:
                continue
            trimmed_cells.append(clean_c.crop(bbox))
            kept_boxes.append(box)

        reserve = 2 if (outline and outline_mode == "exterior") else 0
        if pixel_pitch:
            shared_pitch = float(pixel_pitch)
        elif fit_inside:
            # Compute ONE shared_pitch so ALL sprites preserve relative scale & never upscale!
            avail_w = max(1, fit_inside[0] - reserve)
            avail_h = max(1, fit_inside[1] - reserve)
            max_scale = max(max(im.width / avail_w, im.height / avail_h) for im in trimmed_cells)
            shared_pitch = max(1.0, max_scale)
        elif target_height:
            avail_h = max(1, target_height - reserve)
            max_h = max(im.height for im in trimmed_cells)
            shared_pitch = max(1.0, max_h / avail_h)
        else:
            shared_pitch = _detect_consensus_pitch(ps, trimmed_cells)

        rasterized: list[Image.Image] = []
        post_boxes: list[tuple[int, int, int, int]] = []
        for im, box in zip(trimmed_cells, kept_boxes):
            ex, ey = ps.gradient_energy_profiles(im)
            ex_n, ey_n = ps._cap_profile_spikes(ex), ps._cap_profile_spikes(ey)
            if fit_inside or target_height:
                # Apply unified shared_pitch across every sprite (clamping <= source dims)
                gw = max(1, min(im.width, int(round(im.width / shared_pitch))))
                gh = max(1, min(im.height, int(round(im.height / shared_pitch))))
                if fit_inside:
                    gw = min(gw, max(1, fit_inside[0] - reserve))
                    gh = min(gh, max(1, fit_inside[1] - reserve))
                x_lines = ps.build_exact_cell_lines(im.width, gw, ex)
                y_lines = ps.build_exact_cell_lines(im.height, gh, ey)
            else:
                _, phx = ps._best_phase_score(ex_n, shared_pitch)
                _, phy = ps._best_phase_score(ey_n, shared_pitch)
                x_lines = ps.build_grid_lines(im.width, shared_pitch, phx, ex)
                y_lines = ps.build_grid_lines(im.height, shared_pitch, phy, ey)
            rast = ps.rasterize_on_grid(im, x_lines, y_lines, alpha_cutoff=eff_alpha)
            if rast.getchannel("A").histogram()[255] == 0:
                continue  # Drop completely empty ghost slices!
            rasterized.append(rast)
            post_boxes.append(box)

        outline_rgb = None
        if outline and rasterized:
            if outline.lower() == "auto":
                all_op = [px[:3] for r_im in rasterized for px in flat_data(r_im) if px[3] > 0]
                if all_op:
                    darkest = min(all_op, key=ps.luminance)
                    outline_rgb = (max(0, darkest[0] // 2), max(0, darkest[1] // 2), max(0, darkest[2] // 2))
            else:
                outline_rgb = parse_hex_color(outline)

        if palette:
            shared_pal = list(palette)
            if outline_rgb and outline_rgb not in shared_pal:
                outline_rgb = min(shared_pal, key=lambda p: ps.perceptual_dist_sq(outline_rgb, p))
        elif colors > 0 and rasterized:
            eff_locks = list(lock_colors or [])
            if outline_rgb and outline_rgb not in eff_locks:
                eff_locks.append(outline_rgb)
            # Equal-weight per-sprite palette so small icons aren't drowned by big shields!
            shared_pal = ps.build_crisp_palette(rasterized, colors, locked_colors=eff_locks)
        else:
            shared_pal = []

        raw_cells = []
        valid_boxes = []
        for im, box in zip(rasterized, post_boxes):
            mapped = ps.map_to_palette(im, shared_pal) if shared_pal else im
            cleaned, _ = ps.cleanup_pixel_art(
                mapped,
                remove_orphans=True,
                despeckle=despeckle,
                outline_color=outline_rgb,
                outline_mode=outline_mode,
                trim=True,
            )
            if cleaned.getchannel("A").histogram()[255] == 0:
                continue
            raw_cells.append(cleaned)
            valid_boxes.append(box)

        pixelize_info = {
            "shared_pitch": round(shared_pitch, 3),
            "unique_colors": len(shared_pal),
            "palette_hex": [ps.to_hex(c) for c in shared_pal],
        }

    sprites: list[Image.Image] = []
    for cell in raw_cells:
        cell = trim_sprite(cell, trim, alpha_threshold=eff_alpha)
        if resize:
            cell = cell.resize(resize, Image.Resampling.NEAREST)
        if palette and not pixelize:
            cell = quantize_to_palette(cell, palette)
        sprites.append(cell)

    if normalize and sprites:
        sprites = normalize_sprites(sprites, align=align, padding=padding)

    if validated_names is not None and len(validated_names) != len(sprites):
        warnings.append(
            f"--names count ({len(validated_names)}) does not match extracted slice count ({len(sprites)})."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    records = []
    all_pass_gate = True if sprites else False
    for idx, (im, box) in enumerate(zip(sprites, valid_boxes)):
        if validated_names and idx < len(validated_names):
            stem = validated_names[idx]
        else:
            stem = f"{prefix}_{idx:02d}"
        out_path = safe_output_path(output_dir, f"{stem}.png")
        im.save(out_path, optimize=True)
        rec = {
            "index": idx,
            "name": stem,
            "file": out_path.name,
            "source_box": list(box),
            "size": list(im.size),
            "file_size_bytes": out_path.stat().st_size,
            "sha12": sha12_file(out_path),
        }
        if pixelize and ps is not None:
            aud = ps.audit_pixel_art(im)
            rec["audit"] = aud
            if not aud["passes_pixel_art_gate"]:
                all_pass_gate = False
        records.append(rec)

    preview_info = None
    if preview_out and sprites:
        prev_img = _render_contact_preview(sprites, max(1, preview_scale), bg_mode=preview_bg)
        preview_out.parent.mkdir(parents=True, exist_ok=True)
        prev_img.save(preview_out, optimize=True)
        preview_info = {"path": str(preview_out), "scale": preview_scale, "bg": preview_bg, "size": list(prev_img.size)}

    report = {
        "source": input_path.name,
        "source_size": list(sheet.size),
        "mode": mode,
        "sort": sort_mode,
        "alpha_threshold": eff_alpha,
        "count": len(records),
        "pixelized": pixelize_info,
        "all_pass_pixel_art_gate": all_pass_gate if pixelize else None,
        "warnings": warnings,
        "preview": preview_info,
        "slices": records,
    }
    (output_dir / "slices.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", "--source", dest="input", type=Path, required=True, help="Source spritesheet PNG/JPG")
    parser.add_argument("--output-dir", type=Path, required=True, help="Destination directory for sliced PNGs")
    parser.add_argument("--mode", choices=("alpha", "grid"), default="alpha", help="Slicing mode (default: alpha)")
    parser.add_argument("--cols", type=int, help="Grid columns (required for --mode=grid)")
    parser.add_argument("--rows", type=int, help="Grid rows (required for --mode=grid)")
    parser.add_argument("--inset", type=int, default=0, help="Pixels to trim inside each grid cell boundary")
    parser.add_argument("--alpha-threshold", "--alpha-cutoff", dest="alpha_threshold", type=int, default=None, help="Minimum alpha treated as opaque (1-255; default 128 with --pixelize, 32 otherwise)")
    parser.add_argument("--min-area", type=int, default=16, help="Minimum opaque pixel count for alpha mode")
    parser.add_argument("--merge-distance", type=int, default=1, help="Pixel gap to merge nearby alpha boxes")
    parser.add_argument("--sort", choices=("reading", "columns", "top-left", "area"), default="reading", help="Slice ordering mode (default: reading)")
    parser.add_argument("--trim", choices=("tightest", "power_of_2", "none"), default="tightest")
    parser.add_argument("--normalize", action="store_true", help="Place all slices onto one shared canvas size")
    parser.add_argument("--align", choices=("center", "bottom", "top"), default="center", help="Vertical alignment when normalizing")
    parser.add_argument("--padding", type=int, default=0, help="Extra transparent padding when normalizing")
    parser.add_argument("--resize", help="Optional nearest-neighbor resize WxH (non-pixelize mode only)")
    parser.add_argument("--fit-inside", help="Aspect-preserving longest-side fit inside WxH under --pixelize (e.g. 32x32)")
    parser.add_argument("--target-height", type=int, help="Target 1:1 height in pixels under --pixelize")
    parser.add_argument("--quantize-palette", "--palette", dest="palette", help="Comma-separated #RRGGBB hex colors")
    parser.add_argument("--lock-colors", help="Comma-separated #RRGGBB hex colors forced into shared --pixelize palette")
    parser.add_argument("--pixelize", action="store_true", help="Rasterize all slices on one locked 1:1 pixel grid & flat palette")
    parser.add_argument("--pixel-pitch", "--pitch", dest="pixel_pitch", type=float, help="Optional fixed virtual pixel pitch when using --pixelize")
    parser.add_argument("--colors", type=int, default=20, help="Shared flat palette size when using --pixelize (default: 20)")
    parser.add_argument("--despeckle", action="store_true", help="Clean isolated 8-connected low-contrast noise when using --pixelize")
    parser.add_argument("--outline", help="Add or repair crisp 1px contour under --pixelize (#RRGGBB or 'auto')")
    parser.add_argument("--outline-mode", choices=("exterior", "repair"), default="repair", help="Contour mode under --pixelize (default: repair)")
    parser.add_argument("--key-bg", action="store_true", help="Flood-fill remove exterior solid background before slicing")
    parser.add_argument("--bg-tolerance", type=int, default=24, help="Color tolerance for --key-bg (default: 24)")
    parser.add_argument("--preview-out", type=Path, help="Optional NEAREST-zoomed contact sheet PNG of extracted slices")
    parser.add_argument("--preview-scale", type=int, default=6, help="Zoom factor for --preview-out (default: 6)")
    parser.add_argument("--preview-bg", choices=("dual", "light", "dark"), default="dual", help="Preview backdrop mode (default: dual light+dark)")
    parser.add_argument("--names", help="Optional comma-separated output stems in sorted order")
    parser.add_argument("--prefix", default="sprite", help="Filename prefix when --names is omitted")
    args = parser.parse_args(argv)

    try:
        resize = parse_size(args.resize) if args.resize else None
        fit_in = parse_size(args.fit_inside) if args.fit_inside else None
        palette = None
        if args.palette is not None:
            raw_p = [c.strip() for c in args.palette.split(",") if c.strip()]
            if not raw_p:
                raise ValueError("--palette cannot be empty.")
            palette = [parse_hex_color(c) for c in raw_p]
        lock = None
        if args.lock_colors is not None:
            raw_l = [c.strip() for c in args.lock_colors.split(",") if c.strip()]
            if not raw_l:
                raise ValueError("--lock-colors cannot be empty.")
            lock = [parse_hex_color(c) for c in raw_l]
        names = [n.strip() for n in args.names.split(",")] if args.names else None
        report = slice_sheet(
            args.input,
            args.output_dir,
            mode=args.mode,
            cols=args.cols,
            rows=args.rows,
            inset=args.inset,
            alpha_threshold=args.alpha_threshold,
            min_area=args.min_area,
            merge_distance=args.merge_distance,
            sort_mode=args.sort,
            trim=args.trim,
            normalize=args.normalize,
            align=args.align,
            padding=args.padding,
            resize=resize,
            fit_inside=fit_in,
            target_height=args.target_height,
            palette=palette,
            lock_colors=lock,
            names=names,
            prefix=args.prefix,
            pixelize=args.pixelize,
            pixel_pitch=args.pixel_pitch,
            colors=args.colors,
            despeckle=args.despeckle,
            outline=args.outline,
            outline_mode=args.outline_mode,
            key_bg=args.key_bg,
            bg_tolerance=args.bg_tolerance,
            preview_out=args.preview_out,
            preview_scale=args.preview_scale,
            preview_bg=args.preview_bg,
        )
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(2, f"{exc}\n")

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
