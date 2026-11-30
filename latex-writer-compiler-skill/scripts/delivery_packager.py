#!/usr/bin/env python3
"""Deterministic delivery packager for LaTeX artifacts, diffs, manifest, and result.json."""

from __future__ import annotations

import copy
import difflib
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    from _latex_common import IMAGE_EXTENSIONS, read_text_safe, relpath_posix
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _latex_common import IMAGE_EXTENSIONS, read_text_safe, relpath_posix


TEXT_SNAPSHOT_EXTS = {".tex", ".bib", ".cls", ".sty", ".bst", ".md", ".txt", ".json", ".yaml", ".yml"}
EDITABLE_SOURCE_EXTS = {".tex", ".bib", ".cls", ".sty", ".bst"}
DRAFT_SOURCE_EXTS = {".md", ".txt"}
TEMP_BUILD_EXTS = {
    ".aux", ".out", ".toc", ".lof", ".lot", ".fls", ".fdb_latexmk",
    ".synctex.gz", ".bcf", ".run.xml", ".nav", ".snm", ".vrb",
    ".bbl", ".blg", ".log", ".xdv", ".dvi", ".idx", ".ilg", ".ind", ".thm",
}
SKIP_DIR_NAMES = {"__pycache__", ".git", "orig_snapshot", "previews"}
AUTHOR_CONFIRM_RE = re.compile(r"%\s*\[AUTHOR_CONFIRM:\s*(.+?)\]\s*$")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_utf8_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))


def _is_temp_junk(path: Path) -> bool:
    name_lower = path.name.lower()
    if name_lower.endswith(".synctex.gz"):
        return True
    return path.suffix.lower() in TEMP_BUILD_EXTS


def _should_skip_rel(rel_parts: Tuple[str, ...]) -> bool:
    return any(part in SKIP_DIR_NAMES for part in rel_parts)


def snapshot_original_sources(
    input_dir: str | Path,
    snapshot_dir: str | Path,
    force: bool = False,
) -> Dict[str, Any]:
    """
    Create a read-only baseline snapshot of original text files under input_dir,
    recording large/binary assets by path, size, and SHA-256.
    Preserves existing snapshot_manifest.json unless force=True.
    """
    in_root = Path(input_dir).resolve()
    snap_root = Path(snapshot_dir).resolve()
    manifest_path = snap_root / "snapshot_manifest.json"
    if manifest_path.is_file() and not force:
        try:
            return json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass

    files_dir = snap_root / "files"
    if files_dir.exists():
        shutil.rmtree(files_dir)
    files_dir.mkdir(parents=True, exist_ok=True)

    text_files: List[Dict[str, Any]] = []
    binary_files: List[Dict[str, Any]] = []

    if in_root.exists():
        for fp in sorted(in_root.rglob("*")):
            if not fp.is_file():
                continue
            rel = fp.relative_to(in_root)
            if _should_skip_rel(rel.parts) or _is_temp_junk(fp):
                continue
            rel_posix = rel.as_posix()
            size = fp.stat().st_size
            digest = _sha256_file(fp)
            if fp.suffix.lower() in TEXT_SNAPSHOT_EXTS and size <= 2 * 1024 * 1024:
                dest = files_dir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(fp, dest)
                text_files.append({"path": rel_posix, "bytes": size, "sha256": digest})
            else:
                binary_files.append({"path": rel_posix, "bytes": size, "sha256": digest})

    manifest = {
        "schema_version": "source-snapshot/v1",
        "text_files": text_files,
        "binary_files": binary_files,
    }
    _write_utf8_lf(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return manifest


def _load_case_json(case_json_path: Optional[str | Path]) -> Dict[str, Any]:
    if not case_json_path:
        return {}
    cp = Path(case_json_path)
    if not cp.is_file():
        return {}
    try:
        data = json.loads(cp.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _backfill_output_contract(template: Any, context: Dict[str, Any]) -> Any:
    """
    Recursively preserve every key/structure in case.json's output_contract and backfill
    matching runtime fields without deleting any original keys.
    """
    if isinstance(template, dict):
        out: Dict[str, Any] = {}
        for k, v in template.items():
            kl = k.lower()
            if isinstance(v, dict):
                out[k] = _backfill_output_contract(v, context)
            elif kl in context and (v is None or v == "" or v == [] or (kl == "total_passes" and v == 0) or kl in ("status", "case_id")):
                out[k] = copy.deepcopy(context[kl])
            elif kl in ("target_artifact", "target_file", "main_tex") and (v is None or v == ""):
                out[k] = context.get("main_tex")
            elif kl in ("target_artifacts", "artifacts", "deliverables") and (v is None or v == []):
                out[k] = copy.deepcopy(context.get("deliverables", []))
            elif kl in ("compiled_pdf", "pdf_path") and (v is None or v == ""):
                out[k] = context.get("compiled_pdf")
            elif kl in ("preview_images", "previews") and (v is None or v == []):
                out[k] = copy.deepcopy(context.get("preview_images", []))
            elif kl in ("source_mappings", "sources") and (v is None or v == []):
                out[k] = copy.deepcopy(context.get("sources", []))
            elif kl in ("change_records", "changes", "diff_summary") and (v is None or v == [] or v == ""):
                out[k] = copy.deepcopy(context.get("change_records", [])) if kl != "diff_summary" else context.get("diff_summary", "")
            elif kl in ("author_confirm_items", "manual_confirmations") and (v is None or v == []):
                out[k] = copy.deepcopy(context.get("author_confirm_items", []))
            elif kl in ("uncertainties", "limitations", "issues") and (v is None or v == []):
                out[k] = copy.deepcopy(context.get("uncertainties", []))
            elif kl in ("reproducibility", "reproducibility_manifest") and (v is None or v == ""):
                out[k] = context.get("reproducibility_manifest_path")
            else:
                out[k] = copy.deepcopy(v)
        return out
    if isinstance(template, list):
        return copy.deepcopy(template)
    return copy.deepcopy(template)


def write_early_partial_result(
    output_dir: str | Path,
    case_json_path: Optional[str | Path],
    probe_report: Dict[str, Any],
) -> Path:
    """
    Write an immediate honest status='partial' result.json right after probe,
    preserving case_id and all output_contract fields from case.json.
    """
    out_root = Path(output_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    case_data = _load_case_json(case_json_path)
    case_id = case_data.get("case_id") or case_data.get("id") or probe_report.get("case_meta", {}).get("case_id") or "unknown_case"
    raw_contract = case_data.get("output_contract")
    if not isinstance(raw_contract, dict):
        raw_contract = {}

    proj = probe_report.get("project", {})
    uncertainties = [
        "Early partial result written immediately after probe; source editing, lint verification, compilation, and final packaging are pending."
    ]
    if not probe_report.get("tex_compiler_available"):
        uncertainties.append("No local TeX compiler detected during initial environment probe.")

    context = {
        "case_id": case_id,
        "status": "partial",
        "project_mode": proj.get("project_mode", "existing_latex"),
        "main_tex": proj.get("main_tex"),
        "deliverables": [],
        "compiled_pdf": None,
        "preview_images": [],
        "sources": [],
        "change_records": [],
        "diff_summary": "Pending edits.",
        "author_confirm_items": [],
        "uncertainties": uncertainties,
        "reproducibility_manifest_path": None,
    }
    filled_contract = _backfill_output_contract(raw_contract, context)

    result_obj = {
        "schema_version": "latex-result/v1",
        "case_id": case_id,
        "status": "partial",
        "project_mode": proj.get("project_mode", "existing_latex"),
        "main_tex": proj.get("main_tex"),
        "deliverables": [],
        "compilation_summary": {
            "compiled": False,
            "status": "pending",
            "engine_used": proj.get("recommended_engine"),
            "bib_backend_used": proj.get("recommended_bib_backend"),
        },
        "lint_summary": {"status": "pending", "error": None, "warning": None},
        "pdf_inspection_summary": {"status": "pending", "passed": None},
        "sources": [],
        "change_records": [],
        "author_confirm_items": [],
        "uncertainties": uncertainties,
        "output_contract": filled_contract,
    }
    res_path = out_root / "result.json"
    _write_utf8_lf(res_path, json.dumps(result_obj, ensure_ascii=False, indent=2) + "\n")
    return res_path


def _extract_author_confirm_items(project_path: Path) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for fp in sorted(project_path.rglob("*.tex")):
        if _should_skip_rel(fp.relative_to(project_path).parts):
            continue
        txt, _ = read_text_safe(fp)
        rel = relpath_posix(fp, project_path)
        for idx, line in enumerate(txt.splitlines(), 1):
            m = AUTHOR_CONFIRM_RE.search(line)
            if m:
                items.append({"file": rel, "line": idx, "note": m.group(1).strip()})
    return items


def _generate_diff_report(
    project_path: Path,
    snapshot_dir: Optional[Path],
    change_records: List[Dict[str, Any]],
    author_confirm_items: List[Dict[str, Any]],
) -> Tuple[str, Dict[str, Any]]:
    """Build diff_report.md using difflib.unified_diff and summarize changes."""
    snap_files_dir = (snapshot_dir / "files") if snapshot_dir else None
    orig_map: Dict[str, Path] = {}
    if snap_files_dir and snap_files_dir.is_dir():
        for sp in sorted(snap_files_dir.rglob("*")):
            if sp.is_file() and sp.suffix.lower() in (".tex", ".bib"):
                orig_map[sp.relative_to(snap_files_dir).as_posix()] = sp

    cur_map: Dict[str, Path] = {}
    for cp in sorted(project_path.rglob("*")):
        if not cp.is_file():
            continue
        rel = cp.relative_to(project_path)
        if _should_skip_rel(rel.parts) or _is_temp_junk(cp):
            continue
        if cp.suffix.lower() in (".tex", ".bib"):
            cur_map[rel.as_posix()] = cp

    all_keys = sorted(set(orig_map.keys()) | set(cur_map.keys()))
    sections: List[str] = ["# Source Diff & Change Ledger", ""]
    stats = {"files_modified": 0, "files_created": 0, "files_deleted": 0, "lines_added": 0, "lines_deleted": 0}
    created_list: List[str] = []

    for rel_k in all_keys:
        op = orig_map.get(rel_k)
        cp = cur_map.get(rel_k)
        if op is None and cp is not None:
            stats["files_created"] += 1
            created_list.append(rel_k)
            new_lines = read_text_safe(cp)[0].splitlines()
            stats["lines_added"] += len(new_lines)
            diff_lines = list(difflib.unified_diff(
                [], new_lines, fromfile=f"a/{rel_k} (none)", tofile=f"b/{rel_k} (new)", lineterm=""
            ))
            sections.extend([f"## New File: `{rel_k}` (+{len(new_lines)} lines)", "", "```diff", *diff_lines[:120], "```", ""])
        elif op is not None and cp is None:
            stats["files_deleted"] += 1
            old_lines = read_text_safe(op)[0].splitlines()
            stats["lines_deleted"] += len(old_lines)
            sections.extend([f"## Removed File: `{rel_k}` (-{len(old_lines)} lines)", ""])
        elif op is not None and cp is not None:
            old_lines = read_text_safe(op)[0].splitlines()
            new_lines = read_text_safe(cp)[0].splitlines()
            if old_lines == new_lines:
                continue
            diff_lines = list(difflib.unified_diff(
                old_lines, new_lines, fromfile=f"a/{rel_k}", tofile=f"b/{rel_k}", lineterm=""
            ))
            added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
            deleted = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
            stats["files_modified"] += 1
            stats["lines_added"] += added
            stats["lines_deleted"] += deleted
            sections.extend([f"## Modified File: `{rel_k}` (+{added} / -{deleted})", "", "```diff", *diff_lines[:180], "```", ""])

    if stats["files_modified"] == 0 and stats["files_created"] == 0 and stats["files_deleted"] == 0:
        sections.extend(["_No changes detected in `.tex`/`.bib` files relative to baseline snapshot._", ""])

    if change_records:
        sections.extend(["## Explicit Change & Source Records", ""])
        for rec in change_records:
            sections.append(f"- {json.dumps(rec, ensure_ascii=False)}")
        sections.append("")

    if author_confirm_items:
        sections.extend(["## Items Requiring Author Confirmation (`% [AUTHOR_CONFIRM: ...]`)", ""])
        for item in author_confirm_items:
            sections.append(f"- `{item['file']}:{item['line']}`: {item['note']}")
        sections.append("")

    summary_line = (
        f"modified={stats['files_modified']}, created={stats['files_created']} ({', '.join(created_list) or 'none'}), "
        f"deleted={stats['files_deleted']}, +{stats['lines_added']}/-{stats['lines_deleted']} lines"
    )
    sections.insert(2, f"**Summary**: {summary_line}\n")
    return "\n".join(sections) + "\n", {"stats": stats, "created_files": created_list, "summary_line": summary_line}


def _generate_reproducibility_manifest(
    probe_report: Dict[str, Any],
    lint_report: Optional[Dict[str, Any]],
    compile_report: Optional[Dict[str, Any]],
    pdf_report: Optional[Dict[str, Any]],
    uncertainties: List[str],
    final_status: str,
) -> str:
    """Build reproducibility_manifest.md documenting exact build commands, versions, and limits."""
    proj = probe_report.get("project", {})
    fonts = probe_report.get("fonts", {})
    comp = compile_report or {}
    lint_sum = (lint_report or {}).get("summary", {})
    pdf_sum = pdf_report or {}

    lines: List[str] = [
        "# Reproducibility & Build Manifest",
        "",
        f"- **Final Delivery Status**: `{final_status}`",
        f"- **Project Mode**: `{proj.get('project_mode', 'unknown')}`",
        f"- **Main TeX**: `{proj.get('main_tex')}`",
        f"- **Template Profile**: `{proj.get('template_profile')}` (documentclass: `{proj.get('documentclass')}`)",
        "",
        "## Toolchain & Environment",
        "",
        f"- **Engine Used**: `{comp.get('engine_used') or proj.get('recommended_engine')}`",
        f"- **Engine Version**: `{comp.get('engine_version') or 'unavailable'}`",
        f"- **Bibliography Backend**: `{comp.get('bib_backend_used') or proj.get('recommended_bib_backend')}`",
        f"- **Font Discovery (`fc-list`)**: `{fonts.get('font_discovery_available', False)}`",
        f"- **Installed CJK Fonts**: {', '.join(fonts.get('installed_cjk_fonts', [])) or 'none detected'}",
        f"- **Recommended CJK Main/Sans**: `{fonts.get('recommended_cjk_main')}` / `{fonts.get('recommended_cjk_sans')}`",
        "",
        "## Project Tree & Packages",
        "",
        f"- **TeX Dependency Order**: {', '.join(proj.get('files', {}).get('tex_dependency_order', [])) or 'none'}",
        f"- **Bib Files**: {', '.join(proj.get('files', {}).get('bib', [])) or 'none'}",
        f"- **Packages Used**: {', '.join(sorted({p['package'] for p in proj.get('packages_used', [])})) or 'none'}",
        "",
        "## Exact Compilation Sequence",
        "",
        f"- **Compile Status**: `{comp.get('status', 'not_run')}` | **Converged**: `{comp.get('converged', False)}` | **Total Passes**: `{comp.get('total_passes', 0)}`",
        f"- **Output PDF SHA-256**: `{comp.get('pdf_sha256') or 'none'}`",
    ]
    for p_info in comp.get("passes", []):
        cmd_str = " ".join(str(x) for x in p_info.get("command", []))
        lines.append(
            f"  - Pass {p_info.get('pass')} (`{p_info.get('tool')}`): `{cmd_str}` -> rc={p_info.get('returncode')} ({p_info.get('duration_sec')}s)"
        )

    lines.extend([
        "",
        "## Verification Summaries",
        "",
        f"- **Static Lint**: errors={lint_sum.get('error', 'n/a')}, warnings={lint_sum.get('warning', 'n/a')}, info={lint_sum.get('info', 'n/a')}",
        f"- **PDF Visual & Geometric Inspection**: passed={pdf_sum.get('passed', 'n/a')}, pages={pdf_sum.get('page_count', 'n/a')}, "
        f"overflows={len(pdf_sum.get('overflow_issues', []))}, glyphs={len(pdf_sum.get('glyph_issues', []))}, "
        f"unresolved_tokens={len(pdf_sum.get('unresolved_token_issues', []))}, blank_pages={len(pdf_sum.get('blank_pages', []))}",
        "",
        "## Unresolved Limits, Gaps & Boundary Conditions",
        "",
    ])
    if uncertainties:
        for u in uncertainties:
            lines.append(f"- {u}")
    else:
        lines.append("- None. All static, compilation, and visual checks passed cleanly.")
    lines.append("")
    return "\n".join(lines)


def package_deliverables(
    project_dir: str | Path,
    output_dir: str | Path,
    snapshot_dir: Optional[str | Path] = None,
    case_json_path: Optional[str | Path] = None,
    probe_report: Optional[Dict[str, Any]] = None,
    lint_report: Optional[Dict[str, Any]] = None,
    compile_report: Optional[Dict[str, Any]] = None,
    pdf_report: Optional[Dict[str, Any]] = None,
    compiled_pdf_path: Optional[str | Path] = None,
    preview_dir: Optional[str | Path] = None,
    change_records: Optional[List[Dict[str, Any]]] = None,
    extra_notes: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Package clean editable LaTeX sources, optional real compiled PDF & PNG previews,
    diff_report.md, reproducibility_manifest.md, and faithful result.json into output_dir.
    """
    proj_root = Path(project_dir).resolve()
    out_root = Path(output_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    snap_root = Path(snapshot_dir).resolve() if snapshot_dir else None

    probe = probe_report or {}
    proj = probe.get("project", {})
    main_tex_rel = proj.get("main_tex")
    case_data = _load_case_json(case_json_path)
    case_id = case_data.get("case_id") or case_data.get("id") or probe.get("case_meta", {}).get("case_id") or "unknown_case"
    raw_contract = case_data.get("output_contract")
    if not isinstance(raw_contract, dict):
        raw_contract = {}

    deliverables: List[Dict[str, Any]] = []
    copied_rel_set: Set[str] = set()

    # 1. Copy clean editable source tree & image assets (filtering build temp junk)
    for fp in sorted(proj_root.rglob("*")):
        if not fp.is_file():
            continue
        rel = fp.relative_to(proj_root)
        if _should_skip_rel(rel.parts) or _is_temp_junk(fp):
            continue
        ext = fp.suffix.lower()
        # Avoid accidentally copying an unrelated stale root PDF when compiled_pdf_path is managed separately,
        # unless it is inside an asset subdir (e.g. figures/*.pdf) or referenced as an image.
        is_image_pdf = (ext == ".pdf" and (len(rel.parts) > 1 or rel.as_posix() in proj.get("referenced_figures", [])))
        if ext in EDITABLE_SOURCE_EXTS or ext in DRAFT_SOURCE_EXTS or (ext in IMAGE_EXTENSIONS and (ext != ".pdf" or is_image_pdf)):
            dest = out_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if fp != dest:
                shutil.copy2(fp, dest)
            rel_s = rel.as_posix()
            copied_rel_set.add(rel_s)
            deliverables.append({
                "path": rel_s,
                "type": "editable_source" if ext in EDITABLE_SOURCE_EXTS else ("draft_source" if ext in DRAFT_SOURCE_EXTS else "asset"),
                "bytes": dest.stat().st_size,
                "sha256": _sha256_file(dest),
            })

    # 2. Copy real compiled PDF if it genuinely exists
    final_pdf_rel: Optional[str] = None
    pdf_src: Optional[Path] = None
    if compiled_pdf_path and Path(compiled_pdf_path).is_file():
        pdf_src = Path(compiled_pdf_path).resolve()
    elif compile_report and compile_report.get("pdf_path") and Path(compile_report["pdf_path"]).is_file():
        pdf_src = Path(compile_report["pdf_path"]).resolve()

    if pdf_src is not None and pdf_src.stat().st_size > 0:
        if main_tex_rel:
            dest_pdf_rel = Path(main_tex_rel).with_suffix(".pdf")
        else:
            dest_pdf_rel = Path(pdf_src.name)
        dest_pdf = out_root / dest_pdf_rel
        dest_pdf.parent.mkdir(parents=True, exist_ok=True)
        if pdf_src != dest_pdf:
            shutil.copy2(pdf_src, dest_pdf)
        final_pdf_rel = dest_pdf_rel.as_posix()
        deliverables.append({
            "path": final_pdf_rel,
            "type": "compiled_pdf",
            "bytes": dest_pdf.stat().st_size,
            "sha256": _sha256_file(dest_pdf),
        })

    # 3. Copy real rendered PNG previews if present
    preview_rel_paths: List[str] = []
    preview_candidates: List[Path] = []
    if preview_dir and Path(preview_dir).is_dir():
        preview_candidates = sorted(Path(preview_dir).glob("*.png"))
    elif pdf_report and pdf_report.get("preview_images"):
        preview_candidates = [Path(item["path"]) for item in pdf_report["preview_images"] if Path(item["path"]).is_file()]

    if preview_candidates:
        out_prev_dir = out_root / "previews"
        out_prev_dir.mkdir(parents=True, exist_ok=True)
        for p_img in preview_candidates:
            if not p_img.is_file() or p_img.stat().st_size == 0:
                continue
            dest_png = out_prev_dir / p_img.name
            if p_img.resolve() != dest_png.resolve():
                shutil.copy2(p_img, dest_png)
            rel_png = f"previews/{p_img.name}"
            preview_rel_paths.append(rel_png)
            deliverables.append({
                "path": rel_png,
                "type": "pdf_preview_png",
                "bytes": dest_png.stat().st_size,
                "sha256": _sha256_file(dest_png),
            })

    # 4. Extract % [AUTHOR_CONFIRM: ...] and assess honest status + uncertainties
    author_confirm_items = _extract_author_confirm_items(proj_root)
    uncertainties: List[str] = []

    has_tex_source = any(d["path"].endswith(".tex") for d in deliverables)
    if not has_tex_source:
        uncertainties.append("No editable .tex output file present in deliverables.")

    if lint_report is None:
        uncertainties.append("Final static lint check was not executed.")
    else:
        err_cnt = lint_report.get("summary", {}).get("error", 0)
        if err_cnt > 0:
            uncertainties.append(f"Static linter detected {err_cnt} unresolved error(s).")

    comp_status = (compile_report or {}).get("status", "not_run")
    compiled_ok = bool((compile_report or {}).get("compiled"))
    if compile_report is None:
        if final_pdf_rel is None:
            uncertainties.append("LaTeX compilation was not run and no compiled PDF was produced.")
    elif not compiled_ok:
        if comp_status == "compiler_unavailable":
            uncertainties.append(
                f"TeX compiler '{compile_report.get('missing_tool')}' unavailable in runtime; delivered verified editable sources without compiled PDF."
            )
        else:
            diag = compile_report.get("diagnostics") or {}
            uncertainties.append(
                f"Compilation failed (status={comp_status}, root_causes={diag.get('root_cause_count', 'unknown')})."
            )

    if final_pdf_rel is not None:
        if pdf_report is None:
            uncertainties.append("Compiled PDF was produced, but geometric/visual PDF inspection was not run.")
        elif not pdf_report.get("passed"):
            uncertainties.append(
                "PDF visual/geometric inspection failed ("
                f"overflows={len(pdf_report.get('overflow_issues', []))}, "
                f"glyphs={len(pdf_report.get('glyph_issues', []))}, "
                f"unresolved={len(pdf_report.get('unresolved_token_issues', []))}, "
                f"blank_pages={len(pdf_report.get('blank_pages', []))}, "
                f"page_limits={len(pdf_report.get('page_limit_issues', []))})."
            )
    elif pdf_report is not None and not pdf_report.get("passed"):
        uncertainties.append("PDF visual/geometric inspection reported unresolved defects.")

    missing_pkgs = proj.get("missing_files", {}).get("packages", [])
    if missing_pkgs:
        pkg_names = ", ".join(m.get("name", "?") for m in missing_pkgs)
        uncertainties.append(f"Missing TeX package(s) detected by kpsewhich: {pkg_names}.")

    if author_confirm_items:
        uncertainties.append(f"{len(author_confirm_items)} item(s) marked with % [AUTHOR_CONFIRM: ...] require human confirmation.")

    if extra_notes:
        for note in extra_notes:
            if note and note.strip():
                uncertainties.append(note.strip())

    # Honest status determination: strict conditions for "completed"
    is_completed = (
        has_tex_source
        and lint_report is not None
        and lint_report.get("summary", {}).get("error", 1) == 0
        and not missing_pkgs
        and compiled_ok
        and final_pdf_rel is not None
        and pdf_report is not None
        and bool(pdf_report.get("passed"))
        and len(author_confirm_items) == 0
        and not (extra_notes and any(n.strip() for n in extra_notes))
    )
    final_status = "completed" if is_completed else "partial"

    # 5. Generate diff_report.md and reproducibility_manifest.md
    changes_list = list(change_records or [])
    diff_md, diff_meta = _generate_diff_report(proj_root, snap_root, changes_list, author_confirm_items)
    diff_path = out_root / "diff_report.md"
    _write_utf8_lf(diff_path, diff_md)
    deliverables.append({
        "path": "diff_report.md",
        "type": "diff_report",
        "bytes": diff_path.stat().st_size,
        "sha256": _sha256_file(diff_path),
    })

    manifest_md = _generate_reproducibility_manifest(probe, lint_report, compile_report, pdf_report, uncertainties, final_status)
    manifest_path = out_root / "reproducibility_manifest.md"
    _write_utf8_lf(manifest_path, manifest_md)
    deliverables.append({
        "path": "reproducibility_manifest.md",
        "type": "reproducibility_manifest",
        "bytes": manifest_path.stat().st_size,
        "sha256": _sha256_file(manifest_path),
    })

    # 6. Collect sources & backfill output_contract
    sources_list: List[Dict[str, Any]] = []
    if snap_root and (snap_root / "snapshot_manifest.json").is_file():
        try:
            sm = json.loads((snap_root / "snapshot_manifest.json").read_text(encoding="utf-8"))
            for item in sm.get("text_files", []) + sm.get("binary_files", []):
                sources_list.append({"path": item["path"], "sha256": item["sha256"], "origin": "original_input"})
        except (OSError, json.JSONDecodeError):
            pass

    fonts = probe.get("fonts", {})
    used_engine = (compile_report or {}).get("engine_used") or proj.get("recommended_engine")
    used_passes = (compile_report or {}).get("total_passes", 0)
    cjk_fonts = fonts.get("installed_cjk_fonts", [])
    contract_ctx = {
        "case_id": case_id,
        "status": final_status,
        "project_mode": proj.get("project_mode", "existing_latex"),
        "main_tex": main_tex_rel,
        "deliverables": deliverables,
        "compiled_pdf": final_pdf_rel,
        "preview_images": preview_rel_paths,
        "engine_used": used_engine,
        "engine": used_engine,
        "total_passes": used_passes,
        "cjk_fonts": cjk_fonts,
        "sources": sources_list,
        "change_records": changes_list if changes_list else [diff_meta["summary_line"]],
        "diff_summary": diff_meta["summary_line"],
        "author_confirm_items": author_confirm_items,
        "uncertainties": uncertainties,
        "reproducibility_manifest_path": "reproducibility_manifest.md",
    }
    filled_contract = _backfill_output_contract(raw_contract, contract_ctx)

    result_obj = {
        "schema_version": "latex-result/v1",
        "case_id": case_id,
        "status": final_status,
        "project_mode": proj.get("project_mode", "existing_latex"),
        "main_tex": main_tex_rel,
        "deliverables": deliverables,
        "compilation_summary": {
            "compiled": compiled_ok,
            "status": comp_status,
            "engine_used": (compile_report or {}).get("engine_used") or proj.get("recommended_engine"),
            "engine_version": (compile_report or {}).get("engine_version"),
            "bib_backend_used": (compile_report or {}).get("bib_backend_used") or proj.get("recommended_bib_backend"),
            "converged": bool((compile_report or {}).get("converged", False)),
            "total_passes": (compile_report or {}).get("total_passes", 0),
            "pdf_path": final_pdf_rel,
            "pdf_sha256": (compile_report or {}).get("pdf_sha256"),
        },
        "lint_summary": (lint_report or {}).get("summary", {"status": "not_run"}),
        "pdf_inspection_summary": {
            "passed": (pdf_report or {}).get("passed"),
            "page_count": (pdf_report or {}).get("page_count"),
            "overflow_count": len((pdf_report or {}).get("overflow_issues", [])),
            "glyph_issue_count": len((pdf_report or {}).get("glyph_issues", [])),
            "unresolved_token_count": len((pdf_report or {}).get("unresolved_token_issues", [])),
            "blank_page_count": len((pdf_report or {}).get("blank_pages", [])),
            "preview_images": preview_rel_paths,
        },
        "sources": sources_list,
        "change_records": changes_list if changes_list else [{"summary": diff_meta["summary_line"], "created_files": diff_meta["created_files"]}],
        "author_confirm_items": author_confirm_items,
        "uncertainties": uncertainties,
        "output_contract": filled_contract,
    }
    res_path = out_root / "result.json"
    _write_utf8_lf(res_path, json.dumps(result_obj, ensure_ascii=False, indent=2) + "\n")
    return result_obj
