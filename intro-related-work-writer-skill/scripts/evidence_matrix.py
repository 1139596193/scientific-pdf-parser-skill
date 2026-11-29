#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
evidence_matrix.py - Writing-vs-Verification Separation State Machine & Deterministic
Evidence Graph Consistency Validator.
Manages evidence_state.json: EvidenceCard, TaxonomyRoute, ConflictRecord, GapItem,
ContributionItem, incremental --replaces-id patches, matrix validation, and comparison table export.
Top-level imports are strictly restricted to Python standard library.
"""

import argparse
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RESOURCES_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "resources"))

VALID_EVIDENCE_STATUS = {"verified_fulltext", "bib_abstract_only", "unverified_no_source"}
VALID_GAP_DERIVATION_TYPES = {"shared_limitation", "uncovered_scenario", "literature_conflict", "author_judgment"}
VALID_CONTRIB_CATEGORIES = {"theory", "method", "empirical", "system", "resource"}

_COLLECTION_ID_FIELD = {
    "evidence_cards": "card_id",
    "taxonomy_routes": "route_id",
    "conflict_records": "conflict_id",
    "gap_items": "gap_id",
    "contribution_items": "contrib_id",
}


def create_empty_state(case_id: str, language: str = "zh", target_style: str = "gbt7714_numeric") -> dict:
    return {
        "schema_version": "intro_rw_evidence_state/v1",
        "case_id": str(case_id or "unknown"),
        "language": language,
        "target_style": target_style,
        "evidence_cards": [],
        "taxonomy_routes": [],
        "conflict_records": [],
        "gap_items": [],
        "contribution_items": [],
        "this_work_positioning": {},
        "patch_history": [],
    }


def load_state(state_path: str) -> dict:
    with open(state_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_state(state: dict, state_path: str):
    os.makedirs(os.path.dirname(os.path.abspath(state_path)), exist_ok=True)
    with open(state_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _normalize_card(item: dict) -> dict:
    ev_status = str(item.get("evidence_status") or "unverified_no_source").strip()
    if ev_status not in VALID_EVIDENCE_STATUS:
        ev_status = "unverified_no_source"
    return {
        "card_id": str(item.get("card_id") or "").strip(),
        "cite_key": str(item.get("cite_key") or "").strip(),
        "source_file": str(item.get("source_file") or "").strip(),
        "locator": str(item.get("locator") or "").strip(),
        "route_id": str(item.get("route_id") or "").strip(),
        "problem_scope": str(item.get("problem_scope") or "").strip(),
        "method_summary": str(item.get("method_summary") or "").strip(),
        "key_findings": str(item.get("key_findings") or "").strip(),
        "applicable_conditions": str(item.get("applicable_conditions") or "").strip(),
        "limitations": str(item.get("limitations") or "").strip(),
        "verbatim_anchor": str(item.get("verbatim_anchor") or "").strip(),
        "evidence_status": ev_status,
    }


def _normalize_route(item: dict) -> dict:
    return {
        "route_id": str(item.get("route_id") or "").strip(),
        "name": str(item.get("name") or "").strip(),
        "grouping_axis": str(item.get("grouping_axis") or "").strip(),
        "description": str(item.get("description") or "").strip(),
        "card_ids": [str(x).strip() for x in (item.get("card_ids") or []) if str(x).strip()],
        "shared_strengths": str(item.get("shared_strengths") or "").strip(),
        "shared_limitations": str(item.get("shared_limitations") or "").strip(),
        "contrast_with_this_work": str(item.get("contrast_with_this_work") or "").strip(),
    }


def _normalize_conflict(item: dict) -> dict:
    return {
        "conflict_id": str(item.get("conflict_id") or "").strip(),
        "topic": str(item.get("topic") or "").strip(),
        "cite_key_a": str(item.get("cite_key_a") or "").strip(),
        "claim_a": str(item.get("claim_a") or "").strip(),
        "cite_key_b": str(item.get("cite_key_b") or "").strip(),
        "claim_b": str(item.get("claim_b") or "").strip(),
        "resolution_note": str(item.get("resolution_note") or "").strip(),
    }


def _normalize_gap(item: dict) -> dict:
    dtype = str(item.get("derivation_type") or "shared_limitation").strip()
    if dtype not in VALID_GAP_DERIVATION_TYPES:
        dtype = "shared_limitation"
    return {
        "gap_id": str(item.get("gap_id") or "").strip(),
        "statement": str(item.get("statement") or "").strip(),
        "derivation_type": dtype,
        "supporting_card_ids": [str(x).strip() for x in (item.get("supporting_card_ids") or []) if str(x).strip()],
        "supporting_conflict_ids": [str(x).strip() for x in (item.get("supporting_conflict_ids") or []) if str(x).strip()],
        "how_this_work_addresses": str(item.get("how_this_work_addresses") or "").strip(),
        "author_fact_ids": [str(x).strip() for x in (item.get("author_fact_ids") or []) if str(x).strip()],
    }


def _normalize_contribution(item: dict) -> dict:
    cat = str(item.get("claim_category") or "method").strip().lower()
    if cat not in VALID_CONTRIB_CATEGORIES:
        cat = "method"
    return {
        "contrib_id": str(item.get("contrib_id") or "").strip(),
        "claim_text": str(item.get("claim_text") or "").strip(),
        "claim_category": cat,
        "author_fact_ids": [str(x).strip() for x in (item.get("author_fact_ids") or []) if str(x).strip()],
        "scope_caveat": str(item.get("scope_caveat") or "").strip(),
        "epistemic_level": str(item.get("epistemic_level") or "L3").strip(),
    }


_NORMALIZERS = {
    "evidence_cards": _normalize_card,
    "taxonomy_routes": _normalize_route,
    "conflict_records": _normalize_conflict,
    "gap_items": _normalize_gap,
    "contribution_items": _normalize_contribution,
}


def upsert_item(state: dict, collection: str, item: dict, replaces_id: str | None = None) -> dict:
    """
    Insert or replace an item in evidence_state.json.
    Supports --replaces-id hot-patching so revisions stay atomic without duplicate rows.
    """
    if collection not in _COLLECTION_ID_FIELD:
        raise ValueError(f"Unsupported collection: {collection}")
    id_key = _COLLECTION_ID_FIELD[collection]
    norm_fn = _NORMALIZERS[collection]
    norm = norm_fn(item)
    if not norm.get(id_key):
        raise ValueError(f"Item in '{collection}' missing required '{id_key}'.")

    target_id = replaces_id or norm[id_key]
    arr = state.setdefault(collection, [])
    replaced = False
    new_arr = []
    for existing in arr:
        if existing.get(id_key) == target_id:
            if not replaced:
                new_arr.append(norm)
                replaced = True
        elif existing.get(id_key) == norm[id_key]:
            # Avoid colliding IDs when replaces_id differed from new ID
            continue
        else:
            new_arr.append(existing)
    if not replaced:
        new_arr.append(norm)
    state[collection] = new_arr
    state.setdefault("patch_history", []).append({
        "collection": collection,
        "action": "replace" if replaced else "insert",
        "target_id": target_id,
        "new_id": norm[id_key],
    })
    return state


def apply_patch_batch(state: dict, patch_obj: dict, replaces_id: str | None = None) -> dict:
    """Apply a structured patch dictionary containing one or more collections."""
    for col in ("evidence_cards", "taxonomy_routes", "conflict_records", "gap_items", "contribution_items"):
        items = patch_obj.get(col)
        if isinstance(items, dict):
            upsert_item(state, col, items, replaces_id=replaces_id)
        elif isinstance(items, list):
            for it in items:
                rep = it.get("replaces_id") or (replaces_id if len(items) == 1 else None)
                upsert_item(state, col, it, replaces_id=rep)
    if isinstance(patch_obj.get("this_work_positioning"), dict):
        state["this_work_positioning"] = dict(patch_obj["this_work_positioning"])
    return state


def _collect_known_cite_keys(ingest_report: dict) -> set[str]:
    known = set()
    for b in (ingest_report or {}).get("bib_entries") or []:
        if b.get("canonical_id"):
            known.add(str(b["canonical_id"]).strip())
        if b.get("record_id"):
            known.add(str(b["record_id"]).strip())
        for ck in (b.get("cite_keys") or []):
            if str(ck).strip():
                known.add(str(ck).strip())
    for p in (ingest_report or {}).get("reference_papers") or []:
        if p.get("paper_id"):
            known.add(str(p["paper_id"]).strip())
        if p.get("cite_key"):
            known.add(str(p["cite_key"]).strip())
        if p.get("matched_bib_canonical_id"):
            known.add(str(p["matched_bib_canonical_id"]).strip())
    return known


def _collect_known_author_fact_ids(ingest_report: dict) -> set[str]:
    reg = (ingest_report or {}).get("author_fact_registry") or {}
    return {str(f.get("fact_id")).strip() for f in (reg.get("facts") or []) if f.get("fact_id")}


def validate_evidence_matrix(state: dict, ingest_report: dict) -> dict:
    """
    Deterministic consistency verification of evidence_state against ingest_report.
    Separates writing from verification: blocks fabricated cite_keys, ungrounded gaps,
    empty routes, and ungrounded contributions (when author material is present).
    """
    issues = []
    known_cites = _collect_known_cite_keys(ingest_report)
    known_af_ids = _collect_known_author_fact_ids(ingest_report)
    anomaly_codes = set((ingest_report or {}).get("anomaly_codes") or [])
    insufficient_author = ("insufficient_author_material" in anomaly_codes) or (len(known_af_ids) == 0)

    cards = state.get("evidence_cards") or []
    routes = state.get("taxonomy_routes") or []
    conflicts = state.get("conflict_records") or []
    gaps = state.get("gap_items") or []
    contribs = state.get("contribution_items") or []

    card_map = {c.get("card_id"): c for c in cards if c.get("card_id")}
    conflict_map = {c.get("conflict_id"): c for c in conflicts if c.get("conflict_id")}

    # 1. Validate EvidenceCards
    for c in cards:
        cid = c.get("card_id")
        ck = c.get("cite_key")
        if not ck or ck not in known_cites:
            issues.append({
                "severity": "actionable_high",
                "code": "fabricated_cite_key",
                "target_id": cid,
                "detail": f"EvidenceCard '{cid}' references unknown cite_key '{ck}' absent from bib_entries and reference_papers.",
            })
        if c.get("evidence_status") == "unverified_no_source":
            issues.append({
                "severity": "advisory_high",
                "code": "unverified_evidence_card",
                "target_id": cid,
                "detail": f"EvidenceCard '{cid}' ({ck}) has evidence_status='unverified_no_source'; tag claims with [UNVERIFIED_REF].",
            })

    # 2. Validate TaxonomyRoutes & orphan cards
    assigned_card_ids = set()
    for r in routes:
        rid = r.get("route_id")
        cids = [x for x in (r.get("card_ids") or []) if x in card_map]
        invalid_cids = [x for x in (r.get("card_ids") or []) if x not in card_map]
        if invalid_cids:
            issues.append({
                "severity": "actionable_high",
                "code": "dangling_route_card_ref",
                "target_id": rid,
                "detail": f"TaxonomyRoute '{rid}' references missing card_ids: {invalid_cids}.",
            })
        if not cids:
            issues.append({
                "severity": "actionable_high",
                "code": "empty_taxonomy_route",
                "target_id": rid,
                "detail": f"TaxonomyRoute '{rid}' has 0 valid EvidenceCards assigned.",
            })
        assigned_card_ids.update(cids)

    # Also treat card.route_id assignment if route didn't list it explicitly? Require explicit linkage or check orphans
    for c in cards:
        cid = c.get("card_id")
        if cid not in assigned_card_ids:
            issues.append({
                "severity": "advisory_medium",
                "code": "orphan_evidence_card",
                "target_id": cid,
                "detail": f"EvidenceCard '{cid}' ({c.get('cite_key')}) is not assigned to any TaxonomyRoute.",
            })

    # 3. Validate ConflictRecords
    for cf in conflicts:
        cf_id = cf.get("conflict_id")
        for side, ck in (("cite_key_a", cf.get("cite_key_a")), ("cite_key_b", cf.get("cite_key_b"))):
            if not ck or ck not in known_cites:
                issues.append({
                    "severity": "actionable_high",
                    "code": "fabricated_cite_key",
                    "target_id": cf_id,
                    "detail": f"ConflictRecord '{cf_id}' {side}='{ck}' is not in verified bib_entries or reference_papers.",
                })

    # 4. Validate GapItems
    for g in gaps:
        gid = g.get("gap_id")
        dtype = g.get("derivation_type")
        sup_cards = [x for x in (g.get("supporting_card_ids") or []) if x in card_map]
        sup_confs = [x for x in (g.get("supporting_conflict_ids") or []) if x in conflict_map]

        if dtype != "author_judgment" and not sup_cards and not sup_confs:
            issues.append({
                "severity": "actionable_high",
                "code": "ungrounded_gap",
                "target_id": gid,
                "detail": f"GapItem '{gid}' (derivation_type='{dtype}') has neither valid supporting_card_ids nor supporting_conflict_ids.",
            })
        elif dtype == "author_judgment":
            issues.append({
                "severity": "advisory_medium",
                "code": "author_judgment_gap",
                "target_id": gid,
                "detail": f"GapItem '{gid}' is marked 'author_judgment'; prose must retain [AUTHOR_JUDGMENT] marker.",
            })

        # Check if gap relies solely on bib_abstract_only cards when detailed limitations are claimed
        for sc_id in sup_cards:
            sc = card_map[sc_id]
            if sc.get("evidence_status") == "bib_abstract_only":
                issues.append({
                    "severity": "advisory_medium",
                    "code": "bib_abstract_only_gap_basis",
                    "target_id": gid,
                    "detail": f"GapItem '{gid}' relies on card '{sc_id}' ({sc.get('cite_key')}) whose evidence_status is 'bib_abstract_only'; verify full-text limitations manually.",
                })

    # 5. Validate ContributionItems
    for ct in contribs:
        ct_id = ct.get("contrib_id")
        af_ids = ct.get("author_fact_ids") or []
        valid_af = [x for x in af_ids if x in known_af_ids]
        missing_af = [x for x in af_ids if x not in known_af_ids]

        if missing_af:
            issues.append({
                "severity": "actionable_high",
                "code": "invalid_author_fact_ref",
                "target_id": ct_id,
                "detail": f"ContributionItem '{ct_id}' references unknown author_fact_ids: {missing_af}.",
            })

        if not valid_af:
            if insufficient_author:
                issues.append({
                    "severity": "advisory_high",
                    "code": "insufficient_author_material",
                    "target_id": ct_id,
                    "detail": f"ContributionItem '{ct_id}' lacks author fact anchors because author manuscript/experimental material is missing; mark with [NEED_AUTHOR_DATA].",
                })
            else:
                issues.append({
                    "severity": "actionable_high",
                    "code": "ungrounded_contribution",
                    "target_id": ct_id,
                    "detail": f"ContributionItem '{ct_id}' has 0 valid author_fact_ids despite available AuthorFactRegistry.",
                })

    counts = {
        "actionable_high": sum(1 for i in issues if i["severity"] == "actionable_high"),
        "advisory_high": sum(1 for i in issues if i["severity"] == "advisory_high"),
        "advisory_medium": sum(1 for i in issues if i["severity"] == "advisory_medium"),
    }
    return {
        "valid": counts["actionable_high"] == 0,
        "counts": counts,
        "issues": issues,
        "summary": {
            "evidence_cards": len(cards),
            "taxonomy_routes": len(routes),
            "conflict_records": len(conflicts),
            "gap_items": len(gaps),
            "contribution_items": len(contribs),
        },
    }


def _load_templates_spec() -> dict:
    p = os.path.join(RESOURCES_DIR, "templates_spec.json")
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _smart_truncate(text: str, max_len: int = 160) -> str:
    """Truncate cleanly at sentence or word boundaries so English words are never split."""
    s = re.sub(r"\s+", " ", (text or "").strip())
    if len(s) <= max_len:
        return s
    head = s[:max_len]
    for sep in ("。", "；", ". ", "; "):
        idx = head.rfind(sep)
        if idx >= max_len // 2:
            return head[: idx + 1].rstrip()
    min_keep = int(max_len * 0.55)
    m = None
    for m_cand in re.finditer(r"[\s,，、;；:：]", head):
        if m_cand.start() >= min_keep:
            m = m_cand
    if m is not None:
        return head[:m.start()].rstrip(" ,，、;；:") + "..."
    return head[: max(1, max_len - 3)].rstrip() + "..."


def build_comparison_table_data(state: dict, language: str = "zh", this_work_summary: dict | None = None) -> dict:
    """
    Deterministically export 2D comparison table structure shared across
    Markdown, LaTeX, and docx_renderer.write_intro_rw_docx().
    """
    spec = _load_templates_spec().get("comparison_table_schema") or {}
    is_zh = str(language or state.get("language") or "zh").strip().lower().startswith("zh")

    cols = spec.get("columns") or []
    if cols:
        headers = [c["header_zh"] if is_zh else c["header_en"] for c in cols]
    else:
        headers = (
            ["研究路线", "代表工作", "核心机制", "适用条件", "主要局限", "与本文关系"]
            if is_zh
            else ["Research Track", "Key Works", "Core Mechanism", "Assumptions & Scope", "Key Limitations", "Contrast with This Work"]
        )

    caption = (
        spec.get("caption_zh", "表 1 相关工作技术路线对比与本文定位")
        if is_zh
        else spec.get("caption_en", "Table 1. Taxonomic Comparison of Related Work Tracks and Positioning of This Work")
    )

    card_map = {c.get("card_id"): c for c in (state.get("evidence_cards") or []) if c.get("card_id")}
    rows = []

    for r in (state.get("taxonomy_routes") or []):
        r_cards = [card_map[cid] for cid in (r.get("card_ids") or []) if cid in card_map]
        raw_keys = list(dict.fromkeys(c.get("cite_key", "") for c in r_cards if c.get("cite_key")))
        cite_keys = ", ".join(
            ck if (ck.startswith("[@") or ck.startswith("\\cite")) else f"[@{ck}]"
            for ck in raw_keys
        )
        scopes = "; ".join(dict.fromkeys(c.get("applicable_conditions", "") for c in r_cards if c.get("applicable_conditions")))
        mech = r.get("description") or "; ".join(dict.fromkeys(c.get("method_summary", "") for c in r_cards if c.get("method_summary")))
        lims = r.get("shared_limitations") or "; ".join(dict.fromkeys(c.get("limitations", "") for c in r_cards if c.get("limitations")))
        contrast = r.get("contrast_with_this_work") or ""
        rows.append([
            r.get("name") or r.get("route_id", ""),
            cite_keys or ("[NEED_CITATION]" if not r_cards else ""),
            mech or "-",
            scopes or "-",
            lims or "-",
            contrast or "-",
        ])

    # Final highlighted row for This Work
    tw = dict(state.get("this_work_positioning") or {})
    if this_work_summary:
        tw.update(this_work_summary)
    tw_meta = spec.get("this_work_row") or {}
    track_lbl = tw.get("track") or (tw_meta.get("track_zh", "本文工作 (This Work)") if is_zh else tw_meta.get("track_en", "This Work"))
    key_lbl = tw.get("key_works") or (tw_meta.get("key_works_zh", "本研究") if is_zh else tw_meta.get("key_works_en", "Proposed Study"))
    contribs = state.get("contribution_items") or []
    gaps = state.get("gap_items") or []
    mech_tw = tw.get("core_mechanism") or ("; ".join(_smart_truncate(c.get("claim_text", ""), 160) for c in contribs[:2]) or "[NEED_AUTHOR_DATA]")
    scope_tw = tw.get("applicable_scope") or ("; ".join(dict.fromkeys(c.get("scope_caveat", "") for c in contribs if c.get("scope_caveat"))) or ("见本文实验设定" if is_zh else "See experimental setup"))
    lim_tw = tw.get("key_limitations") or ("仍受限于已标注假设边界" if is_zh else "Bounded by stated experimental assumptions")
    addr_tw = tw.get("contrast_with_this_work") or ("; ".join(_smart_truncate(g.get("how_this_work_addresses", ""), 160) for g in gaps[:2]) or ("直接填补上述研究空白" if is_zh else "Directly addresses identified gaps"))

    rows.append([track_lbl, key_lbl, mech_tw, scope_tw, lim_tw, addr_tw])

    return {
        "caption": caption,
        "headers": headers,
        "rows": rows,
        "highlight_last_row": True,
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Evidence Matrix State Machine & Validator")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("--state", required=True)
    p_init.add_argument("--case-id", required=True)
    p_init.add_argument("--language", default="zh")
    p_init.add_argument("--style", default="gbt7714_numeric")

    p_patch = sub.add_parser("patch")
    p_patch.add_argument("--state", required=True)
    p_patch.add_argument("--patch-json", required=True)
    p_patch.add_argument("--replaces-id", default=None)

    p_val = sub.add_parser("validate")
    p_val.add_argument("--state", required=True)
    p_val.add_argument("--ingest", required=True)

    args = parser.parse_args()
    if args.cmd == "init":
        st = create_empty_state(args.case_id, language=args.language, target_style=args.style)
        save_state(st, args.state)
        print(json.dumps({"status": "initialized", "state_path": args.state}, ensure_ascii=False))
    elif args.cmd == "patch":
        st = load_state(args.state)
        with open(args.patch_json, "r", encoding="utf-8") as f:
            patch_obj = json.load(f)
        apply_patch_batch(st, patch_obj, replaces_id=args.replaces_id)
        save_state(st, args.state)
        print(json.dumps({"status": "patched", "patch_count": len(st.get("patch_history", []))}, ensure_ascii=False))
    elif args.cmd == "validate":
        st = load_state(args.state)
        with open(args.ingest, "r", encoding="utf-8") as f:
            ing = json.load(f)
        res = validate_evidence_matrix(st, ing)
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
