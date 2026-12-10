---
name: spriteskills-polish-sprites
description: "Rasterize, audit, and polish local RGBA sprites and horizontal animation spritesheets offline. Mandatory 1:1 pixel-art rasterization (pixelize_sprite.py) with virtual grid pitch recovery, anti-mixel cell sampling, opponent-color flat palette reduction, plus binary-alpha cutoff comparison (compare_alpha.py), defringing, and 1 px orphan cleanup."
---

# SpriteSkills polish and rasterize sprites

Use this skill with `spriteskills-workflow-essentials` to turn raw AI-generated sprites into zero-mixel 1:1 pixel art (`pixelize_sprite.py`) and to inspect or clean alpha edges on HD cutouts and spritesheets (`compare_alpha.py`) offline.

## Choose the right tool

| Asset type | Required tool | Goal |
| :--- | :--- | :--- |
| Pixel art (`pixel` mode, mandatory) | `$SKILLS_ROOT/spriteskills-polish-sprites/scripts/pixelize_sprite.py` | Recover the virtual pixel grid, remove mixels and sub-pixel noise, snap to 1:1 pixels with a flat opponent-color palette (12 to 32 colors), 0 soft alpha, and 0 orphans. |
| Detailed or HD art (`detailed` mode), or raw alpha audit | `$SKILLS_ROOT/spriteskills-polish-sprites/scripts/compare_alpha.py` | Compare binary-alpha cutoffs on light (`#EEEEEE`) and dark (`#222222`) backgrounds, defringe halos, and remove 1 px orphan debris. |

## Workflow 1: 1:1 pixel-art rasterization (`pixelize_sprite.py`)

Raw 1024x1024 AI pixel art contains mixels, tens of thousands of sub-pixel shades, 300 to 800 KB PNGs, and soft fringes. `pixelize_sprite.py` fixes these deterministically using Pillow with zero network calls:

1. **Two-stage grid pitch and phase recovery (`detect_square_grid`).** Scans `min_pitch` to `64.0` coarsely at step 0.25 to 1.0, then refines top peaks and their `/2`, `/3`, and `/4` sub-harmonics at step 0.02. It recovers fractional pitches such as `5.33` and `10.67` on 96x96 grids, pitch `56` on 14x14 sprites at 1K, thin 3x32 arrows via a long-axis fallback, and already-1:1 small sprites at `pitch=1.0`.
2. **Inner-core medoid sampling and boundary outline protection.** Samples the interior 60% of each virtual cell with dominant mode-bin medoids instead of area averaging. It protects dark and colored outer contours using an adaptive `outline_luma_max` derived from the sprite's dark 5th-percentile luminance, overrideable with `--outline-luma-max`.
3. **Opponent-color palette reduction with zero dithering.** Anchors darkest outlines and bright neutral specular highlights (`luma >= 220`), computes opponent-color distance so pale highlights do not cross hues, and applies `--min-color-dist` (default `280`) so flat sprites do not split into near-duplicate shades.
4. **Safe hygiene and automated audit.** `--despeckle` uses 8-connected isolation and low-contrast guards to remove isolated interior noise while preserving 1 px diagonal strokes, bright eye glints, rivets, and specular dots. `--outline` stays within the `--colors` budget, reserves 2 px of canvas headroom, and supports `--outline-mode exterior` (add a 1 px outer contour) and `--outline-mode repair` (seal broken silhouette gaps without thickening intact outlines).

### Common commands

```bash
# 1. Auto-recover exact native virtual pixel grid + crisp 8x inspection preview:
python3 "$SKILLS_ROOT/spriteskills-polish-sprites/scripts/pixelize_sprite.py" \
  --input raw_creeper.png \
  --output assets/sprites/christmas_creeper.png \
  --preview-out tmp/christmas_creeper_8x.png --preview-scale 8 \
  --colors 20 --despeckle

# 2. Aspect-preserving fit into exact 32x32 or 64x64 canvas (safe for BOTH tall & wide sprites!):
python3 "$SKILLS_ROOT/spriteskills-polish-sprites/scripts/pixelize_sprite.py" \
  --input raw_item.png \
  --output assets/icons/bread_32.png \
  --fit-inside 32x32 --fit-canvas 32x32 --align center \
  --colors 16 --despeckle \
  --preview-out tmp/bread_32_8x.png --preview-scale 8

# 3. Repair broken 1px diagonal outlines after 32x32 down-rasterization (without thickening!):
python3 "$SKILLS_ROOT/spriteskills-polish-sprites/scripts/pixelize_sprite.py" \
  --input raw_sword.png \
  --output assets/icons/sword_32.png \
  --fit-inside 32x32 --fit-canvas 32x32 --align center \
  --colors 16 --outline "#142414" --outline-mode repair --despeckle

# 4. Share outline + specular highlights across varied-hue items (--lock-colors),
#    OR lock to a full multi-hue master sheet palette (--palette):
python3 "$SKILLS_ROOT/spriteskills-polish-sprites/scripts/pixelize_sprite.py" \
  --input raw_sword.png --output assets/icons/sword.png \
  --lock-colors "#142414,#F4FAF2" --colors 16 --despeckle

# 5. Rasterize an exact 4x4 tileset atlas without trimming cell boundaries (--target-size implies --no-trim;
#    optionally pass --grid-cells 4x4 --cell-inset N to strip AI gutters around cells):
python3 "$SKILLS_ROOT/spriteskills-polish-sprites/scripts/pixelize_sprite.py" \
  --input raw_tileset.png --output assets/tiles/grass_4x4.png \
  --target-size 128x128 --colors 16 --despeckle

# 6. Load settings directly from a SpriteSkills JSON preset:
python3 "$SKILLS_ROOT/spriteskills-polish-sprites/scripts/pixelize_sprite.py" \
  --input raw_icon.png --output assets/icons/gem.png \
  --preset "$SKILLS_ROOT/spriteskills-use-presets/presets/pixel-sprite-32.json" \
  --preview-out tmp/gem_8x.png

# 7. Solid opaque background input (border flood-fill preserves interior white pom-poms/eyes!):
python3 "$SKILLS_ROOT/spriteskills-polish-sprites/scripts/pixelize_sprite.py" \
  --input solid_bg_sprite.png --output assets/sprites/clean.png \
  --key-bg --bg-tolerance 24 --colors 20 --despeckle
```

### Mandatory pixel-art audit checklist

Verify both the JSON `audit` output and the `--preview-out` (8x `NEAREST`) image visually:
- `audit.passes_pixel_art_gate == true` (rejects blank 0-pixel PNGs)
- `audit.opaque_pixels > 0`, `audit.soft_alpha_pixels == 0`, and `audit.orphan_pixels == 0`
- `audit.unique_colors` stays bounded (at most 24 for 16-bit sprites, at most 16 for 32 px icons)
- `warnings` is empty (no `< 2.0` double-rasterization warning)
- Visual inspection at 8x shows continuous outlines, intact eyes and speculars, zero mixels, and zero cross-hue highlight bleed

## Workflow 2: light and dark alpha inspection (`compare_alpha.py`)

Use `$SKILLS_ROOT/spriteskills-polish-sprites/scripts/compare_alpha.py` for detailed or HD cutouts, alpha-cutoff checks before rasterization, and horizontal animation sheets:

```bash
# Generate light (#EEEEEE) and dark (#222222) contact sheet across candidate cutoffs:
python3 "$SKILLS_ROOT/spriteskills-polish-sprites/scripts/compare_alpha.py" \
  --source assets/raw/badge.png \
  --output-dir tmp/alpha-check \
  --cutoffs 48 80 112 144 176 \
  --defringe --remove-orphans

# Apply chosen cutoff:
python3 "$SKILLS_ROOT/spriteskills-polish-sprites/scripts/compare_alpha.py" \
  --source assets/raw/badge.png \
  --apply-cutoff 128 --defringe --remove-orphans \
  --save-to assets/ui/badge.png
```

`compare_alpha.py` also accepts `--input` as an alias for `--source`, `--preview-crop left,top,right,bottom`, and `--frame-count N --frame-width W --frame-height H` for horizontal animation sheets.
