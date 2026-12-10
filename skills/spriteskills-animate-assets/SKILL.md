---
name: spriteskills-animate-assets
description: "2D sprite animation workflow for SpriteSkills using Nano Banana 3 (gemini-nano-banana-3). Covers starting-pose staging, contact-sheet strip and grid generation, single-frame repair, layer-decomposed partial-scene animation, hex reskinning, locked-grid pixelization, body-lock anchoring, safe deflickering, and WebP, GIF, and strip export."
---

# SpriteSkills animate assets

Use this skill for 2D pixel-art and detailed sprite animations built with Nano Banana 3 (`gemini-nano-banana-3`) and assembled offline with Pillow. Pair it with `spriteskills-workflow-essentials` for backends and manifests, `spriteskills-polish-sprites` to clean canonical sources first, and `spriteskills-export-assets` to generate Godot `.tres` files and Web CSS animations.

## Core pipeline

1. **Polish the canonical source.** Clean the canonical sprite with `spriteskills-polish-sprites` so noise does not propagate into animation frames.
2. **Stage the starting frame.** Match the starting pose to the motion:
   - For continuous walk or run loops, stage a mid-stride pose so frame 0 starts mid-stride.
   - For sleeping or resting loops, stage a curled-up or lying-down pose with eyes closed. Start from standing only for a falling-asleep transition.
   - For attacks or casts, stage the anticipation windup frame, or lead from idle and recover to idle.
3. **Generate a contact-sheet grid or strip.** Pass the canonical reference to Nano Banana 3 with a transparent RGBA background to draw all frames in one pass.
4. **Repair single frames in place.** If one frame drifts or clips, use `spriteskills-layer-and-edit` to fix only that frame without regenerating the other frames.
5. **Assemble, pixelize, anchor, and export locally.** Run `assemble_animation.py` to slice the sheet, lock every frame onto one consensus virtual pixel pitch and one flat palette, keep the character torso anchored during wide attacks, and write a horizontal PNG spritesheet, lossless WebP, palette-exact GIF, and JSON metadata.

## Frame layout and aspect ratio guide

| Frame count | Antigravity native (`generate_image`) | Direct Gemini API (`nb3_generate.py`) | Best for |
| :--- | :--- | :--- | :--- |
| 4 frames | `2x2` grid (`1:1`) | `4x1` strip (`4:1`) or `2x2` (`1:1`) | Idle breathing, slime bounce, coin spin, hurt |
| 6 frames | `3x2` grid (`3:2` or `16:9`) | `6x1` strip (`6:1`) or `3x2` (`3:2`) | Pixel-art walk and run cycles, jump arcs |
| 8 frames | `4x2` grid (`16:9`) | `8x1` strip (`8:1`) or `4x2` (`2:1`) | RPG walk cycles, melee combos, cast loops |
| 9 to 12 frames | `3x3` (`1:1`) or `4x3` (`4:3`) | `3x3` (`1:1`) or `4x3` (`4:3`) | Boss telegraphs, multi-phase effects |

### Prompting rules

- Inspect the canonical source first and describe only visible traits: silhouette, armor, visor, weapon, shield, facing, and `#RRGGBB` hex palette.
- Describe frame-by-frame motion in plain prose. State what moves, how it moves, and what stays still, such as `"feet stay planted on the exact horizontal ground baseline, head and eyes keep consistent proportions"`.
- Include `"one complete character per cell, generous empty transparent padding around every frame so limbs and weapons never touch cell edges, flat solid pixel colors on one uniform square pixel grid, zero mixels, native transparent RGBA background, no grid lines, no frame numbers, no text"`.
- **Vertical anchor rule.** Use `--align bottom` for grounded characters and ground-bouncing creatures so squash contact stays pinned to the ground line while jumps rise above it. Use `--align center` only for airborne subjects such as bats, ghosts, wisps, or floating gems.

## Local assembly, pixelization, and body-lock anchoring

Run `$SKILLS_ROOT/spriteskills-animate-assets/scripts/assemble_animation.py`.

### 1. Symmetric idle, walk, or bounce loops

```bash
python3 "$SKILLS_ROOT/spriteskills-animate-assets/scripts/assemble_animation.py" \
  --input raw_slime_2x2.png --cols 2 --rows 2 \
  --output-dir assets/animations/slime_idle \
  --name slime_idle \
  --pixelize --colors 16 --despeckle \
  --align bottom --padding 2 --fps 6 \
  --preview-out tmp/slime_strip_8x.png --preview-scale 8
```

### 2. Asymmetric attacks, sword swings, and wide reaches

Do not use default horizontal bounding-box centering (`--anchor-x center`) on asymmetric attacks. When frame 2 extends a sword 12 px to the right, centering the trimmed box shifts the character's torso sideways. Use `--anchor-x body-lock`, which maximizes silhouette cross-correlation against frame 0 so the torso stays on the same pixel column, or use `--anchor-x cell` or `--no-trim` to keep fixed-origin in-cell coordinates under `--pixelize`:

```bash
python3 "$SKILLS_ROOT/spriteskills-animate-assets/scripts/assemble_animation.py" \
  --input raw_attack_2x2.png --cols 2 --rows 2 \
  --output-dir assets/animations/knight_attack \
  --name knight_attack \
  --pixelize --colors 20 --despeckle \
  --align bottom --anchor-x body-lock --no-loop --fps 10 \
  --preview-out tmp/knight_attack_8x.png --preview-scale 8
```

### 3. Opt-in temporal deflicker (`--deflicker`)

Pass `--deflicker` only when a calm idle loop shows isolated 1-pixel interior color flicker between frames. By default, `--deflicker` is cluster-guarded, spatial-outlier-guarded, and alpha-safe (`--deflicker-max-blob 1`), so it leaves silhouettes and moving limbs or weapons untouched unless `--deflicker-alpha` is set. Leave `--deflicker` off unless visual inspection reveals single-pixel flicker.

### 4. Locking to a canonical sprite palette and scale

```bash
python3 "$SKILLS_ROOT/spriteskills-animate-assets/scripts/assemble_animation.py" \
  --input raw_walk_3x2.png --cols 3 --rows 2 \
  --output-dir assets/animations/hero_walk \
  --name hero_walk \
  --pixelize --pixel-height 64 \
  --palette "#142414,#294D25,#4B8A38,#6AAE4E,#9BCF7A,#D03432,#EFA618,#F4EEDA" \
  --align bottom --anchor-x body-lock --fps 8 \
  --preview-out tmp/hero_walk_8x.png
```

Outputs produced:
- `<name>_sheet.png` is the horizontal PNG spritesheet sized `frame_count * frame_width` by `frame_height`.
- `<name>.webp` is a lossless animated WebP matching the PNG strip pixel-for-pixel.
- `<name>.gif` is a shared-palette animated GIF with zero per-frame RGB drift.
- `<name>.json` stores metadata including `audit.passes_pixel_art_gate`, `pixelized.shared_pitch`, and `pixelized.palette_hex`, which `export_animation.py` (`spriteskills-export-assets`) reads.

Pass `--key-bg` if a backend returned an opaque solid background. For detailed or HD animations, omit `--pixelize`.

## Animating part of a scene

Use Nano Banana 3 layer decomposition (`spriteskills-layer-and-edit`):
1. Split the scene into an inpainted static background plate and the extracted transparent moving prop (torch flame, banner, NPC, waterfall) at scene scale.
2. Generate a 4 to 6 frame strip of only that extracted transparent prop layer.
3. Composite the aligned spritesheet over the static background plate in the game engine or in CSS or Canvas.

## Animation reskinning with hex control

Pass an existing canonical sprite or assembled spritesheet as a reference to Nano Banana 3, specify `#RRGGBB` target hex colors, and lock silhouette, grid, and pose (`"Keep every frame's exact silhouette, pixel grid, spacing, and transparent background unchanged"`). Rasterize with `--pitch <canonical_pitch>` and optional `--lock-colors` for `0.0` RGB drift on target hexes, then verify silhouette IoU is at least 99% against the canonical original.
