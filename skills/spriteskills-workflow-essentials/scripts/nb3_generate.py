#!/usr/bin/env python3
"""Direct Gemini API helper for SpriteSkills using Nano Banana 3 (gemini-nano-banana-3).

Uses only the Python 3 standard library (reads image dimensions via PNG/JPEG headers
or optional Pillow). Reads GEMINI_API_KEY strictly from the environment and passes it
via the x-goog-api-key header (never in URLs or logs). Filters out interim thinking
drafts (part.thought == True) while preserving thoughtSignature in multi-turn sessions.
"""

import argparse
import base64
import hashlib
import json
import mimetypes
import os
import re
import struct
import urllib.error
import urllib.request
from pathlib import Path

SAFE_MODEL_RE = re.compile(r"^[A-Za-z0-9._-]+$")

DEFAULT_MODEL = "gemini-nano-banana-3"
API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
MAX_REFERENCES = 14
VALID_SIZES = ("1K", "2K", "4K", "8K")
VALID_BACKGROUNDS = ("transparent", "opaque", "auto")
VALID_THINKING = ("MINIMAL", "MEDIUM", "HIGH")

MIME_TO_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
}


def sha12_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]


def validate_safe_prefix(prefix: str) -> str:
    cleaned = prefix.strip()
    if not cleaned:
        raise ValueError("--prefix cannot be empty.")
    if any(ch in cleaned for ch in ("/", "\\", "\x00")) or cleaned in (".", "..") or ".." in cleaned:
        raise ValueError(f"Unsafe --prefix {prefix!r}: path separators and '..' are forbidden.")
    return cleaned


def safe_output_path(out_dir: Path, filename: str) -> Path:
    base = out_dir.resolve()
    target = (out_dir / filename).resolve()
    if not target.is_relative_to(base):
        raise ValueError(f"Output path {filename!r} escapes --out-dir.")
    return target


def detect_image_dimensions(raw: bytes, mime: str) -> list[int] | None:
    """Detect [width, height] using stdlib PNG header parsing (with optional Pillow fallback)."""
    if mime == "image/png" and len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", raw[16:24])
        return [int(w), int(h)]
    try:
        import io
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as im:
            return [int(im.width), int(im.height)]
    except Exception:
        return None


def guess_mime_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".png":
        return "image/png"
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".webp":
        return "image/webp"
    if ext == ".svg":
        return "image/svg+xml"
    mime, _ = mimetypes.guess_type(str(path))
    if not mime or not mime.startswith("image/"):
        raise ValueError(f"Unsupported or non-image reference file: {path}")
    return mime


def load_reference_part(path: Path) -> dict:
    if not path.is_file():
        raise FileNotFoundError(f"Reference image not found: {path}")
    data = path.read_bytes()
    if not data:
        raise ValueError(f"Reference image is empty: {path}")
    return {
        "inlineData": {
            "mimeType": guess_mime_type(path),
            "data": base64.b64encode(data).decode("ascii"),
        }
    }


def load_preset_file(preset_path: Path) -> dict:
    raw = json.loads(preset_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid preset JSON: {preset_path}")
    return raw


def load_session_contents(session_path: Path | None, max_turns: int | None = None) -> tuple[list, list[str]]:
    warnings: list[str] = []
    if not session_path or not session_path.exists():
        return [], warnings
    size_bytes = session_path.stat().st_size
    if size_bytes > 12 * 1024 * 1024:
        warnings.append(
            f"Session file {session_path.name} is {size_bytes / (1024*1024):.1f} MB (approaching 20 MB API limit); "
            "consider using --max-session-turns or starting a fresh session referencing the latest output."
        )
    raw = json.loads(session_path.read_text(encoding="utf-8"))
    contents = raw.get("contents")
    if not isinstance(contents, list):
        raise ValueError(f"Invalid session file (missing 'contents' list): {session_path}")
    if max_turns and max_turns > 0 and len(contents) > max_turns * 2:
        contents = contents[-(max_turns * 2) :]
    return contents, warnings


def build_request_payload(
    prompt: str,
    *,
    ref_paths: list[Path] | None = None,
    aspect_ratio: str | None = None,
    image_size: str | None = None,
    background: str | None = None,
    task: str | None = None,
    thinking_level: str | None = None,
    modalities: list[str] | None = None,
    prior_contents: list | None = None,
) -> dict:
    if not prompt or not prompt.strip():
        raise ValueError("Prompt text cannot be empty.")
    refs = list(ref_paths or [])
    if len(refs) > MAX_REFERENCES:
        raise ValueError(f"Nano Banana 3 accepts at most {MAX_REFERENCES} reference images (got {len(refs)}).")
    if image_size and image_size not in VALID_SIZES:
        raise ValueError(f"image_size must be one of {VALID_SIZES}, got {image_size!r}.")
    if background and background not in VALID_BACKGROUNDS:
        raise ValueError(f"background must be one of {VALID_BACKGROUNDS}, got {background!r}.")
    if thinking_level and thinking_level not in VALID_THINKING:
        raise ValueError(f"thinking_level must be one of {VALID_THINKING}, got {thinking_level!r}.")

    parts: list[dict] = []
    for ref in refs:
        parts.append(load_reference_part(ref))
    parts.append({"text": prompt})

    contents = list(prior_contents or [])
    contents.append({"role": "user", "parts": parts})

    gen_config: dict = {
        "responseModalities": modalities or ["TEXT", "IMAGE"],
    }
    image_config: dict = {}
    if aspect_ratio:
        image_config["aspectRatio"] = aspect_ratio
    if image_size:
        image_config["imageSize"] = image_size
    if background:
        image_config["background"] = background
    if task:
        image_config["task"] = task
    if image_config:
        gen_config["imageConfig"] = image_config
    if thinking_level:
        gen_config["thinkingConfig"] = {"thinkingLevel": thinking_level}

    return {
        "contents": contents,
        "generationConfig": gen_config,
    }


def sanitize_payload_for_preview(payload: dict) -> dict:
    """Replace base64 inlineData blobs with compact metadata for safe dry-run display."""
    clean = json.loads(json.dumps(payload))
    for turn in clean.get("contents", []):
        for part in turn.get("parts", []):
            inline = part.get("inlineData")
            if isinstance(inline, dict) and "data" in inline:
                inline["data"] = f"<base64:{len(inline['data'])} chars>"
    return clean


def call_gemini_api(model: str, payload: dict, api_key: str, timeout: int = 180) -> dict:
    if timeout <= 0:
        raise ValueError("--timeout must be a positive integer.")
    url = f"{API_BASE}/{model}:generateContent"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Gemini API HTTP {exc.code}: {err_body}") from exc


def extract_outputs(
    response: dict,
    out_dir: Path,
    prefix: str,
    *,
    save_thoughts: bool = False,
) -> tuple[list[dict], list[str], dict | None]:
    validate_safe_prefix(prefix)
    out_dir.mkdir(parents=True, exist_ok=True)
    candidates = response.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini API returned no candidates: {json.dumps(response)[:500]}")

    content = candidates[0].get("content") or {}
    parts = content.get("parts") or []
    saved: list[dict] = []
    texts: list[str] = []
    img_idx = 0
    thought_idx = 0

    for part in parts:
        is_thought = part.get("thought") is True
        if is_thought and not save_thoughts:
            # Skip interim reasoning drafts (e.g. under thinkingLevel="HIGH") from final saved assets & texts!
            continue

        if "text" in part and isinstance(part["text"], str):
            if not is_thought:
                texts.append(part["text"])

        inline = part.get("inlineData")
        if isinstance(inline, dict) and inline.get("data"):
            mime = inline.get("mimeType", "image/png")
            ext = MIME_TO_EXT.get(mime, ".bin")
            raw = base64.b64decode(inline["data"])
            if is_thought:
                thought_idx += 1
                filename = f"{prefix}_thought_{thought_idx}{ext}"
            else:
                img_idx += 1
                suffix = "" if img_idx == 1 else f"_{img_idx}"
                filename = f"{prefix}{suffix}{ext}"
            out_path = safe_output_path(out_dir, filename)
            out_path.write_bytes(raw)
            entry = {
                "path": str(out_path),
                "mime_type": mime,
                "bytes": len(raw),
                "sha12": sha12_bytes(raw),
                "dimensions": detect_image_dimensions(raw, mime),
            }
            if is_thought:
                entry["thought"] = True
            saved.append(entry)
    return saved, texts, content if parts else None


def _rel_posix(target: Path, base: Path) -> str:
    return Path(os.path.relpath(target.resolve(), base.resolve())).as_posix()


def update_manifest(
    manifest_path: Path,
    saved_files: list[dict],
    *,
    model: str,
    role: str,
    style_mode: str,
    base_dir: Path,
    derived_from: list[Path] | list[str] | None = None,
    notes: str | None = None,
) -> None:
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        manifest = {"version": "1.0", "model": model, "assets": []}

    derived_rel = None
    if derived_from:
        derived_rel = [
            _rel_posix(Path(p), base_dir) if isinstance(p, Path) else str(p)
            for p in derived_from
        ]

    assets = manifest.setdefault("assets", [])
    for item in saved_files:
        if item.get("thought"):
            continue
        p = Path(item["path"])
        rel_path = _rel_posix(p, base_dir)
        entry = {
            "id": p.stem,
            "path": rel_path,
            "sha12": item["sha12"],
            "mime_type": item["mime_type"],
            "dimensions": item.get("dimensions"),
            "role": role,
            "style_mode": style_mode,
            "model": model,
            "derived_from": derived_rel,
            "notes": notes,
        }
        replaced = False
        for idx, existing in enumerate(assets):
            if existing.get("path") == rel_path:
                assets[idx] = entry
                replaced = True
                break
        if not replaced:
            assets.append(entry)

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    prompt_group = parser.add_mutually_exclusive_group(required=True)
    prompt_group.add_argument("--prompt", help="Generation or edit prompt text")
    prompt_group.add_argument("--prompt-file", type=Path, help="Read prompt text from a UTF-8 file")
    parser.add_argument("--preset", type=Path, help="Optional SpriteSkills preset JSON to load model/style/prompt defaults")
    parser.add_argument("--model", default=None, help=f"Gemini model ID (default: {DEFAULT_MODEL})")
    parser.add_argument("--out-dir", type=Path, required=True, help="Directory to save generated outputs")
    parser.add_argument("--prefix", default="asset", help="Filename prefix for saved outputs")
    parser.add_argument("--ref", type=Path, action="append", default=[], help="Reference image path (repeatable, max 14)")
    parser.add_argument("--aspect-ratio", default=None, help="Target aspect ratio (e.g. 1:1, 16:9, 4:1, 21:9)")
    parser.add_argument("--image-size", choices=VALID_SIZES, default=None, help="Output resolution tier (1K, 2K, 4K, 8K)")
    parser.add_argument("--background", choices=VALID_BACKGROUNDS, default=None, help="Background mode (transparent, opaque, auto)")
    parser.add_argument("--task", default=None, help="Optional imageConfig task (e.g. svg_layering)")
    parser.add_argument("--thinking-level", choices=VALID_THINKING, default=None, help="Reasoning depth for layout/isolation")
    parser.add_argument("--image-only", action="store_true", help="Request only IMAGE modality without TEXT")
    parser.add_argument("--save-thoughts", action="store_true", help="Also save interim thought draft images (*_thought_N)")
    parser.add_argument("--session", type=Path, help="JSON file to load and append multi-turn history")
    parser.add_argument("--max-session-turns", type=int, default=6, help="Max prior turn pairs kept in --session (default: 6)")
    parser.add_argument("--manifest", type=Path, help="Optional spriteskills-manifest.json to update")
    parser.add_argument("--role", default="canonical", help="Asset role recorded in manifest")
    parser.add_argument("--style-mode", default=None, help="Style mode recorded in manifest (pixel or detailed)")
    parser.add_argument("--notes", help="Optional short notes for manifest entry")
    parser.add_argument("--timeout", type=int, default=180, help="HTTP timeout in seconds")
    parser.add_argument("--dry-run", action="store_true", help="Print sanitized request payload without calling API")
    args = parser.parse_args(argv)

    try:
        validate_safe_prefix(args.prefix)
        if args.timeout <= 0:
            raise ValueError("--timeout must be a positive integer.")

        preset = load_preset_file(args.preset) if args.preset else {}
        base_prompt = args.prompt if args.prompt is not None else args.prompt_file.read_text(encoding="utf-8").strip()

        # Compose prompt cleanly with preset prefix/suffix/palette/font if --preset supplied
        prompt_parts: list[str] = []
        if preset.get("prompt_prefix"):
            prompt_parts.append(str(preset["prompt_prefix"]).strip())
        prompt_parts.append(base_prompt)
        if preset.get("hex_palette"):
            prompt_parts.append("Palette hex codes: " + ", ".join(preset["hex_palette"]) + ".")
        if preset.get("font_family"):
            prompt_parts.append(f"Typography font family: {preset['font_family']}.")
        if preset.get("prompt_suffix"):
            prompt_parts.append(str(preset["prompt_suffix"]).strip())
        prompt = " ".join(p for p in prompt_parts if p)

        model = args.model or preset.get("model") or DEFAULT_MODEL
        if not SAFE_MODEL_RE.match(model) or ".." in model:
            raise ValueError(f"Unsafe --model {model!r}: only ASCII letters, digits, '.', '_' and '-' are allowed.")
        aspect_ratio = args.aspect_ratio or preset.get("aspect_ratio")
        image_size = args.image_size or preset.get("image_size")
        background = args.background or preset.get("background")
        task = args.task or preset.get("task")
        thinking_level = args.thinking_level or preset.get("thinking_level")
        style_mode = args.style_mode or preset.get("style_mode") or ("detailed" if task == "svg_layering" else "pixel")

        refs: list[Path] = []
        preset_warnings: list[str] = []
        if preset.get("style_references"):
            for r in preset["style_references"]:
                rp = Path(r)
                if rp.is_file():
                    refs.append(rp)
                else:
                    preset_warnings.append(f"Preset style_reference not found on disk (skipped): {r}")
        refs.extend(args.ref)

        prior_contents, session_warnings = load_session_contents(args.session, max_turns=args.max_session_turns)
        session_warnings = preset_warnings + session_warnings
        modalities = ["IMAGE"] if args.image_only else ["TEXT", "IMAGE"]

        payload = build_request_payload(
            prompt,
            ref_paths=refs,
            aspect_ratio=aspect_ratio,
            image_size=image_size,
            background=background,
            task=task,
            thinking_level=thinking_level,
            modalities=modalities,
            prior_contents=prior_contents,
        )
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        parser.exit(2, f"{exc}\n")

    if args.dry_run:
        print(
            json.dumps(
                {
                    "endpoint": f"{API_BASE}/{model}:generateContent",
                    "warnings": session_warnings,
                    "payload": sanitize_payload_for_preview(payload),
                },
                indent=2,
            )
        )
        return 0

    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        parser.exit(
            2,
            "GEMINI_API_KEY is not set (or blank) in the environment. Export it before running, "
            "or use Antigravity's built-in image-generator subagent.\n",
        )

    try:
        response = call_gemini_api(model, payload, api_key, timeout=args.timeout)
        saved, texts, model_content = extract_outputs(
            response,
            args.out_dir,
            args.prefix,
            save_thoughts=args.save_thoughts,
        )
        if args.session and model_content:
            updated_contents = list(payload["contents"])
            updated_contents.append(model_content)
            if args.max_session_turns and args.max_session_turns > 0:
                updated_contents = updated_contents[-(args.max_session_turns * 2) :]
            args.session.parent.mkdir(parents=True, exist_ok=True)
            args.session.write_text(
                json.dumps({"model": model, "contents": updated_contents}, indent=2) + "\n",
                encoding="utf-8",
            )

        if args.manifest and saved:
            update_manifest(
                args.manifest,
                saved,
                model=model,
                role=args.role,
                style_mode=style_mode,
                base_dir=args.manifest.parent,
                derived_from=refs if refs else None,
                notes=args.notes,
            )
    except (RuntimeError, ValueError, OSError, json.JSONDecodeError) as exc:
        parser.exit(2, f"{exc}\n")

    print(
        json.dumps(
            {
                "model": model,
                "saved": saved,
                "texts": texts,
                "warnings": session_warnings,
                "session": str(args.session) if args.session else None,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
