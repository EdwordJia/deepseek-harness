"""
身份证正反面合并为单页 PDF

将身份证正面和反面两张图片合并到一页 PDF 中，垂直排列，间距极小。
支持手机拍摄的带 EXIF 方向信息的图片（自动转正），以及目录批量模式
（按文件名约定配对正反面，逐对生成 PDF）。
"""

import argparse
import json
import re
import sys
from pathlib import Path

try:
    from PIL import Image, ImageOps
except ImportError:
    print("错误：需要 Pillow 库。请运行: pip install Pillow")
    sys.exit(1)


# 批量模式按文件名识别正反面：包含这些关键词（不区分大小写）即判定
FRONT_KEYWORDS = ("正面", "front")
BACK_KEYWORDS = ("反面", "back", "背面")
SIDE_KEYWORD_RE = re.compile("|".join(map(re.escape, FRONT_KEYWORDS + BACK_KEYWORDS)), re.IGNORECASE)
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}


def _load_image(path):
    """读取图片：先按 EXIF 方向转正，再统一转 RGB。"""
    image = Image.open(path)
    # 手机直拍常带 Orientation 标记；不转正会得到横躺/倒立的 PDF
    transposed = ImageOps.exif_transpose(image)
    return (transposed or image).convert("RGB")


def build_merged_image(front, back, gap_px: int = 5):
    """把两张已转正的 RGB 图片垂直拼成一张画布，返回 (画布, 元信息)。

    元信息含统一后的宽高，供测试与输出摘要使用，不涉及磁盘写入。
    """
    target_width = max(front.width, back.width)

    def resize_to_width(img, width):
        if img.width == width:
            return img
        ratio = width / img.width
        new_height = int(img.height * ratio)
        return img.resize((width, new_height), Image.Resampling.LANCZOS)

    front = resize_to_width(front, target_width)
    back = resize_to_width(back, target_width)

    total_height = front.height + gap_px + back.height
    merged = Image.new("RGB", (target_width, total_height), (255, 255, 255))
    merged.paste(front, (0, 0))
    merged.paste(back, (0, front.height + gap_px))
    meta = {
        "width": target_width,
        "height": total_height,
        "front_size": (front.width, front.height),
        "back_size": (back.width, back.height),
    }
    return merged, meta


def merge_idcard_to_pdf(front_path: str, back_path: str, output_path: str, gap_px: int = 5):
    """
    将身份证正反面图片合并为一页 PDF。

    Args:
        front_path: 身份证正面图片路径
        back_path: 身份证反面图片路径
        output_path: 输出 PDF 路径
        gap_px: 正反面之间的间距（像素），默认 5

    Returns:
        dict: 合并摘要（宽高、间距），与打印内容一致。
    """
    front = _load_image(front_path)
    back = _load_image(back_path)
    merged, meta = build_merged_image(front, back, gap_px)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    merged.save(output, "PDF", resolution=300.0)
    summary = {"output": str(output), "gap_px": gap_px, **meta}
    print(f"已生成 PDF: {output}")
    print(f"  画布: {meta['width']} x {meta['height']} px")
    print(f"  正面: {meta['front_size'][0]} x {meta['front_size'][1]} px")
    print(f"  反面: {meta['back_size'][0]} x {meta['back_size'][1]} px")
    print(f"  间距: {gap_px} px")
    return summary


def _detect_side(name: str) -> str | None:
    lowered = name.lower()
    if any(keyword in lowered for keyword in FRONT_KEYWORDS):
        return "front"
    if any(keyword in lowered for keyword in BACK_KEYWORDS):
        return "back"
    return None


def _pair_key(path: Path) -> str:
    """去掉正反面关键词后的文件名主干，作为配对键（保留其余原文大小写）。"""
    return SIDE_KEYWORD_RE.sub("", path.stem).strip("-_ ")


def merge_directory(root: Path, output_dir: Path, gap_px: int = 5) -> dict:
    """批量模式：目录内按文件名约定配对正反面，逐对生成 PDF。

    配对约定（不区分大小写）：文件名含 正面/front 判定为正面，
    含 反面/back/背面 判定为反面；去掉关键词后主干相同的两张配成一对。
    目录里恰好两张图且都无关键词时，按文件名顺序视为 (正面, 反面)。

    Returns:
        dict: {"merged": [...], "unmatched": [...], "count": 成对数}
    """
    images = sorted(
        path for path in root.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )
    fronts: dict[str, list[Path]] = {}
    backs: dict[str, list[Path]] = {}
    plain: list[Path] = []
    for path in images:
        side = _detect_side(path.name)
        if side == "front":
            fronts.setdefault(_pair_key(path), []).append(path)
        elif side == "back":
            backs.setdefault(_pair_key(path), []).append(path)
        else:
            plain.append(path)

    pairs: list[tuple[Path, Path, str]] = []
    unmatched: list[dict] = []
    if not fronts and not backs and len(plain) == 2:
        # 目录里恰好两张无关键词图片：按文件名顺序当作正/反
        pairs.append((plain[0], plain[1], plain[0].stem))
        plain = []
    keys = sorted(set(fronts) | set(backs))
    for key in keys:
        key_fronts, key_backs = fronts.get(key, []), backs.get(key, [])
        while key_fronts and key_backs:
            pairs.append((key_fronts.pop(0), key_backs.pop(0), key))
        for leftover in key_fronts + key_backs:
            unmatched.append({"file": str(leftover), "reason": "缺少配对的另一面"})
    for leftover in plain:
        unmatched.append({"file": str(leftover), "reason": "文件名不含 正面/反面 或 front/back，无法判定"})
    if not pairs:
        raise RuntimeError(f"目录中没有可配对的图片: {root}（未匹配 {len(unmatched)} 个文件）")

    output_dir.mkdir(parents=True, exist_ok=True)
    merged_results = []
    for front_path, back_path, key in pairs:
        output = output_dir / f"{key}.pdf"
        front = _load_image(front_path)
        back = _load_image(back_path)
        canvas, meta = build_merged_image(front, back, gap_px)
        canvas.save(output, "PDF", resolution=300.0)
        merged_results.append({
            "output": str(output),
            "front": str(front_path),
            "back": str(back_path),
            **meta,
        })
        print(f"已生成 PDF: {output}  <-  {front_path.name} + {back_path.name}")
    summary = {"merged": merged_results, "unmatched": unmatched, "count": len(merged_results)}
    print(json.dumps(summary, ensure_ascii=False))
    return summary


def main():
    parser = argparse.ArgumentParser(description="身份证正反面合并为单页 PDF")
    parser.add_argument("front", help="身份证正面图片路径；传入目录时进入批量模式")
    parser.add_argument("back", nargs="?", help="身份证反面图片路径（批量模式不传）")
    parser.add_argument("-o", "--output", default=None, help="输出路径：单对模式为 PDF 文件（默认 idcard_merged.pdf），批量模式为输出目录（默认 <资料目录>/_merged_pdf）")
    parser.add_argument("-g", "--gap", type=int, default=5, help="正反面间距（像素），默认 5")

    args = parser.parse_args()

    if args.front.endswith((".pdf", ".PDF")):
        print("错误：输入应为图片或目录，不是 PDF")
        sys.exit(1)

    root = Path(args.front)
    if root.is_dir():
        if args.back:
            print("错误：批量模式下只接受一个目录参数")
            sys.exit(1)
        output_dir = Path(args.output) if args.output else root / "_merged_pdf"
        try:
            summary = merge_directory(root, output_dir, args.gap)
        except RuntimeError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            sys.exit(1)
        if summary["unmatched"]:
            print(f"提示：{len(summary['unmatched'])} 个文件未能配对，已列在上方 JSON 的 unmatched 中", file=sys.stderr)
        return

    if not args.back:
        print("错误：单对模式需要 正面 反面 两个图片路径；批量整理请传入目录")
        sys.exit(1)
    for p in [args.front, args.back]:
        if not Path(p).exists():
            print(f"错误：文件不存在: {p}")
            sys.exit(1)
    merge_idcard_to_pdf(args.front, args.back, args.output or "idcard_merged.pdf", args.gap)


if __name__ == "__main__":
    main()
