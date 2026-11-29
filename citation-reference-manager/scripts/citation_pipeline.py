#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
citation_pipeline.py - 4-Command Fast Execution Driver (bootstrap -> inspect -> patch -> finish)
Aligned with DeepSeek Harness execution budget (64 requests / 900s / 16,384 tokens).
Top-level imports are strictly restricted to Python standard library.
"""

import argparse
import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import case_ingestor
import citation_auditor
import dedup_engine
import manuscript_sync
import render_deliverables
import style_formatter
import validate_output


def _workspace_path(work_dir: str) -> str:
    return os.path.join(work_dir, "workspace.json")


def _load_workspace(work_dir: str) -> dict:
    wp = _workspace_path(work_dir)
    if not os.path.isfile(wp):
        raise FileNotFoundError(f"Workspace not initialized: {wp}. Run 'bootstrap' first.")
    with open(wp, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_workspace(work_dir: str, ws: dict):
    os.makedirs(work_dir, exist_ok=True)
    with open(_workspace_path(work_dir), "w", encoding="utf-8", newline="\n") as f:
        json.dump(ws, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _build_source_texts_map(ws: dict) -> dict[str, str]:
    """Combine evidence_sources text blobs against canonical records when available."""
    ev_texts = ws.get("evidence_texts") or {}
    if not ev_texts:
        return {}
    joined_all = "\n\n".join(ev_texts.values())
    out = {}
    for rec in (ws.get("canonical_records") or []):
        cid = rec.get("canonical_id")
        if not cid:
            continue
        title = (rec.get("title") or "").lower()
        doi = (rec.get("doi") or "").lower()
        matched = []
        for _fn, txt in ev_texts.items():
            tl = txt.lower()
            if (doi and doi in tl) or (title and len(title) > 12 and title[:32] in tl):
                matched.append(txt)
        out[cid] = "\n\n".join(matched) if matched else (joined_all if len(ev_texts) == 1 else "")
    return out


def _apply_dedup_and_meta_ops(ws: dict, ops: list[dict]) -> list[dict]:
    """Execute manual_merge, split_merge, update_metadata_verified on canonical_records, returning manuscript ops."""
    ms_ops = []
    canon = ws.get("canonical_records") or []
    dedup_res = ws.get("dedup_result") or {}
    redirect = dict(dedup_res.get("key_redirect_map") or {})
    by_cid = {r["canonical_id"]: r for r in canon if r.get("canonical_id")}

    for op in ops:
        otype = op.get("op")
        if otype == "manual_merge":
            cids = [redirect.get(c, c) for c in (op.get("canonical_ids") or op.get("source_ids") or [])]
            cids = [c for c in dict.fromkeys(cids) if c in by_cid]
            if len(cids) >= 2:
                winner = by_cid[cids[0]]
                for loser_cid in cids[1:]:
                    loser = by_cid.pop(loser_cid)
                    for ck in (loser.get("cite_keys") or []):
                        if ck not in winner["cite_keys"]:
                            winner["cite_keys"].append(ck)
                        redirect[ck] = winner["canonical_id"]
                    for mid in (loser.get("merged_source_ids") or [loser.get("record_id")]):
                        if mid and mid not in winner.setdefault("merged_source_ids", [winner.get("record_id")]):
                            winner["merged_source_ids"].append(mid)
                    redirect[loser_cid] = winner["canonical_id"]
                canon = [r for r in canon if r.get("canonical_id") in by_cid]
                dedup_res.setdefault("merge_groups", []).append({
                    "canonical_id": winner["canonical_id"],
                    "winner_record_id": winner.get("record_id"),
                    "merged_record_ids": winner.get("merged_source_ids", []),
                    "merged_cite_keys": winner.get("cite_keys", []),
                    "reasons": [{"reason": "manual_merge", "detail": op.get("reason", "Merged via patch")}],
                })
        elif otype == "split_merge":
            target_key = op.get("cite_key") or op.get("record_id")
            if target_key:
                for pr in (ws.get("parsed_records") or []):
                    if pr.get("record_id") == target_key or target_key in (pr.get("cite_keys") or []):
                        new_cid = f"ref_{len(canon) + 1:03d}"
                        new_rec = dict(pr)
                        new_rec["canonical_id"] = new_cid
                        canon.append(new_rec)
                        by_cid[new_cid] = new_rec
                        for ck in (new_rec.get("cite_keys") or []):
                            redirect[ck] = new_cid
                        if new_rec.get("record_id"):
                            redirect[new_rec["record_id"]] = new_cid
                        break
        elif otype == "update_metadata_verified":
            cid = redirect.get(op.get("canonical_id", ""), op.get("canonical_id", ""))
            if cid in by_cid:
                rec = by_cid[cid]
                updates = op.get("fields") or {}
                for fk, fv in updates.items():
                    if fv not in (None, ""):
                        rec[fk] = fv
                        rec.setdefault("field_provenance", {})[fk] = "patch:verified"
                # Recompute missing_fields
                req = {"journal": ("title", "authors", "year", "venue", "volume", "pages")}.get(rec.get("entry_type", "other"), ("title", "year"))
                rec["missing_fields"] = [f for f in req if not rec.get(f)]
        else:
            ms_ops.append(op)

    dedup_res["key_redirect_map"] = redirect
    dedup_res["canonical_records"] = canon
    ws["canonical_records"] = canon
    ws["dedup_result"] = dedup_res
    return ms_ops


def _resync_and_audit(ws: dict):
    canon = ws.get("canonical_records") or []
    dedup_res = ws.get("dedup_result") or {}
    redirect = dedup_res.get("key_redirect_map") or {}
    ms_ops = _apply_dedup_and_meta_ops(ws, list(ws.get("citation_ops") or []))
    # Always ensure trailing remap_and_renumber
    if not any(o.get("op") == "remap_and_renumber" for o in ms_ops):
        ms_ops.append({"op": "remap_and_renumber"})

    sync_res = manuscript_sync.apply_citation_operations(
        ws.get("manuscript") or {},
        ws.get("canonical_records") or [],
        operations=ms_ops,
        target_style=ws.get("target_style", "gbt7714_numeric"),
        key_redirect_map=redirect,
    )
    ws["sync_result"] = sync_res
    src_texts = _build_source_texts_map(ws)
    audit_res = citation_auditor.audit_citation_workspace(
        sync_res,
        ws.get("canonical_records") or [],
        dedup_res,
        ws.get("target_style", "gbt7714_numeric"),
        claim_verifications=ws.get("claim_verifications") or None,
        source_texts=src_texts,
    )
    ws["audit_result"] = audit_res


def cmd_bootstrap(args) -> dict:
    ing = case_ingestor.ingest_case(
        input_dir=args.input_dir,
        case_json_path=args.case_json,
        manuscript_paths=args.manuscript,
        bib_paths=args.bib,
        source_paths=args.sources,
        target_style=args.target_style,
        task_text_override=args.task_text or "",
    )
    dedup_res = dedup_engine.deduplicate_references(ing["parsed_records"])
    ws = {
        "case_id": ing["case_id"],
        "case_data": ing["case_data"],
        "task_text": ing["task_text"],
        "target_style": ing["target_style"],
        "required_actions": ing["required_actions"],
        "source_snapshots": ing["source_snapshots"],
        "manuscript": ing["manuscript"],
        "parsed_records": ing["parsed_records"],
        "canonical_records": dedup_res["canonical_records"],
        "dedup_result": dedup_res,
        "evidence_texts": ing["evidence_texts"],
        "claim_batches": ing["claim_batches"],
        "ingestion_warnings": ing["ingestion_warnings"],
        "blocked": ing["blocked"],
        "blocked_reasons": ing["blocked_reasons"],
        "citation_ops": [],
        "claim_verifications": [],
        "manual_notes": [],
    }
    _resync_and_audit(ws)
    _save_workspace(args.work_dir, ws)

    # Immediately stage an honest partial/blocked fallback result.json & initial deliverables
    early_status = "blocked" if ws["blocked"] else "partial"
    render_deliverables.render_all_deliverables(
        ws, args.output_dir, status_override=early_status, skip_preview=True
    )

    sync_res = ws["sync_result"]
    audit_res = ws["audit_result"]
    return {
        "command": "bootstrap",
        "case_id": ws["case_id"],
        "staged_status": early_status,
        "target_style": ws["target_style"],
        "required_actions": ws["required_actions"],
        "input_records": len(ws["parsed_records"]),
        "canonical_records": len(ws["canonical_records"]),
        "merge_groups": len(dedup_res.get("merge_groups") or []),
        "conflict_count": len(dedup_res.get("conflict_ledger") or []),
        "dangling_citations": len(sync_res.get("dangling_citations") or []),
        "uncited_in_manuscript_bib": len(sync_res.get("uncited_in_manuscript_bib_ids") or []),
        "claim_batch_count": len(ws["claim_batches"]),
        "actionable_high_count": audit_res["actionable_high_count"],
        "advisory_high_count": audit_res["advisory_high_count"],
        "blocked": ws["blocked"],
        "blocked_reasons": ws["blocked_reasons"],
    }


def cmd_inspect(args) -> dict:
    ws = _load_workspace(args.work_dir)
    view = args.view
    payload = {"command": "inspect", "view": view, "case_id": ws["case_id"]}

    if view == "summary":
        audit_res = ws.get("audit_result") or {}
        sync_res = ws.get("sync_result") or {}
        dedup_res = ws.get("dedup_result") or {}
        payload.update({
            "target_style": ws.get("target_style"),
            "canonical_record_count": len(ws.get("canonical_records") or []),
            "merge_groups": len(dedup_res.get("merge_groups") or []),
            "claim_batch_count": len(ws.get("claim_batches") or []),
            "ordered_canonical_ids": sync_res.get("ordered_canonical_ids", []),
            "actionable_high_count": audit_res.get("actionable_high_count", 0),
            "advisory_high_count": audit_res.get("advisory_high_count", 0),
        })
    elif view == "batch":
        batches = ws.get("claim_batches") or []
        idx = args.batch_index
        if 0 <= idx < len(batches):
            payload["batch"] = batches[idx]
        else:
            payload["batch"] = None
            payload["note"] = f"batch_index {idx} out of range (total={len(batches)})"
    elif view == "dedup":
        dedup_res = ws.get("dedup_result") or {}
        payload.update({
            "merge_groups": dedup_res.get("merge_groups", []),
            "disambiguation_pairs": dedup_res.get("disambiguation_pairs", []),
            "ambiguous_pairs": dedup_res.get("ambiguous_pairs", []),
            "conflict_ledger": dedup_res.get("conflict_ledger", []),
            "key_redirect_map": dedup_res.get("key_redirect_map", {}),
        })
    elif view == "audit":
        payload["audit_result"] = ws.get("audit_result", {})
    elif view == "bib":
        payload["canonical_records"] = [
            {
                "canonical_id": r.get("canonical_id"),
                "cite_keys": r.get("cite_keys"),
                "entry_type": r.get("entry_type"),
                "title": r.get("title"),
                "title_alt": r.get("title_alt"),
                "authors": [a.get("raw") for a in (r.get("authors") or [])[:5]],
                "year": r.get("year"),
                "year_suffix": r.get("year_suffix"),
                "venue": r.get("venue"),
                "doi": r.get("doi"),
                "missing_fields": r.get("missing_fields"),
            }
            for r in (ws.get("canonical_records") or [])
        ]
    elif view == "manuscript":
        txt = (ws.get("sync_result") or {}).get("updated_text") or ws.get("manuscript", {}).get("text", "")
        payload["manuscript_text"] = txt

    raw_s = json.dumps(payload, ensure_ascii=False, indent=2)
    max_c = max(500, int(args.max_chars))
    if len(raw_s) > max_c:
        return {
            "command": "inspect",
            "view": view,
            "case_id": ws["case_id"],
            "truncated": True,
            "preview_slice": raw_s[:max_c] + "\n... [TRUNCATED]",
        }
    return payload


def cmd_patch(args) -> dict:
    ws = _load_workspace(args.work_dir)
    if args.ops_json:
        with open(args.ops_json, "r", encoding="utf-8") as f:
            patch_data = json.load(f)
    elif args.ops_inline:
        patch_data = json.loads(args.ops_inline)
    else:
        raise ValueError("Provide either --ops-json or --ops-inline")

    if isinstance(patch_data, list):
        patch_data = {"citation_ops": patch_data}

    replace_ids = {s.strip() for s in (args.replaces_id or "").split(",") if s.strip()}

    # Merge citation_ops
    new_cops = patch_data.get("citation_ops") or []
    if replace_ids:
        ws["citation_ops"] = [o for o in (ws.get("citation_ops") or []) if o.get("op_id") not in replace_ids]
    ws.setdefault("citation_ops", []).extend(new_cops)

    # Merge claim_verifications
    new_cvs = patch_data.get("claim_verifications") or []
    if replace_ids:
        ws["claim_verifications"] = [c for c in (ws.get("claim_verifications") or []) if c.get("claim_id") not in replace_ids]
    ws.setdefault("claim_verifications", []).extend(new_cvs)

    # Merge manual_notes
    new_notes = patch_data.get("manual_notes") or []
    ws.setdefault("manual_notes", []).extend(new_notes)

    _resync_and_audit(ws)
    _save_workspace(args.work_dir, ws)

    audit_res = ws["audit_result"]
    sync_res = ws["sync_result"]
    return {
        "command": "patch",
        "case_id": ws["case_id"],
        "applied_ops_count": len(new_cops),
        "total_citation_ops": len(ws["citation_ops"]),
        "change_count": len(sync_res.get("change_records") or []),
        "dangling_citations": len(sync_res.get("dangling_citations") or []),
        "actionable_high_count": audit_res["actionable_high_count"],
        "advisory_high_count": audit_res["advisory_high_count"],
        "issues_preview": [
            {"severity": i["severity"], "code": i["code"], "target_id": i["target_id"]}
            for i in (audit_res.get("issues") or [])[:8]
        ],
    }


def cmd_finish(args) -> dict:
    ws = _load_workspace(args.work_dir)
    _resync_and_audit(ws)
    _save_workspace(args.work_dir, ws)

    rendered = render_deliverables.render_all_deliverables(
        ws,
        args.output_dir,
        status_override=None,
        skip_preview=bool(args.skip_preview),
        force_preview_tier=args.force_preview_tier,
    )
    case_json_cand = None
    # Locate case.json only if harmless relative metadata needed; validate_delivery reads result.json directly
    val_rep = validate_output.validate_delivery(args.output_dir, case_json_path=case_json_cand)
    audit_res = ws["audit_result"]
    return {
        "command": "finish",
        "case_id": ws["case_id"],
        "status": rendered["status"],
        "validation_passed": val_rep["passed"],
        "validation_errors": val_rep["errors"],
        "actionable_high_count": audit_res["actionable_high_count"],
        "advisory_high_count": audit_res["advisory_high_count"],
        "overall_audit_score": audit_res["overall_audit_score"],
        "preview_tier_used": rendered["deliverables_manifest"]["preview_tier_used"],
        "deliverables": rendered["deliverables_manifest"]["files"],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Citation & Reference Management Pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    p_boot = sub.add_parser("bootstrap", help="Ingest inputs, deduplicate, sync, audit & stage early partial result")
    p_boot.add_argument("--input-dir", default=None, help="Harbor input directory containing case.json and materials")
    p_boot.add_argument("--case-json", default=None, help="Explicit path to case.json")
    p_boot.add_argument("--manuscript", action="append", default=[], help="Standalone manuscript path")
    p_boot.add_argument("--bib", action="append", default=[], help="Standalone bibliography file path (repeatable)")
    p_boot.add_argument("--sources", action="append", default=[], help="Standalone evidence source path (repeatable)")
    p_boot.add_argument("--task-text", default="", help="Optional inline task instruction")
    p_boot.add_argument("--work-dir", required=True, help="Working directory for workspace state")
    p_boot.add_argument("--output-dir", required=True, help="Output directory for deliverables")
    p_boot.add_argument("--target-style", default="auto", help="Target style: auto|gbt7714_numeric|gbt7714_author_year|apa7|ieee|nature|vancouver")

    p_insp = sub.add_parser("inspect", help="Read-only inspection of workspace slices")
    p_insp.add_argument("--work-dir", required=True, help="Working directory containing workspace.json")
    p_insp.add_argument("--view", choices=["summary", "batch", "dedup", "audit", "bib", "manuscript"], default="summary")
    p_insp.add_argument("--batch-index", type=int, default=0, help="Batch index when --view batch")
    p_insp.add_argument("--max-chars", type=int, default=6000, help="Max JSON characters printed to stdout")

    p_patch = sub.add_parser("patch", help="Apply incremental citation/metadata/claim ops and re-audit")
    p_patch.add_argument("--work-dir", required=True, help="Working directory containing workspace.json")
    p_patch.add_argument("--ops-json", default=None, help="Path to JSON file containing citation_ops/claim_verifications/manual_notes")
    p_patch.add_argument("--ops-inline", default=None, help="Inline JSON string of patch operations")
    p_patch.add_argument("--replaces-id", default="", help="Comma-separated op_id/claim_id values to replace during hotfix")

    p_fin = sub.add_parser("finish", help="Run final audit, render deliverables & previews, and validate output")
    p_fin.add_argument("--work-dir", required=True, help="Working directory containing workspace.json")
    p_fin.add_argument("--output-dir", required=True, help="Output directory for final deliverables")
    p_fin.add_argument("--skip-preview", action="store_true", help="Skip visual PNG/PDF preview generation")
    p_fin.add_argument("--force-preview-tier", default=None, help="Force preview tier (tier1|tier2|tier2_5|tier3|tier4)")

    return parser


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = build_parser()
    args = parser.parse_args()
    handlers = {
        "bootstrap": cmd_bootstrap,
        "inspect": cmd_inspect,
        "patch": cmd_patch,
        "finish": cmd_finish,
    }
    res = handlers[args.command](args)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
