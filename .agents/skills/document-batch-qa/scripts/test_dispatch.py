"""三出口分流单元测试。"""

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import dispatch as d  # noqa: E402

VALID_ID = "11010519491231002X"


def field(value, conflict=None):
    return {"value": value, "sources": [{"file": "x", "quote": "q"}], "confidence": "high", "conflict": conflict}


def base():
    return {"case": "SA1张三", "fields": {
        "order_id": field("SA2401250061279900"), "name": field("张三"), "id_number": field(VALID_ID),
        "court": field("广州市天河区人民法院"), "total_rent": field("100"), "paid_rent": field("40"),
        "remaining_principal": field("60"), "penalty_amount": field("0"), "contract_date": field("2024-01-01"), "overdue_date": field("2024-02-01"),
        "overdue_days": field(None),
    }}


class DispatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.case_dir = self.root / "case"
        self.case_dir.mkdir()
        (self.case_dir / "租赁协议.png").write_bytes(b"x")
        (self.case_dir / "身份证.png").write_bytes(b"x")
        self.out = self.root / "out"

    def write_case(self, data):
        p = self.root / "case_data.json"
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return p

    def test_green_goes_delivered(self):
        result = d.dispatch(self.write_case(base()), self.out, self.case_dir, today=date(2026, 11, 25))
        self.assertEqual(result["exit"], "green")
        self.assertTrue((self.out / "delivered" / "SA1张三.verdict.json").exists())

    def test_yellow_goes_review(self):
        data = base()
        data["fields"]["court"]["value"] = "各方均同意可提请原告所在地、被告所在地有管辖权的人民法院诉讼解决"
        result = d.dispatch(self.write_case(data), self.out, self.case_dir, today=date(2026, 11, 25))
        self.assertEqual(result["exit"], "yellow")
        self.assertTrue((self.out / "review" / "SA1张三.verdict.json").exists())

    def test_red_goes_blocked(self):
        data = base()
        data["fields"]["name"]["value"] = None
        result = d.dispatch(self.write_case(data), self.out, self.case_dir, today=date(2026, 11, 25))
        self.assertEqual(result["exit"], "red")
        self.assertTrue((self.out / "blocked" / "SA1张三.verdict.json").exists())


class BatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.out = self.root / "out"

    def write(self, name, data):
        p = self.root / f"{name}.json"
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return p

    def test_duplicate_order_ids_force_blocked(self):
        a = base()
        a["case"] = "案A"
        b = base()
        b["case"] = "案B"  # 同订单号
        paths = [self.write("a", a), self.write("b", b)]
        results = d.dispatch_batch(paths, self.out, today=date(2026, 11, 25))
        self.assertTrue(all(r["exit"] == "red" for r in results))
        self.assertTrue((self.out / "blocked" / "案A.verdict.json").exists())
        payload = json.loads((self.out / "blocked" / "案A.verdict.json").read_text(encoding="utf-8"))
        self.assertIn("跨案订单号重复", payload.get("forced_reason", ""))

    def test_distinct_orders_not_forced(self):
        a = base()
        a["case"] = "案C"
        b = base()
        b["case"] = "案D"
        b["fields"]["order_id"] = field("ME1234567890123")
        paths = [self.write("c", a), self.write("d", b)]
        for p in paths:
            data = json.loads(p.read_text(encoding="utf-8"))
            self.assertNotEqual(d.route(d.evaluate(data, today=date(2026, 11, 25))), "blocked")
        results = d.dispatch_batch(paths, self.out, today=date(2026, 11, 25))
        self.assertEqual(len(results), 2)


if __name__ == "__main__":
    unittest.main()