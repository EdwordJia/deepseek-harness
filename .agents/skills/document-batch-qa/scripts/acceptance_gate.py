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


def mask_sensitive(value) -> str:
    """身份证/手机号脱敏（报告层用）。先长后短，避免身份证被当手机号截断。"""
    text = str(value or "")
    text = re.sub(r"(\d{4})\d{6,}(\d{4})", r"\1******\2", text)  # 18 位身份证
    text = re.sub(r"(1\d{2})\d{4}(\d{4})", r"\1****\2", text)    # 11 位手机
    return text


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
    # 推导字段（规则算出）不需要原文出自，跳过
    lack = [name for name in REQUIRED
            if field(case_data, name).get("value") not in (None, "")
            and not field(case_data, name).get("derived")
            and not has_source(case_data, name)]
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
    if abs(diff) <= 1.0:  # 容忍分位四舍五入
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
    name_field = field(case_data, "name")
    id_number = field(case_data, "id_number").get("value")
    name = name_field.get("value")
    if not name:
        return ("fail", "姓名为空")
    if id_number and not id_checksum_ok(str(id_number)):
        return ("fail", "身份证校验位不通过（可能对不上人）")
    conflict = name_field.get("conflict")
    if not conflict:
        return ("pass", "身份一致")
    # 客户规则(06-17)：姓名不一致要「提醒、文书也要生成」→ 提醒但不阻断，值以身份证为准
    ids = set(re.findall(r"\d{17}[\dXx]", str(conflict)))
    if id_number and any(token.upper() != str(id_number).upper() for token in ids):
        return ("warn", f"提醒：出现不同身份证号，需人工确认：{str(conflict)[:70]}")
    return ("warn", f"提醒：姓名跨源不一致（以身份证为准，文书照常生成）：{str(conflict)[:60]}")


def gate_court(case_data: dict) -> tuple[str, str]:
    ct = field(case_data, "court")
    court = ct.get("value")
    if not court:
        return ("fail", "管辖为空")
    if ct.get("confirmed"):
        return ("pass", "管辖已人工确认")
    if ct.get("derived"):
        # 客户规则：受理法院固定为被告户籍所在地，属确定性规则，不阻断
        return ("pass", "管辖按规则=被告户籍所在地")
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
    # 违约金金额由 G11 按客户公式与 30% 阈值单独处理，这里不算未决
    hard = [k for k in unresolved if k != "penalty_amount"]
    if hard:
        return ("fail", f"有冲突但未取值: {', '.join(hard)}")
    conflicted = [k for k, v in fields.items() if isinstance(v, dict) and v.get("conflict")]
    # 冲突已在抽取时按优先级裁决并记录（value 非空即已裁决）；记录不算阻断。
    if conflicted:
        return ("pass", f"冲突已按规则裁决并记录: {', '.join(conflicted)}")
    return ("pass", "无未决冲突")


def gate_overdue_days(case_data: dict, today: date) -> tuple[str, str]:
    """逾期天数按文书生成日重算（b947/7fc7）。"""
    overdue = _date(field(case_data, "overdue_date").get("value"))
    if overdue is None:
        return ("warn", "缺逾期日期，无法重算逾期天数")
    days = (today - overdue).days
    if days < 0:
        return ("fail", f"逾期日期晚于今天（{overdue}）")
    recorded = _num(field(case_data, "overdue_days").get("value"))
    if recorded is not None and abs(int(recorded) - days) > 1:  # 跨天漂移容差1天
        return ("warn", f"逾期天数记录 {int(recorded)} ≠ 按生成日重算 {days}")
    return ("pass", f"逾期天数重算={days} 天")


def gate_penalty(case_data: dict, cap_ratio: float | None = None) -> tuple[str, str]:
    """违约金：金额由规则推导；30% 阈值仅在按平台显式启用时校验（客户 06-15 针对特定甲方）。"""
    penalty_field = field(case_data, "penalty_amount")
    penalty = _num(penalty_field.get("value"))
    remaining = _num(field(case_data, "remaining_principal").get("value"))
    if penalty_field.get("confirmed"):
        return ("pass", "违约金已人工确认")
    if penalty is None:
        return ("warn", "违约金未定，需按公式=总租金/官方指导价×12%/365×逾期天数 或费率×逾期天数 计算")
    if cap_ratio and remaining and penalty > cap_ratio * remaining:
        return ("fail", f"违约金 {penalty:.2f} 超未付总租金{cap_ratio:.0%}（{cap_ratio * remaining:.2f}），按客户规则不生成、提示")
    return ("pass", "违约金已按规则计算")


def duplicate_order_ids(case_datas: list[dict]) -> dict[str, list[int]]:
    """跨案主键检查：同一订单号出现在多案（b947 重复=blocker）。"""
    seen: dict[str, list[int]] = {}
    for index, data in enumerate(case_datas):
        oid = str(field(data, "order_id").get("value") or "").strip().upper()
        if oid:
            seen.setdefault(oid, []).append(index)
    return {oid: idxs for oid, idxs in seen.items() if len(idxs) > 1}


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
    ("G10", "逾期天数重算", lambda d, c, n, t: gate_overdue_days(d, t)),
]


def derive_fields(case_data: dict, today: date) -> list[str]:
    """无人工表时的关键改法：可由规则推导的字段缺失时自动补，不依赖人工给答案。

    剩余本金 = 总租金 − 已付；逾期天数 = 生成日 − 逾期日期。
    推导值标 derived 与 medium 置信，供人工抽查。
    """
    fields = case_data.get("fields", case_data)
    derived: list[str] = []

    def val(key):
        v = fields.get(key)
        return v.get("value") if isinstance(v, dict) else v

    total, paid = _num(val("total_rent")), _num(val("paid_rent"))
    rp = fields.get("remaining_principal")
    if not isinstance(rp, dict):
        rp = {"value": None, "sources": [], "confidence": None}
        fields["remaining_principal"] = rp
    buyout = _num(val("buyout_price")) or 0.0
    discount = _num(val("discount")) or 0.0   # 平台优惠减免
    deposit = _num(val("deposit")) or 0.0     # 客户已付押金
    if rp.get("value") in (None, "") and total is not None:
        # 客户公式(06-05)：剩余本金 = 产品总租金 + 买断价 − 平台优惠减免 − 客户已付押金
        rp["value"] = round(total + buyout - discount - deposit, 2)
        rp["confidence"] = "medium"
        rp["derived"] = "rule: total_rent + buyout - discount - deposit"
        derived.append("remaining_principal")

    # 管辖按客户规则"固定被告户籍所在地"，可推导，不硬红
    ra = val("registered_address")
    ct = fields.get("court")
    if not isinstance(ct, dict):
        ct = {"value": None, "sources": [], "confidence": None}
        fields["court"] = ct
    if ct.get("value") in (None, "") and ra:
        ct["value"] = f"{ra}人民法院"
        ct["confidence"] = "medium"
        ct["derived"] = "rule: 被告户籍所在地"
        derived.append("court")

    ov = _date(val("overdue_date"))
    od = fields.get("overdue_days")
    if not isinstance(od, dict):
        od = {"value": None, "sources": [], "confidence": None}
        fields["overdue_days"] = od
    if od.get("value") in (None, "") and ov is not None:
        od["value"] = (today - ov).days
        od["confidence"] = "medium"
        od["derived"] = "rule: today - overdue_date"
        derived.append("overdue_days")

    # 违约金为"N元/天"费率时，按 费率 × 逾期天数 算金额（客户公式口径之一）
    pv = fields.get("penalty_amount")
    if isinstance(pv, dict):
        raw = pv.get("value")
        match = re.match(r"\s*(\d+(?:\.\d+)?)\s*元?\s*/\s*天", str(raw or ""))
        if match and od.get("value"):
            rate = float(match.group(1))
            pv["value"] = round(rate * float(od["value"]), 2)
            pv["confidence"] = "medium"
            pv["derived"] = f"rule: {rate}元/天 × 逾期天数"
            derived.append("penalty_amount")
    return derived


def evaluate(case_data: dict, case_dir: Path | None = None, no_agreement: bool = False,
             today: date | None = None, penalty_cap: float | None = None) -> dict:
    """执行全部硬门，返回三色判定。penalty_cap：违约金/未付租金阈值（按平台显式启用，默认不套）。"""
    today = today or datetime.now().date()
    derived = derive_fields(case_data, today)
    results = []
    for gate_id, name, fn in GATES:
        status, reason = fn(case_data, case_dir, no_agreement, today)
        results.append({"gate": gate_id, "name": name, "status": status, "reason": reason})
    status, reason = gate_penalty(case_data, penalty_cap)
    results.append({"gate": "G11", "name": "违约金", "status": status, "reason": reason})
    fails = [r for r in results if r["status"] == "fail"]
    warns = [r for r in results if r["status"] == "warn"]
    exit_code = "red" if fails else ("yellow" if warns else "green")
    masked = {"phone": mask_sensitive(field(case_data, "phone").get("value")),
              "id_number": mask_sensitive(field(case_data, "id_number").get("value"))}
    return {"exit": exit_code, "blockers": len(fails), "reviews": len(warns),
            "gates": results, "masked": masked, "derived": derived}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="验收裁判（确定性）")
    parser.add_argument("case_data", help="case_data JSON 路径")
    parser.add_argument("--case-dir", help="案件材料目录（缺料检查用）")
    parser.add_argument("--no-agreement", action="store_true", help="补充字段指定无协议版本")
    parser.add_argument("--penalty-cap", type=float, default=None,
                        help="违约金/未付租金阈值（如 0.3）；默认不套，按平台启用")
    args = parser.parse_args(argv)
    data = json.loads(Path(args.case_data).read_text(encoding="utf-8"))
    result = evaluate(data, Path(args.case_dir) if args.case_dir else None, args.no_agreement,
                      penalty_cap=args.penalty_cap)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    icon = {"green": "🟢", "yellow": "🟡", "red": "🔴"}[result["exit"]]
    print(f"{icon} {result['exit']}（blockers={result['blockers']}, reviews={result['reviews']}）", file=sys.stderr)
    return 2 if result["exit"] == "red" else 0


if __name__ == "__main__":
    raise SystemExit(main())