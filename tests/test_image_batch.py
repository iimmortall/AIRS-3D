import tempfile
import unittest
from pathlib import Path

from airs3d.image_batch import available_run_dir, build_run_dir


class BatchDirectoryTests(unittest.TestCase):
    def test_same_stem_images_get_separate_run_directories(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stamp = "20261205_120000"
            png = build_run_dir(root, "default", "", Path("room.png"), stamp)
            jpeg = build_run_dir(root, "default", "", Path("room.jpg"), stamp)
            self.assertEqual(png, jpeg)

            first = available_run_dir(png, set())
            second = available_run_dir(jpeg, {first})
            self.assertNotEqual(first, second)
            self.assertFalse(first.exists())
            self.assertFalse(second.exists())

            self.assertEqual(available_run_dir(first, {second}, reserve=True), first)
            self.assertEqual(available_run_dir(second, {first}, reserve=True), second)
            third = available_run_dir(first, set(), reserve=True)
            self.assertNotIn(third, {first, second})
            self.assertTrue(all(path.is_dir() for path in (first, second, third)))
