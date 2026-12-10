import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from assemble_animation import assemble_animation, deflicker_frames, slice_grid_frames


class AssembleAnimationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_safe_deflicker_fixes_1px_speck_but_preserves_bounce_dome_and_sword_slash(self):
        # 4-frame bouncing slime: F2 dome rises 3 rows higher (alpha changes!) + F1 has 1px interior flicker speck
        frames = []
        heights = [8, 9, 12, 9]
        for idx, h in enumerate(heights):
            f = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
            d = ImageDraw.Draw(f)
            d.rectangle([4, 16 - h, 11, 15], fill=(40, 160, 80, 255))
            if idx == 1:
                # 1px isolated interior flicker speck -> MUST be restored!
                f.putpixel((7, 11), (255, 0, 0, 255))
            frames.append(f)

        out_dir = self.root / "slime"
        meta = assemble_animation(
            frames,
            out_dir,
            "slime_idle",
            align="bottom",
            padding=1,
            fps=6,
            loop=True,
            deflicker=True,
        )
        # ONLY the 1px interior flicker speck is reverted (NOT the 3-row F2 bounce dome!)
        self.assertEqual(meta["deflickered_pixels"], 1)
        with Image.open(out_dir / "slime_idle_sheet.png") as sheet:
            fw, fh = meta["frame_width"], meta["frame_height"]
            # F2 starts at x = 2 * fw; top of F2 dome must remain opaque green!
            f2 = sheet.crop((2 * fw, 0, 3 * fw, fh))
            self.assertEqual(f2.getchannel("A").histogram()[255], 8 * 12)
        # Verify GIF export has ZERO RGB drift on flat palette!
        with Image.open(out_dir / "slime_idle.gif") as gif:
            gif.seek(0)
            g_rgb = {px[:3] for px in gif.convert("RGBA").get_flattened_data() if px[3] > 0}
            self.assertEqual(g_rgb, {(40, 160, 80)})

    def test_body_lock_and_pixelize_no_trim_eliminate_sword_swing_torso_jitter(self):
        # 4-frame knight attack: torso locked at x=10..17, F2 sword swings +10px right
        frames = []
        for idx in range(4):
            f = Image.new("RGBA", (32, 20), (0, 0, 0, 0))
            d = ImageDraw.Draw(f)
            d.rectangle([10, 4, 17, 19], fill=(90, 140, 210, 255))  # fixed torso
            f.putpixel((13, 7), (255, 220, 40, 255))                # gold crest marker
            if idx == 1:
                d.rectangle([6, 8, 9, 10], fill=(220, 220, 230, 255))   # windup left
            elif idx == 2:
                d.rectangle([18, 8, 28, 10], fill=(220, 220, 230, 255)) # slash right (+11px!)
            frames.append(f)

        # 1) Test --anchor-x body-lock on trimmed frames
        meta1 = assemble_animation(
            frames,
            self.root / "body_lock",
            "attack",
            align="bottom",
            anchor_x="body-lock",
            export_gif=False,
            export_webp=False,
        )
        with Image.open(self.root / "body_lock/attack_sheet.png") as sheet:
            fw, fh = meta1["frame_width"], meta1["frame_height"]
            crest_xs = []
            for i in range(4):
                fr = sheet.crop((i * fw, 0, (i + 1) * fw, fh))
                xs = [x for y in range(fh) for x in range(fw) if fr.getpixel((x, y))[:3] == (255, 220, 40)]
                crest_xs.append(xs[0])
            self.assertEqual(len(set(crest_xs)), 1, f"Torso drifted horizontally: {crest_xs}")

        # 2) Test --pixelize --no-trim honors cell coordinates without drifting!
        hi_frames = [f.resize((192, 120), Image.Resampling.NEAREST) for f in frames]
        meta2 = assemble_animation(
            hi_frames,
            self.root / "pix_notrim",
            "attack_pix",
            trim=False,
            pixelize=True,
            pixel_pitch=6.0,
            colors=6,
            export_gif=False,
            export_webp=False,
        )
        self.assertTrue(meta2["audit"]["passes_pixel_art_gate"])
        with Image.open(self.root / "pix_notrim/attack_pix_sheet.png") as sheet:
            fw, fh = meta2["frame_width"], meta2["frame_height"]
            crest_xs = []
            for i in range(4):
                fr = sheet.crop((i * fw, 0, (i + 1) * fw, fh))
                xs = [x for y in range(fh) for x in range(fw) if fr.getpixel((x, y))[0] > 230 and fr.getpixel((x, y))[2] < 80]
                crest_xs.append(xs[0])
            self.assertEqual(len(set(crest_xs)), 1, f"--pixelize --no-trim drifted: {crest_xs}")

    def test_security_rejects_path_traversal_name(self):
        f = Image.new("RGBA", (8, 8), (100, 180, 80, 255))
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            assemble_animation([f, f], self.root / "sec", "../escape")

    def test_non_looping_deflicker_preserves_endpoints(self):
        f0 = Image.new("RGBA", (2, 2), (255, 0, 0, 255))
        f1 = Image.new("RGBA", (2, 2), (0, 255, 0, 255))
        f2 = Image.new("RGBA", (2, 2), (0, 255, 0, 255))
        fixed, count = deflicker_frames([f0, f1, f2], loop=False)
        self.assertEqual(count, 0)
        self.assertEqual(fixed[0].getpixel((0, 0)), (255, 0, 0, 255))

    def test_pixelize_frames_uniformly_locks_pitch_and_palette(self):
        f0 = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
        f1 = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
        for y in range(1, 7):
            for x in range(1, 7):
                c = (20, 40, 20, 255) if x in (1, 6) or y in (1, 6) else (100, 190, 80, 255)
                f0.putpixel((x, y), c)
                f1.putpixel((x, y), c)
        f1.putpixel((3, 3), (240, 170, 10, 255))
        hi = [f0.resize((48, 48), Image.Resampling.NEAREST), f1.resize((48, 48), Image.Resampling.NEAREST)]
        preview = self.root / "preview.png"
        meta = assemble_animation(
            hi,
            self.root / "pix_anim",
            "walk",
            pixelize=True,
            pixel_pitch=6.0,
            colors=6,
            preview_out=preview,
            export_gif=False,
            export_webp=False,
        )
        self.assertEqual(meta["frame_width"], 6)
        self.assertEqual(meta["frame_height"], 6)
        self.assertTrue(meta["audit"]["passes_pixel_art_gate"])
        self.assertTrue(preview.is_file())

    def test_deflicker_preserves_bobbing_1x1_eyes_and_anchor_cell_locks_torso(self):
        # 1) 4-frame idle bob: 1x1 dark eyes bob by 1px (down, mid, up, mid) -> MUST NOT be erased!
        bob_frames = []
        eye_ys = [6, 5, 4, 5]
        for ey in eye_ys:
            f = Image.new("RGBA", (12, 12), (0, 0, 0, 0))
            ImageDraw.Draw(f).rectangle([2, 2, 9, 10], fill=(70, 180, 80, 255))
            f.putpixel((4, ey), (15, 25, 15, 255))
            f.putpixel((7, ey), (15, 25, 15, 255))
            bob_frames.append(f)
        fixed, cnt = deflicker_frames(bob_frames, loop=True)
        self.assertEqual(cnt, 0)
        for fr, ey in zip(fixed, eye_ys):
            self.assertEqual(fr.getpixel((4, ey))[:3], (15, 25, 15))
            self.assertEqual(fr.getpixel((7, ey))[:3], (15, 25, 15))

        # 2) --pixelize --anchor-x cell (without --no-trim) keeps torso locked!
        frames = []
        for idx in range(3):
            f = Image.new("RGBA", (24, 16), (0, 0, 0, 0))
            d = ImageDraw.Draw(f)
            d.rectangle([8, 4, 13, 15], fill=(90, 140, 210, 255))
            f.putpixel((10, 6), (255, 220, 40, 255))
            if idx == 1:
                d.rectangle([14, 7, 22, 9], fill=(220, 220, 230, 255))
            frames.append(f.resize((144, 96), Image.Resampling.NEAREST))
        meta = assemble_animation(
            frames,
            self.root / "cell_lock",
            "swing_cell",
            trim=True,
            anchor_x="cell",
            pixelize=True,
            pixel_pitch=6.0,
            colors=6,
            export_gif=False,
            export_webp=False,
        )
        with Image.open(self.root / "cell_lock/swing_cell_sheet.png") as sheet:
            fw, fh = meta["frame_width"], meta["frame_height"]
            xs = [
                [x for y in range(fh) for x in range(fw) if sheet.crop((i * fw, 0, (i + 1) * fw, fh)).getpixel((x, y))[0] > 230][0]
                for i in range(3)
            ]
            self.assertEqual(len(set(xs)), 1, f"--anchor-x cell drifted: {xs}")


if __name__ == "__main__":
    unittest.main()
