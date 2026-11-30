#!/usr/bin/env python3
"""Unified 5-command CLI (tex_forge.py) for LaTeX writing, linting, compiling, inspecting, and packaging."""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from _latex_common import read_text_safe
    from compile_engine import compile_latex_project, parse_tex_logs
    from delivery_packager import (
        package_deliverables,
        snapshot_original_sources,
        write_early_partial_result,
    )
    from env_prober import probe_environment_and_project
    from pdf_inspector import inspect_compiled_pdf
    from tex_linter import lint_project
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _latex_common import read_text_safe
    from compile_engine import compile_latex_project, parse_tex_logs
    from delivery_packager import (
        package_deliverables,
        snapshot_original_sources,
        write_early_partial_result,
    )
    from env_prober import probe_environment_and_project
    from pdf_inspector import inspect_compiled_pdf
    from tex_linter import lint_project


MAX_STDOUT_CHARS = 12000


def _configure_stdio() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2).replace("\r\n", "\n") + "\n"
    path.write_bytes(text.encode("utf-8"))


def _load_json_if_exists(path: Path) -> Optional[Dict[str, Any]]:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _trim_nested_lists(obj: Any, limit: int) -> Any:
    if isinstance(obj, dict):
        return {k: _trim_nested_lists(v, limit) for k, v in obj.items()}
    if isinstance(obj, list):
        trimmed = [_trim_nested_lists(x, limit) for x in obj[:limit]]
        if len(obj) > limit:
            trimmed.append({"_omitted_items": len(obj) - limit})
        return trimmed
    if isinstance(obj, str) and len(obj) > 400:
        return obj[:397] + "..."
    return obj


def _emit_bounded_json(payload: Dict[str, Any], max_chars: int = MAX_STDOUT_CHARS) -> str:
    """Serialize payload as valid JSON strictly <= max_chars and print to stdout."""
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if len(text) <= max_chars:
        print(text)
        return text

    for cap in (25, 12, 6, 3, 1):
        shrunk = _trim_nested_lists(copy.deepcopy(payload), cap)
        shrunk["_truncated"] = True
        text = json.dumps(shrunk, ensure_ascii=False, indent=2)
        if len(text) <= max_chars:
            print(text)
            return text
        compact = json.dumps(shrunk, ensure_ascii=False, separators=(",", ":"))
        if len(compact) <= max_chars:
            print(compact)
            return compact

    # Ultimate guaranteed valid-JSON fallback preserving top-level summary fields
    minimal = {
        "schema_version": payload.get("schema_version", "tex-forge/v1"),
        "command": payload.get("command"),
        "status": payload.get("status"),
        "passed": payload.get("passed"),
        "summary": payload.get("summary"),
        "_truncated": True,
    }
    compact_min = json.dumps(minimal, ensure_ascii=False, separators=(",", ":"))
    if len(compact_min) > max_chars:
        compact_min = json.dumps({"_truncated": True, "status": str(payload.get("status", "ok"))[:64]})
    print(compact_min)
    return compact_min


def _cmd_probe(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    probe = probe_environment_and_project(
        args.project_dir,
        case_json_path=args.case_json,
        main_tex=args.main_tex,
    )
    snap = snapshot_original_sources(args.project_dir, work_dir / "orig_snapshot")
    _save_json(work_dir / "probe_report.json", probe)

    early_result_path = None
    if args.output_dir:
        early_path = write_early_partial_result(args.output_dir, args.case_json, probe)
        early_result_path = str(early_path)

    proj = probe["project"]
    available_tools = [k for k, v in probe["toolchain"].items() if v.get("available")]
    summary = {
        "command": "probe",
        "project_mode": proj.get("project_mode"),
        "main_tex": proj.get("main_tex"),
        "documentclass": proj.get("documentclass"),
        "template_profile": proj.get("template_profile"),
        "has_cjk_content": proj.get("has_cjk_content"),
        "recommended_engine": proj.get("recommended_engine"),
        "recommended_bib_backend": proj.get("recommended_bib_backend"),
        "tex_compiler_available": probe.get("tex_compiler_available"),
        "available_tools": available_tools,
        "python_libs": {k: v.get("available") for k, v in probe.get("python_libs", {}).items()},
        "fonts": probe.get("fonts"),
        "files_summary": {k: len(v) for k, v in proj.get("files", {}).items()},
        "source_drafts": proj.get("files", {}).get("source_drafts", []),
        "missing_files": proj.get("missing_files"),
        "snapshot_text_count": len(snap.get("text_files", [])),
        "early_partial_result": early_result_path,
        "probe_report_path": str(work_dir / "probe_report.json"),
    }
    _emit_bounded_json(summary)
    return 0


def _cmd_lint(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve() if args.work_dir else None
    report = lint_project(args.project_dir, main_tex=args.main_tex)
    if work_dir:
        _save_json(work_dir / "lint_report.json", report)

    payload = {
        "command": "lint",
        "main_tex": report.get("main_tex"),
        "template_profile": report.get("template_profile"),
        "passed": report.get("passed"),
        "summary": report.get("summary"),
        "stats": report.get("stats"),
        "issues": report.get("issues", []),
    }
    _emit_bounded_json(payload)
    if args.strict and report.get("summary", {}).get("error", 0) > 0:
        return 2
    return 0


def _cmd_compile(args: argparse.Namespace) -> int:
    proj_dir = Path(args.project_dir).resolve()
    work_dir = Path(args.work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    probe = probe_environment_and_project(proj_dir, main_tex=args.main_tex)
    _save_json(work_dir / "probe_report.json", probe)

    if args.parse_logs_only:
        log_path = Path(args.log_file).resolve() if args.log_file else None
        if log_path is None:
            main_rel = args.main_tex or probe["project"].get("main_tex")
            if main_rel:
                cand = proj_dir / Path(main_rel).with_suffix(".log")
                if cand.is_file():
                    log_path = cand
            if log_path is None:
                logs = sorted(proj_dir.glob("*.log"))
                if logs:
                    log_path = logs[0]
        if log_path is None or not log_path.is_file():
            _emit_bounded_json({
                "command": "compile",
                "mode": "parse_logs_only",
                "status": "log_not_found",
                "error": "No .log file found to parse.",
            })
            return 1

        blg_path = Path(args.blg_file).resolve() if args.blg_file else log_path.with_suffix(".blg")
        log_txt, _ = read_text_safe(log_path)
        blg_txt = read_text_safe(blg_path)[0] if blg_path.is_file() else ""
        main_name = args.main_tex or probe["project"].get("main_tex") or log_path.with_suffix(".tex").name
        diag = parse_tex_logs(log_txt, blg_txt, main_tex=main_name, probe_report=probe)
        compile_report = {
            "schema_version": "compile-report/v1",
            "compiled": False,
            "status": "log_diagnosed_only",
            "missing_tool": None,
            "engine_used": probe["project"].get("recommended_engine"),
            "engine_version": None,
            "bib_backend_used": probe["project"].get("recommended_bib_backend"),
            "converged": False,
            "total_passes": 0,
            "passes": [],
            "pdf_path": None,
            "pdf_sha256": None,
            "diagnostics": diag,
        }
        _save_json(work_dir / "compile_report.json", compile_report)
        _emit_bounded_json({
            "command": "compile",
            "mode": "parse_logs_only",
            "status": "log_diagnosed_only",
            "log_file": log_path.name,
            "root_cause_count": diag["root_cause_count"],
            "cascaded_error_count": diag["cascaded_error_count"],
            "overfull_count": diag["overfull_count"],
            "rerun_required": diag["rerun_required"],
            "root_causes": diag["root_causes"],
            "overfull_boxes": diag["overfull_boxes"],
            "blg_diagnostics": diag["blg_diagnostics"],
            "missing_assets": diag["missing_assets"],
        })
        return 0 if diag["error_count_total"] == 0 else 1

    compile_report = compile_latex_project(
        proj_dir,
        main_tex=args.main_tex,
        engine=args.engine,
        bib_backend=args.bib_backend,
        max_passes=args.max_passes,
        timeout_per_pass=args.timeout,
        work_build_dir=work_dir / "build",
        probe_report=probe,
    )
    _save_json(work_dir / "compile_report.json", compile_report)

    pdf_summary = None
    if args.inspect_pdf and compile_report.get("pdf_path"):
        prev_dir = Path(args.preview_dir).resolve() if args.preview_dir else (work_dir / "previews")
        pdf_rep = inspect_compiled_pdf(
            compile_report["pdf_path"],
            preview_dir=prev_dir,
            dpi=args.dpi,
            max_pages_limit=args.max_pages,
        )
        _save_json(work_dir / "pdf_report.json", pdf_rep)
        pdf_summary = {
            "passed": pdf_rep.get("passed"),
            "page_count": pdf_rep.get("page_count"),
            "overflow_issues": pdf_rep.get("overflow_issues", []),
            "glyph_issues": pdf_rep.get("glyph_issues", []),
            "unresolved_token_issues": pdf_rep.get("unresolved_token_issues", []),
            "blank_pages": pdf_rep.get("blank_pages", []),
            "page_limit_issues": pdf_rep.get("page_limit_issues", []),
            "preview_images": pdf_rep.get("preview_images", []),
        }

    diag = compile_report.get("diagnostics") or {}
    out_summary = {
        "command": "compile",
        "compiled": compile_report.get("compiled"),
        "status": compile_report.get("status"),
        "missing_tool": compile_report.get("missing_tool"),
        "engine_used": compile_report.get("engine_used"),
        "bib_backend_used": compile_report.get("bib_backend_used"),
        "converged": compile_report.get("converged"),
        "total_passes": compile_report.get("total_passes"),
        "pdf_path": compile_report.get("pdf_path"),
        "pdf_sha256": compile_report.get("pdf_sha256"),
        "root_cause_count": diag.get("root_cause_count", 0),
        "cascaded_error_count": diag.get("cascaded_error_count", 0),
        "overfull_count": diag.get("overfull_count", 0),
        "root_causes": diag.get("root_causes", []),
        "overfull_boxes": diag.get("overfull_boxes", []),
        "pdf_inspection": pdf_summary,
    }
    _emit_bounded_json(out_summary)
    return 0 if compile_report.get("compiled") else 1


def _cmd_inspect_pdf(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve() if args.work_dir else None
    prev_dir = Path(args.preview_dir).resolve() if args.preview_dir else (work_dir / "previews" if work_dir else None)

    rep = inspect_compiled_pdf(
        args.pdf,
        preview_dir=prev_dir,
        dpi=args.dpi,
        max_pages_limit=args.max_pages,
    )
    if work_dir:
        _save_json(work_dir / "pdf_report.json", rep)

    payload = dict(rep, command="inspect-pdf")
    _emit_bounded_json(payload)
    return 0 if rep.get("passed") else 1


def _cmd_package(args: argparse.Namespace) -> int:
    proj_dir = Path(args.project_dir).resolve()
    work_dir = Path(args.work_dir).resolve()
    out_dir = Path(args.output_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    # Refresh probe and final lint on the final project source tree (preserving initial greenfield_migration mode if recorded)
    prev_probe = _load_json_if_exists(work_dir / "probe_report.json") or {}
    probe = probe_environment_and_project(proj_dir, case_json_path=args.case_json, main_tex=args.main_tex)
    if prev_probe.get("project", {}).get("project_mode") == "greenfield_migration":
        probe["project"]["project_mode"] = "greenfield_migration"
    _save_json(work_dir / "probe_report.json", probe)

    lint_rep = lint_project(proj_dir, main_tex=args.main_tex, probe_report=probe)
    _save_json(work_dir / "lint_report.json", lint_rep)

    compile_rep = _load_json_if_exists(work_dir / "compile_report.json")
    pdf_rep = _load_json_if_exists(work_dir / "pdf_report.json")

    pdf_path = args.pdf or (compile_rep.get("pdf_path") if compile_rep else None)
    prev_dir = args.preview_dir
    if prev_dir is None and (work_dir / "previews").is_dir():
        prev_dir = str(work_dir / "previews")

    change_records: List[Dict[str, Any]] = []
    if args.changes_json:
        cp = Path(args.changes_json)
        if cp.is_file():
            try:
                loaded = json.loads(cp.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    change_records = [x if isinstance(x, dict) else {"note": str(x)} for x in loaded]
                elif isinstance(loaded, dict):
                    change_records = [loaded]
            except (OSError, json.JSONDecodeError):
                change_records = [{"warning": f"Failed to parse changes_json: {cp.name}"}]

    extra_notes = [args.notes] if args.notes else None
    snap_dir = work_dir / "orig_snapshot"
    result_obj = package_deliverables(
        project_dir=proj_dir,
        output_dir=out_dir,
        snapshot_dir=snap_dir if snap_dir.is_dir() else None,
        case_json_path=args.case_json,
        probe_report=probe,
        lint_report=lint_rep,
        compile_report=compile_rep,
        pdf_report=pdf_rep,
        compiled_pdf_path=pdf_path,
        preview_dir=prev_dir,
        change_records=change_records,
        extra_notes=extra_notes,
    )

    summary = {
        "command": "package",
        "case_id": result_obj.get("case_id"),
        "status": result_obj.get("status"),
        "project_mode": result_obj.get("project_mode"),
        "main_tex": result_obj.get("main_tex"),
        "deliverables_count": len(result_obj.get("deliverables", [])),
        "deliverables": result_obj.get("deliverables", []),
        "lint_summary": result_obj.get("lint_summary"),
        "compilation_summary": result_obj.get("compilation_summary"),
        "pdf_inspection_summary": result_obj.get("pdf_inspection_summary"),
        "author_confirm_items": result_obj.get("author_confirm_items"),
        "uncertainties": result_obj.get("uncertainties"),
        "result_json": str(out_dir / "result.json"),
    }
    _emit_bounded_json(summary)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tex_forge.py",
        description="Deterministic 5-command CLI for LaTeX probing, linting, compiling, PDF inspection, and packaging.",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    # 1. probe
    p_probe = sub.add_parser("probe", help="Probe TeX toolchain, fonts, and LaTeX project dependency graph.")
    p_probe.add_argument("--project-dir", required=True, help="Project directory")
    p_probe.add_argument("--work-dir", required=True, help="Working directory for snapshots and reports")
    p_probe.add_argument("--output-dir", default=None, help="Optional output directory to write early partial result.json")
    p_probe.add_argument("--case-json", default=None, help="Optional case.json path")
    p_probe.add_argument("--main-tex", default=None, help="Optional main .tex relative path")

    # 2. lint
    p_lint = sub.add_parser("lint", help="Run static pre-compile lint checks on LaTeX project.")
    p_lint.add_argument("--project-dir", required=True, help="Project directory")
    p_lint.add_argument("--work-dir", default=None, help="Optional work directory to save lint_report.json")
    p_lint.add_argument("--main-tex", default=None, help="Optional main .tex relative path")
    p_lint.add_argument("--strict", action="store_true", help="Exit with code 2 when any error-level issue exists")

    # 3. compile
    p_comp = sub.add_parser("compile", help="Run multi-pass LaTeX compilation or diagnose existing .log/.blg.")
    p_comp.add_argument("--project-dir", required=True, help="Project directory")
    p_comp.add_argument("--work-dir", required=True, help="Working directory for build artifacts and reports")
    p_comp.add_argument("--main-tex", default=None, help="Optional main .tex relative path")
    p_comp.add_argument("--engine", default="auto", help="auto | xelatex | lualatex | pdflatex | tectonic")
    p_comp.add_argument("--bib-backend", default="auto", help="auto | biber | bibtex | none")
    p_comp.add_argument("--max-passes", type=int, default=4, help="Maximum TeX compilation passes (default 4)")
    p_comp.add_argument("--timeout", type=int, default=90, help="Per-pass timeout in seconds (default 90)")
    p_comp.add_argument("--parse-logs-only", action="store_true", help="Diagnose existing .log/.blg without invoking TeX")
    p_comp.add_argument("--log-file", default=None, help="Explicit .log file path for --parse-logs-only")
    p_comp.add_argument("--blg-file", default=None, help="Explicit .blg file path for --parse-logs-only")
    p_comp.add_argument("--inspect-pdf", action="store_true", help="Run pdf_inspector immediately after successful compile")
    p_comp.add_argument("--preview-dir", default=None, help="Preview PNG directory for --inspect-pdf")
    p_comp.add_argument("--dpi", type=int, default=150, help="Preview rendering DPI (default 150)")
    p_comp.add_argument("--max-pages", type=int, default=None, help="Optional maximum page count limit")

    # 4. inspect-pdf
    p_pdf = sub.add_parser("inspect-pdf", help="Render PNG previews and check compiled PDF for geometric/glyph defects.")
    p_pdf.add_argument("--pdf", required=True, help="Path to compiled PDF file")
    p_pdf.add_argument("--preview-dir", default=None, help="Directory to save rendered PNG previews")
    p_pdf.add_argument("--work-dir", default=None, help="Optional work directory to save pdf_report.json")
    p_pdf.add_argument("--dpi", type=int, default=150, help="Preview rendering DPI (default 150)")
    p_pdf.add_argument("--max-pages", type=int, default=None, help="Optional maximum page count limit")

    # 5. package
    p_pkg = sub.add_parser("package", help="Package clean editable sources, PDF/previews, diff, manifest, and result.json.")
    p_pkg.add_argument("--project-dir", required=True, help="Project directory")
    p_pkg.add_argument("--work-dir", required=True, help="Working directory with reports and orig_snapshot")
    p_pkg.add_argument("--output-dir", required=True, help="Final output directory")
    p_pkg.add_argument("--case-json", default=None, help="Optional case.json path")
    p_pkg.add_argument("--main-tex", default=None, help="Optional main .tex relative path")
    p_pkg.add_argument("--pdf", default=None, help="Optional compiled PDF path")
    p_pkg.add_argument("--preview-dir", default=None, help="Optional preview PNG directory")
    p_pkg.add_argument("--changes-json", default=None, help="Optional JSON file with change_records/source notes")
    p_pkg.add_argument("--notes", default=None, help="Optional additional uncertainty/boundary note")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "probe": _cmd_probe,
        "lint": _cmd_lint,
        "compile": _cmd_compile,
        "inspect-pdf": _cmd_inspect_pdf,
        "package": _cmd_package,
    }
    return dispatch[args.subcommand](args)


if __name__ == "__main__":
    raise SystemExit(main())
