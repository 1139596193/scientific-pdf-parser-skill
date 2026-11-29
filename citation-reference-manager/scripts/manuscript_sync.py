#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
manuscript_sync.py - Surgical Manuscript Citation Synchronization Engine.
Supports Markdown, TXT, LaTeX, DOCX (structured blocks), and JATS XML.
Features:
  1. Multi-zone citation anchor scanning (body, figure_caption, table_caption, footnote,
     appendix, bibliography_section) with strict anti-false-positive guards against
     Markdown links, array subscripts x[0], doc-type codes [J], and units [m/s].
  2. Surgical operations: insert_citation, replace_citation, delete_citation,
     reorder_sections, remap_and_renumber (with LaTeX \\cite key dedup & \\bibitem/bib sync).
Top-level imports are strictly restricted to Python standard library.
"""

import argparse
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import style_formatter

_DOC_TYPE_CODES = {"J", "C", "M", "D", "R", "S", "P", "Z", "EB/OL", "J/OL", "DB/OL", "CP/OL", "M/OL"}

_BIB_HEADING_RE = re.compile(
    r"^(?:#{1,4}\s*)?(?:\d+(?:\.\d+)*\.?\s+)?(?:References?|Bibliography|Works\s+Cited|参考文献)\s*$",
    re.I,
)
_APPENDIX_HEADING_RE = re.compile(
    r"^(?:#{1,4}\s*)?(?:Appendix(?:\s+[A-Z0-9]+)?|附录(?:\s*[A-Z0-9一二三]+)?)\b",
    re.I,
)
_FIG_CAPTION_RE = re.compile(r"^\s*(?:!\[[^\]]*\]|(?:\*{1,2})?(?:Fig(?:ure)?\.?|图)\s*[A-Za-z]?\d+)", re.I)
_TAB_CAPTION_RE = re.compile(r"^\s*(?:\*{1,2})?(?:Table|Tab\.?|续?表)\s*[A-Za-z]?\d+", re.I)
_FOOTNOTE_DEF_RE = re.compile(r"^\s*\[\^([^\]]+)\]\s*:")

# Numeric bracket citations: [1], [1, 3], [1-3], [1, 3-5], ^[1]
_NUM_CITE_RE = re.compile(r"(\^)?\[(\s*\d+(?:\s*(?:[-–—]{1,3}|,|;)\s*\d+)*\s*)\]")
# Author-year parenthetical citations: (Smith, 2024), (Smith et al., 2024a; Doe, 2023), (张三等, 2023)
_AY_CITE_RE = re.compile(
    r"\(("
    r"(?:[A-Z][A-Za-z'\-]+(?:\s+(?:et\s+al\.?|(?:&|and)\s+[A-Z][A-Za-z'\-]+))?|[\u4e00-\u9fff]{2,6}(?:等|和[\u4e00-\u9fff]{2,6})?)"
    r"\s*[,，]\s*(?:1[89]\d{2}|20[0-3]\d)[a-z]?"
    r"(?:\s*[;；]\s*"
    r"(?:[A-Z][A-Za-z'\-]+(?:\s+(?:et\s+al\.?|(?:&|and)\s+[A-Z][A-Za-z'\-]+))?|[\u4e00-\u9fff]{2,6}(?:等|和[\u4e00-\u9fff]{2,6})?)"
    r"\s*[,，]\s*(?:1[89]\d{2}|20[0-3]\d)[a-z]?"
    r")*"
    r")\)"
)
# Narrative author-year citations: Smith (2024), Smith & Jones (2024), Smith et al. (2024a), 张三等 (2023)
_AY_NARR_RE = re.compile(
    r"\b("
    r"[A-Z][A-Za-z'\-]+(?:\s+(?:et\s+al\.?|(?:&|and)\s+[A-Z][A-Za-z'\-]+))?"
    r"|[\u4e00-\u9fff]{2,6}(?:等|和[\u4e00-\u9fff]{2,6})?"
    r")\s*[\(（]\s*((?:1[89]\d{2}|20[0-3]\d)[a-z]?)\s*[\)）]"
)
_AY_NARR_STOPWORDS = {"in", "on", "at", "by", "of", "for", "from", "since", "until", "table", "figure", "fig", "section", "appendix", "chapter", "year", "see"}
# LaTeX \cite{...} / \citep[...]{...} / \citet{...} / \citeauthor{...}
_LATEX_CITE_RE = re.compile(r"(\\(?:cite|citep|citet|citeauthor|citeyear)\*?(?:\[[^\]]*\])*)\{([^}]+)\}")


def _mask_non_citation_spans(line: str) -> list[tuple[int, int]]:
    """Return character intervals of inline code `...`, math $...$, and Markdown links [lbl](url)."""
    masked = []
    for pat in (
        r"`[^`]+`",
        r"\$[^$]+\$",
        r"\[[^\]]+\]\([^)]+\)",
    ):
        for m in re.finditer(pat, line):
            masked.append((m.start(), m.end()))
    return masked


def _in_masked(pos: int, masked: list[tuple[int, int]]) -> bool:
    return any(s <= pos < e for s, e in masked)


def _expand_numeric_spec(spec: str) -> list[int]:
    nums = []
    for part in re.split(r"\s*[,;]\s*", spec.strip()):
        if not part:
            continue
        m = re.match(r"^(\d+)\s*[-–—]{1,3}\s*(\d+)$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 1 <= a <= b <= 9999 and (b - a) <= 100:
                nums.extend(range(a, b + 1))
            else:
                nums.extend([a, b])
        elif part.isdigit():
            nums.append(int(part))
    return nums


def _detect_format(text: str, fmt: str) -> str:
    if fmt and fmt != "auto":
        return fmt.lower()
    if re.search(r"\\documentclass|\\begin\{document\}|\\cite[pt]?\{|\\bibitem", text):
        return "latex"
    if "<article" in text and ("<xref" in text or "<ref-list" in text):
        return "jats_xml"
    return "markdown"


def _classify_zone_markdown(line: str, current_zone: str) -> str:
    s = line.strip()
    if _BIB_HEADING_RE.match(s):
        return "bibliography_section"
    if _APPENDIX_HEADING_RE.match(s):
        return "appendix"
    if re.match(r"^#{1,4}\s+\S", s) and current_zone == "bibliography_section":
        return "body"
    if current_zone == "bibliography_section":
        return "bibliography_section"
    if _FOOTNOTE_DEF_RE.match(s):
        return "footnote"
    if _FIG_CAPTION_RE.match(s):
        return "figure_caption"
    if _TAB_CAPTION_RE.match(s):
        return "table_caption"
    return current_zone


def _scan_line_anchors(line: str, line_no: int, zone: str, fmt: str) -> list[dict]:
    anchors = []
    masked = _mask_non_citation_spans(line)

    if fmt == "latex":
        for m in _LATEX_CITE_RE.finditer(line):
            cmd = m.group(1)
            keys = [k.strip() for k in m.group(2).split(",") if k.strip()]
            anchors.append({
                "kind": "latex_cite",
                "command": cmd,
                "raw": m.group(0),
                "keys": keys,
                "numbers": [],
                "line": line_no,
                "start": m.start(),
                "end": m.end(),
                "zone": zone,
            })
        return anchors

    if fmt == "jats_xml":
        for m in re.finditer(r'<xref\b[^>]*ref-type=["\']bibr["\'][^>]*rid=["\']([^"\']+)["\'][^>]*>(.*?)</xref>', line, re.I):
            rid = m.group(1).strip()
            nums = _expand_numeric_spec(re.sub(r"[\[\]()]", "", m.group(2)))
            anchors.append({
                "kind": "jats_xref",
                "raw": m.group(0),
                "keys": [rid],
                "numbers": nums,
                "line": line_no,
                "start": m.start(),
                "end": m.end(),
                "zone": zone,
            })
        return anchors

    # Markdown / TXT / DOCX-text scanning
    for m in _NUM_CITE_RE.finditer(line):
        if _in_masked(m.start(), masked):
            continue
        has_caret = bool(m.group(1))
        spec = m.group(2).strip()
        # Guard 1: skip Markdown link [1](http...)
        if m.end() < len(line) and line[m.end() : m.end() + 1] == "(":
            continue
        # Guard 2: skip footnote definition [^1]:
        if line[m.start() : m.end() + 1].endswith("]:"):
            continue
        # Guard 3: skip ASCII identifier subscript like x[0], arr[1], data[2]
        if not has_caret and m.start() > 0:
            prev_ch = line[m.start() - 1]
            if re.match(r"[A-Za-z0-9_]", prev_ch):
                # Allow if preceded by common English/Latin citation boundary? No: prose uses 'word [1]', CJK uses '研究[1]'
                continue
        nums = _expand_numeric_spec(spec)
        # Guard 4: citations start at >= 1 (never [0])
        if not nums or any(n <= 0 for n in nums):
            continue
        anchors.append({
            "kind": "numeric",
            "raw": m.group(0),
            "keys": [],
            "numbers": nums,
            "superscript_caret": has_caret,
            "line": line_no,
            "start": m.start(),
            "end": m.end(),
            "zone": zone,
        })

    ay_spans = []
    for m in _AY_CITE_RE.finditer(line):
        if _in_masked(m.start(), masked):
            continue
        inner = m.group(1).strip()
        sub_keys = [p.strip() for p in re.split(r"\s*[;；]\s*", inner) if p.strip()]
        ay_spans.append((m.start(), m.end()))
        anchors.append({
            "kind": "author_year",
            "narrative": False,
            "raw": m.group(0),
            "keys": sub_keys,
            "numbers": [],
            "line": line_no,
            "start": m.start(),
            "end": m.end(),
            "zone": zone,
        })

    for m in _AY_NARR_RE.finditer(line):
        if _in_masked(m.start(), masked):
            continue
        if any(s <= m.start() < e or s < m.end() <= e for s, e in ay_spans):
            continue
        auth_part = m.group(1).strip()
        yr_part = m.group(2).strip()
        if auth_part.lower() in _AY_NARR_STOPWORDS:
            continue
        anchors.append({
            "kind": "author_year",
            "narrative": True,
            "raw": m.group(0),
            "keys": [f"{auth_part}, {yr_part}"],
            "numbers": [],
            "line": line_no,
            "start": m.start(),
            "end": m.end(),
            "zone": zone,
        })

    anchors.sort(key=lambda a: a["start"])
    return anchors


def scan_manuscript_citations(text: str, fmt: str = "auto") -> dict:
    """
    Scan manuscript text across body, figure_caption, table_caption, footnote,
    appendix, and bibliography_section, avoiding false-positive bracket matches.
    """
    detected_fmt = _detect_format(text or "", fmt)
    lines = (text or "").splitlines()
    anchors = []
    bib_entries_raw = []
    zone_counts = {}
    current_zone = "body"
    in_latex_bib = False
    in_latex_appendix = False
    in_jats_reflist = False

    for idx, ln in enumerate(lines, 1):
        s = ln.strip()
        if detected_fmt == "latex":
            if re.search(r"\\begin\{thebibliography\}", s):
                in_latex_bib = True
                zone = "bibliography_section"
            elif re.search(r"\\end\{thebibliography\}", s):
                in_latex_bib = False
                zone = "body"
            elif in_latex_bib:
                zone = "bibliography_section"
                bib_entries_raw.append({"line": idx, "text": ln})
            elif re.search(r"\\appendix\b", s):
                in_latex_appendix = True
                zone = "appendix"
            elif re.search(r"\\caption\b", s):
                zone = "table_caption" if re.search(r"\\begin\{table", "\n".join(lines[max(0, idx - 5) : idx])) else "figure_caption"
            elif re.search(r"\\footnote\b", s):
                zone = "footnote"
            else:
                zone = "appendix" if in_latex_appendix else "body"
        elif detected_fmt == "jats_xml":
            if "<ref-list" in s:
                in_jats_reflist = True
            if in_jats_reflist:
                zone = "bibliography_section"
                bib_entries_raw.append({"line": idx, "text": ln})
                if "</ref-list>" in s:
                    in_jats_reflist = False
            elif "<fig" in s:
                zone = "figure_caption"
            elif "<table-wrap" in s:
                zone = "table_caption"
            elif "<fn" in s:
                zone = "footnote"
            elif "<app" in s:
                zone = "appendix"
            else:
                zone = "body"
        else:
            zone = _classify_zone_markdown(ln, current_zone)
            current_zone = zone
            if zone == "bibliography_section" and not _BIB_HEADING_RE.match(s) and s:
                bib_entries_raw.append({"line": idx, "text": ln})

        if zone != "bibliography_section":
            found = _scan_line_anchors(ln, idx, zone, detected_fmt)
            for a in found:
                anchors.append(a)
                zone_counts[zone] = zone_counts.get(zone, 0) + 1

    return {
        "format": detected_fmt,
        "anchors": anchors,
        "zone_counts": zone_counts,
        "bibliography_raw_lines": bib_entries_raw,
        "has_bibliography_section": len(bib_entries_raw) > 0,
    }


def _match_author_year_token_to_canonical(token: str, canonical_records: list[dict]) -> str | None:
    """Match an author-year token like 'Zhang et al., 2024a' or 'Smith & Jones, 2023' to canonical_id."""
    m = re.match(r"^(.+?)\s*[,，]\s*((?:1[89]\d{2}|20[0-3]\d))([a-z]?)$", token.strip())
    if not m:
        return None
    auth_part = m.group(1).strip().lower()
    yr = m.group(2)
    suf = m.group(3)
    # Extract first surname word
    first_tok = re.split(r"[\s&和]+", auth_part.replace("et al.", "").replace("等", "").strip())[0]
    cands = []
    for rec in canonical_records:
        if str(rec.get("year") or "") != yr:
            continue
        if suf and (rec.get("year_suffix") or "") != suf:
            continue
        authors = rec.get("authors") or []
        if not authors:
            continue
        a0 = authors[0]
        fam = (a0.get("family") or "").strip().lower()
        raw = (a0.get("raw") or "").replace(" ", "").lower()
        if first_tok and (first_tok == fam or raw.startswith(first_tok) or first_tok in raw):
            cands.append(rec)
    if len(cands) == 1:
        return cands[0].get("canonical_id")
    if len(cands) > 1:
        if suf:
            for c in cands:
                if c.get("year_suffix") == suf:
                    return c.get("canonical_id")
        if "et al" in auth_part or "等" in auth_part:
            for c in cands:
                if len(c.get("authors") or []) >= 3:
                    return c.get("canonical_id")
        elif any(sep in auth_part for sep in ("&", " and ", "和")):
            sec_m = re.split(r"\s*(?:&|and|和)\s*", auth_part)
            sec_tok = sec_m[1].strip().split()[0] if len(sec_m) > 1 and sec_m[1].strip() else ""
            for c in cands:
                auths = c.get("authors") or []
                if len(auths) == 2:
                    f2 = (auths[1].get("family") or "").strip().lower()
                    r2 = (auths[1].get("raw") or "").replace(" ", "").lower()
                    if not sec_tok or sec_tok == f2 or sec_tok in r2:
                        return c.get("canonical_id")
        else:
            for c in cands:
                if len(c.get("authors") or []) == 1:
                    return c.get("canonical_id")
    return cands[0].get("canonical_id") if cands else None


def _build_old_number_to_canonical_map(scan_res: dict, canonical_records: list[dict], key_redirect_map: dict) -> dict:
    """Infer mapping from old [N] numbers in manuscript bibliography or explicit cite_keys."""
    old_map = {}
    # 1. Prioritize matching raw bibliography lines in the manuscript by number prefix + DOI/title
    for bl in scan_res.get("bibliography_raw_lines", []):
        txt = bl["text"].strip()
        m_num = re.match(r"^(?:\[(\d+)\]|(\d+)\.)\s+(.+)$", txt)
        if not m_num:
            continue
        old_n = int(m_num.group(1) or m_num.group(2))
        if old_n in old_map:
            continue
        body_low = m_num.group(3).lower()
        for rec in canonical_records:
            doi = (rec.get("doi") or "").lower()
            title = (rec.get("title") or "").lower()
            title_alt = (rec.get("title_alt") or "").lower()
            if (doi and doi in body_low) or (title and len(title) > 8 and title[:24] in body_low) or (title_alt and len(title_alt) > 6 and title_alt[:20] in body_low):
                old_map[old_n] = rec.get("canonical_id")
                break

    # 2. Fallback from plain-text cite_keys shaped like "ref_1", "1" (never match canonical_id "ref_001")
    for rec in canonical_records:
        cid = rec.get("canonical_id")
        for ck in (rec.get("cite_keys") or []):
            cks = str(ck).strip()
            if cks == cid or re.fullmatch(r"ref_\d{3,}", cks):
                continue
            m = re.fullmatch(r"(?:ref_)?(\d+)", cks)
            if m:
                old_map.setdefault(int(m.group(1)), cid)

    for k, v in (key_redirect_map or {}).items():
        ks = str(k).strip()
        if ks == v or re.fullmatch(r"ref_\d{3,}", ks):
            continue
        m = re.fullmatch(r"(?:ref_)?(\d+)", ks)
        if m:
            old_map.setdefault(int(m.group(1)), v)

    return old_map


def _reorder_markdown_sections(text: str, section_order: list[str]) -> tuple[str, list[dict]]:
    """Reorder level-1/2 markdown sections while preserving preamble and trailing bibliography."""
    if not section_order:
        return text, []
    lines = text.splitlines(keepends=True)
    sections = []
    cur_title = "__preamble__"
    cur_buf = []
    for ln in lines:
        if re.match(r"^#{1,3}\s+\S", ln):
            sections.append((cur_title, "".join(cur_buf)))
            cur_title = ln.strip().lstrip("#").strip()
            cur_buf = [ln]
        else:
            cur_buf.append(ln)
    sections.append((cur_title, "".join(cur_buf)))

    preamble = [s for s in sections if s[0] == "__preamble__"]
    bib = [s for s in sections if _BIB_HEADING_RE.match(s[0])]
    body = [s for s in sections if s[0] != "__preamble__" and not _BIB_HEADING_RE.match(s[0])]

    ordered_body = []
    used_idx = set()
    for target in section_order:
        t_low = target.strip().lower()
        for i, (stitle, scont) in enumerate(body):
            if i not in used_idx and (t_low in stitle.lower() or stitle.lower() in t_low):
                ordered_body.append((stitle, scont))
                used_idx.add(i)
                break
    for i, item in enumerate(body):
        if i not in used_idx:
            ordered_body.append(item)

    new_text = "".join(c for _, c in (preamble + ordered_body + bib))
    changes = [{
        "change_id": "CHG_REORDER",
        "op": "reorder_sections",
        "zone": "document",
        "before_snippet": " -> ".join(t for t, _ in body),
        "after_snippet": " -> ".join(t for t, _ in ordered_body),
        "canonical_ids": [],
        "reason": "Reordered manuscript sections prior to global citation renumbering.",
    }] if body != ordered_body else []
    return new_text, changes


def _reorder_latex_sections(text: str, section_order: list[str]) -> tuple[str, list[dict]]:
    """Reorder LaTeX \\section{...} blocks while preserving preamble, bibliography, and \\end{document}."""
    if not section_order:
        return text, []
    sec_re = re.compile(r"(?=\\section\*?\{[^\}]+\})")
    bib_pos = text.find("\\begin{thebibliography}")
    end_pos = text.find("\\end{document}")
    tail_pos = bib_pos if bib_pos != -1 else (end_pos if end_pos != -1 else len(text))
    head_body = text[:tail_pos]
    tail = text[tail_pos:]

    parts = sec_re.split(head_body)
    if len(parts) <= 2:
        return text, []
    preamble = parts[0]
    sec_blocks = []
    for p in parts[1:]:
        m = re.match(r"\\section\*?\{([^\}]+)\}", p.strip())
        stitle = m.group(1).strip() if m else ""
        sec_blocks.append((stitle, p))

    ordered = []
    used = set()
    for target in section_order:
        t_low = target.strip().lower()
        for i, (stitle, scont) in enumerate(sec_blocks):
            if i not in used and (t_low in stitle.lower() or stitle.lower() in t_low):
                ordered.append((stitle, scont))
                used.add(i)
                break
    for i, item in enumerate(sec_blocks):
        if i not in used:
            ordered.append(item)

    new_text = preamble + "".join(c for _, c in ordered) + tail
    changes = [{
        "change_id": "CHG_REORDER",
        "op": "reorder_sections",
        "zone": "latex",
        "before_snippet": " -> ".join(t for t, _ in sec_blocks),
        "after_snippet": " -> ".join(t for t, _ in ordered),
        "canonical_ids": [],
        "reason": "Reordered LaTeX sections prior to global citation resynchronization.",
    }] if sec_blocks != ordered else []
    return new_text, changes


def _safe_snippet_window(buf: str, win_start: int, win_end: int) -> str:
    """Adjust slice bounds outward so internal [[CITE:...]] placeholders are never bisected."""
    s_idx = max(0, win_start)
    e_idx = min(len(buf), win_end)
    for m in re.finditer(r"\[\[CITE:[^\]]+\]\]", buf):
        if m.start() < s_idx < m.end():
            s_idx = m.start()
        if m.start() < e_idx < m.end():
            e_idx = m.end()
    return buf[s_idx:e_idx].replace("\n", " ")


def _insert_citation_into_text(text: str, anchor_phrase: str, marker: str, target_style: str = "") -> tuple[str, bool, str, str]:
    """Insert citation marker right before terminal punctuation of the matched sentence or after phrase."""
    if not anchor_phrase or anchor_phrase not in text:
        return text, False, "", ""
    idx = text.find(anchor_phrase)
    end_idx = idx + len(anchor_phrase)
    is_gbt_cjk = (target_style or "").lower().startswith("gbt7714") and bool(re.search(r"[\u4e00-\u9fff]", anchor_phrase))
    # If anchor ends with sentence-ending punctuation, place marker right before it
    tail_punct_m = re.search(r"([.?!。！？]+)\s*$", anchor_phrase)
    if tail_punct_m:
        ins_at = idx + tail_punct_m.start()
        prev_c = text[ins_at - 1 : ins_at] if ins_at > 0 else ""
        if is_gbt_cjk or prev_c in (" ", "\t", "(", "（") or re.search(r"[\u4e00-\u9fff]", prev_c):
            sep = ""
        else:
            sep = " "
        new_t = text[:ins_at] + sep + marker + text[ins_at:]
    else:
        prev_c = text[end_idx - 1 : end_idx] if end_idx > 0 else ""
        if is_gbt_cjk or prev_c in (" ", "\t", "(", "（") or re.search(r"[\u4e00-\u9fff]", prev_c):
            sep = ""
        else:
            sep = " "
        new_t = text[:end_idx] + sep + marker + text[end_idx:]
    before_snip = _safe_snippet_window(text, idx - 15, end_idx + 25)
    after_snip = _safe_snippet_window(new_t, idx - 15, end_idx + len(marker) + 28)
    return new_t, True, before_snip, after_snip


def apply_citation_operations(
    manuscript: dict,
    canonical_records: list[dict],
    operations: list[dict],
    target_style: str,
    key_redirect_map: dict | None = None,
) -> dict:
    """
    Execute surgical citation insertions, replacements, deletions, section reordering,
    and full-manuscript remap/renumbering across all zones + bibliography list.
    """
    if isinstance(manuscript, str):
        text = manuscript
        fmt = _detect_format(text, "auto")
        blocks = None
    else:
        text = manuscript.get("text", "")
        blocks = manuscript.get("blocks")
        if not text and blocks:
            text = "\n\n".join(b.get("text", "") for b in blocks if b.get("text"))
        fmt = _detect_format(text, manuscript.get("format", "auto"))

    st = style_formatter.normalize_style_name(target_style)
    rec_by_cid = {r["canonical_id"]: r for r in canonical_records if r.get("canonical_id")}
    redirect = dict(key_redirect_map or {})
    for r in canonical_records:
        cid = r.get("canonical_id")
        if cid:
            redirect.setdefault(cid, cid)
            if r.get("record_id"):
                redirect.setdefault(r["record_id"], cid)
            for ck in (r.get("cite_keys") or []):
                redirect.setdefault(ck, cid)

    change_records = []
    chg_seq = 0

    def next_chg():
        nonlocal chg_seq
        chg_seq += 1
        return f"CHG_{chg_seq:03d}"

    # Assign author-year suffixes upfront if author-year style
    if st in ("gbt7714_author_year", "apa7"):
        style_formatter.assign_author_year_suffixes(canonical_records, style=st)

    # Step 1: Process non-renumber structural operations first (reorder, insert, replace, delete)
    for op in (operations or []):
        otype = op.get("op")
        if otype == "reorder_sections":
            if fmt in ("markdown", "txt"):
                text, r_chgs = _reorder_markdown_sections(text, op.get("section_order") or [])
                change_records.extend(r_chgs)
            elif fmt == "latex":
                text, r_chgs = _reorder_latex_sections(text, op.get("section_order") or [])
                change_records.extend(r_chgs)

        elif otype == "insert_citation":
            cids = [redirect.get(c, c) for c in (op.get("canonical_ids") or ([op["canonical_id"]] if op.get("canonical_id") else []))]
            cids = [c for c in cids if c in rec_by_cid]
            anchor_phrase = op.get("sentence_anchor") or op.get("exact_span") or ""
            if fmt == "latex":
                keys = [(rec_by_cid[c].get("cite_keys") or [c])[0] for c in cids]
                marker = f"\\cite{{{', '.join(keys)}}}"
            elif st in ("gbt7714_author_year", "apa7"):
                marker = style_formatter.format_intext_citation([rec_by_cid[c] for c in cids], st, narrative=bool(op.get("narrative")))
            else:
                # Insert placeholder token resolved during global remap_and_renumber
                marker = "[[CITE:" + ",".join(cids) + "]]"
            new_t, ok, b_sn, a_sn = _insert_citation_into_text(text, anchor_phrase, marker, target_style=st)
            if ok:
                text = new_t
                change_records.append({
                    "change_id": next_chg(),
                    "op": "insert_citation",
                    "zone": op.get("zone", "body"),
                    "before_snippet": b_sn,
                    "after_snippet": a_sn,
                    "canonical_ids": cids,
                    "reason": op.get("reason", "Inserted citation for unsupported claim."),
                })

        elif otype == "delete_citation":
            target_tok = op.get("raw") or op.get("target") or ""
            if target_tok and target_tok in text:
                new_t = re.sub(r"\s*" + re.escape(target_tok), "", text, count=1)
                change_records.append({
                    "change_id": next_chg(),
                    "op": "delete_citation",
                    "zone": op.get("zone", "body"),
                    "before_snippet": target_tok,
                    "after_snippet": "",
                    "canonical_ids": [],
                    "reason": op.get("reason", "Removed invalid/dangling citation."),
                })
                text = new_t

        elif otype == "replace_citation":
            old_tok = op.get("raw") or op.get("old_target") or ""
            new_cids = [redirect.get(c, c) for c in (op.get("canonical_ids") or ([op["canonical_id"]] if op.get("canonical_id") else []))]
            new_cids = [c for c in new_cids if c in rec_by_cid]
            if old_tok and old_tok in text and new_cids:
                if fmt == "latex":
                    keys = [(rec_by_cid[c].get("cite_keys") or [c])[0] for c in new_cids]
                    rep = f"\\cite{{{', '.join(keys)}}}"
                elif st in ("gbt7714_author_year", "apa7"):
                    rep = style_formatter.format_intext_citation([rec_by_cid[c] for c in new_cids], st)
                else:
                    rep = "[[CITE:" + ",".join(new_cids) + "]]"
                text = text.replace(old_tok, rep, 1)
                change_records.append({
                    "change_id": next_chg(),
                    "op": "replace_citation",
                    "zone": op.get("zone", "body"),
                    "before_snippet": old_tok,
                    "after_snippet": rep,
                    "canonical_ids": new_cids,
                    "reason": op.get("reason", "Replaced mismatched citation."),
                })

    # Step 2: Scan entire manuscript (body + captions + footnotes + appendix) for remap_and_renumber
    scan_res = scan_manuscript_citations(text, fmt=fmt)
    old_num_map = _build_old_number_to_canonical_map(scan_res, canonical_records, redirect)

    # Also allow explicit key_redirect_map integer mappings from operations
    for op in (operations or []):
        if op.get("op") == "remap_and_renumber" and isinstance(op.get("old_number_map"), dict):
            for ok_k, ok_v in op["old_number_map"].items():
                old_num_map[int(ok_k)] = redirect.get(ok_v, ok_v)

    # Collect all occurrences in reading order (including [[CITE:...]] placeholders)
    lines = text.splitlines()
    placeholder_re = re.compile(r"\[\[CITE:([^\]]+)\]\]")

    # Determine where bibliography section starts so we only renumber non-bib zones
    bib_start_line = None
    if scan_res["has_bibliography_section"]:
        bib_lines = [b["line"] for b in scan_res["bibliography_raw_lines"]]
        if bib_lines:
            # Find heading line right above first bib line
            cand_l = bib_lines[0]
            if fmt == "latex":
                for li in range(cand_l - 1, -1, -1):
                    if "\\begin{thebibliography}" in lines[li]:
                        bib_start_line = li + 1
                        break
            else:
                bib_start_line = cand_l
                li = cand_l - 2
                while li >= 0 and not lines[li].strip():
                    li -= 1
                if li >= 0 and _BIB_HEADING_RE.match(lines[li].strip()):
                    bib_start_line = li + 1

    # Walk non-bib lines to discover ordered canonical_ids & rewrite markers
    ordered_cids = []
    cid_to_new_num = {}
    dangling_citations = []
    old_to_new_number_map = {}

    def register_cid(cid: str) -> int | None:
        if cid not in rec_by_cid:
            return None
        if cid not in cid_to_new_num:
            ordered_cids.append(cid)
            cid_to_new_num[cid] = len(ordered_cids)
        return cid_to_new_num[cid]

    # Canonical bib key for LaTeX
    canon_bib_key = {}
    used_bib_keys = set()
    for r in canonical_records:
        cid = r["canonical_id"]
        # Pick primary non-dup key or generate clean one
        chosen = None
        for ck in (r.get("cite_keys") or []):
            if ck and ck not in used_bib_keys:
                chosen = ck
                break
        if not chosen:
            chosen = cid
        used_bib_keys.add(chosen)
        canon_bib_key[cid] = chosen

    updated_lines = []
    running_zone = "body"
    for l_idx, ln in enumerate(lines, 1):
        if bib_start_line is not None and l_idx >= bib_start_line:
            updated_lines.append(ln)
            continue

        new_ln = ln
        # First resolve [[CITE:cid1,cid2]] placeholders
        def _rep_placeholder(m):
            cids_here = [c.strip() for c in m.group(1).split(",") if c.strip()]
            nums = []
            recs_here = []
            for c in cids_here:
                num = register_cid(c)
                if num is not None:
                    nums.append(num)
                    recs_here.append(rec_by_cid[c])
            if not nums:
                return ""
            return style_formatter.format_intext_citation(recs_here, st, numbers=nums)

        if fmt == "latex":
            def _rep_latex(m):
                cmd = m.group(1)
                raw_keys = [k.strip() for k in m.group(2).split(",") if k.strip()]
                resolved_keys = []
                resolved_cids = []
                for rk in raw_keys:
                    cid = redirect.get(rk)
                    if cid and cid in rec_by_cid:
                        register_cid(cid)
                        ck_out = canon_bib_key[cid]
                        if ck_out not in resolved_keys:
                            resolved_keys.append(ck_out)
                            resolved_cids.append(cid)
                    else:
                        dangling_citations.append({"raw": rk, "line": l_idx, "zone": "latex"})
                        if rk not in resolved_keys:
                            resolved_keys.append(rk)
                new_tok = f"{cmd}{{{', '.join(resolved_keys)}}}"
                if new_tok != m.group(0):
                    change_records.append({
                        "change_id": next_chg(),
                        "op": "remap_and_renumber",
                        "zone": "latex",
                        "before_snippet": m.group(0),
                        "after_snippet": new_tok,
                        "canonical_ids": resolved_cids,
                        "reason": "Remapped duplicate/redirected LaTeX citation keys.",
                    })
                return new_tok

            new_ln = _LATEX_CITE_RE.sub(_rep_latex, new_ln)
        else:
            running_zone = _classify_zone_markdown(ln, running_zone)
            zone = running_zone
            anchors = _scan_line_anchors(new_ln, l_idx, zone, fmt)
            ph_tokens = [
                {
                    "kind": "placeholder",
                    "raw": m.group(0),
                    "cids": [c.strip() for c in m.group(1).split(",") if c.strip()],
                    "start": m.start(),
                    "end": m.end(),
                    "zone": zone,
                }
                for m in placeholder_re.finditer(new_ln)
            ]
            all_line_tokens = sorted(anchors + ph_tokens, key=lambda x: x["start"])

            # Pass 1 (left-to-right): register canonical_ids strictly in reading order
            for tok in all_line_tokens:
                if tok["kind"] == "placeholder":
                    for c in tok["cids"]:
                        register_cid(c)
                elif tok["kind"] == "numeric":
                    for old_n in tok["numbers"]:
                        cid = old_num_map.get(old_n)
                        if cid and cid in rec_by_cid:
                            new_n = register_cid(cid)
                            old_to_new_number_map[str(old_n)] = new_n
                elif tok["kind"] == "author_year":
                    for sub_k in tok["keys"]:
                        cid = _match_author_year_token_to_canonical(sub_k, canonical_records)
                        if cid and cid in rec_by_cid:
                            register_cid(cid)

            # Pass 2 (right-to-left): replace markers preserving character offsets
            for tok in reversed(all_line_tokens):
                if tok["kind"] == "placeholder":
                    cids_here = [c for c in tok["cids"] if c in cid_to_new_num]
                    if cids_here:
                        nums = [cid_to_new_num[c] for c in cids_here]
                        recs_here = [rec_by_cid[c] for c in cids_here]
                        rep = style_formatter.format_intext_citation(recs_here, st, numbers=nums)
                        new_ln = new_ln[: tok["start"]] + rep + new_ln[tok["end"] :]
                elif tok["kind"] == "numeric":
                    cids_here = []
                    unresolved = False
                    for old_n in tok["numbers"]:
                        cid = old_num_map.get(old_n)
                        if cid and cid in rec_by_cid:
                            if cid not in cids_here:
                                cids_here.append(cid)
                        else:
                            unresolved = True
                            dangling_citations.append({"raw": tok["raw"], "number": old_n, "line": l_idx, "zone": tok["zone"]})
                    if not unresolved and cids_here:
                        nums = [cid_to_new_num[c] for c in cids_here]
                        recs_here = [rec_by_cid[c] for c in cids_here]
                        rep = style_formatter.format_intext_citation(recs_here, st, numbers=nums)
                        if tok.get("superscript_caret") and st in ("gbt7714_numeric", "nature"):
                            rep = "^" + rep
                        if rep != tok["raw"]:
                            new_ln = new_ln[: tok["start"]] + rep + new_ln[tok["end"] :]
                            change_records.append({
                                "change_id": next_chg(),
                                "op": "remap_and_renumber",
                                "zone": tok["zone"],
                                "before_snippet": tok["raw"],
                                "after_snippet": rep,
                                "canonical_ids": cids_here,
                                "reason": "Synchronized citation number/style across manuscript zone.",
                            })
                elif tok["kind"] == "author_year":
                    cids_here = []
                    for sub_k in tok["keys"]:
                        cid = _match_author_year_token_to_canonical(sub_k, canonical_records)
                        if cid and cid in rec_by_cid:
                            if cid not in cids_here:
                                cids_here.append(cid)
                        else:
                            dangling_citations.append({"raw": tok["raw"], "token": sub_k, "line": l_idx, "zone": tok["zone"]})
                    if cids_here:
                        nums = [cid_to_new_num[c] for c in cids_here]
                        recs_here = [rec_by_cid[c] for c in cids_here]
                        rep = style_formatter.format_intext_citation(recs_here, st, numbers=nums, narrative=bool(tok.get("narrative")))
                        if rep != tok["raw"]:
                            new_ln = new_ln[: tok["start"]] + rep + new_ln[tok["end"] :]
                            change_records.append({
                                "change_id": next_chg(),
                                "op": "remap_and_renumber",
                                "zone": tok["zone"],
                                "before_snippet": tok["raw"],
                                "after_snippet": rep,
                                "canonical_ids": cids_here,
                                "reason": "Synchronized author-year citation formatting/disambiguation.",
                            })

        updated_lines.append(new_ln)

    # Resolve any internal [[CITE:...]] placeholders inside change_records snippets
    def _resolve_snippet_placeholders(snip: str) -> str:
        if not snip or "[[CITE:" not in snip:
            return snip
        def _sub_ph(m_ph):
            raw_cids = [c.strip() for c in m_ph.group(1).split(",") if c.strip()]
            cids_ok = [c for c in raw_cids if c in rec_by_cid]
            if not cids_ok:
                return m_ph.group(0)
            if fmt == "latex":
                keys = [canon_bib_key.get(c, (rec_by_cid[c].get("cite_keys") or [c])[0]) for c in cids_ok]
                return f"\\cite{{{', '.join(keys)}}}"
            nums_ok = [cid_to_new_num[c] for c in cids_ok if c in cid_to_new_num]
            recs_ok = [rec_by_cid[c] for c in cids_ok]
            return style_formatter.format_intext_citation(recs_ok, st, numbers=nums_ok or None)
        return placeholder_re.sub(_sub_ph, snip)

    for chg in change_records:
        if "before_snippet" in chg:
            chg["before_snippet"] = _resolve_snippet_placeholders(chg["before_snippet"])
        if "after_snippet" in chg:
            chg["after_snippet"] = _resolve_snippet_placeholders(chg["after_snippet"])

    # Order bibliography records
    if st in ("gbt7714_author_year", "apa7"):
        cited_recs = [rec_by_cid[c] for c in ordered_cids]
        cited_recs.sort(key=style_formatter.author_year_sort_key)
        bib_records_ordered = cited_recs
    else:
        bib_records_ordered = [rec_by_cid[c] for c in ordered_cids]

    uncited_canonical_ids = [r["canonical_id"] for r in canonical_records if r.get("canonical_id") not in cid_to_new_num]
    in_ms_bib_cids = set(old_num_map.values())
    if fmt == "latex":
        for bl in scan_res.get("bibliography_raw_lines", []):
            m_bi = re.search(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}", bl["text"])
            if m_bi:
                cid_bi = redirect.get(m_bi.group(1).strip())
                if cid_bi:
                    in_ms_bib_cids.add(cid_bi)
    pruned_uncited_ids = [c for c in uncited_canonical_ids if c in in_ms_bib_cids]

    # Render synchronized bibliography section
    formatted_bib_entries = [
        style_formatter.format_bibliography_entry(r, st, index=i)
        for i, r in enumerate(bib_records_ordered, 1)
    ]

    updated_bib_text = ""
    if fmt == "latex":
        # Generate synced .bib content for external bibliography or rewrite thebibliography
        bib_recs_for_export = bib_records_ordered if bib_records_ordered else canonical_records
        for r in bib_recs_for_export:
            cid = r["canonical_id"]
            if cid in canon_bib_key:
                r_copy = dict(r)
                r_copy["cite_keys"] = [canon_bib_key[cid]]
        updated_bib_text = style_formatter.export_bibtex([
            {**r, "cite_keys": [canon_bib_key.get(r["canonical_id"], r["canonical_id"])]}
            for r in bib_recs_for_export
        ])

        if re.search(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", "\n".join(updated_lines), flags=re.S):
            bib_items_tex = ["\\begin{thebibliography}{99}"]
            for i, r in enumerate(bib_recs_for_export, 1):
                ck = canon_bib_key.get(r["canonical_id"], r["canonical_id"])
                entry_txt = style_formatter.format_bibliography_entry(r, st, index=None)
                entry_txt = re.sub(r"\*\*([^*\n]+?)\*\*", r"\\textbf{\1}", entry_txt)
                entry_txt = re.sub(r"(?<!\*)\*([^*\s](?:[^*\n]*?[^*\s])?)\*(?!\*)", r"\\emph{\1}", entry_txt)
                bib_items_tex.append(f"\\bibitem{{{ck}}} {entry_txt}")
            bib_items_tex.append("\\end{thebibliography}")
            joined = "\n".join(updated_lines)
            updated_text = re.sub(
                r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}",
                lambda _m: "\n".join(bib_items_tex),
                joined,
                flags=re.S,
            )
        else:
            updated_text = "\n".join(updated_lines) + "\n"
    else:
        has_cjk_doc = bool(re.search(r"[\u4e00-\u9fff]", text))
        bib_heading = "## 参考文献" if (st.startswith("gbt7714") or has_cjk_doc) else "## References"
        if bib_start_line is not None:
            head_lines = updated_lines[: bib_start_line - 1]
            # Preserve original heading text if present
            orig_h = lines[bib_start_line - 1].strip()
            if _BIB_HEADING_RE.match(orig_h):
                bib_heading = orig_h
            body_part = "\n".join(head_lines).rstrip()
        else:
            body_part = "\n".join(updated_lines).rstrip()

        if formatted_bib_entries:
            updated_text = body_part + "\n\n" + bib_heading + "\n\n" + "\n".join(formatted_bib_entries) + "\n"
        else:
            updated_text = body_part + "\n"

    uncited_in_manuscript_bib_ids = []
    if fmt == "latex":
        out_bib_keys = set(re.findall(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}", updated_text))
        for c in pruned_uncited_ids:
            ck = canon_bib_key.get(c, c)
            if ck in out_bib_keys:
                uncited_in_manuscript_bib_ids.append(c)

    # Optional structured block mirror
    updated_blocks = []
    if blocks:
        for b in blocks:
            b_copy = dict(b)
            updated_blocks.append(b_copy)

    return {
        "format": fmt,
        "target_style": st,
        "updated_text": updated_text,
        "updated_blocks": updated_blocks,
        "ordered_canonical_ids": ordered_cids,
        "bibliography_canonical_ids": [r["canonical_id"] for r in bib_records_ordered],
        "old_to_new_number_map": old_to_new_number_map,
        "dangling_citations": dangling_citations,
        "uncited_canonical_ids": uncited_canonical_ids,
        "uncited_in_manuscript_bib_ids": uncited_in_manuscript_bib_ids,
        "formatted_bibliography": formatted_bib_entries,
        "updated_bib_text": updated_bib_text,
        "change_records": change_records,
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Surgical Manuscript Citation Synchronizer")
    parser.add_argument("--manuscript", required=True, help="Path to manuscript (.md/.tex/.txt)")
    parser.add_argument("--records-json", required=True, help="Canonical records JSON")
    parser.add_argument("--style", default="gbt7714_numeric")
    args = parser.parse_args()
    txt = open(args.manuscript, "r", encoding="utf-8").read()
    recs_data = json.load(open(args.records_json, "r", encoding="utf-8"))
    recs = recs_data.get("canonical_records", recs_data.get("records", recs_data)) if isinstance(recs_data, dict) else recs_data
    res = apply_citation_operations({"text": txt, "format": "auto"}, recs, [{"op": "remap_and_renumber"}], args.style)
    print(json.dumps({k: v for k, v in res.items() if k != "updated_text"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
