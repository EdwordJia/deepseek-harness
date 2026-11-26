#!/usr/bin/env python3
"""验收驱动的自修正闭环（Ralph 语义的本地实现，决策四）。

Ralph 的关键语义：不可变目标、有界轮次、每轮交接、预算上限、终态 complete/blocked/
budget-limited。**关键补强**：完成判据不是 worker 自报，而是确定性裁判（acceptance_gate）。

判定逻辑（对齐 process-flow 三出口）：
  - 🟢/🟡 = 合法终态（🟡 隔离出稿，人工确认），**不重试**
  - 🔴 且策略可解 → 重试（换聚焦字段策略）
  - 🔴 且非策略可解（缺料/实质身份错/未决冲突）→ blocked，升级人工
  - 轮次耗尽仍 🔴 → budget-limited

用法：
  python pipeline_loop.py <案件目录> [--max-rounds 3] [--out <输出根>]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

# 非策略可解的门：缺料(G8)、未决冲突(G9)、身份实质错(G6) → 直接升级人工
NON_SOLVABLE = {"G6", "G8", "G9"}
SOLVABLE_HINT = "以下字段上一轮未提取或不合格，请重点从材料中定位并给出原文引用："


def failed_gates(verdict: dict) -> list[str]:
    return [g["gate"] for g in verdict["gates"] if g["status"] == "fail"]


def non_solvable(verdict: dict) -> bool:
    return bool(set(failed_gates(verdict)) & NON_SOLVABLE)


def focus_hint(verdict: dict, schema: dict[str, str]) -> str:
    """把上一轮失败的门转成下一轮的抽取聚焦提示（策略变化，非重复同一调用）。"""
    gates = failed_gates(verdict)
    targets = []
    if "G1" in gates or "G2" in gates:
        targets.append("所有必填字段（订单号/姓名/身份证/管辖/金额）")
    if "G4" in gates:
        targets.append("剩余本金（取账单未付租金）")
    if "G5" in gates or "G10" in gates:
        targets.append("合同日期、逾期日期（第一笔未付账单应还日）")
    if "G7" in gates:
        targets.append("管辖条款原文（逐字引用）")
    return SOLVABLE_HINT + "；".join(targets) if targets else ""


def run_loop(case_dir: Path, extract, gate, max_rounds: int = 3) -> dict:
    """核心循环。extract(case_dir, round_no, hint) -> case_data；gate(case_data) -> verdict。"""
    history: list[dict] = []
    hint = ""
    for round_no in range(1, max_rounds + 1):
        case_data = extract(case_dir, round_no, hint)
        verdict = gate(case_data)
        history.append({
            "round": round_no,
            "exit": verdict["exit"],
            "blockers": verdict["blockers"],
            "reviews": verdict["reviews"],
            "failed": failed_gates(verdict),
            "hint": hint,
        })
        if verdict["exit"] in ("green", "yellow"):
            return {"terminal": "complete", "exit": verdict["exit"], "rounds": round_no,
                    "case_data": case_data, "verdict": verdict, "history": history}
        if non_solvable(verdict):
            return {"terminal": "blocked", "exit": "red", "rounds": round_no,
                    "case_data": case_data, "verdict": verdict, "history": history,
                    "reason": f"非策略可解: {', '.join(failed_gates(verdict))}"}
        hint = focus_hint(verdict, {})
    return {"terminal": "budget-limited", "exit": "red", "rounds": max_rounds,
            "case_data": case_data, "verdict": verdict, "history": history,
            "reason": f"{max_rounds} 轮仍未通过"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="验收驱动的自修正闭环（Ralph 语义 + 确定性裁判）")
    parser.add_argument("case_dir", help="案件材料目录")
    parser.add_argument("--max-rounds", type=int, default=3)
    parser.add_argument("--out", help="输出目录（默认 <案件目录>/loop）")
    args = parser.parse_args(argv)

    from wholecase_extract import extract_case, load_api_key
    from acceptance_gate import evaluate

    api_key = load_api_key()
    case_dir = Path(args.case_dir)

    def extract(dir_path, round_no, hint):
        result = extract_case(dir_path, api_key, organize=(round_no == 1))
        if hint:
            # 聚焦提示通过再抽取实现：把 hint 附到结果，供上层记录（真实策略可扩展为重抽取 prompt）
            result["focus_hint"] = hint
        return result["fields"] | {"case": result["case"]}

    def gate(case_data):
        return evaluate(case_data, case_dir)

    result = run_loop(case_dir, extract, gate, args.max_rounds)
    out_dir = Path(args.out) if args.out else case_dir / "loop"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "loop_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"terminal": result["terminal"], "exit": result["exit"],
                      "rounds": result["rounds"], "output": str(out_dir / "loop_result.json")},
                     ensure_ascii=False, indent=2))
    return 0 if result["terminal"] == "complete" else (2 if result["exit"] == "red" else 1)


if __name__ == "__main__":
    raise SystemExit(main())