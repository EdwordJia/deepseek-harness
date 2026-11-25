#!/usr/bin/env python3
"""整案上下文抽取：一个案件目录 → case_data JSON（每字段带出处/置信度/冲突）。

把评测脚本里验证有效的「整案两段式」产品化：
  第一段：千帆 OCR 模型分块转写（≤16 图/请求，带文件边界），拼接成整案转写；
  第二段：抽取模型按 schema 填字段，输出 {value, sources, confidence, conflict}。

Key 从 ~/.dsh/qianfan.token 读取，不经代码/命令历史。

用法：
  python wholecase_extract.py <案件目录> -o case_data.json [--keep-transcript]
  python wholecase_extract.py <案件目录> --organize-only   # 只做 PDF转图+同名去重

依赖：标准库；PDF 转图需 PyMuPDF（缺失时提示，不影响纯图片案件）。
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

QIANFAN_BASE = os.getenv("QIANFAN_BASE_URL", "https://qianfan.baidubce.com/v2")
OCR_MODEL = os.getenv("OCR_MODEL", "unlimited-ocr-2")
EXTRACTION_MODEL = os.getenv("EXTRACTION_MODEL", "deepseek-v4-pro")
MAX_MEDIA_PER_REQUEST = 16  # 千帆单请求媒体 URL 上限（实测 17 即 400）

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
# 文件重要性排序（对抗长上下文中段稀释）：合同最前，账单次之，补充材料最后
IMPORTANCE_ORDER = ("合同", "契约", "协议", "账单", "订单", "身份", "其他")

EXTRACTION_SCHEMA: dict[str, str] = {
    "order_id": "订单号", "name": "被告姓名", "id_number": "身份证号", "phone": "手机号",
    "registered_address": "被告户籍地址（仅身份证，不得用合同/收货地址）",
    "court": "管辖条款（多选项逐字引用，不要猜具体法院；无条款填 null）",
    "total_rent": "总租金", "remaining_principal": "剩余本金（账单未付租金）",
    "paid_rent": "已付金额", "buyout_price": "买断价", "penalty_amount": "违约金金额",
    "penalty_clause": "违约条款原文", "overdue_date": "逾期日期（第一笔未付账单应还日）",
    "contract_date": "合同日期",
}


def load_api_key() -> str:
    path = Path.home() / ".dsh" / "qianfan.token"
    if not path.exists():
        raise RuntimeError(f"缺少千帆 Key: {path}（转存后 chmod 600）")
    value = path.read_text(encoding="utf-8").strip()
    if not value:
        raise RuntimeError(f"token 文件为空: {path}")
    return value


def chat_completion(base_url: str, api_key: str, model: str, messages: list[dict],
                    timeout: float = 600.0, temperature: float = 0.0) -> str:
    """OpenAI 兼容 chat/completions，返回回复文本。温度 0 保证可复现。"""
    body = json.dumps({
        "model": model, "messages": messages, "temperature": temperature, "stream": False,
    }).encode("utf-8")
    request = Request(
        f"{base_url.rstrip('/')}/chat/completions", data=body, method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
    )
    with urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return payload["choices"][0]["message"]["content"]


def image_data_url(path: Path) -> str:
    mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp",
            "bmp": "image/bmp", "tif": "image/tiff", "tiff": "image/tiff"}[path.suffix.lower().lstrip(".")]
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _image_rank(path: Path) -> tuple[int, str]:
    name = path.name.lower()
    for index, keyword in enumerate(IMPORTANCE_ORDER):
        if keyword in name:
            return (index, path.name)
    return (len(IMPORTANCE_ORDER), path.name)


def case_files(case_dir: Path) -> list[Path]:
    """案件目录内的图片，按重要性排序。"""
    return sorted(
        (p for p in case_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES),
        key=_image_rank,
    )


def organize_case(case_dir: Path, dpi: int = 150) -> dict:
    """PDF 转图 + 同名 PDF/PNG 孪生去重，原地规整案件目录。

    - 已存在同名 PNG（如 订单信息.png）时，丢弃同名的 订单信息.pdf；
    - 其余 PDF 转成 <stem>__pNN.png 后删除原 PDF。
    返回 {"converted": [...], "dropped_twins": [...]}。
    """
    converted: list[str] = []
    dropped: list[str] = []
    natives = {p.stem for p in case_dir.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES}
    pdfs = sorted(case_dir.glob("*.pdf"))
    for pdf in pdfs:
        if pdf.stem in natives:
            dropped.append(pdf.name)
            pdf.unlink()
            continue
        try:
            import pymupdf
        except ImportError as exc:
            raise RuntimeError("PDF 转图需要 PyMuPDF: pip install pymupdf") from exc
        doc = pymupdf.open(pdf)
        for index, page in enumerate(doc, 1):
            out = pdf.with_name(f"{pdf.stem}__p{index:02d}.png")
            page.get_pixmap(dpi=dpi).save(out)
            converted.append(out.name)
        doc.close()
        pdf.unlink()
    return {"converted": converted, "dropped_twins": dropped}


def chunked(files: list[Path], size: int = MAX_MEDIA_PER_REQUEST):
    for start in range(0, len(files), size):
        yield start, files[start:start + size]


def transcript_message(files: list[Path], offset: int = 0) -> list[dict]:
    """单块转写请求（≤16 图），带全局序号的文件边界标记。"""
    boundary = "\n".join(f'<file name="{p.name}" order="{offset + i}">' for i, p in enumerate(files, 1))
    prompt = (
        "逐字转写以下文档材料，不要遗漏、不要总结、不要推断。"
        "每份文件用提供的 <file name=...> 标记包裹，多页文档按序连续。\n" + boundary
    )
    content: list[dict] = [{"type": "text", "text": prompt}]
    content += [{"type": "image_url", "image_url": {"url": image_data_url(p)}} for p in files]
    return [{"role": "user", "content": content}]


def rewrap_transcript(transcript: str, files: list[Path]) -> str:
    """模型不守边界格式时，用已知页序把 <PAGE> 重新包成文档边界（确定性修复）。"""
    pages = transcript.split("<PAGE>")
    head, pages = pages[0], pages[1:]
    if len(pages) != len(files):
        return transcript  # 页数对不上则保留原样，交人工复核
    wrapped: list[str] = [head]
    index = 0
    while index < len(files):
        doc = re.sub(r"__p\d+$", "", files[index].stem)
        end = index + 1
        while end < len(files) and re.sub(r"__p\d+$", "", files[end].stem) == doc:
            end += 1
        body = "\n<PAGE>".join(pages[index:end])
        wrapped.append(f'<file name="{doc}">\n{body}')
        index = end
    return "\n".join(wrapped)


def transcribe_case(files: list[Path], api_key: str) -> str:
    """整案转写：按 ≤16 图分块调 OCR，拼接后确定性重组文件边界。"""
    parts = [chat_completion(QIANFAN_BASE, api_key, OCR_MODEL, transcript_message(chunk, offset))
             for offset, chunk in chunked(files)]
    return rewrap_transcript("\n".join(parts), files)


def extraction_messages(transcript: str) -> list[dict]:
    fields = "\n".join(f"- {key}: {label}" for key, label in EXTRACTION_SCHEMA.items())
    system = (
        "你是诉讼文书数据抽取助手。从材料转写中提取字段，只输出 JSON（不要其他文字）：\n"
        '{"fields": {"<字段名>": {"value": "<值>", "sources": [{"file": "<文件名>", "quote": "<原文>"}], '
        '"confidence": "high|medium|low", "conflict": null 或 "<不一致说明>"}}}\n'
        "规则：\n"
        "- 每个字段必须有来源引用（quote 为原文逐字片段），给不出引用就 value=null\n"
        "- 多来源不一致时，按优先级取值，conflict 写明不一致；**不得删除冲突**\n"
        "- 户籍地址仅取身份证，不得用合同/收货地址\n"
        "- 金额只定位数字不做计算；算术字段（剩余本金）标 confidence=low 留给规则计算\n"
        f"待抽取字段：\n{fields}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": transcript}]


def parse_fields(reply: str) -> dict:
    """从回复中提取 JSON（容忍 markdown 包裹）。"""
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end < 0:
        raise RuntimeError("抽取回复中找不到 JSON")
    data = json.loads(reply[start:end + 1])
    fields = data.get("fields", data)
    if not isinstance(fields, dict):
        raise RuntimeError("抽取结果不是字段对象")
    return fields


def extract_case(case_dir: Path, api_key: str, organize: bool = True) -> dict:
    """整案抽取主流程，返回 {case, case_dir, organize, transcript, fields, elapsed_seconds}。"""
    case_dir = case_dir.resolve()
    if not case_dir.is_dir():
        raise RuntimeError(f"案件目录不存在: {case_dir}")
    organize_info = organize_case(case_dir) if organize else {"converted": [], "dropped_twins": []}
    files = case_files(case_dir)
    if not files:
        raise RuntimeError(f"案件目录没有图片: {case_dir}")
    started = time.monotonic()
    transcript = transcribe_case(files, api_key)
    reply = chat_completion(QIANFAN_BASE, api_key, EXTRACTION_MODEL, extraction_messages(transcript))
    fields = parse_fields(reply)
    return {
        "case": case_dir.name,
        "case_dir": str(case_dir),
        "file_count": len(files),
        "organize": organize_info,
        "ocr_model": OCR_MODEL,
        "extraction_model": EXTRACTION_MODEL,
        "elapsed_seconds": round(time.monotonic() - started, 1),
        "transcript": transcript,
        "fields": fields,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="整案上下文抽取 → case_data JSON")
    parser.add_argument("case_dir", help="案件目录（图片，或含 PDF 会自动转图）")
    parser.add_argument("-o", "--output", help="输出 JSON 路径；默认 <案件目录>/case_data.json")
    parser.add_argument("--keep-transcript", action="store_true", help="JSON 中保留转写全文")
    parser.add_argument("--organize-only", action="store_true", help="只做 PDF转图+同名去重，不调接口")
    parser.add_argument("--no-organize", action="store_true", help="跳过自动规整")
    args = parser.parse_args(argv)

    case_dir = Path(args.case_dir)
    try:
        if args.organize_only:
            info = organize_case(case_dir)
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return 0
        api_key = load_api_key()
        result = extract_case(case_dir, api_key, organize=not args.no_organize)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if not args.keep_transcript:
        result.pop("transcript", None)
    output = Path(args.output) if args.output else case_dir / "case_data.json"
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {k: result[k] for k in ("case", "file_count", "elapsed_seconds", "extraction_model")}
    print(json.dumps({"output": str(output), **summary}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())