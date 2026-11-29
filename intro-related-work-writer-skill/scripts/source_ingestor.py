#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
source_ingestor.py - Multi-Source Heterogeneous Scientific Material Discovery,
Strict 4-Way Role Isolation, Per-Paper Dual-Locator Extraction,
AuthorFactRegistry Construction, and Anomaly Boundary Pre-Check.
Top-level imports are strictly restricted to Python standard library + local stdlib modules.
"""

import argparse
import csv
import difflib
import hashlib
import io
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import bib_parser
import dedup_engine
import docx_renderer
import pdf_engine
import style_formatter

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\]\)>,;\"']+)", re.I)
_ARXIV_RE = re.compile(r"\barXiv\s*:\s*(\d{4}\.\d{4,5}(?:v\d+)?)\b", re.I)
_YEAR_RE = re.compile(r"\b(19\d{2}|20[0-3]\d)\b")

_ASSET_ANCHOR_RE = re.compile(
    r"\b((?:Fig(?:ure)?s?\.?|Tables?|Tabs?\.?|Theorems?|Thms?\.?|Lemmas?|Propositions?|Corollaries|Eq(?:uation)?s?\.?)\s*[A-Za-z]?\d+(?:\.\d+)*)"
    r"|((?:图|表|定理|引理|命题|推论|公式|式)\s*[A-Za-z]?\d+(?:\.\d+)*)",
    re.I,
)

_PLACEHOLDER_RE = re.compile(
    r"(?:\bXX\s*%|\bXX\b|\[TBD\]|\[TODO\]|\[PLACEHOLDER\]|\[待补充\]|\[待定\]|待补充|待完善|待填|\?\?\?|N/A\s*%)",
    re.I,
)

_STRUCTURAL_REF_RE = re.compile(
    r"(?:\b(?:Fig(?:ure)?s?\.?|Tables?|Tabs?\.?|Sections?|Secs?\.?|Eq(?:uation)?s?\.?|Ref(?:erence)?s?\.?|Theorems?|Lemmas?|Algorithms?|Algs?\.?|Appendices|Appendix)\s*[A-Za-z]?\d+(?:\.\d+)*|"
    r"(?:图|表|节|式|公式|定理|引理|算法|文献)\s*\d+(?:\.\d+)*)",
    re.I,
)
_METRIC_RE = re.compile(
    r"(?:"
    r"(?<![A-Za-z0-9_])(?:[pPrR]|AUC|F1|BLEU|ROUGE|RMSE|MAE|MSE|Acc(?:uracy)?|Fidelity|Latency|Throughput|Privacy|Epsilon|ε|IC50|EC50|OR|HR)\s*[=:≈<>≤≥]\s*[-+]?\d+(?:\.\d+)?(?:\s*(?:%|(?:nM|μM|uM|mM)(?![A-Za-z])))?"
    r"|[-+]?\d+(?:,\d{3})*(?:\.\d+)?\s*(?:%|‰|×|倍|个百分点|次循环|°C|(?:x|fold|mAh(?:\s*/\s*g|\s*g\^\{?-?1\}?|\s*·\s*g\^\{?-?1\}?)?|Wh/kg|mW/cm\^?2|cycles?|nM|μM|uM|mM|mol/L|pg/mL|ng/mL|bp|kb|Mb|ms|s|min|h|Hz|kHz|MHz|GHz|nm|μm|mm|cm|m|km|mg|g|kg|dB|GB|MB|KB|mV|V|W|kW|K|A|qubits?|bits?|epochs?|layers?|samples?|shots?)(?![A-Za-z]))"
    r")",
    re.I,
)

_POS_POLARITY_RE = re.compile(
    r"(?:提升|提高|增长|上升|优于|显著改善|改善|增强|加快|突破|increase[ds]?|improv(?:e[ds]?|ing)|higher|outperform(?:s|ed|ing)?|boost(?:s|ed)?|gain(?:s|ed)?|exceed(?:s|ed)?)",
    re.I,
)
_NEG_POLARITY_RE = re.compile(
    r"(?:下降|降低|减少|恶化|劣于|减弱|衰退|变慢|开销减小|decrease[ds]?|reduc(?:e[ds]?|ing)|lower|degrad(?:e[ds]?|ing)|drop(?:s|ped)?|declin(?:e[ds]?|ing)|worse)",
    re.I,
)

_SECTION_ROLE_PATTERNS = [
    ("abstract", re.compile(r"^(?:abstract|摘\s*要)\b", re.I)),
    ("introduction", re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+|[IVX]+\.\s+)?(?:introduction|引\s*言|绪\s*论)\b", re.I)),
    ("related_work", re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+|[IVX]+\.\s+)?(?:related\s+work|literature\s+review|prior\s+work|background\s+and\s+related|相关工作|研究现状|文献综述)\b", re.I)),
    ("method_summary", re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+|[IVX]+\.\s+)?(?:method(?:ology)?|approach|proposed\s+(?:method|framework|algorithm)|system\s+design|preliminaries|formulation|方法|研究方法|模型设计|理论框架)\b", re.I)),
    ("experiments_findings", re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+|[IVX]+\.\s+)?(?:experiments?|evaluation|empirical|results?(?:\s+and\s+discussion)?|benchmarks?|实验|结果与分析|性能评估|实证分析)\b", re.I)),
    ("limitations_discussion", re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+|[IVX]+\.\s+)?(?:limitations?|discussion|threats\s+to\s+validity|broader\s+impact|局限性|讨论|不足)\b", re.I)),
    ("conclusion", re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+|[IVX]+\.\s+)?(?:conclusions?(?:\s+and\s+future\s+work)?|summary|concluding\s+remarks|结论|总结与展望)\b", re.I)),
    ("references", re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+|[IVX]+\.\s+)?(?:references?|bibliography|works\s+cited|参考文献)\b", re.I)),
]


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
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _safe_rel_path(path: str, base_dir: str | None) -> str:
    if base_dir:
        try:
            rel = os.path.relpath(path, base_dir).replace("\\", "/")
            if not rel.startswith(".."):
                return rel
        except Exception:
            pass
    return os.path.basename(path)


def _normalize_title_match(title: str) -> str:
    t = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", str(title or "").lower()).strip()
    return re.sub(r"\s+", " ", t)


def _detect_polarity(text: str) -> int:
    pos = bool(_POS_POLARITY_RE.search(text or ""))
    neg = bool(_NEG_POLARITY_RE.search(text or ""))
    if pos and not neg:
        return 1
    if neg and not pos:
        return -1
    return 0


def _classify_file_role(
    abs_path: str,
    rel_path: str,
    forced_role: str | None = None,
    case_data: dict | None = None,
) -> tuple[str, str, str]:
    """
    Strictly classify an input file into one of 4 roles:
      author_manuscript | reference_paper | bibliography | venue_spec
    Returns (role, detected_format, role_confidence).
    """
    low_rel = "/" + rel_path.replace("\\", "/").lower()
    fname = os.path.basename(abs_path).lower()
    ext = os.path.splitext(fname)[1].lower()

    if forced_role in ("author_manuscript", "reference_paper", "bibliography", "venue_spec"):
        fmt = ext.lstrip(".") or "unknown"
        if ext == ".md":
            fmt = "markdown"
        elif ext == ".tex":
            fmt = "latex"
        return forced_role, fmt, "high"

    # 1. Explicit bibliography extensions
    if ext == ".bib":
        return "bibliography", "bibtex", "high"
    if ext == ".ris":
        return "bibliography", "ris", "high"
    if ext == ".enw":
        return "bibliography", "enw", "high"
    if ext == ".csl":
        return "bibliography", "csl_json", "high"

    # 2. Venue specification signals
    if any(k in low_rel for k in ("/venue/", "/style/", "/journal/", "venue_spec", "style_guide", "journal_rule", "author_guidelines")):
        return "venue_spec", ext.lstrip(".") or "text", "high"

    if ext == ".json":
        try:
            obj = json.loads(_read_text_auto(abs_path))
            if isinstance(obj, list) and obj and isinstance(obj[0], dict) and ("title" in obj[0] or "DOI" in obj[0] or "author" in obj[0]):
                return "bibliography", "csl_json", "high"
            if isinstance(obj, dict) and ("references" in obj or "items" in obj) and "target_venue" not in obj:
                return "bibliography", "csl_json", "medium"
            if isinstance(obj, dict) and any(k in obj for k in ("target_venue", "citation_style", "style_profile", "formatting_rules", "section_requirements")):
                return "venue_spec", "json", "high"
        except Exception:
            pass
        if any(k in fname for k in ("exp", "result", "metric", "data", "note", "draft")):
            return "author_manuscript", "json", "medium"
        return "author_manuscript", "json", "low"

    if ext == ".xml":
        sample = _read_text_auto(abs_path)[:4000]
        if "<records" in sample and "<record" in sample:
            return "bibliography", "endnote_xml", "high"
        if "<ref-list" in sample and "<body" not in sample:
            return "bibliography", "jats", "high"
        if any(k in low_rel for k in ("/refs/", "/papers/", "/references/", "/literature/", "ref_", "paper_")):
            return "reference_paper", "jats_xml", "medium"
        return "author_manuscript", "jats_xml", "medium"

    if ext == ".csv":
        return "author_manuscript", "csv", "high"

    # 3. Directory-based strong signals for PDF vs text
    is_ref_path = any(
        k in low_rel
        for k in ("/refs/", "/papers/", "/references/", "/literature/", "/sources/", "/ref_pdfs/", "/cited/", "ref_paper", "paper_")
    )
    is_author_path = any(
        k in low_rel
        for k in ("/draft/", "/manuscript/", "/notes/", "/experiments/", "/author/", "/own/", "manuscript", "draft", "notes", "experiment", "method", "outline")
    )

    if ext == ".pdf":
        if is_author_path and not is_ref_path:
            return "author_manuscript", "pdf", "high"
        if is_ref_path:
            return "reference_paper", "pdf", "high"
        # Heuristic check against case_data title if available
        author_title = _normalize_title_match((case_data or {}).get("title") or "")
        if author_title:
            try:
                diag = pdf_engine.diagnose_pdf(abs_path)
                if diag.get("status") == "success" and diag.get("page_count", 0) > 0:
                    import pymupdf
                    doc = pymupdf.open(abs_path)
                    p0 = doc[0].get_text("text")[:800] if len(doc) > 0 else ""
                    doc.close()
                    if author_title and author_title[:30] in _normalize_title_match(p0):
                        return "author_manuscript", "pdf", "medium"
            except Exception:
                pass
        # Default PDF in intro/RW tasks without author path cue is reference_paper (with medium confidence)
        return "reference_paper", "pdf", "medium"

    if ext in (".tex", ".docx"):
        if is_ref_path and not is_author_path:
            return "reference_paper", "latex" if ext == ".tex" else "docx", "medium"
        return "author_manuscript", "latex" if ext == ".tex" else "docx", "high"

    if ext in (".md", ".txt"):
        sample = _read_text_auto(abs_path)[:3000]
        fmt_probe = bib_parser.detect_bibliography_format(sample, source_file=fname)
        if fmt_probe in ("bibtex", "ris", "enw", "cnki", "csl_json"):
            return "bibliography", fmt_probe, "high"
        if any(k in fname for k in ("bib", "ref_list", "cnki", "library", "export")) and not is_author_path:
            return "bibliography", fmt_probe, "medium"
        if is_ref_path and not is_author_path:
            return "reference_paper", "markdown" if ext == ".md" else "txt", "high"
        if is_author_path or any(k in sample.lower() for k in ("our method", "proposed", "table ", "experiment", "本文", "实验", "方法")):
            return "author_manuscript", "markdown" if ext == ".md" else "txt", "high"
        return "author_manuscript", "markdown" if ext == ".md" else "txt", "low"

    return "author_manuscript", ext.lstrip(".") or "unknown", "low"


def _infer_language_and_format(case_data: dict, task_text: str, author_texts: list[str], ref_texts: list[str]) -> dict:
    combined = "\n".join([
        str(task_text or ""),
        str((case_data or {}).get("language") or ""),
        str((case_data or {}).get("target_language") or ""),
        str((case_data or {}).get("instructions") or ""),
    ])
    low_comb = combined.lower()

    explicit_lang = str((case_data or {}).get("target_language") or (case_data or {}).get("language") or "").strip().lower()
    if explicit_lang in ("zh", "zh-cn", "chinese", "中文"):
        target_lang = "zh"
    elif explicit_lang in ("en", "english", "英文"):
        target_lang = "en"
    elif explicit_lang in ("bilingual", "zh-en", "zh_en"):
        target_lang = "bilingual"
    elif any(k in low_comb for k in ("中文写作", "中文引言", "用中文", "中文期刊", "write in chinese", "gb/t 7714", "gbt7714")):
        target_lang = "zh"
    elif any(k in low_comb for k in ("write in english", "english introduction", "英文写作", "英文引言", "ieee", "nature", "apa")):
        target_lang = "en"
    else:
        auth_joined = "\n".join(author_texts)
        cjk_auth = len(CJK_RE.findall(auth_joined))
        cjk_task = len(CJK_RE.findall(task_text or ""))
        if cjk_auth >= 25:
            target_lang = "zh"
        elif auth_joined.strip() and cjk_auth < 10:
            target_lang = "en"
        elif cjk_task >= 25:
            target_lang = "zh"
        else:
            target_lang = "en"

    # Detect language switch / cross-lingual corpus
    auth_cjk = sum(len(CJK_RE.findall(t)) for t in author_texts)
    auth_latin = sum(len(re.findall(r"[A-Za-z]{3,}", t)) for t in author_texts)
    ref_cjk = sum(len(CJK_RE.findall(t)) for t in ref_texts)
    ref_latin = sum(len(re.findall(r"[A-Za-z]{3,}", t)) for t in ref_texts)
    language_switch = False
    if target_lang == "zh" and ref_latin >= 10 and ref_cjk < 15:
        language_switch = True
    elif target_lang == "en" and auth_cjk >= 20:
        language_switch = True
    elif auth_cjk > 20 and auth_latin > 40:
        language_switch = True

    # Output deliverable format
    fmt_raw = str((case_data or {}).get("output_format") or (case_data or {}).get("target_format") or "").strip().lower()
    if fmt_raw in ("tex", "latex"):
        out_fmt = "tex"
    elif fmt_raw in ("docx", "word"):
        out_fmt = "docx"
    elif fmt_raw in ("md", "markdown"):
        out_fmt = "md"
    elif "latex" in low_comb or ".tex" in low_comb:
        out_fmt = "tex"
    elif "docx" in low_comb or "word" in low_comb:
        out_fmt = "docx"
    else:
        out_fmt = "docx"

    return {
        "target_language": target_lang,
        "output_format": out_fmt,
        "language_switch_detected": language_switch,
    }


def _infer_target_style(case_data: dict, task_text: str, venue_specs: list[dict], target_lang: str) -> dict:
    explicit = (
        (case_data or {}).get("target_style")
        or (case_data or {}).get("citation_style")
        or (case_data or {}).get("target_venue")
        or (case_data or {}).get("venue")
    )
    if not explicit and venue_specs:
        for vs in venue_specs:
            explicit = vs.get("citation_style") or vs.get("target_venue") or vs.get("style")
            if explicit:
                break
    if not explicit:
        combined = (str(task_text or "") + "\n" + str((case_data or {}).get("instructions") or "")).lower()
        for kw, st in (
            ("gb/t 7714", "gbt7714_numeric"),
            ("gbt7714", "gbt7714_numeric"),
            ("ieee", "ieee"),
            ("apa7", "apa7"),
            ("apa 7", "apa7"),
            ("nature", "nature"),
            ("vancouver", "vancouver"),
            ("lncs", "springer_lncs"),
            ("springer", "springer_lncs"),
            ("acl", "acl_acm"),
            ("acm", "acl_acm"),
        ):
            if kw in combined:
                explicit = st
                break

    return style_formatter.resolve_style_with_fallback(explicit or "unknown", language=target_lang)


def _classify_section_role(heading: str) -> str:
    h = re.sub(r"\s+", " ", str(heading or "")).strip()
    for role, pat in _SECTION_ROLE_PATTERNS:
        if pat.match(h):
            return role
    return "body"


def _extract_pdf_metadata_isolated(pdf_path: str, sdoc: dict, rel_path: str, sha256: str, paper_id: str) -> dict:
    """Strictly isolated per-paper metadata extraction; never reads root case.json."""
    meta = {
        "paper_id": paper_id,
        "file_name": os.path.basename(pdf_path),
        "rel_path": rel_path,
        "sha256": sha256,
        "title": "",
        "authors": [],
        "year": "",
        "doi": "",
        "arxiv_id": "",
        "venue": "",
        "provenance": {},
    }

    blocks = (sdoc or {}).get("blocks") or []
    sdoc_title = str((sdoc or {}).get("title") or "").strip()
    if sdoc_title and sdoc_title != "Untitled Scientific Document":
        meta["title"] = sdoc_title
        meta["provenance"]["title"] = "pdf_layout_parser:title"

    # Probe native PDF metadata lazily
    pdf_meta_raw = {}
    try:
        import pymupdf
        doc = pymupdf.open(pdf_path)
        pdf_meta_raw = doc.metadata or {}
        doc.close()
    except Exception:
        pdf_meta_raw = {}

    if not meta["title"] and (pdf_meta_raw.get("title") or "").strip():
        cand = str(pdf_meta_raw["title"]).strip()
        if len(cand) >= 6 and cand.lower() not in ("untitled", "document"):
            meta["title"] = cand
            meta["provenance"]["title"] = "pdf_native_metadata:title"

    # Inspect front-matter blocks (page <= 2, before introduction/abstract end)
    front_blocks = [b for b in blocks if ((b.get("page_span") or [1])[0] <= 2)][:16]
    front_text = "\n".join(str(b.get("text") or "") for b in front_blocks)

    if not meta["title"]:
        for b in front_blocks:
            bt = str(b.get("text") or "").strip()
            if len(bt) >= 10 and b.get("type") not in ("header", "footer", "footnote"):
                meta["title"] = bt[:240]
                meta["provenance"]["title"] = f"pdf_block:{b.get('block_id', 'b0')}"
                break

    # Authors from PDF metadata or front-matter lines near title
    if (pdf_meta_raw.get("author") or "").strip():
        raw_au = str(pdf_meta_raw["author"]).strip()
        parts = [x.strip() for x in re.split(r"[;,]|\band\b", raw_au) if x.strip()]
        if parts:
            meta["authors"] = parts[:12]
            meta["provenance"]["authors"] = "pdf_native_metadata:author"
    if not meta["authors"]:
        for b in front_blocks[:6]:
            bt = str(b.get("text") or "").strip()
            if bt == meta["title"] or len(bt) > 220 or "abstract" in bt.lower() or "摘要" in bt:
                continue
            if re.search(r"(?:University|Institute|Laboratory|Department|School|College|实验室|大学|学院|研究所)", bt, re.I):
                continue
            # Clean superscript digits/symbols often attached to author names
            cleaned_au = re.sub(r"[∗†‡§¶\d]+", "", bt)
            cands = [x.strip() for x in re.split(r",|;|\band\b|、", cleaned_au) if 2 <= len(x.strip()) <= 45]
            if 1 <= len(cands) <= 10 and all(len(c.split()) <= 5 for c in cands):
                meta["authors"] = cands
                meta["provenance"]["authors"] = f"pdf_block:{b.get('block_id', 'b1')}"
                break

    # DOI & arXiv ID
    m_doi = _DOI_RE.search(front_text)
    if m_doi:
        meta["doi"] = m_doi.group(1).rstrip(".,;)")
        meta["provenance"]["doi"] = "pdf_front_text"
    m_arx = _ARXIV_RE.search(front_text) or _ARXIV_RE.search(rel_path)
    if m_arx:
        meta["arxiv_id"] = m_arx.group(1)
        meta["provenance"]["arxiv_id"] = "pdf_front_text"
    else:
        m_fn_arx = re.search(r"\b(\d{4}\.\d{4,5}(?:v\d+)?)\b", os.path.basename(pdf_path))
        if m_fn_arx:
            meta["arxiv_id"] = m_fn_arx.group(1)
            meta["provenance"]["arxiv_id"] = "filename"

    # Year
    m_yr = _YEAR_RE.search(front_text)
    if m_yr:
        meta["year"] = m_yr.group(1)
        meta["provenance"]["year"] = "pdf_front_text"
    elif meta["arxiv_id"] and len(meta["arxiv_id"]) >= 4:
        yy = int(meta["arxiv_id"][:2])
        meta["year"] = str(2000 + yy if yy <= 35 else 1900 + yy)
        meta["provenance"]["year"] = "derived_from_arxiv_id"

    if meta["arxiv_id"] and not meta["venue"]:
        meta["venue"] = "arXiv"
        meta["provenance"]["venue"] = "derived_from_arxiv_id"

    return meta


def detect_cross_paper_metadata_leakage(reference_papers: list[dict], author_metadata: dict | None = None) -> list[dict]:
    """Ensure distinct-hash reference papers do not leak titles, DOIs, or author metadata across documents."""
    alerts = []
    seen_doi = {}
    seen_title = {}
    auth_doi = str((author_metadata or {}).get("doi") or "").strip().lower()
    auth_title = _normalize_title_match((author_metadata or {}).get("title") or "")

    for p in (reference_papers or []):
        pid = p.get("paper_id", "")
        shash = p.get("sha256", "")
        doi = str(p.get("doi") or "").strip().lower()
        tnorm = _normalize_title_match(p.get("title") or "")
        prov = p.get("provenance") or {}

        for fld, pval in prov.items():
            if "case.json" in str(pval).lower() or "root" in str(pval).lower():
                alerts.append({
                    "code": "AUTHOR_METADATA_PROVENANCE_LEAK",
                    "severity": "high",
                    "paper_id": pid,
                    "field": fld,
                    "detail": f"Reference paper {pid} inherited {fld} from root/case metadata.",
                })

        if auth_doi and doi and doi == auth_doi:
            alerts.append({
                "code": "AUTHOR_DOI_LEAK_TO_REFERENCE",
                "severity": "high",
                "paper_id": pid,
                "detail": f"Reference paper {pid} shares author manuscript DOI '{doi}'.",
            })
        if auth_title and tnorm and len(tnorm) >= 12 and tnorm == auth_title:
            alerts.append({
                "code": "AUTHOR_TITLE_LEAK_TO_REFERENCE",
                "severity": "high",
                "paper_id": pid,
                "detail": f"Reference paper {pid} shares author manuscript title '{p.get('title')}'.",
            })

        if doi:
            if doi in seen_doi:
                prev_id, prev_hash = seen_doi[doi]
                if prev_id != pid and shash != prev_hash:
                    alerts.append({
                        "code": "CROSS_PAPER_DOI_COLLISION",
                        "severity": "high",
                        "paper_id": pid,
                        "detail": f"Distinct files {prev_id} and {pid} share identical DOI '{doi}'.",
                    })
            else:
                seen_doi[doi] = (pid, shash)

        if tnorm and len(tnorm) >= 15:
            if tnorm in seen_title:
                prev_id, prev_hash = seen_title[tnorm]
                if prev_id != pid and shash != prev_hash:
                    alerts.append({
                        "code": "CROSS_PAPER_TITLE_COLLISION",
                        "severity": "high",
                        "paper_id": pid,
                        "detail": f"Distinct files {prev_id} and {pid} share identical title '{p.get('title')}'.",
                    })
            else:
                seen_title[tnorm] = (pid, shash)

    return alerts


def _slice_pdf_sections(sdoc: dict) -> dict:
    """Slice PDF blocks into key academic sections with (page, block_id) dual locators."""
    buckets = {
        "abstract": [],
        "introduction": [],
        "related_work": [],
        "method_summary": [],
        "experiments_findings": [],
        "limitations_discussion": [],
        "conclusion": [],
        "other_body": [],
    }
    blocks = (sdoc or {}).get("blocks") or []
    cur_role = "other_body"
    for b in blocks:
        btype = str(b.get("type") or "paragraph")
        txt = str(b.get("text") or "").strip()
        if not txt or btype in ("header", "footer", "toc"):
            continue
        page = (b.get("page_span") or [1])[0]
        bid = str(b.get("block_id") or "")

        if btype == "abstract":
            buckets["abstract"].append({"page": page, "block_id": bid, "text": txt})
            continue
        if btype in ("heading_h1", "heading_h2", "heading_h3"):
            sec_r = _classify_section_role(txt)
            if sec_r == "references":
                cur_role = "references"
            elif sec_r != "body":
                cur_role = sec_r
            continue
        if cur_role == "references":
            continue
        if btype == "reference_entry":
            continue
        buckets.setdefault(cur_role, []).append({"page": page, "block_id": bid, "text": txt})

    if not buckets["abstract"] and (sdoc or {}).get("abstract"):
        buckets["abstract"].append({"page": 1, "block_id": "meta_abs", "text": str(sdoc["abstract"]).strip()})

    return buckets


def _slice_text_sections(text: str, prefix: str = "T") -> dict:
    """Slice Markdown/LaTeX/Plain text into key sections with line-based dual locators."""
    buckets = {
        "abstract": [],
        "introduction": [],
        "related_work": [],
        "method_summary": [],
        "experiments_findings": [],
        "limitations_discussion": [],
        "conclusion": [],
        "other_body": [],
    }
    cur_role = "other_body"
    buf = []
    start_ln = 1
    b_idx = 0

    def flush():
        nonlocal b_idx
        if not buf:
            return
        joined = " ".join(buf).strip()
        if joined and cur_role != "references":
            b_idx += 1
            buckets.setdefault(cur_role, []).append({
                "page": 1,
                "block_id": f"{prefix}_{b_idx:03d}_L{start_ln}",
                "text": joined,
            })
        buf.clear()

    for ln_no, raw in enumerate((text or "").splitlines(), 1):
        s = raw.strip()
        m_md = re.match(r"^#{1,4}\s+(.+)$", s)
        m_tex = re.match(r"^\\(?:sub)*section\*?\{([^}]+)\}", s)
        if m_md or m_tex:
            flush()
            hd = (m_md.group(1) if m_md else m_tex.group(1)).strip()
            sec_r = _classify_section_role(hd)
            cur_role = sec_r if sec_r != "body" else "other_body"
            start_ln = ln_no + 1
            continue
        if not s:
            flush()
            start_ln = ln_no + 1
        else:
            if not buf:
                start_ln = ln_no
            buf.append(s)
    flush()
    return buckets


def _extract_author_facts(author_docs: list[dict]) -> dict:
    """
    Build AuthorFactRegistry from all author_manuscript documents.
    Assigns unique AF-XXX IDs to section/method modules, asset anchors, and numeric metrics,
    while isolating unfilled placeholders into author_missing_placeholders.
    """
    facts = []
    placeholders = []
    f_seq = 0
    p_seq = 0
    seen_sigs = set()

    def next_fid():
        nonlocal f_seq
        f_seq += 1
        return f"AF-{f_seq:03d}"

    def next_pid():
        nonlocal p_seq
        p_seq += 1
        return f"PH-{p_seq:03d}"

    for doc in author_docs:
        src = doc.get("rel_path", "")
        text = doc.get("text", "")
        blocks = doc.get("blocks") or []

        # If structured blocks exist (DOCX/PDF), iterate blocks; else split lines/paragraphs
        units = []
        if blocks:
            for b in blocks:
                units.append((b.get("block_id", "B0"), b.get("block_type", "paragraph"), str(b.get("text") or "")))
        else:
            for idx, ln in enumerate(text.splitlines(), 1):
                s = ln.strip()
                if not s:
                    continue
                is_hd = bool(re.match(r"^(?:#{1,4}\s+|\\(?:sub)*section\*?\{)", s))
                units.append((f"L{idx}", "heading" if is_hd else "paragraph", s))

        for loc, btype, u_txt in units:
            # 1. Placeholders (must NEVER become verified experimental facts)
            for pm in _PLACEHOLDER_RE.finditer(u_txt):
                p_seq_id = next_pid()
                placeholders.append({
                    "placeholder_id": p_seq_id,
                    "source_file": src,
                    "locator": loc,
                    "marker": pm.group(0),
                    "context": u_txt[:200],
                })

            # 2. Headings / method modules
            if btype in ("heading", "heading_h1", "heading_h2", "heading_h3"):
                clean_h = re.sub(r"^(?:#{1,4}\s+|\\(?:sub)*section\*?\{|\})", "", u_txt).strip()
                if clean_h and len(clean_h) >= 2:
                    sig = ("section_or_method", clean_h.lower())
                    if sig not in seen_sigs:
                        seen_sigs.add(sig)
                        facts.append({
                            "fact_id": next_fid(),
                            "category": "section_or_method",
                            "source_file": src,
                            "locator": loc,
                            "label": clean_h,
                            "text": clean_h,
                            "polarity": 0,
                        })

            # 3. Figure / Table / Theorem / Equation anchors
            for am in _ASSET_ANCHOR_RE.finditer(u_txt):
                anchor_lbl = (am.group(1) or am.group(2) or "").strip()
                sig = ("asset_anchor", anchor_lbl.lower())
                if anchor_lbl and sig not in seen_sigs:
                    seen_sigs.add(sig)
                    facts.append({
                        "fact_id": next_fid(),
                        "category": "asset_anchor",
                        "source_file": src,
                        "locator": loc,
                        "label": anchor_lbl,
                        "text": u_txt[:220],
                        "polarity": _detect_polarity(u_txt),
                    })

            # 4. Experimental numeric facts (split by sentence so polarity & context stay local)
            sents = re.split(r"(?<=[.?!。！？])\s+|(?<=[。！？])", u_txt)
            for sent in sents:
                s_clean = sent.strip()
                if len(s_clean) < 4:
                    continue
                if _PLACEHOLDER_RE.search(s_clean) and not _METRIC_RE.search(_STRUCTURAL_REF_RE.sub(" ", _PLACEHOLDER_RE.sub("", s_clean))):
                    continue
                s_masked = _STRUCTURAL_REF_RE.sub(" ", s_clean)
                metrics = [m.group(0).strip() for m in _METRIC_RE.finditer(s_masked)]
                if metrics:
                    pol = _detect_polarity(s_clean)
                    sig = ("experimental_metric", src, "|".join(metrics[:4]), s_clean[:60])
                    if sig not in seen_sigs:
                        seen_sigs.add(sig)
                        facts.append({
                            "fact_id": next_fid(),
                            "category": "experimental_metric",
                            "source_file": src,
                            "locator": loc,
                            "metrics": metrics,
                            "polarity": pol,
                            "text": s_clean[:260],
                        })

    return {
        "facts": facts,
        "fact_count": len(facts),
        "author_missing_placeholders": placeholders,
        "placeholder_count": len(placeholders),
    }


def _match_papers_and_bib(reference_papers: list[dict], bib_entries: list[dict]) -> dict:
    """Link reference papers and canonical bibliography entries; report unmatched gaps."""
    bib_matched_cids = set()
    paper_matched_ids = set()
    links = []

    for p in reference_papers:
        p_doi = bib_parser.normalize_doi(p.get("doi") or "")
        p_arx = bib_parser.normalize_arxiv(p.get("arxiv_id") or "")
        p_title = _normalize_title_match(p.get("title") or "")
        matched_bib = None
        match_method = ""

        for b in bib_entries:
            b_doi = bib_parser.normalize_doi(b.get("doi") or "")
            b_arx = bib_parser.normalize_arxiv(b.get("arxiv_id") or "")
            if p_doi and b_doi and p_doi == b_doi:
                matched_bib = b
                match_method = "doi"
                break
            if p_arx and b_arx and p_arx == b_arx:
                matched_bib = b
                match_method = "arxiv_id"
                break

        if not matched_bib and p_title and len(p_title) >= 12:
            best_sim = 0.0
            for b in bib_entries:
                b_title = _normalize_title_match(b.get("title") or "")
                if not b_title:
                    continue
                sim = difflib.SequenceMatcher(None, p_title, b_title).ratio()
                if sim >= 0.85 and sim > best_sim:
                    best_sim = sim
                    matched_bib = b
                    match_method = f"title_sim:{sim:.2f}"

        if matched_bib:
            cid = matched_bib.get("canonical_id") or matched_bib.get("record_id")
            p["matched_bib_canonical_id"] = cid
            p["cite_key"] = (matched_bib.get("cite_keys") or [cid])[0]
            bib_matched_cids.add(cid)
            paper_matched_ids.add(p["paper_id"])
            links.append({"paper_id": p["paper_id"], "canonical_id": cid, "method": match_method})
        else:
            p["matched_bib_canonical_id"] = None
            p["cite_key"] = p["paper_id"]

    bib_only_no_fulltext = [
        (b.get("canonical_id") or b.get("record_id"))
        for b in bib_entries
        if (b.get("canonical_id") or b.get("record_id")) not in bib_matched_cids
    ]
    pdf_missing_in_bib = [
        p["paper_id"]
        for p in reference_papers
        if p["paper_id"] not in paper_matched_ids
    ]
    return {
        "links": links,
        "bib_only_no_fulltext": bib_only_no_fulltext,
        "pdf_missing_in_bib": pdf_missing_in_bib,
    }


def ingest_case(
    input_dir: str | None = None,
    case_json_path: str | None = None,
    author_paths: list[str] | None = None,
    ref_paper_paths: list[str] | None = None,
    bib_paths: list[str] | None = None,
    venue_paths: list[str] | None = None,
    task_text_override: str = "",
) -> dict:
    """
    Discover, strictly classify, ingest, and audit multi-source inputs for Intro & Related Work.
    Returns a complete JSON-serializable ingest_report dictionary.
    """
    anomalies = []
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
            anomalies.append({"code": "case_json_parse_error", "severity": "actionable_high", "detail": str(e)})

    if not task_text and base_dir:
        cand_tm = os.path.join(base_dir, "task.md")
        if os.path.isfile(cand_tm):
            task_text = _read_text_auto(cand_tm)

    case_id = str(case_data.get("case_id") or (os.path.basename(base_dir) if base_dir else "intro_rw_case"))

    discovered = []
    seen_abs = set()

    def add_candidate(p: str, forced_role: str | None = None):
        if not p:
            return
        ap = os.path.abspath(p)
        if not os.path.isfile(ap):
            if not os.path.exists(ap):
                anomalies.append({
                    "code": "missing_referenced_file",
                    "severity": "advisory_high",
                    "detail": f"Referenced input file not found: {os.path.basename(p)}",
                })
            return
        if ap in seen_abs:
            return
        seen_abs.add(ap)
        discovered.append((ap, forced_role))

    for p in (author_paths or []):
        add_candidate(p, "author_manuscript")
    for p in (ref_paper_paths or []):
        add_candidate(p, "reference_paper")
    for p in (bib_paths or []):
        add_candidate(p, "bibliography")
    for p in (venue_paths or []):
        add_candidate(p, "venue_spec")

    # Explicit role hints in case.json
    if case_data and base_dir:
        role_key_map = {
            "manuscript": "author_manuscript",
            "author_draft": "author_manuscript",
            "author_manuscript": "author_manuscript",
            "notes": "author_manuscript",
            "experiments": "author_manuscript",
            "reference_papers": "reference_paper",
            "papers": "reference_paper",
            "refs": "reference_paper",
            "bibliography": "bibliography",
            "bib_files": "bibliography",
            "venue_spec": "venue_spec",
            "style_guide": "venue_spec",
        }
        for k, v in case_data.items():
            f_role = role_key_map.get(k)
            items = v if isinstance(v, list) else ([v] if isinstance(v, str) else [])
            for item in items:
                if isinstance(item, str) and ("." in item or "/" in item or "\\" in item) and len(item) < 240:
                    cand = item if os.path.isabs(item) else os.path.join(base_dir, item)
                    if os.path.isfile(cand):
                        add_candidate(cand, f_role)

    if base_dir and os.path.isdir(base_dir):
        for root, dirs, files in os.walk(base_dir):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in ("__pycache__", "outputs", "output", "work"))
            for fn in sorted(files):
                if fn in ("case.json", "task.md"):
                    continue
                add_candidate(os.path.join(root, fn))

    source_snapshots = []
    author_docs = []
    reference_papers = []
    bib_raw_records = []
    venue_specs = []
    unreadable_files = []

    rec_seq = 0
    ref_seq = 0

    for ap, forced_role in discovered:
        rel = _safe_rel_path(ap, base_dir)
        role, fmt, conf = _classify_file_role(ap, rel, forced_role=forced_role, case_data=case_data)
        sz = os.path.getsize(ap)
        sha = _sha256_file(ap)

        source_snapshots.append({
            "file_id": f"SRC_{len(source_snapshots) + 1:03d}",
            "rel_path": rel,
            "role": role,
            "detected_format": fmt,
            "role_confidence": conf,
            "size_bytes": sz,
            "sha256": sha,
        })
        if conf == "low":
            anomalies.append({
                "code": "low_confidence_role_classification",
                "severity": "advisory_medium",
                "target": rel,
                "detail": f"File '{rel}' classified as '{role}' with low confidence; please verify role isolation.",
            })

        if sz == 0:
            unreadable_files.append(rel)
            anomalies.append({
                "code": "empty_input_file",
                "severity": "advisory_high",
                "target": rel,
                "detail": f"0-byte empty file encountered: {rel}",
            })
            continue

        if role == "bibliography":
            parsed = bib_parser.parse_bibliography_file(ap, fmt_hint=fmt if fmt != "unknown" else "auto")
            for r in parsed.get("records") or []:
                rec_seq += 1
                rc = dict(r)
                rc["record_id"] = f"bib_{rec_seq:03d}"
                rc["source_file"] = rel
                bib_raw_records.append(rc)
            for pw in (parsed.get("parse_warnings") or []):
                anomalies.append({"code": "bib_parse_warning", "severity": "advisory_medium", "target": rel, "detail": pw})

        elif role == "venue_spec":
            raw_v = _read_text_auto(ap)
            try:
                v_obj = json.loads(raw_v) if fmt == "json" else {"raw_text": raw_v}
            except Exception:
                v_obj = {"raw_text": raw_v}
            v_obj["source_file"] = rel
            venue_specs.append(v_obj)

        elif role == "author_manuscript":
            if fmt == "docx":
                ex = docx_renderer.extract_docx_structured(ap)
                if ex.get("status") == "ok":
                    txt = "\n".join(b.get("text", "") for b in ex.get("blocks", []))
                    author_docs.append({"rel_path": rel, "format": fmt, "text": txt, "blocks": ex.get("blocks", [])})
                else:
                    unreadable_files.append(rel)
                    anomalies.append({"code": "docx_unreadable", "severity": "advisory_high", "target": rel, "detail": "; ".join(ex.get("warnings") or [])})
            elif fmt == "pdf":
                diag = pdf_engine.diagnose_pdf(ap)
                total_chars = sum(p.get("char_count", 0) for p in diag.get("pages", [])) if diag.get("status") == "success" else 0
                if diag.get("is_corrupted") or diag.get("status") != "success" or total_chars < 20:
                    unreadable_files.append(rel)
                    anomalies.append({
                        "code": "pdf_unreadable_or_scanned",
                        "severity": "advisory_high",
                        "target": rel,
                        "detail": f"Author PDF '{rel}' is corrupted or scanned with insufficient text ({total_chars} chars).",
                    })
                else:
                    sdoc, reading_md = pdf_engine.parse_layout(ap)
                    author_docs.append({"rel_path": rel, "format": "pdf", "text": reading_md, "blocks": sdoc.get("blocks", [])})
            elif fmt == "csv":
                raw_csv = _read_text_auto(ap)
                rows_txt = []
                try:
                    reader = csv.reader(io.StringIO(raw_csv))
                    for r_idx, row in enumerate(reader, 1):
                        rows_txt.append(f"Row {r_idx}: " + " | ".join(row))
                except Exception:
                    rows_txt = raw_csv.splitlines()
                author_docs.append({"rel_path": rel, "format": "csv", "text": "\n".join(rows_txt), "blocks": []})
            else:
                txt = _read_text_auto(ap)
                author_docs.append({"rel_path": rel, "format": fmt, "text": txt, "blocks": []})

        elif role == "reference_paper":
            ref_seq += 1
            paper_id = f"REF_PAPER_{ref_seq:03d}"
            if fmt == "pdf":
                diag = pdf_engine.diagnose_pdf(ap)
                total_chars = sum(p.get("char_count", 0) for p in diag.get("pages", [])) if diag.get("status") == "success" else 0
                if diag.get("is_corrupted") or diag.get("status") != "success" or diag.get("page_count", 0) == 0 or total_chars < 20:
                    unreadable_files.append(rel)
                    anomalies.append({
                        "code": "pdf_unreadable_or_scanned",
                        "severity": "advisory_high",
                        "target": rel,
                        "detail": f"Reference PDF '{rel}' is unreadable, corrupted, or scanned ({total_chars} chars).",
                    })
                    reference_papers.append({
                        "paper_id": paper_id,
                        "file_name": os.path.basename(ap),
                        "rel_path": rel,
                        "sha256": sha,
                        "status": "unreadable_or_scanned",
                        "title": "",
                        "authors": [],
                        "year": "",
                        "doi": "",
                        "arxiv_id": "",
                        "venue": "",
                        "sections": {},
                        "provenance": {},
                    })
                else:
                    sdoc, reading_md = pdf_engine.parse_layout(ap)
                    meta = _extract_pdf_metadata_isolated(ap, sdoc, rel, sha, paper_id)
                    meta["status"] = "parsed"
                    meta["page_count"] = diag.get("page_count", 0)
                    meta["sections"] = _slice_pdf_sections(sdoc)
                    meta["raw_excerpt"] = reading_md[:1500]
                    reference_papers.append(meta)
            elif fmt == "docx":
                ex = docx_renderer.extract_docx_structured(ap)
                txt = "\n".join(b.get("text", "") for b in ex.get("blocks", [])) if ex.get("status") == "ok" else ""
                reference_papers.append({
                    "paper_id": paper_id,
                    "file_name": os.path.basename(ap),
                    "rel_path": rel,
                    "sha256": sha,
                    "status": "parsed" if txt else "unreadable",
                    "title": os.path.splitext(os.path.basename(ap))[0],
                    "authors": [],
                    "year": "",
                    "doi": "",
                    "arxiv_id": "",
                    "venue": "",
                    "sections": _slice_text_sections(txt, prefix=paper_id),
                    "raw_excerpt": txt[:1500],
                    "provenance": {"title": "filename_fallback"},
                })
            else:
                txt = _read_text_auto(ap)
                first_h = ""
                for ln in txt.splitlines():
                    if ln.strip():
                        first_h = re.sub(r"^#+\s*", "", ln.strip())[:200]
                        break
                m_doi = _DOI_RE.search(txt[:2500])
                m_arx = _ARXIV_RE.search(txt[:2500])
                m_yr = _YEAR_RE.search(txt[:2500])
                reference_papers.append({
                    "paper_id": paper_id,
                    "file_name": os.path.basename(ap),
                    "rel_path": rel,
                    "sha256": sha,
                    "status": "parsed",
                    "title": first_h,
                    "authors": [],
                    "year": m_yr.group(1) if m_yr else "",
                    "doi": m_doi.group(1).rstrip(".,;)") if m_doi else "",
                    "arxiv_id": m_arx.group(1) if m_arx else "",
                    "venue": "",
                    "sections": _slice_text_sections(txt, prefix=paper_id),
                    "raw_excerpt": txt[:1500],
                    "provenance": {"title": "text_first_line"},
                })

    # Deduplicate bibliography
    dedup_res = dedup_engine.deduplicate_references(bib_raw_records) if bib_raw_records else {
        "canonical_records": [],
        "merge_groups": [],
        "disambiguation_pairs": [],
        "ambiguous_pairs": [],
        "conflict_ledger": [],
        "key_redirect_map": {},
    }
    bib_entries = dedup_res.get("canonical_records") or []

    # Language, deliverable format & style fallback resolution
    author_texts = [d.get("text", "") for d in author_docs]
    ref_texts = [p.get("raw_excerpt", "") or p.get("title", "") for p in reference_papers]
    lang_fmt = _infer_language_and_format(case_data, task_text, author_texts, ref_texts)
    style_res = _infer_target_style(case_data, task_text, venue_specs, lang_fmt["target_language"])

    if style_res.get("is_fallback") and style_res.get("style_fallback_notice"):
        anomalies.append({
            "code": "unknown_target_venue",
            "severity": "advisory_medium",
            "detail": style_res["style_fallback_notice"]["message"],
            "fallback_style": style_res["resolved_style"],
        })

    if lang_fmt["language_switch_detected"]:
        anomalies.append({
            "code": "language_switch_detected",
            "severity": "advisory_medium",
            "detail": f"Cross-lingual or mixed-language corpus detected while targeting '{lang_fmt['target_language']}'; preserve canonical English/Chinese terminology alignment.",
        })

    # Cross-paper metadata leakage detection
    leakage_alerts = detect_cross_paper_metadata_leakage(reference_papers, author_metadata=case_data)
    anomalies.extend(leakage_alerts)

    # Link reference papers <-> bib entries
    bib_match = _match_papers_and_bib(reference_papers, bib_entries)
    if bib_match["bib_only_no_fulltext"]:
        anomalies.append({
            "code": "bib_only_no_fulltext",
            "severity": "advisory_high",
            "items": bib_match["bib_only_no_fulltext"],
            "detail": f"{len(bib_match['bib_only_no_fulltext'])} bibliography entries lack full-text PDFs; mark detailed claims as [UNVERIFIED_REF] if abstract is insufficient.",
        })
    if bib_match["pdf_missing_in_bib"]:
        anomalies.append({
            "code": "pdf_missing_in_bib",
            "severity": "advisory_medium",
            "items": bib_match["pdf_missing_in_bib"],
            "detail": f"{len(bib_match['pdf_missing_in_bib'])} reference papers are not listed in bibliography files.",
        })

    # Extract AuthorFactRegistry
    author_registry = _extract_author_facts(author_docs)
    total_author_chars = sum(len(d.get("text", "").strip()) for d in author_docs)

    # Global anomaly checks
    if len(bib_entries) == 0:
        anomalies.append({
            "code": "empty_bibliography",
            "severity": "advisory_high",
            "detail": "Bibliography pool is empty (no valid .bib/.ris/.enw/CSL records found).",
        })
    parsed_ref_pdfs = [p for p in reference_papers if p.get("status") == "parsed"]
    if len(parsed_ref_pdfs) == 0:
        anomalies.append({
            "code": "no_reference_pdfs",
            "severity": "advisory_high",
            "detail": "No readable reference full-text papers found in input.",
        })
    if total_author_chars < 60 or author_registry["fact_count"] == 0:
        anomalies.append({
            "code": "insufficient_author_material",
            "severity": "advisory_high",
            "detail": f"Author manuscript/notes missing or too sparse ({total_author_chars} chars, {author_registry['fact_count']} extracted facts). Mark missing method/experiment specifics as [NEED_AUTHOR_DATA].",
        })

    return {
        "case_id": case_id,
        "case_data": case_data,
        "task_text": task_text,
        "target_language": lang_fmt["target_language"],
        "output_format": lang_fmt["output_format"],
        "language_switch_detected": lang_fmt["language_switch_detected"],
        "style_resolution": style_res,
        "target_style": style_res["resolved_style"],
        "source_snapshots": source_snapshots,
        "author_documents": [
            {"rel_path": d["rel_path"], "format": d["format"], "char_count": len(d["text"]), "text": d["text"]}
            for d in author_docs
        ],
        "author_fact_registry": author_registry,
        "bib_entries": bib_entries,
        "dedup_summary": {
            "input_record_count": len(bib_raw_records),
            "canonical_record_count": len(bib_entries),
            "merge_groups": dedup_res.get("merge_groups", []),
            "conflict_ledger": dedup_res.get("conflict_ledger", []),
        },
        "reference_papers": reference_papers,
        "bib_paper_matching": bib_match,
        "venue_specs": venue_specs,
        "unreadable_files": unreadable_files,
        "anomalies": anomalies,
        "anomaly_codes": sorted({a["code"] for a in anomalies}),
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Multi-Source Intro & Related Work Ingestor")
    parser.add_argument("--input-dir", default=None)
    parser.add_argument("--case-json", default=None)
    parser.add_argument("--out", required=True, help="Output path for ingest_report.json")
    args = parser.parse_args()

    rep = ingest_case(input_dir=args.input_dir, case_json_path=args.case_json)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(json.dumps({
        "case_id": rep["case_id"],
        "target_language": rep["target_language"],
        "target_style": rep["target_style"],
        "author_facts": rep["author_fact_registry"]["fact_count"],
        "bib_entries": len(rep["bib_entries"]),
        "reference_papers": len(rep["reference_papers"]),
        "anomaly_codes": rep["anomaly_codes"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
