#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
intro_rw_cli.py - Fast 4-Command CLI Driver for Introduction & Related Work Writing.
Subcommands: bootstrap | inspect | patch | finish
Top-level imports are strictly restricted to Python standard library + local stdlib modules.
"""

import argparse
import datetime
import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import evidence_matrix
import manuscript_assembler
import prose_auditor
import render_deliverables
import source_ingestor
import style_formatter


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(path: str, default=None):
    if path and os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {} if default is None else default


def _write_json(path: str, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _truncate_json_str(obj, max_chars: int) -> str:
    raw = json.dumps(obj, ensure_ascii=False, indent=2)
    if len(raw) <= max_chars:
        return raw
    return raw[:max_chars] + "\n... [TRUNCATED to max-chars]"


def _create_empty_draft_state(case_id: str, language: str, target_style: str, title: str = "") -> dict:
    return {
        "schema_version": "intro_rw_draft_state/v1",
        "case_id": case_id,
        "title": title,
        "language": language,
        "target_style": target_style,
        "introduction": {
            "background_problem": {"text": "", "anchors": []},
            "related_work_transition": {"text": "", "anchors": []},
            "research_gap": {"text": "", "anchors": []},
            "core_motivation_and_contributions": {"text": "", "anchors": []},
        },
        "related_work": {
            "overview": {"text": "", "anchors": []},
            "routes": [],
            "closing_synthesis": {"text": "", "anchors": []},
        },
        "manual_notes": [],
    }


def _build_bootstrap_result_json(ingest_report: dict, output_dir: str):
    case_data = ingest_report.get("case_data") or {}
    payload = {
        "case_id": ingest_report.get("case_id", "unknown"),
        "status": "partial",
        "language": ingest_report.get("target_language", "zh"),
        "target_style": ingest_report.get("target_style", "gbt7714_numeric"),
        "source_snapshots": ingest_report.get("source_snapshots", []),
        "evidence_trace_map": {
            "M1_source_registry": ingest_report.get("source_snapshots", []),
            "M2_literature_evidence_cards": [],
            "M3_taxonomy_routes_and_conflicts": {"taxonomy_routes": [], "conflict_records": []},
            "M4_gap_derivation_chains": [],
            "M5_contribution_to_author_fact_links": [],
        },
        "audit_summary": {
            "language": ingest_report.get("target_language", "zh"),
            "target_style": ingest_report.get("target_style", "gbt7714_numeric"),
            "actionable_high_count": 0,
            "advisory_high_count": sum(1 for a in (ingest_report.get("anomalies") or []) if a.get("severity") == "advisory_high"),
        },
        "uncertainty": ingest_report.get("anomalies", []),
        "manual_review_items": [a for a in (ingest_report.get("anomalies") or []) if str(a.get("severity", "")).startswith("advisory")],
        "deliverables_manifest": {"files": ["result.json"], "preview_tier_used": "pending", "preview_files": []},
        "manuscript": "",
    }
    contract = case_data.get("output_contract")
    if isinstance(contract, dict) and contract:
        adapted = render_deliverables.adapt_output_contract(contract, payload)
        final_res = {**payload, **adapted}
    else:
        final_res = payload
    _write_json(os.path.join(output_dir, "result.json"), final_res)


def cmd_bootstrap(args) -> tuple[dict, int]:
    os.makedirs(args.work_dir, exist_ok=True)
    os.makedirs(args.output_dir, exist_ok=True)

    rep = source_ingestor.ingest_case(
        input_dir=args.input_dir,
        case_json_path=args.case_json,
    )

    if args.lang and args.lang != "auto":
        rep["target_language"] = args.lang
        if not args.style or args.style == "auto":
            # Re-resolve fallback style under explicit language override if venue was unknown
            if rep.get("style_resolution", {}).get("is_fallback"):
                rep["style_resolution"] = style_formatter.resolve_style_with_fallback("unknown", language=args.lang)
                rep["target_style"] = rep["style_resolution"]["resolved_style"]

    if args.style and args.style != "auto":
        rep["style_resolution"] = style_formatter.resolve_style_with_fallback(args.style, language=rep["target_language"])
        rep["target_style"] = rep["style_resolution"]["resolved_style"]
        rep["anomalies"] = [a for a in rep.get("anomalies", []) if a.get("code") != "unknown_target_venue"]
        if rep["style_resolution"].get("is_fallback") and rep["style_resolution"].get("style_fallback_notice"):
            rep["anomalies"].append({
                "code": "unknown_target_venue",
                "severity": "advisory_medium",
                "detail": rep["style_resolution"]["style_fallback_notice"]["message"],
                "fallback_style": rep["target_style"],
            })
        rep["anomaly_codes"] = sorted({a["code"] for a in rep["anomalies"]})

    _write_json(os.path.join(args.work_dir, "ingest_report.json"), rep)

    ev_state = evidence_matrix.create_empty_state(
        rep["case_id"], language=rep["target_language"], target_style=rep["target_style"]
    )
    _write_json(os.path.join(args.work_dir, "evidence_state.json"), ev_state)

    case_title = str((rep.get("case_data") or {}).get("title") or "")
    draft_state = _create_empty_draft_state(rep["case_id"], rep["target_language"], rep["target_style"], title=case_title)
    _write_json(os.path.join(args.work_dir, "draft_state.json"), draft_state)
    _write_json(os.path.join(args.work_dir, "revision_log.json"), [])

    # Early partial result.json preservation
    _build_bootstrap_result_json(rep, args.output_dir)

    summary = {
        "command": "bootstrap",
        "case_id": rep["case_id"],
        "target_language": rep["target_language"],
        "output_format": rep["output_format"],
        "target_style": rep["target_style"],
        "files_classified": [
            {"rel_path": s["rel_path"], "role": s["role"], "confidence": s["role_confidence"]}
            for s in rep.get("source_snapshots", [])
        ],
        "bib_count": len(rep.get("bib_entries") or []),
        "ref_paper_count": len(rep.get("reference_papers") or []),
        "author_fact_count": (rep.get("author_fact_registry") or {}).get("fact_count", 0),
        "placeholder_count": (rep.get("author_fact_registry") or {}).get("placeholder_count", 0),
        "anomaly_codes": rep.get("anomaly_codes", []),
        "anomalies_preview": [
            {"code": a.get("code"), "severity": a.get("severity"), "detail": str(a.get("detail", ""))[:160]}
            for a in (rep.get("anomalies") or [])[:8]
        ],
        "recommended_next": "Run `inspect --target author_facts` and `inspect --target bib` / `paper`, then `patch` evidence + draft and `finish`.",
    }
    return summary, 0


def cmd_inspect(args) -> tuple[dict | str, int]:
    wd = args.work_dir
    rep = _read_json(os.path.join(wd, "ingest_report.json"))
    ev = _read_json(os.path.join(wd, "evidence_state.json"))
    dr = _read_json(os.path.join(wd, "draft_state.json"))
    au = _read_json(os.path.join(wd, "audit_report.json"))
    max_c = max(500, int(args.max_chars or 6000))

    target = args.target
    if target == "overview":
        data = {
            "case_id": rep.get("case_id"),
            "target_language": rep.get("target_language"),
            "target_style": rep.get("target_style"),
            "output_format": rep.get("output_format"),
            "reference_papers": [
                {
                    "paper_id": p.get("paper_id"),
                    "cite_key": p.get("cite_key"),
                    "title": p.get("title"),
                    "year": p.get("year"),
                    "status": p.get("status"),
                    "section_counts": {k: len(v) for k, v in (p.get("sections") or {}).items()},
                }
                for p in (rep.get("reference_papers") or [])
            ],
            "bib_count": len(rep.get("bib_entries") or []),
            "author_fact_count": (rep.get("author_fact_registry") or {}).get("fact_count", 0),
            "placeholder_count": (rep.get("author_fact_registry") or {}).get("placeholder_count", 0),
            "anomaly_codes": rep.get("anomaly_codes", []),
        }
    elif target == "paper":
        papers = rep.get("reference_papers") or []
        if args.id:
            q = args.id.strip().lower()
            papers = [
                p for p in papers
                if q in (str(p.get("paper_id", "")).lower(), str(p.get("cite_key", "")).lower(), str(p.get("file_name", "")).lower())
            ]
        sec_filter = args.section.strip().lower() if args.section else None
        out_papers = []
        for p in papers:
            secs = p.get("sections") or {}
            if sec_filter:
                matched_secs = {k: v for k, v in secs.items() if sec_filter in k.lower()}
            else:
                matched_secs = secs
            out_papers.append({
                "paper_id": p.get("paper_id"),
                "cite_key": p.get("cite_key"),
                "title": p.get("title"),
                "authors": p.get("authors"),
                "year": p.get("year"),
                "doi": p.get("doi"),
                "status": p.get("status"),
                "sections": matched_secs,
            })
        data = {"papers": out_papers}
    elif target == "author_facts":
        reg = rep.get("author_fact_registry") or {}
        data = {
            "author_documents": [
                {"rel_path": d.get("rel_path"), "format": d.get("format"), "excerpt": (d.get("text") or "")[:2000]}
                for d in (rep.get("author_documents") or [])
            ],
            "facts": reg.get("facts", []),
            "author_missing_placeholders": reg.get("author_missing_placeholders", []),
        }
    elif target == "bib":
        entries = rep.get("bib_entries") or []
        if args.id:
            q = args.id.strip().lower()
            entries = [
                b for b in entries
                if q == str(b.get("canonical_id", "")).lower() or any(q == str(ck).lower() for ck in (b.get("cite_keys") or []))
            ]
        data = {"bib_entries": entries, "bib_paper_matching": rep.get("bib_paper_matching", {})}
    elif target == "anomalies":
        data = {
            "anomaly_codes": rep.get("anomaly_codes", []),
            "anomalies": rep.get("anomalies", []),
            "unreadable_files": rep.get("unreadable_files", []),
        }
    elif target == "state":
        data = {"evidence_state": ev, "draft_state": dr}
    elif target == "audit":
        data = au or {"status": "not_run_yet"}
    else:
        data = {}

    return _truncate_json_str(data, max_c), 0


def _apply_draft_patch(draft_state: dict, payload: dict, replaces_id: str | None) -> list[str]:
    updated_parts = []
    ds_src = payload.get("draft_sections") if isinstance(payload.get("draft_sections"), dict) else payload

    if isinstance(ds_src.get("title"), str) and ds_src["title"].strip():
        draft_state["title"] = ds_src["title"].strip()
        updated_parts.append("title")
    if isinstance(payload.get("language"), str) and payload["language"].strip():
        draft_state["language"] = payload["language"].strip()
    if isinstance(payload.get("target_style"), str) and payload["target_style"].strip():
        draft_state["target_style"] = payload["target_style"].strip()

    # Update introduction CARS moves
    intro_in = ds_src.get("introduction") if isinstance(ds_src.get("introduction"), dict) else {}
    for mv in prose_auditor._CARS_MOVES:
        val = intro_in.get(mv) if mv in intro_in else ds_src.get(mv)
        if val is not None and (not replaces_id or replaces_id == mv):
            if isinstance(val, str):
                draft_state.setdefault("introduction", {})[mv] = {"text": val, "anchors": []}
            elif isinstance(val, dict):
                draft_state.setdefault("introduction", {})[mv] = val
            updated_parts.append(f"introduction.{mv}")

    # Update related_work
    rw_in = ds_src.get("related_work") if isinstance(ds_src.get("related_work"), dict) else {}
    if "overview" in rw_in and (not replaces_id or replaces_id == "overview"):
        ov = rw_in["overview"]
        draft_state.setdefault("related_work", {})["overview"] = {"text": ov, "anchors": []} if isinstance(ov, str) else ov
        updated_parts.append("related_work.overview")

    closing_val = rw_in.get("closing_synthesis") if "closing_synthesis" in rw_in else ds_src.get("closing_synthesis")
    if closing_val is not None and (not replaces_id or replaces_id == "closing_synthesis"):
        draft_state.setdefault("related_work", {})["closing_synthesis"] = (
            {"text": closing_val, "anchors": []} if isinstance(closing_val, str) else closing_val
        )
        updated_parts.append("related_work.closing_synthesis")

    routes_in = rw_in.get("routes")
    if isinstance(routes_in, list):
        cur_routes = draft_state.setdefault("related_work", {}).setdefault("routes", [])
        for r_item in routes_in:
            if not isinstance(r_item, dict):
                continue
            rid = str(r_item.get("route_id") or "").strip()
            target_rid = replaces_id or rid
            replaced = False
            new_list = []
            for ex in cur_routes:
                if target_rid and ex.get("route_id") == target_rid:
                    if not replaced:
                        new_list.append(r_item)
                        replaced = True
                elif rid and ex.get("route_id") == rid:
                    continue
                else:
                    new_list.append(ex)
            if not replaced:
                new_list.append(r_item)
            cur_routes = new_list
            updated_parts.append(f"related_work.route:{rid or target_rid}")
        draft_state["related_work"]["routes"] = cur_routes

    if isinstance(payload.get("manual_notes"), list):
        draft_state.setdefault("manual_notes", []).extend(payload["manual_notes"])
        updated_parts.append("manual_notes")

    return updated_parts


def cmd_patch(args) -> tuple[dict, int]:
    wd = args.work_dir
    rep = _read_json(os.path.join(wd, "ingest_report.json"))
    ev = _read_json(os.path.join(wd, "evidence_state.json"))
    dr = _read_json(os.path.join(wd, "draft_state.json"))
    rev_log = _read_json(os.path.join(wd, "revision_log.json"), default=[])

    with open(args.payload_file, "r", encoding="utf-8") as f:
        payload = json.load(f)

    # Normalize convenient key aliases in payload for evidence_state
    ev_patch = {}
    alias_map = {
        "evidence_cards": "evidence_cards",
        "cards": "evidence_cards",
        "taxonomy_routes": "taxonomy_routes",
        "routes": "taxonomy_routes",
        "conflict_records": "conflict_records",
        "conflicts": "conflict_records",
        "gap_items": "gap_items",
        "gaps": "gap_items",
        "contribution_items": "contribution_items",
        "contributions": "contribution_items",
        "this_work_positioning": "this_work_positioning",
    }
    schema_hints = []
    for src_k, dst_k in alias_map.items():
        if src_k in payload:
            ev_patch[dst_k] = payload[src_k]
            if src_k in ("cards", "routes"):
                schema_hints.append(f"Normalized alias '{src_k}' -> '{dst_k}' (prefer '{dst_k}').")

    # Normalize draft_sections aliases ('draft' / 'sections')
    norm_payload = dict(payload)
    if "draft_sections" not in norm_payload:
        for alt_dk in ("draft", "sections"):
            if isinstance(norm_payload.get(alt_dk), dict):
                norm_payload["draft_sections"] = norm_payload[alt_dk]
                schema_hints.append(f"Normalized alias '{alt_dk}' -> 'draft_sections'.")
                break

    known_top_keys = set(alias_map.keys()) | {
        "draft_sections", "draft", "sections", "title", "language", "target_style",
        "introduction", "related_work", "closing_synthesis", "manual_notes",
        "background_problem", "related_work_transition", "research_gap", "core_motivation_and_contributions",
    }
    unknown_keys = sorted(k for k in payload.keys() if k not in known_top_keys)
    if unknown_keys:
        schema_hints.append(
            f"Unrecognized payload keys ignored: {unknown_keys}. Allowed keys: "
            "evidence_cards, taxonomy_routes, conflicts, gaps, contributions, draft_sections, manual_notes."
        )

    cols_updated = []
    if ev_patch:
        evidence_matrix.apply_patch_batch(ev, ev_patch, replaces_id=args.replaces_id)
        cols_updated.extend(sorted(ev_patch.keys()))
    cols_updated.extend(_apply_draft_patch(dr, norm_payload, replaces_id=args.replaces_id))

    _write_json(os.path.join(wd, "evidence_state.json"), ev)
    _write_json(os.path.join(wd, "draft_state.json"), dr)

    rev_entry = {
        "step": len(rev_log) + 1,
        "timestamp": _now_iso(),
        "replaces_id": args.replaces_id,
        "note": args.note or "",
        "collections_updated": cols_updated,
    }
    rev_log.append(rev_entry)
    _write_json(os.path.join(wd, "revision_log.json"), rev_log)

    mat_val = evidence_matrix.validate_evidence_matrix(ev, rep)
    return {
        "command": "patch",
        "case_id": rep.get("case_id"),
        "step": rev_entry["step"],
        "collections_updated": cols_updated,
        "schema_hints": schema_hints,
        "matrix_valid": mat_val["valid"],
        "matrix_actionable_high": mat_val["counts"]["actionable_high"],
        "matrix_issues_preview": mat_val["issues"][:6],
    }, 0


def cmd_finish(args) -> tuple[dict, int]:
    wd = args.work_dir
    out_dir = args.output_dir
    os.makedirs(out_dir, exist_ok=True)

    rep = _read_json(os.path.join(wd, "ingest_report.json"))
    ev = _read_json(os.path.join(wd, "evidence_state.json"))
    dr = _read_json(os.path.join(wd, "draft_state.json"))
    rev_log = _read_json(os.path.join(wd, "revision_log.json"), default=[])

    # Pre-audit using active cited pool + evidence_cards (avoid false uncited failures on unused whole-paper bib extras)
    prose_pre = prose_auditor._collect_prose_segments(dr)
    cited_keys_low = {k.lower() for k in prose_auditor._extract_citations_from_text(prose_pre["all_prose"])["keys"]}
    card_keys_low = {str(c.get("cite_key") or "").lower() for c in (ev.get("evidence_cards") or []) if c.get("cite_key")}
    active_keys = cited_keys_low | card_keys_low
    rec_lookup = manuscript_assembler._build_record_lookup(rep)
    active_ref_list = []
    seen_ids = set()
    for b in (rep.get("bib_entries") or []):
        keys_b = [str(b.get("canonical_id") or "").lower()] + [str(ck).lower() for ck in (b.get("cite_keys") or [])]
        if any(k in active_keys for k in keys_b):
            active_ref_list.append(b)
            seen_ids.add(id(b))
    for k in sorted(active_keys):
        rec = rec_lookup.get(k)
        if rec and id(rec) not in seen_ids:
            active_ref_list.append(rec)
            seen_ids.add(id(rec))

    audit_rep = prose_auditor.run_full_audit(rep, ev, dr, references_list=active_ref_list if active_keys else None)
    assembled = manuscript_assembler.assemble_all(rep, ev, dr, audit_rep, out_dir, revision_log=rev_log)

    # Re-verify compiled closure with exact compiled records
    if assembled.get("compiled_citation_records"):
        audit_rep = prose_auditor.run_full_audit(rep, ev, dr, references_list=assembled["compiled_citation_records"])

    _write_json(os.path.join(wd, "audit_report.json"), audit_rep)
    _write_json(os.path.join(out_dir, "audit_report.json"), audit_rep)

    act_cnt = audit_rep["actionable_high_count"]
    adv_cnt = audit_rep["advisory_high_count"]
    if act_cnt == 0 and adv_cnt == 0:
        final_status = "completed"
        exit_code = 0
    elif act_cnt == 0 and adv_cnt > 0:
        final_status = "completed_with_advisories"
        exit_code = 0
    else:
        final_status = "partial" if args.allow_partial_on_high else "needs_patch"
        exit_code = 0 if args.allow_partial_on_high else 2

    ws_for_render = {
        "case_id": rep.get("case_id", "unknown"),
        "case_data": rep.get("case_data") or {},
        "language": assembled["language"],
        "target_style": assembled["target_style"],
        "source_snapshots": rep.get("source_snapshots", []),
        "audit_summary": {
            "language": assembled["language"],
            "target_style": assembled["target_style"],
            "recommended_status": audit_rep["recommended_status"],
            "actionable_high_count": act_cnt,
            "advisory_high_count": adv_cnt,
            "advisory_medium_count": audit_rep["advisory_medium_count"],
            "dimension_summary": audit_rep["dimension_summary"],
        },
        "uncertainty": audit_rep.get("advisory_high_issues", []) + audit_rep.get("advisory_medium_issues", []),
        "manual_review_items": audit_rep.get("advisory_high_issues", []) + audit_rep.get("advisory_medium_issues", []),
    }
    rendered = render_deliverables.render_intro_rw_deliverables(
        ws_for_render,
        out_dir,
        status_override=final_status,
        skip_preview=bool(args.skip_render),
        assembled=assembled,
    )
    # Include audit_report.json in deliverables_manifest of result.json
    res_path = rendered["result_path"]
    res_obj = _read_json(res_path)
    dm = res_obj.get("deliverables_manifest")
    if isinstance(dm, dict) and isinstance(dm.get("files"), list):
        if "audit_report.json" not in dm["files"]:
            dm["files"].append("audit_report.json")
        _write_json(res_path, res_obj)

    summary = {
        "command": "finish",
        "case_id": rep.get("case_id"),
        "status": final_status,
        "actionable_high_count": act_cnt,
        "advisory_high_count": adv_cnt,
        "advisory_medium_count": audit_rep["advisory_medium_count"],
        "actionable_high_issues": [
            {"code": i["code"], "target_id": i.get("target_id"), "detail": i.get("detail")}
            for i in audit_rep.get("actionable_high_issues", [])
        ],
        "preview_tier_used": rendered["deliverables_manifest"]["preview_tier_used"],
        "deliverables": rendered["deliverables_manifest"]["files"],
    }
    return summary, exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Introduction & Related Work Writing 4-Command CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_boot = sub.add_parser("bootstrap", help="Ingest sources, initialize workspace, and stage partial result.json")
    p_boot.add_argument("--input-dir", required=True, help="Input directory containing case.json, task.md, and materials")
    p_boot.add_argument("--work-dir", required=True, help="Workspace directory for intermediate state")
    p_boot.add_argument("--output-dir", required=True, help="Output directory for deliverables and result.json")
    p_boot.add_argument("--case-json", default=None, help="Optional explicit path to case.json")
    p_boot.add_argument("--style", default="auto", help="Target citation/venue style or auto")
    p_boot.add_argument("--lang", default="auto", choices=["zh", "en", "bilingual", "auto"], help="Target language override")

    p_insp = sub.add_parser("inspect", help="Read-only targeted slice inspection of workspace data")
    p_insp.add_argument("--work-dir", required=True, help="Workspace directory")
    p_insp.add_argument(
        "--target",
        required=True,
        choices=["overview", "paper", "author_facts", "bib", "anomalies", "state", "audit"],
        help="Inspection target slice",
    )
    p_insp.add_argument("--id", default=None, help="Optional paper_id or cite_key filter")
    p_insp.add_argument("--section", default=None, help="Optional paper section filter (e.g., abstract, limitations)")
    p_insp.add_argument("--max-chars", type=int, default=6000, help="Maximum JSON characters to print")

    p_patch = sub.add_parser("patch", help="Incrementally patch evidence_state and draft_state")
    p_patch.add_argument("--work-dir", required=True, help="Workspace directory")
    p_patch.add_argument("--payload-file", required=True, help="UTF-8 JSON patch payload file")
    p_patch.add_argument("--replaces-id", default=None, help="Optional ID to hot-replace in evidence or draft")
    p_patch.add_argument("--note", default="", help="Optional revision note logged to revision_log.json")

    p_fin = sub.add_parser("finish", help="Run 6-dim audit, assemble multi-genre deliverables, render previews, finalize result.json")
    p_fin.add_argument("--work-dir", required=True, help="Workspace directory")
    p_fin.add_argument("--output-dir", required=True, help="Output directory")
    p_fin.add_argument("--skip-render", action="store_true", help="Skip visual PNG preview rendering")
    p_fin.add_argument("--allow-partial-on-high", action="store_true", help="Exit 0 with status='partial' even if actionable_high > 0")

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "bootstrap":
        out, code = cmd_bootstrap(args)
    elif args.command == "inspect":
        out, code = cmd_inspect(args)
    elif args.command == "patch":
        out, code = cmd_patch(args)
    elif args.command == "finish":
        out, code = cmd_finish(args)
    else:
        parser.print_help()
        sys.exit(1)

    if isinstance(out, str):
        print(out)
    else:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    sys.exit(code)


if __name__ == "__main__":
    main()
