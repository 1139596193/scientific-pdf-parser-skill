#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
evidence_aligner.py - Claim-to-Source Verifier & Verbatim Quote Aligner.
Part of the Citation & Reference Management Skill (citation-reference-manager).
Top-level imports are strictly restricted to Python standard library.
"""

import argparse
import difflib
import json
import os
import re
import sys

_SUB_SUP_TRANS = str.maketrans("₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹", "01234567890123456789")

CITATION_IN_QUOTE_REGEX = re.compile(
    r"(?:"
    r"\[\s*\d+(?:\s*(?:[-–—]{1,3}|,)\s*\d+)*\s*\]"
    r"|\([A-Z][a-zA-Z'\-]+(?:\s+et\s+al\.?|\s+(?:and|&)\s+[A-Z][a-zA-Z'\-]+)?,\s*(?:19|20)\d{2}[a-z]?\)"
    r")"
)
ASSET_IN_QUOTE_REGEX = re.compile(
    r"(?:\b(?:Fig(?:ure)?s?\.?|Tables?|Tabs?\.?)\s*[A-Za-z]?\d+(?:\.\d+)*|(?:图|表|续表)\s*[A-Za-z]?\d+(?:\.\d+)*)",
    re.I,
)
SENTENCE_END_REGEX = re.compile(r"(?<=[.?!。！？])\s+(?=[A-Z0-9\u4e00-\u9fa5\(\[\"“])")
SENTENCE_SPLIT_SIMPLE_RE = re.compile(r"(?<=[.?!。！？；])\s+|(?<=[。！？；])")

_EN_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "in", "on", "at", "to", "for",
    "of", "by", "with", "from", "as", "is", "are", "was", "were", "be", "been",
    "being", "have", "has", "had", "do", "does", "did", "that", "this", "these",
    "those", "it", "its", "they", "their", "we", "our", "which", "who", "whom",
    "can", "could", "may", "might", "will", "would", "shall", "should", "such",
    "than", "into", "over", "under", "between", "through", "during", "while",
    "using", "used", "based", "via", "et", "al",
}

_ZH_STOPCHARS = set("的了是在有和与及或而等中被对将把让给从向由以于其该这那")

_POS_POLARITY_RE = re.compile(
    r"(?:提升|提高|增长|上升|优于|显著改善|改善|增强|加快|increase[ds]?|improv(?:e[ds]?|ing)|higher|outperform(?:s|ed|ing)?|boost(?:s|ed)?|gain(?:s|ed)?)",
    re.I,
)
_NEG_POLARITY_RE = re.compile(
    r"(?:下降|降低|减少|恶化|劣于|减弱|衰退|变慢|decrease[ds]?|reduc(?:e[ds]?|ing)|lower|degrad(?:e[ds]?|ing)|drop(?:s|ped)?|declin(?:e[ds]?|ing)|worse)",
    re.I,
)


def _detect_polarity_direction(text: str) -> tuple[int, list[str]]:
    """Return (+1 | -1 | 0, matched_cues) for directional claim/source statements."""
    if not text:
        return 0, []
    pos = _POS_POLARITY_RE.findall(text)
    neg = _NEG_POLARITY_RE.findall(text)
    if pos and not neg:
        return 1, pos
    if neg and not pos:
        return -1, neg
    return 0, []

# Numeric / metric / statistical token extractor for factual claim auditing
_NUMERIC_FACT_RE = re.compile(
    r"(?:"
    r"(?:[pPrR]|AUC|F1|BLEU|ROUGE|RMSE|MAE|MSE|CI)\s*[=<>≤≥]\s*[-+]?\d+(?:\.\d+)?"
    r"|[-+]?\d+(?:,\d{3})*(?:\.\d+)?\s*(?:%|percent|‰|×|x|fold|倍|个百分点|ms|s|min|h|Hz|kHz|MHz|GHz|nm|μm|mm|cm|m|km|mg|g|kg|mol|mM|μM|K|°C|dB|GB|MB|KB|TB|qubits?|epochs?|layers?|samples?|patients?|cases?)"
    r"|[-+]?\d+(?:\.\d+)?"
    r")",
    re.I,
)


def _normalize_ligatures(text):
    if not text:
        return ""
    text = text.replace("\ufb01", "fi").replace("\ufb02", "fl")
    text = text.replace("\ufb00", "ff").replace("\ufb03", "ffi").replace("\ufb04", "ffl")
    text = text.replace("\ufb05", "st").replace("\ufb06", "st")
    return re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)


def normalize_for_alignment(text, join_hyphen_space=False, normalize_linear_math=True):
    """
    Normalize ligatures, soft hyphens, smart quotes, dashes, linearized subscripts/superscripts,
    and whitespace for robust verbatim quote alignment.
    """
    if not text:
        return ""
    s = _normalize_ligatures(text)
    s = s.replace("\u00ad", "")
    s = s.replace("\u2018", "'").replace("\u2019", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    if normalize_linear_math:
        s = s.translate(_SUB_SUP_TRANS)
        s = re.sub(r"([A-Za-z0-9])_\{([^}]+)\}", r"\1\2", s)
        s = re.sub(r"([A-Za-z0-9])_([0-9]+)", r"\1\2", s)
        s = s.replace("≤", "<=").replace("≥", ">=").replace("→", "->").replace("×", "x")
    if join_hyphen_space:
        s = re.sub(r"([A-Za-z])-\s+([a-z])", r"\1\2", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _count_sentences(text):
    if not text or not text.strip():
        return 0
    parts = [p.strip() for p in SENTENCE_END_REGEX.split(text.strip()) if p.strip()]
    return max(1, len(parts))


def _tokenize_mixed(text, drop_stopwords=False):
    norm = normalize_for_alignment(text, join_hyphen_space=True).lower()
    en_tokens = re.findall(r"[a-z0-9]+(?:[._\-/][a-z0-9]+)*", norm)
    if drop_stopwords:
        en_tokens = [t for t in en_tokens if t not in _EN_STOPWORDS and len(t) > 1]
    cjk_chars = re.findall(r"[\u4e00-\u9fa5]", norm)
    if drop_stopwords:
        cjk_chars = [c for c in cjk_chars if c not in _ZH_STOPCHARS]
    cjk_bigrams = [cjk_chars[i] + cjk_chars[i + 1] for i in range(len(cjk_chars) - 1)]
    return en_tokens + (cjk_bigrams if cjk_bigrams else cjk_chars)


def _fuzzy_score(quote_norm, cand_norm):
    q_toks = _tokenize_mixed(quote_norm)
    c_toks = _tokenize_mixed(cand_norm)
    if not q_toks or not c_toks:
        return 0.0
    c_set = set(c_toks)
    containment = sum(1 for t in q_toks if t in c_set) / max(1, len(q_toks))
    if containment < 0.30:
        return round(containment * 0.75, 4)

    if len(cand_norm) > len(quote_norm) * 1.4:
        q_len = max(1, len(quote_norm))
        step = max(20, q_len // 4)
        best_seq = 0.0
        win_len = min(len(cand_norm), int(q_len * 1.25))
        for start in range(0, max(1, len(cand_norm) - q_len // 2), step):
            sub = cand_norm[start : start + win_len]
            r = difflib.SequenceMatcher(None, quote_norm.lower(), sub.lower()).ratio()
            if r > best_seq:
                best_seq = r
        seq_ratio = best_seq
    else:
        seq_ratio = difflib.SequenceMatcher(None, quote_norm.lower(), cand_norm.lower()).ratio()

    return round(0.45 * containment + 0.55 * seq_ratio, 4)


def _extract_numeric_facts(text, source_year=None):
    """
    Extract quantitative numbers, percentages, metrics, and statistical relations from text,
    excluding inline bracket citation numbers like [1] or matching publication year alone.
    """
    if not text:
        return []
    cleaned = CITATION_IN_QUOTE_REGEX.sub(" ", text)
    facts = []
    seen = set()
    for m in _NUMERIC_FACT_RE.finditer(cleaned):
        raw = re.sub(r"\s+", " ", m.group(0)).strip()
        num_core = re.search(r"[-+]?\d+(?:,\d{3})*(?:\.\d+)?", raw)
        if not num_core:
            continue
        core_val = num_core.group(0).replace(",", "")
        # Ignore standalone 4-digit publication year matching source_year
        if raw == core_val and source_year and core_val == str(source_year).strip():
            continue
        # Ignore isolated tiny list indices unless accompanied by unit/%/operator
        if raw == core_val and re.fullmatch(r"\d{1}", core_val):
            continue
        key = raw.lower()
        if key not in seen:
            seen.add(key)
            facts.append(raw)
    return facts


def _numeric_fact_in_source(fact_str, source_norm_lower):
    """Check if a numeric fact (or its normalized core + unit/percent) appears in source text."""
    f_norm = normalize_for_alignment(fact_str).lower()
    f_compact = re.sub(r"\s+", "", f_norm)
    src_compact = re.sub(r"\s+", "", source_norm_lower)
    if f_norm in source_norm_lower or f_compact in src_compact:
        return True
    # Normalize "percent" <-> "%"
    if "percent" in f_compact and f_compact.replace("percent", "%") in src_compact:
        return True
    if "%" in f_compact and f_compact.replace("%", "percent") in src_compact:
        return True
    # Check core number match when percentage/metric sign matches
    m = re.search(r"([-+]?\d+(?:,\d{3})*(?:\.\d+)?)", f_norm)
    if not m:
        return False
    core = m.group(1).replace(",", "")
    has_pct = ("%" in f_norm) or ("percent" in f_norm)
    if has_pct:
        return bool(re.search(rf"(?<![\d.]){re.escape(core)}\s*(?:%|percent)\b", source_norm_lower))
    return bool(re.search(rf"(?<![\d.]){re.escape(core)}(?![\d.])", source_norm_lower.replace(",", "")))


def _split_source_segments(text, label):
    """Split text into sentence/window segments keeping character offsets in original text."""
    if not text or not text.strip():
        return []
    segments = []
    # Split on sentence boundaries while tracking offsets
    pos = 0
    for m in SENTENCE_SPLIT_SIMPLE_RE.finditer(text):
        end = m.start()
        seg = text[pos:end].strip()
        if seg:
            actual_start = text.find(seg, pos)
            segments.append({
                "label": label,
                "start": actual_start,
                "end": actual_start + len(seg),
                "text": seg,
            })
        pos = m.end()
    tail = text[pos:].strip()
    if tail:
        actual_start = text.find(tail, pos)
        segments.append({
            "label": label,
            "start": actual_start,
            "end": actual_start + len(tail),
            "text": tail,
        })

    # If a segment is very long (> 450 chars, e.g. missing punctuation), chunk with sliding window
    expanded = []
    for seg in segments:
        t = seg["text"]
        if len(t) <= 450:
            expanded.append(seg)
        else:
            step = 240
            for off in range(0, len(t), step):
                sub = t[off : off + 360].strip()
                if len(sub) >= 20:
                    expanded.append({
                        "label": seg["label"],
                        "start": seg["start"] + off,
                        "end": seg["start"] + off + len(sub),
                        "text": sub,
                    })

    # Add 2-sentence adjacent windows for multi-clause claims
    windows = list(expanded)
    for i in range(len(expanded) - 1):
        if expanded[i]["label"] == expanded[i + 1]["label"]:
            s_idx = expanded[i]["start"]
            e_idx = expanded[i + 1]["end"]
            joined = text[s_idx:e_idx].strip()
            if joined and len(joined) <= 900:
                windows.append({
                    "label": expanded[i]["label"],
                    "start": s_idx,
                    "end": e_idx,
                    "text": joined,
                })
    return windows


def align_claim_to_source(claim_text: str, source_record: dict, source_fulltext: str = "") -> dict:
    """
    Verify whether a manuscript claim sentence is supported by a cited ReferenceRecord
    (title + abstract + keywords + optional source_fulltext).

    Returns:
      {
        "verdict": "supported" | "partially_supported" | "unsupported_mismatch" | "unverifiable_no_source_text",
        "score": float (0.0 ~ 1.0),
        "matched_snippet": str,
        "missing_numeric_facts": list[str],
        "rationale": str,
        ...
      }
    """
    src = source_record or {}
    claim = (claim_text or "").strip()
    title = (src.get("title") or "").strip()
    title_alt = (src.get("title_alt") or "").strip()
    abstract = (src.get("abstract") or "").strip()
    kw_raw = src.get("keywords") or []
    keywords_str = ", ".join(str(k).strip() for k in kw_raw if str(k).strip()) if isinstance(kw_raw, list) else str(kw_raw).strip()
    fulltext = (source_fulltext or src.get("fulltext") or "").strip()
    year_val = src.get("year") or ""

    if not claim:
        return {
            "verdict": "unsupported_mismatch",
            "score": 0.0,
            "matched_snippet": "",
            "missing_numeric_facts": [],
            "rationale": "Empty claim text provided.",
            "term_overlap": 0.0,
            "numeric_match_ratio": 1.0,
            "topic_similarity": 0.0,
            "snippet_locator": "",
        }

    # Strip inline citations before comparing semantic claim content
    claim_clean = normalize_for_alignment(CITATION_IN_QUOTE_REGEX.sub(" ", claim), join_hyphen_space=True)
    claim_toks = _tokenize_mixed(claim_clean, drop_stopwords=True)
    claim_nums = _extract_numeric_facts(claim, source_year=year_val)

    # Honest unverifiable check when neither abstract nor fulltext exists
    if not abstract and not fulltext:
        meta_parts = [p for p in (title, title_alt, keywords_str) if p]
        meta_text = " | ".join(meta_parts)
        title_toks = set(_tokenize_mixed(meta_text, drop_stopwords=True))
        t_overlap = (
            sum(1 for t in claim_toks if t in title_toks) / max(1, len(claim_toks))
            if claim_toks and title_toks
            else 0.0
        )
        t_fuzzy = _fuzzy_score(claim_clean, normalize_for_alignment(meta_text, join_hyphen_space=True)) if meta_text else 0.0
        title_score = round(min(0.49, 0.55 * t_overlap + 0.45 * t_fuzzy), 4)
        snippet = f"[title@0:{len(title)}] {title}" if (title and t_overlap >= 0.25) else ""
        return {
            "verdict": "unverifiable_no_source_text",
            "score": title_score,
            "matched_snippet": snippet,
            "missing_numeric_facts": claim_nums,
            "rationale": (
                f"Source record lacks both abstract and fulltext (title/keywords only; title term overlap={t_overlap:.2f}). "
                "Cannot verify specific claim or quantitative facts without source body text."
            ),
            "term_overlap": round(t_overlap, 4),
            "numeric_match_ratio": 0.0 if claim_nums else 1.0,
            "topic_similarity": round(t_fuzzy, 4),
            "snippet_locator": f"title@0:{len(title)}" if snippet else "",
        }

    # Build searchable source sections
    sections = []
    if abstract:
        sections.append(("abstract", abstract))
    if fulltext:
        sections.append(("fulltext", fulltext))
    if title:
        sections.append(("title", title))
    if title_alt:
        sections.append(("title_alt", title_alt))
    if keywords_str:
        sections.append(("keywords", keywords_str))

    combined_source_raw = "\n".join(txt for _, txt in sections)
    combined_source_norm = normalize_for_alignment(combined_source_raw, join_hyphen_space=True).lower()
    src_toks_set = set(_tokenize_mixed(combined_source_norm, drop_stopwords=True))

    term_overlap = (
        sum(1 for t in claim_toks if t in src_toks_set) / max(1, len(claim_toks))
        if claim_toks and src_toks_set
        else 0.0
    )

    # Numeric / metric verification against combined source
    missing_numeric_facts = [
        nf for nf in claim_nums if not _numeric_fact_in_source(nf, combined_source_norm)
    ]
    numeric_match_ratio = (
        (len(claim_nums) - len(missing_numeric_facts)) / len(claim_nums)
        if claim_nums
        else 1.0
    )

    # Best snippet search across abstract / fulltext / title segments
    cand_windows = []
    for label, txt in sections:
        cand_windows.extend(_split_source_segments(txt, label))

    best_win = None
    best_win_score = -1.0
    for w in cand_windows:
        w_norm = normalize_for_alignment(w["text"], join_hyphen_space=True)
        if not w_norm:
            continue
        w_toks = set(_tokenize_mixed(w_norm, drop_stopwords=True))
        w_ov = (
            sum(1 for t in claim_toks if t in w_toks) / max(1, len(claim_toks))
            if claim_toks and w_toks
            else 0.0
        )
        w_fz = _fuzzy_score(claim_clean, w_norm)
        # Prefer abstract/fulltext over title-only when scores tie
        role_bonus = 0.03 if w["label"] in ("abstract", "fulltext") else 0.0
        w_comb = 0.55 * w_ov + 0.45 * w_fz + role_bonus
        if w_comb > best_win_score:
            best_win_score = w_comb
            best_win = (w, w_ov, w_fz)

    if best_win is not None:
        win_obj, win_ov, win_fz = best_win
        topic_similarity = round(win_fz, 4)
        snippet_locator = f"{win_obj['label']}@{win_obj['start']}:{win_obj['end']}"
        matched_snippet = f"[{snippet_locator}] {win_obj['text']}"
    else:
        win_ov = 0.0
        topic_similarity = 0.0
        snippet_locator = ""
        matched_snippet = ""

    # Overall alignment score
    effective_overlap = max(term_overlap, win_ov)
    if claim_nums:
        score = 0.42 * effective_overlap + 0.33 * topic_similarity + 0.25 * numeric_match_ratio
    else:
        score = 0.55 * effective_overlap + 0.45 * topic_similarity
    score = round(max(0.0, min(1.0, score)), 4)

    # Directional polarity conflict detection
    polarity_conflict = False
    polarity_note = ""
    if best_win is not None and effective_overlap >= 0.25:
        c_pol, c_cues = _detect_polarity_direction(claim_clean)
        s_pol, s_cues = _detect_polarity_direction(best_win[0]["text"])
        if c_pol != 0 and s_pol != 0 and c_pol != s_pol:
            polarity_conflict = True
            polarity_note = f"polarity_conflict (claim={c_cues[:2]} vs source={s_cues[:2]})"

    # Decision boundaries
    if missing_numeric_facts:
        if effective_overlap < 0.28 or (numeric_match_ratio == 0.0 and topic_similarity < 0.35):
            verdict = "unsupported_mismatch"
            rationale = (
                f"Low semantic alignment (overlap={effective_overlap:.2f}, sim={topic_similarity:.2f}) "
                f"and missing numeric facts {missing_numeric_facts}; likely wrong citation or fabricated metrics."
            )
        else:
            verdict = "partially_supported"
            rationale = (
                f"Topic aligns with source ({snippet_locator}, overlap={effective_overlap:.2f}), "
                f"but quantitative claim fact(s) {missing_numeric_facts} were not found in source text."
            )
    else:
        if score >= 0.48 and effective_overlap >= 0.35:
            verdict = "supported"
            rationale = (
                f"Claim aligns with {snippet_locator} (overlap={effective_overlap:.2f}, "
                f"sim={topic_similarity:.2f}, numeric_match={numeric_match_ratio:.2f})."
            )
        elif score >= 0.28 or effective_overlap >= 0.25:
            verdict = "partially_supported"
            rationale = (
                f"Partial topical overlap with {snippet_locator} (overlap={effective_overlap:.2f}, "
                f"sim={topic_similarity:.2f}); manual check recommended for exact claim scope."
            )
        else:
            verdict = "unsupported_mismatch"
            rationale = (
                f"Insufficient semantic overlap with source text (overlap={effective_overlap:.2f}, "
                f"sim={topic_similarity:.2f}); claim does not appear supported by cited reference."
            )

    if polarity_conflict:
        if verdict == "supported":
            verdict = "partially_supported"
        elif verdict == "partially_supported":
            verdict = "unsupported_mismatch"
        rationale = f"{polarity_note}: {rationale}"

    return {
        "verdict": verdict,
        "score": score,
        "matched_snippet": matched_snippet,
        "missing_numeric_facts": missing_numeric_facts,
        "polarity_conflict": polarity_conflict,
        "rationale": rationale,
        "term_overlap": round(effective_overlap, 4),
        "numeric_match_ratio": round(numeric_match_ratio, 4),
        "topic_similarity": topic_similarity,
        "snippet_locator": snippet_locator,
    }


def _try_exact_or_norm_in_text(quote, block_text):
    if not quote or not block_text:
        return None, None, None
    q_strip = quote.strip()
    idx = block_text.find(q_strip)
    if idx != -1:
        return "EXACT_MATCH", idx, idx + len(q_strip)

    for join_h in (False, True):
        q_norm = normalize_for_alignment(q_strip, join_hyphen_space=join_h)
        b_norm = normalize_for_alignment(block_text, join_hyphen_space=join_h)
        if not q_norm or not b_norm:
            continue
        idx_n = b_norm.find(q_norm)
        if idx_n != -1:
            return "NORMALIZED_MATCH", idx_n, idx_n + len(q_norm)
        idx_ci = b_norm.lower().find(q_norm.lower())
        if idx_ci != -1:
            return "NORMALIZED_MATCH", idx_ci, idx_ci + len(q_norm)
    return None, None, None


def _build_adjacent_windows(anchors):
    windows = []
    by_group = {}
    for a in anchors:
        sid = a.get("source_id") or a.get("doc_id") or "D1"
        p_key = a.get("page") if a.get("page") is not None else "__jats__"
        by_group.setdefault((sid, p_key), []).append(a)

    for _key, blk_list in by_group.items():
        for w_size in (2, 3):
            for i in range(len(blk_list) - w_size + 1):
                chunk = blk_list[i : i + w_size]
                joined = " ".join(c.get("text", "").strip() for c in chunk if c.get("text", "").strip())
                windows.append((chunk, joined))
    return windows


def _resolve_claimed_anchor(cand_anchors, locator_id, source_id=None):
    if not locator_id:
        return None
    loc_str = str(locator_id).strip()
    for a in cand_anchors:
        if a.get("anchor_id") == loc_str:
            return a
    if source_id:
        pref = f"{source_id}::{loc_str}"
        for a in cand_anchors:
            if a.get("anchor_id") == pref:
                return a
    for a in cand_anchors:
        if a.get("paragraph_id") == loc_str:
            return a
    return None


def _resolved_page(anc):
    if not anc or anc.get("locator_type") == "jats_paragraph":
        return None
    return anc.get("page")


def align_verbatim_quote(quote, source_id=None, locator_id=None, indexed_blocks=None, windows=None):
    """Align a verbatim quote against indexed text/PDF/JATS blocks."""
    blocks = indexed_blocks or []
    q_str = (quote or "").strip()
    q_norm = normalize_for_alignment(q_str, join_hyphen_space=True)
    q_len = len(normalize_for_alignment(q_str))
    s_cnt = _count_sentences(q_str)

    if source_id:
        cand_anchors = [
            a for a in blocks
            if a.get("source_id") == source_id or a.get("doc_id") == source_id
        ]
    else:
        cand_anchors = list(blocks)

    if not cand_anchors:
        return {
            "aligned": False,
            "alignment_status": "SOURCE_NOT_FOUND",
            "match_mode": "source_not_found",
            "resolved_source_id": source_id,
            "resolved_anchor_id": None,
            "resolved_paragraph_id": None,
            "resolved_page_number": None,
            "matched_block_ids": [],
            "page_numbers": [],
            "similarity": 0.0,
            "sentence_count": s_cnt,
            "quote_char_len": q_len,
        }

    claimed_anc = _resolve_claimed_anchor(cand_anchors, locator_id, source_id=source_id)
    if not q_str:
        return {
            "aligned": False,
            "alignment_status": "QUOTE_NOT_FOUND",
            "match_mode": "empty_quote",
            "resolved_source_id": source_id,
            "resolved_anchor_id": None,
            "resolved_paragraph_id": None,
            "resolved_page_number": None,
            "matched_block_ids": [],
            "page_numbers": [],
            "similarity": 0.0,
            "sentence_count": 0,
            "quote_char_len": 0,
        }

    def _build_hit(anc_list, status, mode, score=1.0, char_start=None, char_end=None):
        primary = anc_list[0]
        p_nums = sorted({p for p in (_resolved_page(a) for a in anc_list) if p is not None})
        return {
            "aligned": True,
            "alignment_status": status,
            "match_mode": mode,
            "resolved_source_id": primary.get("source_id") or primary.get("doc_id"),
            "resolved_anchor_id": primary.get("anchor_id"),
            "resolved_paragraph_id": primary.get("paragraph_id"),
            "resolved_page_number": _resolved_page(primary),
            "matched_block_ids": [a["anchor_id"] for a in anc_list],
            "page_numbers": p_nums,
            "char_start": char_start,
            "char_end": char_end,
            "similarity": round(score, 4),
            "sentence_count": s_cnt,
            "quote_char_len": q_len,
        }

    if claimed_anc:
        st, cs, ce = _try_exact_or_norm_in_text(q_str, claimed_anc.get("text", ""))
        if st:
            return _build_hit([claimed_anc], st, st.lower(), 1.0, cs, ce)

    if windows is None:
        windows = _build_adjacent_windows(cand_anchors)

    if claimed_anc:
        c_aid = claimed_anc["anchor_id"]
        for chunk, joined_txt in windows:
            if not any(c.get("anchor_id") == c_aid for c in chunk):
                continue
            st, cs, ce = _try_exact_or_norm_in_text(q_str, joined_txt)
            if st:
                return _build_hit(chunk, "CROSS_BLOCK_MATCH", "cross_block_claimed", 1.0, cs, ce)

    for anc in cand_anchors:
        if claimed_anc and anc.get("anchor_id") == claimed_anc.get("anchor_id"):
            continue
        st, cs, ce = _try_exact_or_norm_in_text(q_str, anc.get("text", ""))
        if st:
            return _build_hit([anc], st, f"relocated_{st.lower()}", 1.0, cs, ce)

    for chunk, joined_txt in windows:
        st, cs, ce = _try_exact_or_norm_in_text(q_str, joined_txt)
        if st:
            return _build_hit(chunk, "CROSS_BLOCK_MATCH", "cross_block_relocated", 1.0, cs, ce)

    best_score, best_anc = 0.0, None
    for anc in cand_anchors:
        b_norm = normalize_for_alignment(anc.get("text", ""), join_hyphen_space=True)
        if not b_norm:
            continue
        score = _fuzzy_score(q_norm, b_norm)
        if score > best_score:
            best_score, best_anc = score, anc

    if best_anc and best_score >= 0.78:
        return _build_hit([best_anc], "FUZZY_PARTIAL", "fuzzy_partial", best_score)

    return {
        "aligned": False,
        "alignment_status": "QUOTE_NOT_FOUND",
        "match_mode": "not_found",
        "resolved_source_id": source_id,
        "resolved_anchor_id": best_anc["anchor_id"] if (best_anc and best_score >= 0.45) else None,
        "resolved_paragraph_id": best_anc.get("paragraph_id") if (best_anc and best_score >= 0.45) else None,
        "resolved_page_number": None,
        "matched_block_ids": [],
        "page_numbers": [],
        "similarity": round(best_score, 4),
        "sentence_count": s_cnt,
        "quote_char_len": q_len,
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Claim-to-Source Evidence Aligner")
    parser.add_argument("--claim", required=True, help="Claim sentence to verify")
    parser.add_argument("--source-json", required=True, help="Path to ReferenceRecord JSON")
    parser.add_argument("--fulltext", default="", help="Optional path to source fulltext file")
    args = parser.parse_args()

    with open(args.source_json, "r", encoding="utf-8") as f:
        src = json.load(f)
    ft = ""
    if args.fulltext and os.path.isfile(args.fulltext):
        with open(args.fulltext, "r", encoding="utf-8", errors="replace") as f:
            ft = f.read()

    res = align_claim_to_source(args.claim, src, ft)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
