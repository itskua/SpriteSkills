import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from compare_alpha import apply_cutoff, compare


class AlphaPolishTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source.png"
        image = Image.new("RGBA", (4, 1))
        image.putdata([(10, 20, 30, alpha) for alpha in (0, 40, 96, 255)])
        image.save(self.source)

    def test_cutoff_boundary_and_rgb_preservation(self):
        def flat(im):
            return list(im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata())

        with Image.open(self.source) as source:
            high, _ = apply_cutoff(source, 96)
            low, _ = apply_cutoff(source, 40)
            self.assertEqual(flat(high.getchannel("A")), [0, 0, 255, 255])
            self.assertEqual(flat(low.getchannel("A")), [0, 255, 255, 255])
            self.assertEqual(flat(low.convert("RGB")), flat(source.convert("RGB")))

    def test_defringe_and_orphan_removal(self):
        img = Image.new("RGBA", (5, 5), (0, 0, 0, 0))
        # 2x2 red interior + white-fringed semi-transparent neighbor + 1px orphan
        img.putpixel((2, 2), (200, 20, 20, 255))
        img.putpixel((3, 2), (200, 20, 20, 255))
        img.putpixel((1, 2), (255, 255, 255, 100))  # fringe pixel next to red
        img.putpixel((4, 4), (50, 50, 50, 255))     # isolated 1px orphan
        polished, removed = apply_cutoff(img, 80, defringe=True, remove_orphans=True)
        self.assertEqual(removed, 1)
        self.assertEqual(polished.getpixel((4, 4))[3], 0)
        self.assertEqual(polished.getpixel((1, 2)), (200, 20, 20, 255))

    def test_standalone_compare_without_metadata(self):
        out = self.root / "output"
        report = compare(self.source, out, cutoffs=[40, 96], current_path=self.source)
        self.assertEqual(report["soft_alpha_pixels"], 2)
        self.assertTrue((out / "comparison.png").is_file())
        self.assertTrue((out / "comparison.json").is_file())
        with Image.open(out / "cutoff-40.png") as image:
            self.assertEqual(image.size, (4, 1))
        data = json.loads((out / "comparison.json").read_text())
        self.assertEqual(data["candidates"][0]["opaque_pixels"], 3)

    def test_spritesheet_layout_validation(self):
        compare(self.source, self.root / "frames", cutoffs=[40], frame_count=2, frame_width=2, frame_height=1)
        with self.assertRaisesRegex(ValueError, "dimensions"):
            compare(self.source, self.root / "bad", frame_count=2, frame_width=3, frame_height=1)

    def test_rejects_non_empty_output_dir_and_bad_cutoff(self):
        with self.assertRaises(ValueError):
            compare(self.source, self.root / "bad_cutoff", cutoffs=[256])
        compare(self.source, self.root / "used", cutoffs=[96])
        with self.assertRaisesRegex(ValueError, "empty output"):
            compare(self.source, self.root / "used", cutoffs=[96])


if __name__ == "__main__":
    unittest.main()
