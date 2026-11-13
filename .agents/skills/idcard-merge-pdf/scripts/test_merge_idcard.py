"""Exercise ID card merging, EXIF orientation, and batch pairing with Pillow-generated images."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

SCRIPT = Path(__file__).with_name('merge_idcard.py')

sys.path.insert(0, str(SCRIPT.parent))
import merge_idcard  # noqa: E402


def solid_image(color, size):
    return Image.new('RGB', size, color)


def save_with_orientation(visual, path, orientation):
    """Save an image carrying an EXIF orientation tag (as phone cameras do).

    `visual` is what a viewer should see; the file stores it rotated so that
    opening without applying EXIF yields sideways pixels, mirroring real photos.
    """
    buffer = io.BytesIO()
    rotated = visual.transpose(Image.Transpose.ROTATE_90 if orientation == 6 else Image.Transpose.ROTATE_180)
    exif = Image.Exif()
    exif[274] = orientation  # 274 = Orientation
    rotated.save(buffer, 'JPEG', exif=exif.tobytes())
    path.write_bytes(buffer.getvalue())
    return path


class BuildMergedImageTest(unittest.TestCase):
    def test_plain_pair_layout_matches_legacy(self):
        front = solid_image((200, 0, 0), (40, 30))
        back = solid_image((0, 0, 200), (40, 20))
        merged, meta = merge_idcard.build_merged_image(front, back, 5)
        self.assertEqual((merged.width, merged.height), (40, 55))
        self.assertEqual(meta, {'width': 40, 'height': 55, 'front_size': (40, 30), 'back_size': (40, 20)})
        self.assertEqual(merged.getpixel((20, 10)), (200, 0, 0))
        self.assertEqual(merged.getpixel((20, 50)), (0, 0, 200))
        self.assertEqual(merged.getpixel((20, 32)), (255, 255, 255))  # gap 30..34

    def test_width_mismatch_scales_to_same_width(self):
        front = solid_image((0, 128, 0), (40, 30))
        back = solid_image((0, 0, 128), (20, 15))
        merged, meta = merge_idcard.build_merged_image(front, back, 0)
        self.assertEqual((merged.width, merged.height), (40, 60))
        self.assertEqual(meta['back_size'], (40, 30))


class ExifOrientationTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='idcard-exif-test-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_orientation6_photo_becomes_upright(self):
        # 视觉上 40x20 的横图以 orientation=6 存储 → 原样打开是 20x40 的横躺像素，
        # 经 _load_image 转正后必须回到视觉尺寸 40x20。
        stored = save_with_orientation(solid_image((255, 0, 0), (40, 20)), self.root / 'front.jpg', 6)
        self.assertEqual(Image.open(stored).size, (20, 40))
        self.assertEqual(merge_idcard._load_image(stored).size, (40, 20))

    def test_orientation3_photo_becomes_upright(self):
        stored = save_with_orientation(solid_image((0, 255, 0), (40, 20)), self.root / 'back.jpg', 3)
        self.assertEqual(merge_idcard._load_image(stored).size, (40, 20))

    def test_photo_without_exif_untouched(self):
        path = self.root / 'plain.jpg'
        solid_image((0, 0, 255), (40, 20)).save(path)
        self.assertEqual(merge_idcard._load_image(path).size, (40, 20))


class CliTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='idcard-merge-cli-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def run_script(self, *arguments):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *arguments], capture_output=True, text=True,
        )

    def make_pair(self, folder, key):
        solid_image((200, 0, 0), (40, 30)).save(folder / f'{key}正面.jpg')
        solid_image((0, 0, 200), (40, 20)).save(folder / f'{key}反面.jpg')

    def test_single_pair_cli_creates_pdf(self):
        front = self.root / 'front.jpg'
        back = self.root / 'back.jpg'
        solid_image((200, 0, 0), (40, 30)).save(front)
        solid_image((0, 0, 200), (40, 20)).save(back)
        output = self.root / 'out.pdf'
        result = self.run_script(str(front), str(back), '-o', str(output))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(output.read_bytes().startswith(b'%PDF'))

    def test_single_pair_cli_applies_exif_orientation(self):
        folder = self.root / '照片'
        folder.mkdir()
        front = save_with_orientation(solid_image((255, 0, 0), (40, 20)), folder / 'front.jpg', 6)
        back = self.root / 'back.jpg'
        solid_image((0, 0, 200), (40, 20)).save(back)
        result = self.run_script(str(front), str(back), '-o', str(self.root / 'out.pdf'))
        self.assertEqual(result.returncode, 0, result.stderr)
        # orientation=6 转正后正面为 40x20（存储时是 20x40），画布高度 = 20 + gap + 20
        self.assertIn('画布: 40 x 45 px', result.stdout)

    def test_batch_pairs_and_reports_unmatched(self):
        folder = self.root / '材料'
        folder.mkdir()
        self.make_pair(folder, '张三')
        self.make_pair(folder, 'SH12345')
        solid_image((10, 10, 10), (40, 20)).save(folder / '李四FRONT.jpg')
        solid_image((20, 20, 20), (40, 20)).save(folder / '李四BACK.jpg')
        solid_image((128, 128, 0), (40, 20)).save(folder / '王五正面.jpg')
        (folder / '备注.txt').write_text('非图片')
        result = self.run_script(str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        merged_dir = folder / '_merged_pdf'
        # sorted 按码点序：'S'(83) < '张'(24352) < '李'(26414)
        self.assertEqual(
            sorted(path.name for path in merged_dir.glob('*.pdf')),
            ['SH12345.pdf', '张三.pdf', '李四.pdf'],
        )
        summary = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(summary['count'], 3)
        unmatched_names = {Path(item['file']).name for item in summary['unmatched']}
        self.assertEqual(unmatched_names, {'王五正面.jpg'})

    def test_batch_plain_two_files_pair_in_name_order(self):
        folder = self.root / '材料'
        folder.mkdir()
        solid_image((200, 0, 0), (40, 30)).save(folder / 'b01.jpg')
        solid_image((0, 0, 200), (40, 20)).save(folder / 'b02.jpg')
        result = self.run_script(str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((folder / '_merged_pdf' / 'b01.pdf').exists())

    def test_batch_without_pairs_fails_cleanly(self):
        folder = self.root / '材料'
        folder.mkdir()
        solid_image((128, 128, 128), (40, 20)).save(folder / 'only.jpg')
        result = self.run_script(str(folder))
        self.assertEqual(result.returncode, 1)
        self.assertIn('ERROR: 目录中没有可配对', result.stderr)
        self.assertNotIn('Traceback', result.stderr)


if __name__ == '__main__':
    unittest.main()
