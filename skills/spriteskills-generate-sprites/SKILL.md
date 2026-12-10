---
name: spriteskills-generate-sprites
description: "Still-image sprite and asset generation guide for SpriteSkills using Nano Banana 3 (gemini-nano-banana-3). Use with spriteskills-workflow-essentials when generating pixel art or HD/detailed sprites, 3x3/4x4 icon sheets, transparent cutouts, character sets, and maintaining style consistency with up to 14 reference images."
---

# SpriteSkills generate sprites

Use this skill for still-image sprite, prop, icon, and character generation with Nano Banana 3 (`gemini-nano-banana-3`). Pair it with `spriteskills-workflow-essentials` for backend selection, `$SKILLS_ROOT` script paths, and local manifests.

For menus, HUDs, inventories, or control families, use `spriteskills-build-ui-kits`. For decomposing an existing scene into layers, isolating an object, recoloring with hex codes, or converting to layered SVGs, use `spriteskills-layer-and-edit`.

## Nano Banana 3 defaults for sprites

- **Model.** `gemini-nano-banana-3` via Antigravity's `image-generator` subagent or `nb3_generate.py`.
- **Native transparent backgrounds.** Prompt `"on a native transparent RGBA background, no backdrop, no drop shadow onto a ground plane"`, and pass `--background transparent` in `nb3_generate.py`. If a backend returns a solid backdrop, pass `--key-bg` to `pixelize_sprite.py` or `slice_sheet.py` to flood-fill the exterior without harming interior white highlights.
- **Resolution.** Use `1K` for pixel art, icons, and 3x3 or 4x4 sprite sheets. Use `2K` for detailed sprites and hero props, and upscale to `4K` or `8K` only when needed.
- **Exact hex color guidance.** Put `#RRGGBB` palettes directly in prompts.
- **Reference budget.** Up to 14 reference images. Using 1 to 10 focused references produces the tightest style lock.

## Pixel art and detailed art modes

Default to pixel art for retro and indie game sprites unless the user asks for HD, painterly, vector, or smooth detailed art:

- **Pixel art (`pixel` mode).** Pair an anti-mixel prompt with mandatory 1:1 rasterization:
  - Prompt anchors: `"Strict 16-bit retro game sprite drawn on one uniform square pixel grid, flat solid color fills inside every square pixel block, zero sub-pixel shading, zero gradients, zero painterly noise, zero mixels, zero anti-aliasing, crisp continuous 1-pixel dark outer outline, readable silhouette, deliberate limited 16-color palette, consistent upper-left lighting, native transparent RGBA background"`.
  - Never ship the raw 1024x1024 AI file. Rasterize it to 1:1 pixels with `pixelize_sprite.py`:
    ```bash
    # Auto-recover the exact virtual pixel grid Nano Banana 3 drew (zero mixels, flat palette):
    python3 "$SKILLS_ROOT/spriteskills-polish-sprites/scripts/pixelize_sprite.py" \
      --input raw_sprite.png \
      --output assets/sprites/hero.png \
      --preview-out tmp/hero_8x.png --preview-scale 8 \
      --colors 20 --despeckle
    ```
    Always rasterize from the raw high-resolution output. Do not double-rasterize an already-1:1 sprite; `pixelize_sprite.py` emits a warning when effective pitch is below `2.0`. Inspect `tmp/hero_8x.png` and verify `audit.passes_pixel_art_gate == true`.
- **Detailed or HD art (`detailed` mode).**
  - Prompt anchors: `"clean 2D game illustration, crisp silhouette, rich materials, consistent lighting, native transparent RGBA background"`. Keep smooth anti-aliased alpha intact, run `compare_alpha.py` only if fringe cleanup is needed, and do not run `pixelize_sprite.py`.

## Generating multiple assets in a 3x3 or 4x4 sheet

Generating a 3x3 or 4x4 sheet in one Nano Banana 3 call produces related items, icons, potions, weapons, badges, or props with matching pixel scale, outline weight, perspective, and lighting.

### Prompting a clean sheet

1. List every object in explicit row order with one complete object centered per cell.
2. Require empty transparent spacing between cells, no overlaps, no labels, no numbers, and no visible grid lines.
3. Lock perspective (`"three-quarter top-down view"` or `"strict side view"`), lighting (`"upper-left light source"`), outline style, and `#RRGGBB` hex palette across all cells.

### Slicing, rasterizing, and normalizing locally

Run `$SKILLS_ROOT/spriteskills-generate-sprites/scripts/slice_sheet.py` with `--pixelize`. It computes one consensus virtual pixel pitch across all sprites and builds one equal-weighted flat palette so small items are not drowned out by large shields and bright speculars survive:

- **Grid-cell slicing.** Recommended for 3x3 and 4x4 sheets. It preserves detached parts like floating torch sparks and locks row-major `--names`:
  ```bash
  python3 "$SKILLS_ROOT/spriteskills-generate-sprites/scripts/slice_sheet.py" \
    --input tavern_sheet.png --output-dir assets/props \
    --mode grid --cols 3 --rows 3 --pixelize --colors 20 --despeckle \
    --lock-colors "#142414,#F4FAF2" \
    --trim tightest --normalize --align center \
    --preview-out tmp/props_6x.png --preview-scale 6 \
    --names potion,emerald,sword,shield,torch,key,bread,book,chest
  ```
- **Connected-alpha slicing.** Use for irregular layouts. Under `--pixelize`, it defaults to `--alpha-threshold 128`, sorts slices in interval-overlap reading order, and drops empty ghost slices:
  ```bash
  python3 "$SKILLS_ROOT/spriteskills-generate-sprites/scripts/slice_sheet.py" \
    --input props_sheet.png --output-dir assets/props \
    --mode alpha --merge-distance 12 --pixelize --colors 20 --despeckle \
    --trim tightest --normalize --align bottom \
    --preview-out tmp/props_6x.png
  ```
  - Pass `--fit-inside 32x32` with `--pixelize` to aspect-fit every sliced sprite into exact 32x32 icons while preserving relative scale across the sheet. Never combine `--resize` with `--pixelize`.
  - Pass `--sort columns` for vertically stacked UI button columns.
  - Verify `slices.json` reports `all_pass_pixel_art_gate: true`, `pixelized.shared_pitch`, and `pixelized.palette_hex`.

## Exact small pixel-art sizes (16 px to 64 px)

Never apply naive `resize(NEAREST)` to a raw 1024x1024 AI image. Do not pass `--target-height 32 --fit-canvas 32x32` to sprites that may be wider than tall. Use `--fit-inside WxH`, which fits the longest side, preserves aspect ratio, and reserves 2 px of headroom when `--outline` is enabled:

```bash
python3 "$SKILLS_ROOT/spriteskills-polish-sprites/scripts/pixelize_sprite.py" \
  --input raw_icon.png \
  --output assets/icons/emerald.png \
  --fit-inside 32x32 --fit-canvas 32x32 --align center \
  --colors 16 --despeckle \
  --preview-out tmp/emerald_8x.png --preview-scale 8
```

- If a thin diagonal sprite such as a 32x32 sword has broken outer contour pixels after down-rasterization, add `--outline "#142414" --outline-mode repair` to seal silhouette gaps without thickening intact borders.
- To apply these settings in one flag, pass `--preset "$SKILLS_ROOT/spriteskills-use-presets/presets/pixel-sprite-32.json"`.

## Reference roles and recipes

- **Ambient style guides (2 to 10 images).** Pass established sprites so Nano Banana 3 matches pixel density, outline weight, shading angle, and palette.
- **Single subject reference (1 image).** Pass one canonical character or object when drawing a new pose, facing, or accessory.
- **Direct surgical edit (1 image or multi-turn session).** Modify an existing asset in place with `spriteskills-layer-and-edit`.
- **Palette unity across assets.**
  - Pass `--palette <master_hexes>` to lock sprites to one multi-hue palette, such as `pixelized.palette_hex` from a master 3x3 sheet.
  - Pass `--lock-colors "#142414,#F4FAF2"` instead of a single-hue `--palette` when sprites with different hues, such as a green emerald and a steel sword, need matching outlines and specular highlights without cross-tinting.
- **Extracting props at scene scale.** Use Nano Banana 3 layer decomposition (`spriteskills-layer-and-edit`) instead of magenta chroma-keying.
- **Characters and multi-facing turnarounds.** Read [references/character-workflows.md](./references/character-workflows.md).
