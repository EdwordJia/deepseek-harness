"""面板索引汇总单元测试。"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import qa_index as qi  # noqa: E402


def write_verdict(root: Path, exit_dir: str, case: str, exit_code: str, blockers=0, reviews=0):
    d = root / exit_dir
    d.mkdir(parents=True, exist_ok=True)
    payload = {"case": case, "exit": exit_code, "blockers": blockers, "reviews": reviews,
               "masked": {"phone": "199****5644"}, "gates": [
                   {"gate": "G7", "name": "管辖有据", "status": "warn" if exit_code == "yellow" else "pass",
                    "reason": "多选项"}]}
    (d / f"{case}.verdict.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


class IndexTest(unittest.TestCase):
    def test_aggregate_and_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_verdict(root, "review", "案A", "yellow", reviews=1)
            write_verdict(root, "blocked", "案B", "red", blockers=2)
            write_verdict(root, "delivered", "案C", "green")
            index = qi.build_index(root)
            self.assertEqual(index["aggregate"], {"total": 3, "green": 1, "yellow": 1, "red": 1,
                                                  "blockers": 2, "reviews": 1})
            self.assertEqual(len(index["cases"]), 3)

    def test_non_pass_lists_warn(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_verdict(root, "review", "案A", "yellow", reviews=1)
            index = qi.build_index(root)
            self.assertTrue(index["cases"][0]["non_pass"])

    def test_convergence_from_loop_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case_root = root / "cases"
            (case_root / "案A").mkdir(parents=True)
            (case_root / "案A" / "loop_result.json").write_text(json.dumps({
                "history": [{"round": 1, "blockers": 3, "exit": "red"},
                            {"round": 2, "blockers": 0, "exit": "green"}]}), encoding="utf-8")
            dispatch = root / "dispatch"
            write_verdict(dispatch, "delivered", "案A", "green")
            index = qi.build_index(dispatch, [case_root])
            self.assertEqual([p["blockers"] for p in index["cases"][0]["convergence"]], [3, 0])


if __name__ == "__main__":
    unittest.main()