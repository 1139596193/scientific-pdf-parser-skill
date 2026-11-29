#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
manuscript_builder.py - Multi-Genre Deliverable Assembler & Real-Data Chart Generator.

Top-level imports are strictly restricted to Python standard library and local stdlib modules.
Produces:
  1. methods_and_experiments.md (Compiled citations, scorecard, structured summary tables, Q-* list)
  2. methods_and_experiments.docx (Clean OOXML with native <w:tbl> tables & word/footnotes.xml)
  3. methods_and_experiments_redline.docx + change_diff_ledger.md (when author_draft exists)
  4. methods_and_experiments.tex (Embeddable booktabs LaTeX fragment with escaped non-math prose)
  5. 6 standalone reproducibility data files:
     - parameters_table.csv
     - datasets_splits_table.csv
     - baselines_results_table.csv
     - symbols_notation_table.csv
     - reproducibility_checklist.md
     - traceability_and_questions.md
  6. results_comparison_chart.png / .svg (strictly grounded in >=2 methods on a common metric; zero fabrication)
"""

import csv
import io
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

RESOURCES_DIR = os.path.normpath(os.path.join(SCRIPT_DIR, "..", "resources"))

import diff_engine
import docx_redline
import docx_renderer
import style_formatter


def _load_json_res(name: str) -> dict:
    p = os.path.join(RESOURCES_DIR, name)
    if not os.path.isfile(p):
        return {}
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_utf8_lf(path: str, content: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    clean = content.replace("\r\n", "\n").replace("\r", "\n")
    with open(path, "wb") as f:
        f.write(clean.encode("utf-8"))
    return path


def _write_csv_utf8(path: str, headers: list[str], rows: list[list[object]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(headers)
    for r in rows:
        writer.writerow(["" if v is None else str(v) for v in r])
    return _write_utf8_lf(path, buf.getvalue())


def _clean_heading_dedup(heading: str) -> str:
    return re.sub(r"^(\d+(?:\.\d+)*)\s+\1\b", r"\1", str(heading or "").strip())


def _compile_citations(sections: list[dict], references: list[dict], target_venue: str, language: str) -> tuple[list[dict], list[str], str]:
    """Compile [@cite_key] placeholders deterministically via style_formatter."""
    style_info = style_formatter.resolve_style_with_fallback(target_venue, language)
    eff_style = style_info.get("style", "ieee" if language != "zh" else "gbt7714_numeric")

    ref_by_key = {}
    for r in (references or []):
        keys_here = list(r.get("cite_keys", []) or [])
        for fld in ("cite_key", "source_locator", "canonical_id", "id"):
            if r.get(fld):
                keys_here.append(r[fld])
        for k in keys_here:
            ks = str(k).strip()
            if ks:
                ref_by_key[ks] = r

    cited_order: list[str] = []
    key_to_num: dict[str, int] = {}
    cite_re = re.compile(r"\[@([A-Za-z0-9_.:-]+(?:\s*,\s*@?[A-Za-z0-9_.:-]+)*)\]")

    def _register_key(k: str) -> int | None:
        if k not in ref_by_key:
            return None
        if k not in key_to_num:
            cited_order.append(k)
            key_to_num[k] = len(cited_order)
        return key_to_num[k]

    # Pre-scan in order of appearance
    for sec in sections:
        txt = sec.get("content_md", "")
        for m in cite_re.finditer(txt):
            for k in [x.strip().lstrip("@") for x in m.group(1).split(",") if x.strip()]:
                _register_key(k)

    if eff_style in ("apa7", "gbt7714_author_year"):
        cited_recs = [ref_by_key[k] for k in cited_order]
        cited_recs.sort(key=style_formatter.author_year_sort_key)
        style_formatter.assign_author_year_suffixes(cited_recs, eff_style)
        cited_order = [
            str((r.get("cite_keys") or [None])[0] or r.get("cite_key") or r.get("source_locator") or r.get("canonical_id") or r.get("id"))
            for r in cited_recs
        ]
        key_to_num = {k: i for i, k in enumerate(cited_order, 1)}

    compiled_sections = []
    for sec in sections:
        txt = sec.get("content_md", "")

        def _repl_md(m: re.Match) -> str:
            keys = [x.strip().lstrip("@") for x in m.group(1).split(",") if x.strip()]
            valid_recs = [ref_by_key[k] for k in keys if k in ref_by_key]
            if not valid_recs:
                return m.group(0)
            nums = [key_to_num[k] for k in keys if k in key_to_num]
            return style_formatter.format_intext_citation(valid_recs, eff_style, nums)

        c_txt = cite_re.sub(_repl_md, txt)
        new_sec = dict(sec)
        new_sec["heading_clean"] = _clean_heading_dedup(sec.get("title", sec.get("section_id", "")))
        new_sec["compiled_md"] = c_txt
        compiled_sections.append(new_sec)

    formatted_refs = []
    for idx, k in enumerate(cited_order, 1):
        formatted_refs.append(style_formatter.format_bibliography_entry(ref_by_key[k], eff_style, idx, language))

    return compiled_sections, formatted_refs, eff_style


def _escape_latex_prose(text: str) -> str:
    """Escape %, &, _, # outside $...$ and $$...$$ math blocks, format `code`, and convert [@k] -> \\cite{k}."""
    cite_re = re.compile(r"\[@([A-Za-z0-9_.:-]+(?:\s*,\s*@?[A-Za-z0-9_.:-]+)*)\]")
    text = cite_re.sub(
        lambda m: "\\cite{" + ",".join(x.strip().lstrip("@") for x in m.group(1).split(",") if x.strip()) + "}",
        text,
    )
    # Split preserving math blocks, inline code `...`, and \cite{...}
    parts = re.split(r"(\$\$[\s\S]*?\$\$|\$[^$\n]+\$|`[^`\n]+`|\\cite\{[^}]+\})", text)
    out = []
    for part in parts:
        if not part:
            continue
        if (part.startswith("$$") and part.endswith("$$")) or (part.startswith("$") and part.endswith("$")) or part.startswith("\\cite{"):
            out.append(part)
        elif part.startswith("`") and part.endswith("`") and len(part) >= 2:
            inner = part[1:-1].replace("\\", "\\textbackslash{}").replace("%", "\\%").replace("&", "\\&").replace("_", "\\_").replace("#", "\\#").replace("±", "$\\pm$")
            out.append(f"\\texttt{{{inner}}}")
        else:
            esc = part.replace("\\", "\\textbackslash{}")
            esc = esc.replace("%", "\\%").replace("&", "\\&").replace("_", "\\_").replace("#", "\\#")
            esc = esc.replace("±", "$\\pm$")
            esc = re.sub(r"\*\*([^*]+)\*\*", r"\\textbf{\1}", esc)
            esc = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\\textit{\1}", esc)
            out.append(esc)
    return "".join(out)


def _escape_latex_cell(val: object) -> str:
    s = str(val if val is not None else "")
    s = s.replace("\\", "\\textbackslash{}").replace("%", "\\%").replace("&", "\\&").replace("_", "\\_").replace("#", "\\#")
    return s.replace("±", "$\\pm$")


def _build_table_rows(state: dict, templates_spec: dict, lang: str) -> dict:
    ledger = state.get("experiment_ledger", {})
    conflicts = state.get("conflicts", [])
    conflict_param_ids = {c.get("param_id") for c in conflicts if c.get("param_id")}
    conflict_metric_keys = {(c.get("method"), c.get("metric")) for c in conflicts}
    is_zh = (lang == "zh")

    # 1. Parameters table
    param_rows_csv = []
    param_rows_tbl = []
    for p in ledger.get("parameters", []):
        raw_names = sorted({str(o.get("raw_name", p.get("name"))) for o in p.get("all_observations", [])})
        c_flag = "CONFLICT" if (p.get("status") == "CONFLICT" or p.get("param_id") in conflict_param_ids) else "VERIFIED"
        param_rows_csv.append([
            p.get("name", ""),
            "; ".join(raw_names),
            p.get("value", ""),
            p.get("unit", ""),
            p.get("domain", ""),
            p.get("target_scope", ""),
            p.get("source_ref", ""),
            c_flag,
        ])
        param_rows_tbl.append([
            p.get("param_id", ""),
            p.get("name", ""),
            p.get("domain", ""),
            str(p.get("value", "")),
            p.get("unit", ""),
            p.get("target_scope", ""),
            p.get("source_ref", ""),
            c_flag,
        ])

    # 2. Datasets & splits table
    ds_rows_csv = []
    ds_rows_tbl = []
    for ds in ledger.get("datasets_splits", []):
        ds_rows_csv.append([
            ds.get("name", ""),
            ds.get("version", ""),
            ds.get("size", ""),
            ds.get("preprocessing", ""),
            ds.get("split_ratio", ""),
            ds.get("split_method", ""),
            ds.get("subset_roles", ""),
            ds.get("source_ref", ""),
            "DISCLOSED" if ds.get("version") != "unspecified" else "NEEDS_CONFIRM",
        ])
        ds_rows_tbl.append([
            ds.get("dataset_id", ""),
            ds.get("name", ""),
            ds.get("version", ""),
            ds.get("size", ""),
            ds.get("preprocessing", ""),
            ds.get("split_ratio", ""),
            ds.get("split_method", ""),
            ds.get("subset_roles", ""),
            ds.get("source_ref", ""),
        ])

    # 3. Baselines & results table
    base_budget_map = {(b.get("method_name"), b.get("metric")): b for b in ledger.get("baselines_controls", [])}
    base_rows_csv = []
    base_rows_tbl = []
    for rm in ledger.get("reported_metrics", []):
        mname = rm.get("method", "")
        metric = rm.get("metric", "")
        b_info = base_budget_map.get((mname, metric), {})
        eq_b = b_info.get("equal_budget_status", "unverified")
        b_ver = b_info.get("baseline_version", "from_table")
        c_flag = "CONFLICT" if ((mname, metric) in conflict_metric_keys or b_info.get("verification_status") == "CONFLICT") else "VERIFIED"
        base_rows_csv.append([
            mname,
            b_ver,
            metric,
            rm.get("mean", ""),
            rm.get("std", ""),
            rm.get("n", ""),
            eq_b,
            rm.get("table_ref", ""),
            c_flag,
        ])
        base_rows_tbl.append([
            mname,
            b_ver,
            eq_b,
            f"{metric}: {rm.get('mean')} ± {rm.get('std')} (n={rm.get('n')})",
            b_info.get("stats_method", "mean±std"),
            rm.get("table_ref", ""),
            c_flag,
        ])

    # 4. Symbols table
    sym_rows_csv = []
    sym_rows_tbl = []
    for sy in ledger.get("symbols_notation", []):
        sym_rows_csv.append([
            sy.get("symbol", ""),
            sy.get("definition", ""),
            sy.get("first_seen", ""),
            sy.get("consistency_status", ""),
        ])
        sym_rows_tbl.append([
            sy.get("symbol", ""),
            sy.get("definition", ""),
            sy.get("unit_or_domain", ""),
            sy.get("first_seen", ""),
            sy.get("consistency_status", ""),
        ])

    # 5. Reproducibility checklist rows
    sc = state.get("reproducibility_scorecard", {})
    chk_rows_tbl = []
    run_cmds = "; ".join(c.get("command", "") for c in ledger.get("reproducibility_limits", {}).get("run_commands", []))
    q_by_elem = {}
    for q in state.get("author_questions", []):
        q_by_elem.setdefault(q.get("category", ""), []).append(q.get("question_id", ""))
    for eid, edata in sc.get("elements", {}).items():
        for cname, ok in edata.get("checks", {}).items():
            chk_rows_tbl.append([
                eid,
                cname,
                "PASS" if ok else "GAP/NEED_CONFIRM",
                run_cmds if (eid == "reproducibility_and_limits" and cname == "run_commands" and run_cmds) else ("Verified in ledger" if ok else "See traceability_and_questions.md"),
                ", ".join(state.get("author_questions", [{}])[0:1][0].get("question_id", "") for _ in [0] if not ok and state.get("author_questions")) if not ok else "-",
            ])

    # 6. Author questions table
    q_rows_tbl = []
    for q in state.get("author_questions", []):
        q_rows_tbl.append([
            q.get("question_id", ""),
            q.get("priority", ""),
            q.get("category", ""),
            ", ".join(q.get("linked_ids", [])),
            q.get("question_text", ""),
            q.get("expected_reply_format", ""),
        ])

    spec_tbls = templates_spec.get("structured_tables_spec", {})
    hdr_key = "header_zh" if is_zh else "header_en"
    cap_key = "caption_zh" if is_zh else "caption_en"

    def _headers(tkey: str, default_cols: list[str]) -> list[str]:
        cols = spec_tbls.get(tkey, {}).get("columns", [])
        return [c.get(hdr_key, c.get("header_en", c["key"])) for c in cols] if cols else default_cols

    return {
        "parameters_csv_rows": param_rows_csv,
        "datasets_csv_rows": ds_rows_csv,
        "baselines_csv_rows": base_rows_csv,
        "symbols_csv_rows": sym_rows_csv,
        "tbl_parameters": {
            "caption": spec_tbls.get("parameters_table", {}).get(cap_key, "Table 1. Parameters"),
            "headers": _headers("parameters_table", ["ID", "Parameter", "Domain", "Value", "Unit", "Scope", "Source", "Status"]),
            "rows": param_rows_tbl,
        },
        "tbl_datasets": {
            "caption": spec_tbls.get("datasets_splits_table", {}).get(cap_key, "Table 2. Datasets & Splits"),
            "headers": _headers("datasets_splits_table", ["ID", "Dataset", "Version", "Size", "Preprocessing", "Split Ratio", "Split Method", "Subset Roles", "Source"]),
            "rows": ds_rows_tbl,
        },
        "tbl_baselines": {
            "caption": spec_tbls.get("baselines_results_table", {}).get(cap_key, "Table 3. Baselines & Results"),
            "headers": _headers("baselines_results_table", ["Method", "Version", "Equal Budget", "Metrics", "Stats", "Source", "Verification"]),
            "rows": base_rows_tbl,
        },
        "tbl_symbols": {
            "caption": spec_tbls.get("symbols_notation_table", {}).get(cap_key, "Table 4. Symbols"),
            "headers": _headers("symbols_notation_table", ["Symbol", "Definition", "Unit", "First Seen", "Consistency"]),
            "rows": sym_rows_tbl,
        },
        "tbl_checklist": {
            "caption": spec_tbls.get("reproducibility_checklist", {}).get(cap_key, "Table 5. Reproducibility Checklist"),
            "headers": _headers("reproducibility_checklist", ["Element", "Item", "Status", "Evidence", "Linked Q-ID"]),
            "rows": chk_rows_tbl,
        },
        "tbl_questions": {
            "caption": spec_tbls.get("author_questions_table", {}).get(cap_key, "Table 6. Author Questions"),
            "headers": _headers("author_questions_table", ["Q-ID", "Priority", "Category", "Linked IDs", "Question", "Reply Format"]),
            "rows": q_rows_tbl,
        },
    }


def _select_chart_series(reported_metrics: list[dict]) -> tuple[str | None, list[dict], str]:
    """Select one common metric shared by >= 2 distinct methods with real numeric values."""
    by_metric: dict[str, list[dict]] = {}
    for rm in reported_metrics:
        m = str(rm.get("metric", "")).strip()
        if not m or not isinstance(rm.get("mean"), (int, float)):
            continue
        by_metric.setdefault(m, []).append(rm)

    candidates = [(m, rows) for m, rows in by_metric.items() if len({r.get("method") for r in rows}) >= 2]
    if not candidates:
        return None, [], "Requires >=2 distinct methods sharing at least 1 verified metric in reported_metrics."

    # Prefer highest total run count, then first common metric
    candidates.sort(key=lambda x: (-sum(int(r.get("n", 1)) for r in x[1]), x[0]))
    best_metric, best_rows = candidates[0]
    # Deduplicate by method name
    dedup = {}
    for r in best_rows:
        dedup[r["method"]] = r
    return best_metric, list(dedup.values()), ""


def _generate_comparison_chart(output_dir: str, state: dict, emit_chart: str = "auto") -> dict:
    """Generate real-data comparison chart (PNG via matplotlib or stdlib SVG fallback), zero fabrication."""
    if emit_chart == "never":
        return {"generated": False, "path": None, "format": None, "reason": "Skipped by --emit-chart=never."}

    reported = state.get("experiment_ledger", {}).get("reported_metrics", [])
    metric_name, series, skip_reason = _select_chart_series(reported)
    if not series:
        return {"generated": False, "path": None, "format": None, "reason": skip_reason}

    direction = series[0].get("direction", "higher_is_better")
    dir_label = "Higher is better ↑" if direction == "higher_is_better" else "Lower is better ↓"
    tbl_src = os.path.basename(str(series[0].get("table_ref", "raw_table")).split("::")[0])
    n_runs = ", ".join(f"{r['method']}: n={r['n']}" for r in series)
    caption = f"Source: {tbl_src} ({n_runs}) | {dir_label}"

    methods = [str(r["method"]) for r in series]
    means = [float(r["mean"]) for r in series]
    stds = [float(r.get("std", 0.0) or 0.0) for r in series]

    # Try matplotlib dynamically inside function
    png_path = os.path.join(output_dir, "results_comparison_chart.png")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        plt.rcParams["axes.unicode_minus"] = False
        fig, ax = plt.subplots(figsize=(6.8, 4.2), dpi=300)
        x = list(range(len(methods)))
        colors = ["#1E3A8A" if i == 0 else "#64748B" for i in range(len(methods))]
        bars = ax.bar(x, means, yerr=stds, capsize=5, width=0.52, color=colors, edgecolor="#0F172A", linewidth=0.8, error_kw={"elinewidth": 1.2, "ecolor": "#0F172A"})
        ax.set_xticks(x)
        ax.set_xticklabels(methods, fontsize=10)
        ax.set_ylabel(f"{metric_name} ({dir_label})", fontsize=10)
        ax.set_title(f"Verified Comparison on {metric_name} (Mean ± Std)", fontsize=11, fontweight="bold", pad=10)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        y_top = max(m + s for m, s in zip(means, stds))
        ax.set_ylim(0, max(1.0, y_top * 1.18))
        for b, m, s in zip(bars, means, stds):
            ax.text(b.get_x() + b.get_width() / 2.0, m + s + y_top * 0.025, f"{m:.2f}±{s:.2f}", ha="center", va="bottom", fontsize=9)
        fig.text(0.5, 0.01, caption, ha="center", fontsize=8, color="#475569")
        plt.tight_layout(rect=[0, 0.05, 1, 1])
        fig.savefig(png_path, dpi=300)
        plt.close(fig)
        if os.path.isfile(png_path) and os.path.getsize(png_path) > 0:
            return {"generated": True, "path": png_path, "format": "png", "backend": "matplotlib_300dpi", "metric": metric_name, "caption": caption}
    except Exception:
        pass

    # Pure stdlib SVG fallback
    svg_path = os.path.join(output_dir, "results_comparison_chart.svg")
    w, h = 640, 380
    pad_l, pad_r, pad_t, pad_b = 70, 30, 50, 75
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b
    max_v = max([m + s for m, s in zip(means, stds)] + [1.0]) * 1.18
    bar_slot = plot_w / max(1, len(methods))
    bar_w = min(80.0, bar_slot * 0.52)

    svg_elems = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{w/2}" y="26" text-anchor="middle" font-family="sans-serif" font-size="14" font-weight="bold" fill="#0f172a">Verified Comparison on {metric_name} ({dir_label})</text>',
        f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{w - pad_r}" y2="{pad_t + plot_h}" stroke="#0f172a" stroke-width="1.5"/>',
        f'<line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{pad_t + plot_h}" stroke="#0f172a" stroke-width="1.5"/>',
    ]
    for idx, (mname, mv, sv) in enumerate(zip(methods, means, stds)):
        cx = pad_l + (idx + 0.5) * bar_slot
        bh = (mv / max_v) * plot_h
        by = pad_t + plot_h - bh
        fill = "#1e3a8a" if idx == 0 else "#64748b"
        svg_elems.append(f'<rect x="{cx - bar_w/2:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" fill="{fill}" stroke="#0f172a"/>')
        if sv > 0:
            err_px = (sv / max_v) * plot_h
            svg_elems.append(f'<line x1="{cx:.1f}" y1="{by - err_px:.1f}" x2="{cx:.1f}" y2="{by + err_px:.1f}" stroke="#0f172a" stroke-width="1.5"/>')
            svg_elems.append(f'<line x1="{cx - 7:.1f}" y1="{by - err_px:.1f}" x2="{cx + 7:.1f}" y2="{by - err_px:.1f}" stroke="#0f172a" stroke-width="1.5"/>')
            svg_elems.append(f'<line x1="{cx - 7:.1f}" y1="{by + err_px:.1f}" x2="{cx + 7:.1f}" y2="{by + err_px:.1f}" stroke="#0f172a" stroke-width="1.5"/>')
        svg_elems.append(f'<text x="{cx:.1f}" y="{by - (sv/max_v)*plot_h - 6:.1f}" text-anchor="middle" font-family="sans-serif" font-size="11" fill="#0f172a">{mv:.2f}±{sv:.2f}</text>')
        svg_elems.append(f'<text x="{cx:.1f}" y="{pad_t + plot_h + 20}" text-anchor="middle" font-family="sans-serif" font-size="12" fill="#0f172a">{mname}</text>')
    svg_elems.append(f'<text x="{w/2}" y="{h - 14}" text-anchor="middle" font-family="sans-serif" font-size="10" fill="#475569">{caption}</text>')
    svg_elems.append("</svg>\n")
    _write_utf8_lf(svg_path, "\n".join(svg_elems))
    return {"generated": True, "path": svg_path, "format": "svg", "backend": "stdlib_svg", "metric": metric_name, "caption": caption}


def _md_table(headers: list[str], rows: list[list[object]], max_rows: int = 40) -> str:
    if not headers:
        return ""
    safe_rows = rows[:max_rows] if rows else [["(none)" if i == 0 else "-" for i in range(len(headers))]]
    lines = [
        "| " + " | ".join(str(h).replace("|", "\\|") for h in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for r in safe_rows:
        cells = [str(c if c is not None else "").replace("\n", " ").replace("|", "\\|") for c in r]
        if len(cells) < len(headers):
            cells.extend([""] * (len(headers) - len(cells)))
        lines.append("| " + " | ".join(cells[:len(headers)]) + " |")
    return "\n".join(lines)


def build_deliverables(state: dict, audit_report: dict, output_dir: str, emit_chart: str = "auto") -> dict:
    """Assemble all manuscripts, structured CSV/MD files, Redline DOCX, LaTeX, and chart."""
    os.makedirs(output_dir, exist_ok=True)
    meta = state.get("meta", {})
    lang = meta.get("language", "en")
    is_zh = (lang == "zh")
    target_venue = meta.get("target_venue", "unknown")
    case_id = meta.get("case_id", "unknown")

    style_profiles = _load_json_res("style_profiles.json")
    templates_spec = _load_json_res("templates_spec.json")
    references = state.get("references", [])

    compiled_sections, formatted_refs, eff_style = _compile_citations(
        state.get("sections", []),
        references,
        target_venue,
        lang,
    )

    tbls = _build_table_rows(state, templates_spec, lang)
    sc = state.get("reproducibility_scorecard", {})
    ledger = state.get("experiment_ledger", {})

    # 1. Write 4 CSV files
    csv_params = _write_csv_utf8(
        os.path.join(output_dir, "parameters_table.csv"),
        ["canonical_name", "raw_names", "value", "unit", "domain", "target_scope", "source_ref", "conflict_flag"],
        tbls["parameters_csv_rows"],
    )
    csv_datasets = _write_csv_utf8(
        os.path.join(output_dir, "datasets_splits_table.csv"),
        ["name", "version", "size", "preprocessing", "split_ratio", "split_method", "subset_roles", "source_ref", "status"],
        tbls["datasets_csv_rows"],
    )
    csv_baselines = _write_csv_utf8(
        os.path.join(output_dir, "baselines_results_table.csv"),
        ["method", "version", "metric", "mean", "std", "n_runs", "equal_budget_status", "source_ref", "conflict_flag"],
        tbls["baselines_csv_rows"],
    )
    csv_symbols = _write_csv_utf8(
        os.path.join(output_dir, "symbols_notation_table.csv"),
        ["symbol", "meaning", "context_ref", "status"],
        tbls["symbols_csv_rows"],
    )

    # 2. reproducibility_checklist.md
    run_cmds = ledger.get("reproducibility_limits", {}).get("run_commands", [])
    cmd_block = "\n".join(f"{c.get('command', '')}  # {c.get('source_ref', '')}" for c in run_cmds) or "# [AUTHOR_CONFIRM: execution command not found in inputs]"
    sc_rows = [
        [eid, ed.get("weight", ""), f"{ed.get('passed_checks')}/{ed.get('total_checks')}", f"{ed.get('score_pct')}%"]
        for eid, ed in sc.get("elements", {}).items()
    ]
    chk_md_parts = [
        f"# {'可复现性核查清单与就绪度评分卡' if is_zh else 'Reproducibility Checklist & Readiness Scorecard'} ({case_id})",
        "",
        f"- **Readiness Score**: `{sc.get('readiness_score_pct', 0)}%` (`verified={sc.get('verified_count', 0)}`, `conflicted={sc.get('conflicted_count', 0)}`, `missing={sc.get('missing_count', 0)}`)",
        "",
        "## 1. Six-Element Scorecard",
        _md_table(["Element", "Weight", "Passed/Total", "Score"], sc_rows),
        "",
        "## 2. Detailed Verification Checklist",
        _md_table(tbls["tbl_checklist"]["headers"], tbls["tbl_checklist"]["rows"]),
        "",
        "## 3. Reproducibility Commands",
        "```bash",
        cmd_block,
        "```",
    ]
    chk_path = _write_utf8_lf(os.path.join(output_dir, "reproducibility_checklist.md"), "\n".join(chk_md_parts) + "\n")

    # 3. traceability_and_questions.md
    conflicts = state.get("conflicts", [])
    leakage = state.get("leakage_risks", [])
    questions = state.get("author_questions", [])
    tr_parts = [
        f"# {'溯源台账、冲突仲裁与作者追问清单' if is_zh else 'Traceability Ledger, Conflicts & Author Questions'} ({case_id})",
        "",
        "## 1. Parameter Provenance",
        _md_table(tbls["tbl_parameters"]["headers"], tbls["tbl_parameters"]["rows"]),
        "",
        "## 2. Conflicts Ledger (CONFLICT-*)",
        _md_table(
            ["Conflict ID", "Type", "Recommended", "Recommended Source", "Status", "Summary"],
            [[c.get("conflict_id"), c.get("conflict_type"), c.get("recommended_value"), c.get("recommended_source"), c.get("resolution_status"), c.get("summary")] for c in conflicts],
        ),
        "",
        "## 3. Data Leakage & Fairness Audit (LEAKAGE-*)",
        _md_table(
            ["Leakage ID", "Rule", "Severity", "Source Ref", "Detail"],
            [[l.get("leakage_id"), l.get("rule_id"), l.get("severity"), l.get("source_ref"), l.get("detail")] for l in leakage],
        ),
        "",
        "## 4. Author Confirmation Questions (Sorted P0 -> P1 -> P2)",
        _md_table(tbls["tbl_questions"]["headers"], tbls["tbl_questions"]["rows"]),
        "",
        "## 5. Change Log",
        _md_table(
            ["Seq", "Timestamp", "Action", "Updated", "Note"],
            [[cl.get("seq"), cl.get("timestamp"), cl.get("action"), ", ".join(cl.get("updated_items", [])), cl.get("note", "")] for cl in state.get("change_log", [])],
        ),
    ]
    trace_path = _write_utf8_lf(os.path.join(output_dir, "traceability_and_questions.md"), "\n".join(tr_parts) + "\n")

    # 4. methods_and_experiments.md
    doc_title = "方法与实验章节" if is_zh else "Methods and Experiments"
    md_parts = [f"# {doc_title}", ""]
    for sec in compiled_sections:
        body = (sec.get("compiled_md") or "").strip()
        if not body:
            continue
        md_parts.append(f"## {sec['heading_clean']}")
        md_parts.append("")
        md_parts.append(body)
        md_parts.append("")

    md_parts.extend([
        f"## {'附表与可复现核查摘要' if is_zh else 'Structured Summary Tables & Reproducibility Scorecard'}",
        "",
        f"**Readiness Score**: `{sc.get('readiness_score_pct', 0)}%` | **Style**: `{eff_style}`",
        "",
        _md_table(["Element", "Weight", "Passed/Total", "Score"], sc_rows),
        "",
        f"### {tbls['tbl_parameters']['caption']}",
        _md_table(tbls["tbl_parameters"]["headers"], tbls["tbl_parameters"]["rows"]),
        "",
        f"### {tbls['tbl_datasets']['caption']}",
        _md_table(tbls["tbl_datasets"]["headers"], tbls["tbl_datasets"]["rows"]),
        "",
        f"### {tbls['tbl_baselines']['caption']}",
        _md_table(tbls["tbl_baselines"]["headers"], tbls["tbl_baselines"]["rows"]),
        "",
        f"### {tbls['tbl_symbols']['caption']}",
        _md_table(tbls["tbl_symbols"]["headers"], tbls["tbl_symbols"]["rows"]),
        "",
        f"### {tbls['tbl_questions']['caption']}",
        _md_table(tbls["tbl_questions"]["headers"], tbls["tbl_questions"]["rows"]),
    ])
    if formatted_refs:
        md_parts.extend(["", f"## {'参考文献' if is_zh else 'References'}", ""])
        md_parts.extend(f"{i}. {r}" if not re.match(r"^\[\d+\]", r) else r for i, r in enumerate(formatted_refs, 1))
    md_path = _write_utf8_lf(os.path.join(output_dir, "methods_and_experiments.md"), "\n".join(md_parts) + "\n")

    # 5. methods_and_experiments.docx (Clean OOXML via docx_renderer)
    footnotes = []
    fn_targets = []  # (fn_id, keywords_tuple)
    fn_idx = 1
    for c in conflicts[:6]:
        footnotes.append({"id": fn_idx, "text": f"{c.get('conflict_id')}: {c.get('summary')}"})
        kws = tuple(x for x in (str(c.get("name", "")).lower(), str(c.get("metric", "")).lower(), str(c.get("conflict_id", "")).lower()) if x)
        fn_targets.append((fn_idx, kws))
        fn_idx += 1
    for l in leakage[:4]:
        footnotes.append({"id": fn_idx, "text": f"{l.get('leakage_id')} ({l.get('source_ref')}): {l.get('detail')}"})
        fn_targets.append((fn_idx, ("leakage", "泄露", "fit_transform", "split", str(l.get("leakage_id", "")).lower())))
        fn_idx += 1
    if not footnotes and state.get("author_questions"):
        for q in state["author_questions"][:3]:
            footnotes.append({"id": fn_idx, "text": f"{q.get('question_id')} ({q.get('priority')}): {q.get('question_text')}"})
            fn_targets.append((fn_idx, (str(q.get("question_id", "")).lower(),)))
            fn_idx += 1

    used_fn_ids: set[int] = set()
    docx_sections = []
    for sec in compiled_sections:
        body = (sec.get("compiled_md") or "").strip()
        if not body:
            continue
        # Strip inline markdown backticks so DOCX prose renders cleanly without stray ` characters
        body_clean = re.sub(r"`([^`\n]+)`", r"\1", body)
        paras = [p.strip() for p in re.split(r"\n{2,}", body_clean) if p.strip()]
        for p_i, p_txt in enumerate(paras):
            p_low = p_txt.lower()
            matched_here = []
            for fid, kws in fn_targets:
                if fid in used_fn_ids:
                    continue
                if any(kw and kw in p_low for kw in kws):
                    matched_here.append(fid)
                    used_fn_ids.add(fid)
            if matched_here:
                paras[p_i] = p_txt + " " + " ".join(f"[fn:{fid}]" for fid in matched_here)
        sec_obj = {
            "heading": sec["heading_clean"],
            "level": 1,
            "paragraphs": paras,
            "tables": [],
        }
        docx_sections.append(sec_obj)

    # Ensure any remaining unplaced footnotes are attached to the Structured Summary intro paragraph
    remaining_fns = [fn["id"] for fn in footnotes if fn["id"] not in used_fn_ids]
    rem_fn_str = (" " + " ".join(f"[fn:{fid}]" for fid in remaining_fns)) if remaining_fns else ""

    # Append structured 3-line tables as separate captioned subsections in DOCX
    docx_sections.append({
        "heading": "结构化核查表与作者确认清单" if is_zh else "Structured Reproducibility Tables & Author Checklist",
        "level": 1,
        "paragraphs": [
            f"Reproducibility Readiness Score: {sc.get('readiness_score_pct', 0)}% (verified={sc.get('verified_count', 0)}, conflicted={sc.get('conflicted_count', 0)}, missing={sc.get('missing_count', 0)}).{rem_fn_str}"
        ],
        "tables": [],
    })
    for tkey, hl in (
        ("tbl_parameters", False),
        ("tbl_datasets", False),
        ("tbl_symbols", False),
        ("tbl_checklist", False),
        ("tbl_questions", False),
    ):
        t_obj = tbls[tkey]
        if t_obj["rows"]:
            docx_sections.append({
                "heading": t_obj["caption"],
                "level": 2,
                "paragraphs": [],
                "tables": [{
                    "headers": t_obj["headers"],
                    "rows": t_obj["rows"],
                    "highlight_last_row": hl,
                }],
            })

    comp_tbl = None
    if tbls["tbl_baselines"]["rows"]:
        comp_tbl = {
            "caption": tbls["tbl_baselines"]["caption"],
            "headers": tbls["tbl_baselines"]["headers"],
            "rows": tbls["tbl_baselines"]["rows"],
            "highlight_last_row": True,
        }

    docx_clean_path = os.path.join(output_dir, "methods_and_experiments.docx")
    docx_clean_res = docx_renderer.write_intro_rw_docx(
        output_path=docx_clean_path,
        title=doc_title,
        sections=docx_sections,
        comparison_table=comp_tbl,
        references=formatted_refs,
        footnotes=footnotes,
        language=lang,
        annotated=False,
        style_mode=eff_style,
    )

    # 6. methods_and_experiments_redline.docx + change_diff_ledger.md (if author_draft exists)
    redline_path = None
    redline_res = None
    diff_ledger_path = None
    raw_draft_blocks = state.get("ingest_summary", {}).get("author_draft_blocks", [])
    if state.get("ingest_summary", {}).get("has_author_draft") or raw_draft_blocks:
        orig_text = "\n\n".join(b.get("text", "") for b in raw_draft_blocks if b.get("text"))
        final_text = "\n\n".join(s.get("compiled_md", "") for s in compiled_sections if s.get("compiled_md"))
        orig_sents = [x.strip() for x in re.split(r"\n+", orig_text) if x.strip()]
        final_paras = [x.strip() for x in re.split(r"\n{2,}", final_text) if x.strip()]

        blocks = []
        sent_records = []
        max_len = max(len(orig_sents), len(final_paras), 1)
        for idx in range(max_len):
            src_s = orig_sents[idx] if idx < len(orig_sents) else ""
            new_s = final_paras[idx] if idx < len(final_paras) else ""
            if not src_s and not new_s:
                continue
            sid = f"S{idx+1:02d}"
            diff_info = diff_engine.compute_sentence_diff(src_s, new_s)
            blocks.append({
                "block_type": "paragraph",
                "sentence_slots": [{"sentence_id": sid, "source_text": src_s}],
            })
            sent_records.append({
                "sentence_id": sid,
                "source_text": src_s,
                "polished_text": new_s,
                "edit_types": ["provenance_alignment"] if diff_info["is_changed"] else ["minimal_preserve"],
                "reason": "Grounded against engineering truth sources and disclosure rules." if diff_info["is_changed"] else "Preserved verbatim.",
                "diff": diff_info,
            })

        redline_path = os.path.join(output_dir, "methods_and_experiments_redline.docx")
        docx_redline.generate_redline_docx(
            out_path=redline_path,
            title=doc_title,
            blocks=blocks,
            sentence_records=sent_records,
            audit_summary={
                "total_sentences": len(sent_records),
                "edited_sentences": sum(1 for r in sent_records if r["diff"]["is_changed"]),
                "unchanged_sentences": sum(1 for r in sent_records if not r["diff"]["is_changed"]),
                "mean_edit_ratio": round(sum(r["diff"]["edit_ratio"] for r in sent_records) / max(1, len(sent_records)), 3),
                "overall_audit_score": sc.get("readiness_score_pct", 0),
                "high_count": audit_report.get("actionable_high_count", 0),
            },
            metadata={"case_id": case_id},
        )
        expect_tc = any(op.get("op") in ("insert", "delete", "replace") for r in sent_records for op in r["diff"]["diff_ops"])
        redline_verify = docx_redline.verify_docx_package(redline_path, expect_track_changes=expect_tc)
        redline_res = {"output_path": redline_path, "verification": redline_verify}

        # Write change_diff_ledger.md
        diff_lines = [
            f"# {'草稿到终稿改稿差异账本' if is_zh else 'Draft-to-Final Change Diff Ledger'} ({case_id})",
            "",
            _md_table(
                ["ID", "Changed", "Edit Ratio", "Inline Diff", "Reason"],
                [[r["sentence_id"], r["diff"]["is_changed"], r["diff"]["edit_ratio"], r["diff"]["inline_diff"][:240], r["reason"]] for r in sent_records],
            ),
        ]
        diff_ledger_path = _write_utf8_lf(os.path.join(output_dir, "change_diff_ledger.md"), "\n".join(diff_lines) + "\n")

    # 7. methods_and_experiments.tex (embeddable LaTeX fragment with booktabs)
    tex_lines = [
        "% Embeddable LaTeX section fragment generated by task_05_methods_exp",
        "% Host preamble requirement: \\usepackage{booktabs}",
        f"\\section{{{_escape_latex_cell(doc_title)}}}",
        "",
    ]
    for sec in compiled_sections:
        # Use raw content_md so [@cite_key] becomes native \cite{cite_key}
        raw_body = (sec.get("content_md") or sec.get("compiled_md") or "").strip()
        if not raw_body:
            continue
        sub_title = re.sub(r"^(?:\d+(?:\.\d+)*\.?\s+|[IVX]+\.\s+)", "", sec["heading_clean"]).strip()
        tex_lines.append(f"\\subsection{{{_escape_latex_cell(sub_title)}}}")
        for para in re.split(r"\n{2,}", raw_body):
            if para.strip():
                tex_lines.append(_escape_latex_prose(para.strip()))
                tex_lines.append("")

    def _emit_latex_booktabs(tbl_obj: dict, label: str):
        if not tbl_obj["rows"]:
            return []
        cols = tbl_obj["headers"]
        col_spec = "l" * len(cols)
        clean_cap = re.sub(r"^(?:Table\s+\d+\.?\s*|表\s*\d+\s*)", "", tbl_obj["caption"], flags=re.I).strip()
        out = [
            "\\begin{table}[htbp]",
            "\\centering",
            f"\\caption{{{_escape_latex_cell(clean_cap)}}}",
            f"\\label{{{label}}}",
            f"\\begin{{tabular}}{{{col_spec}}}",
            "\\toprule",
            " & ".join(_escape_latex_cell(c) for c in cols) + " \\\\",
            "\\midrule",
        ]
        for r in tbl_obj["rows"][:30]:
            out.append(" & ".join(_escape_latex_cell(c) for c in r[:len(cols)]) + " \\\\")
        out.extend(["\\bottomrule", "\\end{tabular}", "\\end{table}", ""])
        return out

    tex_lines.extend(_emit_latex_booktabs(tbls["tbl_parameters"], "tab:parameters"))
    tex_lines.extend(_emit_latex_booktabs(tbls["tbl_baselines"], "tab:baselines"))
    tex_path = _write_utf8_lf(os.path.join(output_dir, "methods_and_experiments.tex"), "\n".join(tex_lines) + "\n")

    # 8. Real-data comparison chart
    chart_info = _generate_comparison_chart(output_dir, state, emit_chart=emit_chart)

    deliverables = {
        "methods_and_experiments_md": md_path,
        "methods_and_experiments_docx": docx_clean_path,
        "methods_and_experiments_tex": tex_path,
        "parameters_table_csv": csv_params,
        "datasets_splits_table_csv": csv_datasets,
        "baselines_results_table_csv": csv_baselines,
        "symbols_notation_table_csv": csv_symbols,
        "reproducibility_checklist_md": chk_path,
        "traceability_and_questions_md": trace_path,
    }
    if redline_path:
        deliverables["methods_and_experiments_redline_docx"] = redline_path
    if diff_ledger_path:
        deliverables["change_diff_ledger_md"] = diff_ledger_path
    if chart_info.get("generated") and chart_info.get("path"):
        deliverables["results_comparison_chart"] = chart_info["path"]

    return {
        "deliverables": deliverables,
        "docx_clean_verification": docx_clean_res.get("verification", {}),
        "docx_redline_verification": (redline_res or {}).get("verification", {}),
        "chart_info": chart_info,
        "compiled_sections": compiled_sections,
        "formatted_refs": formatted_refs,
        "tables": tbls,
        "effective_style": eff_style,
    }
