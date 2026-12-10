---
name: spriteskills-build-ui-kits
description: "Build game and web UI kits with Nano Banana 3 (gemini-nano-banana-3). Supports Track A layered SVG UI kits with editable text (svg_layering) and Track B concept-first raster component sheets with interaction states, locked-grid pixelization, and 9-slice border detection. Pair with spriteskills-workflow-essentials."
---

# SpriteSkills build UI kits

Use this skill for UI screens, menus, HUDs, inventories, dialogs, settings screens, overlays, title plates, and matching control families. Pair it with `spriteskills-workflow-essentials` for backend selection, `$SKILLS_ROOT` paths, local manifests, and safety rules.

For a single isolated UI icon, badge, or divider, use `spriteskills-generate-sprites`.

## Choose a track

### Track A: layered SVG UI kits (`svg_layering`)

Use Track A for web UIs, badges, logos, and responsive HUDs. It produces resolution-independent SVGs with editable `<text>` nodes so copy changes and localization do not require regenerating images:

```bash
python3 "$SKILLS_ROOT/spriteskills-workflow-essentials/scripts/nb3_generate.py" \
  --preset "$SKILLS_ROOT/spriteskills-use-presets/presets/svg-ui-kit.json" \
  --prompt "Fantasy RPG top HUD bar with health/mana gauges, emerald coin counter reading '1,250', and wooden quest banner reading 'QUEST LOG'." \
  --out-dir assets/ui --prefix hud_bar --role svg_kit --style-mode detailed \
  --manifest spriteskills-manifest.json
```

Inspect the generated `.svg` for grouped `<g>` layers (`background`, `frame`, `controls`, `text`), editable `<text>` nodes, a valid `viewBox`, and font fallbacks.

### Track B: concept-first raster component sheets

Use Track B for painterly, textured, or pixel-art game UIs. Create one screen concept first, then generate and extract production components from that shared reference.

## Track B workflow

Follow four stages: concept, component sheet, extraction and pixelization, and 9-slice audit.

### Step 1: establish one concept

- Reuse an approved workspace concept image if one exists. Otherwise generate one full-screen mockup at `2K` (`16:9` desktop or `9:16` mobile) with `#RRGGBB` material tokens and named typography.
- If the user asked only for concepts, stop here for approval.

### Step 2: generate production component sheets

Pass the approved concept as a reference (`--ref` or `ImagePaths`) and generate 1 or 2 transparent component sheets (`--background transparent`):

- **9-slice rail rule.** For every scalable panel, dialog box, button, input field, and bar frame, include this prompt instruction: `"Keep decorative corner ornaments, rivets, and bevels strictly inside the 4 corner squares; keep the middle horizontal and vertical border rails smooth, uniform, and crack-free so 9-slice stretching produces zero smearing."`
- **Button state consistency.** Lay out `normal`, `hover`, `pressed`, and `disabled` stacked in one column with identical outer silhouettes, bezels, and rivet positions, changing only inner fill brightness, glow, or bevel depth. Alternatively, generate the `normal` button first and use multi-turn Nano Banana 3 edits (`spriteskills-layer-and-edit`) to derive pixel-locked `hover`, `pressed`, and `disabled` states with zero silhouette drift.
- **Blank text plates.** Request blank button faces so engine or CSS fonts render live localized text at runtime.

### Step 3: extract and pixelize components

For pixel-art UI kits, always pass `--pixelize`. It defaults to `--alpha-threshold 128`, drops invisible haze ghost slices, locks one shared virtual pixel pitch and one equal-weighted flat palette across all controls, and writes per-component `audit.passes_pixel_art_gate` results. Pass `--sort columns` when button states are stacked vertically beside a tall panel so outputs stay grouped by column:

```bash
python3 "$SKILLS_ROOT/spriteskills-generate-sprites/scripts/slice_sheet.py" \
  --input raw_ui_sheet.png --output-dir assets/ui/components \
  --mode alpha --alpha-threshold 128 --min-area 200 --sort columns \
  --pixelize --colors 20 --despeckle --trim tightest \
  --preview-out tmp/ui_components_4x.png --preview-scale 4
```

For detailed or HD UI kits, omit `--pixelize`. Keep `--alpha-threshold 32 --min-area 100` to avoid faint haze ghosts, and clean halos with `compare_alpha.py` if needed.

Audit extracted rectangles:
- Check `slices.json` for `all_pass_pixel_art_gate: true` on pixel UI and inspect `tmp/ui_components_4x.png`.
- If two stacked controls merged, rerun with `--merge-distance 0` or slice that sub-region with `--mode grid`.
- Do not run `slice_sheet.py --resize` with `NEAREST` on pixel-art UI. Use `--pixelize` or `--pixelize --fit-inside WxH`.

### Step 4: detect and verify 9-slice borders

Fixed-size icons and ornaments keep 9-slice borders at `0`. For every scalable panel, button, input, tooltip, and bar frame, run `$SKILLS_ROOT/spriteskills-build-ui-kits/scripts/detect_nine_slice.py`:

```bash
python3 "$SKILLS_ROOT/spriteskills-build-ui-kits/scripts/detect_nine_slice.py" \
  --input assets/ui/components/dialog_panel.png \
  --preview-out tmp/dialog_panel_9slice_4x.png --preview-scale 4
```

`detect_nine_slice.py` measures symmetric or `--asymmetric` protected corner and edge insets (`left`, `top`, `right`, `bottom`) where interior border rails become repeatable. It warns when non-uniform cracks or rivets sit inside the stretchable center rails. It prints `nine_slice` JSON, `css_border_image_slice`, and `godot_patch_margins`, and writes a zoomed side-by-side cutline and stretched preview PNG.

Record finalized components in `ui-kit-manifest.json`, reference it from `spriteskills-manifest.json`, and wire assets into CSS `border-image` or Godot `NinePatchRect` with `spriteskills-export-assets`.
