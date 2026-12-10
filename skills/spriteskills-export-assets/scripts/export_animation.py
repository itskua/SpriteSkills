#!/usr/bin/env python3
"""Generate verified Godot 4.x SpriteFrames (.tres), AnimatedSprite2D (.tscn), and Web CSS steps() from animation JSON.

Reads one or more <name>.json metadata files produced by assemble_animation.py so load_steps,
Rect2 frame coordinates, fps, loop/one-shot steps() math, and identifiers are guaranteed safe and accurate.

Uses Python 3 standard library only; makes no network calls.
"""

import argparse
import json
import re
from pathlib import Path

SAFE_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]+$")
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def validate_safe_slug(value: str, label: str = "name") -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string.")
    cleaned = value.strip()
    if not cleaned or not SAFE_SLUG_RE.match(cleaned):
        raise ValueError(
            f"Unsafe {label} {value!r}: only ASCII letters, digits, '_' and '-' are allowed."
        )
    return cleaned


def validate_safe_filename(value: str, label: str = "spritesheet filename") -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string.")
    cleaned = value.strip()
    if not cleaned or ".." in cleaned or not SAFE_FILENAME_RE.match(cleaned):
        raise ValueError(
            f"Unsafe {label} {value!r}: must be a clean basename without path separators or '..'."
        )
    return cleaned


def validate_animation_meta(anim: object) -> dict:
    if not isinstance(anim, dict):
        raise ValueError("Each animation metadata JSON must be a JSON object.")
    name = validate_safe_slug(anim.get("name"), "animation name")
    outputs = anim.get("outputs")
    if not isinstance(outputs, dict) or "spritesheet" not in outputs:
        raise ValueError(f"Animation {name!r}: missing outputs.spritesheet.")
    sheet_file = validate_safe_filename(outputs["spritesheet"], "outputs.spritesheet")

    try:
        fw = int(anim["frame_width"])
        fh = int(anim["frame_height"])
        count = int(anim["frame_count"])
        fps = float(anim["fps"])
        sheet_size = anim["sheet_size"]
        if not isinstance(sheet_size, list) or len(sheet_size) != 2:
            raise ValueError("sheet_size must be [width, height].")
        sheet_w, sheet_h = int(sheet_size[0]), int(sheet_size[1])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Animation {name!r}: invalid numeric metadata ({exc}).") from exc

    if fw < 1 or fh < 1 or count < 1:
        raise ValueError(f"Animation {name!r}: frame_width, frame_height, and frame_count must be >= 1.")
    if fps <= 0:
        raise ValueError(f"Animation {name!r}: fps must be > 0 (got {fps}).")
    if fw * count != sheet_w or fh != sheet_h:
        raise ValueError(f"Animation {name!r}: frame layout {count}x{fw}x{fh} != sheet_size {[sheet_w, sheet_h]}.")

    return {
        "name": name,
        "sheet_file": sheet_file,
        "fw": fw,
        "fh": fh,
        "count": count,
        "fps": fps,
        "loop": bool(anim.get("loop", True)),
    }


def validate_animations_list(animations: list) -> list[dict]:
    if not animations:
        raise ValueError("Provide at least one animation JSON metadata object.")
    validated = [validate_animation_meta(a) for a in animations]
    seen: set[str] = set()
    for a in validated:
        if a["name"] in seen:
            raise ValueError(f"Duplicate animation name {a['name']!r} across --meta inputs.")
        seen.add(a["name"])
    return validated


def build_godot_spriteframes(
    animations: list[dict],
    *,
    res_prefix: str = "res://assets/spriteskills",
) -> str:
    parsed = validate_animations_list(animations)
    prefix = res_prefix.rstrip("/")
    ext_lines: list[str] = []
    sub_lines: list[str] = []
    anim_blocks: list[str] = []

    for anim in parsed:
        name = anim["name"]
        fw, fh, count, fps = anim["fw"], anim["fh"], anim["count"], anim["fps"]
        loop = "true" if anim["loop"] else "false"
        ext_id = f"{name}_sheet"
        ext_lines.append(f'[ext_resource type="Texture2D" path="{prefix}/{anim["sheet_file"]}" id="{ext_id}"]')

        frame_refs: list[str] = []
        for i in range(count):
            sub_id = f"AtlasTexture_{name}_{i}"
            sub_lines.append(
                f'[sub_resource type="AtlasTexture" id="{sub_id}"]\n'
                f'atlas = ExtResource("{ext_id}")\n'
                f"region = Rect2({i * fw}, 0, {fw}, {fh})"
            )
            frame_refs.append(f'{{"duration": 1.0, "texture": SubResource("{sub_id}")}}')

        frames_str = ",\n".join(f"  {r}" for r in frame_refs)
        anim_blocks.append(
            "{\n"
            f'"frames": [\n{frames_str}\n],\n'
            f'"loop": {loop},\n'
            f'"name": &"{name}",\n'
            f'"speed": {fps:.2f}\n'
            "}"
        )

    load_steps = 1 + len(ext_lines) + len(sub_lines)
    sections = [
        f'[gd_resource type="SpriteFrames" load_steps={load_steps} format=3]',
        "\n".join(ext_lines),
        "\n\n".join(sub_lines),
        "[resource]\nanimations = [" + ", ".join(anim_blocks) + "]",
    ]
    return "\n\n".join(sections) + "\n"


def build_godot_scene(
    frames_res_path: str,
    default_animation: str,
    *,
    pixel_art: bool = True,
) -> str:
    anim = validate_safe_slug(default_animation, "default_animation")
    filter_line = "texture_filter = 1\n" if pixel_art else ""
    return (
        '[gd_scene load_steps=2 format=3]\n\n'
        f'[ext_resource type="SpriteFrames" path="{frames_res_path}" id="frames"]\n\n'
        '[node name="AnimatedSprite2D" type="AnimatedSprite2D"]\n'
        f"{filter_line}"
        'sprite_frames = ExtResource("frames")\n'
        f'animation = &"{anim}"\n'
        f'autoplay = "{anim}"\n'
    )


def build_web_css(
    animations: list[dict],
    *,
    css_asset_prefix: str = "./assets/animations",
    pixel_art: bool = True,
) -> str:
    parsed = validate_animations_list(animations)
    prefix = css_asset_prefix.rstrip("/")
    blocks: list[str] = []
    reduce_selectors: list[str] = []

    for anim in parsed:
        name = anim["name"]
        cls = name.replace("_", "-")
        fw, fh, count, fps = anim["fw"], anim["fh"], anim["count"], anim["fps"]
        render_lines = (
            "  image-rendering: crisp-edges;\n"
            "  image-rendering: pixelated;\n"
            if pixel_art
            else ""
        )

        if count <= 1:
            blocks.append(
                f".{cls} {{\n"
                "  --scale: 4;\n"
                f"  width: calc({fw}px * var(--scale));\n"
                f"  height: calc({fh}px * var(--scale));\n"
                f'  background: url("{prefix}/{anim["sheet_file"]}") 0 0 no-repeat;\n'
                f"  background-size: calc({fw}px * var(--scale)) calc({fh}px * var(--scale));\n"
                f"{render_lines}"
                "}"
            )
            continue

        if anim["loop"]:
            # Looping: steps(count) wraps cleanly from -count*fw back to 0
            step_cnt = count
            duration = count / fps
            end_x = -fw * count
            anim_rule = f"animation: {cls} {duration:.4f}s steps({step_cnt}) infinite;"
        else:
            # One-shot: steps(count - 1) ends ON the final frame -(count - 1)*fw so 1 forwards stays visible!
            step_cnt = count - 1
            duration = step_cnt / fps
            end_x = -fw * step_cnt
            anim_rule = f"animation: {cls} {duration:.4f}s steps({step_cnt}) 1 forwards;"

        blocks.append(
            f".{cls} {{\n"
            "  --scale: 4;\n"
            f"  width: calc({fw}px * var(--scale));\n"
            f"  height: calc({fh}px * var(--scale));\n"
            f'  background: url("{prefix}/{anim["sheet_file"]}") 0 0 no-repeat;\n'
            f"  background-size: calc({fw * count}px * var(--scale)) calc({fh}px * var(--scale));\n"
            f"{render_lines}"
            f"  {anim_rule}\n"
            "}\n\n"
            f"@keyframes {cls} {{\n"
            "  from { background-position-x: 0; }\n"
            f"  to   {{ background-position-x: calc({end_x}px * var(--scale)); }}\n"
            "}"
        )
        reduce_selectors.append(f".{cls}")

    if reduce_selectors:
        blocks.append(
            "@media (prefers-reduced-motion: reduce) {\n"
            f"  {', '.join(reduce_selectors)} {{ animation: none; }}\n"
            "}"
        )
    return "\n\n".join(blocks) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--meta", type=Path, nargs="+", required=True, help="One or more <name>.json files from assemble_animation.py")
    parser.add_argument("--output-dir", type=Path, required=True, help="Directory for generated Godot/CSS files")
    parser.add_argument("--target", choices=("all", "godot", "web"), default="all", help="Export target (default: all)")
    parser.add_argument("--character-name", default="character", help="Base filename for .tres/.tscn/.css outputs")
    parser.add_argument("--res-prefix", default="res://assets/spriteskills", help="Godot res:// folder for textures & resources")
    parser.add_argument("--css-prefix", default="./assets/animations", help="CSS URL prefix for spritesheets")
    parser.add_argument("--detailed", action="store_true", help="Disable pixel-art texture_filter / image-rendering rules")
    args = parser.parse_args(argv)

    try:
        char_slug = validate_safe_slug(args.character_name, "character-name")
        animations = [json.loads(p.read_text(encoding="utf-8")) for p in args.meta]
        parsed = validate_animations_list(animations)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        written: dict[str, str] = {}

        if args.target in ("all", "godot"):
            tres_name = f"{char_slug}_frames.tres"
            tscn_name = f"{char_slug}.tscn"
            tres_path = args.output_dir / tres_name
            tscn_path = args.output_dir / tscn_name
            tres_path.write_text(build_godot_spriteframes(animations, res_prefix=args.res_prefix), encoding="utf-8")
            tscn_path.write_text(
                build_godot_scene(
                    f"{args.res_prefix.rstrip('/')}/{tres_name}",
                    parsed[0]["name"],
                    pixel_art=not args.detailed,
                ),
                encoding="utf-8",
            )
            written["godot_tres"] = str(tres_path)
            written["godot_tscn"] = str(tscn_path)

        if args.target in ("all", "web"):
            css_path = args.output_dir / f"{char_slug}.css"
            css_path.write_text(
                build_web_css(animations, css_asset_prefix=args.css_prefix, pixel_art=not args.detailed),
                encoding="utf-8",
            )
            written["web_css"] = str(css_path)
    except (ValueError, OSError, KeyError, TypeError, ZeroDivisionError, json.JSONDecodeError) as exc:
        parser.exit(2, f"{exc}\n")

    print(json.dumps({"character": char_slug, "animations": [a["name"] for a in parsed], "written": written}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
