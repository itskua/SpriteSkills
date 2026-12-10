import json
import tempfile
import unittest
from pathlib import Path

from export_animation import build_godot_scene, build_godot_spriteframes, build_web_css, main as export_main


class ExportAnimationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.meta = {
            "name": "slime_idle",
            "frame_count": 4,
            "frame_width": 28,
            "frame_height": 27,
            "sheet_size": [112, 27],
            "fps": 6.0,
            "loop": True,
            "outputs": {"spritesheet": "slime_idle_sheet.png"},
        }

    def test_godot_load_steps_formula_and_css_image_rendering_order(self):
        tres = build_godot_spriteframes([self.meta])
        # 1 + 1 ext_resource + 4 sub_resources = 6!
        self.assertIn("load_steps=6", tres)
        self.assertIn("region = Rect2(84, 0, 28, 27)", tres)
        self.assertIn('"loop": true', tres)

        tscn = build_godot_scene("res://assets/spriteskills/slime_frames.tres", "slime_idle")
        self.assertIn("texture_filter = 1", tscn)

        css = build_web_css([self.meta])
        self.assertIn("--scale: 4;", css)
        # crisp-edges MUST appear before pixelated so Chromium/Safari pick pixelated!
        self.assertLess(css.index("image-rendering: crisp-edges;"), css.index("image-rendering: pixelated;"))
        self.assertIn("steps(4) infinite", css)

    def test_cli_end_to_end(self):
        mp = self.root / "slime_idle.json"
        mp.write_text(json.dumps(self.meta), encoding="utf-8")
        out = self.root / "exported"
        rc = export_main(["--meta", str(mp), "--output-dir", str(out), "--character-name", "slime"])
        self.assertEqual(rc, 0)
        self.assertTrue((out / "slime_frames.tres").is_file())
        self.assertTrue((out / "slime.tscn").is_file())
        self.assertTrue((out / "slime.css").is_file())

    def test_one_shot_css_rests_on_final_frame_and_adversarial_inputs_rejected(self):
        one_shot = dict(self.meta, name="hero_attack", loop=False)
        css = build_web_css([one_shot])
        # 4 frames one-shot -> steps(3) 1 forwards ending at -3 * 28 = -84px (visible last frame!)
        self.assertIn("steps(3) 1 forwards", css)
        self.assertIn("calc(-84px * var(--scale))", css)

        # Reject duplicate names, fps=0, list JSON, path traversal, CSS quote injection
        with self.assertRaises(ValueError):
            build_godot_spriteframes([self.meta, self.meta])
        for bad in (
            dict(self.meta, fps=0),
            dict(self.meta, name='evil"; } body {'),
            dict(self.meta, outputs={"spritesheet": "../../etc/passwd"}),
            [1, 2, 3],
        ):
            bp = self.root / "bad.json"
            bp.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(SystemExit) as cm:
                export_main(["--meta", str(bp), "--output-dir", str(self.root / "out")])
            self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
