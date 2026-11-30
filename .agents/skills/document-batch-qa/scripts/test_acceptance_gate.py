"""验收裁判单元测试：每条硬门正反例，纯本地不联网。"""

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import acceptance_gate as g  # noqa: E402

VALID_ID = "11010519491231002X"  # GB11643 校验位正确的示例号


def src():
    return [{"file": "合同", "quote": "原文"}]


def field(value, conflict=None):
    return {"value": value, "sources": src(), "confidence": "high", "conflict": conflict}


def base_case():
    return {"fields": {
        "order_id": field("SA2401250061279900"),
        "name": field("张三"),
        "id_number": field(VALID_ID),
        "court": field("广州市天河区人民法院"),
        "total_rent": field("1950.00"),
        "paid_rent": field("1950"),
        "remaining_principal": field("0"),
        "penalty_amount": field("0"),
        "contract_date": field("2024-01-26"),
        "overdue_date": field("2024-02-26"),
    }}


class IdChecksumTest(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(g.id_checksum_ok(VALID_ID))

    def test_invalid_checksum(self):
        self.assertFalse(g.id_checksum_ok("110105194912310021"))

    def test_bad_format(self):
        self.assertFalse(g.id_checksum_ok("123"))


class VerdictTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.case_dir = Path(self.tmp.name)
        (self.case_dir / "租赁协议__p01.png").write_bytes(b"x")
        (self.case_dir / "身份证.png").write_bytes(b"x")

    def run_eval(self, data, **kwargs):
        return g.evaluate(data, case_dir=kwargs.pop("case_dir", self.case_dir),
                          today=date(2026, 11, 25), **kwargs)

    def test_green_when_all_pass(self):
        result = self.run_eval(base_case())
        self.assertEqual(result["exit"], "green", result)

    def test_red_missing_required(self):
        data = base_case()
        data["fields"]["name"]["value"] = None
        result = self.run_eval(data)
        self.assertEqual(result["exit"], "red")
        self.assertTrue(any(r["gate"] == "G1" and r["status"] == "fail" for r in result["gates"]))

    def test_red_no_source(self):
        data = base_case()
        data["fields"]["total_rent"]["sources"] = []
        result = self.run_eval(data)
        self.assertEqual(result["exit"], "red")

    def test_red_id_checksum(self):
        data = base_case()
        data["fields"]["id_number"]["value"] = "110105194912310021"
        result = self.run_eval(data)
        self.assertIn("G6", [r["gate"] for r in result["gates"] if r["status"] == "fail"])

    def test_yellow_name_conflict(self):
        data = base_case()
        data["fields"]["name"]["conflict"] = "合同署名与身份证不一致"
        result = self.run_eval(data)
        self.assertEqual(result["exit"], "yellow")
        self.assertIn("G6", [r["gate"] for r in result["gates"] if r["status"] == "warn"])

    def test_yellow_court_clause(self):
        data = base_case()
        data["fields"]["court"]["value"] = "各方均同意可提请原告所在地、被告所在地有管辖权的人民法院诉讼解决"
        result = self.run_eval(data)
        self.assertEqual(result["exit"], "yellow")

    def test_red_date_inverted(self):
        data = base_case()
        data["fields"]["contract_date"]["value"] = "2024-03-01"
        data["fields"]["overdue_date"]["value"] = "2024-02-01"
        result = self.run_eval(data)
        self.assertEqual(result["exit"], "red")

    def test_yellow_amount_deviation(self):
        data = base_case()
        data["fields"]["remaining_principal"]["value"] = "100"  # 1950-1950=0, 偏差100
        result = self.run_eval(data)
        self.assertEqual(result["exit"], "yellow")

    def test_red_missing_contract(self):
        solo = Path(self.tmp.name) / "only_idcard"
        solo.mkdir()
        (solo / "身份证.png").write_bytes(b"x")
        result = self.run_eval(base_case(), case_dir=solo)
        self.assertEqual(result["exit"], "red")
        self.assertIn("G8", [r["gate"] for r in result["gates"] if r["status"] == "fail"])

    def test_yellow_missing_contract_with_no_agreement(self):
        solo = Path(self.tmp.name) / "no_contract"
        solo.mkdir()
        (solo / "身份证.png").write_bytes(b"x")
        result = self.run_eval(base_case(), case_dir=solo, no_agreement=True)
        self.assertEqual(result["exit"], "yellow")

    def test_red_unresolved_conflict(self):
        # 用不可推导字段（姓名）测"冲突未取值=红"；剩余本金可被规则推导，不算未决
        data = base_case()
        data["fields"]["name"]["conflict"] = "两个来源不一致"
        data["fields"]["name"]["value"] = None
        result = self.run_eval(data)
        self.assertEqual(result["exit"], "red")
        self.assertIn("G9", [r["gate"] for r in result["gates"] if r["status"] == "fail"])

    def test_derived_remaining_not_blocker(self):
        # 无人工表：剩余本金缺失但总租金/已付在 → 规则推导，不报红
        data = base_case()
        data["fields"]["remaining_principal"]["value"] = None
        result = self.run_eval(data)
        self.assertIn("remaining_principal", result["derived"])
        self.assertNotIn("G1", [r["gate"] for r in result["gates"] if r["status"] == "fail"])


class MaskTest(unittest.TestCase):
    def test_mask_id_and_phone(self):
        self.assertEqual(g.mask_sensitive("440881200503294857"), "4408******4857")
        self.assertEqual(g.mask_sensitive("19925295644"), "199****5644")

    def test_verdict_contains_masked(self):
        data = base_case()
        data["fields"]["phone"] = field("19925295644")
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "租赁协议.png").write_bytes(b"x")
            (d / "身份证.png").write_bytes(b"x")
            result = g.evaluate(data, case_dir=d, today=date(2026, 11, 25))
            self.assertEqual(result["masked"]["phone"], "199****5644")
            self.assertIn("******", result["masked"]["id_number"])


class OverdueDaysTest(unittest.TestCase):
    def test_computed_pass(self):
        status, reason = g.gate_overdue_days(base_case(), date(2026, 11, 25))
        self.assertEqual(status, "pass", reason)

    def test_recorded_mismatch_warn(self):
        data = base_case()
        data["fields"]["overdue_days"] = field("5")
        status, _ = g.gate_overdue_days(data, date(2026, 11, 25))
        self.assertEqual(status, "warn")

    def test_future_overdue_fail(self):
        data = base_case()
        data["fields"]["overdue_date"] = field("2027-01-01")
        status, _ = g.gate_overdue_days(data, date(2026, 11, 25))
        self.assertEqual(status, "fail")


class DuplicateOrderTest(unittest.TestCase):
    def test_detects_duplicate_across_cases(self):
        a, b = base_case(), base_case()
        b["case"] = "另一案"
        dups = g.duplicate_order_ids([a, b])
        self.assertEqual(dups, {"SA2401250061279900": [0, 1]})

    def test_no_duplicate(self):
        a = base_case()
        b = base_case()
        b["fields"]["order_id"] = field("ME1234567890123")
        self.assertEqual(g.duplicate_order_ids([a, b]), {})


if __name__ == "__main__":
    unittest.main()