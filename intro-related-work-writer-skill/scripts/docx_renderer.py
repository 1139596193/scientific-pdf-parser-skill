#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
docx_renderer.py - Pure Python Standard-Library OOXML (.docx) Academic Renderer.
Supports:
  1. write_intro_rw_docx() - Submission-ready or annotated Introduction & Related Work DOCX
     with section hierarchy, native <w:tbl> comparison table (header shading & This Work highlight),
     native word/footnotes.xml footnotes, and hanging-indent References.
  2. write_clean_citation_docx() - Clean manuscript with optional superscript numeric citations
     and hanging-indent References list.
  3. write_redline_citation_docx() - Genuine Word Track Changes (<w:ins>/<w:del>) + summary table.
  4. extract_docx_structured() - Lossless extraction of body paragraphs, tables, footnotes,
     comments, and styles with stable block_ids.
Zero third-party dependencies (top-level stdlib only).
"""

import datetime
import difflib
import os
import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
import zipfile

_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_INLINE_NUM_CITE_RE = re.compile(r"(\[\s*\d+(?:\s*(?:[-–—]{1,3}|,|;)\s*\d+)*\s*\])")
_SUPERSCRIPT_MODES = {"numeric_superscript", "gbt7714_numeric", "nature"}
_INLINE_TOKEN_RE = re.compile(
    r"(\*\*[^*\n]+?\*\*|(?<!\*)\*[^*\s](?:[^*\n]*?[^*\s])?\*(?!\*)|\[fn:[A-Za-z0-9_-]+\]|\[\^[A-Za-z0-9_-]+\](?!:))"
)


def _build_content_types_xml(has_footnotes: bool = False) -> str:
    fn_override = (
        '\n  <Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/>'
        if has_footnotes
        else ""
    )
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
  <Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>{fn_override}
</Types>
"""


_CONTENT_TYPES_XML = _build_content_types_xml(False)

_RELS_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>
"""


def _build_document_rels_xml(has_footnotes: bool = False) -> str:
    fn_rel = (
        '\n  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes" Target="footnotes.xml"/>'
        if has_footnotes
        else ""
    )
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>{fn_rel}
</Relationships>
"""


_DOCUMENT_RELS_XML = _build_document_rels_xml(False)

_STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:docDefaults>
    <w:rPrDefault>
      <w:rPr>
        <w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="SimSun" w:cs="Calibri"/>
        <w:sz w:val="22"/>
        <w:szCs w:val="22"/>
      </w:rPr>
    </w:rPrDefault>
    <w:pPrDefault>
      <w:pPr>
        <w:spacing w:after="120" w:line="276" w:lineRule="auto"/>
      </w:pPr>
    </w:pPrDefault>
  </w:docDefaults>
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:qFormat/>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Title">
    <w:name w:val="Title"/>
    <w:basedOn w:val="Normal"/>
    <w:qFormat/>
    <w:pPr><w:spacing w:before="120" w:after="200"/></w:pPr>
    <w:rPr>
      <w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Microsoft YaHei"/>
      <w:b/>
      <w:sz w:val="32"/>
    </w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading1">
    <w:name w:val="heading 1"/>
    <w:basedOn w:val="Normal"/>
    <w:qFormat/>
    <w:pPr><w:keepNext/><w:spacing w:before="220" w:after="100"/></w:pPr>
    <w:rPr>
      <w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Microsoft YaHei"/>
      <w:b/>
      <w:sz w:val="28"/>
      <w:color w:val="1B365D"/>
    </w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading2">
    <w:name w:val="heading 2"/>
    <w:basedOn w:val="Normal"/>
    <w:qFormat/>
    <w:pPr><w:keepNext/><w:spacing w:before="180" w:after="80"/></w:pPr>
    <w:rPr>
      <w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Microsoft YaHei"/>
      <w:b/>
      <w:sz w:val="24"/>
      <w:color w:val="2B6CB0"/>
    </w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="ReferenceEntry">
    <w:name w:val="Reference Entry"/>
    <w:basedOn w:val="Normal"/>
    <w:qFormat/>
    <w:pPr>
      <w:ind w:left="420" w:hanging="420"/>
      <w:spacing w:after="80" w:line="260" w:lineRule="auto"/>
    </w:pPr>
    <w:rPr>
      <w:sz w:val="21"/>
    </w:rPr>
  </w:style>
  <w:style w:type="character" w:styleId="FootnoteReference">
    <w:name w:val="footnote reference"/>
    <w:rPr>
      <w:vertAlign w:val="superscript"/>
    </w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="FootnoteText">
    <w:name w:val="footnote text"/>
    <w:basedOn w:val="Normal"/>
    <w:pPr>
      <w:spacing w:after="60" w:line="240" w:lineRule="auto"/>
    </w:pPr>
    <w:rPr>
      <w:sz w:val="18"/>
    </w:rPr>
  </w:style>
</w:styles>
"""


def _settings_xml(track_revisions=False):
    tr_tag = "<w:trackRevisions/>" if track_revisions else ""
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  {tr_tag}
  <w:defaultTabStop w:val="720"/>
  <w:characterSpacingControl w:val="doNotCompress"/>
</w:settings>
"""


def _clean_xml(text):
    return xml_escape(_ILLEGAL_XML_RE.sub("", str(text or "")))


def _w_run(text, bold=False, italic=False, color=None, size_half_pt=None, is_del=False, superscript=False):
    safe = _clean_xml(text)
    rpr_parts = []
    if bold:
        rpr_parts.append("<w:b/>")
    if italic:
        rpr_parts.append("<w:i/>")
    if color:
        rpr_parts.append(f'<w:color w:val="{color}"/>')
    elif is_del:
        rpr_parts.append('<w:color w:val="B91C1C"/>')
    if size_half_pt:
        rpr_parts.append(f'<w:sz w:val="{int(size_half_pt)}"/>')
    if superscript:
        rpr_parts.append('<w:vertAlign w:val="superscript"/>')
    rpr = f"<w:rPr>{''.join(rpr_parts)}</w:rPr>" if rpr_parts else ""
    tag = "w:delText" if is_del else "w:t"
    return f'<w:r>{rpr}<{tag} xml:space="preserve">{safe}</{tag}></w:r>'


def _w_para(runs_xml, style_id=None, shading=None, hanging_dxa=None):
    ppr_parts = []
    if style_id:
        ppr_parts.append(f'<w:pStyle w:val="{_clean_xml(style_id)}"/>')
    if hanging_dxa:
        ppr_parts.append(f'<w:ind w:left="{int(hanging_dxa)}" w:hanging="{int(hanging_dxa)}"/>')
    if shading:
        ppr_parts.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{shading}"/>')
    ppr = f"<w:pPr>{''.join(ppr_parts)}</w:pPr>" if ppr_parts else ""
    return f"<w:p>{ppr}{runs_xml}</w:p>"


_LATEX_MATH_CMD_MAP = {
    "\\le": "≤",
    "\\leq": "≤",
    "\\ge": "≥",
    "\\geq": "≥",
    "\\neq": "≠",
    "\\ne": "≠",
    "\\approx": "≈",
    "\\sim": "~",
    "\\equiv": "≡",
    "\\propto": "∝",
    "\\times": "×",
    "\\cdot": "·",
    "\\pm": "±",
    "\\mp": "∓",
    "\\to": "→",
    "\\rightarrow": "→",
    "\\leftarrow": "←",
    "\\leftrightarrow": "↔",
    "\\Rightarrow": "⇒",
    "\\in": "∈",
    "\\notin": "∉",
    "\\subset": "⊂",
    "\\subseteq": "⊆",
    "\\cup": "∪",
    "\\cap": "∩",
    "\\infty": "∞",
    "\\partial": "∂",
    "\\nabla": "∇",
    "\\forall": "∀",
    "\\exists": "∃",
    "\\sum": "∑",
    "\\prod": "∏",
    "\\int": "∫",
    "\\sqrt": "√",
    "\\alpha": "α",
    "\\beta": "β",
    "\\gamma": "γ",
    "\\delta": "δ",
    "\\epsilon": "ε",
    "\\varepsilon": "ε",
    "\\zeta": "ζ",
    "\\eta": "η",
    "\\theta": "θ",
    "\\vartheta": "θ",
    "\\iota": "ι",
    "\\kappa": "κ",
    "\\lambda": "λ",
    "\\mu": "μ",
    "\\nu": "ν",
    "\\xi": "ξ",
    "\\pi": "π",
    "\\rho": "ρ",
    "\\sigma": "σ",
    "\\tau": "τ",
    "\\upsilon": "υ",
    "\\phi": "φ",
    "\\varphi": "φ",
    "\\chi": "χ",
    "\\psi": "ψ",
    "\\omega": "ω",
    "\\Gamma": "Γ",
    "\\Delta": "Δ",
    "\\Theta": "Θ",
    "\\Lambda": "Λ",
    "\\Xi": "Ξ",
    "\\Pi": "Π",
    "\\Sigma": "Σ",
    "\\Phi": "Φ",
    "\\Psi": "Ψ",
    "\\Omega": "Ω",
    "\\%": "%",
}
_LATEX_WRAPPER_RE = re.compile(
    r"\\(?:mathcal|mathrm|text|textbf|mathbf|mathit|operatorname|mathsf|mathbb|boldsymbol)\{([^{}]*)\}"
)
_INLINE_DOLLAR_MATH_RE = re.compile(r"(?<!\\)\$(?!\s|\$)([^$\n]{1,180}?)(?<!\s)\$")


def _sanitize_inline_latex_math(text: str) -> str:
    """Convert inline $...$ LaTeX math to readable Unicode/plain text for DOCX runs while keeping currency intact."""
    if not text or "$" not in text:
        return text

    def _conv_inner(expr: str) -> str:
        s = expr.strip()
        for _ in range(3):
            ns = _LATEX_WRAPPER_RE.sub(r"\1", s)
            if ns == s:
                break
            s = ns
        s = re.sub(r"\\frac\{([^{}]+)\}\{([^{}]+)\}", r"\1/\2", s)
        for cmd in sorted(_LATEX_MATH_CMD_MAP, key=len, reverse=True):
            s = re.sub(re.escape(cmd) + r"(?![A-Za-z])", _LATEX_MATH_CMD_MAP[cmd], s)
        s = re.sub(r"\\[,;:! ]", " ", s)
        s = re.sub(r"_\{([^{}]+)\}", r"_\1", s)
        s = re.sub(r"\^\{([^{}]+)\}", r"^\1", s)
        s = s.replace("{", "").replace("}", "")
        s = re.sub(r"\s+", " ", s).strip()
        return s

    def _repl(m: re.Match) -> str:
        inner = m.group(1)
        # Keep currency amounts (e.g. $100, $1,200.50, $50M) verbatim
        if re.fullmatch(r"\s*[\d,.\s]+(?:[kKmMbBtT]|million|billion|thousand)?\s*", inner):
            return m.group(0)
        # Only convert when there is an explicit math signal
        has_math_signal = (
            "\\" in inner
            or any(ch in inner for ch in ("_", "^", "{", "}", "=", "<", ">", "≤", "≥", "×", "±", "≈", "≠", "+", "/"))
            or bool(re.fullmatch(r"[A-Za-z](?:_[A-Za-z0-9]+)?", inner.strip()))
        )
        if not has_math_signal:
            return m.group(0)
        return _conv_inner(inner)

    return _INLINE_DOLLAR_MATH_RE.sub(_repl, text)


def _render_rich_runs(
    text,
    base_bold=False,
    base_italic=False,
    color=None,
    size_half_pt=None,
    is_del=False,
    use_superscript=False,
    fn_id_map=None,
):
    """Render inline **bold**, *italic*, [fn:N]/[^N] footnote references, and optional superscript citations."""
    if not text:
        return [], 0
    text = _sanitize_inline_latex_math(text)
    fn_map = fn_id_map or {}
    runs = []
    sup_cnt = 0

    def emit_plain(seg, bold=False, italic=False):
        nonlocal sup_cnt
        if not seg:
            return
        if not use_superscript:
            runs.append(_w_run(seg, bold=bold, italic=italic, color=color, size_half_pt=size_half_pt, is_del=is_del))
            return
        parts = _INLINE_NUM_CITE_RE.split(seg)
        for p in parts:
            if not p:
                continue
            if _INLINE_NUM_CITE_RE.fullmatch(p):
                runs.append(_w_run(p, bold=bold, italic=italic, color=color, size_half_pt=size_half_pt, is_del=is_del, superscript=True))
                sup_cnt += 1
            else:
                runs.append(_w_run(p, bold=bold, italic=italic, color=color, size_half_pt=size_half_pt, is_del=is_del, superscript=False))

    pos = 0
    for m in _INLINE_TOKEN_RE.finditer(text):
        if m.start() > pos:
            emit_plain(text[pos : m.start()], bold=base_bold, italic=base_italic)
        tok = m.group(0)
        if tok.startswith("**") and tok.endswith("**"):
            emit_plain(tok[2:-2], bold=True, italic=base_italic)
        elif tok.startswith("*") and tok.endswith("*"):
            emit_plain(tok[1:-1], bold=base_bold, italic=True)
        elif (tok.startswith("[fn:") or tok.startswith("[^")) and tok.endswith("]"):
            raw_id = tok[4:-1] if tok.startswith("[fn:") else tok[2:-1]
            if (not is_del) and raw_id in fn_map:
                fid = fn_map[raw_id]
                runs.append(
                    '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/><w:vertAlign w:val="superscript"/></w:rPr>'
                    f'<w:footnoteReference w:id="{fid}"/></w:r>'
                )
            else:
                emit_plain(tok, bold=base_bold, italic=base_italic)
        else:
            emit_plain(tok, bold=base_bold, italic=base_italic)
        pos = m.end()
    if pos < len(text):
        emit_plain(text[pos:], bold=base_bold, italic=base_italic)
    return runs, sup_cnt


def _w_table(headers, rows, col_widths=None, fn_id_map=None, highlight_last_row=False):
    n_cols = max(1, len(headers))
    if not col_widths:
        col_widths = [int(9000 / n_cols)] * n_cols
    tbl_pr = (
        '<w:tblPr>'
        '<w:tblW w:w="9000" w:type="dxa"/>'
        '<w:tblBorders>'
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
        '</w:tblBorders>'
        '</w:tblPr>'
    )
    grid = "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{w}"/>' for w in col_widths) + "</w:tblGrid>"

    def make_row(cells, is_header=False, is_highlight=False):
        tr_cells = []
        for idx, ctext in enumerate(cells):
            w_val = col_widths[idx] if idx < len(col_widths) else col_widths[-1]
            if is_header:
                shd = '<w:shd w:val="clear" w:color="auto" w:fill="F1F5F9"/>'
            elif is_highlight:
                shd = '<w:shd w:val="clear" w:color="auto" w:fill="EFF6FF"/>'
            else:
                shd = ""
            tc_pr = f'<w:tcPr><w:tcW w:w="{w_val}" w:type="dxa"/>{shd}</w:tcPr>'
            cell_bold = is_header or (is_highlight and idx == 0)
            cell_runs, _ = _render_rich_runs(str(ctext or ""), base_bold=cell_bold, size_half_pt=18, fn_id_map=fn_id_map)
            tr_cells.append(f"<w:tc>{tc_pr}{_w_para(''.join(cell_runs))}</w:tc>")
        return "<w:tr>" + "".join(tr_cells) + "</w:tr>"

    row_xml = [make_row(headers, is_header=True)]
    n_rows = len(rows)
    for r_idx, r in enumerate(rows):
        padded = list(r) + [""] * max(0, len(headers) - len(r))
        is_hl = bool(highlight_last_row and r_idx == n_rows - 1)
        row_xml.append(make_row(padded[: len(headers)], is_header=False, is_highlight=is_hl))
    return f"<w:tbl>{tbl_pr}{grid}{''.join(row_xml)}</w:tbl>"


def _build_footnotes_xml(norm_footnotes):
    """Build standard OOXML word/footnotes.xml with mandatory separator/continuationSeparator nodes."""
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">',
        '<w:footnote w:type="separator" w:id="-1"><w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr><w:r><w:separator/></w:r></w:p></w:footnote>',
        '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>',
    ]
    for fn in norm_footnotes:
        fid = fn["id"]
        ftext = str(fn.get("text") or "").strip()
        runs, _ = _render_rich_runs(ftext, size_half_pt=18)
        fn_ref_run = (
            '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/><w:vertAlign w:val="superscript"/></w:rPr>'
            '<w:footnoteRef/></w:r><w:r><w:t xml:space="preserve"> </w:t></w:r>'
        )
        parts.append(
            f'<w:footnote w:id="{fid}"><w:p><w:pPr><w:pStyle w:val="FootnoteText"/></w:pPr>'
            f"{fn_ref_run}{''.join(runs)}</w:p></w:footnote>"
        )
    parts.append("</w:footnotes>")
    return "".join(parts)


def _write_docx_zip(out_path, document_xml, track_revisions=False, footnotes_xml=None):
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    has_fn = bool(footnotes_xml)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _build_content_types_xml(has_footnotes=has_fn).encode("utf-8"))
        z.writestr("_rels/.rels", _RELS_XML.encode("utf-8"))
        z.writestr("word/_rels/document.xml.rels", _build_document_rels_xml(has_footnotes=has_fn).encode("utf-8"))
        z.writestr("word/styles.xml", _STYLES_XML.encode("utf-8"))
        z.writestr("word/settings.xml", _settings_xml(track_revisions=track_revisions).encode("utf-8"))
        if has_fn:
            z.writestr("word/footnotes.xml", footnotes_xml.encode("utf-8"))
        z.writestr("word/document.xml", document_xml.encode("utf-8"))


def _render_text_with_citations(
    text,
    use_superscript=False,
    color=None,
    is_del=False,
    fn_id_map=None,
    size_half_pt=None,
    base_bold=False,
    base_italic=False,
):
    """Split text into normal, bold/italic, footnote reference, and optional superscript citation runs."""
    return _render_rich_runs(
        text,
        base_bold=base_bold,
        base_italic=base_italic,
        color=color,
        size_half_pt=size_half_pt,
        is_del=is_del,
        use_superscript=use_superscript,
        fn_id_map=fn_id_map,
    )


def verify_docx_package(docx_path, expect_track_changes=False):
    """Validate OOXML ZIP structure, ContentTypes/relationships, and all XML parts via ElementTree."""
    required_parts = {
        "[Content_Types].xml",
        "_rels/.rels",
        "word/document.xml",
        "word/styles.xml",
        "word/settings.xml",
    }
    report = {
        "valid": False,
        "path": docx_path,
        "missing_parts": [],
        "xml_parse_errors": [],
        "paragraph_count": 0,
        "table_count": 0,
        "del_count": 0,
        "ins_count": 0,
        "superscript_count": 0,
        "footnote_count": 0,
    }
    if not os.path.isfile(docx_path):
        report["xml_parse_errors"].append("File does not exist.")
        return report

    try:
        with zipfile.ZipFile(docx_path, "r") as z:
            names = set(z.namelist())
            report["missing_parts"] = sorted(required_parts - names)
            if report["missing_parts"]:
                return report

            w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            ct_txt = z.read("[Content_Types].xml").decode("utf-8", errors="replace")
            rels_txt = z.read("word/_rels/document.xml.rels").decode("utf-8", errors="replace") if "word/_rels/document.xml.rels" in names else ""

            if "openxmlformats-package.wordprocessingml." in ct_txt:
                report["xml_parse_errors"].append("[Content_Types].xml uses non-standard openxmlformats-package ContentType for WordprocessingML parts.")

            doc_fn_refs = []
            fn_xml_ids = set()

            for name in sorted(names):
                if name.endswith(".xml") or name.endswith(".rels"):
                    try:
                        root = ET.fromstring(z.read(name))
                        if name == "word/document.xml":
                            report["paragraph_count"] = len(root.findall(f".//{w_ns}p"))
                            report["table_count"] = len(root.findall(f".//{w_ns}tbl"))
                            report["del_count"] = len(root.findall(f".//{w_ns}del"))
                            report["ins_count"] = len(root.findall(f".//{w_ns}ins"))
                            report["superscript_count"] = sum(
                                1 for va in root.findall(f".//{w_ns}vertAlign")
                                if va.attrib.get(f"{w_ns}val") == "superscript"
                            )
                            for t_el in root.iter(f"{w_ns}t"):
                                if t_el.find(f".//{w_ns}r") is not None:
                                    report["xml_parse_errors"].append("Invalid OOXML nesting: <w:r> found inside <w:t>.")
                                    break
                            doc_fn_refs = [
                                fr.attrib.get(f"{w_ns}id", "")
                                for fr in root.findall(f".//{w_ns}footnoteReference")
                            ]
                        elif name == "word/footnotes.xml":
                            for fn_el in root.findall(f".//{w_ns}footnote"):
                                fid = fn_el.attrib.get(f"{w_ns}id", "")
                                if fid:
                                    fn_xml_ids.add(fid)
                            report["footnote_count"] = len([fid for fid in fn_xml_ids if fid not in ("-1", "0")])
                    except Exception as xe:
                        report["xml_parse_errors"].append(f"{name}: {xe}")

            if doc_fn_refs or "word/footnotes.xml" in names:
                if "word/footnotes.xml" not in names:
                    report["xml_parse_errors"].append("word/document.xml references footnotes but word/footnotes.xml is missing.")
                if "/word/footnotes.xml" not in ct_txt or "wordprocessingml.footnotes+xml" not in ct_txt:
                    report["xml_parse_errors"].append("[Content_Types].xml missing /word/footnotes.xml Override.")
                if "relationships/footnotes" not in rels_txt:
                    report["xml_parse_errors"].append("word/_rels/document.xml.rels missing footnotes relationship.")
                if "word/footnotes.xml" in names and ("-1" not in fn_xml_ids or "0" not in fn_xml_ids):
                    report["xml_parse_errors"].append("word/footnotes.xml missing mandatory separator (-1) or continuationSeparator (0) nodes.")
                for ref_id in doc_fn_refs:
                    if ref_id not in fn_xml_ids:
                        report["xml_parse_errors"].append(f"Dangling footnoteReference w:id='{ref_id}' missing from word/footnotes.xml.")
    except Exception as ze:
        report["xml_parse_errors"].append(str(ze))
        return report

    if report["xml_parse_errors"]:
        return report
    if expect_track_changes and (report["del_count"] + report["ins_count"]) == 0:
        report["xml_parse_errors"].append("Expected <w:del>/<w:ins> track-change nodes, found 0.")
        return report

    report["valid"] = True
    return report


def write_clean_citation_docx(
    output_path: str,
    title: str,
    sections: list,
    references_formatted: list,
    style_mode: str = "numeric",
    footnotes: list | None = None,
) -> dict:
    """
    Generate a clean submission-ready DOCX with optional superscript numeric citations,
    native OOXML footnotes, markdown inline bold/italic runs, tables, and a hanging-indent References section.
    """
    use_sup = (style_mode or "").strip().lower() in _SUPERSCRIPT_MODES
    norm_footnotes = []
    fn_id_map = {}
    next_fn_id = 1
    for fn in (footnotes or []):
        raw_id = str(fn.get("id") if fn.get("id") is not None else fn.get("footnote_id", "")).strip()
        ftext = str(fn.get("text") or "").strip()
        if not ftext and not raw_id:
            continue
        if raw_id.isdigit() and int(raw_id) >= 1 and int(raw_id) not in {f["id"] for f in norm_footnotes}:
            num_id = int(raw_id)
            next_fn_id = max(next_fn_id, num_id + 1)
        else:
            num_id = next_fn_id
            next_fn_id += 1
        if raw_id:
            fn_id_map[raw_id] = num_id
        fn_id_map[str(num_id)] = num_id
        norm_footnotes.append({"id": num_id, "text": ftext})

    footnotes_xml = _build_footnotes_xml(norm_footnotes) if norm_footnotes else None

    body_elems = []
    superscript_count = 0

    if title:
        t_runs, _ = _render_rich_runs(title, base_bold=True, fn_id_map=fn_id_map)
        body_elems.append(_w_para("".join(t_runs), style_id="Title"))

    for sec in (sections or []):
        if isinstance(sec, str):
            runs, sc = _render_text_with_citations(sec, use_superscript=use_sup, fn_id_map=fn_id_map)
            superscript_count += sc
            body_elems.append(_w_para("".join(runs), style_id="Normal"))
            continue

        heading = (sec.get("heading") or sec.get("title") or "").strip()
        level = int(sec.get("level") or 1)
        if heading:
            st_id = "Heading1" if level <= 1 else "Heading2"
            h_runs, _ = _render_rich_runs(heading, base_bold=True, fn_id_map=fn_id_map)
            body_elems.append(_w_para("".join(h_runs), style_id=st_id))

        paras = sec.get("paragraphs")
        if paras is None and sec.get("text"):
            paras = [p.strip() for p in re.split(r"\n{2,}", str(sec["text"])) if p.strip()]
        for p in (paras or []):
            p_str = p.get("text", "") if isinstance(p, dict) else str(p)
            p_str = p_str.strip()
            if not p_str:
                continue
            runs, sc = _render_text_with_citations(p_str, use_superscript=use_sup, fn_id_map=fn_id_map)
            superscript_count += sc
            body_elems.append(_w_para("".join(runs), style_id="Normal"))

        for tbl in (sec.get("tables") or []):
            headers = tbl.get("headers") or []
            rows = tbl.get("rows") or []
            if headers:
                body_elems.append(_w_table(headers, rows, fn_id_map=fn_id_map))

    if references_formatted:
        has_cjk_refs = any(re.search(r"[\u4e00-\u9fff]", str(r)) for r in references_formatted)
        ref_heading = "参考文献" if has_cjk_refs else "References"
        body_elems.append(_w_para(_w_run(ref_heading, bold=True), style_id="Heading1"))
        for ref_line in references_formatted:
            r_txt = str(ref_line or "").strip()
            if r_txt:
                r_runs, _ = _render_rich_runs(r_txt, size_half_pt=21)
                body_elems.append(_w_para("".join(r_runs), style_id="ReferenceEntry", hanging_dxa=420))

    if not body_elems:
        body_elems.append(_w_para(_w_run("[Empty draft — awaiting author input]"), style_id="Normal"))

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body_elems)}"
        '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
        "</w:body></w:document>"
    )
    _write_docx_zip(output_path, doc_xml, track_revisions=False, footnotes_xml=footnotes_xml)
    v_rep = verify_docx_package(output_path, expect_track_changes=False)
    return {
        "status": "ok" if v_rep["valid"] else "error",
        "output_path": output_path,
        "style_mode": style_mode,
        "superscript_enabled": use_sup,
        "superscript_count": superscript_count,
        "footnote_count": len(norm_footnotes),
        "reference_count": len(references_formatted or []),
        "verification": v_rep,
    }


_MD_STYLE_RE = re.compile(r"(\*\*[^*\n]+?\*\*|(?<!\*)\*[^*\s](?:[^*\n]*?[^*\s])?\*(?!\*))")


def _tokenize_styled_words(text):
    """Split text into [(word_token, bold, italic)] preserving Markdown **bold** and *italic* attributes across tokens."""
    tok_re = re.compile(r"\[\s*\d+(?:\s*(?:[-–—]{1,3}|,|;)\s*\d+)*\s*\]|\s+|[^\s\[]+|\[")
    styled_segs = []
    pos = 0
    s = text or ""
    for m in _MD_STYLE_RE.finditer(s):
        if m.start() > pos:
            styled_segs.append((s[pos : m.start()], False, False))
        tok = m.group(0)
        if tok.startswith("**") and tok.endswith("**"):
            styled_segs.append((tok[2:-2], True, False))
        else:
            styled_segs.append((tok[1:-1], False, True))
        pos = m.end()
    if pos < len(s):
        styled_segs.append((s[pos:], False, False))
    words = []
    for seg_t, b, it in styled_segs:
        for w in tok_re.findall(seg_t):
            words.append((w, b, it))
    return words


def _compute_token_diff_ops(src_text, new_text):
    """Compute token-preserving diff_ops keeping citation brackets and bold/italic spans intact."""
    a_rich = _tokenize_styled_words(src_text or "")
    b_rich = _tokenize_styled_words(new_text or "")
    a = [t[0] for t in a_rich]
    b = [t[0] for t in b_rich]
    sm = difflib.SequenceMatcher(None, a, b)
    ops = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        s_chunk = "".join(a[i1:i2])
        n_chunk = "".join(b[j1:j2])
        if tag == "equal":
            ops.append({"op": "equal", "src": s_chunk, "pol": n_chunk, "src_spans": a_rich[i1:i2], "pol_spans": b_rich[j1:j2]})
        elif tag == "delete":
            ops.append({"op": "delete", "src": s_chunk, "pol": "", "src_spans": a_rich[i1:i2], "pol_spans": []})
        elif tag == "insert":
            ops.append({"op": "insert", "src": "", "pol": n_chunk, "src_spans": [], "pol_spans": b_rich[j1:j2]})
        elif tag == "replace":
            ops.append({"op": "replace", "src": s_chunk, "pol": n_chunk, "src_spans": a_rich[i1:i2], "pol_spans": b_rich[j1:j2]})
    return ops


def _render_diff_spans(spans, fallback_text, use_superscript=False, color=None, is_del=False, size_half_pt=None):
    """Render styled diff spans [(tok, bold, italic)] into OOXML runs without leaking markdown asterisks."""
    if not spans:
        r_list, _ = _render_text_with_citations(fallback_text, use_superscript=use_superscript, color=color, is_del=is_del, size_half_pt=size_half_pt)
        return r_list
    out_runs = []
    cur_txt = []
    cur_b, cur_it = spans[0][1], spans[0][2]
    for tok, b, it in spans:
        if b == cur_b and it == cur_it:
            cur_txt.append(tok)
        else:
            r_list, _ = _render_text_with_citations(
                "".join(cur_txt), use_superscript=use_superscript, color=color, is_del=is_del,
                size_half_pt=size_half_pt, base_bold=cur_b, base_italic=cur_it,
            )
            out_runs.extend(r_list)
            cur_txt = [tok]
            cur_b, cur_it = b, it
    if cur_txt:
        r_list, _ = _render_text_with_citations(
            "".join(cur_txt), use_superscript=use_superscript, color=color, is_del=is_del,
            size_half_pt=size_half_pt, base_bold=cur_b, base_italic=cur_it,
        )
        out_runs.extend(r_list)
    return out_runs


def write_redline_citation_docx(
    output_path: str,
    title: str,
    change_paragraphs: list,
    summary_rows: list,
) -> dict:
    """
    Generate Word Track Changes (.docx) with genuine <w:del> and <w:ins> elements
    for citation insertions, renumbering, and deduplication, plus a summary table.
    """
    ts_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    author = _clean_xml("Citation & Reference Skill")
    rev_id = 1

    def next_rev_id():
        nonlocal rev_id
        rid = rev_id
        rev_id += 1
        return rid

    body_elems = []
    if title:
        body_elems.append(_w_para(_w_run(f"{title} [Citation Track Changes]", bold=True), style_id="Title"))

    for cp in (change_paragraphs or []):
        heading = (cp.get("heading") or "").strip()
        if heading:
            level = int(cp.get("level") or 1)
            body_elems.append(_w_para(_w_run(heading, bold=True), style_id="Heading1" if level <= 1 else "Heading2"))

        use_sup = (cp.get("style_mode") or "").strip().lower() in _SUPERSCRIPT_MODES
        is_ref_entry = bool(cp.get("is_reference_entry"))
        sz_hp = 21 if is_ref_entry else None
        diff_ops = cp.get("diff_ops")
        if diff_ops is None:
            orig = cp.get("original") if cp.get("original") is not None else cp.get("source_text", "")
            rev = cp.get("revised") if cp.get("revised") is not None else cp.get("updated_text", orig)
            diff_ops = _compute_token_diff_ops(str(orig), str(rev))

        runs = []
        for op in diff_ops:
            kind = op.get("op")
            src_seg = op.get("src", "")
            new_seg = op.get("pol") if op.get("pol") is not None else op.get("new", "")
            src_sp = op.get("src_spans")
            pol_sp = op.get("pol_spans")
            if kind == "equal":
                if new_seg:
                    runs.extend(_render_diff_spans(pol_sp, new_seg, use_superscript=use_sup, size_half_pt=sz_hp))
            elif kind == "delete":
                if src_seg:
                    rid = next_rev_id()
                    r_list = _render_diff_spans(src_sp, src_seg, use_superscript=use_sup, is_del=True, size_half_pt=sz_hp)
                    runs.append(f'<w:del w:id="{rid}" w:author="{author}" w:date="{ts_iso}">{"".join(r_list)}</w:del>')
            elif kind == "insert":
                if new_seg:
                    rid = next_rev_id()
                    r_list = _render_diff_spans(pol_sp, new_seg, use_superscript=use_sup, color="15803D", size_half_pt=sz_hp)
                    runs.append(f'<w:ins w:id="{rid}" w:author="{author}" w:date="{ts_iso}">{"".join(r_list)}</w:ins>')
            elif kind == "replace":
                if src_seg:
                    rid = next_rev_id()
                    r_list = _render_diff_spans(src_sp, src_seg, use_superscript=use_sup, is_del=True, size_half_pt=sz_hp)
                    runs.append(f'<w:del w:id="{rid}" w:author="{author}" w:date="{ts_iso}">{"".join(r_list)}</w:del>')
                if new_seg:
                    rid = next_rev_id()
                    r_list = _render_diff_spans(pol_sp, new_seg, use_superscript=use_sup, color="15803D", size_half_pt=sz_hp)
                    runs.append(f'<w:ins w:id="{rid}" w:author="{author}" w:date="{ts_iso}">{"".join(r_list)}</w:ins>')

        if runs:
            st = "ReferenceEntry" if is_ref_entry else "Normal"
            hang = 420 if is_ref_entry else None
            body_elems.append(_w_para("".join(runs), style_id=st, hanging_dxa=hang))

    # Append Citation Changes & Deduplication Summary Table
    if summary_rows:
        body_elems.append(_w_para(_w_run("引用改动与去重摘要表 (Citation Changes & Deduplication Summary)", bold=True), style_id="Heading1"))
        if isinstance(summary_rows[0], dict):
            headers = list(summary_rows[0].keys())
            rows_tbl = [[str(r.get(h, "")) for h in headers] for r in summary_rows]
        else:
            headers = [f"Col {i+1}" for i in range(len(summary_rows[0]))]
            rows_tbl = [[str(c) for c in r] for r in summary_rows]
        body_elems.append(_w_table(headers, rows_tbl))

    if not body_elems:
        body_elems.append(_w_para(_w_run("[Empty draft — awaiting author input]"), style_id="Normal"))

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body_elems)}"
        '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
        "</w:body></w:document>"
    )
    _write_docx_zip(output_path, doc_xml, track_revisions=True)
    expect_tc = any(
        op.get("op") in ("insert", "delete", "replace")
        for cp in (change_paragraphs or [])
        for op in (cp.get("diff_ops") or _compute_token_diff_ops(
            str(cp.get("original") if cp.get("original") is not None else cp.get("source_text", "")),
            str(cp.get("revised") if cp.get("revised") is not None else cp.get("updated_text", cp.get("original") or cp.get("source_text", ""))),
        ))
    )
    v_rep = verify_docx_package(output_path, expect_track_changes=expect_tc)
    return {
        "status": "ok" if v_rep["valid"] else "error",
        "output_path": output_path,
        "summary_row_count": len(summary_rows or []),
        "verification": v_rep,
    }


def extract_docx_structured(docx_path: str) -> dict:
    """
    Losslessly extract paragraphs, tables, footnotes (word/footnotes.xml), comments,
    and original styles from a .docx file using pure stdlib zipfile + ElementTree.
    """
    result = {
        "status": "ok",
        "source_path": docx_path,
        "blocks": [],
        "footnotes": [],
        "comments": {},
        "styles": [],
        "warnings": [],
    }
    if not docx_path or not os.path.isfile(docx_path):
        result["status"] = "error"
        result["warnings"].append(f"DOCX file not found: {docx_path}")
        return result

    ns_w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    W = f"{{{ns_w}}}"
    b_seq = 1

    def next_bid():
        nonlocal b_seq
        bid = f"B{b_seq:04d}"
        b_seq += 1
        return bid

    try:
        with zipfile.ZipFile(docx_path, "r") as z:
            names = set(z.namelist())
            if "word/document.xml" not in names:
                result["status"] = "error"
                result["warnings"].append("Invalid DOCX: missing word/document.xml")
                return result

            # 1. Styles catalog
            if "word/styles.xml" in names:
                try:
                    s_root = ET.fromstring(z.read("word/styles.xml"))
                    for st in s_root.findall(f".//{W}style"):
                        sid = st.attrib.get(f"{W}styleId", "")
                        stype = st.attrib.get(f"{W}type", "")
                        sname_el = st.find(f"{W}name")
                        sname = sname_el.attrib.get(f"{W}val", "") if sname_el is not None else ""
                        if sid:
                            result["styles"].append({"style_id": sid, "type": stype, "name": sname})
                except Exception as se:
                    result["warnings"].append(f"styles.xml parse warning: {se}")

            # 2. Comments
            if "word/comments.xml" in names:
                try:
                    c_root = ET.fromstring(z.read("word/comments.xml"))
                    for c_el in c_root.findall(f".//{W}comment"):
                        cid = c_el.attrib.get(f"{W}id", "")
                        ctext = "".join(t.text for t in c_el.iter(f"{W}t") if t.text)
                        if cid:
                            result["comments"][cid] = ctext
                except Exception as ce:
                    result["warnings"].append(f"comments.xml parse warning: {ce}")

            # 3. Footnotes
            if "word/footnotes.xml" in names:
                try:
                    fn_root = ET.fromstring(z.read("word/footnotes.xml"))
                    for fn_el in fn_root.findall(f".//{W}footnote"):
                        fid = fn_el.attrib.get(f"{W}id", "")
                        ftype = fn_el.attrib.get(f"{W}type", "normal")
                        if ftype in ("separator", "continuationSeparator") or fid in ("-1", "0"):
                            continue
                        ftext = "".join(t.text for t in fn_el.iter(f"{W}t") if t.text).strip()
                        if ftext or fid:
                            result["footnotes"].append({
                                "footnote_id": fid,
                                "type": ftype,
                                "text": ftext,
                            })
                except Exception as fe:
                    result["warnings"].append(f"footnotes.xml parse warning: {fe}")

            # 4. Main document body (paragraphs & tables in reading order)
            doc_root = ET.fromstring(z.read("word/document.xml"))
            body = doc_root.find(f"{W}body")
            if body is None:
                body = doc_root

            for child in body:
                tag = child.tag.split("}")[-1]
                if tag == "p":
                    parts = []
                    superscript_spans = []
                    footnote_refs = []
                    has_tracked = False
                    # Walk runs directly or inside <w:ins> (ignore deleted <w:delText>)
                    for el in child.iter():
                        etag = el.tag.split("}")[-1]
                        if etag in ("ins", "del"):
                            has_tracked = True
                        elif etag == "footnoteReference":
                            fid = el.attrib.get(f"{W}id", "")
                            if fid:
                                footnote_refs.append(fid)
                                parts.append(f"[fn:{fid}]")
                        elif etag == "r":
                            # Skip runs inside w:del
                            r_texts = [t.text for t in el.findall(f"./{W}t") if t.text]
                            if not r_texts:
                                continue
                            r_str = "".join(r_texts)
                            va = el.find(f"./{W}rPr/{W}vertAlign")
                            if va is not None and va.attrib.get(f"{W}val") == "superscript":
                                superscript_spans.append(r_str)
                            parts.append(r_str)

                    p_text = "".join(parts).strip()
                    if not p_text:
                        continue

                    p_style = child.find(f".//{W}pStyle")
                    style_val = p_style.attrib.get(f"{W}val", "") if p_style is not None else ""
                    is_heading = ("heading" in style_val.lower()) or (style_val in ("1", "2", "3", "Title", "Subtitle"))
                    if not is_heading and len(p_text) < 80 and re.match(
                        r"^(?:Abstract|Introduction|Methods?|Results?|Discussion|Conclusion|References?|Appendix|摘要|引言|方法|结果|讨论|结论|参考文献|附录)\b",
                        p_text,
                        re.I,
                    ):
                        is_heading = True
                    is_caption = bool(re.match(r"^(?:Fig(?:ure)?\.?|Table|Tab\.?|图|表)\s*[A-Za-z]?\d+", p_text, re.I))
                    b_type = "heading" if is_heading else ("caption" if is_caption else "paragraph")

                    comment_ids = [cr.attrib.get(f"{W}id", "") for cr in child.findall(f".//{W}commentReference")]
                    attached_comments = [result["comments"][cid] for cid in comment_ids if cid in result["comments"]]

                    result["blocks"].append({
                        "block_id": next_bid(),
                        "block_type": b_type,
                        "style": style_val,
                        "text": p_text,
                        "superscript_spans": superscript_spans,
                        "footnote_refs": footnote_refs,
                        "has_tracked_changes": has_tracked,
                        "comments": attached_comments,
                    })

                elif tag == "tbl":
                    rows_data = []
                    rows_text = []
                    for tr in child.findall(f"./{W}tr"):
                        row_cells = []
                        for tc in tr.findall(f"./{W}tc"):
                            cell_t = " ".join(
                                "".join(t.text for t in p.iter(f"{W}t") if t.text).strip()
                                for p in tc.findall(f"./{W}p")
                            ).strip()
                            row_cells.append(cell_t)
                        rows_data.append(row_cells)
                        rows_text.append(" | ".join(row_cells))
                    tbl_text = "\n".join(rows_text).strip()
                    if tbl_text:
                        result["blocks"].append({
                            "block_id": next_bid(),
                            "block_type": "table",
                            "style": "Table",
                            "text": tbl_text,
                            "rows": rows_data,
                            "row_count": len(rows_data),
                        })

    except Exception as e:
        result["status"] = "error"
        result["warnings"].append(f"DOCX parse error: {e}")

    return result


def write_intro_rw_docx(
    output_path: str,
    title: str,
    sections: list,
    comparison_table: dict | list | None = None,
    references: list | None = None,
    footnotes: list | None = None,
    language: str = "zh",
    annotated: bool = False,
    style_mode: str | None = None,
) -> dict:
    """
    Render Introduction & Related Work manuscript into a compliant OOXML (.docx) package.
    - Supports section/subsection headings (level 1/2), rich inline formatting (**bold**, *italic*),
      superscript numeric citations, and native OOXML footnotes (word/footnotes.xml).
    - Renders comparison_table as a native <w:tbl> with shaded bold header and highlighted
      last row (This Work / 本文).
    - When annotated=True, appends source-anchor & manual-confirmation annotations cleanly;
      when annotated=False, outputs clean submission-ready prose.
    """
    lang_low = str(language or "zh").strip().lower()
    is_zh = lang_low.startswith("zh") or "chinese" in lang_low
    eff_style = style_mode or ("gbt7714_numeric" if is_zh else "ieee")
    use_sup = eff_style.strip().lower() in _SUPERSCRIPT_MODES

    norm_footnotes = []
    fn_id_map = {}
    next_fn_id = 1
    for fn in (footnotes or []):
        if isinstance(fn, str):
            raw_id = str(next_fn_id)
            ftext = fn.strip()
        else:
            raw_id = str(fn.get("id") if fn.get("id") is not None else fn.get("footnote_id", "")).strip()
            ftext = str(fn.get("text") or "").strip()
        if not ftext and not raw_id:
            continue
        if raw_id.isdigit() and int(raw_id) >= 1 and int(raw_id) not in {f["id"] for f in norm_footnotes}:
            num_id = int(raw_id)
            next_fn_id = max(next_fn_id, num_id + 1)
        else:
            num_id = next_fn_id
            next_fn_id += 1
        if raw_id:
            fn_id_map[raw_id] = num_id
        fn_id_map[str(num_id)] = num_id
        norm_footnotes.append({"id": num_id, "text": ftext})

    footnotes_xml = _build_footnotes_xml(norm_footnotes) if norm_footnotes else None

    body_elems = []
    superscript_count = 0

    if title:
        display_title = f"{title} [Annotated Trace Draft]" if (annotated and not is_zh) else (f"{title}（来源追溯与审校标注稿）" if annotated else title)
        t_runs, _ = _render_rich_runs(display_title, base_bold=True, fn_id_map=fn_id_map)
        body_elems.append(_w_para("".join(t_runs), style_id="Title"))

    def _emit_paragraph(p_item):
        nonlocal superscript_count
        if isinstance(p_item, dict):
            p_str = str(p_item.get("text") or "").strip()
            ann_list = []
            if annotated:
                for ak in ("annotations", "source_anchors", "anchors", "boundary_notes"):
                    val = p_item.get(ak)
                    if isinstance(val, list) and val:
                        ann_list.extend(str(x).strip() for x in val if str(x).strip())
                    elif isinstance(val, str) and val.strip():
                        ann_list.append(val.strip())
                if p_item.get("annotation"):
                    ann_list.append(str(p_item["annotation"]).strip())
        else:
            p_str = str(p_item or "").strip()
            ann_list = []

        if p_str:
            runs, sc = _render_text_with_citations(p_str, use_superscript=use_sup, fn_id_map=fn_id_map)
            superscript_count += sc
            body_elems.append(_w_para("".join(runs), style_id="Normal"))

        if annotated and ann_list:
            prefix = "【溯源与边界标注】" if is_zh else "[Source & Boundary Note] "
            ann_text = prefix + " | ".join(ann_list)
            a_runs, _ = _render_rich_runs(ann_text, base_italic=True, color="475569", size_half_pt=18, fn_id_map=fn_id_map)
            body_elems.append(_w_para("".join(a_runs), style_id="Normal"))

    for sec in (sections or []):
        if isinstance(sec, str):
            _emit_paragraph(sec)
            continue

        heading = (sec.get("heading") or sec.get("title") or "").strip()
        level = int(sec.get("level") or 1)
        if heading:
            st_id = "Heading1" if level <= 1 else "Heading2"
            h_runs, _ = _render_rich_runs(heading, base_bold=True, fn_id_map=fn_id_map)
            body_elems.append(_w_para("".join(h_runs), style_id=st_id))

        paras = sec.get("paragraphs")
        if paras is None and sec.get("text"):
            paras = [p.strip() for p in re.split(r"\n{2,}", str(sec["text"])) if p.strip()]
        for p in (paras or []):
            _emit_paragraph(p)

        for tbl in (sec.get("tables") or []):
            headers = tbl.get("headers") or []
            rows = tbl.get("rows") or []
            hl_last = bool(tbl.get("highlight_last_row", False))
            if headers:
                body_elems.append(_w_table(headers, rows, fn_id_map=fn_id_map, highlight_last_row=hl_last))

    # Render explicit comparison_table (if provided)
    if comparison_table:
        if isinstance(comparison_table, dict):
            tbl_caption = (comparison_table.get("caption") or "").strip()
            tbl_headers = comparison_table.get("headers") or []
            tbl_rows = comparison_table.get("rows") or []
            hl_last = bool(comparison_table.get("highlight_last_row", True))
        elif isinstance(comparison_table, list) and len(comparison_table) >= 1:
            tbl_caption = ""
            tbl_headers = comparison_table[0]
            tbl_rows = comparison_table[1:]
            hl_last = True
        else:
            tbl_caption, tbl_headers, tbl_rows, hl_last = "", [], [], True

        if tbl_headers:
            cap_text = tbl_caption or ("表 1 相关工作技术路线对比" if is_zh else "Table 1. Structured Comparison of Related Work Tracks")
            c_runs, _ = _render_rich_runs(cap_text, base_bold=True, size_half_pt=20, fn_id_map=fn_id_map)
            body_elems.append(_w_para("".join(c_runs), style_id="Heading2"))
            body_elems.append(_w_table(tbl_headers, tbl_rows, fn_id_map=fn_id_map, highlight_last_row=hl_last))

    # Render References section
    ref_list = [str(r or "").strip() for r in (references or []) if str(r or "").strip()]
    if ref_list:
        has_cjk_refs = is_zh or any(re.search(r"[\u4e00-\u9fff]", r) for r in ref_list)
        ref_heading = "参考文献" if has_cjk_refs else "References"
        body_elems.append(_w_para(_w_run(ref_heading, bold=True), style_id="Heading1"))
        for ref_line in ref_list:
            r_runs, _ = _render_rich_runs(ref_line, size_half_pt=21)
            body_elems.append(_w_para("".join(r_runs), style_id="ReferenceEntry", hanging_dxa=420))

    if not body_elems:
        body_elems.append(_w_para(_w_run("[Empty draft — awaiting author input]"), style_id="Normal"))

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body_elems)}"
        '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
        "</w:body></w:document>"
    )
    _write_docx_zip(output_path, doc_xml, track_revisions=False, footnotes_xml=footnotes_xml)
    v_rep = verify_docx_package(output_path, expect_track_changes=False)
    return {
        "status": "ok" if v_rep["valid"] else "error",
        "output_path": output_path,
        "annotated": bool(annotated),
        "language": language,
        "style_mode": eff_style,
        "superscript_enabled": use_sup,
        "superscript_count": superscript_count,
        "footnote_count": len(norm_footnotes),
        "reference_count": len(ref_list),
        "has_comparison_table": bool(comparison_table and (isinstance(comparison_table, dict) and comparison_table.get("headers") or isinstance(comparison_table, list))),
        "verification": v_rep,
    }
