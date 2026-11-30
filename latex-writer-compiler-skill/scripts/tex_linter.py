#!/usr/bin/env python3
"""Static pre-compile LaTeX linter with lexical state machine and closure checks."""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    from _latex_common import (
        extract_macro_invocations,
        find_matching_brace,
        infer_template_profile,
        load_latex_rules,
        read_text_safe,
        relpath_posix,
        strip_tex_comment,
    )
    from env_prober import probe_environment_and_project
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _latex_common import (
        extract_macro_invocations,
        find_matching_brace,
        infer_template_profile,
        load_latex_rules,
        read_text_safe,
        relpath_posix,
        strip_tex_comment,
    )
    from env_prober import probe_environment_and_project


VERBATIM_ENVS = {"verbatim", "verbatim*", "lstlisting", "minted", "comment", "filecontents", "filecontents*"}
MATH_ENVS = {
    "equation", "equation*", "align", "align*", "gather", "gather*",
    "multline", "multline*", "flalign", "flalign*", "alignat", "alignat*",
    "eqnarray", "eqnarray*", "math", "displaymath",
}
ALIGNMENT_ENVS = {
    "tabular", "tabular*", "tabularx", "tabulary", "longtable", "array",
    "align", "align*", "aligned", "flalign", "flalign*", "alignat", "alignat*",
    "eqnarray", "eqnarray*", "split", "cases", "dcases",
    "matrix", "pmatrix", "bmatrix", "vmatrix", "Bmatrix", "Vmatrix", "smallmatrix",
}
TABLE_ENVS = {"tabular", "tabular*", "tabularx", "tabulary", "longtable", "array"}
LITERAL_ARG_MACROS = {"url", "path", "nolinkurl", "texttt"}


def _issue(
    file: str,
    line: int,
    severity: str,
    rule_id: str,
    message: str,
    suggested_fix: str,
) -> Dict[str, Any]:
    return {
        "file": file,
        "line": line,
        "severity": severity,
        "rule_id": rule_id,
        "message": message,
        "suggested_fix": suggested_fix,
    }


def _parse_bib_files(bib_paths: List[Path], project_path: Path) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    """Parse .bib files for entries, duplicates, and missing required fields."""
    entries: Dict[str, Dict[str, Any]] = {}
    issues: List[Dict[str, Any]] = []

    required_by_type = {
        "article": [("author", "editor"), ("title",), ("year", "date")],
        "inproceedings": [("author", "editor"), ("title",), ("booktitle",), ("year", "date")],
        "conference": [("author", "editor"), ("title",), ("booktitle",), ("year", "date")],
        "book": [("author", "editor"), ("title",), ("publisher",), ("year", "date")],
        "incollection": [("author",), ("title",), ("booktitle",), ("year", "date")],
        "phdthesis": [("author",), ("title",), ("school", "institution"), ("year", "date")],
        "mastersthesis": [("author",), ("title",), ("school", "institution"), ("year", "date")],
        "techreport": [("author",), ("title",), ("institution",), ("year", "date")],
        "misc": [("title",)],
    }

    entry_header_re = re.compile(r"@([A-Za-z]+)\s*([{(])\s*([^,\s{}()]+)\s*,")

    for bp in bib_paths:
        if not bp.is_file():
            continue
        rel_b = relpath_posix(bp, project_path)
        text, _ = read_text_safe(bp)
        pos = 0
        while pos < len(text):
            m = entry_header_re.search(text, pos)
            if not m:
                break
            etype = m.group(1).lower()
            open_delim = m.group(2)
            close_delim = "}" if open_delim == "{" else ")"
            key = m.group(3).strip()
            line_no = text[: m.start()].count("\n") + 1

            # Walk balanced braces/parens to find end of entry
            start_delim_idx = m.start(2)
            depth = 0
            idx = start_delim_idx
            in_quotes = False
            escaped = False
            while idx < len(text):
                ch = text[idx]
                if ch == "\\" and not escaped:
                    escaped = True
                    idx += 1
                    continue
                if ch == '"' and not escaped:
                    in_quotes = not in_quotes
                elif not in_quotes and not escaped:
                    if ch == open_delim:
                        depth += 1
                    elif ch == close_delim:
                        depth -= 1
                        if depth == 0:
                            break
                escaped = False
                idx += 1

            body = text[m.end() : idx]
            pos = idx + 1

            if etype in ("comment", "string", "preamble"):
                continue

            if key in entries:
                issues.append(_issue(
                    rel_b,
                    line_no,
                    "error",
                    "BIB_DUPLICATE_KEY",
                    f"Duplicate BibTeX cite key '{key}' (first defined in {entries[key]['file']}:{entries[key]['line']}).",
                    f"Rename or deduplicate '{key}' so every entry has a unique cite key.",
                ))
                continue

            fields: Set[str] = set()
            for fm in re.finditer(r"(?:^|,|\n)\s*([A-Za-z][A-Za-z0-9_-]*)\s*=", body):
                fields.add(fm.group(1).lower())

            entries[key] = {"type": etype, "file": rel_b, "line": line_no, "fields": sorted(fields)}

            req_groups = required_by_type.get(etype, [("title",)])
            missing_groups = ["/".join(grp) for grp in req_groups if not any(opt in fields for opt in grp)]
            if missing_groups:
                issues.append(_issue(
                    rel_b,
                    line_no,
                    "warning",
                    "BIB_MISSING_REQUIRED_FIELD",
                    f"BibTeX entry '{key}' (@{etype}) is missing required field(s): {', '.join(missing_groups)}.",
                    f"Add the missing field(s) ({', '.join(missing_groups)}) to '@{etype}{{{key}, ...}}'.",
                ))

    return entries, issues


def _mask_non_prose_spans(text: str) -> Tuple[str, List[Dict[str, Any]]]:
    """
    Create a line-preserving sanitized mask where comments, verbatim blocks, \\verb,
    and literal URL arguments are replaced with spaces, while collecting math segments.
    """
    chars = list(text)
    n = len(text)
    math_segments: List[Dict[str, Any]] = []

    def line_of(offset: int) -> int:
        return text[:offset].count("\n") + 1

    def blank_span(start: int, end: int) -> None:
        for i in range(start, min(end, n)):
            if chars[i] != "\n":
                chars[i] = " "

    # 1. Mask verbatim-like environments
    for env in VERBATIM_ENVS:
        pat = re.compile(rf"\\begin\{{{re.escape(env)}\}}(.*?)\\end\{{{re.escape(env)}\}}", re.DOTALL)
        for m in pat.finditer(text):
            blank_span(m.start(), m.end())

    # 2. Mask \verb|...| and \verb*|...|
    i = 0
    while i < n:
        if chars[i] == "\\" and text[i : i + 5] == "\\verb":
            j = i + 5
            if j < n and text[j] == "*":
                j += 1
            if j < n and not text[j].isalpha() and text[j] != "\n":
                delim = text[j]
                end_j = text.find(delim, j + 1)
                if end_j != -1 and "\n" not in text[j + 1 : end_j]:
                    blank_span(i, end_j + 1)
                    i = end_j + 1
                    continue
        i += 1

    # 3. Mask unescaped % comments line-by-line (keep track of suspicious number% cases separately)
    lines = "".join(chars).splitlines(keepends=True)
    offset = 0
    rebuilt: List[str] = []
    for ln in lines:
        escaped = False
        cut = len(ln)
        for idx, ch in enumerate(ln):
            if ch == "\\" and not escaped:
                escaped = True
                continue
            if ch == "%" and not escaped:
                cut = idx
                break
            escaped = False
        visible = ln[:cut]
        tail = ln[cut:]
        masked_tail = "".join(c if c in ("\r", "\n") else " " for c in tail)
        rebuilt.append(visible + masked_tail)
        offset += len(ln)

    no_comment_text = "".join(rebuilt)
    chars = list(no_comment_text)

    # 4. Mask \url{...}, \path{...}, \nolinkurl{...}, and first arg of \href{url}{label}
    for m in re.finditer(r"\\(url|path|nolinkurl|href)(?![A-Za-z@])\s*\{", no_comment_text):
        open_b = m.end() - 1
        close_b = find_matching_brace(no_comment_text, open_b)
        if close_b != -1:
            blank_span(open_b + 1, close_b)

    masked_text = "".join(chars)

    # 5. Extract math segments from masked_text (non-overlapping)
    # Environment math first
    env_alt = "|".join(re.escape(e) for e in sorted(MATH_ENVS, key=len, reverse=True))
    occupied = [False] * n

    for m in re.finditer(rf"\\begin\{{({env_alt})\}}(.*?)\\end\{{\1\}}", masked_text, re.DOTALL):
        math_segments.append({
            "kind": m.group(1),
            "content": m.group(2),
            "start": m.start(),
            "end": m.end(),
            "line": line_of(m.start()),
        })
        for k in range(m.start(), m.end()):
            occupied[k] = True

    # \[...\] and \(...\)
    for pat, kind in ((r"\\\[(.*?)\\\]", "display_bracket"), (r"\\\((.*?)\\\)", "inline_paren")):
        for m in re.finditer(pat, masked_text, re.DOTALL):
            if any(occupied[k] for k in range(m.start(), m.end())):
                continue
            math_segments.append({
                "kind": kind,
                "content": m.group(1),
                "start": m.start(),
                "end": m.end(),
                "line": line_of(m.start()),
            })
            for k in range(m.start(), m.end()):
                occupied[k] = True

    # $$...$$ and $...$
    i = 0
    while i < n:
        if occupied[i]:
            i += 1
            continue
        if masked_text[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if masked_text[i] == "$":
            is_double = (i + 1 < n and masked_text[i + 1] == "$")
            start = i
            j = i + (2 if is_double else 1)
            found_end = -1
            while j < n:
                if occupied[j]:
                    break
                if masked_text[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if masked_text[j] == "$":
                    if is_double:
                        if j + 1 < n and masked_text[j + 1] == "$":
                            found_end = j + 2
                            break
                    else:
                        found_end = j + 1
                        break
                j += 1
            if found_end != -1:
                delim_len = 2 if is_double else 1
                math_segments.append({
                    "kind": "display_dollar" if is_double else "inline_dollar",
                    "content": masked_text[start + delim_len : found_end - delim_len],
                    "start": start,
                    "end": found_end,
                    "line": line_of(start),
                })
                for k in range(start, found_end):
                    occupied[k] = True
                i = found_end
                continue
        i += 1

    return masked_text, math_segments


def _count_declared_columns(spec: str) -> Optional[int]:
    """Expand *{N}{...} and modifiers in a tabular column spec and return declared column count."""
    s = spec.strip()
    if not s:
        return None

    def expand_repeats(raw: str, depth: int = 0) -> str:
        if depth > 6:
            return raw
        out: List[str] = []
        i = 0
        while i < len(raw):
            m = re.match(r"\*\s*\{\s*(\d+)\s*\}\s*\{", raw[i:])
            if m:
                count = min(int(m.group(1)), 200)
                open_b = i + m.end() - 1
                close_b = find_matching_brace(raw, open_b)
                if close_b != -1:
                    inner = expand_repeats(raw[open_b + 1 : close_b], depth + 1)
                    out.append(inner * count)
                    i = close_b + 1
                    continue
            out.append(raw[i])
            i += 1
        return "".join(out)

    expanded = expand_repeats(s)
    cols = 0
    i = 0
    while i < len(expanded):
        ch = expanded[i]
        if ch in " \t\r\n|":
            i += 1
            continue
        if ch in ">@!<" and i + 1 < len(expanded):
            # Skip brace argument like >{\centering\arraybackslash} or @{...}
            j = i + 1
            while j < len(expanded) and expanded[j] in " \t":
                j += 1
            if j < len(expanded) and expanded[j] == "{":
                cb = find_matching_brace(expanded, j)
                if cb != -1:
                    i = cb + 1
                    continue
        if ch in "pmbw" and i + 1 < len(expanded):
            j = i + 1
            while j < len(expanded) and expanded[j] in " \t":
                j += 1
            if j < len(expanded) and expanded[j] == "{":
                cb = find_matching_brace(expanded, j)
                if cb != -1:
                    cols += 1
                    i = cb + 1
                    continue
        if ch in "lcrXSpbm":
            cols += 1
        i += 1
    return cols if cols > 0 else None


def _split_top_level_rows(body: str) -> List[Tuple[int, str]]:
    """Split tabular body by top-level \\\\ while tracking relative line offsets."""
    rows: List[Tuple[int, str]] = []
    cur: List[str] = []
    depth = 0
    i = 0
    cur_start_line = 0
    line_offset = 0
    n = len(body)

    while i < n:
        ch = body[i]
        if ch == "\n":
            line_offset += 1
        if ch == "\\" and i + 1 < n and body[i + 1] == "\\" and depth == 0:
            rows.append((cur_start_line, "".join(cur)))
            cur = []
            i += 2
            # Optional \\[4pt]
            if i < n and body[i] == "[":
                end_br = body.find("]", i + 1)
                if end_br != -1 and "\n" not in body[i:end_br]:
                    i = end_br + 1
            cur_start_line = line_offset
            continue
        if ch == "\\" and i + 1 < n:
            cur.append(body[i : i + 2])
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
        cur.append(ch)
        i += 1
    tail = "".join(cur).strip()
    if tail:
        rows.append((cur_start_line, tail))
    return rows


def _count_row_cells(row: str) -> int:
    """Count effective columns consumed by a tabular row respecting \\multicolumn and nested braces."""
    # Ignore leading rule commands
    cleaned = re.sub(
        r"\\(?:toprule|midrule|bottomrule|hline|cline\{[^{}]*\}|cmidrule(?:\([^)]*\))?\{[^{}]*\}|endfirsthead|endhead|endfoot|endlastfoot)\b",
        "",
        row,
    ).strip()
    if not cleaned:
        return 0

    cells: List[str] = []
    cur: List[str] = []
    depth = 0
    i = 0
    while i < len(cleaned):
        ch = cleaned[i]
        if ch == "\\" and i + 1 < len(cleaned):
            cur.append(cleaned[i : i + 2])
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
        elif ch == "&" and depth == 0:
            cells.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    cells.append("".join(cur))

    effective = 0
    for cell in cells:
        m = re.search(r"\\multicolumn\s*\{\s*(\d+)\s*\}", cell)
        if m:
            effective += max(1, int(m.group(1)))
        else:
            effective += 1
    return effective


def _check_preamble_packages(
    packages_used: List[Dict[str, Any]],
    doc_class: Optional[str],
    template_name: str,
    template_profile: Dict[str, Any],
    recommended_engine: str,
    rules: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Check package conflicts, load order, engine compatibility, and template restrictions."""
    issues: List[Dict[str, Any]] = []
    by_lower: Dict[str, List[Dict[str, Any]]] = {}
    for idx, entry in enumerate(packages_used):
        item = dict(entry, order_index=idx)
        by_lower.setdefault(entry["package"].lower(), []).append(item)

    def first(name: str) -> Optional[Dict[str, Any]]:
        lst = by_lower.get(name.lower())
        return lst[0] if lst else None

    # 1. Mutual exclusions
    if first("natbib") and first("biblatex"):
        p = first("biblatex")
        issues.append(_issue(
            p["file"], p["line"], "error", "PKG_CONFLICT_NATBIB_BIBLATEX",
            "Mutually exclusive bibliography packages 'natbib' and 'biblatex' are both loaded.",
            "Remove natbib or biblatex; if natbib macros are needed under biblatex, pass [natbib=true] to biblatex.",
        ))

    if first("cite") and first("natbib"):
        p = first("cite")
        issues.append(_issue(
            p["file"], p["line"], "error", "PKG_CONFLICT_CITE_NATBIB",
            "Packages 'cite' and 'natbib' conflict and redefine citation macros.",
            "Remove \\usepackage{cite} when using natbib.",
        ))

    if first("subcaption") and (first("subfigure") or first("subfig")):
        p = first("subcaption")
        other = "subfigure" if first("subfigure") else "subfig"
        issues.append(_issue(
            p["file"], p["line"], "error", "PKG_CONFLICT_SUBFIGURE_SUBCAPTION",
            f"Legacy package '{other}' conflicts with 'subcaption'.",
            f"Remove '{other}' and standardize on 'subcaption'.",
        ))

    if first("algorithm2e") and (first("algorithmic") or first("algorithmicx") or first("algpseudocode")):
        p = first("algorithm2e")
        issues.append(_issue(
            p["file"], p["line"], "error", "PKG_CONFLICT_ALGORITHM2E_ALGORITHMIC",
            "Package 'algorithm2e' conflicts with 'algorithmic'/'algorithmicx'/'algpseudocode'.",
            "Choose either algorithm2e alone or algorithm + algpseudocode.",
        ))

    if first("amssymb"):
        for mathfont in ("txfonts", "newtxmath", "mathabx"):
            mf = first(mathfont)
            if mf:
                issues.append(_issue(
                    mf["file"], mf["line"], "error", "PKG_CONFLICT_AMSSYMB_MATHFONT",
                    f"Package '{mathfont}' conflicts with 'amssymb' (duplicate math symbol definitions).",
                    f"Remove \\usepackage{{amssymb}} when using '{mathfont}'.",
                ))

    # 2. Load order rules
    hyp = first("hyperref")
    if hyp:
        post_hyp = {p.lower() for p in rules.get("post_hyperref_packages", [])}
        for post_name, rule_id in (
            ("cleveref", "PKG_ORDER_CLEVEREF_AFTER_HYPERREF"),
            ("glossaries", "PKG_ORDER_GLOSSARIES_AFTER_HYPERREF"),
            ("algorithmicx", "PKG_ORDER_ALGORITHMICX_AFTER_HYPERREF"),
            ("algpseudocode", "PKG_ORDER_ALGORITHMICX_AFTER_HYPERREF"),
        ):
            p = first(post_name)
            if p and p["order_index"] < hyp["order_index"]:
                sev = "error" if post_name in ("cleveref", "glossaries") else "warning"
                issues.append(_issue(
                    p["file"], p["line"], sev, rule_id,
                    f"Package '{post_name}' (line {p['line']}) is loaded before 'hyperref' (line {hyp['line']}).",
                    f"Move \\usepackage{{{post_name}}} after \\usepackage{{hyperref}}.",
                ))

        later_regular = [
            entry for entry in packages_used[hyp["order_index"] + 1 :]
            if entry["package"].lower() not in post_hyp
        ]
        if later_regular:
            names = ", ".join(sorted({e["package"] for e in later_regular}))
            issues.append(_issue(
                hyp["file"], hyp["line"], "warning", "PKG_ORDER_HYPERREF_LAST",
                f"'hyperref' is loaded before regular package(s): {names}.",
                "Move \\usepackage{hyperref} to the end of the preamble (before only cleveref/glossaries/algpseudocode).",
            ))

    # 3. ulem side effect
    ulem = first("ulem")
    if ulem and "normalem" not in ulem["options"].lower():
        issues.append(_issue(
            ulem["file"], ulem["line"], "warning", "PKG_SIDEEFFECT_ULEM_EMPH",
            "Package 'ulem' loaded without [normalem] redefines \\emph to underline.",
            "Use \\usepackage[normalem]{ulem}.",
        ))

    # 4. xcolor option clash risk
    xcolor = first("xcolor")
    if xcolor and xcolor["options"]:
        for dep in ("tikz", "tcolorbox", "todonotes", "colortbl", "hyperref"):
            dp = first(dep)
            if dp and dp["order_index"] < xcolor["order_index"]:
                issues.append(_issue(
                    xcolor["file"], xcolor["line"], "warning", "PKG_OPTION_XCOLOR_CLASH",
                    f"Package '{dep}' (line {dp['line']}) loads xcolor implicitly before \\usepackage[{xcolor['options']}]{{xcolor}} (line {xcolor['line']}).",
                    f"Load \\usepackage[{xcolor['options']}]{{xcolor}} before '{dep}' or use \\PassOptionsToPackage{{{xcolor['options']}}}{{xcolor}}.",
                ))
                break

    # 5. CJK / pdflatex incompatibilities
    inp = first("inputenc")
    if inp and any(first(p) for p in ("xecjk", "fontspec", "ctex", "unicode-math")):
        issues.append(_issue(
            inp["file"], inp["line"], "error", "PKG_ENGINE_CJK_PDFLATEX",
            "inputenc is incompatible with xeCJK/fontspec/ctex under XeLaTeX/LuaLaTeX.",
            "Remove \\usepackage[...]{inputenc} and compile with xelatex.",
        ))
    if recommended_engine == "pdflatex":
        for p_name in ("xecjk", "fontspec", "ctex", "unicode-math"):
            p = first(p_name)
            if p:
                issues.append(_issue(
                    p["file"], p["line"], "error", "PKG_ENGINE_CJK_PDFLATEX",
                    f"Package '{p['package']}' requires XeLaTeX or LuaLaTeX and fails under pdfLaTeX.",
                    "Compile with xelatex/lualatex instead of pdflatex.",
                ))

    # 6. Template forbidden/caution packages
    for forb in template_profile.get("forbidden_or_caution_packages", []):
        fp = first(forb)
        if fp:
            issues.append(_issue(
                fp["file"], fp["line"], "warning", "TEMPLATE_FORBIDDEN_PACKAGE",
                f"Template '{template_name}' ({doc_class or 'unknown'}) discourages or forbids package '{fp['package']}'.",
                template_profile.get("notes") or f"Remove or replace '{fp['package']}' to preserve {template_name} layout.",
            ))

    return issues


def _lint_single_tex_file(
    tex_path: Path,
    project_path: Path,
    rules: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Lint one .tex file and collect its labels, cites, refs, and structural/quality issues."""
    rel_f = relpath_posix(tex_path, project_path)
    text, _ = read_text_safe(tex_path)
    issues: List[Dict[str, Any]] = []

    masked_text, math_segments = _mask_non_prose_spans(text)
    masked_lines = masked_text.splitlines()
    raw_lines = text.splitlines()

    # Check suspicious unescaped numeric % in prose (e.g., "95% accuracy")
    for idx, raw_ln in enumerate(raw_lines, 1):
        # Skip if line starts with comment or is inside masked verbatim
        if raw_ln.lstrip().startswith("%"):
            continue
        if len(masked_lines) >= idx and masked_lines[idx - 1].strip() == "" and raw_ln.strip() != "":
            continue
        for m in re.finditer(r"(?<!\\)\b\d+(?:\.\d+)?%[ \t]*[A-Za-z\u4e00-\u9fff,;.)]", raw_ln):
            # Confirm not already preceded by an earlier unescaped %
            prefix = raw_ln[: m.start()]
            if strip_tex_comment(prefix) == prefix:
                issues.append(_issue(
                    rel_f, idx, "warning", "SUSPICIOUS_UNESCAPED_PERCENT",
                    f"Unescaped '%' after number ('{m.group(0).strip()}') comments out the rest of the line.",
                    "Escape literal percent sign as '\\%'.",
                ))
                break

    # 1. \begin{env} / \end{env} stack matching on masked_text
    env_stack: List[Tuple[str, int]] = []
    for m in re.finditer(r"\\(begin|end)\s*\{([^{}\s]+)\}", masked_text):
        kind = m.group(1)
        env_name = m.group(2)
        line_no = masked_text[: m.start()].count("\n") + 1
        if kind == "begin":
            env_stack.append((env_name, line_no))
            if env_name in rules.get("math_and_table_quality_rules", {}).get("deprecated_math_envs", []):
                issues.append(_issue(
                    rel_f, line_no, "warning", "MATH_DEPRECATED_EQNARRAY",
                    f"Deprecated environment '\\begin{{{env_name}}}' causes inconsistent equation spacing.",
                    "Replace eqnarray with \\begin{align} (or align*) from amsmath.",
                ))
        else:
            if not env_stack:
                issues.append(_issue(
                    rel_f, line_no, "error", "ENV_MISMATCH",
                    f"Unexpected '\\end{{{env_name}}}' with no matching '\\begin{{{env_name}}}'.",
                    f"Remove stray '\\end{{{env_name}}}' or add its opening '\\begin{{{env_name}}}'.",
                ))
            elif env_stack[-1][0] == env_name:
                env_stack.pop()
            else:
                # Search down stack to recover cleanly
                match_idx = None
                for k in range(len(env_stack) - 1, -1, -1):
                    if env_stack[k][0] == env_name:
                        match_idx = k
                        break
                if match_idx is not None:
                    while len(env_stack) - 1 > match_idx:
                        unclosed_env, unclosed_line = env_stack.pop()
                        issues.append(_issue(
                            rel_f, unclosed_line, "error", "ENV_UNCLOSED",
                            f"'\\begin{{{unclosed_env}}}' (line {unclosed_line}) was not closed before '\\end{{{env_name}}}' (line {line_no}).",
                            f"Add '\\end{{{unclosed_env}}}' before line {line_no}.",
                        ))
                    env_stack.pop()
                else:
                    top_env, top_line = env_stack[-1]
                    issues.append(_issue(
                        rel_f, line_no, "error", "ENV_MISMATCH",
                        f"'\\begin{{{top_env}}}' (line {top_line}) ended by '\\end{{{env_name}}}' (line {line_no}).",
                        f"Change '\\end{{{env_name}}}' to '\\end{{{top_env}}}' or close '{top_env}' first.",
                    ))
    for unclosed_env, unclosed_line in env_stack:
        issues.append(_issue(
            rel_f, unclosed_line, "error", "ENV_UNCLOSED",
            f"Unclosed environment '\\begin{{{unclosed_env}}}' opened at line {unclosed_line}.",
            f"Add matching '\\end{{{unclosed_env}}}'.",
        ))

    # 2. Brace { } balance on masked_text
    brace_stack: List[int] = []
    i = 0
    n = len(masked_text)
    cur_line = 1
    while i < n:
        ch = masked_text[i]
        if ch == "\n":
            cur_line += 1
        elif ch == "\\" and i + 1 < n:
            if masked_text[i + 1] == "\n":
                cur_line += 1
            i += 2
            continue
        elif ch == "{":
            brace_stack.append(cur_line)
        elif ch == "}":
            if not brace_stack:
                issues.append(_issue(
                    rel_f, cur_line, "error", "BRACE_MISMATCH",
                    f"Unmatched closing brace '}}' at line {cur_line}.",
                    "Remove the extra '}' or add its missing opening '{'.",
                ))
            else:
                brace_stack.pop()
        i += 1
    for open_line in brace_stack:
        issues.append(_issue(
            rel_f, open_line, "error", "BRACE_MISMATCH",
            f"Unclosed opening brace '{{' at line {open_line}.",
            f"Add matching '}}' for brace opened at line {open_line}.",
        ))

    # 3. Unpaired math delimiters ($ / \[ / \()
    # Replace already-paired math segments with spaces to inspect leftover delimiters
    non_math_chars = list(masked_text)
    for seg in math_segments:
        for k in range(seg["start"], seg["end"]):
            if non_math_chars[k] != "\n":
                non_math_chars[k] = " "
    non_math_text = "".join(non_math_chars)

    # Check stray $ / \[ / \] / \( / \) in non_math_text
    for m in re.finditer(r"(?<!\\)\$\$?", non_math_text):
        ln = non_math_text[: m.start()].count("\n") + 1
        issues.append(_issue(
            rel_f, ln, "error", "MATH_DELIMITER_UNPAIRED",
            f"Unpaired math delimiter '{m.group(0)}' at line {ln}.",
            "Close the math expression with matching '$' / '$$' or escape literal currency as '\\$'.",
        ))
    for m in re.finditer(r"\\(\[|\]|\(|\))", non_math_text):
        ln = non_math_text[: m.start()].count("\n") + 1
        issues.append(_issue(
            rel_f, ln, "error", "MATH_DELIMITER_UNPAIRED",
            f"Unpaired LaTeX math delimiter '\\{m.group(1)}' at line {ln}.",
            "Ensure every '\\[' matches '\\]' and '\\(' matches '\\)'.",
        ))

    # 4. Text-mode unescaped _, &, # checks (line by line using environment tracking)
    macro_def_lines: Set[int] = set()
    for m in re.finditer(r"\\(?:newcommand|renewcommand|providecommand|DeclareMathOperator)\*?\s*\{", non_math_text):
        ln_start = non_math_text[: m.start()].count("\n") + 1
        macro_def_lines.add(ln_start)

    # Also track tabular/alignment regions on masked_text
    align_spans: List[Tuple[int, int]] = []
    for env in ALIGNMENT_ENVS:
        for m in re.finditer(rf"\\begin\{{{re.escape(env)}\}}.*?\\end\{{{re.escape(env)}\}}", masked_text, re.DOTALL):
            align_spans.append((m.start(), m.end()))

    def in_alignment(pos: int) -> bool:
        return any(s <= pos <= e for s, e in align_spans)

    # Strip non-prose macro arguments (paths, keys, preamble options/packages) before text-mode _, &, # checks
    prose_chars = list(non_math_text)
    for inv in extract_macro_invocations(
        non_math_text,
        (
            "documentclass", "usepackage", "RequirePackage", "PassOptionsToPackage",
            "geometry", "hypersetup", "sisetup", "graphicspath",
            "setCJKmainfont", "setCJKsansfont", "setCJKmonofont",
            "setmainfont", "setsansfont", "setmonofont",
            "label", "ref", "eqref", "cref", "Cref", "autoref", "pageref",
            "cite", "citep", "citet", "citealp", "citealt", "parencite", "textcite", "autocite", "nocite",
            "includegraphics", "input", "include", "subfile", "bibliography", "addbibresource", "bibliographystyle",
            "texttt", "verb", "newcommand", "renewcommand", "providecommand", "hypertarget", "hyperlink",
        ),
    ):
        pos = inv["offset"]
        # Blank through end of {arg} (and optional second {arg} for PassOptionsToPackage)
        b_idx = non_math_text.find("{", pos)
        if b_idx != -1:
            cb = find_matching_brace(non_math_text, b_idx)
            if cb != -1:
                end_blank = cb
                if inv["macro"] == "PassOptionsToPackage":
                    nxt = cb + 1
                    while nxt < len(non_math_text) and non_math_text[nxt] in " \t\r\n":
                        nxt += 1
                    if nxt < len(non_math_text) and non_math_text[nxt] == "{":
                        cb2 = find_matching_brace(non_math_text, nxt)
                        if cb2 != -1:
                            end_blank = cb2
                for k in range(pos, end_blank + 1):
                    if prose_chars[k] != "\n":
                        prose_chars[k] = " "
    prose_text = "".join(prose_chars)

    pos_offset = 0
    for idx, pln in enumerate(prose_text.splitlines(keepends=True), 1):
        line_str = pln.rstrip("\r\n")
        for m in re.finditer(r"(?<!\\)_", line_str):
            issues.append(_issue(
                rel_f, idx, "error", "TEXT_UNESCAPED_UNDERSCORE",
                f"Unescaped underscore '_' in text mode at line {idx}.",
                "Escape as '\\_' or wrap identifier in \\texttt{...} / math mode.",
            ))
            break
        for m in re.finditer(r"(?<!\\)&", line_str):
            if not in_alignment(pos_offset + m.start()):
                issues.append(_issue(
                    rel_f, idx, "error", "TEXT_UNESCAPED_AMPERSAND",
                    f"Unescaped '&' outside table/alignment environment at line {idx}.",
                    "Escape literal ampersand as '\\&'.",
                ))
                break
        if idx not in macro_def_lines:
            for m in re.finditer(r"(?<!\\)#", line_str):
                # Ignore #digit inside macro definitions spanning lines
                if not re.search(r"\\(?:newcommand|renewcommand|def)\b", line_str):
                    issues.append(_issue(
                        rel_f, idx, "error", "TEXT_UNESCAPED_HASH",
                        f"Unescaped '#' in text mode at line {idx}.",
                        "Escape literal hash as '\\#'.",
                    ))
                    break
        pos_offset += len(pln)

    # 5. Math typography quality checks (bare SI units + unescaped operators)
    quality = rules.get("math_and_table_quality_rules", {})
    units = quality.get("si_and_physical_units", [])
    operators = quality.get("standard_math_operators", [])
    unit_pat = re.compile(
        r"(?<![A-Za-z\\])(?:\d+(?:\.\d+)?)\s*(?:\\,|\\;|~|\s)*("
        + "|".join(re.escape(u) for u in sorted(units, key=len, reverse=True))
        + r")(?![A-Za-z0-9_])"
    )
    op_pat = re.compile(
        r"(?<![\\A-Za-z])("
        + "|".join(re.escape(op) for op in sorted(operators, key=len, reverse=True))
        + r")(?=\s*[\(\[_^{0-9A-Za-z]|\s*$)"
    )

    for seg in math_segments:
        # Remove \mathrm{...}, \text{...}, \operatorname{...}, \si{...}, \unit{...} before scanning
        clean_math = seg["content"]
        for wrapper in ("mathrm", "text", "textrm", "textbf", "operatorname", "si", "unit", "qty"):
            clean_math = re.sub(rf"\\{wrapper}\s*\{{[^{{}}]*\}}", " ", clean_math)

        um = unit_pat.search(clean_math)
        if um:
            issues.append(_issue(
                rel_f, seg["line"], "warning", "MATH_BARE_UNIT",
                f"Physical/SI unit '{um.group(1)}' is italicized in math mode ('{um.group(0).strip()}').",
                f"Format upright unit as '\\,\\mathrm{{{um.group(1)}}}' or '\\si{{{um.group(1)}}}'.",
            ))

        om = op_pat.search(clean_math)
        if om:
            op_name = om.group(1)
            # Avoid noisy false trigger for single-token variable words unless clearly operator-like
            if op_name in ("sin", "cos", "tan", "log", "ln", "exp", "max", "min", "sup", "inf", "lim", "argmax", "argmin", "det"):
                issues.append(_issue(
                    rel_f, seg["line"], "warning", "MATH_UNESCAPED_OPERATOR",
                    f"Standard math operator '{op_name}' written without backslash in math mode.",
                    f"Use '\\{op_name}' for upright operator typography.",
                ))

    # 6. Table & float checks + resizebox anti-hack
    for macro_name in quality.get("table_resize_macros", ["resizebox", "scalebox", "adjustbox"]):
        pat = re.compile(rf"\\{re.escape(macro_name)}\b")
        for m in pat.finditer(masked_text):
            # Look ahead 400 chars for \begin{tabular or tabularx/longtable
            window = masked_text[m.start() : m.start() + 500]
            if re.search(r"\\begin\{(?:tabular\*?|tabularx|longtable)\}", window):
                ln = masked_text[: m.start()].count("\n") + 1
                issues.append(_issue(
                    rel_f, ln, "warning", "TABLE_RESIZEBOX_HACK",
                    f"Table wrapped in '\\{macro_name}' masks column overflow instead of fixing layout.",
                    "Replace scaling with tabularx (X columns), p{width}/\\makecell line wrapping, booktabs, adjusted \\tabcolsep, or longtable.",
                ))

    # Inspect tabular environments for column count overflow & vertical rules with booktabs
    for env in ("tabular", "tabularx", "longtable"):
        pat = re.compile(rf"\\begin\{{{env}\}}")
        for m in pat.finditer(masked_text):
            ln_start = masked_text[: m.start()].count("\n") + 1
            pos = m.end()
            while pos < len(masked_text) and masked_text[pos] in " \t\r\n":
                pos += 1
            # tabularx/tabular* have width {..} before colspec; longtable may have [pos]
            if env == "tabularx" and pos < len(masked_text) and masked_text[pos] == "{":
                cb_w = find_matching_brace(masked_text, pos)
                if cb_w != -1:
                    pos = cb_w + 1
                    while pos < len(masked_text) and masked_text[pos] in " \t\r\n":
                        pos += 1
            elif pos < len(masked_text) and masked_text[pos] == "[":
                eb = masked_text.find("]", pos + 1)
                if eb != -1:
                    pos = eb + 1
                    while pos < len(masked_text) and masked_text[pos] in " \t\r\n":
                        pos += 1

            if pos >= len(masked_text) or masked_text[pos] != "{":
                continue
            cb_spec = find_matching_brace(masked_text, pos)
            if cb_spec == -1:
                continue
            col_spec = masked_text[pos + 1 : cb_spec]
            declared_cols = _count_declared_columns(col_spec)

            end_tag = f"\\end{{{env}}}"
            end_pos = masked_text.find(end_tag, cb_spec + 1)
            if end_pos == -1:
                continue
            body = masked_text[cb_spec + 1 : end_pos]
            body_start_line = masked_text[: cb_spec + 1].count("\n") + 1

            if "|" in col_spec and re.search(r"\\(?:toprule|midrule|bottomrule)\b", body):
                issues.append(_issue(
                    rel_f, ln_start, "warning", "TABLE_VERTICAL_RULE_WITH_BOOKTABS",
                    "Table mixes vertical rules '|' in column spec with booktabs horizontal rules.",
                    "Remove '|' from the tabular column specification to follow three-line academic table style.",
                ))

            if declared_cols is not None:
                # Mask nested tabulars before row splitting
                cleaned_body = re.sub(r"\\begin\{tabular\}.*?\\end\{tabular\}", " NESTED_TAB ", body, flags=re.DOTALL)
                for rel_row_line, row_text in _split_top_level_rows(cleaned_body):
                    eff = _count_row_cells(row_text)
                    if eff > declared_cols:
                        issues.append(_issue(
                            rel_f, body_start_line + rel_row_line, "error", "TABLE_COLUMN_OVERFLOW",
                            f"Table row uses {eff} columns (& separators), exceeding declared {declared_cols} columns ('{col_spec}').",
                            "Align '&' count with the column specification or adjust column definition.",
                        ))

    # Inspect figure/table floats for caption/label/placement
    for float_env in ("table", "table*", "figure", "figure*"):
        pat = re.compile(rf"\\begin\{{{re.escape(float_env)}\}}(\s*\[([^\]]*)\])?(.*?)\\end\{{{re.escape(float_env)}\}}", re.DOTALL)
        for m in pat.finditer(masked_text):
            ln_f = masked_text[: m.start()].count("\n") + 1
            opt = (m.group(2) or "").strip()
            body = m.group(3)
            if opt == "H":
                issues.append(_issue(
                    rel_f, ln_f, "warning", "FLOAT_HARD_PLACEMENT_H",
                    f"Float '{float_env}' uses strict '[H]' placement, which can cause large whitespace gaps or page breaks.",
                    "Prefer '[htbp]' or '[tbp]' unless exact placement is strictly required.",
                ))
            if "\\caption" not in body:
                issues.append(_issue(
                    rel_f, ln_f, "warning", "FLOAT_MISSING_CAPTION",
                    f"Float '{float_env}' at line {ln_f} is missing \\caption{{...}}.",
                    "Add a descriptive \\caption{...} inside the float.",
                ))
            if "\\label" not in body:
                issues.append(_issue(
                    rel_f, ln_f, "warning", "FLOAT_MISSING_LABEL",
                    f"Float '{float_env}' at line {ln_f} is missing \\label{{...}}.",
                    "Add \\label{fig:...} or \\label{tab:...} after \\caption{...}.",
                ))

    # Collect labels, cites, refs for cross-file closure
    labels: List[Dict[str, Any]] = []
    cites: List[Dict[str, Any]] = []
    refs: List[Dict[str, Any]] = []

    for inv in extract_macro_invocations(masked_text, ("label",)):
        if inv["arg"]:
            labels.append({"key": inv["arg"], "file": rel_f, "line": inv["line"]})

    cite_macros = ("cite", "citep", "citet", "citealp", "citealt", "parencite", "textcite", "autocite", "nocite")
    for inv in extract_macro_invocations(masked_text, cite_macros):
        for k in [x.strip() for x in inv["arg"].split(",") if x.strip()]:
            cites.append({"key": k, "file": rel_f, "line": inv["line"]})

    ref_macros = ("ref", "eqref", "cref", "Cref", "autoref", "pageref")
    for inv in extract_macro_invocations(masked_text, ref_macros):
        for k in [x.strip() for x in inv["arg"].split(",") if x.strip()]:
            refs.append({"key": k, "file": rel_f, "line": inv["line"]})

    return issues, labels, cites, refs


def lint_project(
    project_dir: str | Path,
    main_tex: Optional[str] = None,
    probe_report: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run all 6 static lint checks across a LaTeX project and return structured findings."""
    project_path = Path(project_dir).resolve()
    rules = load_latex_rules()
    probe = probe_report or probe_environment_and_project(project_path, main_tex=main_tex)
    proj = probe["project"]

    issues: List[Dict[str, Any]] = []

    # 1. Missing assets from probe
    missing = proj.get("missing_files", {})
    for sub in missing.get("subfiles", []):
        issues.append(_issue(
            sub["file"], sub["line"], "error", "MISSING_SUBFILE",
            f"Included TeX file '{sub['target']}' does not exist.",
            f"Create '{sub['target']}' or fix the \\input/\\include path.",
        ))
    for fig in missing.get("figures", []):
        issues.append(_issue(
            fig["file"], fig["line"], "error", "MISSING_FIGURE",
            f"Figure file '{fig['target']}' referenced by \\includegraphics was not found.",
            "Verify filename, extension (.pdf/.png/.jpg), and \\graphicspath.",
        ))
    for bib in missing.get("bibs", []):
        issues.append(_issue(
            bib["file"], bib["line"], "error", "MISSING_BIB_FILE",
            f"Bibliography file '{bib['target']}' was not found.",
            "Place the .bib file in the project or fix \\bibliography/\\addbibresource.",
        ))
    for cls in missing.get("classes", []):
        issues.append(_issue(
            cls["file"], cls["line"], "error", "MISSING_CLASS_FILE",
            f"Document class '{cls['name']}' was not found locally or in TeX distribution.",
            f"Provide '{cls['name']}' in the project root or switch to a standard class.",
        ))

    # 2. Preamble packages & template rules
    pkg_names = [p["package"] for p in proj.get("packages_used", [])]
    template_name, template_profile = infer_template_profile(proj.get("documentclass"), pkg_names, rules)
    issues.extend(_check_preamble_packages(
        proj.get("packages_used", []),
        proj.get("documentclass"),
        template_name,
        template_profile,
        proj.get("recommended_engine", "pdflatex"),
        rules,
    ))

    # 3. Lint all project .tex files (prioritize dependency order, then any remaining .tex)
    ordered_rel = proj["files"].get("tex_dependency_order", [])
    all_rel = proj["files"].get("tex", [])
    tex_rels = ordered_rel + [r for r in all_rel if r not in ordered_rel]

    all_labels: List[Dict[str, Any]] = []
    all_cites: List[Dict[str, Any]] = []
    all_refs: List[Dict[str, Any]] = []
    combined_tex_text: List[str] = []

    for rel in tex_rels:
        tp = project_path / rel
        if not tp.is_file():
            continue
        txt, _ = read_text_safe(tp)
        combined_tex_text.append(txt)
        f_issues, f_labels, f_cites, f_refs = _lint_single_tex_file(tp, project_path, rules)
        issues.extend(f_issues)
        all_labels.extend(f_labels)
        all_cites.extend(f_cites)
        all_refs.extend(f_refs)

    # 4. Parse .bib files and verify citation/reference closures
    bib_paths = [project_path / rel for rel in proj["files"].get("bib", [])]
    bib_entries, bib_issues = _parse_bib_files(bib_paths, project_path)
    issues.extend(bib_issues)

    bib_keys = sorted(bib_entries.keys())
    for c in all_cites:
        if c["key"] not in bib_entries:
            matches = difflib.get_close_matches(c["key"], bib_keys, n=2, cutoff=0.45)
            hint = f"Did you mean: {', '.join(matches)}?" if matches else "Add the entry to your .bib file or correct the cite key."
            issues.append(_issue(
                c["file"], c["line"], "error", "UNRESOLVED_CITE_KEY",
                f"Citation key '{c['key']}' not found in project .bib files.",
                hint,
            ))

    label_map: Dict[str, Dict[str, Any]] = {}
    for lb in all_labels:
        if lb["key"] in label_map:
            first = label_map[lb["key"]]
            issues.append(_issue(
                lb["file"], lb["line"], "error", "DUPLICATE_LABEL",
                f"Duplicate \\label{{{lb['key']}}} (already defined at {first['file']}:{first['line']}).",
                "Rename one of the duplicate \\label keys.",
            ))
        else:
            label_map[lb["key"]] = lb

    label_keys = sorted(label_map.keys())
    for rf in all_refs:
        if rf["key"] not in label_map:
            matches = difflib.get_close_matches(rf["key"], label_keys, n=2, cutoff=0.45)
            hint = f"Did you mean: {', '.join(matches)}?" if matches else "Define matching \\label{...} or fix the reference key."
            issues.append(_issue(
                rf["file"], rf["line"], "error", "UNRESOLVED_REF_LABEL",
                f"Reference key '{rf['key']}' has no matching \\label{{...}}.",
                hint,
            ))

    # 5. Template required metadata check
    full_source = "\n".join(strip_tex_comment(ln) for txt in combined_tex_text for ln in txt.splitlines())
    main_rel = proj.get("main_tex") or (tex_rels[0] if tex_rels else "unknown")
    for req in template_profile.get("required_metadata", []):
        if req not in full_source:
            issues.append(_issue(
                main_rel, 1, "warning", "TEMPLATE_MISSING_METADATA",
                f"Template '{template_name}' typically requires '{req}', which was not found.",
                f"Add '{req}{{...}}' (or environment) according to the {template_name} template specification.",
            ))

    # Deduplicate identical issues and sort stably
    seen_sig: Set[Tuple[str, int, str, str]] = set()
    unique_issues: List[Dict[str, Any]] = []
    for iss in issues:
        sig = (iss["file"], iss["line"], iss["rule_id"], iss["message"])
        if sig not in seen_sig:
            seen_sig.add(sig)
            unique_issues.append(iss)

    sev_rank = {"error": 0, "warning": 1, "info": 2}
    unique_issues.sort(key=lambda x: (sev_rank.get(x["severity"], 9), x["file"], x["line"], x["rule_id"]))

    counts = {
        "error": sum(1 for x in unique_issues if x["severity"] == "error"),
        "warning": sum(1 for x in unique_issues if x["severity"] == "warning"),
        "info": sum(1 for x in unique_issues if x["severity"] == "info"),
    }

    return {
        "schema_version": "tex-lint-report/v1",
        "main_tex": proj.get("main_tex"),
        "template_profile": template_name,
        "recommended_engine": proj.get("recommended_engine"),
        "recommended_bib_backend": proj.get("recommended_bib_backend"),
        "passed": counts["error"] == 0,
        "summary": counts,
        "stats": {
            "tex_files_checked": len(tex_rels),
            "bib_entries": len(bib_entries),
            "labels": len(label_map),
            "citations_checked": len(all_cites),
            "refs_checked": len(all_refs),
        },
        "issues": unique_issues,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Static pre-compile LaTeX project linter.")
    parser.add_argument("project_dir", help="Path to LaTeX project directory")
    parser.add_argument("--main-tex", default=None, help="Optional explicit main .tex path")
    args = parser.parse_args(argv)
    report = lint_project(args.project_dir, main_tex=args.main_tex)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
