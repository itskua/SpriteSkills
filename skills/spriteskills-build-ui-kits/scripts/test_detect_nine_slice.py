import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from detect_nine_slice import detect_nine_slice


class DetectNineSliceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_detects_uniform_panel_borders_and_renders_preview(self):
        # 48x32 panel with 8px ornamental corners and uniform 4px top/bottom/left/right rails
        im = Image.new("RGBA", (48, 32), (24, 28, 36, 255))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, 47, 31], outline=(10, 12, 16, 255), width=2)
        d.rectangle([2, 2, 45, 29], outline=(140, 110, 60, 255), width=2)
        # Corner rivets at 4 corners inside 8px box
        for cx, cy in ((4, 4), (43, 4), (4, 27), (43, 27)):
            d.rectangle([cx - 1, cy - 1, cx + 1, cy + 1], fill=(240, 190, 60, 255))
        p = self.root / "panel.png"
        im.save(p)

        prev = self.root / "preview.png"
        rep = detect_nine_slice(p, preview_out=prev, preview_scale=4)
        ns = rep["nine_slice"]
        self.assertGreaterEqual(ns["left"], 5)
        self.assertLessEqual(ns["left"], 10)
        self.assertGreaterEqual(ns["top"], 5)
        self.assertLessEqual(ns["top"], 10)
        self.assertEqual(ns["left"], ns["right"])
        self.assertEqual(ns["top"], ns["bottom"])
        self.assertTrue(prev.is_file())

    def test_protects_small_high_contrast_corner_rivets_on_wide_button(self):
        # 57x21 wide wooden button with 2x2 bright gold corner rivets at y=5..6 & y=14..15!
        im = Image.new("RGBA", (57, 21), (130, 82, 46, 255))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, 56, 20], outline=(24, 24, 28, 255), width=2)
        for rx, ry in ((5, 5), (50, 5), (5, 14), (50, 14)):
            d.rectangle([rx, ry, rx + 1, ry + 1], fill=(245, 205, 65, 255))
        p = self.root / "button.png"
        im.save(p)
        rep = detect_nine_slice(p)
        ns = rep["nine_slice"]
        # Must protect rivets (top >= 7, left >= 7), not slice through y=5.
        self.assertGreaterEqual(ns["top"], 7, f"Sliced through corner rivets: {ns}")
        self.assertGreaterEqual(ns["left"], 7, f"Sliced through corner rivets: {ns}")
        with self.assertRaises(ValueError):
            detect_nine_slice(p, tolerance=-1.0)


if __name__ == "__main__":
    unittest.main()
