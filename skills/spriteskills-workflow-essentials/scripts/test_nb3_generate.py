import base64
import json
import struct
import tempfile
import unittest
from pathlib import Path

from nb3_generate import (
    MAX_REFERENCES,
    build_request_payload,
    extract_outputs,
    main as nb3_main,
    sanitize_payload_for_preview,
    update_manifest,
)


def _fake_png(width: int = 32, height: int = 48) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


class Nb3GenerateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.png_bytes = _fake_png(32, 48)
        self.ref_img = self.root / "ref.png"
        self.ref_img.write_bytes(self.png_bytes)

    def test_build_payload_with_nb3_features(self):
        payload = build_request_payload(
            "Layered HUD banner",
            ref_paths=[self.ref_img],
            aspect_ratio="16:9",
            image_size="2K",
            background="transparent",
            task="svg_layering",
            thinking_level="HIGH",
        )
        parts = payload["contents"][0]["parts"]
        self.assertEqual(parts[0]["inlineData"]["mimeType"], "image/png")
        self.assertEqual(parts[1]["text"], "Layered HUD banner")
        cfg = payload["generationConfig"]
        self.assertEqual(cfg["imageConfig"]["task"], "svg_layering")
        self.assertEqual(cfg["thinkingConfig"]["thinkingLevel"], "HIGH")
        preview = sanitize_payload_for_preview(payload)
        self.assertTrue(preview["contents"][0]["parts"][0]["inlineData"]["data"].startswith("<base64:"))

    def test_filters_thought_drafts_and_preserves_model_turn(self):
        draft_png = _fake_png(16, 16)
        final_png = _fake_png(64, 64)
        response = {
            "candidates": [
                {
                    "content": {
                        "role": "model",
                        "parts": [
                            {"text": "Internal draft reasoning", "thought": True},
                            {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(draft_png).decode()}, "thought": True},
                            {"text": "Final sprite ready"},
                            {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(final_png).decode()}, "thoughtSignature": "sig123"},
                        ],
                    }
                }
            ]
        }
        out_dir = self.root / "out"
        saved, texts, model_turn = extract_outputs(response, out_dir, "hero")
        self.assertEqual(texts, ["Final sprite ready"])
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["dimensions"], [64, 64])
        self.assertTrue((out_dir / "hero.png").is_file())
        self.assertFalse((out_dir / "hero_2.png").is_file())
        # Full model_turn keeps thoughtSignature intact for session history
        self.assertEqual(len(model_turn["parts"]), 4)

    def test_manifest_handles_sibling_dirs_posix_and_dimensions(self):
        out_dir = self.root / "assets_out"
        out_dir.mkdir()
        img_path = out_dir / "hud.png"
        img_path.write_bytes(self.png_bytes)
        manifest_dir = self.root / "meta_dir"
        manifest_dir.mkdir()
        manifest_path = manifest_dir / "spriteskills-manifest.json"
        update_manifest(
            manifest_path,
            [{"path": str(img_path), "mime_type": "image/png", "bytes": len(self.png_bytes), "sha12": "a" * 12, "dimensions": [32, 48]}],
            model="gemini-nano-banana-3",
            role="canonical",
            style_mode="pixel",
            base_dir=manifest_dir,
            derived_from=[self.ref_img],
        )
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(m["assets"][0]["path"], "../assets_out/hud.png")
        self.assertEqual(m["assets"][0]["dimensions"], [32, 48])
        self.assertEqual(m["assets"][0]["derived_from"], ["../ref.png"])

    def test_rejects_path_traversal_too_many_refs_and_missing_prompt_file(self):
        refs = [self.ref_img] * (MAX_REFERENCES + 1)
        with self.assertRaisesRegex(ValueError, "14"):
            build_request_payload("too many refs", ref_paths=refs)
        with self.assertRaises(SystemExit) as cm:
            nb3_main(["--prompt", "hi", "--out-dir", str(self.root / "o"), "--prefix", "../escape", "--dry-run"])
        self.assertEqual(cm.exception.code, 2)
        with self.assertRaises(SystemExit) as cm2:
            nb3_main(["--prompt-file", str(self.root / "nonexistent.txt"), "--out-dir", str(self.root / "o"), "--dry-run"])
        self.assertEqual(cm2.exception.code, 2)
        with self.assertRaises(SystemExit) as cm3:
            nb3_main(["--prompt", "hi", "--model", "../../bad?key=1", "--out-dir", str(self.root / "o"), "--dry-run"])
        self.assertEqual(cm3.exception.code, 2)

    def test_preset_dry_run(self):
        preset = {
            "name": "svg-test",
            "model": "gemini-nano-banana-3",
            "image_size": "2K",
            "aspect_ratio": "16:9",
            "task": "svg_layering",
            "prompt_prefix": "Crisp vector UI.",
            "hex_palette": ["#2ECC71"],
        }
        pp = self.root / "preset.json"
        pp.write_text(json.dumps(preset), encoding="utf-8")
        rc = nb3_main(["--prompt", "Play button", "--preset", str(pp), "--out-dir", str(self.root / "o"), "--dry-run"])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
