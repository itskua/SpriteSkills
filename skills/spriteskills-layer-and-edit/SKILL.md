---
name: spriteskills-layer-and-edit
description: "Creative control, layer decomposition, spatial object isolation, hex recoloring, font and text localization, transparent cutout extraction, layered SVG conversion, and 4K or 8K upscaling with Nano Banana 3 (gemini-nano-banana-3). Use when editing visuals, splitting a flat scene into layers, isolating subjects, swapping text or colors, or adapting aspect ratios."
---

# SpriteSkills layer and edit

Use this skill for Nano Banana 3 editing workflows: splitting flat art into layers, isolating and modifying single objects without disturbing the rest of the image, recoloring by `#RRGGBB` hex code, swapping fonts and text, extracting transparent cutouts, converting graphics into layered SVGs, and upscaling or adapting aspect ratios.

Pair it with `spriteskills-workflow-essentials` for backend selection, multi-turn session tracking (`--session`), and manifest lineage.

## 1. Semantic layer decomposition

Instead of masking scenes by hand or running `#FF00FF` chroma-key passes, prompt Nano Banana 3 to split a flat scene, poster, game backdrop, or UI screen into aligned layers. Nano Banana 3 inpaints the hidden background behind removed objects.

### Multi-step decomposition pattern

Use a multi-turn session (`--session scene_edit.json` in `nb3_generate.py`, or iterative `image-generator` edits starting from the same canonical image):

1. **Inpainted background plate.**
   > Using the attached image, isolate only the background layer. Remove all foreground characters, movable props, and text overlays. Inpaint the hidden background behind them so the plate matches the original lighting, perspective, and pixel grid.
2. **Transparent object layers.**
   > Using the original attached image, extract only the [wooden treasure chest and wall torches] onto a transparent RGBA background. Keep their original size, pixel alignment, lighting, and canvas position from the scene. Remove everything else.
3. **Text or overlay layer.**
   - For raster text layers, extract the typography onto a transparent canvas at the original position.
   - For editable vector overlays, run the layered SVG workflow below (`--task svg_layering`) so text becomes editable `<text>` elements.

Composite the extracted transparent object layers back over the inpainted background plate to confirm alignment. Objects should land on their original coordinates with zero drift.

## 2. Spatial object isolation and multi-turn edits

Nano Banana 3 locates pixel boundaries of named objects from a prompt description and edits them while leaving the rest of the image intact across turns.

Follow three rules for targeted edits:

- **Name the target and lock everything else.**
  > Isolate only the iron shield held in the knight's left hand. Change the emblem to a golden sun (`#E6B84C`) on deep navy (`#1D3557`). Keep the knight's pose, face, armor, sword, outline weight, lighting, and transparent background unchanged.
- **Make one logical change per turn.** Chain multi-turn edits with `--session` instead of combining unrelated changes in one turn. Focused steps preserve composition across turns.
- **Edit existing pixels for 1 to 2 px details.** Say `"Recolor the existing dark belt buckle to #F4D35E"` instead of `"add a gold buckle"`, which can shift neighboring contours.

## 3. Exact hex color and named font control

Nano Banana 3 accepts explicit hex colors and font names in prompts:

- **Hex recoloring.** Supply full 6-digit `#RRGGBB` hex codes, such as `"recolor the primary roof tiles to #B5483A and shadows to #6E241C"`. Use this to match CSS design tokens, faction colors, or fixed retro palettes.
- **Named font restyling.** Name the typeface or style class, such as `"Restyle the title text using Press Start 2P pixel font in #FFF8E7 with a 2px #1B1B2F outline"` or `"Set the banner headline in geometric sans-serif Inter Bold"`.
- **In-place text editing and localization.** Rewrite or translate copy inside an existing graphic while preserving background texture, perspective, lighting, and layout:
  > Keep the illustration, banner ribbon, lighting, and layout identical. Replace the English headline "START ADVENTURE" with "MAGSIMULA NA" in the same font weight, gold metallic fill (`#E6B84C`), and arched curve along the ribbon.

## 4. Transparent cutout extraction

Extract icons, mascots, stickers, or sprites from existing screenshots, photos, or painted scenes:

- Pass `--background transparent` when using `nb3_generate.py` and prompt:
  > Extract only the [subject] from the attached image as a standalone sticker on a transparent background. Preserve crisp outer edges, remove the surrounding scenery and floor shadow, and do not crop or alter the subject's proportions.
- Inspect the cutout on light and dark checkerboards afterward. Run `spriteskills-polish-sprites` if you need hard pixel-art binary alpha or halo cleanup.

## 5. Layered SVG conversion

Use `svg_layering` for posters, banners, badges, logos, title screens, and UI panels when copy or colors will change in code or design tools:

```bash
python3 "$SKILLS_ROOT/spriteskills-workflow-essentials/scripts/nb3_generate.py" \
  --prompt "Create a layered SVG game logo badge reading 'ADVENTURE REALM' on a mossy stone plaque with pixel-inspired emerald gem accents (#2ECC71) and warm torchlight shadows." \
  --task svg_layering \
  --style-mode detailed \
  --image-size 2K \
  --aspect-ratio 16:9 \
  --out-dir assets/ui \
  --prefix logo_badge \
  --role svg_kit \
  --manifest spriteskills-manifest.json
```

The command writes a self-contained `.svg` file with grouped `<g>` layers and editable `<text>` elements. Scene effects such as shadows, curved label conformity, and water reflections stay coherent during edits. Downstream text updates, translations, and CSS theme swaps happen directly in SVG or HTML with no extra model calls.

## 6. Upscaling (4K or 8K) and aspect-ratio adaptation

- **Upscaling.** Pass an approved `1K` or `2K` detailed or HD asset as `--ref`, set `--image-size 4K` or `8K`, and prompt `"Upscale this image while sharpening fine surface texture and crisp edges without changing composition, colors, characters, or text."` Do not AI-upscale pixel art. Render the 1:1 sprite with CSS `image-rendering: pixelated` or Godot `Nearest`, or create a zoomed preview via `pixelize_sprite.py --preview-out --preview-scale N`.
- **Aspect-ratio adaptation.** Pass a canonical hero image as `--ref` and change `--aspect-ratio`, such as from a `16:9` desktop hero to a `9:16` mobile splash, a `1:1` avatar, or a `21:9` banner:
  > Adapt the attached artwork to a 9:16 vertical composition. Keep the main subject, palette, lighting, and style consistent, extending the sky and foreground so there is open space in the upper third for a title.
