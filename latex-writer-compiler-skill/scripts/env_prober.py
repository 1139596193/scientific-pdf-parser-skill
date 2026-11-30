#!/usr/bin/env python3
"""Environment and LaTeX project dependency X-ray prober."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    from _latex_common import (
        IMAGE_EXTENSIONS,
        STANDARD_BUILTIN_CLASSES,
        contains_cjk,
        extract_macro_invocations,
        infer_template_profile,
        load_latex_rules,
        read_text_safe,
        relpath_posix,
    )
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _latex_common import (
        IMAGE_EXTENSIONS,
        STANDARD_BUILTIN_CLASSES,
        contains_cjk,
        extract_macro_invocations,
        infer_template_profile,
        load_latex_rules,
        read_text_safe,
        relpath_posix,
    )


TOOLCHAIN_BINARIES = (
    "pdflatex",
    "xelatex",
    "lualatex",
    "latexmk",
    "bibtex",
    "biber",
    "tectonic",
    "kpsewhich",
    "fc-list",
    "pdftoppm",
    "pdfinfo",
    "chktex",
    "gs",
)

VERSION_FLAGS = {
    "pdftoppm": ["-v"],
    "pdfinfo": ["-v"],
    "gs": ["--version"],
}


def _probe_binary(name: str, timeout: int = 5) -> Dict[str, Any]:
    """Locate a CLI binary via shutil.which and capture first version line safely."""
    exe = shutil.which(name)
    if not exe:
        return {"available": False, "path": None, "version": None}

    flags = VERSION_FLAGS.get(name, ["--version"])
    version_line: Optional[str] = None
    error_note: Optional[str] = None
    try:
        proc = subprocess.run(
            [exe, *flags],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        for ln in combined.splitlines():
            s = ln.strip()
            if s:
                version_line = s[:160]
                break
    except subprocess.TimeoutExpired:
        error_note = "version_timeout"
    except PermissionError as exc:
        error_note = f"permission_error: {exc}"
    except OSError as exc:
        error_note = f"os_error: {exc}"

    info: Dict[str, Any] = {
        "available": True,
        "path": exe,
        "version": version_line,
    }
    if error_note:
        info["error"] = error_note
    return info


def _probe_python_libs() -> Dict[str, Any]:
    """Dynamically probe optional Python PDF/image/YAML libraries inside function."""
    libs: Dict[str, Any] = {}
    try:
        import pymupdf  # noqa: PLC0415
        libs["pymupdf"] = {
            "available": True,
            "version": getattr(pymupdf, "__version__", "unknown"),
        }
    except Exception as exc:
        libs["pymupdf"] = {"available": False, "error": type(exc).__name__}

    try:
        import PIL  # noqa: PLC0415
        libs["PIL"] = {
            "available": True,
            "version": getattr(PIL, "__version__", "unknown"),
        }
    except Exception as exc:
        libs["PIL"] = {"available": False, "error": type(exc).__name__}

    try:
        import yaml  # noqa: PLC0415
        libs["yaml"] = {
            "available": True,
            "version": getattr(yaml, "__version__", "unknown"),
        }
    except Exception as exc:
        libs["yaml"] = {"available": False, "error": type(exc).__name__}

    return libs


def _read_resources_yaml_hints(project_path: Path) -> List[Dict[str, str]]:
    """Safely read resources.yaml if present in container /environment or project."""
    candidates = [
        Path("/environment/resources.yaml"),
        project_path / "environment" / "resources.yaml",
        project_path / "resources.yaml",
    ]
    hints: List[Dict[str, str]] = []
    for cand in candidates:
        if not cand.is_file():
            continue
        try:
            text, _ = read_text_safe(cand)
        except OSError:
            continue
        try:
            import yaml  # noqa: PLC0415
            parsed = yaml.safe_load(text)
            if isinstance(parsed, dict) and isinstance(parsed.get("resources"), list):
                for item in parsed["resources"]:
                    if isinstance(item, dict):
                        hints.append({
                            "name": str(item.get("name", "")),
                            "kind": str(item.get("kind", "")),
                            "path": str(item.get("path", "")),
                        })
                continue
        except Exception:
            pass
        # Pure stdlib fallback for simple YAML name/path pairs
        cur_name = ""
        for ln in text.splitlines():
            m_name = re.match(r"^\s*-\s*name:\s*(.+)$", ln)
            if m_name:
                cur_name = m_name.group(1).strip().strip("\"'")
                hints.append({"name": cur_name, "kind": "", "path": ""})
            m_path = re.match(r"^\s*path:\s*(.+)$", ln)
            if m_path and hints:
                hints[-1]["path"] = m_path.group(1).strip().strip("\"'")
    return hints[:30]


def _probe_cjk_fonts(
    fc_list_exe: Optional[str],
    rules: Dict[str, Any],
    timeout: int = 5,
) -> Dict[str, Any]:
    """Snapshot installed CJK fonts matched against cjk_font_fallback_chains."""
    if not fc_list_exe:
        return {
            "font_discovery_available": False,
            "installed_cjk_fonts": [],
            "recommended_cjk_main": None,
            "recommended_cjk_sans": None,
            "recommended_cjk_mono": None,
        }

    installed_families: Set[str] = set()
    try:
        proc = subprocess.run(
            [fc_list_exe, ":", "family"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        for line in (proc.stdout or "").splitlines():
            for part in line.split(","):
                fam = part.strip()
                if fam:
                    installed_families.add(fam)
    except (subprocess.TimeoutExpired, OSError):
        return {
            "font_discovery_available": False,
            "installed_cjk_fonts": [],
            "recommended_cjk_main": None,
            "recommended_cjk_sans": None,
            "recommended_cjk_mono": None,
        }

    lower_map = {f.lower(): f for f in installed_families}
    chains = rules.get("cjk_font_fallback_chains", {})
    platform_key = "windows" if os.name == "nt" else "linux_texlive"
    ordered_groups = [chains.get(platform_key, {}), chains.get("linux_texlive", {}), chains.get("windows", {})]

    def pick_best(slot: str) -> Optional[str]:
        for grp in ordered_groups:
            for cand in grp.get(slot, []):
                hit = lower_map.get(cand.lower())
                if hit:
                    return hit
        return None

    matched_cjk: List[str] = []
    seen: Set[str] = set()
    for grp in ordered_groups:
        for slot in ("serif", "sans", "mono", "kai"):
            for cand in grp.get(slot, []):
                hit = lower_map.get(cand.lower())
                if hit and hit not in seen:
                    seen.add(hit)
                    matched_cjk.append(hit)

    return {
        "font_discovery_available": True,
        "total_system_families": len(installed_families),
        "installed_cjk_fonts": matched_cjk[:24],
        "recommended_cjk_main": pick_best("serif"),
        "recommended_cjk_sans": pick_best("sans"),
        "recommended_cjk_mono": pick_best("mono"),
    }


def _kpsewhich_exists(kpse_exe: Optional[str], filename: str, cache: Dict[str, bool]) -> Optional[bool]:
    """Verify if a .cls/.sty/.bib exists in TeX distribution using kpsewhich."""
    if not kpse_exe:
        return None
    if filename in cache:
        return cache[filename]
    try:
        proc = subprocess.run(
            [kpse_exe, filename],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            check=False,
        )
        ok = proc.returncode == 0 and bool((proc.stdout or "").strip())
    except (subprocess.TimeoutExpired, OSError):
        ok = False
    cache[filename] = ok
    return ok


def _select_main_tex(project_path: Path, tex_files: List[Path], explicit_main: Optional[str]) -> Optional[Path]:
    """Identify the main .tex entry file in a project."""
    if explicit_main:
        cand = Path(explicit_main)
        if not cand.is_absolute():
            cand = project_path / explicit_main
        if cand.is_file():
            return cand.resolve()

    candidates: List[Tuple[int, Path]] = []
    priority_names = {"main.tex": 0, "manuscript.tex": 1, "paper.tex": 2, "thesis.tex": 3}
    for tf in tex_files:
        text, _ = read_text_safe(tf)
        has_docclass = bool(re.search(r"(?m)^[^%]*\\documentclass\b", text))
        has_begindoc = bool(re.search(r"(?m)^[^%]*\\begin\{document\}", text))
        if has_docclass and has_begindoc:
            depth = len(tf.relative_to(project_path).parts)
            name_rank = priority_names.get(tf.name.lower(), 10)
            candidates.append((depth * 20 + name_rank, tf))
        elif has_docclass:
            depth = len(tf.relative_to(project_path).parts)
            candidates.append((100 + depth * 20 + priority_names.get(tf.name.lower(), 10), tf))

    if candidates:
        candidates.sort(key=lambda item: (item[0], item[1].as_posix()))
        return candidates[0][1].resolve()
    if len(tex_files) == 1:
        return tex_files[0].resolve()
    return None


def _resolve_tex_include(base_dir: Path, project_path: Path, raw_ref: str) -> Optional[Path]:
    """Resolve \\input/\\include/\\subfile target relative to main dir or current file dir."""
    ref = raw_ref.strip()
    if not ref:
        return None
    variants = [ref] if ref.lower().endswith(".tex") else [ref + ".tex", ref]
    for root in (base_dir, project_path):
        for var in variants:
            cand = (root / var).resolve()
            if cand.is_file():
                return cand
    return None


def _resolve_figure(
    base_dir: Path,
    project_path: Path,
    graphics_paths: List[str],
    raw_ref: str,
) -> Optional[Path]:
    """Resolve \\includegraphics path checking explicit extension, implicit extensions, and graphicspath."""
    ref = raw_ref.strip()
    if not ref:
        return None
    has_ext = Path(ref).suffix.lower() in IMAGE_EXTENSIONS
    candidates_rel = [ref] if has_ext else [ref] + [ref + ext for ext in IMAGE_EXTENSIONS]

    search_roots: List[Path] = [base_dir, project_path]
    for gp in graphics_paths:
        gp_clean = gp.strip().lstrip("./")
        if gp_clean:
            search_roots.append((project_path / gp_clean).resolve())
            search_roots.append((base_dir / gp_clean).resolve())

    for root in search_roots:
        for rel in candidates_rel:
            cand = (root / rel).resolve()
            if cand.is_file():
                return cand
    return None


def probe_environment_and_project(
    project_dir: str | Path,
    case_json_path: Optional[str | Path] = None,
    main_tex: Optional[str] = None,
) -> Dict[str, Any]:
    """Probe TeX/PDF runtime tools, CJK fonts, and LaTeX project dependency graph."""
    project_path = Path(project_dir).resolve()
    rules = load_latex_rules()

    toolchain = {name: _probe_binary(name) for name in TOOLCHAIN_BINARIES}
    python_libs = _probe_python_libs()
    fc_exe = toolchain["fc-list"]["path"] if toolchain["fc-list"]["available"] else None
    kpse_exe = toolchain["kpsewhich"]["path"] if toolchain["kpsewhich"]["available"] else None
    font_snapshot = _probe_cjk_fonts(fc_exe, rules)
    resource_hints = _read_resources_yaml_hints(project_path)

    case_meta: Dict[str, Any] = {}
    if case_json_path:
        cpath = Path(case_json_path)
        if cpath.is_file():
            try:
                cdata = json.loads(cpath.read_text(encoding="utf-8"))
                if isinstance(cdata, dict):
                    case_meta = {
                        "case_id": cdata.get("case_id") or cdata.get("id"),
                        "task_type": cdata.get("task_type"),
                    }
            except (OSError, json.JSONDecodeError):
                case_meta = {"error": "invalid_case_json"}

    # Inventory project files
    all_files = sorted(p for p in project_path.rglob("*") if p.is_file()) if project_path.exists() else []
    tex_files = [p for p in all_files if p.suffix.lower() == ".tex"]
    bib_files = [p for p in all_files if p.suffix.lower() == ".bib"]
    cls_files = [p for p in all_files if p.suffix.lower() == ".cls"]
    sty_files = [p for p in all_files if p.suffix.lower() == ".sty"]
    bst_files = [p for p in all_files if p.suffix.lower() == ".bst"]
    img_files = [p for p in all_files if p.suffix.lower() in IMAGE_EXTENSIONS]
    log_files = [p for p in all_files if p.suffix.lower() in (".log", ".aux", ".blg")]
    draft_files = [p for p in all_files if p.suffix.lower() in (".md", ".txt", ".docx", ".pdf")]

    project_mode = "existing_latex" if tex_files else "greenfield_migration"

    local_cls_names = {p.stem for p in cls_files}
    local_sty_names = {p.stem for p in sty_files}
    local_bib_map = {p.name: p for p in bib_files}

    main_path = _select_main_tex(project_path, tex_files, main_tex)

    # Recursive traversal from main_tex (and fallback scan across all tex if no main_tex)
    visited_tex: Set[Path] = set()
    tex_order: List[Path] = []
    missing_subfiles: List[Dict[str, Any]] = []
    missing_figures: List[Dict[str, Any]] = []
    missing_bibs: List[Dict[str, Any]] = []
    missing_classes: List[Dict[str, Any]] = []
    missing_packages: List[Dict[str, Any]] = []

    graphics_paths: List[str] = []
    packages_used: List[Dict[str, Any]] = []
    doc_class: Optional[str] = None
    doc_class_options: str = ""
    bib_style: Optional[str] = None
    referenced_bibs: List[str] = []
    referenced_figures: List[str] = []
    has_cjk_content = False
    kpse_cache: Dict[str, bool] = {}

    def scan_tex(cur_path: Path) -> None:
        nonlocal doc_class, doc_class_options, bib_style, has_cjk_content
        cur_resolved = cur_path.resolve()
        if cur_resolved in visited_tex or not cur_resolved.is_file():
            return
        visited_tex.add(cur_resolved)
        tex_order.append(cur_resolved)
        rel_cur = relpath_posix(cur_resolved, project_path)
        text, _ = read_text_safe(cur_resolved)
        if contains_cjk(text):
            has_cjk_content = True

        # Extract graphicspath first
        for m in re.finditer(r"\\graphicspath\s*\{((?:\{[^{}]*\}\s*)+)\}", text):
            for gp in re.findall(r"\{([^{}]+)\}", m.group(1)):
                if gp not in graphics_paths:
                    graphics_paths.append(gp)

        invocations = extract_macro_invocations(
            text,
            (
                "documentclass",
                "usepackage",
                "RequirePackage",
                "input",
                "include",
                "subfile",
                "includegraphics",
                "bibliography",
                "addbibresource",
                "bibliographystyle",
            ),
        )

        root_dir = main_path.parent if main_path else cur_resolved.parent
        for inv in invocations:
            macro = inv["macro"]
            arg = inv["arg"]
            line = inv["line"]
            if not arg:
                continue

            if macro == "documentclass" and doc_class is None:
                doc_class = arg
                doc_class_options = inv["options"]
                cls_filename = f"{arg}.cls"
                if arg not in local_cls_names:
                    k_exists = _kpsewhich_exists(kpse_exe, cls_filename, kpse_cache)
                    if k_exists is False or (k_exists is None and arg not in STANDARD_BUILTIN_CLASSES):
                        missing_classes.append({
                            "name": cls_filename,
                            "file": rel_cur,
                            "line": line,
                            "verified_by": "kpsewhich" if kpse_exe else "local_and_builtin_catalog",
                        })

            elif macro in ("usepackage", "RequirePackage"):
                for pkg in [p.strip() for p in arg.split(",") if p.strip()]:
                    packages_used.append({
                        "package": pkg,
                        "options": inv["options"],
                        "file": rel_cur,
                        "line": line,
                    })
                    if pkg not in local_sty_names and kpse_exe:
                        if _kpsewhich_exists(kpse_exe, f"{pkg}.sty", kpse_cache) is False:
                            missing_packages.append({
                                "name": f"{pkg}.sty",
                                "file": rel_cur,
                                "line": line,
                                "verified_by": "kpsewhich",
                            })

            elif macro in ("input", "include", "subfile"):
                target = _resolve_tex_include(root_dir, project_path, arg)
                if target is None and cur_resolved.parent != root_dir:
                    target = _resolve_tex_include(cur_resolved.parent, project_path, arg)
                if target is None:
                    missing_subfiles.append({"target": arg, "file": rel_cur, "line": line})
                else:
                    scan_tex(target)

            elif macro == "includegraphics":
                referenced_figures.append(arg)
                fig_path = _resolve_figure(root_dir, project_path, graphics_paths, arg)
                if fig_path is None:
                    missing_figures.append({"target": arg, "file": rel_cur, "line": line})

            elif macro in ("bibliography", "addbibresource"):
                for raw_b in [b.strip() for b in arg.split(",") if b.strip()]:
                    b_name = raw_b if raw_b.lower().endswith(".bib") else f"{raw_b}.bib"
                    referenced_bibs.append(b_name)
                    cand_bib = (root_dir / b_name)
                    if not cand_bib.is_file() and b_name not in local_bib_map:
                        cand_proj = project_path / b_name
                        if not cand_proj.is_file():
                            missing_bibs.append({"target": b_name, "file": rel_cur, "line": line})

            elif macro == "bibliographystyle":
                bib_style = arg

    if main_path:
        scan_tex(main_path)
    elif tex_files:
        for tf in tex_files:
            scan_tex(tf)
    else:
        # Greenfield migration: infer template/CJK/bib from local drafts & template files
        if cls_files:
            doc_class = cls_files[0].stem
        for sf in sty_files:
            packages_used.append({
                "package": sf.stem,
                "options": "",
                "file": relpath_posix(sf, project_path),
                "line": 1,
            })
        for df in draft_files:
            if df.suffix.lower() in (".md", ".txt"):
                d_txt, _ = read_text_safe(df)
                if contains_cjk(d_txt):
                    has_cjk_content = True
        for bf in bib_files:
            referenced_bibs.append(bf.name)

    pkg_names = [p["package"] for p in packages_used]
    pkg_lower = {p.lower() for p in pkg_names}
    template_name, template_profile = infer_template_profile(doc_class, pkg_names, rules)

    # Engine and bib backend recommendation
    engine_reasons: List[str] = []
    if any(p in pkg_lower for p in ("xecjk", "fontspec", "ctex", "unicode-math")) or (
        doc_class and doc_class.lower().startswith(("ctex", "thu", "ustc", "pku", "fdu"))
    ):
        recommended_engine = "xelatex"
        engine_reasons.append("Detected xeCJK/fontspec/ctex or Chinese thesis class requiring XeLaTeX/LuaLaTeX.")
    elif has_cjk_content:
        recommended_engine = "xelatex"
        engine_reasons.append("Detected CJK characters in source files; XeLaTeX handles UTF-8 CJK natively.")
    elif "luatexja" in pkg_lower:
        recommended_engine = "lualatex"
        engine_reasons.append("Detected luatexja package requiring LuaLaTeX.")
    else:
        recommended_engine = template_profile.get("recommended_engine", "pdflatex")
        if recommended_engine == "auto":
            recommended_engine = "pdflatex"
        engine_reasons.append(f"Standard Latin/ASCII manuscript matching profile '{template_name}'.")

    if "biblatex" in pkg_lower:
        bib_opt = next((p["options"].lower() for p in packages_used if p["package"].lower() == "biblatex"), "")
        if "backend=bibtex" in bib_opt:
            recommended_bib_backend = "bibtex"
        else:
            recommended_bib_backend = "biber"
    elif referenced_bibs or "natbib" in pkg_lower or bib_style:
        recommended_bib_backend = "bibtex"
    else:
        recommended_bib_backend = "none"

    tex_available = any(toolchain[e]["available"] for e in ("pdflatex", "xelatex", "lualatex", "tectonic"))

    return {
        "schema_version": "probe-report/v1",
        "project_dir": project_path.name,
        "case_meta": case_meta,
        "toolchain": toolchain,
        "tex_compiler_available": tex_available,
        "python_libs": python_libs,
        "resource_hints": resource_hints,
        "fonts": font_snapshot,
        "project": {
            "project_mode": project_mode,
            "main_tex": relpath_posix(main_path, project_path) if main_path else None,
            "documentclass": doc_class,
            "documentclass_options": doc_class_options,
            "template_profile": template_name,
            "bibliographystyle": bib_style,
            "has_cjk_content": has_cjk_content,
            "recommended_engine": recommended_engine,
            "recommended_bib_backend": recommended_bib_backend,
            "engine_reasons": engine_reasons,
            "files": {
                "tex": [relpath_posix(p, project_path) for p in tex_files],
                "tex_dependency_order": [relpath_posix(p, project_path) for p in tex_order],
                "source_drafts": [relpath_posix(p, project_path) for p in draft_files],
                "bib": [relpath_posix(p, project_path) for p in bib_files],
                "cls": [relpath_posix(p, project_path) for p in cls_files],
                "sty": [relpath_posix(p, project_path) for p in sty_files],
                "bst": [relpath_posix(p, project_path) for p in bst_files],
                "images": [relpath_posix(p, project_path) for p in img_files],
                "logs_and_aux": [relpath_posix(p, project_path) for p in log_files],
            },
            "packages_used": packages_used,
            "referenced_bibs": sorted(set(referenced_bibs)),
            "referenced_figures": sorted(set(referenced_figures)),
            "missing_files": {
                "subfiles": missing_subfiles,
                "figures": missing_figures,
                "bibs": missing_bibs,
                "classes": missing_classes,
                "packages": missing_packages,
            },
        },
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Probe TeX environment and LaTeX project structure.")
    parser.add_argument("project_dir", help="Path to LaTeX project directory")
    parser.add_argument("--case-json", default=None, help="Optional case.json path")
    parser.add_argument("--main-tex", default=None, help="Optional explicit main .tex path")
    args = parser.parse_args(argv)
    report = probe_environment_and_project(args.project_dir, args.case_json, args.main_tex)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
