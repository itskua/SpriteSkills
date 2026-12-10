# SpriteSkills

SpriteSkills is a local-first set of game and web asset skills built for Google Nano Banana 3 (`gemini-nano-banana-3`) and offline 1:1 pixel-art rasterization. It works with Google Antigravity, Claude Code, Cursor, Codex, VS Code, Windsurf, and any editor that supports the [Agent Skills](https://agentskills.io/) specification.

SpriteSkills has no SaaS MCP dependency. It pairs Nano Banana 3 generation with local Python graphics scripts:

- **1:1 pixel-art rasterization.** `pixelize_sprite.py` recovers virtual pixel pitch and phase in two stages at 0.02 px precision up to `max_pitch=64`, with a thin-sprite fallback and an already-1:1 guard. It samples inner pixel cores with colored-outline protection, reduces colors in opponent-color space without dithering, anchors specular highlights, enforces minimum color spacing, runs 8-connected contrast-guarded despeckling, supports `--fit-inside` and `--outline-mode repair`, and checks `audit.passes_pixel_art_gate`.
- **Native RGBA transparency.** Request transparent backgrounds directly for sprites, icons, stickers, and cutouts. When a backend returns a solid backdrop, `--key-bg` flood-fills the exterior border while keeping interior white highlights intact.
- **Zero-gutter dual-grid templates.** `generate_dual_grid_template.py` writes C1-smooth, rounded-corner 4x4 15-piece `FRAME_BY_MASK` guide PNGs. `verify_tileset.py` audits interior opacity, edge seams, border gridlines, and wrap-around test maps.
- **Locked-grid slicing and body-lock animation.** `slice_sheet.py` sorts cells by reading order or columns, computes one consensus pitch, builds an equal-weight shared palette, and drops empty ghost slices. `assemble_animation.py` adds `--anchor-x body-lock` cross-correlation, `--no-trim` support under `--pixelize`, cluster-guarded alpha-safe `--deflicker`, lossless WebP output, and exact-palette GIF output.
- **Layer decomposition and layered SVG.** Split flat scenes into an inpainted background plate and transparent object layers, recolor targets with `#RRGGBB` hex codes, and output layered SVGs with editable `<text>` nodes using `svg_layering`.
- **9-slice detection and engine export.** `detect_nine_slice.py` measures corner insets and writes stretch previews. `export_animation.py` writes Godot 4.x `SpriteFrames` `.tres` files, `AnimatedSprite2D` `.tscn` scenes, and Web CSS `steps()` stylesheets.

## Available skills

| Skill | Purpose |
| :--- | :--- |
| `spriteskills-workflow-essentials` | Select Nano Banana 3 backends (Antigravity native or `nb3_generate.py` with thought filtering and `--preset`), enforce the 1:1 pixel gate, track local manifests, and protect credentials. |
| `spriteskills-generate-sprites` | Generate pixel-art or detailed sprites, 3x3 and 4x4 sheets, exact small sizes with `--fit-inside`, character turnarounds, and `slice_sheet.py` extractions. |
| `spriteskills-layer-and-edit` | Decompose scenes into layers, isolate objects, run multi-turn edits, apply hex recolors, localize text, extract cutouts, build layered SVGs, and upscale to 4K or 8K. |
| `spriteskills-build-ui-kits` | Build Track A layered SVG UI kits with `svg_layering` or Track B raster UI component sheets with `detect_nine_slice.py`. |
| `spriteskills-polish-sprites` | Run mandatory 1:1 pixel rasterization with `pixelize_sprite.py`, compare alpha cutoffs on light and dark backgrounds with `compare_alpha.py`, defringe edges, and remove 1 px orphans. |
| `spriteskills-animate-assets` | Stage starting poses, generate contact-sheet animations, repair single frames, animate scene layers, reskin strips, and assemble outputs with `assemble_animation.py`. |
| `spriteskills-generate-tilesets` | Build 15-piece dual-grid tilesets with `generate_dual_grid_template.py`, 16-piece platformer autotiles, isometric tiles, and seamless textures verified by `verify_tileset.py`. |
| `spriteskills-use-dual-grid-tilesets` | Implement the 4-bit dual-grid lookup table and two-surface renderer for 4x4 15-piece tilesets. |
| `spriteskills-use-presets` | Load and save local Git-friendly JSON style presets under `presets/*.json` via `--preset`. |
| `spriteskills-export-assets` | Export spritesheets, 9-slice UI kits, and layered SVGs to Web, CSS, Canvas, and Godot 4.x with `export_animation.py`. |

## Installation

### Quick install

```bash
npx skills add itskua/SpriteSkills
```

### Antigravity project-local link

Add the skills directory to `.agents/skills.json`:

```json
{
  "entries": [
    {
      "path": "/path/to/SpriteSkills/skills"
    }
  ]
}
```

If a static web project serves assets from `.`, such as a Cloudflare Workers app using `wrangler.jsonc`, add `.agents` and `.agents/**` to `.assetsignore` so local skill configs are not deployed publicly.

## Requirements and tests

- `nb3_generate.py` and `export_animation.py` require Python 3.9+ standard library only.
- `pixelize_sprite.py`, `compare_alpha.py`, `slice_sheet.py`, `assemble_animation.py`, `generate_dual_grid_template.py`, `verify_tileset.py`, and `detect_nine_slice.py` require Python 3.9+ and Pillow (`PIL`).

Run all local unit tests:

```bash
for d in skills/*/scripts; do
  python3 -m unittest discover -s "$d" -p "test_*.py" -v || exit 1
done
```

## License

MIT. See [LICENSE](./LICENSE).
