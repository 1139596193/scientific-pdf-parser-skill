#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
methods_exp_cli.py - Fast 4-Command CLI Driver for Methods & Experiments Writing.

Subcommands:
  bootstrap -> Full-stack ingest, cross-source verification, workspace_state.json & early partial result.json
  inspect   -> Compact read-only state inspection within 16K token budget
  patch     -> Incremental state update with --replaces-id & anti-silent-erasure protection
  finish    -> 8-dimension audit, multi-genre deliverable build, preview export & OOXML validation
"""

import argparse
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

import deliverable_exporter
import experiment_ingestor
import fact_reconciler
import manuscript_builder
import methods_auditor
import methods_state


def _write_json(path: str, obj: dict) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    content = (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").replace("\r\n", "\n")
    with open(path, "wb") as f:
        f.write(content.encode("utf-8"))


def _print_bounded_json(obj: dict, max_chars: int = 13500) -> None:
    txt = json.dumps(obj, ensure_ascii=False, indent=2)
    if len(txt) > max_chars:
        txt = txt[: max(500, max_chars - 50)] + "\n... [TRUNCATED_FOR_STDOUT_BUDGET]"
    print(txt)


def cmd_bootstrap(args: argparse.Namespace) -> int:
    os.makedirs(args.work_dir, exist_ok=True)
    os.makedirs(args.output_dir, exist_ok=True)

    manifest = experiment_ingestor.ingest_experiment_case(
        input_dir=args.input_dir,
        case_json_path=args.case_json,
        language_override=args.language,
        style_override=args.venue,
    )
    if args.discipline != "auto":
        manifest["discipline"] = args.discipline

    reconciled = fact_reconciler.reconcile_manifest(manifest)
    if args.discipline != "auto":
        reconciled["discipline"] = args.discipline

    state = methods_state.init_workspace_state(manifest, reconciled)

    _write_json(os.path.join(args.work_dir, "ingest_manifest.json"), manifest)
    _write_json(os.path.join(args.work_dir, "reconciled.json"), reconciled)
    methods_state.save_state(state, os.path.join(args.work_dir, "workspace_state.json"))
    partial_path = deliverable_exporter.save_early_partial_result(state, args.output_dir)

    p0_q = [q for q in state.get("author_questions", []) if q.get("priority") == "P0"]
    summary = {
        "status": "bootstrapped_partial",
        "case_id": state["meta"]["case_id"],
        "language": state["meta"]["language"],
        "discipline": state["meta"]["discipline"],
        "target_venue": state["meta"]["target_venue"],
        "files_ingested": len(manifest.get("files", [])),
        "ingest_anomalies": len(manifest.get("ingest_anomalies", [])),
        "readiness_score_pct": state["reproducibility_scorecard"].get("readiness_score_pct", 0),
        "counts": {
            "conflicts": len(state.get("conflicts", [])),
            "leakage_risks": len(state.get("leakage_risks", [])),
            "symbol_issues": len(state.get("symbol_issues", [])),
            "gaps": len(state.get("gaps", [])),
            "p0_questions": len(p0_q),
            "total_questions": len(state.get("author_questions", [])),
        },
        "recommended_sections": [{"section_id": s["section_id"], "title": s["title"]} for s in state.get("sections", [])],
        "early_result_json": partial_path,
        "next_step": "Run `inspect --view conflicts` and `inspect --view ledger` before writing patch JSON.",
    }
    _print_bounded_json(summary)
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    state_path = os.path.join(args.work_dir, "workspace_state.json")
    if not os.path.isfile(state_path):
        print(json.dumps({"error": f"workspace_state.json not found in {args.work_dir}"}), file=sys.stderr)
        return 1

    state = methods_state.load_state(state_path)
    if args.view == "all":
        bundle = {}
        per_budget = max(1200, args.max_chars // 5)
        for v in ("overview", "ledger", "conflicts", "questions", "scorecard", "sections"):
            bundle[v] = methods_state.build_inspect_view(state, view=v, section_id=args.section, compact=True, max_chars=per_budget)
        out_txt = json.dumps(bundle, ensure_ascii=False, indent=2)
        if len(out_txt) > args.max_chars:
            out_txt = out_txt[: max(500, args.max_chars - 50)] + "\n... [TRUNCATED_FOR_BUDGET]"
        print(out_txt)
        return 0

    view_obj = methods_state.build_inspect_view(
        state,
        view=args.view,
        section_id=args.section,
        compact=True,
        max_chars=args.max_chars,
    )
    out_txt = json.dumps(view_obj, ensure_ascii=False, indent=2)
    if len(out_txt) > args.max_chars:
        out_txt = out_txt[: max(500, args.max_chars - 50)] + "\n... [TRUNCATED_FOR_BUDGET]"
    print(out_txt)
    return 0


def cmd_patch(args: argparse.Namespace) -> int:
    state_path = os.path.join(args.work_dir, "workspace_state.json")
    if not os.path.isfile(state_path):
        print(json.dumps({"error": f"workspace_state.json not found in {args.work_dir}"}), file=sys.stderr)
        return 1

    if not args.patch_file and not args.patch_json:
        print(json.dumps({"error": "Must provide either --patch-file or --patch-json."}), file=sys.stderr)
        return 1

    if args.patch_file:
        with open(args.patch_file, "r", encoding="utf-8") as f:
            payload = json.load(f)
    else:
        payload = json.loads(args.patch_json)

    state = methods_state.load_state(state_path)
    res = methods_state.apply_patch(
        state,
        patch_payload=payload,
        replaces_id=args.replaces_id,
        note=args.note,
    )
    methods_state.save_state(state, state_path)
    _print_bounded_json(res)
    return 0


def cmd_finish(args: argparse.Namespace) -> int:
    state_path = os.path.join(args.work_dir, "workspace_state.json")
    if not os.path.isfile(state_path):
        print(json.dumps({"error": f"workspace_state.json not found in {args.work_dir}"}), file=sys.stderr)
        return 1

    state = methods_state.load_state(state_path)
    audit_report = methods_auditor.audit_workspace(state)
    _write_json(os.path.join(args.work_dir, "audit_report.json"), audit_report)

    if audit_report["actionable_high_count"] > 0 and not args.allow_partial_on_high:
        _print_bounded_json({
            "status": "needs_patch",
            "passed": False,
            "actionable_high_count": audit_report["actionable_high_count"],
            "advisory_high_count": audit_report["advisory_high_count"],
            "repair_instructions": audit_report["repair_instructions"][:25],
            "next_step": "Fix actionable_high items via `patch --replaces-id <section_id>` or pass `--allow-partial-on-high` only at budget limit.",
        })
        return 2

    state["audit_report"] = audit_report
    state["meta"]["status"] = "partial" if (audit_report["actionable_high_count"] > 0 or audit_report["recommended_status"] == "partial") else "completed"

    build_info = manuscript_builder.build_deliverables(
        state=state,
        audit_report=audit_report,
        output_dir=args.output_dir,
        emit_chart=args.emit_chart,
    )
    export_info = deliverable_exporter.export_final_deliverables(
        state=state,
        build_info=build_info,
        audit_report=audit_report,
        output_dir=args.output_dir,
        skip_preview=args.skip_preview,
    )
    _write_json(os.path.join(args.output_dir, "audit_report.json"), audit_report)
    methods_state.save_state(state, state_path)

    _print_bounded_json({
        "status": export_info["status"],
        "passed": audit_report["passed"],
        "actionable_high_count": audit_report["actionable_high_count"],
        "advisory_high_count": audit_report["advisory_high_count"],
        "deliverable_count": export_info["deliverable_count"],
        "preview_count": export_info["preview_count"],
        "preview_tiers": export_info["preview_tiers"],
        "docx_clean_valid": build_info.get("docx_clean_verification", {}).get("valid"),
        "docx_redline_valid": build_info.get("docx_redline_verification", {}).get("valid") if build_info.get("docx_redline_verification") else None,
        "chart_generated": build_info.get("chart_info", {}).get("generated"),
        "result_json": export_info["result_json"],
    })
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Methods & Experiments Writing 4-Command CLI Driver")
    sub = parser.add_subparsers(dest="command", required=True)

    p_boot = sub.add_parser("bootstrap", help="Ingest inputs, reconcile truth sources, initialize state & early result.json")
    p_boot.add_argument("--input-dir", required=True)
    p_boot.add_argument("--work-dir", required=True)
    p_boot.add_argument("--output-dir", required=True)
    p_boot.add_argument("--case-json", default=None)
    p_boot.add_argument("--language", default="auto", choices=["auto", "zh", "en", "bilingual"])
    p_boot.add_argument("--discipline", default="auto", choices=["auto", "ml_ai_computational", "wet_lab_bio_chem", "theory_simulation_quantum", "general_imrad"])
    p_boot.add_argument("--venue", default="auto")

    p_insp = sub.add_parser("inspect", help="Inspect workspace_state.json compactly")
    p_insp.add_argument("--work-dir", required=True)
    p_insp.add_argument("--view", default="overview", choices=["overview", "ledger", "conflicts", "questions", "scorecard", "sections", "all"])
    p_insp.add_argument("--section", default=None)
    p_insp.add_argument("--max-chars", type=int, default=12000)

    p_pat = sub.add_parser("patch", help="Incrementally patch sections or ledger")
    p_pat.add_argument("--work-dir", required=True)
    p_pat.add_argument("--patch-file", default=None)
    p_pat.add_argument("--patch-json", default=None)
    p_pat.add_argument("--replaces-id", default=None)
    p_pat.add_argument("--note", default="")

    p_fin = sub.add_parser("finish", help="Audit 8 dimensions, assemble deliverables, render previews & finalize result.json")
    p_fin.add_argument("--work-dir", required=True)
    p_fin.add_argument("--output-dir", required=True)
    p_fin.add_argument("--allow-partial-on-high", action="store_true")
    p_fin.add_argument("--skip-preview", action="store_true")
    p_fin.add_argument("--emit-chart", default="auto", choices=["auto", "always", "never"])

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "bootstrap":
        return cmd_bootstrap(args)
    if args.command == "inspect":
        return cmd_inspect(args)
    if args.command == "patch":
        return cmd_patch(args)
    if args.command == "finish":
        return cmd_finish(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
