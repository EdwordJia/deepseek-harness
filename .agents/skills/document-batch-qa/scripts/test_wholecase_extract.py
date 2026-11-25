"""整案抽取模块的单元测试（不联网：mock chat_completion）。"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import wholecase_extract as wc  # noqa: E402


class ChunkAndRewrapTest(unittest.TestCase):
    def test_chunked_splits_at_16(self):
        files = [Path(f"f{i}.png") for i in range(35)]
        chunks = list(wc.chunked(files))
        self.assertEqual([len(c) for _, c in chunks], [16, 16, 3])
        self.assertEqual(chunks[0][0], 0)
        self.assertEqual(chunks[1][0], 16)

    def test_rewrap_groups_multipage_doc(self):
        files = [Path("合同__p01.png"), Path("合同__p02.png"), Path("身份证.png")]
        transcript = "<PAGE>A\n<PAGE>B\n<PAGE>C"
        wrapped = wc.rewrap_transcript(transcript, files)
        self.assertIn('<file name="合同">', wrapped)  # 去掉 __p01 后的 doc 名
        self.assertIn('<file name="身份证">', wrapped)
        self.assertEqual(wrapped.count("<file name="), 2)

    def test_rewrap_returns_raw_when_page_count_mismatch(self):
        files = [Path("a.png"), Path("b.png")]
        transcript = "<PAGE>only one page"
        self.assertEqual(wc.rewrap_transcript(transcript, files), transcript)


class CaseFilesOrderTest(unittest.TestCase):
    def test_contract_sorted_before_screenshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("操作日志.png", "租赁协议__p01.png", "账单.png", "身份证.png", "备注.txt"):
                (root / name).write_bytes(b"x")
            names = [p.name for p in wc.case_files(root)]
            self.assertNotIn("备注.txt", names)
            self.assertEqual(names[0], "租赁协议__p01.png")  # 合同/协议最前
            self.assertLess(names.index("账单.png"), names.index("身份证.png"))


class ParseFieldsTest(unittest.TestCase):
    def test_parses_markdown_wrapped_json(self):
        reply = '```json\n{"fields": {"name": {"value": "张三", "sources": [], "confidence": "high"}}}\n```'
        fields = wc.parse_fields(reply)
        self.assertEqual(fields["name"]["value"], "张三")

    def test_raises_without_json(self):
        with self.assertRaises(RuntimeError):
            wc.parse_fields("no json here")


class OrganizeCaseTest(unittest.TestCase):
    def test_drops_pdf_twin_when_png_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "订单信息.png").write_bytes(b"img")
            (root / "订单信息.pdf").write_bytes(b"pdf-twin")
            info = wc.organize_case(root)
            self.assertEqual(info["dropped_twins"], ["订单信息.pdf"])
            self.assertFalse((root / "订单信息.pdf").exists())
            self.assertTrue((root / "订单信息.png").exists())


class ExtractCaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.case_dir = Path(self.tmp.name) / "SH1234567890张三"
        self.case_dir.mkdir()
        (self.case_dir / "租赁协议__p01.png").write_bytes(b"img1")
        (self.case_dir / "身份证.png").write_bytes(b"img2")
        self._orig = wc.chat_completion

    def tearDown(self):
        wc.chat_completion = self._orig

    def _fake_chat(self, base_url, api_key, model, messages, **kwargs):
        if model == wc.OCR_MODEL:
            return "<PAGE>合同正文\n<PAGE>身份证正文"
        return json.dumps({"fields": {
            "name": {"value": "张三", "sources": [{"file": "身份证", "quote": "姓名 张三"}], "confidence": "high"},
            "court": {"value": None, "sources": [], "confidence": "low", "conflict": None},
        }}, ensure_ascii=False)

    def test_extract_case_end_to_end_with_mock(self):
        wc.chat_completion = self._fake_chat
        result = wc.extract_case(self.case_dir, api_key="dummy", organize=False)
        self.assertEqual(result["case"], "SH1234567890张三")
        self.assertEqual(result["fields"]["name"]["value"], "张三")
        self.assertIn("合同正文", result["transcript"])
        self.assertIn('<file name="租赁协议">', result["transcript"])
        self.assertEqual(result["extraction_model"], wc.EXTRACTION_MODEL)

    def test_cli_writes_output_json(self):
        wc.chat_completion = self._fake_chat
        out = Path(self.tmp.name) / "out.json"
        code = wc.main([str(self.case_dir), "-o", str(out), "--no-organize"])
        self.assertEqual(code, 0)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["fields"]["name"]["value"], "张三")
        self.assertNotIn("transcript", data)  # 默认不保留转写


if __name__ == "__main__":
    unittest.main()