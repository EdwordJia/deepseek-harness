#!/usr/bin/env python3
"""把生成的 case_data 同步成 dsh-board 可编辑多维表格（方案A）。

行=案件，列=字段值+出处+置信+冲突+标注。用户可在 /board 网格里改值/标错，
标注列写回后即"人工裁决例外"。

用法：
  python sync_to_table.py <case_data.json> [...] --base-url http://127.0.0.1:3081
"""
from __future__ import annotations
import argparse
import json
import sys
import urllib.request
from pathlib import Path

COLUMNS = [
    ("案件", "text"), ("判定", "select"), ("姓名", "text"), ("身份证", "text"),
    ("手机", "text"), ("总租金", "number"), ("已付", "number"), ("剩余本金", "number"),
    ("买断价", "number"), ("管辖", "longText"), ("违约条款", "longText"),
    ("置信", "text"), ("冲突", "longText"), ("标注", "longText"),
]


def req(base, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(base + path, data=data, method=method,
                               headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=30) as resp:
        return json.loads(resp.read().decode())


def field_val(fields, key):
    v = fields.get(key)
    return v.get("value") if isinstance(v, dict) else v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--base-url", default="http://127.0.0.1:3081")
    ap.add_argument("--table-name", default="文书字段表")
    args = ap.parse_args()
    base = args.base_url.rstrip("/")

    bases = req(base, "GET", "/board/api/bases")
    existing = [b for b in (bases if isinstance(bases, list) else bases.get("bases", []))
                if b.get("name") == args.table_name]
    if existing:
        base_id = existing[0]["id"]
        tables = req(base, "GET", f"/board/api/tables?baseId={base_id}")
        tlist = tables if isinstance(tables, list) else tables.get("tables", [])
        table_id = tlist[0]["id"] if tlist else None
    else:
        base_id = req(base, "POST", "/board/api/bases", {"name": args.table_name})["id"]
        table_id = None
    if not table_id:
        fields = [{"name": n, "type": t} for n, t in COLUMNS]
        table_id = req(base, "POST", "/board/api/tables",
                       {"baseId": base_id, "name": args.table_name, "fields": fields})["id"]

    count = 0
    for f in args.files:
        data = json.loads(Path(f).read_text(encoding="utf-8"))
        fields = data.get("fields", data)
        case = data.get("case") or Path(f).stem
        verdict = data.get("verdict", {})
        rec = {
            "案件": case,
            "判定": verdict.get("exit", ""),
            "姓名": field_val(fields, "name"),
            "身份证": field_val(fields, "id_number"),
            "手机": field_val(fields, "phone"),
            "总租金": field_val(fields, "total_rent"),
            "已付": field_val(fields, "paid_rent"),
            "剩余本金": field_val(fields, "remaining_principal"),
            "买断价": field_val(fields, "buyout_price"),
            "管辖": field_val(fields, "court"),
            "违约条款": field_val(fields, "penalty_clause"),
            "置信": ",".join(sorted({v.get("confidence") for v in fields.values()
                                    if isinstance(v, dict) and v.get("confidence")})),
            "冲突": "; ".join(v.get("conflict") for v in fields.values()
                             if isinstance(v, dict) and v.get("conflict")),
            "标注": "",
        }
        req(base, "POST", f"/board/api/tables/{table_id}/records", {"fields": rec})
        count += 1
    print(json.dumps({"base_id": base_id, "table_id": table_id, "rows": count,
                      "url": f"{base}/board"}, ensure_ascii=False))


if __name__ == "__main__":
    main()