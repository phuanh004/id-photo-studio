"""Offline tests: the privacy gate's detectors and the crop geometry. No photos, no network.

    python3 -m unittest discover -s tests
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import check_privacy as cp  # noqa: E402
from crops import plan_crop  # noqa: E402


def kinds(text: str) -> set[str]:
    with tempfile.TemporaryDirectory(dir=cp.REPO) as tmp:
        f = Path(tmp) / "sample.txt"
        f.write_text(text)
        return {k for _, _, k in cp.scan([f])}


class PrivacyGate(unittest.TestCase):
    def test_flags_identity_shapes(self):
        self.assertIn("digits", kinds("number " + "4" * 12))
        self.assertIn("email", kinds("mail " + "someone" + "@" + "gmail.com"))
        self.assertIn("phone", kinds("call (619) 555-" + "0123"))
        self.assertIn("home-path", kinds("/" + "Users/" + "alice/Downloads/x"))

    def test_allows_placeholders(self):
        self.assertEqual(set(), kinds("see you@example.com and /Users/you/Downloads and 2240x2240"))
        self.assertEqual(set(), kinds("value " + "9" * 12 + "  # privacy: allow"))

    def test_photo_by_magic_bytes_even_without_extension(self):
        with tempfile.TemporaryDirectory(dir=cp.REPO) as tmp:
            f = Path(tmp) / "notes.txt"
            f.write_bytes(b"\xff\xd8\xff\xe0" + b"\0" * 64)
            self.assertEqual({"photo"}, {k for _, _, k in cp.scan([f])})

    def test_photo_by_extension(self):
        with tempfile.TemporaryDirectory(dir=cp.REPO) as tmp:
            f = Path(tmp) / "face.CR2"
            f.write_bytes(b"raw")
            self.assertEqual({"photo"}, {k for _, _, k in cp.scan([f])})


class CropGeometry(unittest.TestCase):
    def test_head_share_and_ratio(self):
        x0, y0, x1, y1 = plan_crop(2240, 442, 1467, 1100, 35, 45, 0.72, 0.08)
        self.assertAlmostEqual((1467 - 442) / (y1 - y0), 0.72, delta=0.01)
        self.assertAlmostEqual((x1 - x0) / (y1 - y0), 35 / 45, delta=0.01)

    def test_height_shrinks_to_fit_frame(self):
        box = plan_crop(2240, 442, 1467, 1100, 40, 60, 0.50, 0.12)
        self.assertLessEqual(box[3], 2240)

    def test_refuses_side_overflow(self):
        with self.assertRaises(ValueError):
            plan_crop(2240, 442, 1467, 150, 40, 60, 0.50, 0.12)


if __name__ == "__main__":
    unittest.main()
