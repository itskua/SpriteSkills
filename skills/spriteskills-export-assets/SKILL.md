---
name: spriteskills-export-assets
description: "Export and integrate SpriteSkills spritesheets, 9-slice UI kits, layered SVGs, and animations into Web (HTML, CSS, Canvas) and Godot 4.x (SpriteFrames, AnimatedSprite2D, AnimatedSprite3D, NinePatchRect). Includes deterministic export_animation.py generator."
---

# SpriteSkills export assets

Use this skill when integrating finalized SpriteSkills outputs (horizontal spritesheets, sliced sprites, layered SVGs, 9-slice UI kits, or tilesets) into a Web, HTML5, CSS, or Canvas project or a Godot 4.x project.

Pair it with `spriteskills-workflow-essentials` for `spriteskills-manifest.json`, `spriteskills-animate-assets` for `<name>.json` animation metadata, and `spriteskills-build-ui-kits` for `detect_nine_slice.py` borders.

## Deterministic animation exporter (`export_animation.py`)

Run the bundled zero-dependency exporter `$SKILLS_ROOT/spriteskills-export-assets/scripts/export_animation.py` instead of calculating `load_steps`, `Rect2` offsets, or CSS `steps()` math by hand:

```bash
python3 "$SKILLS_ROOT/spriteskills-export-assets/scripts/export_animation.py" \
  --meta assets/animations/slime_idle/slime_idle.json \
  --output-dir exported/ \
  --target all \
  --character-name slime \
  --res-prefix res://assets/spriteskills \
  --css-prefix ./assets/animations
```

The script writes three files:
- `<character>_frames.tres` contains a Godot 4.x `SpriteFrames` resource with exact `load_steps = 1 + ext + sub` and every frame's `Rect2`.
- `<character>.tscn` contains a Godot 4.x `AnimatedSprite2D` scene with `texture_filter = 1` for pixel art.
- `<character>.css` contains a Web CSS `steps()` animation with `--scale`, correct `image-rendering` order, and `prefers-reduced-motion`.

Pass multiple `--meta` JSON files to pack `idle`, `walk`, and `attack` into one Godot `SpriteFrames` resource and CSS file. Pass `--detailed` for non-pixel HD art.

## Target 1: Web, HTML5, CSS, and Canvas

### 1. Pixel-art scaling in CSS

Put `crisp-edges` before `pixelated` so Chromium and Safari apply `pixelated` while Firefox falls back to `crisp-edges`:

```css
.pixel-sprite {
  image-rendering: crisp-edges;
  image-rendering: pixelated;
  user-select: none;
  pointer-events: none;
}
```

### 2. Zero-JS spritesheet animation (`steps()` with `--scale`)

For a 1:1 pixel-art horizontal spritesheet (`<name>_sheet.png`) with `frame_count`, `frame_width`, `frame_height`, and `fps` from `<name>.json`:

```css
.knight-walk {
  --scale: 4;
  width: calc(48px * var(--scale));
  height: calc(64px * var(--scale));
  background: url("./assets/animations/knight_walk_sheet.png") 0 0 no-repeat;
  background-size: calc(288px * var(--scale)) calc(64px * var(--scale)); /* frame_width * frame_count */
  image-rendering: crisp-edges;
  image-rendering: pixelated;
  animation: knight-walk 0.75s steps(6) infinite; /* duration = frame_count / fps */
}

@keyframes knight-walk {
  from { background-position-x: 0; }
  to   { background-position-x: calc(-288px * var(--scale)); }
}

@media (prefers-reduced-motion: reduce) {
  .knight-walk { animation: none; }
}
```

For non-looping one-shot animations, `export_animation.py` uses `steps(frame_count - 1) 1 forwards` ending at `-(frame_count - 1) * frame_width` so the element holds on the final frame.

### 3. 9-slice UI panels with CSS `border-image`

Map `nine_slice: { left, top, right, bottom }` from `detect_nine_slice.py` or `ui-kit-manifest.json` into CSS:

```css
.ui-panel {
  border-style: solid;
  border-width: 14px 14px 14px 14px; /* top right bottom left */
  border-image-source: url("./assets/ui/components/panel_frame.png");
  border-image-slice: 14 14 14 14 fill;
  border-image-repeat: stretch; /* or 'round' for tiled ornamental borders */
  image-rendering: crisp-edges;
  image-rendering: pixelated; /* omit for detailed/HD UI */
}
```

### 4. Layered SVG UI kits (`svg_layering`)

- Inline the `.svg` directly in HTML or load it via `<object>` for CSS theming, hover states on `<g id="...">` layers, and JavaScript text localization.
- Use `<img src="..." alt="...">` when you only need vector scaling.

## Target 2: Godot 4.x

Generate ready-to-use resources (`SpriteFrames`, `AnimatedSprite2D`, `AnimatedSprite3D`, `NinePatchRect`) without overwriting existing gameplay scenes unless requested.

### 1. Recommended project layout

```text
res://assets/spriteskills/
  player_idle_sheet.png
  player_walk_sheet.png
  player_frames.tres
```

For pixel-art spritesheets, set CanvasItem Texture Filter to Nearest (`texture_filter = 1`) and disable mipmaps.

### 2. `SpriteFrames` resource (`.tres`) reference

Godot 4 requires `load_steps = 1 + ext_resource_count + sub_resource_count`.
For 1 `ext_resource` spritesheet and 4 `AtlasTexture` `sub_resource` frames, `load_steps = 1 + 1 + 4 = 6`:

```gdresource
[gd_resource type="SpriteFrames" load_steps=6 format=3]

[ext_resource type="Texture2D" path="res://assets/spriteskills/player_idle_sheet.png" id="idle_sheet"]

[sub_resource type="AtlasTexture" id="AtlasTexture_idle_0"]
atlas = ExtResource("idle_sheet")
region = Rect2(0, 0, 64, 64)

[sub_resource type="AtlasTexture" id="AtlasTexture_idle_1"]
atlas = ExtResource("idle_sheet")
region = Rect2(64, 0, 64, 64)

[sub_resource type="AtlasTexture" id="AtlasTexture_idle_2"]
atlas = ExtResource("idle_sheet")
region = Rect2(128, 0, 64, 64)

[sub_resource type="AtlasTexture" id="AtlasTexture_idle_3"]
atlas = ExtResource("idle_sheet")
region = Rect2(192, 0, 64, 64)

[resource]
animations = [{
"frames": [
  {"duration": 1.0, "texture": SubResource("AtlasTexture_idle_0")},
  {"duration": 1.0, "texture": SubResource("AtlasTexture_idle_1")},
  {"duration": 1.0, "texture": SubResource("AtlasTexture_idle_2")},
  {"duration": 1.0, "texture": SubResource("AtlasTexture_idle_3")}
],
"loop": true,
"name": &"idle",
"speed": 8.00
}]
```

### 3. `AnimatedSprite2D` scene (`.tscn`) and `NinePatchRect`

```gdscene
[gd_scene load_steps=2 format=3]

[ext_resource type="SpriteFrames" path="res://assets/spriteskills/player_frames.tres" id="frames"]

[node name="AnimatedSprite2D" type="AnimatedSprite2D"]
texture_filter = 1
sprite_frames = ExtResource("frames")
animation = &"idle"
autoplay = "idle"
```

For 9-slice UI panels (`NinePatchRect`), map `godot_patch_margins` from `detect_nine_slice.py` directly to `patch_margin_left`, `patch_margin_top`, `patch_margin_right`, and `patch_margin_bottom`.

### 4. Verification checklist

- Confirm every `res://` path exists on disk and `frame_count * frame_width == sheet_width`.
- Confirm `load_steps == 1 + count(ext_resource) + count(sub_resource)`.
- Confirm `texture_filter = 1` (`Nearest`) is set for pixel-art nodes.
