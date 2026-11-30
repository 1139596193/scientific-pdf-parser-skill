#!/usr/bin/env python3
"""Shared pure-stdlib utilities for LaTeX Skill deterministic engines."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


RULES_PATH = Path(__file__).resolve().parent.parent / "resources" / "latex_rules.json"

STANDARD_BUILTIN_CLASSES = {
    "article", "report", "book", "letter", "minimal", "slides", "proc",
    "standalone", "beamer", "memoir", "scrartcl", "scrreprt", "scrbook",
    "ctexart", "ctexrep", "ctexbook", "revtex4-1", "revtex4-2",
    "IEEEtran", "acmart", "llncs", "svjour3", "elsarticle", "sn-jnl",
}

IMAGE_EXTENSIONS = (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg")


def load_latex_rules(rules_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load latex_rules.json using stdlib json."""
    target = Path(rules_path) if rules_path else RULES_PATH
    with target.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def read_text_safe(path: Path) -> Tuple[str, str]:
    """Read text file cleanly, returning (text, detected_encoding)."""
    data = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8-replace"


def strip_tex_comment(line: str) -> str:
    """Return line content before the first unescaped % comment marker."""
    escaped = False
    for idx, ch in enumerate(line):
        if ch == "\\" and not escaped:
            escaped = True
            continue
        if ch == "%" and not escaped:
            return line[:idx]
        escaped = False
    return line


def strip_all_comments(text: str) -> str:
    """Strip unescaped % comments line by line while preserving line count."""
    return "\n".join(strip_tex_comment(ln) for ln in text.splitlines())


def contains_cjk(text: str) -> bool:
    """Check whether text contains CJK Unified Ideographs."""
    return bool(re.search(r"[\u4e00-\u9fff\u3400-\u4dbf]", text))


def find_matching_brace(text: str, open_idx: int) -> int:
    """Find matching '}' for '{' at open_idx, returning -1 if unbalanced."""
    if open_idx < 0 or open_idx >= len(text) or text[open_idx] != "{":
        return -1
    depth = 0
    escaped = False
    for idx in range(open_idx, len(text)):
        ch = text[idx]
        if ch == "\\" and not escaped:
            escaped = True
            continue
        if not escaped:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return idx
        escaped = False
    return -1


def extract_macro_invocations(text: str, macro_names: Tuple[str, ...]) -> List[Dict[str, Any]]:
    """Extract \\macro[opt]{arg} occurrences with 1-based line numbers from comment-stripped text."""
    lines = text.splitlines()
    stripped_lines = [strip_tex_comment(ln) for ln in lines]
    clean_text = "\n".join(stripped_lines)

    # Precompute line start offsets
    line_starts = [0]
    for ln in stripped_lines:
        line_starts.append(line_starts[-1] + len(ln) + 1)

    def offset_to_line(pos: int) -> int:
        lo, hi = 0, len(line_starts) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if line_starts[mid] <= pos:
                lo = mid + 1
            else:
                hi = mid - 1
        return max(1, hi + 1)

    name_alt = "|".join(re.escape(n) for n in macro_names)
    pattern = re.compile(rf"\\({name_alt})(?![A-Za-z@])")
    results: List[Dict[str, Any]] = []
    for m in pattern.finditer(clean_text):
        macro = m.group(1)
        pos = m.end()
        # Skip whitespace
        while pos < len(clean_text) and clean_text[pos] in " \t\r\n":
            pos += 1
        options = ""
        if pos < len(clean_text) and clean_text[pos] == "[":
            end_opt = clean_text.find("]", pos + 1)
            if end_opt != -1:
                options = clean_text[pos + 1 : end_opt]
                pos = end_opt + 1
                while pos < len(clean_text) and clean_text[pos] in " \t\r\n":
                    pos += 1
        arg = ""
        if pos < len(clean_text) and clean_text[pos] == "{":
            end_brace = find_matching_brace(clean_text, pos)
            if end_brace != -1:
                arg = clean_text[pos + 1 : end_brace]
        results.append({
            "macro": macro,
            "options": options.strip(),
            "arg": arg.strip(),
            "line": offset_to_line(m.start()),
            "offset": m.start(),
        })
    return results


def infer_template_profile(
    doc_class: Optional[str],
    packages: List[str],
    rules: Dict[str, Any],
) -> Tuple[str, Dict[str, Any]]:
    """Match detected documentclass/packages to a template profile in latex_rules.json."""
    profiles = rules.get("template_profiles", {})
    pkg_set = {p.lower() for p in packages}
    cls_lower = (doc_class or "").lower()

    for name, prof in profiles.items():
        style_markers = [s.lower() for s in prof.get("style_markers", [])]
        if style_markers and any(sm in pkg_set for sm in style_markers):
            return name, prof

    for name, prof in profiles.items():
        if name == "generic_article":
            continue
        classes = [c.lower() for c in prof.get("classes", [])]
        if cls_lower and cls_lower in classes:
            return name, prof

    return "generic_article", profiles.get("generic_article", {})


def relpath_posix(path: Path, base: Path) -> str:
    """Return forward-slash relative path string without leaking absolute prefixes."""
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return Path(os.path.relpath(path, base)).as_posix()
