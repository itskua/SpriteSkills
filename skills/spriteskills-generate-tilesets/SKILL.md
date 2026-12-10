---
name: spriteskills-generate-tilesets
description: "Tileset and seamless texture generation guide for SpriteSkills using Nano Banana 3 (gemini-nano-banana-3). Covers zero-gutter visual templates (generate_dual_grid_template.py) for top-down 15-piece dual-grid 4x4 tilesets, platformer 16-piece autotiles, isometric tiles, single-tile repair, mandatory 1:1 rasterization, and offline seam and wrap verification (verify_tileset.py)."
---

# SpriteSkills generate tilesets

Use this skill to generate seamless terrain tilesets and repeating textures with Nano Banana 3 (`gemini-nano-banana-3`), rasterize them to 1:1 tile dimensions without cell drift, and verify tiling seams offline before shipping. Pair it with `spriteskills-workflow-essentials` and `spriteskills-use-dual-grid-tilesets`.

## Supported layouts and defaults

| Layout | Perspective | Atlas grid | Target 1:1 atlas size | Best for |
| :--- | :--- | :--- | :--- | :--- |
| 15-piece dual-grid (default) | `topdown` | `4x4` (`FRAME_BY_MASK`) | `128x128` (`32x32` tiles) or `64x64` (`16x16`) | Top-down RPGs, sims, survival maps |
| 16-piece platformer autotile | `platformer` | `4x4` | `128x128` (`32x32` tiles) | Side-view ground, ledges, walls, ceilings |
| Isometric terrain pack | `isometric` | `3x5` or `2x4` | `96x160` or `128x256` | Tactical RPGs, isometric builders |
| Seamless material texture | `topdown` or `flat` | `1x1` seamless wrap | `32x32` to `128x128` (pixel) or `512x512` (HD) | Ground fill, water, stone wall, web textures |

## Mandatory dual-grid workflow

Do not prompt Nano Banana 3 for a 4x4 15-piece dual-grid tileset from text alone. Text-only prompts produce scrambled 3x3 layouts or add 16 px translucent gray gutters between cells that leave cracks along tile boundaries.

Always generate a zero-gutter, rounded-corner silhouette template first and pass it as a reference image (`--ref` or `ImagePaths`).

### Step 1: generate the `FRAME_BY_MASK` zero-gutter template

```bash
python3 "$SKILLS_ROOT/spriteskills-generate-tilesets/scripts/generate_dual_grid_template.py" \
  --output tmp/dual_grid_template.png \
  --tile-size 256 --fill-color "#73BD55" --rim-color "#22481C"
```

Add `--two-surfaces --counter-color "#2E86AB"` for two-surface tilesets such as grass over water or rock over lava so cell `(col 0, row 3)` and all outer regions carry the counter-surface cue.

Canonical 4x4 `FRAME_BY_MASK` cell reference (`TL=1, TR=2, BL=4, BR=8`, row-major `(col, row)`):

| Row | Col 0 | Col 1 | Col 2 | Col 3 |
| :---: | :--- | :--- | :--- | :--- |
| Row 0 | `(0,0)` `BL` only (mask 4) | `(1,0)` `TR+BR` right edge (10) | `(2,0)` `TL+BL+BR` inner TR (13) | `(3,0)` `BL+BR` bottom edge (12) |
| Row 1 | `(0,1)` `TL+BR` diag (9) | `(1,1)` `TR+BL+BR` inner TL (14) | `(2,1)` FULL INTERIOR (15) | `(3,1)` `TL+TR+BL` inner BR (7) |
| Row 2 | `(0,2)` `TR` only (mask 2) | `(1,2)` `TL+TR` top edge (3) | `(2,2)` `TL+TR+BR` inner BL (11) | `(3,2)` `TL+BL` left edge (5) |
| Row 3 | `(0,3)` EMPTY or COUNTER | `(1,3)` `BR` only (mask 8) | `(2,3)` `TR+BL` diag (6) | `(3,3)` `TL` only (mask 1) |

### Step 2: generate with Nano Banana 3 referencing the template

Pass `tmp/dual_grid_template.png` as a reference (`--ref` or `ImagePaths`) and prompt with explicit material and flat lighting rules:
> Paint a top-down 16-bit pixel-art mossy meadow grass terrain tileset strictly over the exact 4x4 silhouettes, rounded organic rims, and zero-gutter cell boundaries of the attached dual-grid template image. Match every cell's exact opaque vs. transparent regions edge-to-edge with ZERO gutters, ZERO borders, and ZERO grid lines. Use flat solid pixel colors on a uniform square pixel grid, strictly uniform flat ambient lighting with zero brightness gradient across cells so cell (col 2, row 1) tiles seamlessly, dark `#1E3A1C` foliage edge shadows, `#4B8A38` midtone, `#73BD55` bright grass highlights. No labels, no characters, no props.

### Step 3: 1:1 pixel-grid rasterization without trimming

Run `pixelize_sprite.py` with `--target-size 128x128`. Setting `--target-size` enables `--no-trim` so all 16 cell boundaries stay locked to exact 32x32 coordinates:

```bash
python3 "$SKILLS_ROOT/spriteskills-polish-sprites/scripts/pixelize_sprite.py" \
  --input raw_moss_4x4.png \
  --output assets/tiles/moss_grass_4x4.png \
  --target-size 128x128 --colors 16 --despeckle \
  --preview-out tmp/moss_4x4_4x.png --preview-scale 4
```

- **Rescuing a guttered sheet.** If an existing AI sheet has narrow gray cell borders, strip them per cell with `--grid-cells 4x4 --cell-inset 12 --target-size 128x128`.
- **Seamless 1x1 pixel textures.** Rasterize with `--target-size 32x32 --colors 16 --despeckle`.

### Step 4: offline seam, opacity, gridline, and dual-grid verification

```bash
python3 "$SKILLS_ROOT/spriteskills-generate-tilesets/scripts/verify_tileset.py" \
  --input assets/tiles/moss_grass_4x4.png \
  --mode dual-grid --preview-scale 4 \
  --output-dir tmp/tileset-check
```

Pass `--two-surfaces` for two-surface sets, or `--mode seamless` for single repeating textures.

`verify_tileset.py` runs five checks:
- Verifies 100% opacity across all 4 edges and at least 95% coverage of full interior cell `(2,1)` to catch hidden gutter cracks
- Measures RGB and alpha edge-wrap deltas (`horizontal_edge_delta` and `vertical_edge_delta` at most `18.0`)
- Detects 1 to 2 px dark border or gridline frames (`border_ring_delta`)
- Verifies all 15 `FRAME_BY_MASK` cells, plus `(0,3)` in `--two-surfaces` mode, are non-empty
- Renders zoomed NEAREST `wrap_3x3.png` and `dual_grid_preview.png` so you can inspect joins visually and confirm `passes_tileset_gate == true`

## Single-tile repair

If 14 of 16 cells pass and only cell `(2,1)` shows a brightness seam, use `spriteskills-layer-and-edit` to edit only that cell (`"Isolate only row 2, column 3, the solid interior tile, and equalize edge brightness across all 4 sides without touching the other 15 cells"`), then rasterize and verify again.
