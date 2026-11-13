---
name: idcard-merge-pdf
description: 将身份证正反面两张图片合并为单页 PDF 文档。当用户需要合并身份证正反面到一页 PDF、生成身份证扫描件、或者将多张身份证图片合并为 PDF 文件时触发此技能。支持手机拍摄的带方向信息的图片（自动转正）、目录批量配对处理，保持原始比例，输出高分辨率 PDF。
---

# 身份证正反面合并 PDF

## 功能

将身份证正面和反面两张图片合并到一页 PDF 中，垂直排列，间距可调。

- 手机拍摄的照片自动按 EXIF 方向信息转正（横拍/倒拍不会产出歪的 PDF）
- 单对合并或目录批量配对，批量结果输出 JSON 摘要

## 使用场景

- 上传身份证正反面图片，合并为单个 PDF 文件
- 整个文件夹一次处理：自动配对正反面，每个案子一个 PDF
- 调整正反面之间的间距（默认 5px）

## 使用方法

### 单对合并

```bash
python scripts/merge_idcard.py <正面图片> <反面图片> [-o 输出路径] [-g 间距]
```

参数：
- `front`：身份证正面图片路径
- `back`：身份证反面图片路径
- `-o, --output`：输出 PDF 路径，默认为 `idcard_merged.pdf`
- `-g, --gap`：正反面间距（像素），默认 5

### 批量模式（传入目录）

```bash
python scripts/merge_idcard.py <图片目录> [-o 输出目录] [-g 间距]
```

**配对约定**（不区分大小写）：文件名含 `正面` / `front` 判定为正面，含 `反面` / `back` / `背面` 判定为反面；去掉关键词后文件名主干相同的两张配成一对，输出 `<主干>.pdf`。例如 `张三正面.jpg` + `张三反面.jpg` → `张三.pdf`。目录里恰好两张图片且都不含关键词时，按文件名顺序视为正、反。

- 输出目录默认 `<图片目录>/_merged_pdf`
- 配不上对的文件不会让批次失败：结尾以 JSON 汇总 `merged` / `unmatched`（含原因），并把未配对数量打印到 stderr 提示
- 目录里没有任何可配对图片时报错退出（exit 1）
- 输入是 PDF 或目录模式下多传了第二个路径会直接报错

### 示例

```bash
# 单对：基本用法
python scripts/merge_idcard.py front.jpg back.jpg

# 单对：指定输出文件名与间距
python scripts/merge_idcard.py front.jpg back.jpg -o my_idcard.pdf -g 10

# 批量：整个目录自动配对
python scripts/merge_idcard.py ./案件材料
```

### Python API 方式

```python
from scripts.merge_idcard import merge_idcard_to_pdf, merge_directory

merge_idcard_to_pdf(
    front_path="front.jpg",
    back_path="back.jpg",
    output_path="output.pdf",
    gap_px=5
)

summary = merge_directory(Path("./案件材料"), Path("./输出"), gap_px=5)
# summary: {"merged": [...], "unmatched": [{"file": ..., "reason": ...}], "count": n}
```

## 处理逻辑

1. 读取图片，按 EXIF Orientation 标记自动转正，再统一转换为 RGB 模式
2. 以最大宽度为基准，等比例缩放两张图片（保持相同宽度）
3. 创建新画布，高度 = 正面高度 + 间距 + 反面高度
4. 垂直排列：正面上方，反面下方
5. 输出为 300 DPI 的 PDF 文件

## 依赖

- Python 3.7+
- Pillow (`pip install Pillow`)

## 测试

```bash
python -m pytest .agents/skills/idcard-merge-pdf/scripts/test_merge_idcard.py -v
```
