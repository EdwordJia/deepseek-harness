#!/usr/bin/env python3
"""资料归置器：把杂乱材料整理成按案件归档、可喂抽取的干净目录（e5f2）。

六步（清洗优先原则）：解包 → 案件聚类 → 感知哈希去重 → 规整（转正/拼PDF）→
质量标注 → 契约 lint。产出：
  <out>/<case>/<files>          # 规整后的图片
  <out>/<case>/meta.json        # 来源、去重记录、质量标签、lint
  <out>/_manual/                # 聚不拢/冲突的文件（交人工，不猜）
  <out>/organizer_report.json   # 汇总

纯本地、确定性（PIL 可选；PDF 转图需 PyMuPDF）。用法：
  python material_organizer.py <zip或目录> --out <输出根>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
ORDER_ID_RE = re.compile(r"((?:SH|ME|SA)\d{10,})", re.IGNORECASE)
CONTRACT_KEYS = ("合同", "协议", "契约")
IDCARD_KEYS = ("身份", "idcard")


# ---------- 解包 ----------

def _decode_zip_name(info: zipfile.ZipInfo) -> str:
    name = info.filename
    if not (info.flag_bits & 0x800):  # 无 UTF-8 标志 → 多为 GBK
        try:
            name = name.encode("cp437").decode("gbk")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return name


def unpack_archive(archive: Path, dest: Path) -> list[Path]:
    """解压 zip 到 dest，**保留相对目录**（目录是案件身份的重要线索）。"""
    dest.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            name = _decode_zip_name(info)
            relative = Path(name)
            if relative.is_absolute() or ".." in relative.parts:
                relative = Path(relative.name)  # 防路径穿越
            target = dest / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                target = target.with_name(f"{target.stem}-{len(written)}{target.suffix}")
            target.write_bytes(z.read(info))
            written.append(target)
    return written


# ---------- 聚类 ----------

DOC_TOKENS = (
    "身份证", "订单信息", "操作日志", "确认单", "完整", "回执", "验签", "合同", "协议", "契约",
    "人脸识别", "违约金", "识别", "身份", "账单", "订单", "付款", "物流", "商品", "押金", "风控",
    "人脸", "备注", "日志", "列表", "信息", "签收", "租赁", "服务", "正面", "反面", "背面",
    "明细", "详情",
)
STOP_WORDS = {
    "备注", "日志", "列表", "信息", "商品", "物流", "订单", "账单", "合同", "协议", "身份",
    "身份证", "付款", "押金", "风控", "人脸", "签收", "回执", "确认单", "租赁", "服务",
    "验签", "完整", "操作", "明细", "详情", "处理", "方案", "材料", "文件", "识别", "违约金",
}


def case_key_for(name: str) -> str | None:
    """从文件名推断案件键：优先订单号，其次中文姓名（先剔除文档类关键词）。"""
    stem = Path(name).stem
    m = ORDER_ID_RE.search(stem)
    if m:
        return m.group(1).upper()
    cleaned = stem
    for token in sorted(DOC_TOKENS, key=len, reverse=True):
        cleaned = cleaned.replace(token, "")
    cleaned = re.sub(r"[^\u4e00-\u9fa5]", "", cleaned)  # 只留中文
    for candidate in re.findall(r"[\u4e00-\u9fa5]{2,4}", cleaned):
        if candidate not in STOP_WORDS and not any(w in candidate for w in STOP_WORDS if len(w) >= 2):
            return candidate
    return None


def _case_from_ancestor(path: Path, root: Path) -> str | None:
    """最近的、名字能识别出案件键的祖先目录（目录优先于文件名）。"""
    for ancestor in path.parents:
        if ancestor == root or ancestor == ancestor.parent:
            break
        key = case_key_for(ancestor.name)
        if key:
            return key
    return None


def group_cases(files: list[Path], root: Path | None = None) -> tuple[dict[str, list[Path]], list[Path]]:
    """按案件键分组：优先用所在目录识别，其次文件名；无键进 manual。"""
    groups: dict[str, list[Path]] = {}
    manual: list[Path] = []
    for path in files:
        key = (_case_from_ancestor(path, root) if root else None) or case_key_for(path.name)
        if key is None:
            manual.append(path)
        else:
            groups.setdefault(key, []).append(path)
    return groups, manual


# ---------- 去重（dHash）----------

def dhash(path: Path, size: int = 8) -> int | None:
    """感知哈希：缩到 (size+1)xsize 灰度，比较相邻像素。"""
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        img = Image.open(path).convert("L").resize((size + 1, size))
    except Exception:
        return None
    pixels = list(img.tobytes())
    bits = 0
    for row in range(size):
        for col in range(size):
            left = pixels[row * (size + 1) + col]
            right = pixels[row * (size + 1) + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    if bits in (0, (1 << 64) - 1):  # 纯色/无信息图，哈希退化，不参与去重
        return None
    return bits


def _hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def dedup(files: list[Path], threshold: int = 5) -> tuple[list[Path], list[dict]]:
    """近重复去重：同组保留文件最大的一张，其余记为 dropped。"""
    kept: list[Path] = []
    dropped: list[dict] = []
    reps: list[tuple[int, Path]] = []  # 每组代表：(hash, path)
    for path in files:
        h = dhash(path)
        if h is None:
            kept.append(path)  # 非图片/无法读，保留
            continue
        match = next(((kh, kp) for kh, kp in reps if _hamming(h, kh) <= threshold), None)
        if match is None:
            reps.append((h, path))
            kept.append(path)
            continue
        kh, kp = match
        if path.stat().st_size > kp.stat().st_size:
            kept.remove(kp)
            reps.remove((kh, kp))
            kept.append(path)
            reps.append((h, path))
            dropped.append({"dropped": kp.name, "kept_as": path.name})
        else:
            dropped.append({"dropped": path.name, "kept_as": kp.name})
    return kept, dropped


# ---------- 质量标注 ----------

def quality_tag(path: Path) -> dict:
    """粗略质量：尺寸 + 模糊代理（灰度梯度方差，越低越糊）。"""
    try:
        from PIL import Image
    except ImportError:
        return {"width": None, "height": None, "sharpness": None}
    try:
        img = Image.open(path).convert("L")
    except Exception:
        return {"width": None, "height": None, "sharpness": None}
    w, h = img.size
    small = img.resize((min(w, 200), max(1, int(min(w, 200) * h / max(w, 1)))))
    px = list(small.tobytes())
    width = small.width
    grad = 0
    for i in range(1, len(px)):
        if i % width:  # 跳过行首
            grad += abs(px[i] - px[i - 1])
    sharpness = round(grad / max(1, len(px)), 2)
    label = "low_quality" if (w < 300 or h < 200 or sharpness < 2) else "ok"
    return {"width": w, "height": h, "sharpness": sharpness, "label": label}


# ---------- 规整 + lint ----------

def normalize_case(case_dir: Path) -> dict:
    """PDF 转图 + EXIF 转正 + 竖版身份证转正（身份证应为横版）。"""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from wholecase_extract import organize_case
        info = organize_case(case_dir)
    except Exception as exc:  # noqa: BLE001
        info = {"converted": [], "dropped_twins": [], "error": str(exc)}
    rotated: list[str] = []
    try:
        from PIL import Image, ImageOps
        for path in case_dir.iterdir():
            if path.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            img = ImageOps.exif_transpose(Image.open(path))
            if img is None:
                continue
            # 身份证应为横版；竖版说明拍摄/导出旋转了 90°，转正
            if "身份" in path.name and img.height > img.width:
                img = img.rotate(-90, expand=True)
                rotated.append(path.name)
            img.convert("RGB").save(path)
    except Exception:  # noqa: BLE001
        pass
    if rotated:
        info["rotated_portrait_idcard"] = rotated
    return info


def lint_case(case_dir: Path) -> dict:
    names = [p.name for p in case_dir.iterdir() if p.is_file()]
    has_contract = any(any(k in n for k in CONTRACT_KEYS) for n in names)
    has_idcard = any(any(k in n.lower() for k in IDCARD_KEYS) for n in names)
    missing = []
    if not has_contract:
        missing.append("合同")
    if not has_idcard:
        missing.append("身份证")
    return {"contract": has_contract, "idcard": has_idcard, "ok": not missing, "missing": missing}


# ---------- 主流程 ----------

def organize(input_path: Path, out_root: Path, dedup_threshold: int = 5) -> dict:
    staging = out_root / "_staging"
    if input_path.is_file() and input_path.suffix.lower() == ".zip":
        files = unpack_archive(input_path, staging)
        root: Path | None = staging
    elif input_path.is_dir():
        files = sorted(p for p in input_path.rglob("*") if p.is_file())
        root = input_path
    else:
        raise RuntimeError(f"输入应为 zip 或目录: {input_path}")

    groups, manual = group_cases(files, root)
    report = {"input": str(input_path), "cases": [], "manual": [p.name for p in manual]}
    for key, paths in sorted(groups.items()):
        case_dir = out_root / key
        case_dir.mkdir(parents=True, exist_ok=True)
        for p in paths:
            (case_dir / p.name).write_bytes(p.read_bytes())
        images = sorted(p for p in case_dir.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)
        kept, dropped = dedup(images, dedup_threshold)
        kept_names = {p.name for p in kept}
        for p in images:
            if p.name not in kept_names:
                p.unlink(missing_ok=True)
        norm = normalize_case(case_dir)
        quality = {p.name: quality_tag(p) for p in sorted(case_dir.iterdir()) if p.suffix.lower() in IMAGE_SUFFIXES}
        lint = lint_case(case_dir)
        meta = {"case": key, "sources": [p.name for p in paths], "dedup": dropped,
                "normalize": norm, "quality": quality, "lint": lint}
        (case_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        report["cases"].append({"case": key, "file_count": len(list(case_dir.iterdir())),
                                "dropped_dups": len(dropped), "lint": lint})
    manual_dir = out_root / "_manual"
    if manual:
        manual_dir.mkdir(parents=True, exist_ok=True)
        for p in manual:
            (manual_dir / p.name).write_bytes(p.read_bytes())
    report_path = out_root / "organizer_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="资料归置器（清洗 → 按案归档）")
    parser.add_argument("input", help="zip 文件或材料目录")
    parser.add_argument("--out", required=True, help="输出根目录")
    parser.add_argument("--dedup-threshold", type=int, default=5, help="感知哈希去重阈值（默认5）")
    args = parser.parse_args(argv)
    try:
        report = organize(Path(args.input), Path(args.out), args.dedup_threshold)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"cases": len(report["cases"]), "manual": len(report["manual"]),
                      "report": str(Path(args.out) / "organizer_report.json")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())