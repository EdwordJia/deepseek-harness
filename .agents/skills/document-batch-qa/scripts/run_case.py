#!/usr/bin/env python3
"""一条命令体验整条流水线：归置 → 整案抽取 → 裁判 → 三出口分流。

三种输入：
  <case_data.json>  只跑裁判+分流（不调 API，秒出，适合先看判定）
  <案件目录>         抽取该案 → 裁判 → 分流（调 API，约 3 分钟）
  <材料.zip>         归置成多案 → 逐案抽取 → 裁判 → 分流

用法：
  python run_case.py <输入> --out <输出目录> [--loop] [--max-rounds 3]
  --loop  用自修正闭环（🟢/🟡即完成，🔴按策略重试/升级）
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from dispatch import dispatch  # noqa: E402
from acceptance_gate import evaluate, mask_sensitive  # noqa: E402

ICON = {"green": "🟢", "yellow": "🟡", "red": "🔴"}


def _summary(case: str, verdict: dict, dispatch_dir: str, fields: dict | None = None) -> dict:
    fields = fields or {}
    def val(name):
        v = fields.get(name, {})
        return mask_sensitive(v.get("value")) if isinstance(v, dict) else mask_sensitive(v)
    return {
        "case": case, "exit": verdict["exit"], "blockers": verdict["blockers"],
        "reviews": verdict["reviews"], "dispatch_dir": dispatch_dir,
        "name": val("name"), "total_rent": val("total_rent"),
        "paid_rent": val("paid_rent"), "remaining": val("remaining_principal"),
        "non_pass": [f"{g['gate']} {g['name']}: {g['reason']}"
                     for g in verdict["gates"] if g["status"] != "pass"],
    }


def _from_case_data(path: Path, out_root: Path, loop: bool, max_rounds: int) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    case = data.get("case") or path.stem
    if loop:
        from pipeline_loop import run_loop
        result = run_loop(path.parent, lambda d, r, h: data, lambda d: evaluate(d), max_rounds)
        verdict = result["verdict"]
    else:
        verdict = evaluate(data)
    d = dispatch(path, out_root / "dispatch")
    return [_summary(case, verdict, d["dir"], data.get("fields", {}))]


def _from_case_dir(case_dir: Path, out_root: Path, loop: bool, max_rounds: int) -> list[dict]:
    from wholecase_extract import extract_case, load_api_key
    key = load_api_key()
    if loop:
        from pipeline_loop import run_loop
        def extract(_d, _r, _h):
            return extract_case(case_dir, key, organize=False)["fields"] | {"case": case_dir.name}
        result = run_loop(case_dir, extract, lambda d: evaluate(d, case_dir), max_rounds)
        data = result["case_data"]
        verdict = result["verdict"]
    else:
        data = extract_case(case_dir, key, organize=False)
        verdict = evaluate(data, case_dir)
    payload = {k: v for k, v in data.items() if k != "transcript"}
    payload.setdefault("case", case_dir.name)
    out_root.mkdir(parents=True, exist_ok=True)
    case_json = out_root / f"{case_dir.name}.case_data.json"
    case_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    d = dispatch(case_json, out_root / "dispatch", case_dir)
    return [_summary(case_dir.name, verdict, d["dir"], data.get("fields", data))]


def _from_zip(archive: Path, out_root: Path, loop: bool, max_rounds: int) -> list[dict]:
    from material_organizer import organize
    from wholecase_extract import extract_case, load_api_key
    key = load_api_key()
    org = organize(archive, out_root / "organized")
    rows = []
    for item in org["cases"]:
        cdir = out_root / "organized" / item["case"]
        data = extract_case(cdir, key, organize=False)
        verdict = evaluate(data, cdir)
        payload = {k: v for k, v in data.items() if k != "transcript"}
        case_json = out_root / "extract" / f"{item['case']}.json"
        case_json.parent.mkdir(parents=True, exist_ok=True)
        case_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        d = dispatch(case_json, out_root / "dispatch", cdir)
        rows.append(_summary(item["case"], verdict, d["dir"], data.get("fields", {})))
        print(f"  {ICON[verdict['exit']]} {item['case']}", flush=True)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="一条命令体验：归置→抽取→裁判→分流")
    parser.add_argument("input", help="case_data.json / 案件目录 / 材料 zip")
    parser.add_argument("--out", required=True, help="输出目录")
    parser.add_argument("--loop", action="store_true", help="用自修正闭环")
    parser.add_argument("--max-rounds", type=int, default=3)
    args = parser.parse_args(argv)

    path = Path(args.input)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    try:
        if path.suffix.lower() == ".json":
            rows = _from_case_data(path, out, args.loop, args.max_rounds)
        elif path.is_dir():
            rows = _from_case_dir(path, out, args.loop, args.max_rounds)
        elif path.suffix.lower() == ".zip":
            rows = _from_zip(path, out, args.loop, args.max_rounds)
        else:
            raise RuntimeError(f"无法识别的输入: {path}")
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    (out / "summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    # 供 dsh 侧栏 QA 面板读取的索引（/qa-pipeline-api/index）
    from qa_index import build_index
    (out / "qa_index.json").write_text(
        json.dumps(build_index(out / "dispatch"), ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    print(f"\n汇总: {out / 'summary.json'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())