#!/usr/bin/env python3
"""汇总 QA 流水线结果，产出侧栏面板要的索引（案件表 + 三色 + blocker 递减）。

扫描 dispatch 目录下的 *.verdict.json（以及可选的 loop_result.json），输出：
{
  "generated_at": "...",
  "aggregate": {"total","green","yellow","red","blockers","reviews"},
  "cases": [{"case","exit","blockers","reviews","non_pass",...,"convergence":[{"round","blockers"}]}]
}

用法：
  python qa_index.py <dispatch目录> -o <index.json>
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def _load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _convergence(case: str, roots: list[Path]) -> list[dict]:
    """若存在该案的 loop_result.json，抽取每轮 blocker 数（收敛曲线）。"""
    for root in roots:
        candidate = root / case / "loop_result.json"
        data = _load(candidate)
        if isinstance(data, dict) and isinstance(data.get("history"), list):
            return [{"round": h.get("round"), "blockers": h.get("blockers"), "exit": h.get("exit")}
                    for h in data["history"]]
    return []


def build_index(dispatch_dir: Path, case_roots: list[Path] | None = None) -> dict:
    case_roots = case_roots or []
    cases: list[dict] = []
    for verdict_file in sorted(Path(dispatch_dir).glob("*/*.verdict.json")):
        data = _load(verdict_file)
        if not isinstance(data, dict):
            continue
        case = data.get("case") or verdict_file.stem.replace(".verdict", "")
        non_pass = [f"{g.get('gate')} {g.get('name')}: {g.get('reason')}"
                    for g in data.get("gates", []) if g.get("status") != "pass"]
        cases.append({
            "case": case,
            "exit": data.get("exit"),
            "blockers": data.get("blockers", 0),
            "reviews": data.get("reviews", 0),
            "masked": data.get("masked", {}),
            "forced_reason": data.get("forced_reason"),
            "non_pass": non_pass,
            "dispatch_dir": str(verdict_file.parent),
            "convergence": _convergence(case, case_roots),
        })
    aggregate = {
        "total": len(cases),
        "green": sum(c["exit"] == "green" for c in cases),
        "yellow": sum(c["exit"] == "yellow" for c in cases),
        "red": sum(c["exit"] == "red" for c in cases),
        "blockers": sum(c["blockers"] for c in cases),
        "reviews": sum(c["reviews"] for c in cases),
    }
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "aggregate": aggregate, "cases": cases}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="汇总 QA 结果 → 面板索引")
    parser.add_argument("dispatch_dir", help="dispatch 输出目录（含 delivered/review/blocked）")
    parser.add_argument("-o", "--output", help="输出 JSON（默认 <dispatch>/qa_index.json）")
    parser.add_argument("--case-root", action="append", default=[], help="案件目录根（可选，用于读 loop_result 收敛曲线）")
    args = parser.parse_args(argv)
    dispatch_dir = Path(args.dispatch_dir)
    if not dispatch_dir.is_dir():
        print(f"ERROR: 目录不存在: {dispatch_dir}", file=sys.stderr)
        return 1
    index = build_index(dispatch_dir, [Path(p) for p in args.case_root])
    output = Path(args.output) if args.output else dispatch_dir / "qa_index.json"
    output.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(output), "aggregate": index["aggregate"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())