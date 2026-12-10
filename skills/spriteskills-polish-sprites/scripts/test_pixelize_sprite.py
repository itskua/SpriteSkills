import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from pixelize_sprite import (
    audit_pixel_art,
    detect_square_grid,
    flat_data,
    main as pixelize_main,
    parse_hex,
    pixelize_sprite,
)


class PixelizeSpriteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def _make_upscaled_pixel_art(self, scale: int = 8) -> Path:
        base = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
        d = ImageDraw.Draw(base)
        d.rectangle([2, 2, 13, 13], fill=(115, 189, 85, 255), outline=(19, 38, 21, 255))
        d.rectangle([5, 5, 6, 6], fill=(11, 22, 12, 255))
        d.rectangle([9, 5, 10, 6], fill=(11, 22, 12, 255))
        d.rectangle([7, 9, 8, 10], fill=(244, 169, 0, 255))

        hi = base.resize((16 * scale, 16 * scale), Image.Resampling.NEAREST)
        px = hi.load()
        for y in range(hi.height):
            for x in range(hi.width):
                r, g, b, a = px[x, y]
                if a == 255:
                    delta = ((x + y) % 3) - 1
                    px[x, y] = (max(0, min(255, r + delta * 3)), max(0, min(255, g + delta * 3)), b, 255)
        path = self.root / f"ai_faux_{scale}.png"
        hi.save(path)
        return path

    def test_auto_detects_pitch_and_produces_true_1_to_1_pixel_art(self):
        src = self._make_upscaled_pixel_art(scale=8)
        out = self.root / "true_pixel.png"
        preview = self.root / "preview.png"
        report = pixelize_sprite(src, out, colors=8, preview_out=preview, preview_scale=4)

        self.assertAlmostEqual(report["detected_pitch"], 8.0, delta=0.3)
        self.assertEqual(report["audit"]["native_size"], [12, 12])
        self.assertEqual(report["audit"]["soft_alpha_pixels"], 0)
        self.assertEqual(report["audit"]["orphan_pixels"], 0)
        self.assertLessEqual(report["audit"]["unique_colors"], 8)
        self.assertTrue(report["audit"]["passes_pixel_art_gate"])
        self.assertTrue(preview.is_file())
        hexes = report["audit"]["palette_hex"]
        has_gold = any(int(h[1:3], 16) > 200 and int(h[3:5], 16) > 130 and int(h[5:7], 16) < 60 for h in hexes)
        self.assertTrue(has_gold, f"Expected gold accent preserved in palette {hexes}")

    def test_fractional_96x96_pitches_high_pitch_and_thin_arrow(self):
        # 1) 96x96 complex pixel grid scaled to fractional 5.33 and 10.67
        base96 = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
        px = base96.load()
        pal = [(20, 35, 20, 255), (110, 185, 80, 255), (210, 55, 50, 255), (240, 175, 25, 255)]
        for y in range(96):
            for x in range(96):
                if x in (0, 95) or y in (0, 95):
                    px[x, y] = pal[0]
                else:
                    px[x, y] = pal[((x * 3 + y * 5) // 2) % 4]

        for frac in (5.33, 10.67):
            sw = int(round(96 * frac))
            hi = base96.resize((sw, sw), Image.Resampling.NEAREST)
            g = detect_square_grid(hi)
            self.assertAlmostEqual(g["pitch"], frac, delta=0.12, msg=f"Failed fractional pitch {frac}")

        # 2) 14x14 icon @ 1K (pitch=56 -> previously capped at 32)
        hi56 = self._make_upscaled_pixel_art(scale=56)
        with Image.open(hi56) as im:
            tr = im.crop(im.getchannel("A").getbbox())
            self.assertAlmostEqual(detect_square_grid(tr)["pitch"], 56.0, delta=0.5)

        # 3) Thin 3x32 arrow @ pitch=16 (48x512 -> previously clamped by min(w,h)/4=12)
        arrow = Image.new("RGBA", (3, 32), (0, 0, 0, 0))
        apx = arrow.load()
        for y in range(32):
            apx[0, y] = (20, 30, 20, 255)
            apx[1, y] = (220, 220, 230, 255) if y < 6 else (150, 100, 50, 255)
            apx[2, y] = (20, 30, 20, 255)
        hi_arr = arrow.resize((48, 512), Image.Resampling.NEAREST)
        self.assertAlmostEqual(detect_square_grid(hi_arr)["pitch"], 16.0, delta=0.5)

    def test_already_1_to_1_sprite_is_not_crushed(self):
        sprite = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        px = sprite.load()
        for y in range(32):
            for x in range(32):
                px[x, y] = (20, 30, 20, 255) if (x in (0, 31) or y in (0, 31)) else (
                    (110 + (x * 7 + y * 13) % 90, 160, 70, 255)
                )
        p = self.root / "native32.png"
        sprite.save(p)
        out = self.root / "native32_out.png"
        rep = pixelize_sprite(p, out, colors=16)
        self.assertEqual(rep["detected_pitch"], 1.0)
        self.assertEqual(rep["audit"]["native_size"], [32, 32])

    def test_wide_sprite_fit_inside_and_outline_headroom_within_color_budget(self):
        # Wide bread-like sprite (240x160) must fit cleanly inside 32x32 WITH --outline AND <=16 colors!
        wide = Image.new("RGBA", (240, 160), (0, 0, 0, 0))
        d = ImageDraw.Draw(wide)
        d.rectangle([10, 10, 229, 149], fill=(210, 150, 70, 255), outline=(90, 50, 20, 255), width=8)
        src = self.root / "bread.png"
        wide.save(src)
        out = self.root / "bread_32.png"
        rep = pixelize_sprite(
            src,
            out,
            fit_inside=(32, 32),
            fit_canvas=(32, 32),
            align="center",
            colors=16,
            outline="#142414",
        )
        self.assertEqual(rep["audit"]["native_size"], [32, 32])
        self.assertLessEqual(rep["audit"]["unique_colors"], 16)
        self.assertTrue(rep["audit"]["passes_pixel_art_gate"])

        # Also verify legacy --target-height 32 --fit-canvas 32x32 auto-contains wide sprites without crashing!
        out2 = self.root / "bread_32_compat.png"
        rep2 = pixelize_sprite(src, out2, target_height=32, fit_canvas=(32, 32), align="center", colors=16)
        self.assertEqual(rep2["audit"]["native_size"], [32, 32])

    def test_despeckle_preserves_diagonals_eyes_rivets_and_speculars(self):
        im = Image.new("RGBA", (20, 20), (40, 120, 50, 255))
        px = im.load()
        # 1px diagonal silver line
        for i in range(4, 16):
            px[i, i] = (210, 220, 230, 255)
        # 1px bright white eye glint + 1px gold rivet
        px[5, 14] = (255, 255, 255, 255)
        px[14, 5] = (244, 170, 20, 255)
        # 1px subtle low-contrast interior noise speck (should be cleaned!)
        px[2, 16] = (46, 126, 54, 255)
        src = self.root / "features.png"
        im.save(src)
        out = self.root / "features_out.png"
        rep = pixelize_sprite(src, out, pitch=1.0, colors=0, despeckle=True, no_trim=True)
        with Image.open(out) as res:
            # Diagonal, bright eye glint, and gold rivet MUST survive 100%!
            for i in range(4, 16):
                self.assertEqual(res.getpixel((i, i))[:3], (210, 220, 230))
            self.assertEqual(res.getpixel((5, 14))[:3], (255, 255, 255))
            self.assertEqual(res.getpixel((14, 5))[:3], (244, 170, 20))
            # Low-contrast noise speck IS cleaned
            self.assertEqual(res.getpixel((2, 16))[:3], (40, 120, 50))
            self.assertEqual(rep["cleanup"]["specks_cleaned"], 1)

    def test_target_size_implies_no_trim_and_preserves_4x4_atlas_dimensions(self):
        # 4x4 atlas with transparent outer top/bottom rows must stay exact 128x128 (never 128x127!)
        atlas = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        d = ImageDraw.Draw(atlas)
        d.rectangle([0, 8, 255, 247], fill=(80, 150, 70, 255))
        src = self.root / "atlas.png"
        atlas.save(src)
        out = self.root / "atlas_128.png"
        rep = pixelize_sprite(src, out, target_size=(128, 128), colors=8)
        self.assertEqual(rep["audit"]["native_size"], [128, 128])

        # Also test --grid-cells 4x4 --cell-inset 4 strips gray borders cleanly
        out_strip = self.root / "atlas_strip_64.png"
        rep2 = pixelize_sprite(src, out_strip, target_size=(64, 64), grid_cells=(4, 4), cell_inset=4, colors=8)
        self.assertEqual(rep2["audit"]["native_size"], [64, 64])

    def test_target_size_exceeding_source_raises_clean_value_error(self):
        tiny = self.root / "tiny16.png"
        Image.new("RGBA", (16, 16), (100, 180, 80, 255)).save(tiny)
        with self.assertRaisesRegex(ValueError, "exceeds source dimension"):
            pixelize_sprite(tiny, self.root / "bad.png", target_size=(64, 64))

    def test_blank_image_fails_pixel_art_gate(self):
        blank = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
        aud = audit_pixel_art(blank)
        self.assertEqual(aud["opaque_pixels"], 0)
        self.assertFalse(aud["passes_pixel_art_gate"])

    def test_key_bg_removes_pure_white_at_low_tolerance_preserving_interior(self):
        im = Image.new("RGBA", (80, 80), (255, 255, 255, 255))
        d = ImageDraw.Draw(im)
        d.rectangle([16, 16, 63, 63], fill=(255, 255, 255, 255), outline=(20, 20, 20, 255), width=8)
        src = self.root / "white_bg.png"
        im.save(src)
        out = self.root / "keyed.png"
        # Low tolerance=8 previously failed because (255//8)*8 = 248!
        report = pixelize_sprite(src, out, target_size=(6, 6), key_bg=True, bg_tolerance=8, colors=4, no_trim=False)
        with Image.open(out) as res:
            self.assertEqual(res.getpixel((3, 3))[3], 255)
            self.assertGreater(res.getpixel((3, 3))[0], 220)
        self.assertTrue(report["audit"]["passes_pixel_art_gate"])

    def test_preset_cli_flag(self):
        preset = {
            "name": "test-32",
            "post_process": {
                "fit_inside": "32x32",
                "fit_canvas": "32x32",
                "align": "center",
                "colors": 8,
                "despeckle": True,
            },
        }
        pp = self.root / "preset.json"
        pp.write_text(json.dumps(preset), encoding="utf-8")
        src = self._make_upscaled_pixel_art(scale=8)
        out = self.root / "preset_out.png"
        rc = pixelize_main(["--input", str(src), "--output", str(out), "--preset", str(pp)])
        self.assertEqual(rc, 0)
        with Image.open(out) as im:
            self.assertEqual(im.size, (32, 32))

    def test_hd_preset_rejected_cleanly_and_multipass_repair_closes_3px_gap(self):
        # 1) HD preset (rasterize=false, binary_alpha_cutoff=null) exits rc=2 cleanly
        hd = {"name": "hd", "post_process": {"rasterize": False, "binary_alpha_cutoff": None}}
        hdp = self.root / "hd.json"
        hdp.write_text(json.dumps(hd), encoding="utf-8")
        src = self._make_upscaled_pixel_art(scale=8)
        with self.assertRaises(SystemExit) as cm:
            pixelize_main(["--input", str(src), "--output", str(self.root / "x.png"), "--preset", str(hdp)])
        self.assertEqual(cm.exception.code, 2)

        # 2) Multi-pass outline_mode="repair" seals a 4px consecutive silhouette gap!
        im = Image.new("RGBA", (14, 14), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle([2, 2, 11, 11], fill=(120, 190, 90, 255), outline=(20, 35, 20, 255))
        # Break a 4px gap along the top outline edge
        for x in range(5, 9):
            im.putpixel((x, 2), (120, 190, 90, 255))
        gp = self.root / "gap.png"
        im.save(gp)
        out = self.root / "repaired.png"
        rep = pixelize_sprite(gp, out, pitch=1.0, colors=0, outline="#142314", outline_mode="repair", no_trim=True)
        self.assertGreaterEqual(rep["cleanup"]["outline_pixels_added"], 4)
        with Image.open(out) as res:
            for x in range(5, 9):
                self.assertEqual(res.getpixel((x, 2))[:3], (20, 35, 20))


if __name__ == "__main__":
    unittest.main()
