#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
render_deliverables.py - Dynamic Output Contract Adapter, Editable Multi-Format Exporter,
and 5-Tier Visual Preview Renderer (soffice -> pymupdf -> headless browser -> Pillow -> stdlib PNG).
Top-level imports are strictly restricted to Python standard library.
"""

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
import style_formatter


# ----------------------------------------------------------------------
# 1. Pure Stdlib 5x7 Bitmap Font & PNG Rasterizer (Tier 4 Fallback)
# ----------------------------------------------------------------------

_FONT_5X7 = {
    " ": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
    "!": (0x04, 0x04, 0x04, 0x04, 0x00, 0x00, 0x04),
    "#": (0x0A, 0x0A, 0x1F, 0x0A, 0x1F, 0x0A, 0x0A),
    "%": (0x18, 0x19, 0x02, 0x04, 0x08, 0x13, 0x03),
    "&": (0x0C, 0x12, 0x14, 0x08, 0x15, 0x12, 0x0D),
    "(": (0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02),
    ")": (0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08),
    "+": (0x00, 0x04, 0x04, 0x1F, 0x04, 0x04, 0x00),
    ",": (0x00, 0x00, 0x00, 0x00, 0x00, 0x04, 0x08),
    "-": (0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00),
    ".": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x04),
    "/": (0x01, 0x01, 0x02, 0x04, 0x08, 0x10, 0x10),
    ":": (0x00, 0x04, 0x00, 0x00, 0x00, 0x04, 0x00),
    ";": (0x00, 0x04, 0x00, 0x00, 0x00, 0x04, 0x08),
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
    "A": (0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11),
    "B": (0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E),
    "C": (0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E),
    "D": (0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C),
    "E": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F),
    "F": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10),
    "G": (0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F),
    "H": (0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11),
    "I": (0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "J": (0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0C),
    "K": (0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11),
    "L": (0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F),
    "M": (0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11),
    "N": (0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11),
    "O": (0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    "P": (0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10),
    "Q": (0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D),
    "R": (0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11),
    "S": (0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E),
    "T": (0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04),
    "U": (0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    "V": (0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04),
    "W": (0x11, 0x11, 0x11, 0x15, 0x15, 0x1B, 0x11),
    "X": (0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11),
    "Y": (0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04),
    "Z": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F),
    "a": (0x00, 0x00, 0x0E, 0x01, 0x0F, 0x11, 0x0F),
    "b": (0x10, 0x10, 0x1E, 0x11, 0x11, 0x11, 0x1E),
    "c": (0x00, 0x00, 0x0E, 0x11, 0x10, 0x11, 0x0E),
    "d": (0x01, 0x01, 0x0F, 0x11, 0x11, 0x11, 0x0F),
    "e": (0x00, 0x00, 0x0E, 0x11, 0x1F, 0x10, 0x0E),
    "f": (0x06, 0x09, 0x08, 0x1C, 0x08, 0x08, 0x08),
    "g": (0x00, 0x0F, 0x11, 0x11, 0x0F, 0x01, 0x0E),
    "h": (0x10, 0x10, 0x1E, 0x11, 0x11, 0x11, 0x11),
    "i": (0x04, 0x00, 0x0C, 0x04, 0x04, 0x04, 0x0E),
    "j": (0x02, 0x00, 0x06, 0x02, 0x02, 0x12, 0x0C),
    "k": (0x10, 0x10, 0x12, 0x14, 0x18, 0x14, 0x12),
    "l": (0x0C, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "m": (0x00, 0x00, 0x1A, 0x15, 0x15, 0x11, 0x11),
    "n": (0x00, 0x00, 0x1E, 0x11, 0x11, 0x11, 0x11),
    "o": (0x00, 0x00, 0x0E, 0x11, 0x11, 0x11, 0x0E),
    "p": (0x00, 0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10),
    "q": (0x00, 0x0F, 0x11, 0x11, 0x0F, 0x01, 0x01),
    "r": (0x00, 0x00, 0x16, 0x19, 0x10, 0x10, 0x10),
    "s": (0x00, 0x00, 0x0F, 0x10, 0x0E, 0x01, 0x1E),
    "t": (0x08, 0x08, 0x1C, 0x08, 0x08, 0x09, 0x06),
    "u": (0x00, 0x00, 0x11, 0x11, 0x11, 0x13, 0x0D),
    "v": (0x00, 0x00, 0x11, 0x11, 0x11, 0x0A, 0x04),
    "w": (0x00, 0x00, 0x11, 0x11, 0x15, 0x15, 0x0A),
    "x": (0x00, 0x00, 0x11, 0x0A, 0x04, 0x0A, 0x11),
    "y": (0x00, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C),
    "z": (0x00, 0x00, 0x1F, 0x02, 0x04, 0x08, 0x1F),
}


def _ascii_label(txt: str, max_len: int = 100) -> str:
    s = re.sub(r"\s+", " ", str(txt or "")).strip()
    out = []
    for ch in s:
        if ch in _FONT_5X7:
            out.append(ch)
        elif ord(ch) < 128:
            out.append(" ")
        else:
            out.append("*")
    res = "".join(out)
    return res[: max_len - 2] + ".." if len(res) > max_len else res


def _render_png_stdlib(title: str, lines: list[str], png_path: str) -> str:
    w, h = 1100, 760
    buf = bytearray([255]) * (w * h * 3)

    def fill_rect(x0, y0, x1, y1, rgb):
        rx0, rx1 = max(0, min(w, int(x0))), max(0, min(w, int(x1)))
        ry0, ry1 = max(0, min(h, int(y0))), max(0, min(h, int(y1)))
        if rx1 <= rx0 or ry1 <= ry0:
            return
        row_bytes = bytes(rgb) * (rx1 - rx0)
        stride = w * 3
        for y in range(ry0, ry1):
            off = y * stride + rx0 * 3
            buf[off : off + len(row_bytes)] = row_bytes

    def draw_text(x, y, text, rgb, scale=1):
        clean = _ascii_label(text, 150)
        sx, sy = int(x), int(y)
        adv = 6 * scale
        for ch in clean:
            glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
            for r_idx, row_bits in enumerate(glyph):
                for c_idx in range(5):
                    if (row_bits >> (4 - c_idx)) & 1:
                        fill_rect(sx + c_idx * scale, sy + r_idx * scale, sx + (c_idx + 1) * scale, sy + (r_idx + 1) * scale, rgb)
            sx += adv

    fill_rect(0, 0, w, 68, (241, 245, 249))
    fill_rect(0, 68, w, 70, (203, 213, 225))
    draw_text(24, 18, title, (15, 23, 42), scale=2)
    y = 92
    for ln in lines[:24]:
        if y > h - 30:
            break
        draw_text(24, y, ln, (30, 41, 59), scale=1)
        y += 24

    def _chunk(ctype, cdata):
        body = ctype + cdata
        return struct.pack("!I", len(cdata)) + body + struct.pack("!I", zlib.crc32(body) & 0xFFFFFFFF)

    stride = w * 3
    raw_scan = bytearray()
    for ry in range(h):
        raw_scan.append(0)
        raw_scan.extend(buf[ry * stride : (ry + 1) * stride])
    ihdr = struct.pack("!IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw_scan), level=6)) + _chunk(b"IEND", b"")
    with open(png_path, "wb") as f:
        f.write(png_bytes)
    return "tier4_stdlib_png"


def _find_cjk_ttf():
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


def _render_png_headless_browser(html_path: str, png_path: str):
    """Tier 2.5: Headless Edge/Chrome screenshot of styled HTML preview."""
    if not os.path.isfile(html_path):
        return None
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
    abs_html = os.path.abspath(html_path).replace("\\", "/")
    file_uri = f"file:///{abs_html.lstrip('/')}"
    for b_exe in browsers[:2]:
        try:
            subprocess.run(
                [b_exe, "--headless", "--disable-gpu", "--no-sandbox", f"--screenshot={os.path.abspath(png_path)}", "--window-size=1280,960", file_uri],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15, check=True,
            )
            if os.path.isfile(png_path) and os.path.getsize(png_path) > 0:
                return "tier2_5_headless_browser"
        except Exception:
            continue
    return None


def _render_png_pillow(title: str, lines: list[str], png_path: str):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return None
    try:
        w, h = 1100, 760
        img = Image.new("RGB", (w, h), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font_path = _find_cjk_ttf()
        font_hdr = ImageFont.truetype(font_path, 18) if font_path else ImageFont.load_default()
        font_body = ImageFont.truetype(font_path, 13) if font_path else ImageFont.load_default()
        draw.rectangle([0, 0, w, 64], fill=(241, 245, 249))
        draw.text((24, 18), title, fill=(15, 23, 42), font=font_hdr)
        y = 84
        for ln in lines[:26]:
            if y > h - 30:
                break
            draw.text((24, y), ln[:120], fill=(30, 41, 59), font=font_body)
            y += 24
        img.save(png_path, format="PNG")
        if os.path.isfile(png_path) and os.path.getsize(png_path) > 0:
            return "tier3_pillow_rasterizer"
    except Exception:
        return None
    return None


def _build_preview_html(out_html: str, title: str, synced_text: str, formatted_refs: list[str], change_records: list[dict], audit_report: dict, is_redline: bool = False):
    bib_hdr_re = re.compile(r"^(?:#{1,4}\s*)?(?:\d+(?:\.\d+)*\.?\s+)?(?:References?|Bibliography|Works\s+Cited|参考文献)\s*$", re.I)
    body_lines = []
    for ln in (synced_text or "").splitlines():
        if bib_hdr_re.match(ln.strip()):
            break
        body_lines.append(ln)
    body_only = "\n".join(body_lines).strip()
    sup_html = html.escape(body_only[:4500])
    sup_html = re.sub(r"(?<![A-Za-z0-9_])(\[[1-9]\d*(?:[-–,]\s*[1-9]\d*)*\])", r"<sup>\1</sup>", sup_html)
    sup_html = sup_html.replace("\n", "<br>\n")

    refs_html = "".join(f'<p class="ref-item">{html.escape(r)}</p>' for r in (formatted_refs or []))
    chg_rows = "".join(
        f"<tr><td>{html.escape(c.get('change_id',''))}</td><td>{html.escape(c.get('op',''))}</td>"
        f"<td>{html.escape(c.get('zone',''))}</td>"
        f"<td><del>{html.escape(c.get('before_snippet',''))}</del></td>"
        f"<td><ins>{html.escape(c.get('after_snippet',''))}</ins></td>"
        f"<td>{html.escape(c.get('reason',''))}</td></tr>"
        for c in (change_records or [])[:25]
    )
    red_sec = (
        f"<h3>Citation Track Changes</h3><table><thead><tr><th>ID</th><th>Op</th><th>Zone</th><th>Before</th><th>After</th><th>Reason</th></tr></thead><tbody>{chg_rows}</tbody></table>"
        if is_redline
        else ""
    )
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>
  body {{ font-family: "Microsoft YaHei", "Noto Sans CJK SC", "Segoe UI", sans-serif; margin: 28px; color: #0f172a; background: #ffffff; line-height: 1.65; }}
  .hdr {{ background: #f1f5f9; border: 1px solid #cbd5e1; border-radius: 8px; padding: 14px 18px; margin-bottom: 18px; }}
  sup {{ color: #1d4ed8; font-weight: 600; font-size: 0.78em; }}
  .ref-item {{ padding-left: 2em; text-indent: -2em; margin: 4px 0; font-size: 13px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 14px; font-size: 12px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #f8fafc; }}
  del {{ background: #fee2e2; color: #991b1b; padding: 1px 3px; }}
  ins {{ background: #dcfce7; color: #166534; text-decoration: none; padding: 1px 3px; }}
</style>
</head>
<body>
  <div class="hdr">
    <h2>{html.escape(title)}</h2>
    <div>Style: <code>{html.escape(str(audit_report.get('target_style')))}</code> | Overall Audit: <strong>{audit_report.get('overall_audit_score')}/100</strong> | Actionable HIGH: <strong>{audit_report.get('actionable_high_count')}</strong> | Advisory HIGH: <strong>{audit_report.get('advisory_high_count')}</strong></div>
  </div>
  {red_sec}
  <div class="body-sec">{sup_html}</div>
  <h3>References</h3>
  {refs_html}
</body>
</html>
"""
    with open(out_html, "w", encoding="utf-8", newline="\n") as f:
        f.write(doc)


def _render_visual_previews(preview_dir: str, clean_docx: str, redline_docx: str, workspace_summary: dict, force_tier: str | None = None) -> tuple[str, list[str]]:
    """5-tier visual preview renderer returning (preview_tier_used, relative_preview_files)."""
    os.makedirs(preview_dir, exist_ok=True)
    clean_html = os.path.join(preview_dir, "manuscript_clean_preview.html")
    red_html = os.path.join(preview_dir, "manuscript_redline_preview.html")
    _build_preview_html(
        clean_html,
        "Synced Clean Manuscript Preview",
        workspace_summary.get("synced_text", ""),
        workspace_summary.get("formatted_bibliography", []),
        workspace_summary.get("change_records", []),
        workspace_summary.get("audit_report", {}),
        is_redline=False,
    )
    _build_preview_html(
        red_html,
        "Citation Redline & Audit Preview",
        workspace_summary.get("synced_text", ""),
        workspace_summary.get("formatted_bibliography", []),
        workspace_summary.get("change_records", []),
        workspace_summary.get("audit_report", {}),
        is_redline=True,
    )

    clean_png = os.path.join(preview_dir, "manuscript_clean_p1.png")
    red_png = os.path.join(preview_dir, "manuscript_redline_p1.png")
    clean_pdf = os.path.join(preview_dir, "manuscript_clean.pdf")
    red_pdf = os.path.join(preview_dir, "manuscript_redline.pdf")
    created = []

    # Tier 1: LibreOffice + PyMuPDF
    if force_tier in (None, "tier1"):
        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if soffice and os.path.isfile(clean_docx) and os.path.isfile(redline_docx):
            try:
                for dx, pdf_dst, prefix in ((clean_docx, clean_pdf, "manuscript_clean"), (redline_docx, red_pdf, "manuscript_redline")):
                    subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", preview_dir, dx], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
                    lo_pdf = os.path.join(preview_dir, os.path.splitext(os.path.basename(dx))[0] + ".pdf")
                    if os.path.isfile(lo_pdf) and lo_pdf != pdf_dst:
                        shutil.move(lo_pdf, pdf_dst)
                    import pymupdf
                    doc = pymupdf.open(pdf_dst)
                    created.append(f"preview/{os.path.basename(pdf_dst)}")
                    for pi in range(min(2, len(doc))):
                        pix = doc[pi].get_pixmap(dpi=160, alpha=False)
                        p_fn = f"{prefix}_p{pi + 1}.png"
                        pix.save(os.path.join(preview_dir, p_fn))
                        created.append(f"preview/{p_fn}")
                    doc.close()
                if any(p.endswith(".png") for p in created):
                    return "tier1_libreoffice_pymupdf", created
            except Exception:
                created = []

    # Tier 2.5: Headless Browser HTML -> PNG (preferred over Tier 2 when available for CJK/superscript/redline fidelity)
    if force_tier in (None, "tier2_5"):
        t1 = _render_png_headless_browser(clean_html, clean_png)
        t2 = _render_png_headless_browser(red_html, red_png)
        if t1 and t2:
            return "tier2_5_headless_browser", ["preview/manuscript_clean_p1.png", "preview/manuscript_redline_p1.png"]

    # Tier 2: PyMuPDF direct typesetting
    if force_tier in (None, "tier2"):
        try:
            import pymupdf
            for pdf_dst, prefix, hdr, body_lines in (
                (
                    clean_pdf,
                    "manuscript_clean",
                    f"Clean Citation Preview | Style: {workspace_summary.get('target_style')}",
                    (workspace_summary.get("synced_text", "")[:2200].splitlines() + ["", "References:"] + (workspace_summary.get("formatted_bibliography") or [])[:8]),
                ),
                (
                    red_pdf,
                    "manuscript_redline",
                    f"Redline Citation Preview | Changes: {len(workspace_summary.get('change_records') or [])}",
                    [f"{c.get('change_id')} [{c.get('op')}] {c.get('before_snippet')} -> {c.get('after_snippet')}" for c in (workspace_summary.get("change_records") or [])[:16]]
                    or ["No citation changes recorded."],
                ),
            ):
                doc = pymupdf.open()
                pw, ph = 595, 842
                page = doc.new_page(width=pw, height=ph)
                has_cjk = any(re.search(r"[\u4e00-\u9fff]", ln) for ln in body_lines)
                fname = "china-s" if has_cjk else "helv"
                page.draw_rect(pymupdf.Rect(36, 36, pw - 36, 76), color=(0.8, 0.85, 0.9), fill=(0.95, 0.97, 0.99))
                page.insert_text((46, 60), hdr[:95], fontsize=11, fontname=fname, color=(0.06, 0.12, 0.25))
                y = 96
                for ln in body_lines:
                    if y > ph - 48:
                        if len(doc) >= 2:
                            break
                        page = doc.new_page(width=pw, height=ph)
                        y = 44
                    rect = pymupdf.Rect(40, y, pw - 40, y + 26)
                    page.insert_textbox(rect, str(ln)[:160], fontsize=8.5, fontname=fname, color=(0.1, 0.15, 0.22))
                    y += 22
                doc.save(pdf_dst)
                created.append(f"preview/{os.path.basename(pdf_dst)}")
                for pi in range(min(2, len(doc))):
                    pix = doc[pi].get_pixmap(dpi=150, alpha=False)
                    p_fn = f"{prefix}_p{pi + 1}.png"
                    pix.save(os.path.join(preview_dir, p_fn))
                    created.append(f"preview/{p_fn}")
                doc.close()
            if any(p.endswith(".png") for p in created):
                return "tier2_pymupdf_typeset", created
        except Exception:
            created = []

    # Tier 3: Pillow CJK rasterizer
    clean_lines = workspace_summary.get("synced_text", "").splitlines()[:12] + (workspace_summary.get("formatted_bibliography") or [])[:6]
    red_lines = [f"{c.get('change_id')} [{c.get('op')}] {c.get('before_snippet')} -> {c.get('after_snippet')}" for c in (workspace_summary.get("change_records") or [])[:16]]
    if force_tier in (None, "tier3"):
        p1 = _render_png_pillow("Clean Citation Preview", clean_lines, clean_png)
        p2 = _render_png_pillow("Redline Citation Preview", red_lines or ["No changes"], red_png)
        if p1 and p2:
            return "tier3_pillow_rasterizer", ["preview/manuscript_clean_p1.png", "preview/manuscript_redline_p1.png"]

    # Tier 4: Pure stdlib PNG
    _render_png_stdlib("Clean Citation Preview", clean_lines, clean_png)
    _render_png_stdlib("Redline Citation Preview", red_lines or ["No changes"], red_png)
    return "tier4_stdlib_png", ["preview/manuscript_clean_p1.png", "preview/manuscript_redline_p1.png"]


# ----------------------------------------------------------------------
# 2. Dynamic output_contract Adapter & Full Deliverable Writer
# ----------------------------------------------------------------------

def adapt_output_contract(contract_tpl, payload_values: dict):
    """
    Preserve original output_contract schema and non-empty values while recursively
    filling semantic keys and empty {}/[]/"" placeholders.
    """
    if not isinstance(contract_tpl, dict):
        return contract_tpl

    # Handle JSON Schema style {"type": "object", "required": [...], "properties": {...}}
    if "properties" in contract_tpl and isinstance(contract_tpl.get("properties"), dict) and "required" in contract_tpl:
        out = {}
        for k, spec in contract_tpl["properties"].items():
            kl = k.lower()
            if kl in payload_values:
                out[k] = payload_values[kl]
            elif isinstance(spec, dict) and spec.get("type") == "object" and isinstance(spec.get("properties"), dict):
                out[k] = adapt_output_contract(spec, payload_values)
            elif isinstance(spec, dict) and spec.get("type") == "array":
                out[k] = payload_values.get(kl, [])
            elif isinstance(spec, dict) and spec.get("type") == "object":
                out[k] = payload_values.get(kl, {})
            else:
                out[k] = payload_values.get(kl, "")
        for req_k in (contract_tpl.get("required") or []):
            if req_k not in out:
                out[req_k] = payload_values.get(req_k.lower(), "")
        return out

    # Handle {"required_fields": [...]} descriptor style
    if "required_fields" in contract_tpl and isinstance(contract_tpl.get("required_fields"), list):
        out = {}
        for rk in contract_tpl["required_fields"]:
            rkl = str(rk).lower()
            out[rk] = payload_values.get(rkl, payload_values.get(rk, ""))
        return out

    out = {}
    for k, v in contract_tpl.items():
        kl = k.lower()
        if kl == "case_id":
            out[k] = v if (isinstance(v, str) and v.strip()) else payload_values.get("case_id", "")
        elif kl in ("deliverables", "deliverables_manifest"):
            dmap = payload_values.get("deliverables_manifest", {})
            if isinstance(v, list):
                out[k] = list(dmap.get("files", []))
            elif isinstance(v, str):
                out[k] = ", ".join(dmap.get("files", [])) if not v.strip() else v
            elif isinstance(v, dict) and len(v) > 0:
                out[k] = {**dmap, **v}
            else:
                out[k] = dmap
        elif kl in ("audit_summary", "audit_report"):
            asum = payload_values.get("audit_summary", {})
            if isinstance(v, str):
                out[k] = json.dumps(asum, ensure_ascii=False) if not v.strip() else v
            elif isinstance(v, dict) and len(v) > 0:
                out[k] = adapt_output_contract(v, payload_values)
            else:
                out[k] = asum
        elif kl in ("human_confirmation_items", "needs_human_confirmation", "manual_review_items"):
            mri = payload_values.get("manual_review_items", [])
            if isinstance(v, dict) and len(v) == 0:
                out[k] = {"items": mri}
            elif isinstance(v, str):
                out[k] = json.dumps(mri, ensure_ascii=False) if not v.strip() else v
            else:
                out[k] = mri
        elif kl in payload_values and (not isinstance(v, dict) or len(v) == 0):
            if isinstance(v, str) and v.strip() and v not in ("string", "object", "list", "array"):
                out[k] = v
            elif isinstance(v, list) and len(v) > 0:
                out[k] = v
            else:
                out[k] = payload_values[kl]
        elif isinstance(v, dict):
            out[k] = adapt_output_contract(v, payload_values)
        elif ("edit_log" in kl or "change" in kl or "revision" in kl) and isinstance(v, list):
            out[k] = payload_values.get("change_records", [])
        elif "uncertain" in kl and isinstance(v, list):
            out[k] = payload_values.get("uncertainty", [])
        elif "source" in kl and isinstance(v, list):
            out[k] = payload_values.get("source_snapshots", [])
        elif "status" in kl and isinstance(v, (str, type(None))):
            out[k] = payload_values.get("status", "partial")
        else:
            out[k] = v
    return out


def _render_audit_report_md(out_path: str, payload: dict):
    audit = payload.get("audit_summary") or {}
    dedup = payload.get("dedup_summary") or {}
    lines = [
        f"# 参考文献与引用管理全链路核验报告（{payload.get('case_id', '')}）",
        "",
        f"- **最终状态 (`status`)**：`{payload.get('status')}`",
        f"- **目标引文规范**：`{payload.get('target_style')}`",
        f"- **综合审计分**：`{audit.get('overall_audit_score', 'N/A')}/100` | `actionable_high`: `{audit.get('actionable_high_count', 0)}` | `advisory_high`: `{audit.get('advisory_high_count', 0)}`",
        "",
        "## 1. 输入溯源快照（SHA-256）",
        "",
        "| 文件名 | 角色 | 格式 | 字节数 | SHA-256 (前16位) |",
        "|-|-|-|-|-|",
    ]
    for s in (payload.get("source_snapshots") or []):
        lines.append(f"| `{s.get('rel_path')}` | `{s.get('role')}` | `{s.get('detected_format')}` | {s.get('size_bytes')} | `{str(s.get('sha256',''))[:16]}` |")

    lines.extend(["", "## 2. 去重合并与冲突账本", ""])
    mgs = dedup.get("merge_groups") or []
    if mgs:
        for mg in mgs:
            reasons = ", ".join(r.get("reason", "") for r in mg.get("reasons", []))
            lines.append(f"- **{mg.get('canonical_id')}**: 合并记录 `{mg.get('merged_record_ids')}` (键 `{mg.get('merged_cite_keys')}`)，依据：`{reasons}`")
    else:
        lines.append("- 未检出跨库重复条目。")

    cfl = dedup.get("conflict_ledger") or []
    if cfl:
        lines.extend(["", "### 字段冲突仲裁记录", "", "| 条目 | 字段 | 采纳值 | 冲突值 | 仲裁理由 |", "|-|-|-|-|-|"])
        for c in cfl:
            lines.append(f"| `{c.get('canonical_id')}` | `{c.get('field')}` | `{c.get('adopted_value')}` | `{c.get('conflicting_value')}` | {c.get('resolution_reason')} |")

    lines.extend(["", "## 3. 旧编号 -> 新编号 / 引用同步变更", ""])
    omap = payload.get("old_to_new_number_map") or {}
    if omap:
        lines.append(f"- **旧→新编号映射**：`{json.dumps(omap, ensure_ascii=False)}`")
    for chg in (payload.get("change_records") or [])[:40]:
        lines.append(f"- `{chg.get('change_id')}` [{chg.get('op')}/{chg.get('zone')}]: `{chg.get('before_snippet')}` → `{chg.get('after_snippet')}` ({chg.get('reason')})")

    lines.extend(["", "## 4. 逐句论断—来源核验矩阵", ""])
    cem = payload.get("claim_evidence_matrix") or []
    if cem:
        lines.extend(["| 行号 | 文献 ID | 判定 (`verdict`) | 得分 | 缺失数值 | 理由 |", "|-|-|-|-|-|-|"])
        for row in cem:
            lines.append(f"| {row.get('line')} | `{row.get('canonical_id')}` | `{row.get('verdict')}` | {row.get('score')} | `{row.get('missing_numeric_facts')}` | {row.get('rationale')} |")
    else:
        lines.append("- 当前无带引文论断句或尚未关联源文摘要。")

    lines.extend(["", "## 5. 离线 DOI / 元数据审计与人工确认项", ""])
    mri = payload.get("manual_review_items") or []
    if mri:
        for item in mri:
            lines.append(f"- **[{item.get('code')}]** (`{item.get('target_id')}`): {item.get('detail')}")
    else:
        lines.append("- 无高危人工确认项。")

    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def _split_pipe_cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _latex_to_docx_markdown(text: str, cite_key_num_map: dict[str, int] | None = None) -> tuple[str, str]:
    """Convert synced LaTeX source into clean Markdown-structured text for readable auxiliary DOCX."""
    key_map = cite_key_num_map or {}
    inferred_title = ""
    m_title = re.search(r"\\title\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", text or "")
    if m_title:
        inferred_title = m_title.group(1).strip()

    cleaned = re.sub(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", "", text or "", flags=re.S)
    cleaned = re.sub(r"\\cite[pt]?\*?(?:\[[^\]]*\])*\{([^}]+)\}", lambda m: _format_latex_cite_for_docx(m.group(1), key_map), cleaned)

    out_lines = []
    for raw_ln in cleaned.splitlines():
        s = raw_ln.strip()
        if not s or s.startswith("%"):
            out_lines.append("")
            continue
        if re.match(r"^\\(?:documentclass|usepackage|maketitle|begin\{document\}|end\{document\}|bibliographystyle|bibliography|centering|label)\b", s):
            continue
        if re.match(r"^\\(?:begin|end)\{(?:figure|table)\*?\}", s):
            continue
        m_sec = re.match(r"^\\(sub)*section\*?\{(.+)\}$", s)
        if m_sec:
            lvl = 2 if not m_sec.group(1) else 3
            out_lines.append("#" * lvl + " " + _clean_latex_inline(m_sec.group(2).strip()))
            continue
        m_tit = re.match(r"^\\title\{(.+)\}$", s)
        if m_tit:
            continue
        m_cap = re.match(r"^\\caption\{(.+)\}$", s)
        if m_cap:
            out_lines.append(f"**Figure Caption:** {_clean_latex_inline(m_cap.group(1).strip())}")
            continue
        out_lines.append(_clean_latex_inline(s))
    return "\n".join(out_lines), inferred_title


def _format_latex_cite_for_docx(keys_str: str, key_map: dict[str, int]) -> str:
    nums = []
    for k in keys_str.split(","):
        ks = k.strip()
        if ks in key_map:
            nums.append(str(key_map[ks]))
        else:
            nums.append(ks)
    return "[" + ", ".join(nums) + "]" if nums else ""


def _clean_latex_inline(s: str) -> str:
    out = s
    for _ in range(3):
        out = re.sub(r"\\textbf\{([^{}]*)\}", r"**\1**", out)
        out = re.sub(r"\\(?:emph|textit)\{([^{}]*)\}", r"*\1*", out)
        out = re.sub(r"\\texttt\{([^{}]*)\}", r"\1", out)
    out = out.replace("~", " ").replace("\\&", "&").replace("\\%", "%")
    out = re.sub(r"\\label\{[^{}]*\}", "", out)
    return out.strip()


def _extract_docx_sections_and_footnotes(
    synced_text: str,
    fmt: str = "markdown",
    docx_title: str = "",
    cite_key_num_map: dict[str, int] | None = None,
) -> tuple[list[dict], list[dict], str]:
    """Convert synced text into structured DOCX sections (with tables, headings, no duplicate title) and footnotes."""
    work_text = synced_text or ""
    final_title = (docx_title or "").strip()
    if fmt == "latex":
        work_text, latex_title = _latex_to_docx_markdown(work_text, cite_key_num_map=cite_key_num_map)
        if latex_title and (not final_title or "_" in final_title or final_title.startswith("ab_case_")):
            final_title = latex_title

    lines = work_text.splitlines()
    bib_re = re.compile(r"^(?:#{1,4}\s*)?(?:\d+(?:\.\d+)*\.?\s+)?(?:References?|Bibliography|Works\s+Cited|参考文献)\s*$", re.I)
    fn_def_re = re.compile(r"^\[\^([A-Za-z0-9_-]+)\]\s*:\s*(.+)$")
    tbl_sep_re = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")

    # Pass 1: strip bibliography section & harvest footnote definitions
    body_lines = []
    footnotes = []
    seen_fn_ids = set()
    for ln in lines:
        s = ln.strip()
        if bib_re.match(s):
            break
        m_fn = fn_def_re.match(s)
        if m_fn:
            fid = m_fn.group(1).strip()
            ftxt = m_fn.group(2).strip()
            if fid not in seen_fn_ids:
                seen_fn_ids.add(fid)
                footnotes.append({"id": fid, "text": ftxt})
            continue
        body_lines.append(ln)

    # Pass 2: build sections, tables, and deduplicate leading title
    sections = []
    cur = {"heading": "", "level": 1, "paragraphs": [], "tables": []}
    buf = []
    skipped_first_title = False
    i = 0
    n = len(body_lines)

    def flush_buf():
        nonlocal buf
        if buf:
            cur["paragraphs"].append(" ".join(buf))
            buf = []

    while i < n:
        s = body_lines[i].strip()
        m_h = re.match(r"^(#{1,3})\s+(.+)$", s)
        if m_h:
            flush_buf()
            h_txt = m_h.group(2).strip()
            h_lvl = len(m_h.group(1))
            # Avoid duplicating the document title block as Heading1 right below Title
            if not skipped_first_title and not cur["heading"] and not cur["paragraphs"] and not cur["tables"] and not sections:
                if not final_title or final_title.startswith("ab_case_") or h_txt.lower() == final_title.lower():
                    if not final_title or final_title.startswith("ab_case_"):
                        final_title = h_txt
                    skipped_first_title = True
                    i += 1
                    continue
            if cur["heading"] or cur["paragraphs"] or cur["tables"]:
                sections.append(cur)
            cur = {"heading": h_txt, "level": h_lvl, "paragraphs": [], "tables": []}
            i += 1
            continue

        # Detect pipe tables (either standard Markdown with |---| separator, or >=2 consecutive aligned pipe rows)
        if "|" in s and len(_split_pipe_cells(s)) >= 2:
            j = i
            pipe_block = []
            while j < n:
                sj = body_lines[j].strip()
                if "|" in sj and len(_split_pipe_cells(sj)) >= 2:
                    pipe_block.append(sj)
                    j += 1
                else:
                    break
            has_sep = len(pipe_block) >= 2 and bool(tbl_sep_re.match(pipe_block[1]))
            col_cnt = len(_split_pipe_cells(pipe_block[0]))
            same_cols = len(pipe_block) >= 2 and all(
                tbl_sep_re.match(r) or len(_split_pipe_cells(r)) == col_cnt for r in pipe_block
            )
            if has_sep or same_cols:
                flush_buf()
                headers = _split_pipe_cells(pipe_block[0])
                data_start = 2 if has_sep else 1
                rows = [_split_pipe_cells(r) for r in pipe_block[data_start:] if not tbl_sep_re.match(r)]
                cur["tables"].append({"headers": headers, "rows": rows})
                i = j
                continue

        if not s:
            flush_buf()
        else:
            buf.append(s)
        i += 1

    flush_buf()
    if cur["heading"] or cur["paragraphs"] or cur["tables"]:
        sections.append(cur)
    return sections, footnotes, final_title


def _text_to_sections_for_docx(synced_text: str) -> list[dict]:
    """Convert synced markdown/plain text into clean section blocks (excluding trailing bibliography)."""
    sections, _footnotes, _title = _extract_docx_sections_and_footnotes(synced_text)
    return sections


def _extract_orig_bib_lines_for_redline(raw_text: str) -> list[str]:
    bib_re = re.compile(r"^(?:#{1,4}\s*)?(?:\d+(?:\.\d+)*\.?\s+)?(?:References?|Bibliography|Works\s+Cited|参考文献)\s*$", re.I)
    lines = (raw_text or "").splitlines()
    in_bib = False
    out = []
    for ln in lines:
        s = ln.strip()
        if bib_re.match(s):
            in_bib = True
            continue
        if in_bib and s:
            out.append(s)
    return out


def render_all_deliverables(
    workspace: dict,
    out_dir: str,
    status_override: str | None = None,
    skip_preview: bool = False,
    force_preview_tier: str | None = None,
) -> dict:
    """Render full editable + verifiable deliverable suite and result.json to out_dir."""
    os.makedirs(out_dir, exist_ok=True)
    case_id = workspace.get("case_id", "unknown")
    case_data = workspace.get("case_data") or {}
    target_style = workspace.get("target_style", "gbt7714_numeric")
    sync_res = workspace.get("sync_result") or {}
    dedup_res = workspace.get("dedup_result") or {}
    audit_res = workspace.get("audit_result") or {}
    canon_recs = workspace.get("canonical_records") or []
    synced_text = sync_res.get("updated_text") or workspace.get("manuscript", {}).get("text", "")
    fmt = sync_res.get("format") or workspace.get("manuscript", {}).get("format", "markdown")

    # Determine honest status
    if status_override:
        status = status_override
    elif workspace.get("blocked"):
        status = "blocked"
    elif audit_res.get("actionable_high_count", 0) > 0:
        status = "partial"
    else:
        status = "completed"

    # 1. Editable manuscript in original format
    ext = ".tex" if fmt == "latex" else (".txt" if fmt == "txt" else ".md")
    synced_name = f"manuscript_synced{ext}"
    with open(os.path.join(out_dir, synced_name), "w", encoding="utf-8", newline="\n") as f:
        f.write(synced_text if synced_text.endswith("\n") else synced_text + "\n")

    # 2. Clean & Redline DOCX
    ordered_cids = sync_res.get("ordered_canonical_ids") or []
    rec_map = {r["canonical_id"]: r for r in canon_recs if r.get("canonical_id")}
    cited_recs = [rec_map[c] for c in ordered_cids if c in rec_map] if ordered_cids else canon_recs
    formatted_refs = sync_res.get("formatted_bibliography") or [
        style_formatter.format_bibliography_entry(r, target_style, index=i)
        for i, r in enumerate(cited_recs, 1)
    ]

    cite_key_num_map = {}
    for idx, cid in enumerate(ordered_cids, 1):
        cite_key_num_map[cid] = idx
        rec_c = rec_map.get(cid)
        if rec_c:
            for ck in (rec_c.get("cite_keys") or []):
                cite_key_num_map[ck] = idx
    for k_src, k_dst in (dedup_res.get("key_redirect_map") or {}).items():
        if k_dst in cite_key_num_map:
            cite_key_num_map[k_src] = cite_key_num_map[k_dst]

    clean_docx_path = os.path.join(out_dir, "manuscript_clean.docx")
    redline_docx_path = os.path.join(out_dir, "manuscript_redline.docx")
    docx_style_mode = "numeric_superscript" if target_style in ("gbt7714_numeric", "nature") else target_style
    docx_title = case_data.get("title") or ""

    sections, docx_footnotes, resolved_title = _extract_docx_sections_and_footnotes(
        synced_text, fmt=fmt, docx_title=str(docx_title), cite_key_num_map=cite_key_num_map
    )
    resolved_title = resolved_title or str(case_id)
    if not docx_footnotes:
        docx_meta_fns = ((workspace.get("manuscript") or {}).get("docx_meta") or {}).get("footnotes") or []
        docx_footnotes = [{"id": fn.get("footnote_id"), "text": fn.get("text", "")} for fn in docx_meta_fns if fn.get("text")]

    docx_renderer.write_clean_citation_docx(
        clean_docx_path, resolved_title, sections, formatted_refs, style_mode=docx_style_mode, footnotes=docx_footnotes
    )

    change_paras = []
    for chg in (sync_res.get("change_records") or []):
        change_paras.append({
            "heading": f"{chg.get('change_id', '')} ({chg.get('zone', 'body')})",
            "level": 2,
            "original": chg.get("before_snippet", ""),
            "revised": chg.get("after_snippet", ""),
            "style_mode": docx_style_mode,
        })
    summary_rows = [
        {"ChangeID": c.get("change_id", ""), "Op": c.get("op", ""), "Zone": c.get("zone", ""), "Reason": c.get("reason", "")}
        for c in (sync_res.get("change_records") or [])
    ]
    if not change_paras:
        orig_bib_lines = _extract_orig_bib_lines_for_redline((workspace.get("manuscript") or {}).get("text", ""))
        if orig_bib_lines or formatted_refs:
            max_b = max(len(orig_bib_lines), len(formatted_refs))
            for bi in range(max_b):
                o_line = orig_bib_lines[bi] if bi < len(orig_bib_lines) else ""
                r_line = formatted_refs[bi] if bi < len(formatted_refs) else ""
                if o_line != r_line:
                    change_paras.append({
                        "heading": f"Reference Entry {bi + 1} (bibliography_section)",
                        "level": 2,
                        "original": o_line,
                        "revised": r_line,
                        "style_mode": docx_style_mode,
                        "is_reference_entry": True,
                    })
                    summary_rows.append({
                        "ChangeID": f"REF_{bi + 1:03d}",
                        "Op": "bibliography_sync",
                        "Zone": "bibliography_section",
                        "Reason": f"Reformatted/reordered bibliography entry #{bi + 1} under {target_style}.",
                    })
    if not change_paras:
        change_paras.append({"heading": "Manuscript Snapshot", "level": 2, "original": synced_text[:500], "revised": synced_text[:500]})
    if not summary_rows:
        summary_rows = [{"ChangeID": "NONE", "Op": "none", "Zone": "all", "Reason": "No citation edits required."}]

    docx_renderer.write_redline_citation_docx(redline_docx_path, resolved_title, change_paras, summary_rows)

    # 3. Formatted References & Multi-Format Cleaned Exports
    with open(os.path.join(out_dir, "references_formatted.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(f"# Formatted References ({target_style})\n\n")
        for ln in formatted_refs:
            f.write(ln + "\n")

    bib_export = sync_res.get("updated_bib_text") or style_formatter.export_bibtex(cited_recs)
    with open(os.path.join(out_dir, "references_cleaned.bib"), "w", encoding="utf-8", newline="\n") as f:
        f.write(bib_export)
    with open(os.path.join(out_dir, "references_cleaned.ris"), "w", encoding="utf-8", newline="\n") as f:
        f.write(style_formatter.export_ris(cited_recs))
    with open(os.path.join(out_dir, "references_cleaned.csl.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(style_formatter.export_csl_json(cited_recs))

    # 4. 5-Tier Visual Preview Rendering
    preview_files = []
    preview_tier_used = "skipped"
    if not skip_preview:
        preview_dir = os.path.join(out_dir, "preview")
        preview_tier_used, preview_files = _render_visual_previews(
            preview_dir,
            clean_docx_path,
            redline_docx_path,
            {
                "case_id": case_id,
                "target_style": target_style,
                "synced_text": synced_text,
                "formatted_bibliography": formatted_refs,
                "change_records": sync_res.get("change_records", []),
                "audit_report": audit_res,
            },
            force_tier=force_preview_tier,
        )

    deliverables_list = [
        "result.json",
        synced_name,
        "manuscript_clean.docx",
        "manuscript_redline.docx",
        "references_formatted.md",
        "references_cleaned.bib",
        "references_cleaned.ris",
        "references_cleaned.csl.json",
        "citation_audit_report.md",
    ] + preview_files

    deliverables_manifest = {
        "files": deliverables_list,
        "preview_tier_used": preview_tier_used,
        "preview_files": preview_files,
    }

    uncertainty = list(workspace.get("manual_notes") or [])
    for w in (workspace.get("ingestion_warnings") or []):
        uncertainty.append({"type": "ingestion_warning", "detail": w})
    for mri in (audit_res.get("manual_review_items") or []):
        uncertainty.append({"type": mri.get("code", "advisory_high"), "target_id": mri.get("target_id"), "detail": mri.get("detail")})
    if workspace.get("blocked_reasons"):
        for br in workspace["blocked_reasons"]:
            uncertainty.append({"type": "blocked_reason", "detail": br})

    dedup_summary = {
        "input_record_count": len(workspace.get("parsed_records") or []),
        "canonical_record_count": len(canon_recs),
        "merge_groups": dedup_res.get("merge_groups", []),
        "disambiguation_pairs": dedup_res.get("disambiguation_pairs", []),
        "ambiguous_pairs": dedup_res.get("ambiguous_pairs", []),
        "conflict_ledger": dedup_res.get("conflict_ledger", []),
    }

    payload = {
        "case_id": case_id,
        "status": status,
        "target_style": target_style,
        "source_snapshots": workspace.get("source_snapshots", []),
        "canonical_references": canon_recs,
        "dedup_summary": dedup_summary,
        "old_to_new_number_map": sync_res.get("old_to_new_number_map", {}),
        "change_records": sync_res.get("change_records", []),
        "claim_evidence_matrix": audit_res.get("claim_evidence_matrix", []),
        "audit_summary": {
            "target_style": target_style,
            "overall_audit_score": audit_res.get("overall_audit_score", 0.0),
            "actionable_high_count": audit_res.get("actionable_high_count", 0),
            "advisory_high_count": audit_res.get("advisory_high_count", 0),
            "medium_count": audit_res.get("medium_count", 0),
            "low_count": audit_res.get("low_count", 0),
            "dimension_scores": audit_res.get("dimension_scores", {}),
            "doi_audit_records": audit_res.get("doi_audit_records", []),
        },
        "uncertainty": uncertainty,
        "manual_review_items": audit_res.get("manual_review_items", []),
        "deliverables_manifest": deliverables_manifest,
        # Semantic aliases for dynamic output_contract compatibility
        "sources": workspace.get("source_snapshots", []),
        "references": formatted_refs,
        "synced_manuscript": synced_text,
    }

    _render_audit_report_md(os.path.join(out_dir, "citation_audit_report.md"), payload)

    contract = case_data.get("output_contract")
    if isinstance(contract, dict) and contract:
        adapted = adapt_output_contract(contract, payload)
        # Ensure all top-level required payload fields also appear cleanly
        final_result = {**payload, **adapted}
        # Remove internal convenience duplicates not part of core result unless requested by contract
        for alias_k in ("sources", "references", "synced_manuscript"):
            if alias_k not in contract and alias_k not in (contract.get("required_fields") or []):
                final_result.pop(alias_k, None)
    else:
        final_result = dict(payload)
        for alias_k in ("sources", "references", "synced_manuscript"):
            final_result.pop(alias_k, None)

    result_path = os.path.join(out_dir, "result.json")
    with open(result_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(final_result, f, ensure_ascii=False, indent=2)
        f.write("\n")

    return {
        "status": status,
        "result_path": result_path,
        "deliverables_manifest": deliverables_manifest,
    }


def _build_intro_rw_preview_html(
    out_html: str,
    title: str,
    sections: list,
    comparison_table: dict | None,
    references: list[str],
    audit_summary: dict,
    is_trace_view: bool = False,
    footnotes: list | None = None,
):
    fn_num_map = {}
    fn_items = []
    for idx, fn in enumerate(footnotes or [], 1):
        if isinstance(fn, dict):
            fid = str(fn.get("id") or fn.get("fn_id") or f"fn{idx}")
            ftext = str(fn.get("text") or "").strip()
        else:
            fid = f"fn{idx}"
            ftext = str(fn).strip()
        fn_num_map[fid] = idx
        if ftext:
            fn_items.append((idx, fid, ftext))

    def _format_preview_text(raw_text: str) -> str:
        escaped = html.escape(raw_text)
        escaped = re.sub(
            r"(?<![A-Za-z0-9_])(\[[1-9]\d*(?:[-–,]\s*[1-9]\d*)*\])",
            r"<sup>\1</sup>",
            escaped,
        )

        def _fn_repl(m):
            fid = m.group(1)
            if fid in fn_num_map:
                lbl = str(fn_num_map[fid])
            else:
                dm = re.search(r"(\d+)$", fid)
                lbl = dm.group(1) if dm else fid
            return f'<sup class="fn-ref">[fn:{html.escape(lbl)}]</sup>' if not is_trace_view else f'<sup class="fn-ref">[{html.escape(lbl)}]</sup>'

        escaped = re.sub(r"\[fn:([A-Za-z0-9_-]+)\]", _fn_repl, escaped)
        escaped = re.sub(r"\[\^([A-Za-z0-9_-]+)\](?!:)", _fn_repl, escaped)
        return escaped

    sec_html_parts = []
    for sec in (sections or []):
        h = (sec.get("heading") or "").strip() if isinstance(sec, dict) else ""
        lvl = int(sec.get("level") or 1) if isinstance(sec, dict) else 1
        if h:
            tag = "h2" if lvl <= 1 else "h3"
            sec_html_parts.append(f"<{tag}>{html.escape(h)}</{tag}>")
        paras = (sec.get("paragraphs") or []) if isinstance(sec, dict) else [sec]
        for p in paras:
            pt = str(p.get("text") if isinstance(p, dict) else p).strip()
            if pt:
                sec_html_parts.append(f"<p>{_format_preview_text(pt)}</p>")
            if is_trace_view and isinstance(p, dict):
                anns = []
                for ak in ("annotations", "source_anchors", "anchors", "boundary_notes"):
                    val = p.get(ak)
                    if isinstance(val, list):
                        anns.extend(str(x) for x in val if x)
                    elif isinstance(val, str) and val.strip():
                        anns.append(val.strip())
                if anns:
                    sec_html_parts.append(f'<div class="trace-note">{html.escape(" | ".join(anns))}</div>')

    tbl_html = ""
    if comparison_table and comparison_table.get("headers"):
        ths = "".join(f"<th>{html.escape(str(h))}</th>" for h in comparison_table["headers"])
        rows = comparison_table.get("rows") or []
        trs = []
        for idx, r in enumerate(rows):
            cls = ' class="this-work"' if (comparison_table.get("highlight_last_row", True) and idx == len(rows) - 1) else ""
            tds = "".join(f"<td>{html.escape(str(c))}</td>" for c in r)
            trs.append(f"<tr{cls}>{tds}</tr>")
        cap = html.escape(comparison_table.get("caption") or "Comparison of Related Work")
        tbl_html = f"<h3>{cap}</h3><table><thead><tr>{ths}</tr></thead><tbody>{''.join(trs)}</tbody></table>"

    fn_html = ""
    if is_trace_view and fn_items:
        fn_rows = "".join(
            f'<p class="fn-item"><sup class="fn-ref">[{idx}]</sup> {html.escape(ftext)}</p>'
            for idx, _fid, ftext in fn_items[:40]
        )
        fn_html = f'<div class="footnotes-sec"><h3>Source Footnotes</h3>{fn_rows}</div>'

    refs_html = "".join(f'<p class="ref-item">{html.escape(r)}</p>' for r in (references or [])[:25])
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>
  body {{ font-family: "Microsoft YaHei", "Noto Sans CJK SC", "Segoe UI", sans-serif; margin: 28px; color: #0f172a; background: #ffffff; line-height: 1.65; }}
  .hdr {{ background: #f1f5f9; border: 1px solid #cbd5e1; border-radius: 8px; padding: 14px 18px; margin-bottom: 18px; }}
  h2 {{ border-bottom: 1px solid #e2e8f0; padding-bottom: 4px; margin-top: 20px; }}
  sup {{ color: #1d4ed8; font-weight: 600; font-size: 0.78em; }}
  sup.fn-ref {{ color: #b45309; font-weight: 600; font-size: 0.75em; }}
  .trace-note {{ background: #f8fafc; border-left: 3px solid #64748b; padding: 4px 10px; margin: -6px 0 12px 0; font-size: 12px; color: #475569; }}
  .footnotes-sec {{ margin-top: 22px; padding-top: 10px; border-top: 1px dashed #cbd5e1; font-size: 12px; color: #334155; }}
  .fn-item {{ margin: 4px 0; }}
  table {{ width: 100%; border-collapse: collapse; margin: 14px 0; font-size: 12px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #f1f5f9; font-weight: 700; }}
  tr.this-work td {{ background: #eff6ff; font-weight: 600; }}
  .ref-item {{ padding-left: 2em; text-indent: -2em; margin: 4px 0; font-size: 13px; }}
</style>
</head>
<body>
  <div class="hdr">
    <h2>{html.escape(title)}</h2>
    <div>Language: <code>{html.escape(str(audit_summary.get('language', 'zh')))}</code> | Style: <code>{html.escape(str(audit_summary.get('target_style', 'unknown')))}</code> | Actionable HIGH: <strong>{audit_summary.get('actionable_high_count', 0)}</strong> | Advisory: <strong>{audit_summary.get('advisory_count', 0)}</strong></div>
  </div>
  {''.join(sec_html_parts)}
  {tbl_html}
  <h3>References</h3>
  {refs_html}
  {fn_html}
</body>
</html>
"""
    with open(out_html, "w", encoding="utf-8", newline="\n") as f:
        f.write(doc)


def _render_intro_rw_previews(
    preview_dir: str,
    clean_docx: str,
    annotated_docx: str,
    title: str,
    sections: list,
    comparison_table: dict | None,
    references: list[str],
    audit_summary: dict,
    force_tier: str | None = None,
    footnotes: list | None = None,
) -> tuple[str, list[str]]:
    os.makedirs(preview_dir, exist_ok=True)
    clean_html = os.path.join(preview_dir, "intro_rw_clean_preview.html")
    trace_html = os.path.join(preview_dir, "intro_rw_trace_preview.html")
    _build_intro_rw_preview_html(clean_html, title, sections, comparison_table, references, audit_summary, is_trace_view=False, footnotes=footnotes)
    _build_intro_rw_preview_html(trace_html, f"{title} [Evidence & Trace View]", sections, comparison_table, references, audit_summary, is_trace_view=True, footnotes=footnotes)

    clean_png = os.path.join(preview_dir, "intro_rw_clean_p1.png")
    trace_png = os.path.join(preview_dir, "intro_rw_trace_p1.png")
    clean_pdf = os.path.join(preview_dir, "intro_rw_clean.pdf")
    trace_pdf = os.path.join(preview_dir, "intro_rw_annotated.pdf")
    created = []

    # Tier 1: LibreOffice + PyMuPDF
    if force_tier in (None, "tier1"):
        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if soffice and os.path.isfile(clean_docx) and os.path.isfile(annotated_docx):
            try:
                for dx, pdf_dst, prefix in ((clean_docx, clean_pdf, "intro_rw_clean"), (annotated_docx, trace_pdf, "intro_rw_trace")):
                    subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", preview_dir, dx], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
                    lo_pdf = os.path.join(preview_dir, os.path.splitext(os.path.basename(dx))[0] + ".pdf")
                    if os.path.isfile(lo_pdf) and lo_pdf != pdf_dst:
                        shutil.move(lo_pdf, pdf_dst)
                    import pymupdf
                    doc = pymupdf.open(pdf_dst)
                    created.append(f"preview/{os.path.basename(pdf_dst)}")
                    for pi in range(min(2, len(doc))):
                        pix = doc[pi].get_pixmap(dpi=160, alpha=False)
                        p_fn = f"{prefix}_p{pi + 1}.png"
                        pix.save(os.path.join(preview_dir, p_fn))
                        created.append(f"preview/{p_fn}")
                    doc.close()
                if any(p.endswith(".png") for p in created):
                    return "tier1_libreoffice_pymupdf", created
            except Exception:
                created = []

    # Tier 2.5: Headless Browser HTML -> PNG
    if force_tier in (None, "tier2_5"):
        t1 = _render_png_headless_browser(clean_html, clean_png)
        t2 = _render_png_headless_browser(trace_html, trace_png)
        if t1 and t2:
            return "tier2_5_headless_browser", ["preview/intro_rw_clean_p1.png", "preview/intro_rw_trace_p1.png"]

    # Tier 2: PyMuPDF direct typesetting
    text_lines = [title]
    for sec in (sections or []):
        if isinstance(sec, dict) and sec.get("heading"):
            text_lines.append(str(sec["heading"]))
        for p in (sec.get("paragraphs") or [] if isinstance(sec, dict) else [sec]):
            text_lines.append(str(p.get("text") if isinstance(p, dict) else p))
    if force_tier in (None, "tier2"):
        try:
            import pymupdf
            for pdf_dst, prefix, hdr in (
                (clean_pdf, "intro_rw_clean", f"Intro & RW Clean Preview | {audit_summary.get('target_style', '')}"),
                (trace_pdf, "intro_rw_trace", f"Intro & RW Trace Preview | High: {audit_summary.get('actionable_high_count', 0)}"),
            ):
                doc = pymupdf.open()
                pw, ph = 595, 842
                page = doc.new_page(width=pw, height=ph)
                has_cjk = any(re.search(r"[\u4e00-\u9fff]", str(ln)) for ln in text_lines)
                fname = "china-s" if has_cjk else "helv"
                page.draw_rect(pymupdf.Rect(36, 36, pw - 36, 76), color=(0.8, 0.85, 0.9), fill=(0.95, 0.97, 0.99))
                page.insert_text((46, 60), hdr[:95], fontsize=11, fontname=fname, color=(0.06, 0.12, 0.25))
                y = 96
                for ln in text_lines[:30]:
                    if y > ph - 48:
                        break
                    rect = pymupdf.Rect(40, y, pw - 40, y + 26)
                    page.insert_textbox(rect, str(ln)[:160], fontsize=8.5, fontname=fname, color=(0.1, 0.15, 0.22))
                    y += 22
                doc.save(pdf_dst)
                created.append(f"preview/{os.path.basename(pdf_dst)}")
                pix = doc[0].get_pixmap(dpi=150, alpha=False)
                p_fn = f"{prefix}_p1.png"
                pix.save(os.path.join(preview_dir, p_fn))
                created.append(f"preview/{p_fn}")
                doc.close()
            if any(p.endswith(".png") for p in created):
                return "tier2_pymupdf_typeset", created
        except Exception:
            created = []

    # Tier 3: Pillow CJK rasterizer
    if force_tier in (None, "tier3"):
        p1 = _render_png_pillow("Intro & RW Clean Preview", text_lines[:24], clean_png)
        p2 = _render_png_pillow("Intro & RW Trace Preview", text_lines[:24], trace_png)
        if p1 and p2:
            return "tier3_pillow_rasterizer", ["preview/intro_rw_clean_p1.png", "preview/intro_rw_trace_p1.png"]

    # Tier 4: Pure stdlib PNG
    _render_png_stdlib("Intro & RW Clean Preview", text_lines[:24], clean_png)
    _render_png_stdlib("Intro & RW Trace Preview", text_lines[:24], trace_png)
    return "tier4_stdlib_png", ["preview/intro_rw_clean_p1.png", "preview/intro_rw_trace_p1.png"]


def render_intro_rw_deliverables(
    workspace: dict,
    out_dir: str,
    status_override: str | None = None,
    skip_preview: bool = False,
    force_preview_tier: str | None = None,
    assembled: dict | None = None,
) -> dict:
    """Render editable clean/annotated DOCX, MD/TeX draft, comparison table, trace report, and previews."""
    os.makedirs(out_dir, exist_ok=True)
    case_id = workspace.get("case_id", "unknown")
    case_data = workspace.get("case_data") or {}
    language = workspace.get("language", "zh")
    target_style = workspace.get("target_style", "gbt7714_numeric")
    title = (assembled or {}).get("title") or workspace.get("title") or case_data.get("title") or str(case_id)
    sections = (assembled or {}).get("clean_sections") or workspace.get("sections") or []
    comparison_table = (assembled or {}).get("comparison_table") or workspace.get("comparison_table")
    references = (assembled or {}).get("formatted_references") or workspace.get("formatted_references") or []
    footnotes = (assembled or {}).get("footnotes") or workspace.get("footnotes") or []
    audit_summary = workspace.get("audit_summary") or {
        "language": language,
        "target_style": target_style,
        "actionable_high_count": 0,
        "advisory_count": len(workspace.get("advisory_items") or []),
    }

    if status_override:
        status = status_override
    elif workspace.get("blocked"):
        status = "blocked"
    elif audit_summary.get("actionable_high_count", 0) > 0:
        status = "needs_patch"
    elif audit_summary.get("advisory_high_count", 0) > 0:
        status = "completed_with_advisories"
    else:
        status = "completed"

    if assembled:
        clean_docx_path = os.path.join(out_dir, "intro_related_work_clean.docx")
        ann_docx_path = os.path.join(out_dir, "intro_related_work_annotated.docx")
        md_path = os.path.join(out_dir, "intro_related_work.md")
        manuscript_text = ""
        if os.path.isfile(md_path):
            with open(md_path, "r", encoding="utf-8") as mf:
                manuscript_text = mf.read()
        base_files = ["result.json"] + list(assembled.get("files") or [])
    else:
        clean_docx_path = os.path.join(out_dir, "intro_rw_clean.docx")
        ann_docx_path = os.path.join(out_dir, "intro_rw_annotated.docx")
        docx_renderer.write_intro_rw_docx(
            clean_docx_path, title, sections, comparison_table=comparison_table,
            references=references, footnotes=footnotes, language=language, annotated=False, style_mode=target_style,
        )
        docx_renderer.write_intro_rw_docx(
            ann_docx_path, title, sections, comparison_table=comparison_table,
            references=references, footnotes=footnotes, language=language, annotated=True, style_mode=target_style,
        )

        md_lines = [f"# {title}", ""]
        for sec in sections:
            if isinstance(sec, dict):
                h = (sec.get("heading") or "").strip()
                lvl = int(sec.get("level") or 1)
                if h:
                    md_lines.extend(["#" * min(4, lvl + 1) + f" {h}", ""])
                for p in (sec.get("paragraphs") or []):
                    pt = str(p.get("text") if isinstance(p, dict) else p).strip()
                    if pt:
                        md_lines.extend([pt, ""])
        if comparison_table and comparison_table.get("headers"):
            hdrs = comparison_table["headers"]
            md_lines.extend([
                "## " + (comparison_table.get("caption") or "Comparison Table"),
                "",
                "| " + " | ".join(str(x) for x in hdrs) + " |",
                "|" + "|".join("-" for _ in hdrs) + "|",
            ])
            for r in (comparison_table.get("rows") or []):
                md_lines.append("| " + " | ".join(str(x) for x in r) + " |")
            md_lines.append("")
        if references:
            md_lines.extend(["## " + ("参考文献" if str(language).startswith("zh") else "References"), ""])
            md_lines.extend(references)
            md_lines.append("")

        manuscript_text = "\n".join(md_lines)
        md_path = os.path.join(out_dir, "intro_rw_manuscript.md")
        with open(md_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(manuscript_text)
        base_files = ["result.json", "intro_rw_clean.docx", "intro_rw_annotated.docx", "intro_rw_manuscript.md"]

    preview_files = []
    preview_tier_used = "skipped"
    if not skip_preview:
        preview_tier_used, preview_files = _render_intro_rw_previews(
            os.path.join(out_dir, "preview"),
            clean_docx_path,
            ann_docx_path,
            title,
            (assembled or {}).get("ann_sections") or sections,
            comparison_table,
            references,
            audit_summary,
            force_tier=force_preview_tier,
            footnotes=footnotes,
        )

    deliverables_manifest = {
        "files": base_files + preview_files,
        "preview_tier_used": preview_tier_used,
        "preview_files": preview_files,
    }
    payload = {
        "case_id": case_id,
        "status": status,
        "language": language,
        "target_style": target_style,
        "source_snapshots": workspace.get("source_snapshots", []),
        "evidence_trace_map": (assembled or {}).get("evidence_trace_map") or workspace.get("evidence_trace_map", {}),
        "audit_summary": audit_summary,
        "uncertainty": workspace.get("uncertainty", []),
        "manual_review_items": workspace.get("manual_review_items", []),
        "deliverables_manifest": deliverables_manifest,
        "manuscript": manuscript_text,
    }

    contract = case_data.get("output_contract")
    if isinstance(contract, dict) and contract:
        adapted = adapt_output_contract(contract, payload)
        final_result = {**payload, **adapted}
    else:
        final_result = dict(payload)

    result_path = os.path.join(out_dir, "result.json")
    with open(result_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(final_result, f, ensure_ascii=False, indent=2)
        f.write("\n")

    return {
        "status": status,
        "result_path": result_path,
        "deliverables_manifest": deliverables_manifest,
    }
