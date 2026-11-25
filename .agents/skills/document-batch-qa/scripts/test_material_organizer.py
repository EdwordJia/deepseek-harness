"""资料归置器单元测试（纯本地）。"""

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import material_organizer as mo  # noqa: E402


def make_image(path, color, size=(60, 40)):
    """带图案的图；不同颜色产生不同结构（dHash 看结构，纯色图退化跳过）。"""
    img = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(img)
    bars = color[0] % 7 + 1  # 颜色决定竖条数量 → 结构不同
    for i in range(bars):
        x = 3 + i * 9
        draw.rectangle([x, 5, x + 6, size[1] - 5], fill=(255 - color[0], color[1], 0))
    draw.line([0, 0, size[0], size[1]], fill=(0, 255, 0), width=2)
    img.save(path)


class CaseKeyTest(unittest.TestCase):
    def test_order_id(self):
        self.assertEqual(mo.case_key_for("SH1234567890123合同.png"), "SH1234567890123")

    def test_chinese_name(self):
        self.assertEqual(mo.case_key_for("温财杰身份证.png"), "温财杰")

    def test_none_for_generic(self):
        self.assertIsNone(mo.case_key_for("备注列表.png"))


class GroupTest(unittest.TestCase):
    def test_groups_and_manual(self):
        files = [Path("SH1234567890123合同.png"), Path("SH1234567890123账单.png"), Path("备注.txt")]
        groups, manual = mo.group_cases(files)
        self.assertIn("SH1234567890123", groups)
        self.assertEqual(len(groups["SH1234567890123"]), 2)
        self.assertEqual([p.name for p in manual], ["备注.txt"])


class DedupTest(unittest.TestCase):
    def test_identical_images_dedup_to_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b = root / "a.png", root / "b.png"
            make_image(a, (10, 20, 30))
            make_image(b, (10, 20, 30))
            kept, dropped = mo.dedup([a, b])
            self.assertEqual(len(kept), 1)
            self.assertEqual(len(dropped), 1)

    def test_different_images_both_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b = root / "a.png", root / "b.png"
            make_image(a, (0, 0, 0))
            make_image(b, (255, 255, 255))
            kept, dropped = mo.dedup([a, b])
            self.assertEqual(len(kept), 2)
            self.assertEqual(dropped, [])


class LintTest(unittest.TestCase):
    def test_ok_when_contract_and_idcard(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            make_image(d / "租赁协议.png", (1, 2, 3))
            make_image(d / "身份证.png", (3, 2, 1))
            self.assertTrue(mo.lint_case(d)["ok"])

    def test_missing_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            make_image(d / "身份证.png", (3, 2, 1))
            lint = mo.lint_case(d)
            self.assertFalse(lint["ok"])
            self.assertIn("合同", lint["missing"])


class OrganizeTest(unittest.TestCase):
    def test_organize_from_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "in"
            src.mkdir()
            make_image(src / "SH1234567890123合同.png", (10, 10, 10))
            make_image(src / "SH1234567890123合同-dup.png", (10, 10, 10))  # 近重复
            make_image(src / "SH1234567890123身份证.png", (20, 20, 20))
            make_image(src / "ME1234567890123合同.png", (30, 30, 30))
            make_image(src / "ME1234567890123身份证.png", (40, 40, 40))
            (src / "备注.txt").write_text("x")
            out = Path(tmp) / "out"
            report = mo.organize(src, out)
            cases = {c["case"] for c in report["cases"]}
            self.assertEqual(cases, {"SH1234567890123", "ME1234567890123"})
            self.assertIn("备注.txt", report["manual"])
            # 重复图被去重
            sh_dir = out / "SH1234567890123"
            self.assertTrue((sh_dir / "meta.json").exists())
            meta = json.loads((sh_dir / "meta.json").read_text(encoding="utf-8"))
            self.assertTrue(meta["dedup"])
            self.assertTrue(meta["lint"]["ok"])

    def test_unpack_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img1 = root / "a.png"
            make_image(img1, (5, 5, 5))
            archive = root / "materials.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.write(img1, "案件/a.png")
            dest = root / "unpacked"
            files = mo.unpack_archive(archive, dest)
            self.assertEqual([p.name for p in files], ["a.png"])
            self.assertTrue((dest / "案件" / "a.png").exists())  # 保留相对目录


if __name__ == "__main__":
    unittest.main()