#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
citation_auditor.py - 6-Dimension Deterministic Citation Auditor & Offline Anti-Fake DOI Blocker.
Dimensions:
  1. Numbering & order consistency (actionable_high)
  2. Bidirectional closure: dangling citations, uncited entries, caption/appendix sync (actionable_high)
  3. Dedup & disambiguation completeness (actionable_high / advisory_high)
  4. Target style compliance & punctuation integrity (actionable_high)
  5. Offline metadata & DOI-prefix vs publisher anti-fake check (advisory_high)
  6. Claim-to-source sentence-level verification via evidence_aligner (advisory_high / medium)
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

import dedup_engine
import evidence_aligner
import manuscript_sync
import style_formatter

DOI_SYNTAX_RE = re.compile(r"^10\.\d{4,9}/[-._;()/:a-zA-Z0-9]+$")

# >= 27 major scholarly publisher DOI prefixes
DOI_PUBLISHER_PREFIXES = {
    "10.1038": {"publisher": "Nature / Springer Nature", "keywords": ["nature", "scientific reports", "nature communications", "nature machine intelligence"]},
    "10.1109": {"publisher": "IEEE", "keywords": ["ieee", "transactions on"]},
    "10.1145": {"publisher": "ACM", "keywords": ["acm", "sigmod", "siggraph", "chi ", "communications of the acm"]},
    "10.1016": {"publisher": "Elsevier", "keywords": ["elsevier", "cell ", "lancet", "science direct", "sciencedirect", "artificial intelligence"]},
    "10.1007": {"publisher": "Springer", "keywords": ["springer", "lecture notes in computer science", "lncs"]},
    "10.1126": {"publisher": "AAAS / Science", "keywords": ["science", "science advances", "science robotics"]},
    "10.1021": {"publisher": "ACS", "keywords": ["acs ", "journal of the american chemical society", "jacs", "analytical chemistry"]},
    "10.1039": {"publisher": "RSC", "keywords": ["royal society of chemistry", "rsc", "chemical communications"]},
    "10.1002": {"publisher": "Wiley", "keywords": ["wiley", "advanced materials", "angewandte chemie"]},
    "10.1093": {"publisher": "Oxford University Press", "keywords": ["oxford", "bioinformatics", "nucleic acids research"]},
    "10.1017": {"publisher": "Cambridge University Press", "keywords": ["cambridge", "journal of fluid mechanics"]},
    "10.1080": {"publisher": "Taylor & Francis", "keywords": ["taylor & francis", "taylor and francis"]},
    "10.1371": {"publisher": "PLOS", "keywords": ["plos one", "plos biology", "plos computational biology", "plos"]},
    "10.3389": {"publisher": "Frontiers", "keywords": ["frontiers in"]},
    "10.3390": {"publisher": "MDPI", "keywords": ["mdpi", "sensors", "molecules", "applied sciences"]},
    "10.48550": {"publisher": "arXiv", "keywords": ["arxiv"]},
    "10.1103": {"publisher": "APS", "keywords": ["physical review", "phys. rev."]},
    "10.1063": {"publisher": "AIP", "keywords": ["aip", "journal of chemical physics", "applied physics letters"]},
    "10.1088": {"publisher": "IOP", "keywords": ["iop", "journal of physics"]},
    "10.1073": {"publisher": "PNAS", "keywords": ["pnas", "proceedings of the national academy of sciences"]},
    "10.1097": {"publisher": "Wolters Kluwer", "keywords": ["wolters kluwer", "lippincott"]},
    "10.1177": {"publisher": "SAGE", "keywords": ["sage", "international journal of robotics research"]},
    "10.1056": {"publisher": "NEJM", "keywords": ["new england journal of medicine", "nejm"]},
    "10.1136": {"publisher": "BMJ", "keywords": ["bmj", "british medical journal"]},
    "10.1360": {"publisher": "Science China / 中国科学", "keywords": ["中国科学", "science china"]},
    "10.11897": {"publisher": "计算机学报", "keywords": ["计算机学报", "chinese journal of computers"]},
    "10.13328": {"publisher": "软件学报", "keywords": ["软件学报", "journal of software"]},
}

# Venue keywords that uniquely identify a competing publisher when matched against a mismatched DOI prefix
_EXCLUSIVE_VENUE_OWNER = [
    (re.compile(r"^nature(?:\s+[a-z]+)?$", re.I), {"10.1038", "10.1007"}, "Nature / Springer Nature"),
    (re.compile(r"\bieee\s+trans|\bieee\s+access|\bieee\b", re.I), {"10.1109"}, "IEEE"),
    (re.compile(r"\bacm\s+trans|\bcommunications of the acm\b|\bsigmod\b|\bsigkdd\b", re.I), {"10.1145"}, "ACM"),
    (re.compile(r"^science$|^science\s+(?:advances|robotics|immunology)$", re.I), {"10.1126"}, "AAAS / Science"),
    (re.compile(r"\bplos\s+(?:one|biology|genetics|medicine|computational biology)\b", re.I), {"10.1371"}, "PLOS"),
    (re.compile(r"\bfrontiers\s+in\b", re.I), {"10.3389"}, "Frontiers"),
    (re.compile(r"\bnew england journal of medicine\b|\bnejm\b", re.I), {"10.1056"}, "NEJM"),
    (re.compile(r"\bpnas\b|\bproceedings of the national academy of sciences\b", re.I), {"10.1073"}, "PNAS"),
    (re.compile(r"^计算机学报$"), {"10.11897"}, "计算机学报"),
    (re.compile(r"^软件学报$"), {"10.13328"}, "软件学报"),
    (re.compile(r"\b物理review\b|\bphysical review\b", re.I), {"10.1103"}, "APS"),
    (re.compile(r"\blike\s*arxiv\b|\barxiv\b", re.I), {"10.48550"}, "arXiv"),
]


def _extract_doi_prefix(doi: str) -> str:
    m = re.match(r"^(10\.\d{4,9})/", (doi or "").strip())
    return m.group(1) if m else ""


def _check_doi_publisher_consistency(rec: dict) -> dict:
    doi = (rec.get("doi") or "").strip().lower()
    if not doi:
        return {"verification_status": "no_doi", "prefix": "", "expected_publisher": "", "mismatch_detail": ""}
    if not DOI_SYNTAX_RE.match(doi):
        return {
            "verification_status": "invalid_doi_syntax",
            "prefix": _extract_doi_prefix(doi),
            "expected_publisher": "",
            "mismatch_detail": f"DOI '{doi}' fails RFC/CrossRef syntax regex.",
        }

    prefix = _extract_doi_prefix(doi)
    prefix_info = DOI_PUBLISHER_PREFIXES.get(prefix)
    venue = (rec.get("venue") or "").strip()
    publisher = (rec.get("publisher") or "").strip()
    combined_vp = f"{venue} {publisher}".strip()

    # Check if venue strictly belongs to a specific publisher and prefix disagrees
    for v_pat, allowed_prefixes, owner_name in _EXCLUSIVE_VENUE_OWNER:
        if venue and v_pat.search(venue):
            if prefix not in allowed_prefixes:
                p_name = prefix_info["publisher"] if prefix_info else f"prefix {prefix}"
                return {
                    "verification_status": "doi_publisher_mismatch",
                    "prefix": prefix,
                    "expected_publisher": owner_name,
                    "mismatch_detail": (
                        f"Venue '{venue}' belongs to {owner_name} (expected prefix {sorted(allowed_prefixes)}), "
                        f"but DOI '{doi}' uses prefix {prefix} ({p_name})."
                    ),
                }

    # Check if declared publisher field explicitly names a competing publisher
    if publisher and prefix_info:
        pub_low = publisher.lower()
        for other_pref, other_info in DOI_PUBLISHER_PREFIXES.items():
            if other_pref == prefix:
                continue
            if other_info["publisher"].lower() == pub_low:
                return {
                    "verification_status": "doi_publisher_mismatch",
                    "prefix": prefix,
                    "expected_publisher": other_info["publisher"],
                    "mismatch_detail": f"Publisher '{publisher}' conflicts with DOI prefix {prefix} ({prefix_info['publisher']}).",
                }

    return {
        "verification_status": "unverified_offline",
        "prefix": prefix,
        "expected_publisher": prefix_info["publisher"] if prefix_info else "unknown_prefix",
        "mismatch_detail": "",
    }


def _extract_claim_sentences_from_text(text: str, fmt: str = "auto") -> list[dict]:
    """Extract sentences containing real citation markers from manuscript body for automated claim checking."""
    claims = []
    det_fmt = manuscript_sync._detect_format(text or "", fmt)
    lines = (text or "").splitlines()
    in_bib = False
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
        sents = re.split(r"(?<=[.?!。！？])\s+|(?<=[。！？])", s)
        for sent in sents:
            sent = sent.strip()
            if not sent:
                continue
            anchors = manuscript_sync._scan_line_anchors(sent, l_idx, "body", det_fmt)
            nums = []
            keys = []
            for a in anchors:
                nums.extend(a.get("numbers") or [])
                keys.extend(a.get("keys") or [])
            if nums or keys:
                claims.append({"line": l_idx, "claim_text": sent, "numbers": nums, "keys": keys})
    return claims


def audit_citation_workspace(
    manuscript_sync_result: dict,
    canonical_records: list[dict],
    dedup_report: dict,
    target_style: str,
    claim_verifications: list[dict] | None = None,
    source_texts: dict[str, str] | None = None,
) -> dict:
    """
    Run 6-dimension deterministic audit over synchronized manuscript + canonical bibliography.
    Separates actionable_high (fixable programmatically) from advisory_high (requires human check).
    """
    st = style_formatter.normalize_style_name(target_style)
    sync_res = manuscript_sync_result or {}
    dedup = dedup_report or {}
    src_texts = source_texts or {}
    rec_by_cid = {r["canonical_id"]: r for r in (canonical_records or []) if r.get("canonical_id")}
    ordered_cids = sync_res.get("ordered_canonical_ids") or []
    updated_text = sync_res.get("updated_text") or ""

    issues = []
    manual_review_items = []
    doi_audit_records = []
    claim_evidence_matrix = []

    def add_issue(severity, dim, code, target_id, detail, repair_hint=""):
        item = {
            "severity": severity,
            "dimension": dim,
            "code": code,
            "target_id": target_id,
            "detail": detail,
            "repair_hint": repair_hint,
        }
        issues.append(item)
        if severity == "advisory_high":
            manual_review_items.append(item)

    # ------------------------------------------------------------------
    # Dimension 1: Numbering & Order Consistency (actionable_high)
    # ------------------------------------------------------------------
    scan_after = manuscript_sync.scan_manuscript_citations(updated_text, fmt=sync_res.get("format", "auto"))
    if "[[" in updated_text and "[[CITE:" in updated_text:
        add_issue(
            "actionable_high", "dim1_numbering", "UNRESOLVED_CITE_PLACEHOLDER", "manuscript",
            "Found unresolved [[CITE:...]] placeholder in updated manuscript.",
            "Run manuscript_sync remap_and_renumber to resolve all placeholders.",
        )

    if st in ("gbt7714_numeric", "ieee", "nature", "vancouver") and scan_after.get("format") not in ("latex",):
        seen_order = []
        seen_set = set()
        max_seen = 0
        for anc in scan_after.get("anchors", []):
            if anc["kind"] == "numeric":
                for n in anc["numbers"]:
                    if n not in seen_set:
                        if n != max_seen + 1:
                            add_issue(
                                "actionable_high", "dim1_numbering", "NON_SEQUENTIAL_NUMBERING",
                                f"line_{anc['line']}",
                                f"First appearance of [{n}] at line {anc['line']} ({anc['zone']}) expected [{max_seen + 1}].",
                                "Re-run remap_and_renumber in order of first appearance.",
                            )
                        seen_set.add(n)
                        seen_order.append(n)
                        max_seen = max(max_seen, n)

        # Check range compression for GB/T 7714 numeric: [1, 2, 3] should be [1-3]
        if st == "gbt7714_numeric":
            for anc in scan_after.get("anchors", []):
                if anc["kind"] == "numeric" and len(anc["numbers"]) >= 3:
                    nums_s = sorted(set(anc["numbers"]))
                    has_3_run = any(nums_s[i] + 1 == nums_s[i + 1] and nums_s[i + 1] + 1 == nums_s[i + 2] for i in range(len(nums_s) - 2))
                    if has_3_run and "-" not in anc["raw"] and "–" not in anc["raw"]:
                        add_issue(
                            "actionable_high", "dim1_numbering", "UNCOMPRESSED_NUMERIC_RANGE",
                            f"line_{anc['line']}",
                            f"Citation {anc['raw']} contains >=3 consecutive numbers and should be compressed with '-'.",
                            "Use format_intext_citation() to compress consecutive ranges.",
                        )

    # ------------------------------------------------------------------
    # Dimension 2: Bidirectional Closure (actionable_high)
    # ------------------------------------------------------------------
    for dc in (sync_res.get("dangling_citations") or []):
        add_issue(
            "actionable_high", "dim2_closure", "DANGLING_CITATION",
            str(dc.get("raw") or dc.get("number") or "unknown"),
            f"Dangling citation '{dc.get('raw')}' at line {dc.get('line')} ({dc.get('zone')}) has no matching bibliography record.",
            "Remove invalid citation or add matching record to bibliography.",
        )

    uncited_list = (
        sync_res["uncited_in_manuscript_bib_ids"]
        if "uncited_in_manuscript_bib_ids" in sync_res
        else (sync_res.get("uncited_canonical_ids") or [])
    )
    for ucid in uncited_list:
        if ucid not in rec_by_cid:
            continue
        rec_u = rec_by_cid[ucid]
        # Only flag if manuscript actually uses citations
        if scan_after.get("anchors"):
            add_issue(
                "actionable_high", "dim2_closure", "UNCITED_BIB_ENTRY",
                ucid,
                f"Bibliography record {ucid} ('{rec_u.get('title', '')[:50]}') is never cited in manuscript.",
                "Cite in relevant claim or prune unused entry from reference list.",
            )

    # Check bibliography line count vs ordered_cids
    fmt_bib = sync_res.get("formatted_bibliography") or []
    if ordered_cids and len(fmt_bib) != len(ordered_cids):
        add_issue(
            "actionable_high", "dim2_closure", "BIB_COUNT_MISMATCH",
            "bibliography",
            f"Formatted bibliography count ({len(fmt_bib)}) != cited canonical count ({len(ordered_cids)}).",
            "Regenerate bibliography section from ordered_canonical_ids.",
        )

    # ------------------------------------------------------------------
    # Dimension 3: Dedup & Disambiguation Completeness
    # ------------------------------------------------------------------
    # Residual duplicate check among canonical records
    for i in range(len(canonical_records)):
        for j in range(i + 1, len(canonical_records)):
            r1, r2 = canonical_records[i], canonical_records[j]
            ev = dedup_engine._evaluate_pair(r1, r2)
            if ev["decision"] == "merge":
                add_issue(
                    "actionable_high", "dim3_dedup", "RESIDUAL_DUPLICATE",
                    f"{r1.get('canonical_id')}+{r2.get('canonical_id')}",
                    f"Residual duplicate detected between {r1.get('canonical_id')} and {r2.get('canonical_id')}: {ev['detail']}",
                    "Re-run deduplicate_references() over canonical list.",
                )

    # Same in-text author label + same year missing a/b suffix in author-year style
    if st in ("gbt7714_author_year", "apa7"):
        ay_seen = {}
        for r in canonical_records:
            lbl = style_formatter._intext_author_display_label(r, style=st).lower()
            yr_full = f"{r.get('year') or ''}{r.get('year_suffix') or ''}"
            if lbl and yr_full:
                ay_seen.setdefault((lbl, yr_full), []).append(r.get("canonical_id"))
        for (lbl, yrf), cids in ay_seen.items():
            if len(cids) > 1:
                add_issue(
                    "actionable_high", "dim3_dedup", "AUTHOR_YEAR_SUFFIX_COLLISION",
                    ",".join(cids),
                    f"Records {cids} share author '{lbl}' and year '{yrf}' without distinct a/b suffix.",
                    "Run assign_author_year_suffixes() before formatting.",
                )

    for amb in (dedup.get("ambiguous_pairs") or []):
        add_issue(
            "advisory_high", "dim3_dedup", "AMBIGUOUS_DUPLICATE_PAIR",
            ",".join(amb.get("record_ids") or []),
            amb.get("detail", "Ambiguous reference pair requires human confirmation."),
            "Confirm whether records are distinct works or same publication.",
        )

    # ------------------------------------------------------------------
    # Dimension 4: Target Style Formatting Compliance (actionable_high)
    # ------------------------------------------------------------------
    bad_punct_pats = [
        (r"\(\s*\)", "Empty parentheses '()'"),
        (r":\s*\.", "Colon followed by period ': .'"),
        (r"et al\.\.", "Double period after 'et al..'"),
        (r",\s*\.(?!\.\.)", "Comma followed by period ', .'"),
    ]
    for idx, entry in enumerate(fmt_bib, 1):
        for pat, desc in bad_punct_pats:
            if re.search(pat, entry):
                add_issue(
                    "actionable_high", "dim4_style", "BROKEN_PUNCTUATION",
                    f"bib_{idx}",
                    f"Formatted entry #{idx} has {desc}: {entry[:100]}",
                    "Clean missing field templates in style_formatter.",
                )
        if st == "gbt7714_numeric":
            if not re.search(r"\[(J/OL|EB/OL|J|C|M|D|R|S|P|Z)\]", entry):
                add_issue(
                    "actionable_high", "dim4_style", "MISSING_GBT_DOC_TYPE_CODE",
                    f"bib_{idx}",
                    f"GB/T 7714 entry #{idx} missing document type code [J]/[C]/[M]/...: {entry[:80]}",
                    "Include doc_type_code in GB/T 7714 bibliography entry.",
                )

    if st in ("apa7", "gbt7714_author_year"):
        bib_cids = [c for c in (sync_res.get("bibliography_canonical_ids") or []) if c in rec_by_cid]
        if not bib_cids and fmt_bib and ordered_cids:
            # Infer canonical order from formatted bibliography lines by title match
            inferred_cids = []
            for entry in fmt_bib:
                el = entry.lower()
                for c in ordered_cids:
                    t = (rec_by_cid.get(c, {}).get("title") or "").strip().lower()
                    if t and t in el and c not in inferred_cids:
                        inferred_cids.append(c)
                        break
            bib_cids = inferred_cids
        if len(bib_cids) >= 2:
            expected_cids = sorted(bib_cids, key=lambda c: style_formatter.author_year_sort_key(rec_by_cid[c]))
            if bib_cids != expected_cids:
                add_issue(
                    "actionable_high", "dim4_style", "BIB_SORT_ORDER_VIOLATION",
                    "bibliography",
                    f"{st} bibliography order {bib_cids} violates author-year sort order {expected_cids}.",
                    "Sort bibliography using style_formatter.author_year_sort_key() (solo before multi-author, then 2nd/3rd author surnames).",
                )

    # ------------------------------------------------------------------
    # Dimension 5: Offline Metadata & Fake DOI Blocker (advisory_high)
    # ------------------------------------------------------------------
    for rec in canonical_records:
        cid = rec.get("canonical_id") or rec.get("record_id") or ""
        doi_chk = _check_doi_publisher_consistency(rec)
        doi_audit_records.append({
            "canonical_id": cid,
            "doi": rec.get("doi", ""),
            "prefix": doi_chk["prefix"],
            "expected_publisher": doi_chk["expected_publisher"],
            "verification_status": doi_chk["verification_status"],
            "detail": doi_chk["mismatch_detail"],
        })
        if doi_chk["verification_status"] == "invalid_doi_syntax":
            add_issue(
                "advisory_high", "dim5_metadata", "INVALID_DOI_SYNTAX",
                cid, doi_chk["mismatch_detail"],
                "Verify DOI manually; do not fabricate or guess.",
            )
        elif doi_chk["verification_status"] == "doi_publisher_mismatch":
            add_issue(
                "advisory_high", "dim5_metadata", "DOI_PUBLISHER_MISMATCH",
                cid, doi_chk["mismatch_detail"],
                "Suspected fabricated or mismatched DOI; verify against official CrossRef/publisher record.",
            )

        # Year validity check (1800 ~ 2027)
        yr_str = str(rec.get("year") or "").strip()
        if yr_str:
            if not yr_str.isdigit() or not (1800 <= int(yr_str) <= 2027):
                add_issue(
                    "advisory_high", "dim5_metadata", "INVALID_YEAR_RANGE",
                    cid, f"Record {cid} has suspicious publication year '{yr_str}' (expected 1800-2027).",
                )

        # Reversed page range check (e.g. 215-102)
        pg_str = str(rec.get("pages") or "").strip()
        pg_m = re.match(r"^(\d+)\s*[-–—]\s*(\d+)$", pg_str)
        if pg_m:
            p_start, p_end = int(pg_m.group(1)), int(pg_m.group(2))
            if p_start > p_end:
                add_issue(
                    "advisory_high", "dim5_metadata", "REVERSED_PAGE_RANGE",
                    cid, f"Record {cid} has reversed page range '{pg_str}' ({p_start} > {p_end}).",
                    "Confirm true start/end pages against source PDF/database.",
                )

        # Missing core metadata fields
        if rec.get("missing_fields"):
            add_issue(
                "advisory_high", "dim5_metadata", "MISSING_CORE_METADATA",
                cid, f"Record {cid} missing core fields for {rec.get('entry_type')}: {rec['missing_fields']}.",
                "Mark for human confirmation or backfill from verified database export.",
            )

    # ------------------------------------------------------------------
    # Dimension 6: Claim-to-Source Verification (evidence_aligner)
    # ------------------------------------------------------------------
    # Build lookup from new_num -> canonical_id and cite_key -> canonical_id
    num_to_cid = {i + 1: cid for i, cid in enumerate(ordered_cids)}
    key_to_cid = {}
    for r in canonical_records:
        cid = r.get("canonical_id")
        if cid:
            key_to_cid[cid] = cid
            for ck in (r.get("cite_keys") or []):
                key_to_cid[ck] = cid

    auto_claims = _extract_claim_sentences_from_text(updated_text, fmt=sync_res.get("format", "auto")) if updated_text else []
    ver_inputs = list(claim_verifications or [])
    if not ver_inputs and auto_claims:
        for ex in auto_claims:
            cids = []
            for n in ex["numbers"]:
                if n in num_to_cid:
                    cids.append(num_to_cid[n])
            for k in ex["keys"]:
                if k in key_to_cid:
                    cids.append(key_to_cid[k])
                else:
                    ay_cid = manuscript_sync._match_author_year_token_to_canonical(k, canonical_records)
                    if ay_cid and ay_cid in rec_by_cid:
                        cids.append(ay_cid)
            for cid in dict.fromkeys(cids):
                ver_inputs.append({
                    "line": ex["line"],
                    "claim_text": ex["claim_text"],
                    "canonical_id": cid,
                })

    for cv in ver_inputs:
        cid = cv.get("canonical_id") or key_to_cid.get(cv.get("cite_key", ""), "")
        rec = rec_by_cid.get(cid)
        if not rec:
            continue
        ft = cv.get("source_fulltext") or src_texts.get(cid) or ""
        res = evidence_aligner.align_claim_to_source(cv.get("claim_text", ""), rec, source_fulltext=ft)
        row = {
            "line": cv.get("line"),
            "canonical_id": cid,
            "claim_text": cv.get("claim_text", ""),
            "verdict": res["verdict"],
            "score": res["score"],
            "matched_snippet": res["matched_snippet"],
            "missing_numeric_facts": res["missing_numeric_facts"],
            "rationale": res["rationale"],
        }
        claim_evidence_matrix.append(row)

        if res["verdict"] == "unsupported_mismatch":
            add_issue(
                "advisory_high", "dim6_claim_alignment", "CLAIM_SOURCE_MISMATCH",
                cid,
                f"Claim at line {cv.get('line')} does not match cited source {cid}: {res['rationale']}",
                "Verify cited reference or replace with supporting work.",
            )
        elif res["verdict"] == "partially_supported" and res["missing_numeric_facts"]:
            add_issue(
                "advisory_high", "dim6_claim_alignment", "CLAIM_NUMERIC_FACT_MISMATCH",
                cid,
                f"Claim at line {cv.get('line')} cites {cid} but numeric facts {res['missing_numeric_facts']} not found in source.",
                "Verify claimed percentages/metrics against original paper.",
            )
        elif res["verdict"] == "unverifiable_no_source_text":
            add_issue(
                "medium", "dim6_claim_alignment", "CLAIM_UNVERIFIABLE_NO_SOURCE_TEXT",
                cid,
                f"Source {cid} has no abstract or fulltext for claim at line {cv.get('line')}.",
                "Supply abstract/PDF to verify claim alignment.",
            )

    empty_matrix_unresolved = bool(auto_claims) and len(claim_evidence_matrix) == 0
    if empty_matrix_unresolved:
        add_issue(
            "advisory_high", "dim6_claim_alignment", "CLAIM_ALIGNMENT_UNRESOLVED",
            "manuscript",
            f"Manuscript contains {len(auto_claims)} cited claim sentence(s), but none could be resolved into claim_evidence_matrix.",
            "Supply explicit claim_verifications or verify citation-to-canonical mapping.",
        )

    counts = {
        "actionable_high": sum(1 for i in issues if i["severity"] == "actionable_high"),
        "advisory_high": sum(1 for i in issues if i["severity"] == "advisory_high"),
        "medium": sum(1 for i in issues if i["severity"] == "medium"),
        "low": sum(1 for i in issues if i["severity"] == "low"),
    }

    # Dimension summary scores (0-100)
    dim_penalties = {}
    for iss in issues:
        d = iss["dimension"]
        w = 25 if iss["severity"] == "actionable_high" else (12 if iss["severity"] == "advisory_high" else 5)
        dim_penalties[d] = dim_penalties.get(d, 0) + w
    if empty_matrix_unresolved:
        dim_penalties["dim6_claim_alignment"] = 100
    dim_keys = ["dim1_numbering", "dim2_closure", "dim3_dedup", "dim4_style", "dim5_metadata", "dim6_claim_alignment"]
    dim_scores = {dk: max(0, 100 - dim_penalties.get(dk, 0)) for dk in dim_keys}
    overall_score = round(sum(dim_scores.values()) / len(dim_scores), 1)

    return {
        "target_style": st,
        "actionable_high_count": counts["actionable_high"],
        "advisory_high_count": counts["advisory_high"],
        "medium_count": counts["medium"],
        "low_count": counts["low"],
        "dimension_scores": dim_scores,
        "overall_audit_score": overall_score,
        "issues": issues,
        "manual_review_items": manual_review_items,
        "doi_audit_records": doi_audit_records,
        "claim_evidence_matrix": claim_evidence_matrix,
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="6-Dimension Citation Workspace Auditor")
    parser.add_argument("--sync-json", required=True)
    parser.add_argument("--dedup-json", required=True)
    parser.add_argument("--style", default="gbt7714_numeric")
    args = parser.parse_args()
    sync_res = json.load(open(args.sync_json, "r", encoding="utf-8"))
    dedup_res = json.load(open(args.dedup_json, "r", encoding="utf-8"))
    rep = audit_citation_workspace(sync_res, dedup_res.get("canonical_records", []), dedup_res, args.style)
    print(json.dumps(rep, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
