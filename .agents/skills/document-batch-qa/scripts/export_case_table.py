#!/usr/bin/env python3
"""把抽取+判定结果导出成 CSV/XLSX 表格，供 dsh 内置文档预览直接查看/编辑。

行=案件，列=判定+各字段+待复核+标注。用户在 dsh 侧栏表格里改值/写"标注"，
再用 apply_table_edits.py 读回并重判。

用法：
  python export_case_table.py <extract目录> -o 权聚-03批-字段表.xlsx
"""
from __future__ import annotations
import argparse
import csv
import json
from pathlib import Path

COLUMNS = [
    ("案件", "case"), ("判定", "exit"), ("姓名", "name"), ("身份证", "id_number"),
    ("手机", "phone"), ("总租金", "total_rent"), ("已付", "paid_rent"),
    ("剩余本金", "remaining_principal"), ("买断价", "buyout_price"),
    ("违约金", "penalty_amount"), ("管辖", "court"), ("逾期日期", "overdue_date"),
]


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def row_of(data: dict) -> dict:
    fields = data.get("fields", {})
    verdict = data.get("verdict", {})
    row = {"案件": data.get("case", ""), "判定": verdict.get("exit", "")}
    for label, key in COLUMNS[2:]:
        v = fields.get(key, {})
        row[label] = v.get("value") if isinstance(v, dict) else v
    row["待复核"] = " | ".join(
        f"{g.get('gate')} {g.get('reason')}" for g in verdict.get("gates", []) if g.get("status") != "pass")
    row["标注"] = ""
    return row


HEADERS = [c[0] for c in COLUMNS] + ["待复核", "标注"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("extract_dir")
    ap.add_argument("-o", "--output", required=True, help="输出 .xlsx 或 .csv")
    args = ap.parse_args()
    rows = [row_of(load(f)) for f in sorted(Path(args.extract_dir).glob("*.json"))]
    out = Path(args.output)
    if out.suffix.lower() == ".csv":
        with out.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=HEADERS)
            writer.writeheader()
            writer.writerows(rows)
    else:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        wb = Workbook(); ws = wb.active; ws.title = "文书字段"
        ws.append(HEADERS)
        for cell in ws[1]:
            cell.font = Font(bold=True); cell.fill = PatternFill("solid", fgColor="DDDDDD")
        for row in rows:
            ws.append([row[h] for h in HEADERS])
        widths = {"身份证": 20, "手机": 13, "管辖": 34, "待复核": 48, "标注": 22}
        for idx, head in enumerate(HEADERS, 1):
            ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = widths.get(head, 12)
        ws.freeze_panes = "A2"
        wb.save(out)
    print(json.dumps({"output": str(out), "rows": len(rows)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())