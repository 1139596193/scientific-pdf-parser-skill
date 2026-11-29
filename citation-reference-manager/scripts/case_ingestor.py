#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
case_ingestor.py - Multi-Format Role Classifier, SHA-256 Snapshotter & Budget-Adaptive Claim Slicer.
Supports Harbor standard directories (case.json + task.md + attachments) and standalone CLI paths.
Top-level imports are strictly restricted to Python standard library.
"""

import argparse
import hashlib
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import bib_parser
import docx_citation
import manuscript_sync
import pdf_engine
import style_formatter

CJK_RE = re.compile(r"[\u4e00-\u9fff]")

_CLAIM_CUE_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*%|p\s*[<=>]\s*0\.\d+|outperform|demonstrate|show[ns]?|achieve[ds]?|improve[ds]?|reduce[ds]?|表明|证明|显著|优于|提高|提升|降低|减少|实现)",
    re.I,
)


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return ""


def _read_text_auto(path: str) -> str:
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _extract_jats_manuscript(xml_text: str) -> tuple[str, list[dict]]:
    import xml.etree.ElementTree as ET
    paras = []
    try:
        root = ET.fromstring(xml_text)
        title_el = root.find(".//article-title")
        if title_el is not None:
            t = "".join(title_el.itertext()).strip()
            if t:
                paras.append(f"# {t}")
        body_el = root.find(".//body")
        if body_el is not None:
            for sec in body_el.findall(".//sec"):
                st = sec.find("title")
                if st is not None:
                    st_txt = "".join(st.itertext()).strip()
                    if st_txt:
                        paras.append(f"## {st_txt}")
                for p in sec.findall("p"):
                    pt = "".join(p.itertext()).strip()
                    if pt:
                        paras.append(pt)
            if len(paras) <= 1:
                for p in body_el.findall(".//p"):
                    pt = "".join(p.itertext()).strip()
                    if pt:
                        paras.append(pt)
    except Exception:
        pass
    refs = bib_parser.parse_bibliography_text(xml_text, fmt_hint="jats").get("records", [])
    return "\n\n".join(paras), refs


def _extract_pdf_references_from_blocks(sdoc: dict, reading_md: str) -> str:
    """Extract clean reference list text from PDF structured blocks (stopping before Appendix)."""
    blocks = (sdoc or {}).get("blocks") or []
    ref_lines = []
    in_refs = False
    for b in blocks:
        txt = (b.get("text") or "").strip()
        if not txt:
            continue
        if not in_refs:
            if re.match(r"^(?:\d+(?:\.\d+)*\.?\s+)?(?:References?|Bibliography|参考文献)\s*$", txt, re.I):
                in_refs = True
            continue
        if re.match(r"^(?:Appendix(?:\s+[A-Z0-9]+)?|附录|Acknowledg[e]?ments?|致谢)\b", txt, re.I) and len(txt) < 90:
            break
        ref_lines.append(txt)
    if ref_lines:
        return "\n".join(ref_lines)
    # Fallback to reading_md with block-id prefixes stripped
    _, md_refs = _split_pdf_references_section(reading_md)
    if md_refs:
        cleaned = [re.sub(r"^\[p\d+(?:-p\d+)?\|b_[^\]]+\]\s*", "", ln.strip()) for ln in md_refs.splitlines()]
        return "\n".join(ln for ln in cleaned if ln)
    return ""


def _split_pdf_references_section(full_text: str) -> tuple[str, str]:
    """Split extracted PDF reading text into (body_text, references_text)."""
    lines = full_text.splitlines()
    ref_idx = None
    for idx, ln in enumerate(lines):
        if re.match(r"^(?:#{1,4}\s*)?(?:\d+(?:\.\d+)*\.?\s+)?(?:References?|Bibliography|参考文献)\s*$", ln.strip(), re.I):
            ref_idx = idx
            break
    if ref_idx is None:
        return full_text, ""
    return "\n".join(lines[:ref_idx]), "\n".join(lines[ref_idx:])


def _classify_file_role(path: str, rel_path: str) -> tuple[str, str]:
    """Classify input file into bibliography | manuscript | evidence_sources | unreadable_or_corrupt."""
    ext = os.path.splitext(path)[1].lower()
    low_rel = rel_path.lower().replace("\\", "/")
    fname = os.path.basename(low_rel)

    if ext == ".bib":
        return "bibliography", "bibtex"
    if ext == ".ris":
        return "bibliography", "ris"
    if ext == ".enw":
        return "bibliography", "enw"
    if ext == ".csl":
        return "bibliography", "csl_json"

    if ext == ".json":
        try:
            obj = json.loads(_read_text_auto(path))
            if isinstance(obj, list) or (isinstance(obj, dict) and ("references" in obj or "items" in obj)):
                return "bibliography", "csl_json"
        except Exception:
            pass
        return "evidence_sources", "json"

    if ext == ".xml":
        txt = _read_text_auto(path)[:4000]
        if "<records" in txt and "<record" in txt:
            return "bibliography", "endnote_xml"
        if "<article" in txt or "<body" in txt:
            return "manuscript", "jats_xml"
        if "<ref-list" in txt:
            return "bibliography", "jats"
        return "evidence_sources", "xml"

    if ext in (".tex", ".docx"):
        return "manuscript", ext.lstrip(".")

    if ext in (".txt", ".md"):
        sample = _read_text_auto(path)[:2500]
        fmt_probe = bib_parser.detect_bibliography_format(sample, source_file=fname)
        if fmt_probe in ("bibtex", "ris", "enw", "cnki", "csl_json"):
            return "bibliography", fmt_probe
        if any(k in low_rel for k in ("/sources/", "/evidence/", "/abstracts/", "evidence_", "source_")):
            return "evidence_sources", ext.lstrip(".")
        if any(k in fname for k in ("bib", "ref", "cnki", "library", "export")) and not any(k in fname for k in ("manuscript", "draft", "paper")):
            return "bibliography", fmt_probe
        return "manuscript", "markdown" if ext == ".md" else "txt"

    if ext == ".pdf":
        if any(k in low_rel for k in ("/sources/", "/evidence/", "/refs_pdf/", "source_", "evidence_")):
            return "evidence_sources", "pdf"
        return "pdf_candidate", "pdf"

    return "unreadable_or_corrupt", ext.lstrip(".") or "unknown"


def _infer_target_style(explicit_style: str, task_text: str, case_data: dict, manuscript_text: str, fmt: str) -> str:
    if explicit_style and explicit_style not in ("", "auto", None):
        return style_formatter.normalize_style_name(explicit_style)

    combined = "\n".join([
        str(task_text or ""),
        str((case_data or {}).get("target_style") or ""),
        str((case_data or {}).get("citation_style") or ""),
        str((case_data or {}).get("style") or ""),
        str((case_data or {}).get("instructions") or ""),
    ]).lower()

    if any(k in combined for k in ("著者—出版年", "著者-出版年", "author-year", "author_year", "gbt7714_author_year")):
        return "gbt7714_author_year"
    if any(k in combined for k in ("gb/t 7714", "gbt7714", "7714", "顺序编码")):
        return "gbt7714_numeric"
    if any(k in combined for k in ("apa7", "apa 7", "apa 第7", "apa第7", "apa")):
        return "apa7"
    if "ieee" in combined or (fmt == "latex" and "ieeetran" in (manuscript_text or "").lower()):
        return "ieee"
    if "nature" in combined:
        return "nature"
    if "vancouver" in combined:
        return "vancouver"

    # Language-based fallback
    cjk_cnt = len(CJK_RE.findall(manuscript_text or ""))
    if cjk_cnt >= 20:
        return "gbt7714_numeric"
    return "apa7"


def _infer_required_actions(task_text: str, case_data: dict) -> list[str]:
    combined = (str(task_text or "") + " " + json.dumps(case_data or {}, ensure_ascii=False)).lower()
    actions = []
    checks = [
        ("insert", ("插入", "插引", "insert", "cite_missing")),
        ("renumber", ("编号", "重排", "调序", "renumber", "reorder")),
        ("dedup", ("去重", "合并", "归并", "dedup", "merge")),
        ("convert", ("格式", "转换", "gb/t", "apa", "ieee", "nature", "vancouver", "convert", "format")),
        ("verify", ("核验", "一致", "伪造", "错配", "verify", "audit", "claim")),
        ("sync", ("同步", "sync", "bibliography")),
    ]
    for act, kws in checks:
        if any(k in combined for k in kws):
            actions.append(act)
    return actions or ["dedup", "renumber", "convert", "verify", "sync"]


def _slice_claim_batches(manuscript_text: str, fmt: str, batch_size: int = 10) -> list[dict]:
    """Slice cited claims and strong uncited quantitative claims into budget-friendly batches."""
    if not manuscript_text or not manuscript_text.strip():
        return []
    lines = manuscript_text.splitlines()
    items = []
    in_bib = False
    c_seq = 0

    for l_idx, ln in enumerate(lines, 1):
        s = ln.strip()
        if not s:
            continue
        if manuscript_sync._BIB_HEADING_RE.match(s) or "\\begin{thebibliography}" in s:
            in_bib = True
            continue
        if "\\end{thebibliography}" in s:
            in_bib = False
            continue
        if in_bib:
            continue
        if re.match(r"^#{1,6}\s+", s) or re.match(r"^\\(?:documentclass|usepackage|title|begin|end|section|subsection)\b", s):
            continue

        sents = re.split(r"(?<=[.?!。！？])\s+|(?<=[。！？])", s)
        for sent in sents:
            sent = sent.strip()
            if len(sent) < 12:
                continue
            anchors = manuscript_sync._scan_line_anchors(sent, l_idx, "body", fmt)
            has_cite = len(anchors) > 0
            needs_cite_cand = (not has_cite) and bool(_CLAIM_CUE_RE.search(sent))
            if has_cite or needs_cite_cand:
                c_seq += 1
                items.append({
                    "claim_id": f"CLM_{c_seq:03d}",
                    "line": l_idx,
                    "has_citation": has_cite,
                    "candidate_needs_citation": needs_cite_cand,
                    "markers": [a["raw"] for a in anchors],
                    "text": sent,
                })

    batches = []
    for i in range(0, len(items), max(1, batch_size)):
        batches.append({
            "batch_index": len(batches),
            "claims": items[i : i + batch_size],
        })
    return batches


def _safe_rel_path(path: str, base_dir: str | None) -> str:
    if base_dir:
        try:
            rel = os.path.relpath(path, base_dir).replace("\\", "/")
            if not rel.startswith(".."):
                return rel
        except Exception:
            pass
    return os.path.basename(path)


def ingest_case(
    input_dir: str | None = None,
    case_json_path: str | None = None,
    manuscript_paths: list[str] | None = None,
    bib_paths: list[str] | None = None,
    source_paths: list[str] | None = None,
    target_style: str = "auto",
    task_text_override: str = "",
) -> dict:
    """
    Ingest Harbor directory or standalone CLI files into a normalized ingestion manifest
    with SHA-256 source snapshots, role classification, parsed records, and claim batches.
    """
    ingestion_warnings = []
    blocked_reasons = []
    case_data = {}
    task_text = task_text_override or ""

    base_dir = os.path.abspath(input_dir) if (input_dir and os.path.isdir(input_dir)) else None
    if not case_json_path and base_dir:
        cand_cj = os.path.join(base_dir, "case.json")
        if os.path.isfile(cand_cj):
            case_json_path = cand_cj

    if case_json_path and os.path.isfile(case_json_path):
        try:
            case_data = json.loads(_read_text_auto(case_json_path))
            if not base_dir:
                base_dir = os.path.dirname(os.path.abspath(case_json_path))
        except Exception as e:
            ingestion_warnings.append(f"Failed to parse case.json: {e}")

    if not task_text and base_dir:
        cand_tm = os.path.join(base_dir, "task.md")
        if os.path.isfile(cand_tm):
            task_text = _read_text_auto(cand_tm)

    case_id = str(case_data.get("case_id") or (os.path.basename(base_dir) if base_dir else "standalone_case"))

    # Collect candidate files
    discovered = []
    seen_abs = set()

    def add_file(p, forced_role=None):
        if not p:
            return
        ap = os.path.abspath(p)
        if not os.path.isfile(ap):
            if os.path.exists(ap):
                return
            ingestion_warnings.append(f"Referenced file missing: {os.path.basename(p)}")
            return
        if ap in seen_abs:
            return
        seen_abs.add(ap)
        discovered.append((ap, forced_role))

    for mp in (manuscript_paths or []):
        add_file(mp, "manuscript")
    for bp in (bib_paths or []):
        add_file(bp, "bibliography")
    for sp in (source_paths or []):
        add_file(sp, "evidence_sources")

    # Collect paths mentioned inside case.json
    if case_data and base_dir:
        def _walk_json_paths(obj):
            if isinstance(obj, str) and ("." in obj or "/" in obj or "\\" in obj) and len(obj) < 240:
                cand = obj if os.path.isabs(obj) else os.path.join(base_dir, obj)
                if os.path.isfile(cand):
                    add_file(cand)
            elif isinstance(obj, list):
                for it in obj:
                    _walk_json_paths(it)
            elif isinstance(obj, dict):
                for k, v in obj.items():
                    if k not in ("output_contract", "case_id", "instructions"):
                        _walk_json_paths(v)
        _walk_json_paths(case_data)

    # Walk input_dir if present
    if base_dir and os.path.isdir(base_dir):
        for root, dirs, files in os.walk(base_dir):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for fn in sorted(files):
                if fn in ("case.json", "task.md"):
                    continue
                add_file(os.path.join(root, fn))

    # Classify files and resolve pdf_candidate -> manuscript vs evidence_sources
    classified = []
    has_non_pdf_manuscript = False
    for ap, forced_role in discovered:
        rel = _safe_rel_path(ap, base_dir)
        if forced_role:
            _auto_role, fmt = _classify_file_role(ap, rel)
            role = forced_role
        else:
            role, fmt = _classify_file_role(ap, rel)
        if role == "manuscript":
            has_non_pdf_manuscript = True
        classified.append({"abs_path": ap, "rel_path": rel, "role": role, "fmt": fmt})

    # Promote first pdf_candidate to manuscript if no non-PDF manuscript exists
    promoted_pdf = False
    for item in classified:
        if item["role"] == "pdf_candidate":
            if not has_non_pdf_manuscript and not promoted_pdf:
                item["role"] = "manuscript"
                promoted_pdf = True
            else:
                item["role"] = "evidence_sources"

    source_snapshots = []
    bib_records_all = []
    evidence_texts = {}
    manuscript_info = {
        "source_file": "",
        "format": "markdown",
        "text": "",
        "blocks": [],
        "embedded_bib_records": [],
        "docx_meta": {},
    }

    rec_seq = 0
    for item in classified:
        ap = item["abs_path"]
        rel = item["rel_path"]
        role = item["role"]
        fmt = item["fmt"]
        sz = os.path.getsize(ap)
        sha = _sha256_file(ap)

        if sz == 0:
            role = "unreadable_or_corrupt"
            ingestion_warnings.append(f"Empty 0-byte file: {rel}")
            if not manuscript_info["text"]:
                blocked_reasons.append(f"Empty input file: {rel}")

        elif role == "bibliography":
            parsed = bib_parser.parse_bibliography_file(ap, fmt_hint=fmt if fmt != "unknown" else "auto")
            fmt = parsed.get("detected_format", fmt)
            ingestion_warnings.extend(parsed.get("parse_warnings") or [])
            for r in parsed.get("records") or []:
                rec_seq += 1
                r_copy = dict(r)
                r_copy["record_id"] = f"src_{rec_seq:03d}"
                r_copy["source_file"] = rel
                bib_records_all.append(r_copy)

        elif role == "manuscript":
            if fmt == "pdf":
                diag = pdf_engine.diagnose_pdf(ap)
                if diag.get("is_corrupted") or diag.get("status") != "success" or diag.get("page_count", 0) == 0:
                    role = "unreadable_or_corrupt"
                    msg = f"Corrupt or unreadable PDF manuscript: {rel} ({diag.get('error') or 'corrupted'})"
                    ingestion_warnings.append(msg)
                    blocked_reasons.append(msg)
                else:
                    total_chars = sum(p.get("char_count", 0) for p in diag.get("pages", []))
                    if total_chars < 20:
                        role = "unreadable_or_corrupt"
                        msg = f"Blank or scanned PDF with insufficient extractable text ({total_chars} chars): {rel}"
                        ingestion_warnings.append(msg)
                        blocked_reasons.append(msg)
                    else:
                        sdoc, reading_md = pdf_engine.parse_layout(ap)
                        ref_txt = _extract_pdf_references_from_blocks(sdoc, reading_md)
                        manuscript_info["source_file"] = rel
                        manuscript_info["format"] = "markdown"
                        manuscript_info["text"] = reading_md
                        manuscript_info["blocks"] = sdoc.get("blocks", [])
                        if ref_txt:
                            emb = bib_parser.parse_bibliography_text(ref_txt, source_file=rel, fmt_hint="plain_text")
                            for r in emb.get("records") or []:
                                rec_seq += 1
                                r_copy = dict(r)
                                r_copy["record_id"] = f"src_{rec_seq:03d}"
                                manuscript_info["embedded_bib_records"].append(r_copy)
            elif fmt == "docx":
                ex = docx_citation.extract_docx_structured(ap)
                if ex.get("status") != "ok":
                    role = "unreadable_or_corrupt"
                    msg = f"Corrupt DOCX manuscript: {rel} ({ex.get('warnings')})"
                    ingestion_warnings.append(msg)
                    blocked_reasons.append(msg)
                else:
                    manuscript_info["source_file"] = rel
                    manuscript_info["format"] = "docx"
                    manuscript_info["blocks"] = ex.get("blocks", [])
                    manuscript_info["docx_meta"] = {
                        "footnotes": ex.get("footnotes", []),
                        "comments": ex.get("comments", {}),
                        "styles": ex.get("styles", []),
                    }
                    # Build clean text representation preserving headings, paragraphs, tables, and placing footnotes before References
                    lines_md = []
                    ref_hdr_idx = None
                    bib_hdr_re = re.compile(r"^(?:References?|Bibliography|Works\s+Cited|参考文献)\s*$", re.I)
                    for b in ex.get("blocks", []):
                        bt = b.get("block_type")
                        txt = b.get("text", "")
                        if bt == "heading" and bib_hdr_re.match(txt.strip()) and ref_hdr_idx is None:
                            ref_hdr_idx = len(lines_md)
                        if bt == "heading":
                            lines_md.append(f"## {txt}")
                        else:
                            lines_md.append(txt)
                    fn_lines = [f"[^{fn['footnote_id']}]: {fn['text']}" for fn in ex.get("footnotes", [])]
                    if fn_lines:
                        if ref_hdr_idx is not None:
                            lines_md = lines_md[:ref_hdr_idx] + fn_lines + lines_md[ref_hdr_idx:]
                        else:
                            lines_md.extend(fn_lines)
                    manuscript_info["text"] = "\n\n".join(lines_md)
            elif fmt == "jats_xml":
                raw_xml = _read_text_auto(ap)
                ms_txt, emb_refs = _extract_jats_manuscript(raw_xml)
                manuscript_info["source_file"] = rel
                manuscript_info["format"] = "markdown"
                manuscript_info["text"] = ms_txt
                for r in emb_refs:
                    rec_seq += 1
                    r_copy = dict(r)
                    r_copy["record_id"] = f"src_{rec_seq:03d}"
                    r_copy["source_file"] = rel
                    manuscript_info["embedded_bib_records"].append(r_copy)
            else:
                txt = _read_text_auto(ap)
                manuscript_info["source_file"] = rel
                manuscript_info["format"] = "latex" if fmt == "tex" else fmt
                manuscript_info["text"] = txt
                if fmt == "tex" and "\\begin{thebibliography}" in txt:
                    emb = bib_parser.parse_bibliography_text(txt, source_file=rel, fmt_hint="latex_bibitem")
                    for r in emb.get("records") or []:
                        rec_seq += 1
                        r_copy = dict(r)
                        r_copy["record_id"] = f"src_{rec_seq:03d}"
                        manuscript_info["embedded_bib_records"].append(r_copy)
                elif fmt in ("markdown", "txt"):
                    _, ref_txt = _split_pdf_references_section(txt)
                    if ref_txt:
                        emb = bib_parser.parse_bibliography_text(ref_txt, source_file=rel, fmt_hint="plain_text")
                        for r in emb.get("records") or []:
                            rec_seq += 1
                            r_copy = dict(r)
                            r_copy["record_id"] = f"src_{rec_seq:03d}"
                            manuscript_info["embedded_bib_records"].append(r_copy)

        elif role == "evidence_sources":
            if fmt == "pdf":
                diag = pdf_engine.diagnose_pdf(ap)
                if diag.get("status") == "success" and not diag.get("is_corrupted"):
                    _, reading_md = pdf_engine.parse_layout(ap)
                    evidence_texts[rel] = reading_md
                else:
                    ingestion_warnings.append(f"Unreadable evidence PDF skipped: {rel}")
            else:
                evidence_texts[rel] = _read_text_auto(ap)
        else:
            ingestion_warnings.append(f"Unsupported or unreadable input file: {rel}")

        source_snapshots.append({
            "file_name": os.path.basename(ap),
            "rel_path": rel,
            "sha256": sha,
            "size_bytes": sz,
            "role": role,
            "detected_format": fmt,
        })

    # Fallback: check inline manuscript or references in case.json
    if not manuscript_info["text"] and isinstance(case_data.get("manuscript_text"), str) and case_data["manuscript_text"].strip():
        manuscript_info["source_file"] = "case.json:manuscript_text"
        manuscript_info["format"] = case_data.get("manuscript_format", "markdown")
        manuscript_info["text"] = case_data["manuscript_text"]

    if isinstance(case_data.get("references"), list) and case_data["references"]:
        emb = bib_parser.parse_bibliography_text(json.dumps(case_data["references"], ensure_ascii=False), source_file="case.json:references", fmt_hint="csl_json")
        for r in emb.get("records") or []:
            rec_seq += 1
            r_copy = dict(r)
            r_copy["record_id"] = f"src_{rec_seq:03d}"
            bib_records_all.append(r_copy)

    # Combine bibliography files + embedded manuscript bibliography
    all_records = list(bib_records_all) if bib_records_all else []
    if manuscript_info["embedded_bib_records"]:
        # Include embedded refs if no external bib OR if manuscript contains unique keys not in external bib
        ext_keys = {k for r in all_records for k in (r.get("cite_keys") or [])}
        for er in manuscript_info["embedded_bib_records"]:
            if not bib_records_all or not (set(er.get("cite_keys") or []) & ext_keys):
                all_records.append(er)

    resolved_style = _infer_target_style(target_style, task_text, case_data, manuscript_info["text"], manuscript_info["format"])
    required_actions = _infer_required_actions(task_text, case_data)
    claim_batches = _slice_claim_batches(manuscript_info["text"], manuscript_info["format"], batch_size=10)

    is_blocked = bool(blocked_reasons and not manuscript_info["text"])
    return {
        "case_id": case_id,
        "case_data": case_data,
        "task_text": task_text,
        "target_style": resolved_style,
        "required_actions": required_actions,
        "source_snapshots": source_snapshots,
        "manuscript": manuscript_info,
        "parsed_records": all_records,
        "evidence_texts": evidence_texts,
        "claim_batches": claim_batches,
        "ingestion_warnings": ingestion_warnings,
        "blocked": is_blocked,
        "blocked_reasons": blocked_reasons,
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Citation Workspace Case Ingestor")
    parser.add_argument("--input-dir", default=None)
    parser.add_argument("--case-json", default=None)
    parser.add_argument("--manuscript", action="append", default=[])
    parser.add_argument("--bib", action="append", default=[])
    parser.add_argument("--style", default="auto")
    args = parser.parse_args()
    res = ingest_case(
        input_dir=args.input_dir,
        case_json_path=args.case_json,
        manuscript_paths=args.manuscript,
        bib_paths=args.bib,
        target_style=args.style,
    )
    compact = {k: v for k, v in res.items() if k not in ("manuscript", "evidence_texts", "parsed_records")}
    compact["manuscript_chars"] = len(res["manuscript"]["text"])
    compact["parsed_record_count"] = len(res["parsed_records"])
    print(json.dumps(compact, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
