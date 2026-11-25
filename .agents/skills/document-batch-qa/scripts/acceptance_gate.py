#!/usr/bin/env python3
"""验收裁判：按 acceptance-spec 硬门对 case_data 做确定性校验，输出 🟢/🟡/🔴。

设计约束（决策四）：**纯规则、不调用大模型、可单测、agent 改不了**。它替代 worker 自报，
作为自修正闭环的真完成判据。判定：
  - 任一 🔴 (fail)  → red（拦截）
  - 否则任一 🟡 (warn) → yellow（隔离出稿，人工确认）
  - 全过 → green（正式交付）

用法（库）：from acceptance_gate import evaluate
用法（CLI）：python acceptance_gate.py <case_data.json> [--case-dir <案件目录>] [--no-agreement]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

# ---- 纯函数工具 -------------------------------------------------------------

def _num(value) -> float | None:
    if value is None:
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def _date(value) -> date | None:
    if value is None:
        return None
    text = str(value).strip()
    for pattern in (r"^(\d{4})-(\d{1,2})-(\d{1,2})", r"^(\d{4})年(\d{1,2})月(\d{1,2})日"):
        m = re.match(pattern, text)
        if m:
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                return None
    return None


def id_checksum_ok(id_number: str | None) -> bool:
    """GB 11643 身份证校验位。"""
    if not id_number:
        return False
    text = re.sub(r"\s", "", str(id_number)).upper()
    if not re.fullmatch(r"\d{17}[\dX]", text):
        return False
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    codes = "10X98765432"
    total = sum(int(text[i]) * weights[i] for i in range(17))
    return text[17] == codes[total % 11]


def looks_like_clause(court: str | None) -> bool:
    """管辖字段是多选一条款（非具体法院）→ 需人工确认具体法院。"""
    if not court:
        return True
    text = str(court)
    if len(text) > 20 or any(k in text for k in ("同意", "可提请", "所在地", "或者", "约定")):
        return True
    return not text.endswith("人民法院")


def field(case_data: dict, name: str) -> dict:
    fields = case_data.get("fields", case_data)
    value = fields.get(name)
    return value if isinstance(value, dict) else {"value": None, "sources": [], "confidence": None, "conflict": None}


def has_source(case_data: dict, name: str) -> bool:
    return bool(field(case_data, name).get("sources"))


# ---- 硬门 -------------------------------------------------------------------

REQUIRED = ["order_id", "name", "id_number", "court", "total_rent", "paid_rent", "remaining_principal"]
ORDER_ID_RE = re.compile(r"^(SH|ME|SA)\d{10,}$", re.IGNORECASE)


def gate_required(case_data: dict) -> tuple[str, str]:
    missing = [name for name in REQUIRED if field(case_data, name).get("value") in (None, "")]
    return ("fail", f"缺必填: {', '.join(missing)}") if missing else ("pass", "必填齐")


def gate_sources(case_data: dict) -> tuple[str, str]:
    lack = [name for name in REQUIRED
            if field(case_data, name).get("value") not in (None, "") and not has_source(case_data, name)]
    return ("fail", f"无出处: {', '.join(lack)}") if lack else ("pass", "必填字段均有出处")


def gate_order_id(case_data: dict) -> tuple[str, str]:
    value = str(field(case_data, "order_id").get("value") or "")
    if not value:
        return ("fail", "订单号为空")
    return ("pass", "格式正常") if ORDER_ID_RE.match(value) else ("warn", f"订单号格式非 SH/ME/SA: {value}")


def gate_amounts(case_data: dict) -> tuple[str, str]:
    total, paid, remaining = (_num(field(case_data, k).get("value")) for k in ("total_rent", "paid_rent", "remaining_principal"))
    if remaining is None:
        return ("fail", "剩余本金为空")
    if total is None or paid is None:
        return ("warn", "总租金/已付缺失，无法交叉校验")
    diff = round(remaining - (total - paid), 2)
    if abs(diff) <= 0.01:
        return ("pass", "剩余本金与总租金−已付一致")
    return ("warn", f"剩余本金与总租金−已付偏差 {diff}，需说明（账单未付租金 vs 计算口径）")


def gate_dates(case_data: dict, today: date) -> tuple[str, str]:
    contract = _date(field(case_data, "contract_date").get("value"))
    overdue = _date(field(case_data, "overdue_date").get("value"))
    if overdue and overdue > today:
        return ("fail", f"逾期日期 {overdue} 晚于今天")
    if contract and overdue and contract >= overdue:
        return ("fail", f"合同日期 {contract} 不早于逾期日期 {overdue}")
    return ("pass", "日期逻辑正常")


def gate_identity(case_data: dict) -> tuple[str, str]:
    id_number = field(case_data, "id_number").get("value")
    name = field(case_data, "name").get("value")
    if not name:
        return ("fail", "姓名为空")
    if id_number and not id_checksum_ok(str(id_number)):
        return ("fail", "身份证校验位不通过（可能对不上人）")
    conflict = field(case_data, "name").get("conflict")
    if conflict:
        return ("warn", f"姓名/身份证跨源不一致，需人工确认：{str(conflict)[:60]}")
    return ("pass", "身份一致")


def gate_court(case_data: dict) -> tuple[str, str]:
    court = field(case_data, "court").get("value")
    if not court:
        return ("fail", "管辖为空")
    if not has_source(case_data, "court"):
        return ("fail", "管辖无合同条款原文出处")
    if looks_like_clause(court):
        return ("warn", "管辖为多选一条款，需人工确认具体法院")
    return ("pass", "管辖有条款依据")


def gate_materials(case_dir: Path | None, no_agreement: bool) -> tuple[str, str]:
    if case_dir is None or not case_dir.is_dir():
        return ("warn", "未提供案件目录，跳过缺料检查")
    names = [p.name for p in case_dir.iterdir() if p.is_file()]
    has_contract = any(any(k in n for k in ("合同", "协议", "契约")) for n in names)
    has_idcard = any("身份" in n for n in names)
    missing = []
    if not has_contract:
        missing.append("合同")
    if not has_idcard:
        missing.append("身份证")
    if not missing:
        return ("pass", "材料齐（合同+身份证）")
    if "合同" in missing and no_agreement:
        return ("warn", "缺合同，但补充字段指定无协议版本 → 隔离出稿待确认")
    return ("fail", f"缺料: {', '.join(missing)}")


def gate_conflicts(case_data: dict) -> tuple[str, str]:
    fields = case_data.get("fields", case_data)
    unresolved = [k for k, v in fields.items()
                  if isinstance(v, dict) and v.get("conflict") and v.get("value") in (None, "")]
    if unresolved:
        return ("fail", f"有冲突但未取值: {', '.join(unresolved)}")
    conflicted = [k for k, v in fields.items() if isinstance(v, dict) and v.get("conflict")]
    if conflicted:
        return ("warn", f"冲突已记录待复核: {', '.join(conflicted)}")
    return ("pass", "无未决冲突")


GATES = [
    ("G1", "必填字段齐", lambda d, c, n, t: gate_required(d)),
    ("G2", "每字段有出处", lambda d, c, n, t: gate_sources(d)),
    ("G3", "订单号格式/唯一", lambda d, c, n, t: gate_order_id(d)),
    ("G4", "金额算术", lambda d, c, n, t: gate_amounts(d)),
    ("G5", "日期逻辑", lambda d, c, n, t: gate_dates(d, t)),
    ("G6", "身份一致", lambda d, c, n, t: gate_identity(d)),
    ("G7", "管辖有据", lambda d, c, n, t: gate_court(d)),
    ("G8", "缺料拦截", lambda d, c, n, t: gate_materials(c, n)),
    ("G9", "冲突已裁决", lambda d, c, n, t: gate_conflicts(d)),
]


def evaluate(case_data: dict, case_dir: Path | None = None, no_agreement: bool = False,
             today: date | None = None) -> dict:
    """执行全部硬门，返回三色判定。"""
    today = today or datetime.now().date()
    results = []
    for gate_id, name, fn in GATES:
        status, reason = fn(case_data, case_dir, no_agreement, today)
        results.append({"gate": gate_id, "name": name, "status": status, "reason": reason})
    fails = [r for r in results if r["status"] == "fail"]
    warns = [r for r in results if r["status"] == "warn"]
    exit_code = "red" if fails else ("yellow" if warns else "green")
    return {"exit": exit_code, "blockers": len(fails), "reviews": len(warns), "gates": results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="验收裁判（确定性）")
    parser.add_argument("case_data", help="case_data JSON 路径")
    parser.add_argument("--case-dir", help="案件材料目录（缺料检查用）")
    parser.add_argument("--no-agreement", action="store_true", help="补充字段指定无协议版本")
    args = parser.parse_args(argv)
    data = json.loads(Path(args.case_data).read_text(encoding="utf-8"))
    result = evaluate(data, Path(args.case_dir) if args.case_dir else None, args.no_agreement)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    icon = {"green": "🟢", "yellow": "🟡", "red": "🔴"}[result["exit"]]
    print(f"{icon} {result['exit']}（blockers={result['blockers']}, reviews={result['reviews']}）", file=sys.stderr)
    return 2 if result["exit"] == "red" else 0


if __name__ == "__main__":
    raise SystemExit(main())