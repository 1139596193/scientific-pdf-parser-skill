#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
deliverable_exporter.py - Output Contract Adapter, Publication-Grade HTML & 5-Tier Visual Preview Engine.

Top-level imports are strictly restricted to Python standard library.
Third-party packages (pymupdf, PIL) are imported dynamically inside functions with pure-stdlib fallback.
"""

import hashlib
import html
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zlib

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import docx_renderer

_FONT_5X7 = {
    " ": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
    "!": (0x04, 0x04, 0x04, 0x04, 0x00, 0x00, 0x04),
    "%": (0x18, 0x19, 0x02, 0x04, 0x08, 0x13, 0x03),
    "(": (0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02),
    ")": (0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08),
    "+": (0x00, 0x04, 0x04, 0x1F, 0x04, 0x04, 0x00),
    ",": (0x00, 0x00, 0x00, 0x00, 0x00, 0x04, 0x08),
    "-": (0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00),
    ".": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x04),
    "/": (0x01, 0x01, 0x02, 0x04, 0x08, 0x10, 0x10),
    ":": (0x00, 0x04, 0x00, 0x00, 0x00, 0x04, 0x00),
    "=": (0x00, 0x00, 0x1F, 0x00, 0x1F, 0x00, 0x00),
    "[": (0x0E, 0x08, 0x08, 0x08, 0x08, 0x08, 0x0E),
    "]": (0x0E, 0x02, 0x02, 0x02, 0x02, 0x02, 0x0E),
    "_": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1F),
    "|": (0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04),
    "0": (0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E),
    "1": (0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "2": (0x0E, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1F),
    "3": (0x1F, 0x02, 0x04, 0x02, 0x01, 0x11, 0x0E),
    "4": (0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02),
    "5": (0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E),
    "6": (0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E),
    "7": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08),
    "8": (0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E),
    "9": (0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C),
}
for _i, _ch in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    _FONT_5X7[_ch] = (0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11) if _i == 0 else (0x1F, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x1F)


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _png_dimensions(path: str) -> tuple[int, int]:
    try:
        with open(path, "rb") as f:
            hdr = f.read(24)
        if hdr[:8] == b"\x89PNG\r\n\x1a\n" and len(hdr) >= 24:
            w, h = struct.unpack("!II", hdr[16:24])
            return int(w), int(h)
    except Exception:
        pass
    return 0, 0


def _render_png_stdlib_fallback(title: str, lines: list[str], png_path: str) -> str:
    """Tier 4: Pure stdlib 5x7 pixel PNG rasterizer."""
    w, h = 960, 600
    buf = bytearray([255] * (w * h * 3))

    def _draw_char(x0: int, y0: int, ch: str, scale: int = 2):
        glyph = _FONT_5X7.get(ch.upper(), _FONT_5X7[" "])
        for row_i, bits in enumerate(glyph):
            for col_i in range(5):
                if bits & (1 << (4 - col_i)):
                    for dy in range(scale):
                        for dx in range(scale):
                            px = x0 + col_i * scale + dx
                            py = y0 + row_i * scale + dy
                            if 0 <= px < w and 0 <= py < h:
                                off = (py * w + px) * 3
                                buf[off:off + 3] = b"\x0f\x17\x2a"

    for idx, line in enumerate([title] + lines[:24]):
        y = 20 + idx * 22
        for ci, ch in enumerate(line[:75]):
            _draw_char(20 + ci * 12, y, ch, scale=2)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)

    stride = w * 3
    raw_scan = bytearray()
    for ry in range(h):
        raw_scan.append(0)
        raw_scan.extend(buf[ry * stride:(ry + 1) * stride])
    ihdr = struct.pack("!IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw_scan), level=6)) + _chunk(b"IEND", b"")
    with open(png_path, "wb") as f:
        f.write(png_bytes)
    return "tier4_stdlib_png"


def _find_cjk_ttf() -> str | None:
    candidates = []
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    if windir:
        fdir = os.path.join(windir, "Fonts")
        candidates.extend([os.path.join(fdir, fn) for fn in ("msyh.ttc", "msyh.ttf", "simsun.ttc", "simhei.ttf")])
    candidates.extend([
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ])
    for cp in candidates:
        if cp and os.path.isfile(cp):
            return cp
    return None


def _find_headless_browsers() -> list[str]:
    browsers = []
    for name in ("msedge", "chrome", "chromium", "chromium-browser", "google-chrome"):
        found = shutil.which(name)
        if found:
            browsers.append(found)
    for env_k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(env_k)
        if base:
            for rel in (
                os.path.join("Microsoft", "Edge", "Application", "msedge.exe"),
                os.path.join("Google", "Chrome", "Application", "chrome.exe"),
            ):
                cand = os.path.join(base, rel)
                if os.path.isfile(cand) and cand not in browsers:
                    browsers.append(cand)
    return browsers


def _pdf_to_pngs_pymupdf(pdf_path: str, prefix_path: str, max_pages: int = 4) -> list[str]:
    out_pngs = []
    try:
        import pymupdf
        doc = pymupdf.open(pdf_path)
        for idx in range(min(len(doc), max_pages)):
            page = doc[idx]
            pix = page.get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)
            p_png = f"{prefix_path}_p{idx + 1}.png"
            pix.save(p_png)
            if os.path.isfile(p_png) and os.path.getsize(p_png) > 0:
                out_pngs.append(p_png)
        doc.close()
    except Exception:
        return []
    return out_pngs


def _render_via_soffice(docx_path: str, out_dir: str, prefix_path: str) -> tuple[list[str], str | None, str | None]:
    if os.environ.get("METHODS_EXP_DISABLE_EXTERNAL_RENDERERS") == "1":
        return [], None, None
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice or not os.path.isfile(docx_path):
        return [], None, None
    try:
        subprocess.run(
            [soffice, "--headless", "--convert-to", "pdf", "--outdir", out_dir, docx_path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=True,
        )
        base_pdf = os.path.join(out_dir, os.path.splitext(os.path.basename(docx_path))[0] + ".pdf")
        if os.path.isfile(base_pdf):
            pngs = _pdf_to_pngs_pymupdf(base_pdf, prefix_path)
            if pngs:
                return pngs, base_pdf, "tier1_soffice_pymupdf"
    except Exception:
        pass
    return [], None, None


def _render_via_headless_browser(html_path: str, pdf_out: str, prefix_path: str) -> tuple[list[str], str | None, str | None]:
    if os.environ.get("METHODS_EXP_DISABLE_EXTERNAL_RENDERERS") == "1":
        return [], None, None
    if not os.path.isfile(html_path):
        return [], None, None
    browsers = _find_headless_browsers()
    abs_html = os.path.abspath(html_path).replace("\\", "/")
    file_uri = f"file:///{abs_html.lstrip('/')}"
    for exe in browsers[:2]:
        try:
            # 1. Print to PDF + PyMuPDF multi-page high-res PNGs
            subprocess.run(
                [exe, "--headless", "--disable-gpu", "--no-sandbox", "--print-to-pdf-no-header", f"--print-to-pdf={os.path.abspath(pdf_out)}", file_uri],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20, check=False,
            )
            if os.path.isfile(pdf_out) and os.path.getsize(pdf_out) > 0:
                pngs = _pdf_to_pngs_pymupdf(pdf_out, prefix_path, max_pages=4)
                if pngs:
                    return pngs, pdf_out, "tier2_5_headless_browser_pdf"

            # 2. Direct screenshot fallback
            p1_png = f"{prefix_path}_p1.png"
            subprocess.run(
                [exe, "--headless", "--disable-gpu", "--no-sandbox", f"--screenshot={os.path.abspath(p1_png)}", "--window-size=1440,1080", file_uri],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20, check=False,
            )
            if os.path.isfile(p1_png) and os.path.getsize(p1_png) > 0:
                return [p1_png], (pdf_out if os.path.isfile(pdf_out) else None), "tier2_5_headless_browser_screenshot"
        except Exception:
            continue
    return [], None, None


def _render_via_pymupdf_text(title: str, lines: list[str], pdf_out: str, prefix_path: str) -> tuple[list[str], str | None, str | None]:
    try:
        import pymupdf
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        y = 50
        page.insert_text((45, y), title, fontsize=14, color=(0.06, 0.09, 0.16))
        y += 28
        for ln in lines[:42]:
            if y > 790:
                page = doc.new_page(width=595, height=842)
                y = 50
            page.insert_text((45, y), ln[:95], fontsize=10, color=(0.12, 0.16, 0.23))
            y += 16
        doc.save(pdf_out)
        doc.close()
        pngs = _pdf_to_pngs_pymupdf(pdf_out, prefix_path)
        if pngs:
            return pngs, pdf_out, "tier2_pymupdf_text"
    except Exception:
        pass
    return [], None, None


def _render_via_pillow(title: str, lines: list[str], png_path: str) -> str | None:
    try:
        from PIL import Image, ImageDraw, ImageFont
        w, h = 1280, 920
        img = Image.new("RGB", (w, h), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        fp = _find_cjk_ttf()
        f_hdr = ImageFont.truetype(fp, 22) if fp else ImageFont.load_default()
        f_body = ImageFont.truetype(fp, 15) if fp else ImageFont.load_default()
        draw.rectangle([0, 0, w, 72], fill=(241, 245, 249))
        draw.text((28, 22), title, fill=(15, 23, 42), font=f_hdr)
        y = 92
        for ln in lines[:32]:
            if y > h - 30:
                break
            draw.text((28, y), ln[:110], fill=(30, 41, 59), font=f_body)
            y += 25
        img.save(png_path, format="PNG")
        if os.path.isfile(png_path) and os.path.getsize(png_path) > 0:
            return "tier3_pillow"
    except Exception:
        return None
    return None


def _highlight_confirm_badges(escaped_text: str) -> str:
    return re.sub(
        r"(\[AUTHOR_CONFIRM:\s*Q-\d+\]|\[NEED_[A-Z_]+\])",
        r'<span class="confirm-badge">\1</span>',
        escaped_text,
    )


def _html_table(caption: str, headers: list[str], rows: list[list[object]], max_rows: int = 25) -> str:
    if not headers or not rows:
        return ""
    ths = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)
    trs = []
    for r in rows[:max_rows]:
        tds = "".join(f"<td>{_highlight_confirm_badges(html.escape(str(c if c is not None else '')))}</td>" for c in r[:len(headers)])
        trs.append(f"<tr>{tds}</tr>")
    return (
        f'<div class="tbl-wrap"><div class="tbl-cap">{html.escape(caption)}</div>'
        f"<table><thead><tr>{ths}</tr></thead><tbody>{''.join(trs)}</tbody></table></div>"
    )


def _format_prose_html(text: str) -> str:
    """Convert inline $...$ math to readable Unicode, `code` to <code>, and highlight confirm badges."""
    sanitized = docx_renderer._sanitize_inline_latex_math(text)
    parts = re.split(r"(`[^`\n]+`)", sanitized)
    out = []
    for part in parts:
        if not part:
            continue
        if part.startswith("`") and part.endswith("`") and len(part) >= 2:
            out.append(f"<code>{html.escape(part[1:-1])}</code>")
        else:
            esc = _highlight_confirm_badges(html.escape(part))
            esc = re.sub(r"(?<![A-Za-z0-9_])(\[\d+(?:[-–,]\s*\d+)*\])", r"<sup>\1</sup>", esc)
            out.append(esc)
    return "".join(out)


def _render_md_table_to_html(md_text: str) -> str:
    lines = [ln.strip() for ln in md_text.splitlines() if ln.strip().startswith("|")]
    if len(lines) < 2:
        return f"<pre>{html.escape(md_text[:4000])}</pre>"
    rows = []
    for idx, ln in enumerate(lines):
        if idx == 1 and re.fullmatch(r"[\s|:-]+", ln):
            continue
        cells = [c.strip() for c in ln.strip("|").split("|")]
        rows.append(cells)
    if not rows:
        return ""
    headers = rows[0]
    ths = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    trs = []
    for r in rows[1:35]:
        tds = []
        for c in r[:len(headers)]:
            c_esc = html.escape(c)
            c_esc = re.sub(r"\[-(.*?)-\]", r'<del class="diff-del">\1</del>', c_esc)
            c_esc = re.sub(r"\{\+(.*?)\+\}", r'<ins class="diff-ins">\1</ins>', c_esc)
            tds.append(f"<td>{c_esc}</td>")
        trs.append(f"<tr>{''.join(tds)}</tr>")
    return f'<table class="diff-tbl"><thead><tr>{ths}</tr></thead><tbody>{"".join(trs)}</tbody></table>'


def _build_publication_html(
    out_html: str,
    state: dict,
    build_info: dict,
    audit_report: dict,
    is_redline: bool = False,
) -> str:
    meta = state.get("meta", {})
    lang = meta.get("language", "en")
    is_zh = (lang == "zh")
    sc = state.get("reproducibility_scorecard", {})
    title = ("方法与实验章节（修订红线预览）" if is_zh else "Methods & Experiments (Track-Changes Redline Preview)") if is_redline else ("方法与实验章节（出版级审校预览）" if is_zh else "Methods & Experiments (Publication Preview)")

    sec_html_parts = []
    for sec in build_info.get("compiled_sections", []):
        body = (sec.get("compiled_md") or "").strip()
        if not body:
            continue
        sec_html_parts.append(f"<h2>{html.escape(sec.get('heading_clean', ''))}</h2>")
        for para in re.split(r"\n{2,}", body):
            sec_html_parts.append(f"<p>{_format_prose_html(para.strip())}</p>")

    tbls = build_info.get("tables", {})
    tables_html = "".join([
        _html_table(tbls["tbl_parameters"]["caption"], tbls["tbl_parameters"]["headers"], tbls["tbl_parameters"]["rows"]),
        _html_table(tbls["tbl_datasets"]["caption"], tbls["tbl_datasets"]["headers"], tbls["tbl_datasets"]["rows"]),
        _html_table(tbls["tbl_baselines"]["caption"], tbls["tbl_baselines"]["headers"], tbls["tbl_baselines"]["rows"]),
        _html_table(tbls["tbl_questions"]["caption"], tbls["tbl_questions"]["headers"], tbls["tbl_questions"]["rows"]),
    ])

    redline_html = ""
    diff_path = build_info.get("deliverables", {}).get("change_diff_ledger_md")
    if is_redline and diff_path and os.path.isfile(diff_path):
        with open(diff_path, "r", encoding="utf-8") as f:
            diff_txt = f.read()
        redline_html = f'<div class="redline-box"><h3>Draft-to-Final Change Ledger</h3>{_render_md_table_to_html(diff_txt)}</div>'

    refs_html = ""
    f_refs = build_info.get("formatted_refs", [])
    if f_refs:
        refs_html = "<h2>" + ("参考文献" if is_zh else "References") + "</h2>" + "".join(
            f'<p class="ref-item">{html.escape(r)}</p>' for r in f_refs
        )

    doc_html = f"""<!DOCTYPE html>
<html lang="{'zh-CN' if is_zh else 'en'}">
<head>
<meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>
  @page {{ size: A4; margin: 18mm 16mm; }}
  body {{ font-family: "Source Serif 4", "Georgia", "Noto Serif CJK SC", "Microsoft YaHei", "SimSun", serif; margin: 28px auto; max-width: 920px; color: #0f172a; background: #ffffff; line-height: 1.65; font-size: 14px; }}
  .banner {{ background: #f8fafc; border-left: 4px solid #1e3a8a; border-top: 1px solid #cbd5e1; border-right: 1px solid #cbd5e1; border-bottom: 1px solid #cbd5e1; padding: 14px 18px; margin-bottom: 20px; font-family: "Segoe UI", "Microsoft YaHei", sans-serif; }}
  .banner h1 {{ margin: 0 0 6px 0; font-size: 20px; color: #0f172a; }}
  .meta-line {{ font-size: 12px; color: #334155; }}
  h2 {{ font-family: "Segoe UI", "Microsoft YaHei", sans-serif; font-size: 16px; color: #1e3a8a; border-bottom: 1px solid #e2e8f0; padding-bottom: 4px; margin-top: 20px; }}
  p {{ margin: 8px 0; text-align: justify; }}
  code {{ background: #f1f5f9; border: 1px solid #e2e8f0; border-radius: 3px; padding: 0 4px; font-family: Consolas, monospace; font-size: 12.5px; color: #0f172a; }}
  sup {{ color: #1d4ed8; font-weight: 600; font-size: 0.78em; }}
  .confirm-badge {{ background: #fef3c7; color: #92400e; border: 1px solid #f59e0b; border-radius: 4px; padding: 1px 5px; font-family: monospace; font-size: 12px; font-weight: 600; }}
  .tbl-wrap {{ margin: 16px 0; break-inside: avoid; }}
  .tbl-cap {{ font-family: "Segoe UI", "Microsoft YaHei", sans-serif; font-weight: 700; font-size: 13px; margin-bottom: 6px; color: #0f172a; }}
  table {{ width: 100%; border-collapse: collapse; border-top: 2px solid #0f172a; border-bottom: 2px solid #0f172a; font-size: 12px; font-family: "Segoe UI", "Microsoft YaHei", sans-serif; }}
  table.diff-tbl {{ table-layout: fixed; word-break: break-word; overflow-wrap: anywhere; }}
  th {{ border-bottom: 1px solid #0f172a; padding: 6px 8px; text-align: left; background: #f8fafc; font-weight: 700; }}
  td {{ padding: 5px 8px; text-align: left; vertical-align: top; border-bottom: 1px solid #e2e8f0; word-break: break-word; overflow-wrap: anywhere; }}
  .redline-box {{ background: #fffbeb; border: 1px solid #fde68a; padding: 10px 14px; margin: 14px 0; font-size: 12px; }}
  del.diff-del {{ background: #fee2e2; color: #991b1b; padding: 0 2px; }}
  ins.diff-ins {{ background: #dcfce7; color: #166534; text-decoration: none; padding: 0 2px; }}
  pre {{ white-space: pre-wrap; word-break: break-word; overflow-wrap: anywhere; font-family: Consolas, monospace; font-size: 11px; }}
  .ref-item {{ padding-left: 2em; text-indent: -2em; font-size: 12.5px; margin: 4px 0; }}
</style>
</head>
<body>
  <div class="banner">
    <h1>{html.escape(title)}</h1>
    <div class="meta-line">
      Case: <strong>{html.escape(str(meta.get('case_id')))}</strong> |
      Discipline: <code>{html.escape(str(meta.get('discipline')))}</code> |
      Style: <code>{html.escape(str(build_info.get('effective_style')))}</code> |
      Readiness: <strong>{sc.get('readiness_score_pct', 0)}%</strong> |
      Actionable HIGH: <strong>{audit_report.get('actionable_high_count', 0)}</strong> |
      Advisory HIGH: <strong>{audit_report.get('advisory_high_count', 0)}</strong>
    </div>
  </div>
  {redline_html}
  {''.join(sec_html_parts)}
  {tables_html}
  {refs_html}
</body>
</html>
"""
    os.makedirs(os.path.dirname(os.path.abspath(out_html)), exist_ok=True)
    with open(out_html, "wb") as f:
        f.write(doc_html.replace("\r\n", "\n").encode("utf-8"))
    return out_html


def _render_previews_for_target(
    docx_path: str,
    html_path: str,
    pdf_out: str,
    prefix_path: str,
    title: str,
    fallback_lines: list[str],
    output_dir: str,
) -> list[dict]:
    previews = []
    # Tier 1: soffice -> pymupdf
    pngs, pdf_gen, tier = _render_via_soffice(docx_path, output_dir, prefix_path)
    # Tier 2.5: headless browser (HTML -> PDF + PNG)
    if not pngs:
        pngs, pdf_gen, tier = _render_via_headless_browser(html_path, pdf_out, prefix_path)
    # Tier 2: pymupdf direct text
    if not pngs:
        pngs, pdf_gen, tier = _render_via_pymupdf_text(title, fallback_lines, pdf_out, prefix_path)
    # Tier 3: Pillow
    if not pngs:
        p1 = f"{prefix_path}_p1.png"
        t3 = _render_via_pillow(title, fallback_lines, p1)
        if t3:
            pngs, tier = [p1], t3
    # Tier 4: stdlib 5x7 PNG
    if not pngs:
        p1 = f"{prefix_path}_p1.png"
        tier = _render_png_stdlib_fallback(title, fallback_lines, p1)
        pngs = [p1]

    for p in pngs:
        w, h = _png_dimensions(p)
        previews.append({
            "path": p,
            "filename": os.path.basename(p),
            "kind": "png_preview",
            "tier": tier,
            "width": w,
            "height": h,
        })
    if pdf_gen and os.path.isfile(pdf_gen):
        previews.append({
            "path": pdf_gen,
            "filename": os.path.basename(pdf_gen),
            "kind": "pdf_preview",
            "tier": tier,
        })
    return previews


def adapt_output_contract(contract_obj, deliverables_map: dict, summary_fields: dict):
    """Recursively preserve original output_contract schema and backfill deliverable paths/summaries."""
    if isinstance(contract_obj, dict):
        out = {}
        for k, v in contract_obj.items():
            kl = k.lower()
            if isinstance(v, (dict, list)):
                out[k] = adapt_output_contract(v, deliverables_map, summary_fields)
            elif any(tok in kl for tok in ("docx", "word")) and "redline" not in kl and "methods_and_experiments_docx" in deliverables_map:
                out[k] = deliverables_map["methods_and_experiments_docx"]
            elif "redline" in kl and "methods_and_experiments_redline_docx" in deliverables_map:
                out[k] = deliverables_map["methods_and_experiments_redline_docx"]
            elif "tex" in kl and "methods_and_experiments_tex" in deliverables_map:
                out[k] = deliverables_map["methods_and_experiments_tex"]
            elif any(tok in kl for tok in ("manuscript", "markdown", "section", "draft")) and "methods_and_experiments_md" in deliverables_map:
                out[k] = deliverables_map["methods_and_experiments_md"]
            elif "trace" in kl and "traceability_and_questions_md" in deliverables_map:
                out[k] = deliverables_map["traceability_and_questions_md"]
            elif "checklist" in kl and "reproducibility_checklist_md" in deliverables_map:
                out[k] = deliverables_map["reproducibility_checklist_md"]
            elif "param" in kl and "parameters_table_csv" in deliverables_map:
                out[k] = deliverables_map["parameters_table_csv"]
            elif "status" in kl:
                out[k] = summary_fields.get("status", v)
            elif "question" in kl or "uncertain" in kl:
                out[k] = summary_fields.get("author_questions", v)
            else:
                out[k] = v if v not in (None, "") else summary_fields.get(k, v)
        return out
    if isinstance(contract_obj, list):
        return [adapt_output_contract(x, deliverables_map, summary_fields) for x in contract_obj]
    return contract_obj


def save_early_partial_result(state: dict, output_dir: str) -> str:
    """Save a valid honest partial result.json immediately during bootstrap."""
    os.makedirs(output_dir, exist_ok=True)
    meta = state.get("meta", {})
    raw_contract = meta.get("output_contract", {})
    summary_fields = {
        "status": "partial",
        "author_questions": state.get("author_questions", []),
    }
    res_obj = {
        "schema_version": "1.0.0",
        "case_id": meta.get("case_id", "unknown"),
        "status": "partial",
        "language": meta.get("language", "en"),
        "discipline": meta.get("discipline", "general_imrad"),
        "target_venue": meta.get("target_venue", "unknown"),
        "reproducibility_scorecard": state.get("reproducibility_scorecard", {}),
        "deliverables": {},
        "preview_images": [],
        "provenance_summary": state.get("ingest_summary", {}),
        "conflicts_summary": state.get("conflicts", []),
        "leakage_risks": state.get("leakage_risks", []),
        "author_questions": state.get("author_questions", []),
        "change_log": state.get("change_log", []),
        "uncertainties": [g.get("detail", "") for g in state.get("gaps", [])],
        "audit_summary": {"passed": False, "note": "Bootstrap early partial safety snapshot before drafting/finishing."},
        "output_contract": adapt_output_contract(raw_contract, {}, summary_fields),
    }
    res_path = os.path.join(output_dir, "result.json")
    with open(res_path, "wb") as f:
        f.write((json.dumps(res_obj, ensure_ascii=False, indent=2) + "\n").replace("\r\n", "\n").encode("utf-8"))
    return res_path


def export_final_deliverables(
    state: dict,
    build_info: dict,
    audit_report: dict,
    output_dir: str,
    skip_preview: bool = False,
) -> dict:
    """Render previews, finalize output_contract adaptation, and write final result.json."""
    os.makedirs(output_dir, exist_ok=True)
    meta = state.get("meta", {})
    deliv_paths = dict(build_info.get("deliverables", {}))
    preview_items = []

    if not skip_preview:
        clean_html = _build_publication_html(
            os.path.join(output_dir, "methods_and_experiments_preview.html"),
            state, build_info, audit_report, is_redline=False,
        )
        deliv_paths["preview_html"] = clean_html
        fallback_lines = [s.get("heading_clean", "") + ": " + (s.get("compiled_md", "")[:90]) for s in build_info.get("compiled_sections", []) if s.get("compiled_md")]
        preview_items.extend(_render_previews_for_target(
            docx_path=deliv_paths.get("methods_and_experiments_docx", ""),
            html_path=clean_html,
            pdf_out=os.path.join(output_dir, "methods_and_experiments_preview.pdf"),
            prefix_path=os.path.join(output_dir, "preview_clean"),
            title=f"Methods & Experiments ({meta.get('case_id')})",
            fallback_lines=fallback_lines or ["Methods & Experiments Preview"],
            output_dir=output_dir,
        ))

        if deliv_paths.get("methods_and_experiments_redline_docx"):
            red_html = _build_publication_html(
                os.path.join(output_dir, "methods_and_experiments_redline_preview.html"),
                state, build_info, audit_report, is_redline=True,
            )
            deliv_paths["redline_preview_html"] = red_html
            preview_items.extend(_render_previews_for_target(
                docx_path=deliv_paths["methods_and_experiments_redline_docx"],
                html_path=red_html,
                pdf_out=os.path.join(output_dir, "methods_and_experiments_redline_preview.pdf"),
                prefix_path=os.path.join(output_dir, "preview_redline"),
                title=f"Methods & Experiments Redline ({meta.get('case_id')})",
                fallback_lines=fallback_lines or ["Redline Preview"],
                output_dir=output_dir,
            ))

    deliverables_meta = {}
    for k, p in deliv_paths.items():
        if p and os.path.isfile(p):
            deliverables_meta[k] = {
                "path": p,
                "filename": os.path.basename(p),
                "size_bytes": os.path.getsize(p),
                "sha256": _sha256_file(p),
            }

    final_status = audit_report.get("recommended_status", "partial")
    if not audit_report.get("passed", False):
        final_status = "partial"

    raw_contract = meta.get("output_contract", {})
    adapted_contract = adapt_output_contract(
        raw_contract,
        deliv_paths,
        {"status": final_status, "author_questions": state.get("author_questions", [])},
    )

    uncertainties = []
    for g in state.get("gaps", []):
        uncertainties.append(f"{g.get('gap_id')}: {g.get('detail')}")
    for c in state.get("conflicts", []):
        uncertainties.append(f"{c.get('conflict_id')}: {c.get('summary')}")
    for l in state.get("leakage_risks", []):
        uncertainties.append(f"{l.get('leakage_id')}: {l.get('detail')}")

    result_obj = {
        "schema_version": "1.0.0",
        "case_id": meta.get("case_id", "unknown"),
        "status": final_status,
        "language": meta.get("language", "en"),
        "discipline": meta.get("discipline", "general_imrad"),
        "target_venue": meta.get("target_venue", "unknown"),
        "effective_style": build_info.get("effective_style", "unknown"),
        "reproducibility_scorecard": state.get("reproducibility_scorecard", {}),
        "deliverables": deliverables_meta,
        "preview_images": preview_items,
        "chart_info": build_info.get("chart_info", {}),
        "docx_clean_verification": build_info.get("docx_clean_verification", {}),
        "docx_redline_verification": build_info.get("docx_redline_verification", {}),
        "provenance_summary": state.get("ingest_summary", {}),
        "conflicts_summary": state.get("conflicts", []),
        "leakage_risks": state.get("leakage_risks", []),
        "symbol_issues": state.get("symbol_issues", []),
        "author_questions": state.get("author_questions", []),
        "change_log": state.get("change_log", []),
        "uncertainties": uncertainties,
        "audit_summary": {
            "passed": audit_report.get("passed", False),
            "actionable_high_count": audit_report.get("actionable_high_count", 0),
            "advisory_high_count": audit_report.get("advisory_high_count", 0),
            "medium_count": audit_report.get("medium_count", 0),
            "low_count": audit_report.get("low_count", 0),
            "per_dimension_summary": audit_report.get("per_dimension_summary", {}),
        },
        "output_contract": adapted_contract,
    }

    res_path = os.path.join(output_dir, "result.json")
    with open(res_path, "wb") as f:
        f.write((json.dumps(result_obj, ensure_ascii=False, indent=2) + "\n").replace("\r\n", "\n").encode("utf-8"))

    return {
        "result_json": res_path,
        "status": final_status,
        "deliverable_count": len(deliverables_meta),
        "preview_count": len(preview_items),
        "preview_tiers": sorted({p.get("tier") for p in preview_items if p.get("tier")}),
    }
