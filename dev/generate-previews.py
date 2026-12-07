#!/usr/bin/env python3
"""编译示例文档并生成 README 使用的四组三页并排预览图。

输出（均写入 docs/images/，统一 1595 × 753px、浅灰纸张边框）：
  - preview.png            硕士：封面 / 目录 / 第一章正文
  - preview-doctor.png     博士（专业学位）：封面 / 中文题名页 / 英文题名页
  - preview-bachelor.png   本科：封面 / 目录 / 第一章正文
  - preview-supporting.png 配套材料：研究生开题 / 本科开题 / 课程实验报告

用法：
  /usr/bin/python3 dev/generate-previews.py
"""

from __future__ import annotations

import argparse
import re
import subprocess
import tempfile
from pathlib import Path

import fitz


REPO = Path(__file__).resolve().parent.parent
OUT_DIR = REPO / "docs" / "images"

# 与原有 preview.png / preview-doctor.png 一致的画布参数（1595 × 753）
PAGE_W = 515
PAGE_H = 729
MARGIN = 12
GAP = 13
BORDER_RGB = (224, 224, 224)
BG_RGB = (255, 255, 255)


def _read_manifest(repo: Path) -> tuple[str, str]:
    text = (repo / "typst.toml").read_text(encoding="utf-8")
    name_m = re.search(r'^name\s*=\s*"([^"]+)"', text, re.MULTILINE)
    ver_m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not name_m or not ver_m:
        raise RuntimeError("无法从 typst.toml 解析 name / version")
    return name_m.group(1), ver_m.group(1)


def _compile_typst(
    src: Path,
    pdf: Path,
    package_path: Path,
    inputs: dict[str, str] | None = None,
) -> None:
    cmd = [
        "typst",
        "compile",
        "--package-path",
        str(package_path),
        "--root",
        str(REPO),
    ]
    for key, value in (inputs or {}).items():
        cmd.extend(["--input", f"{key}={value}"])
    cmd.extend([str(src), str(pdf)])
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _render_page_fitted(page: fitz.Page, target_w: int, target_h: int) -> fitz.Pixmap:
    rect = page.rect
    scale_x = target_w / rect.width
    scale_y = target_h / rect.height
    pix = page.get_pixmap(matrix=fitz.Matrix(scale_x, scale_y), alpha=False)
    if pix.width == target_w and pix.height == target_h:
        return pix
    # 极少数浮点舍入差 1px 时裁剪/填充到精确尺寸
    out = bytearray(bytes(BG_RGB) * (target_w * target_h))
    copy_w = min(pix.width, target_w)
    copy_h = min(pix.height, target_h)
    for y in range(copy_h):
        src_start = y * pix.stride
        dst_start = y * target_w * 3
        out[dst_start : dst_start + copy_w * 3] = pix.samples[
            src_start : src_start + copy_w * 3
        ]
    return fitz.Pixmap(fitz.csRGB, target_w, target_h, bytes(out), False)


def _compose_strip(pages: list[fitz.Page], output: Path) -> None:
    if len(pages) != 3:
        raise ValueError(f"需要 3 页，实际收到 {len(pages)} 页")

    total_w = MARGIN * 2 + PAGE_W * 3 + GAP * 2
    total_h = MARGIN * 2 + PAGE_H
    canvas = bytearray(bytes(BG_RGB) * (total_w * total_h))

    def set_px(x: int, y: int, rgb: tuple[int, int, int]) -> None:
        idx = (y * total_w + x) * 3
        canvas[idx] = rgb[0]
        canvas[idx + 1] = rgb[1]
        canvas[idx + 2] = rgb[2]

    for slot, page in enumerate(pages):
        pix = _render_page_fitted(page, PAGE_W, PAGE_H)
        x0 = MARGIN + slot * (PAGE_W + GAP)
        y0 = MARGIN
        for y in range(PAGE_H):
            src_start = y * pix.stride
            dst_start = ((y0 + y) * total_w + x0) * 3
            canvas[dst_start : dst_start + PAGE_W * 3] = pix.samples[
                src_start : src_start + PAGE_W * 3
            ]
        # 绘制 1px 浅灰纸张边框
        for x in range(x0, x0 + PAGE_W):
            set_px(x, y0, BORDER_RGB)
            set_px(x, y0 + PAGE_H - 1, BORDER_RGB)
        for y in range(y0, y0 + PAGE_H):
            set_px(x0, y, BORDER_RGB)
            set_px(x0 + PAGE_W - 1, y, BORDER_RGB)

    output.parent.mkdir(parents=True, exist_ok=True)
    result = fitz.Pixmap(fitz.csRGB, total_w, total_h, bytes(canvas), False)
    result.save(output)
    print(f"已生成 {output.relative_to(REPO)}（{total_w} × {total_h}px）")


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 README 四组三页并排预览图")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=OUT_DIR,
        help="输出目录（默认 docs/images）",
    )
    args = parser.parse_args()

    name, version = _read_manifest(REPO)

    with tempfile.TemporaryDirectory(prefix="modern-xdu-previews-") as tmp:
        tmp_dir = Path(tmp)
        pkg_root = tmp_dir / "packages"
        pkg_link = pkg_root / "preview" / name / version
        pkg_link.parent.mkdir(parents=True, exist_ok=True)
        pkg_link.symlink_to(REPO)

        pdfs = {
            "master": (REPO / "template/thesis.typ", None),
            "doctor": (REPO / "examples/doctor-thesis.typ", {"degree": "professional"}),
            "bachelor": (REPO / "examples/bachelor-thesis.typ", None),
            "proposal": (REPO / "examples/proposal-thesis.typ", None),
            "bachelor-proposal": (REPO / "examples/bachelor-proposal.typ", None),
            "course-report": (REPO / "examples/course-report.typ", None),
        }

        docs: dict[str, fitz.Document] = {}
        try:
            for key, (src, inputs) in pdfs.items():
                pdf_path = tmp_dir / f"{key}.pdf"
                _compile_typst(src, pdf_path, pkg_root, inputs)
                docs[key] = fitz.open(pdf_path)

            _compose_strip(
                [docs["master"][0], docs["master"][20], docs["master"][22]],
                args.out_dir / "preview.png",
            )
            _compose_strip(
                [docs["doctor"][0], docs["doctor"][2], docs["doctor"][4]],
                args.out_dir / "preview-doctor.png",
            )
            _compose_strip(
                [docs["bachelor"][0], docs["bachelor"][6], docs["bachelor"][8]],
                args.out_dir / "preview-bachelor.png",
            )
            _compose_strip(
                [
                    docs["proposal"][0],
                    docs["bachelor-proposal"][0],
                    docs["course-report"][0],
                ],
                args.out_dir / "preview-supporting.png",
            )
        finally:
            for doc in docs.values():
                doc.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
