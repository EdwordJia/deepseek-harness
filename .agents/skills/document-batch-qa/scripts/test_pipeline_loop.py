"""自修正闭环（Ralph 语义）单元测试：终止条件与裁判优先。"""

import sys
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import pipeline_loop as pl  # noqa: E402

ALL = ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9", "G10"]


def verdict(exit_code, fails=(), warns=()):
    gates = [{"gate": g, "name": g, "status": "fail" if g in fails else ("warn" if g in warns else "pass"),
              "reason": ""} for g in ALL]
    return {"exit": exit_code, "blockers": len(fails), "reviews": len(warns), "gates": gates, "masked": {}}


class LoopTest(unittest.TestCase):
    def run_seq(self, verdicts, max_rounds=3):
        calls = {"n": 0}

        def extract(case_dir, round_no, hint):
            return {"round": round_no, "hint": hint}

        def gate(_data):
            v = verdicts[min(calls["n"], len(verdicts) - 1)]
            calls["n"] += 1
            return v

        return pl.run_loop(Path("/tmp/case"), extract, gate, max_rounds), calls

    def test_green_completes_round1(self):
        result, calls = self.run_seq([verdict("green")])
        self.assertEqual(result["terminal"], "complete")
        self.assertEqual(result["exit"], "green")
        self.assertEqual(result["rounds"], 1)
        self.assertEqual(calls["n"], 1)

    def test_yellow_is_valid_terminal_no_retry(self):
        result, calls = self.run_seq([verdict("yellow", warns=("G7",))])
        self.assertEqual(result["terminal"], "complete")
        self.assertEqual(result["exit"], "yellow")
        self.assertEqual(calls["n"], 1)  # 不重试

    def test_red_then_green_retries(self):
        result, calls = self.run_seq([verdict("red", fails=("G1",)), verdict("green")])
        self.assertEqual(result["terminal"], "complete")
        self.assertEqual(result["rounds"], 2)
        self.assertEqual(calls["n"], 2)
        # 第二轮应带聚焦提示
        self.assertTrue(result["history"][1]["hint"])

    def test_red_non_solvable_blocks_immediately(self):
        result, calls = self.run_seq([verdict("red", fails=("G8",))])
        self.assertEqual(result["terminal"], "blocked")
        self.assertEqual(result["rounds"], 1)
        self.assertEqual(calls["n"], 1)
        self.assertIn("G8", result["reason"])

    def test_red_always_budget_limited(self):
        result, calls = self.run_seq([verdict("red", fails=("G1",))], max_rounds=3)
        self.assertEqual(result["terminal"], "budget-limited")
        self.assertEqual(result["rounds"], 3)
        self.assertEqual(calls["n"], 3)


if __name__ == "__main__":
    unittest.main()