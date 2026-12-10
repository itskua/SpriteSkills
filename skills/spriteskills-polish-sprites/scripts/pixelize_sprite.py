#!/usr/bin/env python3
"""True 1:1 pixel-art rasterizer, virtual grid detector, and flat palette quantizer.

Turns high-resolution AI-generated "pixel-art-style" images (which suffer from
uneven pixel widths / mixels, sub-pixel shading noise, thousands of near-duplicate
colors, and soft alpha edges) into genuine, crisp, zero-mixel 1:1 pixel art.

Requires Pillow (PIL) only; makes no network calls.
"""

import argparse
import hashlib
import json
import math
from collections import Counter, deque
from pathlib import Path

from PIL import Image, ImageChops


def sha12_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def flat_data(image: Image.Image) -> list:
    return list(image.get_flattened_data() if hasattr(image, "get_flattened_data") else image.getdata())


def parse_hex(value: str) -> tuple[int, int, int]:
    s = value.strip().lstrip("#")
    if len(s) != 6:
        raise ValueError(f"Expected 6-digit hex color (#RRGGBB), got {value!r}")
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def to_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def parse_size(value: str) -> tuple[int, int]:
    parts = value.lower().split("x")
    if len(parts) != 2:
        raise ValueError(f"Expected WxH dimensions (e.g. 64x64), got {value!r}")
    w, h = int(parts[0]), int(parts[1])
    if w < 1 or h < 1:
        raise ValueError("Dimensions must be positive integers.")
    return w, h


def perceptual_dist_sq(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    """Opponent-color perceptual distance squared (Lab-like luminance + chrominance).

    Strongly penalizes cross-hue snapping (e.g. pale green specular highlights snapping
    to warm beige/cream) and preserves blue-violet/purple separation from dark browns.
    """
    dr = a[0] - b[0]
    dg = a[1] - b[1]
    db = a[2] - b[2]
    dl = 0.299 * dr + 0.587 * dg + 0.114 * db
    da = dr - dg                      # red-green opponent axis
    db_op = 0.5 * (dr + dg) - db      # yellow-blue opponent axis
    return 1.2 * dl * dl + 1.6 * da * da + 1.45 * db_op * db_op


def luminance(rgb: tuple[int, int, int]) -> float:
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


def saturation(rgb: tuple[int, int, int]) -> float:
    mx = max(rgb)
    mn = min(rgb)
    return 0.0 if mx == 0 else (mx - mn) / mx


def flood_remove_exterior_bg(image: Image.Image, tolerance: int = 24) -> Image.Image:
    """Remove solid exterior background connected to image borders without touching interior light parts."""
    rgba = image.convert("RGBA")
    w, h = rgba.size
    px = rgba.load()

    border_colors: list[tuple[int, int, int]] = []
    for x in range(w):
        if px[x, 0][3] > 200:
            border_colors.append(px[x, 0][:3])
        if px[x, h - 1][3] > 200:
            border_colors.append(px[x, h - 1][:3])
    for y in range(h):
        if px[0, y][3] > 200:
            border_colors.append(px[0, y][:3])
        if px[w - 1, y][3] > 200:
            border_colors.append(px[w - 1, y][:3])
    if not border_colors:
        return rgba

    # Find dominant 8-step bin, then use the ACTUAL mode RGB inside that bin (fixes #FFFFFF at low tolerance!)
    bins: dict[tuple[int, int, int], list[tuple[int, int, int]]] = {}
    for rgb in border_colors:
        key = (rgb[0] // 8, rgb[1] // 8, rgb[2] // 8)
        bins.setdefault(key, []).append(rgb)
    best_bin = max(bins.values(), key=len)
    bg_rgb = Counter(best_bin).most_common(1)[0][0]
    tol_sq = tolerance * tolerance * 3

    out = rgba.copy()
    dst = out.load()
    visited = bytearray(w * h)
    q: deque[tuple[int, int]] = deque()

    def matches_bg(r: int, g: int, b: int, a: int) -> bool:
        if a < 16:
            return True
        return (r - bg_rgb[0]) ** 2 + (g - bg_rgb[1]) ** 2 + (b - bg_rgb[2]) ** 2 <= tol_sq

    for x in range(w):
        for y in (0, h - 1):
            idx = y * w + x
            if not visited[idx] and matches_bg(*px[x, y]):
                visited[idx] = 1
                q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            idx = y * w + x
            if not visited[idx] and matches_bg(*px[x, y]):
                visited[idx] = 1
                q.append((x, y))

    while q:
        cx, cy = q.popleft()
        dst[cx, cy] = (0, 0, 0, 0)
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                idx = ny * w + nx
                if not visited[idx] and matches_bg(*px[nx, ny]):
                    visited[idx] = 1
                    q.append((nx, ny))

    return out


def defringe_semi_transparent(image: Image.Image, opaque_min: int = 200) -> Image.Image:
    """Replace edge RGB on semi-transparent pixels using nearby opaque pixels (fast-skips if none)."""
    rgba = image.convert("RGBA")
    alpha_ch = rgba.getchannel("A")
    hist = alpha_ch.histogram()
    if sum(hist[1:opaque_min]) == 0:
        return rgba

    # Only scan the bounding box containing soft-alpha pixels (huge 4K speedup)
    soft_mask = alpha_ch.point(lambda a: 255 if 1 <= a < opaque_min else 0)
    bbox = soft_mask.getbbox()
    if not bbox:
        return rgba

    w, h = rgba.size
    a_bytes = alpha_ch.tobytes()
    src = rgba.load()
    out = rgba.copy()
    dst = out.load()
    x0, y0, x1, y1 = bbox

    for y in range(y0, y1):
        row_off = y * w
        for x in range(x0, x1):
            a = a_bytes[row_off + x]
            if 1 <= a < opaque_min:
                sr = sg = sb = cnt = 0
                for ny in range(max(0, y - 2), min(h, y + 3)):
                    noff = ny * w
                    for nx in range(max(0, x - 2), min(w, x + 3)):
                        if a_bytes[noff + nx] >= opaque_min:
                            nr, ng, nb, _ = src[nx, ny]
                            sr += nr
                            sg += ng
                            sb += nb
                            cnt += 1
                if cnt:
                    dst[x, y] = (sr // cnt, sg // cnt, sb // cnt, a)
    return out


def gradient_energy_profiles(image: Image.Image) -> tuple[list[float], list[float]]:
    """Compute fast C-accelerated 1D horizontal and vertical edge-energy profiles.

    Pads by 1 transparent pixel on all sides so outer 1-pixel sprite contours contribute
    both outer and inner boundary spikes, preventing 2x harmonic bias on thin outlines.
    """
    rgba = image.convert("RGBA")
    w, h = rgba.size
    padded = Image.new("RGBA", (w + 2, h + 2), (0, 0, 0, 0))
    padded.paste(rgba, (1, 1))
    pw, ph = padded.size
    rgb = padded.convert("RGB")
    alpha = padded.getchannel("A")

    gx_rgb = ImageChops.difference(rgb.crop((1, 0, pw, ph)), rgb.crop((0, 0, pw - 1, ph))).convert("L")
    gx_a = ImageChops.difference(alpha.crop((1, 0, pw, ph)), alpha.crop((0, 0, pw - 1, ph)))
    ex_rgb = flat_data(gx_rgb.resize((pw - 1, 1), Image.Resampling.BOX))
    ex_a = flat_data(gx_a.resize((pw - 1, 1), Image.Resampling.BOX))
    ex = [float(r) + 1.5 * float(a) for r, a in zip(ex_rgb, ex_a)]

    gy_rgb = ImageChops.difference(rgb.crop((0, 1, pw, ph)), rgb.crop((0, 0, pw, ph - 1))).convert("L")
    gy_a = ImageChops.difference(alpha.crop((0, 1, pw, ph)), alpha.crop((0, 0, pw, ph - 1)))
    ey_rgb = flat_data(gy_rgb.resize((1, ph - 1), Image.Resampling.BOX))
    ey_a = flat_data(gy_a.resize((1, ph - 1), Image.Resampling.BOX))
    ey = [float(r) + 1.5 * float(a) for r, a in zip(ey_rgb, ey_a)]

    return ex, ey


def _cap_profile_spikes(profile: list[float]) -> list[float]:
    """Subtract flat interior noise floor and log-compress extreme silhouette spikes."""
    if not profile:
        return []
    s = sorted(profile)
    floor = s[len(s) // 2]
    return [math.log1p(max(0.0, v - floor)) for v in profile]


def _best_phase_stats(profile: list[float], pitch: float, *, fine: bool = False) -> tuple[float, float, float, float]:
    """Score a candidate pitch with continuous linear floor/ceil interpolation (Recall^2 * contrast).

    Using continuous linear weighting (effective width = 1.0 at every pitch) eliminates
    discontinuous band-width jumps that caused 4/3 aliases on fractional pitches like 5.33.
    """
    n = len(profile)
    if pitch < 2.0 or n < pitch * 2:
        return -1e9, 0.0, 0.0, 0.0

    total_energy = sum(profile)
    if total_energy <= 1e-6:
        return 0.0, 0.0, 0.0, 0.0

    steps = max(12, min(48 if fine else 32, int(round(pitch * (3 if fine else 2)))))
    best_score = -1e9
    best_phase = 0.0
    best_on = 0.0
    best_recall = 0.0

    for s in range(steps):
        phase = (s / steps) * pitch
        w_map: dict[int, float] = {}
        line_cnt = 0
        k = 0
        while True:
            g = phase + k * pitch
            if g >= n:
                break
            line_cnt += 1
            i0 = int(math.floor(g))
            frac = g - i0
            w0 = 1.0 - frac
            if 0 <= i0 < n and w0 > w_map.get(i0, 0.0):
                w_map[i0] = w0
            i1 = i0 + 1
            if 0 <= i1 < n and frac > w_map.get(i1, 0.0):
                w_map[i1] = frac
            k += 1

        if line_cnt < 2:
            continue
        eff_on_cnt = sum(w_map.values())
        if eff_on_cnt >= n * 0.95:
            continue

        on_sum = sum(profile[i] * w for i, w in w_map.items())
        off_sum = max(0.0, total_energy - on_sum)
        off_cnt = n - eff_on_cnt
        recall = on_sum / total_energy
        on_mean = on_sum / line_cnt
        off_mean = off_sum / off_cnt if off_cnt > 0 else 0.0
        score = (recall * recall) * (on_mean - off_mean)

        if score > best_score:
            best_score = score
            best_phase = phase
            best_on = on_mean
            best_recall = recall

    return best_score, best_phase, best_on, best_recall


def _best_phase_score(profile: list[float], pitch: float) -> tuple[float, float]:
    score, phase, _, _ = _best_phase_stats(profile, pitch)
    return score, phase


def _score_square_pitch(
    ex_norm: list[float],
    ey_norm: list[float],
    w: int,
    h: int,
    pitch: float,
    *,
    fine: bool = False,
) -> tuple[float, float, float, float]:
    """Score a square pitch across both axes, supporting thin sprites via long-axis fallback."""
    use_x = w >= pitch * 2.5
    use_y = h >= pitch * 2.5
    if not use_x and not use_y:
        return -1e9, 0.0, 0.0, 0.0

    sx, phx, _, rx = _best_phase_stats(ex_norm, pitch, fine=fine) if use_x else (0.0, 0.0, 0.0, 0.0)
    sy, phy, _, ry = _best_phase_stats(ey_norm, pitch, fine=fine) if use_y else (0.0, 0.0, 0.0, 0.0)

    if use_x and use_y:
        total = sx + sy
        avg_recall = 0.5 * (rx + ry)
    elif use_x:
        # Thin horizontal sprite (e.g. health bar): double long-axis score to compare fairly
        total = sx * 1.9
        avg_recall = rx
    else:
        # Thin vertical sprite (e.g. arrow/sword): double long-axis score to compare fairly
        total = sy * 1.9
        avg_recall = ry
    return total, phx, phy, avg_recall


def detect_square_grid(
    image: Image.Image,
    *,
    min_pitch: float = 4.0,
    max_pitch: float = 64.0,
    step: float = 0.25,
) -> dict:
    """Detect the fundamental square virtual pixel pitch and (phase_x, phase_y).

    Uses two-stage coarse (step=0.25) -> fine (step=0.02) search plus sub-harmonic
    disambiguation (p/2, p/3, p/4) so fractional pitches on 96px+ sprites never drift,
    16x16@1K sprites (pitch ~56) work natively, thin sprites use long-axis fallback,
    and already-1:1 small sprites return pitch=1.0 instead of being crushed.
    """
    w, h = image.size
    ex, ey = gradient_energy_profiles(image)
    ex_norm = _cap_profile_spikes(ex)
    ey_norm = _cap_profile_spikes(ey)

    # Allow long-axis pitch up to max(w,h)/3.0 (prevents thin 3x32@16 arrows from clamping!)
    max_valid = min(max_pitch, max(w, h) / 3.0)
    eff_min = min_pitch
    if max_valid < eff_min:
        eff_min = max(2.0, max_valid / 2.0)

    if max_valid < 2.0:
        return {
            "pitch": 1.0,
            "phase_x": 0.0,
            "phase_y": 0.0,
            "contrast_score": 0.0,
            "already_native": True,
            "ex": ex,
            "ey": ey,
        }

    # Stage 1: Adaptive-step coarse scan (fine Stage 2 refines top peaks & sub-harmonics to 0.02px)
    coarse: list[tuple[float, float, float, float, float]] = []
    p = eff_min
    while p <= max_valid + 1e-6:
        total, phx, phy, rec = _score_square_pitch(ex_norm, ey_norm, w, h, p, fine=False)
        coarse.append((total, p, phx, phy, rec))
        p += step if p < 16.0 else (0.5 if p < 32.0 else 1.0)

    if not coarse:
        return {
            "pitch": 1.0,
            "phase_x": 0.0,
            "phase_y": 0.0,
            "contrast_score": 0.0,
            "already_native": True,
            "ex": ex,
            "ey": ey,
        }

    # Pick top 4 distinct coarse peaks PLUS their /2, /3, /4 sub-harmonic neighborhoods
    coarse_sorted = sorted(coarse, key=lambda t: t[0], reverse=True)
    seed_pitches: list[float] = []
    for _, cp, _, _, _ in coarse_sorted:
        if all(abs(cp - sp) >= 1.0 for sp in seed_pitches):
            seed_pitches.append(cp)
            if len(seed_pitches) >= 4:
                break

    expanded_seeds: list[float] = []
    for sp in seed_pitches:
        for div in (1, 2, 3, 4):
            cand = sp / div
            if cand >= max(2.0, eff_min - 0.5) and cand <= max_valid + 0.25:
                if all(abs(cand - existing) >= 0.4 for existing in expanded_seeds):
                    expanded_seeds.append(cand)

    # Stage 2: Fine sub-pixel refinement (step=0.02) around every seed & sub-harmonic
    best_total = -1e9
    best_pitch = seed_pitches[0]
    best_px = 0.0
    best_py = 0.0
    best_recall = 0.0

    for center_p in expanded_seeds:
        lo = max(max(2.0, eff_min - 0.25), center_p - 0.40)
        hi = min(max_valid, center_p + 0.40)
        fp = lo
        while fp <= hi + 1e-6:
            total, phx, phy, rec = _score_square_pitch(ex_norm, ey_norm, w, h, fp, fine=True)
            if total > best_total:
                best_total = total
                best_pitch = fp
                best_px = phx
                best_py = phy
                best_recall = rec
            fp += 0.02

    # Already-1:1 protection: for small sprites (<= 128px), check whether INTERIOR edges
    # (excluding outer canvas borders ex[0]/ex[-1]) actually follow the detected pitch >= 2.
    # True 1:1 pixel art lacks periodic interior grid alignment -> preserve pitch = 1.0!
    already_native = False
    if max(w, h) <= 128 and len(ex) >= 6 and len(ey) >= 6:
        raw_ix = ex[2:-2]
        raw_iy = ey[2:-2]
        med_ix = sorted(raw_ix)[len(raw_ix) // 2]
        med_iy = sorted(raw_iy)[len(raw_iy) // 2]
        flat_contrast = (med_ix >= 1.5 and max(raw_ix) < med_ix * 2.5) and (med_iy >= 1.5 and max(raw_iy) < med_iy * 2.5)
        int_ex = _cap_profile_spikes(raw_ix)
        int_ey = _cap_profile_spikes(raw_iy)
        isx, _, _, irx = _best_phase_stats(int_ex, best_pitch, fine=True) if len(int_ex) >= best_pitch * 2 else (0.0, 0.0, 0.0, 0.0)
        isy, _, _, iry = _best_phase_stats(int_ey, best_pitch, fine=True) if len(int_ey) >= best_pitch * 2 else (0.0, 0.0, 0.0, 0.0)
        if flat_contrast or (isx + isy) <= 0.15 or max(irx, iry) < 0.50:
            already_native = True
            return {
                "pitch": 1.0,
                "phase_x": 0.0,
                "phase_y": 0.0,
                "contrast_score": round(best_total, 3),
                "already_native": True,
                "ex": ex,
                "ey": ey,
            }

    return {
        "pitch": round(best_pitch, 3),
        "phase_x": round(best_px, 3),
        "phase_y": round(best_py, 3),
        "contrast_score": round(best_total, 3),
        "already_native": already_native,
        "ex": ex,
        "ey": ey,
    }


def build_grid_lines(length: int, pitch: float, phase: float, profile: list[float], snap_ratio: float = 0.14) -> list[int]:
    """Generate integer pixel boundary lines covering [0..length], nudging each toward local edge peaks."""
    if pitch <= 1.05:
        return list(range(length + 1))

    start = phase
    while start > pitch * 0.5:
        start -= pitch

    raw_lines: list[float] = []
    pos = start
    while pos < length + pitch * 0.45:
        raw_lines.append(pos)
        pos += pitch

    if len(raw_lines) < 2:
        return [0, length]

    max_nudge = max(1, int(round(pitch * snap_ratio)))
    snapped: list[int] = []
    n_prof = len(profile)

    for idx, rpos in enumerate(raw_lines):
        if idx == 0:
            snapped.append(max(0, int(round(rpos))))
            continue
        if idx == len(raw_lines) - 1:
            snapped.append(min(length, max(snapped[-1] + 1, int(round(rpos)))))
            continue
        center = int(round(rpos))
        lo = max(snapped[-1] + 1, center - max_nudge)
        hi = min(length - 1, center + max_nudge)
        if lo > hi:
            snapped.append(min(length, snapped[-1] + 1))
            continue
        best_i = center
        best_e = -1.0
        for cand in range(lo, hi + 1):
            e = profile[cand] if 0 <= cand < n_prof else 0.0
            weighted = e - 0.15 * abs(cand - rpos)
            if weighted > best_e:
                best_e = weighted
                best_i = cand
        snapped.append(best_i)

    if snapped[0] > 0:
        if snapped[0] >= pitch * 0.45:
            snapped.insert(0, 0)
        else:
            snapped[0] = 0
    if snapped[-1] < length:
        if length - snapped[-1] >= pitch * 0.45:
            snapped.append(length)
        else:
            snapped[-1] = length

    clean = [snapped[0]]
    for v in snapped[1:]:
        if v > clean[-1]:
            clean.append(v)
    return clean


def build_exact_cell_lines(length: int, count: int, profile: list[float], snap_ratio: float = 0.12) -> list[int]:
    """Split [0..length] into exactly `count` cells while nudging interior lines toward local edge peaks."""
    if count < 1:
        raise ValueError("Target grid dimension must be >= 1.")
    if count > length:
        raise ValueError(
            f"Requested target dimension ({count}) exceeds source dimension ({length}). "
            "Rasterize from a higher-resolution source or use a smaller target size."
        )
    if count == length:
        return list(range(length + 1))

    pitch = length / count
    max_nudge = max(0, int(round(pitch * snap_ratio)))
    n_prof = len(profile)
    lines = [0]
    for k in range(1, count):
        ideal = k * pitch
        center = int(round(ideal))
        lo = max(lines[-1] + 1, center - max_nudge)
        hi = min(length - (count - k), center + max_nudge)
        if lo > hi:
            lines.append(min(length - (count - k), lines[-1] + 1))
            continue
        best_i = center
        best_e = -1e9
        for cand in range(lo, hi + 1):
            e = profile[cand] if 0 <= cand < n_prof else 0.0
            weighted = e - 0.25 * abs(cand - ideal)
            if weighted > best_e:
                best_e = weighted
                best_i = cand
        lines.append(best_i)
    lines.append(length)
    return lines


def compute_adaptive_outline_luma(image: Image.Image, alpha_cutoff: int = 128) -> float:
    """Compute an adaptive dark-outline luminance ceiling (thumbnails >256px for <5ms 4K speed)."""
    rgba = image.convert("RGBA")
    if max(rgba.size) > 256:
        sample = rgba.copy()
        sample.thumbnail((256, 256), Image.Resampling.NEAREST)
    else:
        sample = rgba
    lumas = [luminance(px[:3]) for px in flat_data(sample) if px[3] >= alpha_cutoff]
    if not lumas:
        return 60.0
    lumas.sort()
    p05 = lumas[min(len(lumas) - 1, int(len(lumas) * 0.05))]
    return round(max(52.0, min(82.0, p05 + 22.0)), 1)


def sample_cell_color(
    px,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    *,
    alpha_cutoff: int = 128,
    alpha_coverage: float = 0.45,
    preserve_outlines: bool = True,
    outline_luma_max: float = 60.0,
    outline_min_ratio: float = 0.28,
) -> tuple[int, int, int, int]:
    """Sample one crisp pixel color from a virtual grid cell without blending/blurring."""
    cw = max(1, x1 - x0)
    ch = max(1, y1 - y0)

    total = cw * ch
    opaque_all: list[tuple[int, int, int]] = []
    dark_all: list[tuple[int, int, int]] = []

    for y in range(y0, y1):
        for x in range(x0, x1):
            r, g, b, a = px[x, y]
            if a >= alpha_cutoff:
                rgb = (r, g, b)
                opaque_all.append(rgb)
                if luminance(rgb) <= outline_luma_max:
                    dark_all.append(rgb)

    if not opaque_all:
        return (0, 0, 0, 0)

    opaque_ratio = len(opaque_all) / total
    dark_ratio = len(dark_all) / total
    dark_share = len(dark_all) / len(opaque_all)

    # Boundary-aware outline protection: silhouette-edge cells (mixed transparent & opaque)
    # get relaxed dark-stroke retention so thin diagonal 1px outlines survive 32x32 down-rasterization.
    is_boundary_cell = opaque_ratio < 0.95
    if preserve_outlines:
        if is_boundary_cell and dark_ratio >= 0.12 and opaque_ratio >= 0.24 and dark_share >= 0.22:
            dark_all.sort(key=luminance)
            mid = dark_all[len(dark_all) // 2]
            return (mid[0], mid[1], mid[2], 255)
        if dark_ratio >= outline_min_ratio and opaque_ratio >= 0.30 and dark_share >= 0.42:
            dark_all.sort(key=luminance)
            mid = dark_all[len(dark_all) // 2]
            return (mid[0], mid[1], mid[2], 255)

    if opaque_ratio < alpha_coverage:
        return (0, 0, 0, 0)

    # Inner-core crop (middle 60%) avoids edge anti-aliasing between adjacent virtual pixels
    ix0 = x0 + int(cw * 0.2)
    ix1 = max(ix0 + 1, x1 - int(cw * 0.2))
    iy0 = y0 + int(ch * 0.2)
    iy1 = max(iy0 + 1, y1 - int(ch * 0.2))

    core_opaque: list[tuple[int, int, int]] = []
    for y in range(iy0, iy1):
        for x in range(ix0, ix1):
            r, g, b, a = px[x, y]
            if a >= alpha_cutoff:
                core_opaque.append((r, g, b))

    samples = core_opaque if core_opaque else opaque_all

    buckets: dict[tuple[int, int, int], list[tuple[int, int, int]]] = {}
    for rgb in samples:
        key = (rgb[0] // 12, rgb[1] // 12, rgb[2] // 12)
        buckets.setdefault(key, []).append(rgb)

    best_cluster = max(buckets.values(), key=len)
    mr = sum(c[0] for c in best_cluster) / len(best_cluster)
    mg = sum(c[1] for c in best_cluster) / len(best_cluster)
    mb = sum(c[2] for c in best_cluster) / len(best_cluster)
    medoid = min(best_cluster, key=lambda c: (c[0] - mr) ** 2 + (c[1] - mg) ** 2 + (c[2] - mb) ** 2)
    return (medoid[0], medoid[1], medoid[2], 255)


def rasterize_on_grid(
    image: Image.Image,
    x_lines: list[int],
    y_lines: list[int],
    *,
    alpha_cutoff: int = 128,
    alpha_coverage: float = 0.45,
    preserve_outlines: bool = True,
    outline_luma_max: float | None = None,
) -> Image.Image:
    rgba = image.convert("RGBA")
    px = rgba.load()
    gw = len(x_lines) - 1
    gh = len(y_lines) - 1
    luma_max = outline_luma_max if outline_luma_max is not None else compute_adaptive_outline_luma(rgba, alpha_cutoff)
    out = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
    dst = out.load()

    for gy in range(gh):
        y0, y1 = y_lines[gy], y_lines[gy + 1]
        for gx in range(gw):
            x0, x1 = x_lines[gx], x_lines[gx + 1]
            dst[gx, gy] = sample_cell_color(
                px,
                x0,
                y0,
                x1,
                y1,
                alpha_cutoff=alpha_cutoff,
                alpha_coverage=alpha_coverage,
                preserve_outlines=preserve_outlines,
                outline_luma_max=luma_max,
            )
    return out


def rasterize_atlas_cells(
    image: Image.Image,
    grid_cells: tuple[int, int],
    target_size: tuple[int, int],
    *,
    cell_inset: int = 0,
    alpha_cutoff: int = 128,
    alpha_coverage: float = 0.45,
    preserve_outlines: bool = True,
    outline_luma_max: float | None = None,
) -> Image.Image:
    """Rasterize a WxH atlas cell-by-cell with optional inset (strips AI gutters around tiles)."""
    cols, rows = grid_cells
    tw, th = target_size
    if tw % cols != 0 or th % rows != 0:
        raise ValueError(f"--target-size {tw}x{th} must be evenly divisible by --grid-cells {cols}x{rows}.")
    out_cw, out_ch = tw // cols, th // rows
    src_w, src_h = image.size
    src_cw, src_ch = src_w / cols, src_h / rows
    luma_max = outline_luma_max if outline_luma_max is not None else compute_adaptive_outline_luma(image, alpha_cutoff)

    out = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    for r in range(rows):
        for c in range(cols):
            x0 = int(round(c * src_cw)) + cell_inset
            y0 = int(round(r * src_ch)) + cell_inset
            x1 = int(round((c + 1) * src_cw)) - cell_inset
            y1 = int(round((r + 1) * src_ch)) - cell_inset
            if x1 <= x0 or y1 <= y0:
                raise ValueError("--cell-inset is too large for atlas cell dimensions.")
            sub = image.crop((x0, y0, x1, y1))
            ex, ey = gradient_energy_profiles(sub)
            xl = build_exact_cell_lines(sub.width, out_cw, ex)
            yl = build_exact_cell_lines(sub.height, out_ch, ey)
            tile = rasterize_on_grid(
                sub,
                xl,
                yl,
                alpha_cutoff=alpha_cutoff,
                alpha_coverage=alpha_coverage,
                preserve_outlines=preserve_outlines,
                outline_luma_max=luma_max,
            )
            out.paste(tile, (c * out_cw, r * out_ch))
    return out


def build_crisp_palette(
    image: Image.Image | list[Image.Image],
    max_colors: int,
    *,
    locked_colors: list[tuple[int, int, int]] | None = None,
    min_color_dist: float = 180.0,
) -> list[tuple[int, int, int]]:
    """Learn a clean flat pixel-art palette using opponent-color K-means++ (specular & accent safe).

    Accepts either one Image or a list of Images (normalizing each sprite's total pixel weight
    so small sprites on a multi-item sheet get equal palette representation).
    """
    weights: dict[tuple[int, int, int], float] = {}
    images = image if isinstance(image, list) else [image]
    for im in images:
        local_counts: Counter[tuple[int, int, int]] = Counter()
        for r, g, b, a in flat_data(im.convert("RGBA")):
            if a > 0:
                local_counts[(r, g, b)] += 1
        total_px = sum(local_counts.values())
        if total_px == 0:
            continue
        # Equalize weight per image (1000.0 units each) when pooling multiple sprites
        norm = (1000.0 / total_px) if len(images) > 1 else 1.0
        for rgb, cnt in local_counts.items():
            weights[rgb] = weights.get(rgb, 0.0) + cnt * norm

    if not weights:
        return list(locked_colors or [])

    unique = list(weights.keys())
    locked = list(dict.fromkeys(locked_colors or []))
    if len(unique) <= max_colors and not locked and min_color_dist <= 0:
        return sorted(unique, key=luminance)

    k = max(len(locked), min(max_colors, len(unique) + len(locked)))

    centroids: list[tuple[int, int, int]] = list(locked)
    if not centroids:
        # Anchor #1: darkest frequent color (preserves crisp outlines/eyes)
        dark_candidates = sorted(unique, key=lambda c: (luminance(c), -weights[c]))
        centroids.append(dark_candidates[0])

    # Anchor #2: pure/bright specular highlight (neutral whites have saturation=0 and were previously starved!)
    if len(centroids) < k:
        bright_candidates = [c for c in unique if luminance(c) >= 220.0]
        if bright_candidates:
            brightest = max(bright_candidates, key=lambda c: (luminance(c), weights[c]))
            if min(perceptual_dist_sq(brightest, ctr) for ctr in centroids) >= max(min_color_dist, 120.0):
                centroids.append(brightest)

    # Furthest-point perceptual seeding with minimum perceptual spacing stop floor
    while len(centroids) < k:
        best_c = None
        best_score = -1.0
        best_raw_dist = 0.0
        for c in unique:
            min_d = min(perceptual_dist_sq(c, ctr) for ctr in centroids)
            if min_d <= min_color_dist:
                continue
            w_val = math.log1p(weights[c]) * (1.0 + 0.35 * saturation(c))
            score = min_d * w_val
            if score > best_score:
                best_score = score
                best_c = c
                best_raw_dist = min_d
        if best_c is None or best_raw_dist <= min_color_dist:
            break
        centroids.append(best_c)

    # Weighted K-means iterations (keeping locked colors fixed)
    num_locked = len(locked)
    for _ in range(12):
        sums = [[0.0, 0.0, 0.0, 0.0] for _ in range(len(centroids))]
        for c, w_val in weights.items():
            best_idx = min(range(len(centroids)), key=lambda i: perceptual_dist_sq(c, centroids[i]))
            sums[best_idx][0] += c[0] * w_val
            sums[best_idx][1] += c[1] * w_val
            sums[best_idx][2] += c[2] * w_val
            sums[best_idx][3] += w_val

        changed = False
        for i in range(num_locked, len(centroids)):
            wt = sums[i][3]
            if wt > 0:
                new_c = (
                    int(round(sums[i][0] / wt)),
                    int(round(sums[i][1] / wt)),
                    int(round(sums[i][2] / wt)),
                )
                if new_c != centroids[i]:
                    centroids[i] = new_c
                    changed = True
        if not changed:
            break

    # Merge any non-locked centroids that converged closer than min_color_dist
    merged: list[tuple[int, int, int]] = list(centroids[:num_locked])
    for c in centroids[num_locked:]:
        if all(perceptual_dist_sq(c, m) >= min_color_dist for m in merged):
            merged.append(c)

    dedup = list(dict.fromkeys(merged))
    return sorted(dedup, key=luminance)


def map_to_palette(image: Image.Image, palette: list[tuple[int, int, int]]) -> Image.Image:
    """Nearest opponent-color RGB mapping with ZERO dithering, strict binary alpha."""
    if not palette:
        raise ValueError("Palette must contain at least one color.")
    rgba = image.convert("RGBA")
    cache: dict[tuple[int, int, int], tuple[int, int, int]] = {}
    out_px = []
    for r, g, b, a in flat_data(rgba):
        if a == 0:
            out_px.append((0, 0, 0, 0))
            continue
        rgb = (r, g, b)
        mapped = cache.get(rgb)
        if mapped is None:
            mapped = min(palette, key=lambda p: perceptual_dist_sq(rgb, p))
            cache[rgb] = mapped
        out_px.append((mapped[0], mapped[1], mapped[2], 255))
    res = Image.new("RGBA", rgba.size)
    res.putdata(out_px)
    return res


def cleanup_pixel_art(
    image: Image.Image,
    *,
    remove_orphans: bool = True,
    despeckle: bool = False,
    outline_color: tuple[int, int, int] | None = None,
    outline_mode: str = "exterior",
    outline_luma_max: float = 65.0,
    trim: bool = True,
) -> tuple[Image.Image, dict]:
    """Remove 1px floating orphans, safe low-contrast interior specks, and optional crisp 1px outline."""
    rgba = image.convert("RGBA")
    w, h = rgba.size
    stats = {"orphans_removed": 0, "specks_cleaned": 0, "outline_pixels_added": 0}

    if remove_orphans:
        src = rgba.load()
        out = rgba.copy()
        dst = out.load()
        # Protect single-pixel 1x1 images from self-erasing completely
        opaque_count = rgba.getchannel("A").histogram()[255]
        if opaque_count > 1:
            for y in range(h):
                for x in range(w):
                    if src[x, y][3] == 0:
                        continue
                    has_nb = False
                    for ny in (y - 1, y, y + 1):
                        if 0 <= ny < h:
                            for nx in (x - 1, x, x + 1):
                                if 0 <= nx < w and not (nx == x and ny == y) and src[nx, ny][3] > 0:
                                    has_nb = True
                                    break
                        if has_nb:
                            break
                    if not has_nb:
                        dst[x, y] = (0, 0, 0, 0)
                        stats["orphans_removed"] += 1
        rgba = out

    if despeckle:
        src = rgba.load()
        out = rgba.copy()
        dst = out.load()
        for y in range(1, h - 1):
            for x in range(1, w - 1):
                c = src[x, y]
                if c[3] == 0:
                    continue
                # 8-connected isolation guard: NEVER touch 1px diagonal strokes!
                neighbors = [
                    src[x - 1, y - 1], src[x, y - 1], src[x + 1, y - 1],
                    src[x - 1, y],                    src[x + 1, y],
                    src[x - 1, y + 1], src[x, y + 1], src[x + 1, y + 1],
                ]
                nb0 = neighbors[0]
                if nb0[3] > 0 and all(nb == nb0 for nb in neighbors) and c != nb0:
                    # Low-contrast noise guard: NEVER erase high-contrast eyes, glints, rivets, or speculars!
                    if (
                        abs(luminance(c[:3]) - luminance(nb0[:3])) < 35.0
                        and perceptual_dist_sq(c[:3], nb0[:3]) < 2500.0
                    ):
                        dst[x, y] = nb0
                        stats["specks_cleaned"] += 1
        rgba = out

    if outline_color is not None:
        oc = (outline_color[0], outline_color[1], outline_color[2], 255)
        if outline_mode == "repair":
            # Multi-pass (up to 4 passes) silhouette gap seal: closes 3-5px consecutive diagonal
            # gaps completely without ever thickening intact borders or bleeding inward!
            for _ in range(4):
                src = rgba.load()
                out = rgba.copy()
                dst = out.load()
                pass_added = 0
                for y in range(h):
                    for x in range(w):
                        c = src[x, y]
                        if c[3] == 0:
                            continue
                        touches_trans = False
                        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                            if nx < 0 or nx >= w or ny < 0 or ny >= h or src[nx, ny][3] == 0:
                                touches_trans = True
                                break
                        if not touches_trans:
                            continue
                        if luminance(c[:3]) <= outline_luma_max + 15.0:
                            continue
                        dark_nb = 0
                        for ny in range(max(0, y - 1), min(h, y + 2)):
                            for nx in range(max(0, x - 1), min(w, x + 2)):
                                if (nx != x or ny != y) and src[nx, ny][3] > 0 and luminance(src[nx, ny][:3]) <= outline_luma_max + 15.0:
                                    dark_nb += 1
                        if dark_nb >= 1:
                            dst[x, y] = oc
                            pass_added += 1
                rgba = out
                stats["outline_pixels_added"] += pass_added
                if pass_added == 0:
                    break
        elif outline_mode == "exterior":
            padded = Image.new("RGBA", (w + 2, h + 2), (0, 0, 0, 0))
            padded.paste(rgba, (1, 1))
            pw, ph = padded.size
            src = padded.load()
            out = padded.copy()
            dst = out.load()
            for y in range(ph):
                for x in range(pw):
                    if src[x, y][3] > 0:
                        continue
                    for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                        if 0 <= nx < pw and 0 <= ny < ph and src[nx, ny][3] > 0:
                            dst[x, y] = oc
                            stats["outline_pixels_added"] += 1
                            break
            rgba = out
        else:
            raise ValueError(f"Unknown outline_mode: {outline_mode!r}")

    if trim:
        bbox = rgba.getchannel("A").getbbox()
        if bbox:
            rgba = rgba.crop(bbox)
    return rgba, stats


def fit_on_canvas(image: Image.Image, target_size: tuple[int, int], align: str = "bottom") -> Image.Image:
    cw, ch = target_size
    if image.width > cw or image.height > ch:
        raise ValueError(f"Rasterized sprite {image.size} exceeds requested canvas {target_size}.")
    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    x = (cw - image.width) // 2
    if align == "bottom":
        y = ch - image.height
    elif align == "top":
        y = 0
    else:
        y = (ch - image.height) // 2
    canvas.paste(image, (x, y))
    return canvas


def audit_pixel_art(image: Image.Image, *, max_dim: int = 256) -> dict:
    rgba = image.convert("RGBA")
    data = flat_data(rgba)
    alpha_hist = rgba.getchannel("A").histogram()
    soft = sum(alpha_hist[1:255])
    opaque_px = alpha_hist[255]
    opaque_colors = {px[:3] for px in data if px[3] > 0}
    w, h = rgba.size
    px = rgba.load()
    orphans = 0
    if opaque_px > 1:
        for y in range(h):
            for x in range(w):
                if px[x, y][3] == 0:
                    continue
                nb = False
                for ny in (y - 1, y, y + 1):
                    if 0 <= ny < h:
                        for nx in (x - 1, x, x + 1):
                            if 0 <= nx < w and not (nx == x and ny == y) and px[nx, ny][3] > 0:
                                nb = True
                                break
                    if nb:
                        break
                if not nb:
                    orphans += 1

    passes = (
        opaque_px > 0
        and soft == 0
        and orphans == 0
        and 1 <= len(opaque_colors) <= 64
        and max(w, h) <= max_dim
    )
    return {
        "native_size": [w, h],
        "unique_colors": len(opaque_colors),
        "soft_alpha_pixels": soft,
        "orphan_pixels": orphans,
        "opaque_pixels": opaque_px,
        "palette_hex": [to_hex(c) for c in sorted(opaque_colors, key=luminance)],
        "passes_pixel_art_gate": passes,
    }


def load_preset_post_process(preset_path: Path) -> dict:
    raw = json.loads(preset_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid preset JSON: {preset_path}")
    pp = raw.get("post_process") or {}
    if pp.get("rasterize") is False:
        raise ValueError(
            f"Preset {preset_path.name!r} is configured for detailed/HD art (rasterize: false) "
            "and must not be passed to pixelize_sprite.py."
        )
    merged = dict(pp)
    if raw.get("hex_palette") and "palette" not in merged:
        merged["hex_palette"] = raw["hex_palette"]
    return merged


def pixelize_sprite(
    input_path: Path,
    output_path: Path,
    *,
    pitch: float | None = None,
    target_width: int | None = None,
    target_height: int | None = None,
    target_size: tuple[int, int] | None = None,
    fit_inside: tuple[int, int] | None = None,
    fit_canvas: tuple[int, int] | None = None,
    align: str = "bottom",
    colors: int = 24,
    palette: list[tuple[int, int, int]] | None = None,
    lock_colors: list[tuple[int, int, int]] | None = None,
    min_color_dist: float = 280.0,
    alpha_cutoff: int = 128,
    alpha_coverage: float = 0.45,
    preserve_outlines: bool = True,
    outline_luma_max: float | None = None,
    key_bg: bool = False,
    bg_tolerance: int = 24,
    remove_orphans: bool = True,
    despeckle: bool = False,
    outline: str | None = None,
    outline_mode: str = "exterior",
    no_trim: bool | None = None,
    grid_cells: tuple[int, int] | None = None,
    cell_inset: int = 0,
    preview_out: Path | None = None,
    preview_scale: int = 8,
    min_pitch: float = 4.0,
    max_pitch: float = 64.0,
    max_audit_dim: int = 256,
) -> dict:
    if colors < 0:
        raise ValueError("--colors must be >= 0.")
    if lock_colors and colors == 0 and not palette:
        raise ValueError("--lock-colors cannot be used with --colors 0.")
    if not 0 <= alpha_cutoff <= 255:
        raise ValueError("--alpha-cutoff must be between 0 and 255.")
    if cell_inset < 0:
        raise ValueError("--cell-inset must be >= 0.")

    # Auto-default no_trim=True when an explicit --target-size or --grid-cells atlas is given
    effective_no_trim = no_trim if no_trim is not None else (target_size is not None or grid_cells is not None)
    warnings: list[str] = []

    with Image.open(input_path) as raw:
        src = raw.convert("RGBA")

    if key_bg:
        src = flood_remove_exterior_bg(src, tolerance=bg_tolerance)

    src = defringe_semi_transparent(src)

    if effective_no_trim:
        working = src
    else:
        mask = src.getchannel("A").point(lambda a: 255 if a >= alpha_cutoff else 0)
        bbox = mask.getbbox()
        if not bbox:
            raise ValueError("Source image has no opaque pixels above alpha_cutoff.")
        working = src.crop(bbox)

    tw, th = working.size

    # Reserve 2px exterior outline headroom when sizing to fit a box/canvas with exterior outline
    reserve = 2 if (outline and outline_mode == "exterior") else 0

    # If fit_canvas is set without any explicit sizing flag, automatically fit inside fit_canvas!
    if fit_canvas and not any((target_size, target_width, target_height, fit_inside, pitch)):
        fit_inside = fit_canvas

    eff_luma_max = outline_luma_max if outline_luma_max is not None else compute_adaptive_outline_luma(working, alpha_cutoff)
    detected_pitch: float | None = None
    contrast_score: float | None = None

    if grid_cells:
        if not target_size:
            raise ValueError("--grid-cells requires --target-size (e.g. --grid-cells 4x4 --target-size 128x128).")
        pixel_img = rasterize_atlas_cells(
            working,
            grid_cells,
            target_size,
            cell_inset=cell_inset,
            alpha_cutoff=alpha_cutoff,
            alpha_coverage=alpha_coverage,
            preserve_outlines=preserve_outlines,
            outline_luma_max=eff_luma_max,
        )
        detected_pitch = round((tw / target_size[0] + th / target_size[1]) / 2.0, 3)
    else:
        ex, ey = gradient_energy_profiles(working)
        ex_norm = _cap_profile_spikes(ex)
        ey_norm = _cap_profile_spikes(ey)

        if target_size:
            gw, gh = target_size
            if reserve and fit_canvas:
                gw = max(1, gw - reserve)
                gh = max(1, gh - reserve)
            x_lines = build_exact_cell_lines(tw, gw, ex)
            y_lines = build_exact_cell_lines(th, gh, ey)
            detected_pitch = round((tw / gw + th / gh) / 2.0, 3)
        elif fit_inside:
            avail_w = max(1, fit_inside[0] - reserve)
            avail_h = max(1, fit_inside[1] - reserve)
            scale = min(avail_w / tw, avail_h / th)
            gw = max(1, min(avail_w, int(round(tw * scale))))
            gh = max(1, min(avail_h, int(round(th * scale))))
            x_lines = build_exact_cell_lines(tw, gw, ex)
            y_lines = build_exact_cell_lines(th, gh, ey)
            detected_pitch = round((tw / gw + th / gh) / 2.0, 3)
        elif target_height or target_width:
            if target_height and not target_width:
                gh = max(1, target_height - (reserve if fit_canvas and target_height >= fit_canvas[1] else 0))
                gw = max(1, int(round(gh * (tw / th))))
                if fit_canvas and gw + reserve > fit_canvas[0]:
                    # Auto-contain gracefully instead of crashing on wide sprites!
                    avail_w = max(1, fit_canvas[0] - reserve)
                    gw = avail_w
                    gh = max(1, int(round(gw * (th / tw))))
            elif target_width and not target_height:
                gw = max(1, target_width - (reserve if fit_canvas and target_width >= fit_canvas[0] else 0))
                gh = max(1, int(round(gw * (th / tw))))
                if fit_canvas and gh + reserve > fit_canvas[1]:
                    avail_h = max(1, fit_canvas[1] - reserve)
                    gh = avail_h
                    gw = max(1, int(round(gh * (tw / th))))
            else:
                gw = max(1, target_width - (reserve if fit_canvas and target_width >= fit_canvas[0] else 0))
                gh = max(1, target_height - (reserve if fit_canvas and target_height >= fit_canvas[1] else 0))
            x_lines = build_exact_cell_lines(tw, gw, ex)
            y_lines = build_exact_cell_lines(th, gh, ey)
            detected_pitch = round((tw / gw + th / gh) / 2.0, 3)
        elif pitch is not None:
            if pitch < 1.0:
                raise ValueError("--pitch must be >= 1.0")
            if pitch <= 1.05:
                x_lines = list(range(tw + 1))
                y_lines = list(range(th + 1))
            else:
                _, phx = _best_phase_score(ex_norm, pitch)
                _, phy = _best_phase_score(ey_norm, pitch)
                x_lines = build_grid_lines(tw, pitch, phx, ex)
                y_lines = build_grid_lines(th, pitch, phy, ey)
            detected_pitch = round(pitch, 3)
        else:
            grid = detect_square_grid(working, min_pitch=min_pitch, max_pitch=max_pitch)
            detected_pitch = grid["pitch"]
            contrast_score = grid["contrast_score"]
            x_lines = build_grid_lines(tw, grid["pitch"], grid["phase_x"], grid["ex"])
            y_lines = build_grid_lines(th, grid["pitch"], grid["phase_y"], grid["ey"])

        if detected_pitch is not None and 1.05 < detected_pitch < 2.0:
            warnings.append(
                f"Effective pitch ({detected_pitch}) is below 2.0; down-rasterizing an already-1:1 sprite "
                "can pinch thin details; rasterize from the raw high-resolution image instead."
            )

        pixel_img = rasterize_on_grid(
            working,
            x_lines,
            y_lines,
            alpha_cutoff=alpha_cutoff,
            alpha_coverage=alpha_coverage,
            preserve_outlines=preserve_outlines,
            outline_luma_max=eff_luma_max,
        )

    # Resolve outline color BEFORE palette budgeting so --outline stays strictly within --colors!
    outline_rgb = None
    if outline:
        if outline.lower() == "auto":
            opaque_cols = [px[:3] for px in flat_data(pixel_img) if px[3] > 0]
            if opaque_cols:
                darkest = min(opaque_cols, key=luminance)
                outline_rgb = (max(0, darkest[0] // 2), max(0, darkest[1] // 2), max(0, darkest[2] // 2))
        else:
            outline_rgb = parse_hex(outline)

    if palette:
        active_palette = list(palette)
        if outline_rgb and outline_rgb not in active_palette:
            # Snap outline to nearest palette color if strict palette was given, or include if space
            outline_rgb = min(active_palette, key=lambda p: perceptual_dist_sq(outline_rgb, p))
        pixel_img = map_to_palette(pixel_img, active_palette)
    elif colors > 0:
        effective_locks = list(lock_colors or [])
        if outline_rgb and outline_rgb not in effective_locks:
            effective_locks.append(outline_rgb)
        active_palette = build_crisp_palette(
            pixel_img,
            colors,
            locked_colors=effective_locks,
            min_color_dist=min_color_dist,
        )
        pixel_img = map_to_palette(pixel_img, active_palette)

    pixel_img, cleanup_stats = cleanup_pixel_art(
        pixel_img,
        remove_orphans=remove_orphans,
        despeckle=despeckle,
        outline_color=outline_rgb,
        outline_mode=outline_mode,
        outline_luma_max=eff_luma_max,
        trim=not effective_no_trim,
    )

    if fit_canvas:
        pixel_img = fit_on_canvas(pixel_img, fit_canvas, align=align)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    pixel_img.save(output_path, optimize=True)

    preview_info = None
    if preview_out:
        scale = max(1, preview_scale)
        preview = pixel_img.resize((pixel_img.width * scale, pixel_img.height * scale), Image.Resampling.NEAREST)
        preview_out.parent.mkdir(parents=True, exist_ok=True)
        preview.save(preview_out, optimize=True)
        preview_info = {"path": str(preview_out), "scale": scale, "size": list(preview.size)}

    audit = audit_pixel_art(pixel_img, max_dim=max(max_audit_dim, *(target_size or (0, 0))))
    return {
        "source": input_path.name,
        "source_size": list(src.size),
        "trimmed_source_size": [tw, th],
        "output": str(output_path),
        "sha12": sha12_file(output_path),
        "file_size_bytes": output_path.stat().st_size,
        "detected_pitch": detected_pitch,
        "grid_contrast_score": contrast_score,
        "outline_luma_max": eff_luma_max,
        "cleanup": cleanup_stats,
        "warnings": warnings,
        "preview": preview_info,
        "audit": audit,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="High-res AI pixel-art PNG/JPG to rasterize")
    parser.add_argument("--output", type=Path, required=True, help="Destination path for true 1:1 pixel-art PNG")
    parser.add_argument("--preset", type=Path, help="Optional SpriteSkills preset JSON to load post_process defaults")
    parser.add_argument("--pitch", type=float, help="Explicit virtual pixel pitch in source pixels (skips auto-detect)")
    parser.add_argument("--target-width", type=int, help="Exact target 1:1 sprite width in pixels (aspect-preserving)")
    parser.add_argument("--target-height", type=int, help="Exact target 1:1 sprite height in pixels (aspect-preserving)")
    parser.add_argument("--target-size", help="Exact target 1:1 grid dimensions WxH (e.g. 128x128; implies --no-trim)")
    parser.add_argument("--fit-inside", help="Aspect-preserving longest-side fit inside WxH (e.g. 32x32)")
    parser.add_argument("--fit-canvas", help="Optional final padded canvas WxH (e.g. 32x32, 64x64)")
    parser.add_argument("--align", choices=("bottom", "center", "top"), default=None, help="Canvas anchor when --fit-canvas is set")
    parser.add_argument("--colors", type=int, default=None, help="Max flat palette colors via opponent-color K-means++ (0 disables; default 24)")
    parser.add_argument("--palette", help="Exact comma-separated #RRGGBB hex palette (overrides --colors)")
    parser.add_argument("--lock-colors", help="Comma-separated #RRGGBB hex colors forced into learned palette")
    parser.add_argument("--min-color-dist", type=float, default=280.0, help="Min opponent-color perceptual distance² between learned colors (default 280)")
    parser.add_argument("--alpha-cutoff", type=int, default=None, help="Binary alpha cutoff (0-255; default 128)")
    parser.add_argument("--alpha-coverage", type=float, default=0.45, help="Min opaque fraction per cell (0-1; default 0.45)")
    parser.add_argument("--no-outline-preserve", action="store_true", help="Disable thin dark-outline cell priority")
    parser.add_argument("--outline-luma-max", type=float, help="Max luminance for dark-outline protection (default: adaptive)")
    parser.add_argument("--key-bg", action="store_true", help="Flood-fill remove exterior solid background from borders")
    parser.add_argument("--bg-tolerance", type=int, default=24, help="Color tolerance for --key-bg (default 24)")
    parser.add_argument("--no-remove-orphans", action="store_true", help="Keep isolated 1px speckles")
    parser.add_argument("--despeckle", action="store_true", default=None, help="Clean isolated 8-connected low-contrast interior noise")
    parser.add_argument("--outline", default=None, help="Add or repair crisp 1px contour (#RRGGBB or 'auto')")
    parser.add_argument("--outline-mode", choices=("exterior", "repair"), default=None, help="exterior adds outer 1px border; repair seals broken silhouette gaps")
    trim_group = parser.add_mutually_exclusive_group()
    trim_group.add_argument("--no-trim", action="store_true", help="Disable pre- and post-trimming (preserves exact atlas coordinates)")
    trim_group.add_argument("--trim", choices=("tightest", "none"), help="Explicit trim mode (tightest or none)")
    parser.add_argument("--grid-cells", help="Optional WxH atlas cell layout for per-cell gutter stripping (e.g. 4x4)")
    parser.add_argument("--cell-inset", type=int, default=0, help="Source pixels to strip inside each --grid-cells boundary")
    parser.add_argument("--min-pitch", type=float, default=4.0, help="Min pitch for auto grid detection")
    parser.add_argument("--max-pitch", type=float, default=64.0, help="Max pitch for auto grid detection (default 64)")
    parser.add_argument("--preview-out", type=Path, help="Optional crisp NEAREST-upscaled preview PNG path")
    parser.add_argument("--preview-scale", type=int, default=None, help="Integer zoom factor for --preview-out (default 8)")
    args = parser.parse_args(argv)

    try:
        pp = load_preset_post_process(args.preset) if args.preset else {}

        t_size_str = args.target_size or pp.get("target_size")
        t_size = parse_size(t_size_str) if isinstance(t_size_str, str) else None
        fit_in_str = args.fit_inside or pp.get("fit_inside")
        fit_in = parse_size(fit_in_str) if isinstance(fit_in_str, str) else None
        fit_can_str = args.fit_canvas or pp.get("fit_canvas")
        f_canvas = parse_size(fit_can_str) if isinstance(fit_can_str, str) else None
        t_height = args.target_height if args.target_height is not None else (pp.get("target_height") if not fit_in and not t_size else None)
        t_width = args.target_width if args.target_width is not None else pp.get("target_width")
        align = args.align or pp.get("align") or "bottom"
        colors = args.colors if args.colors is not None else int(pp.get("colors", 24))
        pp_cut = pp.get("binary_alpha_cutoff")
        alpha_cutoff = args.alpha_cutoff if args.alpha_cutoff is not None else (int(pp_cut) if pp_cut is not None else 128)
        despeckle = args.despeckle if args.despeckle is not None else bool(pp.get("despeckle", False))
        outline = args.outline if args.outline is not None else pp.get("outline")
        outline_mode = args.outline_mode or pp.get("outline_mode") or "exterior"
        preview_scale = args.preview_scale if args.preview_scale is not None else int(pp.get("preview_scale", 8))

        if args.no_trim:
            no_trim_opt: bool | None = True
        elif args.trim == "none":
            no_trim_opt = True
        elif args.trim == "tightest":
            no_trim_opt = False
        elif pp.get("trim") == "none":
            no_trim_opt = True
        else:
            no_trim_opt = None

        pal = None
        if args.palette is not None:
            raw_items = [c.strip() for c in args.palette.split(",") if c.strip()]
            if not raw_items:
                raise ValueError("--palette cannot be empty.")
            pal = [parse_hex(c) for c in raw_items]
        elif pp.get("hex_palette"):
            pal = [parse_hex(c) for c in pp["hex_palette"]]

        lock = None
        if args.lock_colors is not None:
            raw_locks = [c.strip() for c in args.lock_colors.split(",") if c.strip()]
            if not raw_locks:
                raise ValueError("--lock-colors cannot be empty.")
            lock = [parse_hex(c) for c in raw_locks]

        g_cells = parse_size(args.grid_cells) if args.grid_cells else None

        report = pixelize_sprite(
            args.input,
            args.output,
            pitch=args.pitch,
            target_width=t_width,
            target_height=t_height,
            target_size=t_size,
            fit_inside=fit_in,
            fit_canvas=f_canvas,
            align=align,
            colors=colors,
            palette=pal,
            lock_colors=lock,
            min_color_dist=args.min_color_dist,
            alpha_cutoff=alpha_cutoff,
            alpha_coverage=args.alpha_coverage,
            preserve_outlines=not args.no_outline_preserve,
            outline_luma_max=args.outline_luma_max,
            key_bg=args.key_bg,
            bg_tolerance=args.bg_tolerance,
            remove_orphans=not args.no_remove_orphans,
            despeckle=despeckle,
            outline=outline,
            outline_mode=outline_mode,
            no_trim=no_trim_opt,
            grid_cells=g_cells,
            cell_inset=args.cell_inset,
            preview_out=args.preview_out,
            preview_scale=preview_scale,
            min_pitch=args.min_pitch,
            max_pitch=args.max_pitch,
        )
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        parser.exit(2, f"{exc}\n")

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
