import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from generate_dual_grid_template import generate_dual_grid_template
from verify_tileset import verify_tileset


class VerifyTilesetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_generated_dual_grid_template_passes_verification_cleanly(self):
        tpl = self.root / "dual_grid_tpl.png"
        info = generate_dual_grid_template(tpl, tile_size=32, two_surfaces=False)
        self.assertEqual(info["atlas_size"], [128, 128])

        out = self.root / "tpl_check"
        report = verify_tileset(tpl, out, mode="dual-grid", preview_scale=4)
        self.assertTrue(report["passes_tileset_gate"], f"Unexpected warnings: {report['warnings']}")
        self.assertEqual(report["horizontal_edge_delta"], 0.0)
        self.assertEqual(report["vertical_edge_delta"], 0.0)
        self.assertEqual(report["empty_cells"], [])
        self.assertEqual(report["preview_scale"], 4)
        with Image.open(out / "wrap_3x3.png") as wrap:
            self.assertEqual(wrap.size, (32 * 3 * 4, 32 * 3 * 4))

    def test_detects_transparent_interior_gutter_blank_cell_and_border_gridline(self):
        # 1) Transparent top/bottom gutter on interior cell (2,1) MUST fail (previously false 0.0!)
        atlas = Image.new("RGBA", (64, 64), (72, 140, 64, 255))
        d = ImageDraw.Draw(atlas)
        # Clear top & bottom 2 rows of interior cell (col 2, row 1 -> x=32..47, y=16..31)
        d.rectangle([32, 16, 47, 17], fill=(0, 0, 0, 0))
        d.rectangle([32, 30, 47, 31], fill=(0, 0, 0, 0))
        p1 = self.root / "gutter.png"
        atlas.save(p1)
        r1 = verify_tileset(p1, self.root / "c1", mode="dual-grid")
        self.assertFalse(r1["passes_tileset_gate"])
        self.assertTrue(any("edge is only" in w or "coverage" in w for w in r1["warnings"]))

        # 2) Opaque left edge vs transparent right edge triggers alpha seam warning
        tile2 = Image.new("RGBA", (16, 16), (80, 150, 70, 255))
        for y in range(16):
            tile2.putpixel((15, y), (0, 0, 0, 0))
        p2 = self.root / "alpha_seam.png"
        tile2.save(p2)
        r2 = verify_tileset(p2, self.root / "c2", mode="seamless")
        self.assertFalse(r2["passes_tileset_gate"])
        self.assertGreater(r2["horizontal_edge_delta"], 200.0)

        # 3) 1px AND 2px dark border frames around tile trigger border_ring_delta warning
        tile3 = Image.new("RGBA", (16, 16), (110, 185, 85, 255))
        ImageDraw.Draw(tile3).rectangle([0, 0, 15, 15], outline=(10, 15, 10, 255))
        p3 = self.root / "gridline.png"
        tile3.save(p3)
        r3 = verify_tileset(p3, self.root / "c3", mode="seamless")
        self.assertFalse(r3["passes_tileset_gate"])
        self.assertTrue(any("border_ring_delta" in w for w in r3["warnings"]))

        tile4 = Image.new("RGBA", (16, 16), (110, 185, 85, 255))
        ImageDraw.Draw(tile4).rectangle([0, 0, 15, 15], outline=(10, 15, 10, 255), width=2)
        p4 = self.root / "gridline2.png"
        tile4.save(p4)
        r4 = verify_tileset(p4, self.root / "c4", mode="seamless")
        self.assertFalse(r4["passes_tileset_gate"])
        self.assertTrue(any("border_ring_delta" in w for w in r4["warnings"]))

        with self.assertRaises(ValueError):
            verify_tileset(p3, self.root / "c5", mode="seamless", preview_scale=0)

    def test_seamless_detects_strong_horizontal_seam(self):
        tile = Image.new("RGBA", (16, 16), (0, 0, 0, 255))
        for y in range(16):
            for x in range(16):
                val = int(255 * x / 15)
                tile.putpixel((x, y), (val, val, val, 255))
        path = self.root / "grad.png"
        tile.save(path)
        report = verify_tileset(path, self.root / "seam", mode="seamless", warn_threshold=18.0)
        self.assertGreater(report["horizontal_edge_delta"], 200.0)
        self.assertFalse(report["passes_tileset_gate"])

    def test_dual_grid_rejects_non_divisible_by_4(self):
        bad = self.root / "bad.png"
        Image.new("RGBA", (30, 30), (10, 10, 10, 255)).save(bad)
        with self.assertRaisesRegex(ValueError, "divisible by 4"):
            verify_tileset(bad, self.root / "out", mode="dual-grid")


if __name__ == "__main__":
    unittest.main()
