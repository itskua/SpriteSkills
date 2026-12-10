import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from slice_sheet import parse_hex_color, quantize_to_palette, slice_sheet


class SliceSheetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sheet_path = self.root / "sheet.png"
        im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        draw.rectangle([4, 6, 19, 25], fill=(200, 50, 40, 255))
        draw.rectangle([38, 10, 55, 23], fill=(40, 120, 220, 255))
        draw.rectangle([6, 40, 17, 57], fill=(60, 190, 90, 255))
        draw.rectangle([40, 38, 59, 59], fill=(230, 190, 60, 255))
        im.save(self.sheet_path)

    def test_alpha_slice_normalize_bottom_and_names(self):
        out = self.root / "alpha_out"
        report = slice_sheet(
            self.sheet_path,
            out,
            mode="alpha",
            trim="tightest",
            normalize=True,
            align="bottom",
            names=["red", "blue", "green", "gold"],
        )
        self.assertEqual(report["count"], 4)
        self.assertEqual([s["name"] for s in report["slices"]], ["red", "blue", "green", "gold"])
        for s in report["slices"]:
            self.assertEqual(s["size"], [20, 22])
            self.assertTrue((out / s["file"]).is_file())
        with Image.open(out / "blue.png") as blue:
            self.assertEqual(blue.getpixel((10, 21))[3], 255)
            self.assertEqual(blue.getpixel((10, 0))[3], 0)

    def test_ghost_alpha_haze_ignored_and_reading_order_jitter_safe(self):
        # 3 sprites in one row with 1px Y-jitter + invisible alpha=2 haze in top-right!
        im = Image.new("RGBA", (180, 60), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle([150, 0, 170, 12], fill=(120, 120, 120, 2))   # faint alpha=2 ghost!
        d.rectangle([10, 11, 41, 42], fill=(200, 50, 40, 255))   # left
        d.rectangle([60, 10, 91, 41], fill=(50, 180, 60, 255))   # mid (1px higher!)
        d.rectangle([110, 12, 141, 43], fill=(40, 120, 220, 255)) # right (1px lower!)
        p = self.root / "jitter_ghost.png"
        im.save(p)

        out = self.root / "jg_out"
        rep = slice_sheet(p, out, mode="alpha", pixelize=True, pixel_pitch=4.0, colors=6, names=["left", "mid", "right"])
        self.assertEqual(rep["count"], 3)
        self.assertEqual([s["name"] for s in rep["slices"]], ["left", "mid", "right"])
        self.assertTrue(rep["all_pass_pixel_art_gate"])
        # Confirm left sprite is red (not shifted!)
        with Image.open(out / "left.png") as left:
            self.assertGreater(left.getpixel((4, 4))[0], 150)

    def test_sort_columns_groups_stacked_buttons(self):
        im = Image.new("RGBA", (160, 120), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        # Left column: 3 stacked buttons; Right column: 1 tall panel
        d.rectangle([10, 10, 60, 30], fill=(200, 50, 50, 255))
        d.rectangle([10, 45, 60, 65], fill=(50, 200, 50, 255))
        d.rectangle([10, 80, 60, 100], fill=(50, 50, 200, 255))
        d.rectangle([80, 15, 150, 105], fill=(200, 200, 50, 255))
        p = self.root / "ui.png"
        im.save(p)
        rep = slice_sheet(p, self.root / "ui_out", mode="alpha", sort_mode="columns", names=["b1", "b2", "b3", "panel"])
        self.assertEqual(rep["count"], 4)
        self.assertEqual(rep["slices"][3]["size"], [71, 91])

    def test_security_path_traversal_and_duplicate_names_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            slice_sheet(self.sheet_path, self.root / "sec1", names=["../escape", "b", "c", "d"])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            slice_sheet(self.sheet_path, self.root / "sec2", names=["dup", "dup", "c", "d"])
        with self.assertRaisesRegex(ValueError, "Do not combine --resize with --pixelize"):
            slice_sheet(self.sheet_path, self.root / "sec3", pixelize=True, resize=(32, 32))

    def test_pixelize_sheet_locks_grid_and_palette_with_audit(self):
        sheet = Image.new("RGBA", (120, 60), (0, 0, 0, 0))
        icon = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
        d = ImageDraw.Draw(icon)
        d.rectangle([1, 1, 6, 6], fill=(110, 185, 80, 255), outline=(20, 35, 20, 255))
        hi = icon.resize((48, 48), Image.Resampling.NEAREST)
        sheet.paste(hi, (6, 6))
        sheet.paste(hi, (66, 6))
        p = self.root / "pix_sheet.png"
        sheet.save(p)
        preview = self.root / "preview.png"
        report = slice_sheet(
            p,
            self.root / "pix_out",
            mode="grid",
            cols=2,
            rows=1,
            pixelize=True,
            pixel_pitch=6.0,
            colors=4,
            preview_out=preview,
        )
        self.assertEqual(report["count"], 2)
        self.assertEqual(report["slices"][0]["size"], [6, 6])
        self.assertTrue(report["all_pass_pixel_art_gate"])
        self.assertTrue(preview.is_file())

    def test_fit_inside_preserves_relative_scale_without_upscaling_small_sprites(self):
        # 16x16 small coin next to 64x64 shield -> --fit-inside 32x32 MUST produce 8x8 + 32x32 (no crash!)
        sheet = Image.new("RGBA", (120, 80), (0, 0, 0, 0))
        d = ImageDraw.Draw(sheet)
        d.rectangle([8, 48, 23, 63], fill=(240, 180, 30, 255), outline=(30, 20, 10, 255))     # 16x16 coin
        d.rectangle([40, 8, 103, 71], fill=(120, 160, 210, 255), outline=(20, 30, 45, 255))   # 64x64 shield
        p = self.root / "mixed_fit.png"
        sheet.save(p)
        rep = slice_sheet(p, self.root / "mf_out", mode="alpha", pixelize=True, fit_inside=(32, 32), colors=8)
        self.assertEqual(rep["count"], 2)
        self.assertEqual(rep["slices"][0]["size"], [8, 8])
        self.assertEqual(rep["slices"][1]["size"], [32, 32])
        self.assertTrue(rep["all_pass_pixel_art_gate"])

    def test_quantize_preserves_alpha_and_rejects_empty(self):
        im = Image.new("RGBA", (2, 1))
        im.putdata([(250, 10, 10, 128), (0, 0, 0, 0)])
        q = quantize_to_palette(im, [(255, 0, 0), (0, 0, 255)])
        q_data = q.get_flattened_data() if hasattr(q, "get_flattened_data") else q.getdata()
        self.assertEqual(list(q_data), [(255, 0, 0, 128), (0, 0, 0, 0)])
        with self.assertRaises(ValueError):
            quantize_to_palette(im, [])


if __name__ == "__main__":
    unittest.main()
