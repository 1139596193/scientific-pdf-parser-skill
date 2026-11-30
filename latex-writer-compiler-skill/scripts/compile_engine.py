#!/usr/bin/env python3
"""Multi-pass LaTeX compile engine and TeX file-stack log surgeon."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from _latex_common import load_latex_rules, read_text_safe
    from env_prober import probe_environment_and_project
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _latex_common import load_latex_rules, read_text_safe
    from env_prober import probe_environment_and_project


TEX_FILE_EXT_RE = re.compile(
    r"^(?:\./|\.\./|/|[A-Za-z]:[/\\])?[^\s()\"']+\.(?:tex|sty|cls|clo|def|cfg|fd|ldf|bbl|aux|toc|out|ind|gls)$",
    re.IGNORECASE,
)


def _normalize_log_path(raw_path: str, main_tex: str) -> str:
    """Normalize a TeX log path such as ./sections/sec2.tex to sections/sec2.tex."""
    p = raw_path.strip().strip('"').replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p or main_tex


def _unwrap_tex_log(log_text: str) -> str:
    """
    Rejoin lines forced-wrapped at TeX Live's 79-column boundary (max_print_line=79)
    so split subfile paths and multi-line warnings parse accurately.
    """
    raw_lines = log_text.splitlines()
    if not raw_lines:
        return log_text

    diagnostic_start_re = re.compile(
        r"^(?:!|l\.\d+|Overfull\s+\\|Underfull\s+\\|LaTeX\s+Warning:|Package\s+\S+\s+Warning:|Class\s+\S+\s+Warning:|Runaway\s+argument\?|[^\s:]+\.(?:tex|sty|cls):\d+:)"
    )
    out: List[str] = []
    i = 0
    n = len(raw_lines)
    while i < n:
        cur = raw_lines[i]
        # Stitch 79-char (78-80) wrapped lines when next line is a non-diagnostic continuation
        while (
            i + 1 < n
            and 77 <= len(cur) <= 81
            and not cur.rstrip().endswith((".", ")", ":"))
            and raw_lines[i + 1]
            and not diagnostic_start_re.match(raw_lines[i + 1].lstrip())
        ):
            i += 1
            cur = cur + raw_lines[i]
        out.append(cur)
        i += 1
    return "\n".join(out)


def _build_line_file_map(log_text: str, main_tex: str) -> List[str]:
    """
    Track TeX log parenthesis file stack line by line.
    Distinguishes real file opens '(./sec2.tex' from non-file parens '(12.5pt too wide)'.
    """
    lines = log_text.splitlines()
    file_stack: List[str] = [_normalize_log_path(main_tex, main_tex)]
    paren_stack: List[Tuple[str, Optional[str]]] = []
    line_owner: List[str] = []

    for ln in lines:
        # Record active file before processing line endings (Wait: error on a line belongs to file active at start or opened on that line)
        idx = 0
        n = len(ln)
        while idx < n:
            ch = ln[idx]
            if ch == "(":
                rest = ln[idx + 1 :].lstrip()
                token = ""
                if rest.startswith('"'):
                    end_q = rest.find('"', 1)
                    if end_q != -1:
                        token = rest[1:end_q]
                else:
                    m_tok = re.match(r"^([^\s()]+)", rest)
                    if m_tok:
                        token = m_tok.group(1)

                if token and TEX_FILE_EXT_RE.match(token):
                    norm = _normalize_log_path(token, main_tex)
                    file_stack.append(norm)
                    paren_stack.append(("file", norm))
                else:
                    paren_stack.append(("other", None))
            elif ch == ")":
                if paren_stack:
                    kind, _ = paren_stack.pop()
                    if kind == "file" and len(file_stack) > 1:
                        file_stack.pop()
            idx += 1

        line_owner.append(file_stack[-1])

    return line_owner


def _classify_message(
    msg: str,
    rules: Dict[str, Any],
) -> Dict[str, Any]:
    """Classify a TeX error or warning against log_error_taxonomy."""
    for entry in rules.get("log_error_taxonomy", []):
        pat = entry.get("pattern", "")
        if not pat:
            continue
        m = re.search(pat, msg, re.IGNORECASE)
        if m:
            captured = [g for g in m.groups() if g]
            return {
                "category": entry["category"],
                "severity": entry.get("severity", "error"),
                "is_cascade_candidate": bool(entry.get("is_cascade_candidate", False)),
                "can_trigger_cascade": bool(entry.get("can_trigger_cascade", False)),
                "root_cause_hint": entry.get("root_cause_hint", ""),
                "fix_strategy": entry.get("fix_strategy", ""),
                "captured": captured,
            }
    return {
        "category": "other_tex_issue",
        "severity": "error",
        "is_cascade_candidate": False,
        "can_trigger_cascade": False,
        "root_cause_hint": "Unclassified TeX diagnostic message.",
        "fix_strategy": "Inspect the reported file, line number, and surrounding TeX context.",
        "captured": [],
    }


def _parse_blg_log(blg_text: str, rules: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Parse BibTeX or Biber .blg log lines into structured diagnostics."""
    findings: List[Dict[str, Any]] = []
    if not blg_text.strip():
        return findings

    patterns = [
        (r"I found no \\citation commands", "bibtex_no_citations", "warning", "No \\cite commands found in .aux."),
        (r"I couldn't open database file\s+(.+)", "bibtex_missing_db", "error", "BibTeX could not open the .bib database file."),
        (r"Repeated entry---line\s+(\d+)\s+of file\s+(.+)", "bibtex_duplicate_entry", "error", "Duplicate BibTeX entry in .bib file."),
        (r"Warning--empty\s+(\w+)\s+in\s+(\S+)", "bibtex_empty_field", "warning", "BibTeX entry is missing a recommended/required field."),
        (r"Warning--I didn't find a database entry for\s+\"([^\"]+)\"", "bibtex_missing_entry", "error", "Cited key not found in .bib database."),
        (r"ERROR\s*-\s*(.+)", "biber_error", "error", "Biber reported a fatal bibliography error."),
        (r"WARN\s*-\s*I didn't find a database entry for\s+'([^']+)'", "biber_missing_entry", "error", "Biber could not find cited entry in .bib."),
    ]
    for idx, ln in enumerate(blg_text.splitlines(), 1):
        s = ln.strip()
        if not s:
            continue
        for pat, subtype, sev, hint in patterns:
            m = re.search(pat, s)
            if m:
                findings.append({
                    "log_source": "blg",
                    "log_line": idx,
                    "category": "bibtex_biber_errors",
                    "subtype": subtype,
                    "severity": sev,
                    "message": s,
                    "captured": list(m.groups()),
                    "fix_strategy": hint,
                })
                break
    return findings


def parse_tex_logs(
    log_text: str,
    blg_text: str = "",
    main_tex: str = "main.tex",
    probe_report: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Parse TeX .log and optional .blg into file-attributed, cascade-deduplicated diagnostics.
    Safe to call standalone without any local TeX compiler installed.
    """
    rules = load_latex_rules()
    unwrapped_log = _unwrap_tex_log(log_text)
    lines = unwrapped_log.splitlines()
    line_owner = _build_line_file_map(unwrapped_log, main_tex)

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    overfull_boxes: List[Dict[str, Any]] = []
    missing_assets: Dict[str, List[Dict[str, Any]]] = {
        "packages": [],
        "classes": [],
        "fonts": [],
        "figures": [],
        "unresolved_refs_cites": [],
    }
    rerun_required = False

    font_info = (probe_report or {}).get("fonts", {})
    installed_cjk = font_info.get("installed_cjk_fonts", [])
    fallback_cjk = rules.get("cjk_font_fallback_chains", {})
    default_cjk_suggestions = installed_cjk[:3] or fallback_cjk.get("linux_texlive", {}).get("serif", [])[:3]

    i = 0
    n = len(lines)
    err_seq = 0
    seen_file_line_err: set[Tuple[str, Optional[int], str]] = set()

    while i < n:
        ln = lines[i]
        owner = line_owner[i]

        # Format A: -file-line-error style: ./sections/sec2.tex:42: Undefined control sequence.
        m_fle = re.match(r"^([^\s:]+\.(?:tex|sty|cls)):(\d+):\s*(.+)$", ln.strip())
        if m_fle:
            err_file = _normalize_log_path(m_fle.group(1), main_tex)
            err_line = int(m_fle.group(2))
            err_msg = m_fle.group(3).strip()
            block = [ln]
            j = i + 1
            while j < min(i + 5, n) and not lines[j].startswith("!") and lines[j].strip():
                block.append(lines[j])
                j += 1
            cls_info = _classify_message("! " + err_msg + "\n" + "\n".join(block[1:]), rules)
            sig = (err_file, err_line, err_msg)
            if sig not in seen_file_line_err:
                seen_file_line_err.add(sig)
                err_seq += 1
                err_obj = _build_error_entry(
                    f"err_{err_seq:03d}", err_file, err_line, err_msg, "", cls_info, default_cjk_suggestions
                )
                errors.append(err_obj)
                _collect_missing_asset(err_obj, missing_assets)
            i = j
            continue

        # Format B: Classic TeX '! ...' error block
        if ln.startswith("!"):
            err_msg = ln.strip()
            block_lines = [ln]
            src_line: Optional[int] = None
            src_snippet = ""
            j = i + 1
            while j < min(i + 12, n):
                nxt = lines[j]
                if nxt.startswith("!"):
                    break
                if re.match(r"^(?:Overfull|Underfull)\s+\\", nxt):
                    break
                if re.match(r"^(?:LaTeX|Package\s+\S+|Class\s+\S+)\s+Warning:", nxt):
                    break
                if nxt.strip() == ")" or re.match(r"^\(\s*\./", nxt):
                    break
                if src_line is not None and not nxt.strip():
                    break
                block_lines.append(nxt)
                m_line = re.match(r"^l\.(\d+)\s*(.*)$", nxt)
                if m_line and src_line is None:
                    src_line = int(m_line.group(1))
                    src_snippet = m_line.group(2).strip()
                    j += 1
                    break
                j += 1

            combined_block = "\n".join(block_lines)
            cls_info = _classify_message(combined_block, rules)
            sig = (owner, src_line, err_msg)
            if sig not in seen_file_line_err:
                seen_file_line_err.add(sig)
                err_seq += 1
                err_obj = _build_error_entry(
                    f"err_{err_seq:03d}", owner, src_line, err_msg, src_snippet, cls_info, default_cjk_suggestions
                )
                errors.append(err_obj)
                _collect_missing_asset(err_obj, missing_assets)
            i = j
            continue

        # Runaway argument? (sometimes appears right before !)
        if ln.startswith("Runaway argument?"):
            block_lines = [ln]
            j = i + 1
            while j < min(i + 4, n) and not lines[j].startswith("!"):
                block_lines.append(lines[j])
                j += 1
            cls_info = _classify_message("\n".join(block_lines), rules)
            err_seq += 1
            errors.append(_build_error_entry(
                f"err_{err_seq:03d}", owner, None, ln.strip(), "", cls_info, default_cjk_suggestions
            ))
            i = j
            continue

        # Overfull \hbox / \vbox
        m_ov = re.search(r"Overfull \\(hbox|vbox)\s+\(([0-9.]+)pt too (?:wide|high)\)(.*)", ln)
        if m_ov:
            box_type = m_ov.group(1)
            pt_val = float(m_ov.group(2))
            rest = m_ov.group(3).strip()
            m_lines = re.search(r"at lines?\s+(\d+(?:--\d+)?)", rest)
            line_range = m_lines.group(1) if m_lines else None
            ov_entry = {
                "file": owner,
                "box_type": box_type,
                "overflow_pt": pt_val,
                "line_range": line_range,
                "message": ln.strip(),
                "fix_strategy": "Wrap wide equation/text, adjust column widths (tabularx/p{}), or fix URL breaks without using \\resizebox.",
            }
            overfull_boxes.append(ov_entry)
            warnings.append({
                "file": owner,
                "line_range": line_range,
                "category": "overfull_hbox_vbox",
                "severity": "warning",
                "message": ln.strip(),
                "overflow_pt": pt_val,
            })
            i += 1
            continue

        # LaTeX / Package / Class warnings & rerun triggers
        if re.search(r"^(?:LaTeX|Package\s+\S+|Class\s+\S+)\s+Warning:", ln):
            msg_full = ln.strip()
            if i + 1 < n and lines[i + 1].startswith("("):
                msg_full += " " + lines[i + 1].strip()
            cls_info = _classify_message(msg_full, rules)
            if cls_info["category"] == "rerun_needed":
                rerun_required = True
            w_entry = {
                "file": owner,
                "category": cls_info["category"],
                "severity": cls_info["severity"],
                "message": msg_full,
                "fix_strategy": cls_info["fix_strategy"],
            }
            warnings.append(w_entry)
            if cls_info["category"] == "undefined_citation_or_ref":
                missing_assets["unresolved_refs_cites"].append({
                    "file": owner,
                    "message": msg_full,
                    "keys": cls_info["captured"],
                })
            i += 1
            continue

        # Standalone rerun hint lines
        if re.search(r"Please \(re\)run Biber|Rerun to get cross-references right", ln, re.IGNORECASE):
            rerun_required = True
            warnings.append({
                "file": owner,
                "category": "rerun_needed",
                "severity": "info",
                "message": ln.strip(),
                "fix_strategy": "Run another TeX/Biber pass for convergence.",
            })

        i += 1

    # Root-cause vs cascade deduplication across extracted errors
    _mark_cascades(errors)

    # Parse .blg bibliography log
    blg_diagnostics = _parse_blg_log(blg_text, rules)

    # Sort overfull boxes descending by pt
    overfull_boxes.sort(key=lambda x: x["overflow_pt"], reverse=True)

    root_causes = [e for e in errors if e["is_root_cause"]]
    cascaded = [e for e in errors if not e["is_root_cause"]]

    return {
        "schema_version": "tex-log-diagnosis/v1",
        "main_tex": main_tex,
        "error_count_total": len(errors),
        "root_cause_count": len(root_causes),
        "cascaded_error_count": len(cascaded),
        "warning_count": len(warnings),
        "overfull_count": len(overfull_boxes),
        "rerun_required": rerun_required,
        "errors": errors,
        "root_causes": root_causes,
        "cascaded_errors": cascaded,
        "overfull_boxes": overfull_boxes,
        "warnings": warnings,
        "blg_diagnostics": blg_diagnostics,
        "missing_assets": missing_assets,
    }


def _build_error_entry(
    err_id: str,
    file: str,
    line: Optional[int],
    message: str,
    snippet: str,
    cls_info: Dict[str, Any],
    fallback_cjk_fonts: List[str],
) -> Dict[str, Any]:
    entry: Dict[str, Any] = {
        "id": err_id,
        "file": file,
        "line": line,
        "category": cls_info["category"],
        "severity": "error",
        "message": message,
        "code_context": snippet,
        "is_cascade_candidate": cls_info["is_cascade_candidate"],
        "can_trigger_cascade": cls_info["can_trigger_cascade"],
        "is_root_cause": True,
        "cascaded_from": None,
        "root_cause_hint": cls_info["root_cause_hint"],
        "fix_strategy": cls_info["fix_strategy"],
        "captured": cls_info["captured"],
    }
    if cls_info["category"] == "missing_font" and fallback_cjk_fonts:
        entry["recommended_fallback_fonts"] = fallback_cjk_fonts
        entry["fix_strategy"] += f" Available/fallback CJK fonts: {', '.join(fallback_cjk_fonts)}."
    return entry


def _collect_missing_asset(err_obj: Dict[str, Any], missing_assets: Dict[str, List[Dict[str, Any]]]) -> None:
    cat = err_obj["category"]
    item = {"file": err_obj["file"], "line": err_obj["line"], "message": err_obj["message"], "captured": err_obj["captured"]}
    if cat == "missing_package":
        missing_assets["packages"].append(item)
    elif cat == "missing_class":
        missing_assets["classes"].append(item)
    elif cat == "missing_font":
        missing_assets["fonts"].append(item)
    elif cat == "missing_figure":
        missing_assets["figures"].append(item)


def _mark_cascades(errors: List[Dict[str, Any]]) -> None:
    """
    Identify true root causes and fold downstream cascaded errors.
    - missing_package / missing_class / missing_font can cascade into undefined_control_sequence.
    - structural/math/runaway root errors in the same file within 25 lines cascade into follow-up errors.
    - emergency_stop always cascades from the first root error.
    """
    active_global_trigger: Optional[Dict[str, Any]] = None
    last_trigger_by_file: Dict[str, Dict[str, Any]] = {}

    for err in errors:
        cat = err["category"]
        f = err["file"]
        ln = err["line"]

        if cat == "emergency_stop":
            parent = last_trigger_by_file.get(f) or active_global_trigger or (errors[0] if errors and errors[0] is not err else None)
            if parent:
                err["is_root_cause"] = False
                err["cascaded_from"] = parent["id"]
                continue

        if err["is_cascade_candidate"]:
            # 1. Check same-file recent root trigger
            prev = last_trigger_by_file.get(f)
            if prev is not None:
                prev_line = prev["line"]
                same_region = (
                    prev_line is None
                    or ln is None
                    or 0 <= (ln - prev_line) <= 25
                )
                is_pkg_class_font = prev["category"] in ("missing_package", "missing_class", "missing_font")
                if (is_pkg_class_font and cat in ("undefined_control_sequence", "runaway_argument")) or (
                    not is_pkg_class_font and same_region
                ):
                    err["is_root_cause"] = False
                    err["cascaded_from"] = prev["id"]
                    continue

            # 2. Check project-wide missing package/class/font trigger causing undefined control sequences
            if active_global_trigger is not None and cat in ("undefined_control_sequence", "runaway_argument"):
                err["is_root_cause"] = False
                err["cascaded_from"] = active_global_trigger["id"]
                continue

        # Otherwise this error is itself a root cause
        err["is_root_cause"] = True
        err["cascaded_from"] = None
        if err["can_trigger_cascade"]:
            last_trigger_by_file[f] = err
            if cat in ("missing_package", "missing_class", "missing_font"):
                active_global_trigger = err


def _sha256_file(path: Path) -> Optional[str]:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _mirror_project_to_build_dir(project_path: Path, build_dir: Path) -> None:
    """
    Mirror project source files into isolated build_dir so TeX runs with cwd=build_dir
    and relative paths only (bypassing TeX Live openout_any=p external-dir restrictions
    while leaving project_dir clean).
    """
    skip_dirs = {".git", "__pycache__", "orig_snapshot", "previews", "build"}
    skip_exts = {".aux", ".log", ".fls", ".fdb_latexmk", ".bbl", ".blg", ".bcf", ".run.xml", ".out", ".toc"}
    if build_dir == project_path:
        return
    build_dir.mkdir(parents=True, exist_ok=True)
    for src in sorted(project_path.rglob("*")):
        if not src.is_file():
            continue
        # Never recurse if build_dir sits inside project_path
        try:
            src.relative_to(build_dir)
            continue
        except ValueError:
            pass
        rel = src.relative_to(project_path)
        if any(part in skip_dirs for part in rel.parts) or src.suffix.lower() in skip_exts:
            continue
        dest = build_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.is_file() or src.stat().st_mtime > dest.stat().st_mtime or src.stat().st_size != dest.stat().st_size:
            shutil.copy2(src, dest)


def compile_latex_project(
    project_dir: str | Path,
    main_tex: Optional[str] = None,
    engine: str = "auto",
    bib_backend: str = "auto",
    max_passes: int = 4,
    timeout_per_pass: int = 90,
    work_build_dir: Optional[str | Path] = None,
    probe_report: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Compile a LaTeX project with multi-pass convergence and structured diagnostics.
    Honestly reports compiler_unavailable if no local/container TeX compiler is installed.
    """
    project_path = Path(project_dir).resolve()
    probe = probe_report or probe_environment_and_project(project_path, main_tex=main_tex)
    proj = probe["project"]
    toolchain = probe["toolchain"]

    target_tex_rel = main_tex or proj.get("main_tex")
    if not target_tex_rel:
        return {
            "schema_version": "compile-report/v1",
            "compiled": False,
            "status": "no_main_tex",
            "missing_tool": None,
            "engine_used": None,
            "bib_backend_used": None,
            "converged": False,
            "total_passes": 0,
            "passes": [],
            "pdf_path": None,
            "pdf_sha256": None,
            "diagnostics": None,
        }

    selected_engine = proj["recommended_engine"] if engine == "auto" else engine
    selected_bib = proj["recommended_bib_backend"] if bib_backend == "auto" else bib_backend

    # Standard TeX Live engines take precedence; fall back to tectonic only when no standard engine exists
    std_available = any(toolchain.get(e, {}).get("available") for e in ("xelatex", "lualatex", "pdflatex"))
    if engine == "auto" and not toolchain.get(selected_engine, {}).get("available"):
        if not std_available and toolchain.get("tectonic", {}).get("available"):
            selected_engine = "tectonic"

    engine_info = toolchain.get(selected_engine, {"available": False})
    if not engine_info.get("available"):
        # Fallback check: if recommended was pdflatex/xelatex, report the exact missing tool honestly
        existing_logs = {}
        stem = Path(target_tex_rel).stem
        log_cand = project_path / f"{stem}.log"
        blg_cand = project_path / f"{stem}.blg"
        if log_cand.is_file():
            log_txt, _ = read_text_safe(log_cand)
            blg_txt = read_text_safe(blg_cand)[0] if blg_cand.is_file() else ""
            existing_logs = parse_tex_logs(log_txt, blg_txt, main_tex=target_tex_rel, probe_report=probe)

        return {
            "schema_version": "compile-report/v1",
            "compiled": False,
            "status": "compiler_unavailable",
            "missing_tool": selected_engine,
            "engine_used": selected_engine,
            "engine_version": None,
            "bib_backend_used": selected_bib,
            "converged": False,
            "total_passes": 0,
            "passes": [],
            "pdf_path": None,
            "pdf_sha256": None,
            "diagnostics": existing_logs or None,
            "note": f"Requested TeX engine '{selected_engine}' is not installed in PATH; cannot compile PDF.",
        }

    main_path = (project_path / target_tex_rel).resolve()
    out_dir = Path(work_build_dir).resolve() if work_build_dir else main_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    if out_dir != main_path.parent:
        _mirror_project_to_build_dir(project_path, out_dir)
    compile_cwd = out_dir
    rel_main_for_tex = Path(target_tex_rel).as_posix()
    main_in_build = (out_dir / rel_main_for_tex).resolve()
    if not main_in_build.is_file():
        rel_main_for_tex = main_path.name
    stem = main_path.stem

    passes: List[Dict[str, Any]] = []
    engine_exe = engine_info["path"]
    engine_ver = engine_info.get("version")

    if selected_engine == "tectonic":
        cmd = [engine_exe, "-X", "compile", rel_main_for_tex, "--outdir", ".", "--keep-logs"]
        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(compile_cwd),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_per_pass,
                check=False,
            )
            rc = proc.returncode
            tec_out = (proc.stdout or "") + "\n" + (proc.stderr or "")
        except subprocess.TimeoutExpired:
            rc = -1
            tec_out = ""
        dt = round(time.monotonic() - t0, 3)
        passes.append({"pass": 1, "tool": "tectonic", "command": cmd, "returncode": rc, "duration_sec": dt})
        log_path = out_dir / f"{stem}.log"
        blg_path = out_dir / f"{stem}.blg"
        log_txt = read_text_safe(log_path)[0] if log_path.is_file() else tec_out
        blg_txt = read_text_safe(blg_path)[0] if blg_path.is_file() else ""
        diagnostics = parse_tex_logs(log_txt, blg_txt, main_tex=target_tex_rel, probe_report=probe)
        pdf_candidate = out_dir / f"{stem}.pdf"
        pdf_exists = pdf_candidate.is_file() and pdf_candidate.stat().st_size > 0
        compiled_ok = pdf_exists and rc == 0
        return {
            "schema_version": "compile-report/v1",
            "compiled": compiled_ok,
            "status": "compiled_ok" if compiled_ok else "compile_failed",
            "missing_tool": None,
            "engine_used": "tectonic",
            "engine_version": engine_ver,
            "bib_backend_used": "tectonic_builtin",
            "converged": compiled_ok,
            "total_passes": 1,
            "passes": passes,
            "pdf_path": str(pdf_candidate) if pdf_exists else None,
            "pdf_sha256": _sha256_file(pdf_candidate) if pdf_exists else None,
            "diagnostics": diagnostics,
        }

    def run_engine_pass(pass_idx: int, halt_on_error: bool) -> Tuple[int, float, List[str]]:
        flags = ["-file-line-error", "-interaction=nonstopmode"]
        if halt_on_error:
            flags.append("-halt-on-error")
        cmd = [engine_exe, *flags, rel_main_for_tex]
        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(compile_cwd),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_per_pass,
                check=False,
            )
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            rc = -1
        dt = round(time.monotonic() - t0, 3)
        passes.append({"pass": pass_idx, "tool": selected_engine, "command": cmd, "returncode": rc, "duration_sec": dt})
        return rc, dt, cmd

    # Pass 1 (collect multiple errors cleanly without -halt-on-error)
    rc1, _, _ = run_engine_pass(1, halt_on_error=False)

    # Auto-detect biber vs bibtex from Pass 1 .bcf / .aux outputs
    bcf_file = out_dir / f"{stem}.bcf"
    aux_file = out_dir / f"{stem}.aux"
    bbl_file = out_dir / f"{stem}.bbl"
    if bcf_file.is_file() and selected_bib != "biber" and toolchain.get("biber", {}).get("available"):
        selected_bib = "biber"
    elif aux_file.is_file() and selected_bib == "none":
        aux_txt = read_text_safe(aux_file)[0]
        if "\\bibdata{" in aux_txt or "\\citation{" in aux_txt:
            selected_bib = "bibtex"

    if selected_bib in ("bibtex", "biber"):
        bib_info = toolchain.get(selected_bib, {"available": False})
        if bib_info.get("available"):
            should_run_bib = (selected_bib == "biber" and bcf_file.is_file()) or (
                selected_bib == "bibtex" and aux_file.is_file()
            )
            if should_run_bib:
                bib_cmd = [bib_info["path"], stem]
                t0 = time.monotonic()
                try:
                    bproc = subprocess.run(
                        bib_cmd,
                        cwd=str(out_dir),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=timeout_per_pass,
                        check=False,
                    )
                    brc = bproc.returncode
                except subprocess.TimeoutExpired:
                    brc = -1
                passes.append({
                    "pass": len(passes) + 1,
                    "tool": selected_bib,
                    "command": bib_cmd,
                    "returncode": brc,
                    "duration_sec": round(time.monotonic() - t0, 3),
                })

    # Subsequent passes until convergence (.aux and .bbl stable + no rerun warning) or max_passes
    prev_aux_hash = _sha256_file(aux_file)
    prev_bbl_hash = _sha256_file(bbl_file)
    converged = False
    diagnostics: Dict[str, Any] = {}

    tex_passes_done = 1
    while tex_passes_done < max_passes:
        log_path = out_dir / f"{stem}.log"
        blg_path = out_dir / f"{stem}.blg"
        log_txt = read_text_safe(log_path)[0] if log_path.is_file() else ""
        blg_txt = read_text_safe(blg_path)[0] if blg_path.is_file() else ""
        diagnostics = parse_tex_logs(log_txt, blg_txt, main_tex=target_tex_rel, probe_report=probe)

        need_bib_followup = selected_bib != "none" and tex_passes_done == 1
        if tex_passes_done >= 2 and not diagnostics["rerun_required"] and rc1 == 0:
            converged = True
            break
        if rc1 != 0 and not need_bib_followup and diagnostics.get("error_count_total", 0) > 0:
            break

        tex_passes_done += 1
        rc_next, _, _ = run_engine_pass(len(passes) + 1, halt_on_error=True)
        new_aux_hash = _sha256_file(aux_file)
        new_bbl_hash = _sha256_file(bbl_file)
        log_txt = read_text_safe(log_path)[0] if log_path.is_file() else ""
        blg_txt = read_text_safe(blg_path)[0] if blg_path.is_file() else ""
        diagnostics = parse_tex_logs(log_txt, blg_txt, main_tex=target_tex_rel, probe_report=probe)

        if (
            rc_next == 0
            and not diagnostics["rerun_required"]
            and new_aux_hash == prev_aux_hash
            and new_bbl_hash == prev_bbl_hash
        ):
            converged = True
            break
        prev_aux_hash = new_aux_hash
        prev_bbl_hash = new_bbl_hash
        rc1 = rc_next

    if not diagnostics:
        log_path = out_dir / f"{stem}.log"
        blg_path = out_dir / f"{stem}.blg"
        log_txt = read_text_safe(log_path)[0] if log_path.is_file() else ""
        blg_txt = read_text_safe(blg_path)[0] if blg_path.is_file() else ""
        diagnostics = parse_tex_logs(log_txt, blg_txt, main_tex=target_tex_rel, probe_report=probe)

    pdf_candidate = out_dir / f"{stem}.pdf"
    pdf_exists = pdf_candidate.is_file() and pdf_candidate.stat().st_size > 0
    last_tex_pass = [p for p in passes if p["tool"] == selected_engine][-1]
    compiled_ok = pdf_exists and last_tex_pass["returncode"] == 0

    return {
        "schema_version": "compile-report/v1",
        "compiled": compiled_ok,
        "status": "compiled_ok" if compiled_ok else "compile_failed",
        "missing_tool": None,
        "engine_used": selected_engine,
        "engine_version": engine_ver,
        "bib_backend_used": selected_bib,
        "converged": converged,
        "total_passes": len(passes),
        "passes": passes,
        "pdf_path": str(pdf_candidate) if pdf_exists else None,
        "pdf_sha256": _sha256_file(pdf_candidate) if pdf_exists else None,
        "diagnostics": diagnostics,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Compile LaTeX project or diagnose existing .log/.blg.")
    parser.add_argument("target", help="Project directory or .log file when --log-only is set")
    parser.add_argument("--log-only", action="store_true", help="Parse a standalone .log file without compiling")
    parser.add_argument("--blg", default=None, help="Optional .blg file path with --log-only")
    parser.add_argument("--main-tex", default=None, help="Optional main .tex filename")
    parser.add_argument("--engine", default="auto", help="auto | pdflatex | xelatex | lualatex | tectonic")
    parser.add_argument("--bib", default="auto", help="auto | bibtex | biber | none")
    args = parser.parse_args(argv)

    if args.log_only:
        log_txt, _ = read_text_safe(Path(args.target))
        blg_txt = read_text_safe(Path(args.blg))[0] if args.blg and Path(args.blg).is_file() else ""
        res = parse_tex_logs(log_txt, blg_txt, main_tex=args.main_tex or "main.tex")
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["error_count_total"] == 0 else 1

    res = compile_latex_project(args.target, main_tex=args.main_tex, engine=args.engine, bib_backend=args.bib)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["compiled"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
