#!/usr/bin/env python3
"""反向同步：把网格里用户改过/标错的值写回 case_data 并重跑裁判（方案A闭环）。

读 dsh-board 表格记录 → 重建 case_data.fields → 写 <out>/<case>.case_data.json
→ 跑 acceptance_gate。用户在"标注"列写的内容记为 conflict/待复核。

用法：
  python sync_from_table.py --base-url http://127.0.0.1:3081 --table-id <id> --out <dir>
"""
from __future__ import annotations
import argparse
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

COL2FIELD = {"姓名": "name", "身份证": "id_number", "手机": "phone", "总租金": "total_rent",
             "已付": "paid_rent", "剩余本金": "remaining_principal", "买断价": "buyout_price",
             "管辖": "court", "违约条款": "penalty_clause"}
SCRIPTS = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:3081")
    ap.add_argument("--table-id", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    url = f"{args.base_url.rstrip('/')}/board/api/tables/{args.table_id}/records?take=500"
    with urllib.request.urlopen(url, timeout=30) as r:
        data = json.loads(r.read().decode())
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    results = []
    for rec in data["records"]:
        f = rec["fields"]
        case = f.get("案件") or rec["id"]
        fields = {}
        for col, key in COL2FIELD.items():
            fields[key] = {"value": f.get(col), "sources": [], "confidence": "medium"}
        note = f.get("标注")
        if note:
            fields.setdefault("name", {})["conflict"] = f"人工标注: {note}"
        cd = {"case": case, "fields": fields}
        p = out / f"{case}.case_data.json"
        p.write_text(json.dumps(cd, ensure_ascii=False, indent=2), encoding="utf-8")
        g = subprocess.run([sys.executable, str(SCRIPTS / "acceptance_gate.py"), str(p)],
                           capture_output=True, text=True)
        verdict = json.loads(g.stdout[g.stdout.find("{"):g.stdout.rfind("}") + 1])
        results.append({"case": case, "exit": verdict["exit"], "note": note})
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()