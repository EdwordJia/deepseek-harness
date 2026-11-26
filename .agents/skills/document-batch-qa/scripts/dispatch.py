#!/usr/bin/env python3
"""三出口分流：裁判判定 → 正式交付 / 隔离出稿 / 拦截 三个目录。

对应 process-flow.md 的 🟢🟡🔴：
  green  → delivered/（可直接盖章立案）
  yellow → review/（出稿，盖章前人工确认）
  red    → blocked/（拦截，人工处理）

纯本地、纯规则，不调大模型。用法：
  python dispatch.py <case_data.json> --out <输出根> [--case-dir <案件目录>] [--no-agreement]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from acceptance_gate import duplicate_order_ids, evaluate  # noqa: E402

EXIT_DIRS = {"green": "delivered", "yellow": "review", "red": "blocked"}
EXIT_ICONS = {"green": "🟢", "yellow": "🟡", "red": "🔴"}


def route(verdict: dict) -> str:
    return EXIT_DIRS[verdict["exit"]]


def _write(case: str, case_data_path: Path, out_root: Path, verdict: dict,
           extra_reason: str | None = None) -> dict:
    target = Path(out_root) / route(verdict)
    target.mkdir(parents=True, exist_ok=True)
    out_file = target / f"{case}.verdict.json"
    payload = {"case": case, "case_data": str(case_data_path), "exit": verdict["exit"],
               "blockers": verdict["blockers"], "reviews": verdict["reviews"],
               "masked": verdict.get("masked", {}), "gates": verdict["gates"]}
    if extra_reason:
        payload["forced_reason"] = extra_reason
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"case": case, "exit": verdict["exit"], "dir": str(target), "verdict_file": str(out_file)}


def dispatch(case_data_path: Path, out_root: Path, case_dir: Path | None = None,
             no_agreement: bool = False, today: date | None = None) -> dict:
    """跑裁判并写入对应出口目录，返回分流结果。"""
    data = json.loads(Path(case_data_path).read_text(encoding="utf-8"))
    verdict = evaluate(data, case_dir, no_agreement, today)
    case = data.get("case") or Path(case_data_path).stem
    return _write(case, Path(case_data_path), out_root, verdict)


def dispatch_batch(case_paths: list[Path], out_root: Path, no_agreement: bool = False,
                   today: date | None = None) -> list[dict]:
    """批量分流：先查跨案订单号重复（重复=🔴拦截），再逐案分流。"""
    datas = [json.loads(Path(p).read_text(encoding="utf-8")) for p in case_paths]
    duplicates = duplicate_order_ids(datas)
    dup_indices = {i for idxs in duplicates.values() for i in idxs}
    results: list[dict] = []
    for index, (path, data) in enumerate(zip(case_paths, datas)):
        case = data.get("case") or Path(path).stem
        if index in dup_indices:
            verdict = evaluate(data, None, no_agreement, today)
            verdict["exit"] = "red"
            verdict["blockers"] += 1
            oid = str((data.get("fields", {}).get("order_id") or {}).get("value") or "")
            results.append(_write(case, Path(path), out_root, verdict, f"跨案订单号重复: {oid}"))
        else:
            results.append(dispatch(Path(path), out_root, None, no_agreement, today))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="三出口分流（🟢🟡🔴）")
    parser.add_argument("case_data", help="case_data JSON 路径")
    parser.add_argument("--out", required=True, help="输出根目录（生成 delivered/review/blocked）")
    parser.add_argument("--case-dir", help="案件材料目录（缺料检查用）")
    parser.add_argument("--no-agreement", action="store_true", help="补充字段指定无协议版本")
    args = parser.parse_args(argv)
    result = dispatch(Path(args.case_data), Path(args.out),
                      Path(args.case_dir) if args.case_dir else None, args.no_agreement)
    icon = EXIT_ICONS[result["exit"]]
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"{icon} {result['case']} → {result['dir']}", file=sys.stderr)
    return 2 if result["exit"] == "red" else 0


if __name__ == "__main__":
    raise SystemExit(main())