#!/usr/bin/env python3
"""读回 dsh 表格里人工改过的值/标注，写回 case_data 并重判。

用户在 dsh 内置表格（CSV/XLSX）里改了某案的值或在"标注"列写说明后运行：
  python apply_table_edits.py <表格.xlsx|.csv> <extract目录>
匹配键=案件；只覆盖改动过的字段（保留原 sources），标注写进 name.conflict 备注，然后重跑裁判。
"""
from __future__ import annotations
import argparse
import csv
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from acceptance_gate import evaluate  # noqa: E402

LABEL2FIELD = {
    "姓名": "name", "身份证": "id_number", "手机": "phone", "总租金": "total_rent",
    "已付": "paid_rent", "剩余本金": "remaining_principal", "买断价": "buyout_price",
    "违约金": "penalty_amount", "管辖": "court", "逾期日期": "overdue_date",
}


def read_table(path: Path) -> list[dict]:
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as fh:
            return list(csv.DictReader(fh))
    from openpyxl import load_workbook
    ws = load_workbook(path, data_only=True, read_only=True).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    headers = [str(h) for h in rows[0]]
    return [dict(zip(headers, r)) for r in rows[1:] if any(v not in (None, "") for v in r)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("table")
    ap.add_argument("extract_dir")
    ap.add_argument("--case-root", help="案件材料目录根（做缺料检查）；如 /tmp/b03org")
    args = ap.parse_args()
    table = {str(r.get("案件", "")).strip(): r for r in read_table(Path(args.table))}
    results = []
    for f in sorted(Path(args.extract_dir).glob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        case = data.get("case") or f.stem
        row = table.get(case)
        if row is None:
            continue
        fields = data.setdefault("fields", {})
        changed = []
        for label, key in LABEL2FIELD.items():
            new = row.get(label)
            if new in (None, ""):
                continue
            cur = fields.get(key, {}).get("value") if isinstance(fields.get(key), dict) else None
            if str(new).strip() != str(cur if cur is not None else "").strip():
                fields.setdefault(key, {})["value"] = new
                fields[key]["confidence"] = "high"
                fields[key]["edited_by"] = "human-table"
                changed.append(key)
        note = str(row.get("标注") or "").strip()
        if note:
            # 标注是人工备注，不塞进姓名冲突；若涉及违约金，标记为已确认
            data["annotation"] = note
            if "违约金" in note:
                fields.setdefault("penalty_amount", {})["confirmed"] = True
        case_dir = (Path(args.case_root) / case) if args.case_root else None
        verdict = evaluate(data, case_dir)
        data["verdict"] = verdict
        f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        results.append({"case": case, "changed": changed, "note": note, "exit": verdict["exit"]})
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())