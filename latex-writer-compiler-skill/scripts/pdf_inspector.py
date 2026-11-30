#!/usr/bin/env python3
"""PDF visual rendering, geometric overflow, tofu glyph, and unresolved token inspector."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


UNRESOLVED_PATTERNS = [
    (re.compile(r"\[\?\]"), "unresolved_citation_bracket_question"),
    (re.compile(r"(?<![A-Za-z0-9:/=?&])\?\?(?![A-Za-z0-9=&])"), "unresolved_double_question"),
    (re.compile(r"\(\s*\?\s*\)"), "unresolved_paren_question"),
    (re.compile(r"\\(?:cite|citep|citet|parencite|textcite|ref|eqref|cref|textbf|textit|begin|end)\{"), "leaked_latex_macro"),
    (re.compile(r"Undefined control sequence", re.IGNORECASE), "leaked_tex_error"),
]


def _read_png_dimensions_stdlib(png_path: Path) -> Tuple[Optional[int], Optional[int]]:
    """Read PNG pixel dimensions using pure stdlib struct without PIL."""
    try:
        with png_path.open("rb") as fh:
            header = fh.read(24)
        if len(header) >= 24 and header[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", header[16:24])
            return int(w), int(h)
    except OSError:
        pass
    return None, None


def _render_with_pdftoppm(pdf_file: Path, out_dir: Path, dpi: int) -> List[Dict[str, Any]]:
    """Fallback PDF-to-PNG rendering via pdftoppm if pymupdf is unavailable."""
    exe = shutil.which("pdftoppm")
    if not exe:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = out_dir / "page"
    try:
        proc = subprocess.run(
            [exe, "-png", "-r", str(dpi), str(pdf_file), str(prefix)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode != 0:
            return []
    except (subprocess.TimeoutExpired, OSError):
        return []

    rendered: List[Dict[str, Any]] = []
    raw_pngs = sorted(out_dir.glob("page-*.png"))
    for idx, src in enumerate(raw_pngs, 1):
        target = out_dir / f"page_{idx:02d}.png"
        if src != target:
            if target.exists():
                target.unlink()
            src.rename(target)
        w, h = _read_png_dimensions_stdlib(target)
        rendered.append({
            "page": idx,
            "path": str(target),
            "width_px": w,
            "height_px": h,
        })
    return rendered


def _find_right_anchor(span_boxes: List[Tuple[float, float, float, float]], page_width: float) -> Optional[float]:
    """
    Detect a reliable body right-margin anchor only when multiple lines align tightly
    on the right margin (e.g., justified or ragged-right body columns).
    """
    wide_x1 = sorted(
        x1 for (x0, _, x1, _) in span_boxes
        if (x1 - x0) >= page_width * 0.35 and (page_width * 0.72) <= x1 <= page_width - 24.0
    )
    if len(wide_x1) < 5:
        return None
    # Cluster right edges within 6pt; take strongest cluster near the upper end
    best_cluster: List[float] = []
    for anchor in wide_x1:
        grp = [v for v in wide_x1 if abs(v - anchor) <= 6.0]
        if len(grp) > len(best_cluster) or (len(grp) == len(best_cluster) and anchor > (best_cluster[-1] if best_cluster else 0.0)):
            best_cluster = grp
    if len(best_cluster) >= 4:
        return max(best_cluster)
    return None


def _detect_two_column_geometry(
    body_span_boxes: List[Tuple[float, float, float, float]],
    page_width: float,
    expected_columns: Optional[int],
) -> Tuple[bool, Optional[float], List[Tuple[float, float, float, float]]]:
    """Detect two-column page geometry and return (is_two_col, left_col_right, right_col_boxes)."""
    left_boxes = [b for b in body_span_boxes if b[2] < page_width * 0.495 and (b[2] - b[0]) >= page_width * 0.12]
    right_boxes = [b for b in body_span_boxes if b[0] > page_width * 0.505 and (b[2] - b[0]) >= page_width * 0.12]
    crossing_spans = [
        b for b in body_span_boxes
        if b[0] < page_width * 0.46 and b[2] > page_width * 0.54 and (b[3] - b[1]) < 24.0
    ]

    if expected_columns == 1:
        return False, None, right_boxes

    if expected_columns == 2:
        is_two_col = True
    else:
        # Auto-detect: require left/right column populations, minimal center-crossing body lines,
        # and at least 3 paired left/right rows separated by a >= 10pt center gutter.
        paired_gutter_rows = 0
        for lb in left_boxes:
            for rb in right_boxes:
                if min(lb[3], rb[3]) - max(lb[1], rb[1]) > 2.0 and (rb[0] - lb[2]) >= 10.0:
                    paired_gutter_rows += 1
                    break
        is_two_col = (
            len(left_boxes) >= 4
            and len(right_boxes) >= 4
            and paired_gutter_rows >= 3
            and (len(crossing_spans) <= 2 or len(left_boxes) >= len(crossing_spans) * 4)
        )

    if not is_two_col or not left_boxes:
        return is_two_col, None, right_boxes
    left_x1s = sorted(b[2] for b in left_boxes)
    idx = min(len(left_x1s) - 1, max(0, int(len(left_x1s) * 0.85)))
    return True, left_x1s[idx], right_boxes


def inspect_compiled_pdf(
    pdf_path: str | Path,
    preview_dir: Optional[str | Path] = None,
    dpi: int = 150,
    max_pages_limit: Optional[int] = None,
    expected_columns: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Render page PNG previews and inspect compiled PDF for geometric overflows,
    missing glyphs/tofu, unresolved tokens, blank pages, and page limits.
    """
    pdf_file = Path(pdf_path).resolve()
    if not pdf_file.is_file():
        return {
            "schema_version": "pdf-inspection-report/v1",
            "pdf_path": str(pdf_file),
            "exists": False,
            "passed": False,
            "page_count": 0,
            "render_method": None,
            "preview_images": [],
            "overflow_issues": [],
            "glyph_issues": [],
            "unresolved_token_issues": [],
            "blank_pages": [],
            "page_limit_issues": [],
            "summary_score_hint": 0,
            "error": "pdf_not_found",
        }

    out_preview_dir = Path(preview_dir).resolve() if preview_dir else None
    preview_images: List[Dict[str, Any]] = []
    overflow_issues: List[Dict[str, Any]] = []
    glyph_issues: List[Dict[str, Any]] = []
    unresolved_token_issues: List[Dict[str, Any]] = []
    blank_pages: List[Dict[str, Any]] = []
    page_limit_issues: List[Dict[str, Any]] = []

    pymupdf_mod = None
    try:
        import pymupdf as _pymupdf  # noqa: PLC0415
        pymupdf_mod = _pymupdf
    except Exception:
        pymupdf_mod = None

    pdfplumber_page_texts: Dict[int, str] = {}
    try:
        import pdfplumber as _pdfplumber  # noqa: PLC0415
        with _pdfplumber.open(str(pdf_file)) as _pdoc:
            for _idx, _ppg in enumerate(_pdoc.pages, 1):
                pdfplumber_page_texts[_idx] = _ppg.extract_text() or ""
    except Exception:
        pdfplumber_page_texts = {}

    if pymupdf_mod is None:
        render_method = "none"
        if out_preview_dir is not None:
            preview_images = _render_with_pdftoppm(pdf_file, out_preview_dir, dpi)
            if preview_images:
                render_method = "pdftoppm"
        page_count = len(preview_images)
        return {
            "schema_version": "pdf-inspection-report/v1",
            "pdf_path": str(pdf_file),
            "exists": True,
            "passed": False,
            "page_count": page_count,
            "render_method": render_method,
            "preview_images": preview_images,
            "overflow_issues": overflow_issues,
            "glyph_issues": glyph_issues,
            "unresolved_token_issues": unresolved_token_issues,
            "blank_pages": blank_pages,
            "page_limit_issues": page_limit_issues,
            "summary_score_hint": 0,
            "note": "pymupdf unavailable; full geometric inspection skipped.",
        }

    doc = pymupdf_mod.open(str(pdf_file))
    try:
        page_count = len(doc)
        render_method = "pymupdf" if out_preview_dir is not None else "pymupdf_no_render"

        if out_preview_dir is not None:
            out_preview_dir.mkdir(parents=True, exist_ok=True)

        for p_idx in range(page_count):
            page_num = p_idx + 1
            page = doc[p_idx]
            rect = page.rect
            pw = float(rect.width)
            ph = float(rect.height)

            # 1. Render PNG preview
            if out_preview_dir is not None:
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                png_path = out_preview_dir / f"page_{page_num:02d}.png"
                pix.save(str(png_path))
                preview_images.append({
                    "page": page_num,
                    "path": str(png_path),
                    "width_px": int(pix.width),
                    "height_px": int(pix.height),
                })

            # 2. Extract structured text dictionary for spans & text inspection
            text_dict = page.get_text("dict")
            body_span_boxes: List[Tuple[float, float, float, float]] = []
            all_spans: List[Dict[str, Any]] = []
            page_text_chunks: List[str] = []

            for blk in text_dict.get("blocks", []):
                if blk.get("type", 0) != 0:
                    continue
                for line in blk.get("lines", []):
                    for span in line.get("spans", []):
                        stext = span.get("text", "")
                        bbox = span.get("bbox", (0.0, 0.0, 0.0, 0.0))
                        x0, y0, x1, y1 = [float(v) for v in bbox]
                        all_spans.append({
                            "text": stext,
                            "bbox": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                            "font": span.get("font", ""),
                            "size": span.get("size", 0.0),
                        })
                        if stext:
                            page_text_chunks.append(stext)
                        # Non-header/footer body region
                        if y0 >= ph * 0.07 and y1 <= ph * 0.93 and stext.strip():
                            body_span_boxes.append((x0, y0, x1, y1))

            right_anchor = _find_right_anchor(body_span_boxes, pw)
            is_two_col, left_col_right, right_col_boxes = _detect_two_column_geometry(
                body_span_boxes, pw, expected_columns
            )
            edge_pad = 10.0
            protrude_right_limit = pw - 32.0
            protrude_left_limit = 32.0

            # Inspect text spans for geometric edge overflow & margin/gutter protrusion
            for sp in all_spans:
                if not sp["text"].strip():
                    continue
                x0, y0, x1, y1 = sp["bbox"]
                snippet = sp["text"].strip()[:80]
                in_body_y = (y0 >= ph * 0.07 and y1 <= ph * 0.93)

                if x1 > pw - edge_pad or x0 < edge_pad or y1 > ph - edge_pad or y0 < edge_pad:
                    overflow_pt = max(
                        x1 - (pw - edge_pad),
                        edge_pad - x0,
                        y1 - (ph - edge_pad),
                        edge_pad - y0,
                    )
                    overflow_issues.append({
                        "page": page_num,
                        "element_type": "text",
                        "severity": "error",
                        "issue_type": "GEOMETRIC_EDGE_OVERFLOW",
                        "bbox": sp["bbox"],
                        "overflow_pt": round(overflow_pt, 2),
                        "text_snippet": snippet,
                    })
                elif in_body_y:
                    # Check two-column gutter intrusion or collision with right-column text
                    gutter_hit = False
                    if is_two_col and x0 < pw * 0.42:
                        collides_right = any(
                            min(y1, rb[3]) - max(y0, rb[1]) > 2.0 and x1 > rb[0] - 2.0
                            for rb in right_col_boxes
                        )
                        gutter_boundary = left_col_right if left_col_right is not None else pw * 0.48
                        if collides_right:
                            gutter_hit = True
                            overflow_issues.append({
                                "page": page_num,
                                "element_type": "text",
                                "severity": "error",
                                "issue_type": "COLUMN_GUTTER_OVERFLOW",
                                "bbox": sp["bbox"],
                                "overflow_pt": round(x1 - gutter_boundary, 2),
                                "text_snippet": snippet,
                            })
                        elif (pw * 0.505 < x1 < pw * 0.65) or (left_col_right is not None and x1 > left_col_right + 10.0 and x1 < pw * 0.65):
                            gutter_hit = True
                            overflow_issues.append({
                                "page": page_num,
                                "element_type": "text",
                                "severity": "warning",
                                "issue_type": "COLUMN_GUTTER_OVERFLOW",
                                "bbox": sp["bbox"],
                                "overflow_pt": round(x1 - gutter_boundary, 2),
                                "text_snippet": snippet,
                            })
                    if gutter_hit:
                        continue

                    protruded = False
                    excess = 0.0
                    if x1 > protrude_right_limit:
                        protruded = True
                        excess = max(excess, x1 - protrude_right_limit)
                    if x0 < protrude_left_limit:
                        protruded = True
                        excess = max(excess, protrude_left_limit - x0)
                    if right_anchor is not None and x1 > right_anchor + 18.0:
                        protruded = True
                        excess = max(excess, x1 - right_anchor)
                    if protruded:
                        overflow_issues.append({
                            "page": page_num,
                            "element_type": "text",
                            "severity": "warning",
                            "issue_type": "MARGIN_PROTRUSION",
                            "bbox": sp["bbox"],
                            "overflow_pt": round(excess, 2),
                            "text_snippet": snippet,
                        })

            # 3. Inspect vector drawings (table rules, frames, boxes)
            drawings = page.get_drawings()
            non_bg_drawings = 0
            for dr in drawings:
                drect = dr.get("rect")
                if drect is None:
                    continue
                x0, y0, x1, y1 = float(drect.x0), float(drect.y0), float(drect.x1), float(drect.y1)
                # Ignore full-page background fills/borders
                if (x1 - x0) >= pw * 0.98 and (y1 - y0) >= ph * 0.98:
                    continue
                non_bg_drawings += 1
                bbox_list = [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]
                in_body_y = (y0 >= ph * 0.07 and y1 <= ph * 0.93)

                if x1 > pw - edge_pad or x0 < edge_pad or y1 > ph - edge_pad or y0 < edge_pad:
                    overflow_pt = max(
                        x1 - (pw - edge_pad),
                        edge_pad - x0,
                        y1 - (ph - edge_pad),
                        edge_pad - y0,
                    )
                    overflow_issues.append({
                        "page": page_num,
                        "element_type": "drawing",
                        "severity": "error",
                        "issue_type": "GEOMETRIC_EDGE_OVERFLOW",
                        "bbox": bbox_list,
                        "overflow_pt": round(overflow_pt, 2),
                        "text_snippet": "",
                    })
                elif in_body_y:
                    if is_two_col and x0 < pw * 0.42 and (
                        any(min(y1, rb[3]) - max(y0, rb[1]) > 0.5 and x1 > rb[0] - 2.0 for rb in right_col_boxes)
                        or (pw * 0.505 < x1 < pw * 0.65)
                    ):
                        gutter_boundary = left_col_right if left_col_right is not None else pw * 0.48
                        overflow_issues.append({
                            "page": page_num,
                            "element_type": "drawing",
                            "severity": "warning",
                            "issue_type": "COLUMN_GUTTER_OVERFLOW",
                            "bbox": bbox_list,
                            "overflow_pt": round(x1 - gutter_boundary, 2),
                            "text_snippet": "",
                        })
                    elif x1 > protrude_right_limit or x0 < protrude_left_limit or (right_anchor is not None and x1 > right_anchor + 18.0):
                        excess = max(
                            x1 - protrude_right_limit,
                            protrude_left_limit - x0,
                            (x1 - right_anchor) if right_anchor is not None else 0.0,
                        )
                        overflow_issues.append({
                            "page": page_num,
                            "element_type": "drawing",
                            "severity": "warning",
                            "issue_type": "MARGIN_PROTRUSION",
                            "bbox": bbox_list,
                            "overflow_pt": round(excess, 2),
                            "text_snippet": "",
                        })

            # 4. Inspect embedded images
            page_images = page.get_images(full=True)
            for img_info in page_images:
                xref = img_info[0]
                for irect in page.get_image_rects(xref):
                    x0, y0, x1, y1 = float(irect.x0), float(irect.y0), float(irect.x1), float(irect.y1)
                    if (x1 - x0) >= pw * 0.98 and (y1 - y0) >= ph * 0.98:
                        continue
                    bbox_list = [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]
                    if x1 > pw - edge_pad or x0 < edge_pad or y1 > ph - edge_pad or y0 < edge_pad:
                        overflow_pt = max(
                            x1 - (pw - edge_pad),
                            edge_pad - x0,
                            y1 - (ph - edge_pad),
                            edge_pad - y0,
                        )
                        overflow_issues.append({
                            "page": page_num,
                            "element_type": "image",
                            "severity": "error",
                            "issue_type": "GEOMETRIC_EDGE_OVERFLOW",
                            "bbox": bbox_list,
                            "overflow_pt": round(overflow_pt, 2),
                            "text_snippet": f"image_xref_{xref}",
                        })

            # 5. Tofu / missing glyph scan on rendered text
            full_page_text = page.get_text("text") or ""
            plumber_text = pdfplumber_page_texts.get(page_num, "")
            tofu_count = max(
                full_page_text.count("\ufffd") + full_page_text.count("\x00"),
                plumber_text.count("\ufffd") + plumber_text.count("\x00"),
            )
            if tofu_count > 0:
                glyph_issues.append({
                    "page": page_num,
                    "severity": "error",
                    "issue_type": "TOFU_OR_MISSING_GLYPH",
                    "count": tofu_count,
                    "message": f"Found {tofu_count} replacement/tofu character(s) (U+FFFD / NUL) on page {page_num}.",
                })

            # Check suspicious .notdef font names if reported
            for sp in all_spans:
                if ".notdef" in sp["font"].lower():
                    glyph_issues.append({
                        "page": page_num,
                        "severity": "error",
                        "issue_type": "TOFU_OR_MISSING_GLYPH",
                        "count": 1,
                        "message": f"Span uses .notdef font '{sp['font']}' on page {page_num}.",
                    })
                    break

            # 6. Unresolved citation/ref markers & leaked LaTeX tokens
            for pat, tok_kind in UNRESOLVED_PATTERNS:
                for m in pat.finditer(full_page_text):
                    ctx_start = max(0, m.start() - 20)
                    ctx_end = min(len(full_page_text), m.end() + 20)
                    snippet = full_page_text[ctx_start:ctx_end].replace("\n", " ").strip()
                    unresolved_token_issues.append({
                        "page": page_num,
                        "severity": "error",
                        "issue_type": "RENDERED_UNRESOLVED_TOKEN",
                        "token_kind": tok_kind,
                        "token": m.group(0),
                        "context": snippet,
                    })

            # 7. Blank or orphan page detection
            meaningful_text = re.sub(r"[\s\ufffd]+", "", full_page_text)
            if len(meaningful_text) < 10 and non_bg_drawings == 0 and len(page_images) == 0:
                blank_pages.append({
                    "page": page_num,
                    "severity": "warning",
                    "issue_type": "BLANK_OR_ORPHAN_PAGE",
                    "meaningful_chars": len(meaningful_text),
                    "message": f"Page {page_num} appears blank or nearly empty ({len(meaningful_text)} non-tofu chars).",
                })

        # 8. Page limit check
        if max_pages_limit is not None and page_count > max_pages_limit:
            page_limit_issues.append({
                "severity": "error",
                "issue_type": "PAGE_LIMIT_EXCEEDED",
                "page_count": page_count,
                "max_pages_limit": max_pages_limit,
                "message": f"Compiled PDF has {page_count} pages, exceeding limit of {max_pages_limit}.",
            })
    finally:
        doc.close()

    error_overflows = [x for x in overflow_issues if x["severity"] == "error"]
    warn_overflows = [x for x in overflow_issues if x["severity"] == "warning"]
    has_blocking_issues = bool(
        error_overflows
        or glyph_issues
        or unresolved_token_issues
        or page_limit_issues
        or blank_pages
    )

    score = 100
    score -= 20 * len(error_overflows)
    score -= 5 * len(warn_overflows)
    score -= 20 * len(glyph_issues)
    score -= 15 * len(unresolved_token_issues)
    score -= 15 * len(blank_pages)
    score -= 15 * len(page_limit_issues)
    score = max(0, score)

    return {
        "schema_version": "pdf-inspection-report/v1",
        "pdf_path": str(pdf_file),
        "exists": True,
        "passed": not has_blocking_issues,
        "page_count": page_count,
        "render_method": render_method,
        "preview_images": preview_images,
        "overflow_issues": overflow_issues,
        "glyph_issues": glyph_issues,
        "unresolved_token_issues": unresolved_token_issues,
        "blank_pages": blank_pages,
        "page_limit_issues": page_limit_issues,
        "summary_score_hint": score,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect compiled PDF for visual overflows, tofu, and unresolved markers.")
    parser.add_argument("pdf_path", help="Path to PDF file")
    parser.add_argument("--preview-dir", default=None, help="Directory to save rendered PNG previews")
    parser.add_argument("--dpi", type=int, default=150, help="Rendering DPI (default 150)")
    parser.add_argument("--max-pages", type=int, default=None, help="Optional maximum allowed pages")
    parser.add_argument("--columns", type=int, default=None, help="Optional expected column count (1 or 2)")
    args = parser.parse_args(argv)

    res = inspect_compiled_pdf(
        args.pdf_path,
        preview_dir=args.preview_dir,
        dpi=args.dpi,
        max_pages_limit=args.max_pages,
        expected_columns=args.columns,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
