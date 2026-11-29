#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
manuscript_assembler.py - Multi-Genre Deliverable Assembler & Citation Compiler.
Compiles [@cite_key] placeholders into style-compliant in-text citations + synchronized
bibliography, then produces:
  1. Target deliverables: intro_related_work_clean.docx, intro_related_work_annotated.docx,
     intro_related_work.md, intro_related_work.tex, references_synced.bib
  2. Fact & provenance mapping: evidence_trace_map.md, evidence_trace_map.json
  3. Version & boundary report: review_boundaries_and_diff.md
Top-level imports are strictly restricted to Python standard library + local stdlib modules.
"""

import argparse
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RESOURCES_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "resources"))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import docx_renderer
import evidence_matrix
import prose_auditor
import style_formatter

_CITE_PH_RE = re.compile(r"\[(@[A-Za-z0-9_:\-]+(?:\s*[;,]\s*@[A-Za-z0-9_:\-]+)*)\]")
_LATEX_CITE_RE = re.compile(r"\\(?:cite[tp]?|textcite|parencite|autocite)\*?(?:\[[^\]]*\])*\{([^}]+)\}")
_AUTHOR_YEAR_STYLES = {"apa7", "gbt7714_author_year", "acl_acm"}


def _load_json_safe(path: str) -> dict:
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _build_record_lookup(ingest_report: dict) -> dict[str, dict]:
    """Map every known cite_key / canonical_id / paper_id (case-insensitive) to a canonical ReferenceRecord."""
    lookup = {}
    for b in (ingest_report or {}).get("bib_entries") or []:
        rec = dict(b)
        cid = rec.get("canonical_id") or rec.get("record_id")
        if cid:
            lookup[str(cid).lower()] = rec
        for ck in (rec.get("cite_keys") or []):
            if str(ck).strip():
                lookup[str(ck).strip().lower()] = rec

    for rp in (ingest_report or {}).get("reference_papers") or []:
        matched_cid = rp.get("matched_bib_canonical_id")
        if matched_cid and str(matched_cid).lower() in lookup:
            rec = lookup[str(matched_cid).lower()]
        else:
            # Synthesize record from isolated PDF/text metadata
            au_list = []
            for a in (rp.get("authors") or []):
                if isinstance(a, dict):
                    au_list.append(a)
                else:
                    s = str(a).strip()
                    parts = s.split()
                    fam = parts[-1] if parts else s
                    giv = " ".join(parts[:-1]) if len(parts) > 1 else ""
                    au_list.append({"family": fam, "given": giv, "raw": s})
            rec = {
                "canonical_id": rp.get("paper_id"),
                "cite_keys": [rp.get("cite_key") or rp.get("paper_id")],
                "authors": au_list,
                "title": rp.get("title") or rp.get("file_name") or "",
                "year": rp.get("year") or "",
                "venue": rp.get("venue") or "",
                "doi": rp.get("doi") or "",
                "arxiv_id": rp.get("arxiv_id") or "",
                "entry_type": "preprint" if rp.get("arxiv_id") else "journal",
            }
        for k in (rp.get("paper_id"), rp.get("cite_key")):
            if k:
                lookup.setdefault(str(k).lower(), rec)
    return lookup


def _collect_ordered_cited_keys(texts: list[str]) -> list[str]:
    ordered = []
    seen = set()
    for txt in texts:
        if not txt:
            continue
        # Scan left-to-right for both [@key] and \cite{key}
        combined_re = re.compile(
            r"\[(@[A-Za-z0-9_:\-]+(?:\s*[;,]\s*@[A-Za-z0-9_:\-]+)*)\]|\\(?:cite[tp]?|textcite|parencite|autocite)\*?(?:\[[^\]]*\])*\{([^}]+)\}"
        )
        for m in combined_re.finditer(txt):
            grp = m.group(1) if m.group(1) is not None else m.group(2)
            for part in re.split(r"[;,]", grp):
                ck = part.strip().lstrip("@").strip()
                if ck and ck.lower() not in seen:
                    seen.add(ck.lower())
                    ordered.append(ck)
    return ordered


def _compile_citations_in_text(
    text: str,
    target_style: str,
    key_to_rec: dict[str, dict],
    key_to_num: dict[str, int],
    latex_mode: bool = False,
    key_to_bibkey: dict[str, str] | None = None,
) -> str:
    if not text:
        return ""

    if latex_mode:
        cmd = "\\citep" if target_style in _AUTHOR_YEAR_STYLES else "\\cite"
        bmap = key_to_bibkey or {}

        def _repl_tex(m):
            raw_grp = m.group(1) if m.group(1) is not None else m.group(2)
            keys = [p.strip().lstrip("@").strip() for p in re.split(r"[;,]", raw_grp) if p.strip()]
            mapped = []
            for k in keys:
                mk = bmap.get(k.lower(), k)
                if mk not in mapped:
                    mapped.append(mk)
            return f"{cmd}{{{', '.join(mapped)}}}" if mapped else m.group(0)

        combined_re = re.compile(
            r"\[(@[A-Za-z0-9_:\-]+(?:\s*[;,]\s*@[A-Za-z0-9_:\-]+)*)\]|\\(?:cite[tp]?|textcite|parencite|autocite)\*?(?:\[[^\]]*\])*\{([^}]+)\}"
        )
        return combined_re.sub(_repl_tex, text)

    def _repl_prose(m):
        raw_grp = m.group(1) if m.group(1) is not None else m.group(2)
        keys = [p.strip().lstrip("@").strip() for p in re.split(r"[;,]", raw_grp) if p.strip()]
        recs = [key_to_rec[k.lower()] for k in keys if k.lower() in key_to_rec]
        nums = [key_to_num[k.lower()] for k in keys if k.lower() in key_to_num]
        if not recs:
            return f"[{', '.join(keys)}]"
        return style_formatter.format_intext_citation(recs, target_style, numbers=nums)

    combined_re = re.compile(
        r"\[(@[A-Za-z0-9_:\-]+(?:\s*[;,]\s*@[A-Za-z0-9_:\-]+)*)\]|\\(?:cite[tp]?|textcite|parencite|autocite)\*?(?:\[[^\]]*\])*\{([^}]+)\}"
    )
    return combined_re.sub(_repl_prose, text)


def _escape_latex_text(txt: str) -> str:
    """Escape plain prose characters for LaTeX while preserving commands, math, and already-escaped tokens."""
    protected = []

    def _stash(m):
        protected.append(m.group(0))
        return f"@@PROT{len(protected) - 1}@@"

    # Protect already-escaped special chars, valid LaTeX commands, and balanced inline math $...$
    prot_re = re.compile(
        r"\\[%&#_${}]"
        r"|\\(?:cite[tp]?|textcite|parencite|autocite)\*?(?:\[[^\]]*\])*\{[^}]+\}"
        r"|\\(?:textbf|emph|textit|texttt|ref|eqref|label)\{[^{}]*\}"
        r"|\$[^$\n]+\$"
    )
    s = prot_re.sub(_stash, str(txt or ""))
    # Escape remaining unescaped specials including stray literal '$'
    s = s.replace("&", r"\&").replace("%", r"\%").replace("#", r"\#").replace("_", r"\_").replace("$", r"\$")
    # Convert Markdown **bold** and *italic* to LaTeX \textbf{} / \emph{}
    s = re.sub(r"\*\*([^*\n]+?)\*\*", r"\\textbf{\1}", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+?)\*(?!\*)", r"\\emph{\1}", s)
    for idx, val in enumerate(protected):
        s = s.replace(f"@@PROT{idx}@@", val)
    return s


def _build_sections_and_annotations(
    prose: dict,
    evidence_state: dict,
    ingest_report: dict,
    language: str,
) -> tuple[list[dict], list[dict]]:
    """Build structured sections with source-anchor annotations and native OOXML footnotes."""
    is_zh = str(language or "zh").strip().lower().startswith("zh")
    cards = evidence_state.get("evidence_cards") or []
    card_by_key = {str(c.get("cite_key") or "").lower(): c for c in cards if c.get("cite_key")}
    gaps = evidence_state.get("gap_items") or []
    contribs = evidence_state.get("contribution_items") or []
    af_map = {
        f.get("fact_id"): f
        for f in (((ingest_report or {}).get("author_fact_registry") or {}).get("facts") or [])
        if f.get("fact_id")
    }

    footnotes = []
    fn_seq = 0

    def _make_para_dict(raw_txt: str, extra_anchors: list[str] | None = None) -> dict:
        nonlocal fn_seq
        cites = prose_auditor._extract_citations_from_text(raw_txt)["keys"]
        anchors = list(extra_anchors or [])
        fn_refs = []
        for ck in cites:
            card = card_by_key.get(ck.lower())
            if card:
                loc = f"{card.get('source_file', '')} ({card.get('locator', '')})".strip(" ()")
                anchors.append(f"@{ck}: {loc or card.get('evidence_status', '')}")
                fn_seq += 1
                fid = f"fn{fn_seq}"
                footnotes.append({
                    "id": fid,
                    "text": f"[{ck}] Source: {loc or 'bibliography'} | Status: {card.get('evidence_status')} | Anchor: {card.get('verbatim_anchor') or card.get('key_findings') or '-'}",
                })
                fn_refs.append(f"[fn:{fid}]")
        # Detect boundary markers already in text
        bms = re.findall(r"\[(?:NEED_AUTHOR_DATA|NEED_CITATION|AUTHOR_JUDGMENT|SOURCE_CONFLICT|UNVERIFIED_REF|STYLE_ASSUMED)\]", raw_txt)
        for bm in dict.fromkeys(bms):
            anchors.append(f"Boundary: {bm}")
        return {
            "text": raw_txt,
            "fn_suffix": "".join(fn_refs),
            "annotations": anchors,
        }

    intro_heading = "1 引言" if is_zh else "1 Introduction"
    rw_heading = "2 相关工作" if is_zh else "2 Related Work"

    intro_paras = []
    moves = prose["intro_moves"]
    for mv in ("background_problem", "related_work_transition", "research_gap", "core_motivation_and_contributions"):
        t = moves.get(mv, "")
        if not t:
            continue
        extra = []
        if mv == "research_gap" and gaps:
            for g in gaps:
                extra.append(f"{g.get('gap_id')}: {g.get('derivation_type')} <- {g.get('supporting_card_ids') or g.get('supporting_conflict_ids')}")
        if mv == "core_motivation_and_contributions" and contribs:
            for ct in contribs:
                afs = [f"{fid}({af_map[fid].get('source_file','')}:{af_map[fid].get('locator','')})" for fid in (ct.get("author_fact_ids") or []) if fid in af_map]
                extra.append(f"{ct.get('contrib_id')}: {', '.join(afs) if afs else '[NEED_AUTHOR_DATA]'}")
        intro_paras.append(_make_para_dict(t, extra_anchors=extra))

    sections = [{"heading": intro_heading, "level": 1, "paragraphs": intro_paras}]

    # Related Work overview + route subsections + closing synthesis
    rw_ov_paras = [_make_para_dict(prose["rw_overview"])] if prose["rw_overview"] else []
    sections.append({"heading": rw_heading, "level": 1, "paragraphs": rw_ov_paras})

    routes_meta = {r.get("route_id"): r for r in (evidence_state.get("taxonomy_routes") or []) if r.get("route_id")}
    for idx, rt in enumerate(prose["rw_routes"], 1):
        rid = rt.get("route_id")
        rmeta = routes_meta.get(rid, {})
        sub_h = rt.get("heading") or rmeta.get("name") or (f"2.{idx} 研究路线 {idx}" if is_zh else f"2.{idx} Track {idx}")
        if not re.match(r"^(?:2\.\d+|\d+\.\d+|[A-Z]\.)", sub_h):
            sub_h = f"2.{idx} {sub_h}"
        extra = []
        if rmeta.get("grouping_axis"):
            extra.append(f"Axis: {rmeta['grouping_axis']}")
        sections.append({
            "heading": sub_h,
            "level": 2,
            "paragraphs": [_make_para_dict(rt["text"], extra_anchors=extra)] if rt.get("text") else [],
        })

    if prose["rw_closing"]:
        cls_h = "2.9 小结与研究空白定位" if is_zh else "Summary & Gap Positioning"
        sections.append({
            "heading": cls_h,
            "level": 2,
            "paragraphs": [_make_para_dict(prose["rw_closing"])],
        })

    return sections, footnotes


def _build_evidence_trace_map(
    ingest_report: dict,
    evidence_state: dict,
    audit_report: dict,
) -> dict:
    af_map = {
        f.get("fact_id"): f
        for f in (((ingest_report or {}).get("author_fact_registry") or {}).get("facts") or [])
        if f.get("fact_id")
    }
    return {
        "schema_version": "evidence_trace_map/v1",
        "case_id": ingest_report.get("case_id", "unknown"),
        "M1_source_registry": ingest_report.get("source_snapshots", []),
        "M2_literature_evidence_cards": evidence_state.get("evidence_cards", []),
        "M3_taxonomy_routes_and_conflicts": {
            "taxonomy_routes": evidence_state.get("taxonomy_routes", []),
            "conflict_records": evidence_state.get("conflict_records", []),
        },
        "M4_gap_derivation_chains": evidence_state.get("gap_items", []),
        "M5_contribution_to_author_fact_links": [
            {
                "contrib_id": ct.get("contrib_id"),
                "claim_text": ct.get("claim_text"),
                "claim_category": ct.get("claim_category"),
                "epistemic_level": ct.get("epistemic_level"),
                "scope_caveat": ct.get("scope_caveat"),
                "bound_author_facts": [
                    af_map[fid] for fid in (ct.get("author_fact_ids") or []) if fid in af_map
                ],
                "missing_author_fact_ids": [
                    fid for fid in (ct.get("author_fact_ids") or []) if fid not in af_map
                ],
            }
            for ct in (evidence_state.get("contribution_items") or [])
        ],
        "audit_summary": {
            "recommended_status": audit_report.get("recommended_status"),
            "actionable_high_count": audit_report.get("actionable_high_count", 0),
            "advisory_high_count": audit_report.get("advisory_high_count", 0),
            "advisory_medium_count": audit_report.get("advisory_medium_count", 0),
            "dimension_summary": audit_report.get("dimension_summary", {}),
        },
    }


def _render_trace_map_md(trace_map: dict) -> str:
    lines = [
        f"# 事实与来源映射核验报告（{trace_map.get('case_id', '')}）",
        "",
        "## 1. 输入文件角色隔离与 SHA-256 溯源台账",
        "",
        "| File ID | 相对路径 | 角色 | 格式 | 置信度 | SHA-256 (前16位) |",
        "|-|-|-|-|-|-|",
    ]
    for s in trace_map.get("M1_source_registry", []):
        lines.append(f"| `{s.get('file_id')}` | `{s.get('rel_path')}` | `{s.get('role')}` | `{s.get('detected_format')}` | `{s.get('role_confidence')}` | `{str(s.get('sha256',''))[:16]}` |")

    lines.extend([
        "",
        "## 2. 文献证据卡片（双定位符 + 原文锚点）",
        "",
        "| Card ID | Cite Key | 源文件 | 定位符 | 路线 | 验证状态 | 适用条件 | 主要局限 |",
        "|-|-|-|-|-|-|-|-|",
    ])
    for c in trace_map.get("M2_literature_evidence_cards", []):
        lines.append(
            f"| `{c.get('card_id')}` | `{c.get('cite_key')}` | `{c.get('source_file')}` | `{c.get('locator')}` | `{c.get('route_id')}` | `{c.get('evidence_status')}` | {c.get('applicable_conditions') or '-'} | {c.get('limitations') or '-'} |"
        )

    m3 = trace_map.get("M3_taxonomy_routes_and_conflicts") or {}
    lines.extend(["", "## 3. 相关工作主题分组与文献冲突账本", ""])
    for r in m3.get("taxonomy_routes", []):
        lines.append(f"- **{r.get('route_id')} {r.get('name')}** (轴：`{r.get('grouping_axis')}`) | 卡片：`{r.get('card_ids')}` | 共同局限：{r.get('shared_limitations')} | 与本文关系：{r.get('contrast_with_this_work')}")
    for cf in m3.get("conflict_records", []):
        lines.append(f"- **[冲突 {cf.get('conflict_id')}]** `{cf.get('topic')}`: `{cf.get('cite_key_a')}` ({cf.get('claim_a')}) vs `{cf.get('cite_key_b')}` ({cf.get('claim_b')}) — 解释：{cf.get('resolution_note')}")

    lines.extend([
        "",
        "## 4. 研究空白因果推导链",
        "",
        "| Gap ID | 推导类型 | 支撑证据卡/冲突 | 研究空白陈述 | 本文填补方式 |",
        "|-|-|-|-|-|",
    ])
    for g in trace_map.get("M4_gap_derivation_chains", []):
        sup = ", ".join((g.get("supporting_card_ids") or []) + (g.get("supporting_conflict_ids") or [])) or "-"
        lines.append(f"| `{g.get('gap_id')}` | `{g.get('derivation_type')}` | `{sup}` | {g.get('statement')} | {g.get('how_this_work_addresses')} |")

    lines.extend([
        "",
        "## 5. 本文贡献条目与自有实验/方法锚点对齐表",
        "",
        "| Contrib ID | 类别 | 认知等级 | 绑定作者事实锚点 | 贡献声称 | 适用范围边界 |",
        "|-|-|-|-|-|-|",
    ])
    for ct in trace_map.get("M5_contribution_to_author_fact_links", []):
        afs = ", ".join(f"{a.get('fact_id')}({a.get('locator')})" for a in ct.get("bound_author_facts", [])) or "[NEED_AUTHOR_DATA]"
        lines.append(f"| `{ct.get('contrib_id')}` | `{ct.get('claim_category')}` | `{ct.get('epistemic_level')}` | `{afs}` | {ct.get('claim_text')} | {ct.get('scope_caveat') or '-'} |")

    asum = trace_map.get("audit_summary") or {}
    lines.extend([
        "",
        "## 6. 五要素引用覆盖与审计核验摘要",
        "",
        f"- **审计结论**：`{asum.get('recommended_status')}` | `actionable_high`: `{asum.get('actionable_high_count')}` | `advisory_high`: `{asum.get('advisory_high_count')}` | `advisory_medium`: `{asum.get('advisory_medium_count')}`",
    ])
    return "\n".join(lines) + "\n"


def _render_boundaries_and_diff_md(
    ingest_report: dict,
    evidence_state: dict,
    audit_report: dict,
    revision_log: list[dict],
) -> str:
    groups = {
        "missing_author_data": [],
        "unverified_refs_no_fulltext": [],
        "source_conflicts": [],
        "style_fallback": [],
        "author_judgment": [],
        "other_advisories": [],
    }
    for ph in ((ingest_report.get("author_fact_registry") or {}).get("author_missing_placeholders") or []):
        groups["missing_author_data"].append(f"`{ph.get('placeholder_id')}` in `{ph.get('source_file')}:{ph.get('locator')}` marker=`{ph.get('marker')}`")

    for iss in (audit_report.get("advisory_high_issues") or []) + (audit_report.get("advisory_medium_issues") or []):
        code = iss.get("code", "")
        msg = f"[{code}] ({iss.get('target_id') or '-'}) {iss.get('detail')}"
        if code in ("insufficient_author_material", "author_missing_placeholders_present"):
            groups["missing_author_data"].append(msg)
        elif code in ("bib_only_no_fulltext", "bib_abstract_only_gap_basis", "unverified_evidence_card", "pdf_unreadable_or_scanned", "empty_bibliography", "no_reference_pdfs"):
            groups["unverified_refs_no_fulltext"].append(msg)
        elif "conflict" in code:
            groups["source_conflicts"].append(msg)
        elif code in ("unknown_target_venue", "STYLE_ASSUMED"):
            groups["style_fallback"].append(msg)
        elif code == "author_judgment_gap":
            groups["author_judgment"].append(msg)
        else:
            groups["other_advisories"].append(msg)

    for cf in (evidence_state.get("conflict_records") or []):
        groups["source_conflicts"].append(f"`{cf.get('conflict_id')}`: {cf.get('cite_key_a')} vs {cf.get('cite_key_b')} ({cf.get('topic')}) — {cf.get('resolution_note')}")

    lines = [
        f"# 版本演进与人工确认边界报告（{ingest_report.get('case_id', '')}）",
        "",
        f"- **审计状态**：`{audit_report.get('recommended_status')}` | `actionable_high`: `{audit_report.get('actionable_high_count', 0)}` | `advisory_high`: `{audit_report.get('advisory_high_count', 0)}`",
        "",
        "## 1. 人工确认事项分组清单（严禁模型擅自编造消红）",
        "",
        "### 1.1 缺失作者实验/方法数据占位符 (`[NEED_AUTHOR_DATA]`)",
    ]
    lines.extend([f"- {x}" for x in groups["missing_author_data"]] or ["- 无。"])
    lines.extend(["", "### 1.2 缺原文 PDF / 空文献库 / 损坏扫描件 (`[UNVERIFIED_REF]`)"])
    lines.extend([f"- {x}" for x in groups["unverified_refs_no_fulltext"]] or ["- 无。"])
    lines.extend(["", "### 1.3 跨文献结论冲突 (`[SOURCE_CONFLICT]`)"])
    lines.extend([f"- {x}" for x in groups["source_conflicts"]] or ["- 无。"])
    lines.extend(["", "### 1.4 目标期刊体例回退确认 (`[STYLE_ASSUMED]`)"])
    lines.extend([f"- {x}" for x in groups["style_fallback"]] or ["- 无。"])
    lines.extend(["", "### 1.5 作者主观判断空白 (`[AUTHOR_JUDGMENT]`)"])
    lines.extend([f"- {x}" for x in groups["author_judgment"]] or ["- 无。"])
    if groups["other_advisories"]:
        lines.extend(["", "### 1.6 其他边界提示"])
        lines.extend([f"- {x}" for x in groups["other_advisories"]])

    act_issues = audit_report.get("actionable_high_issues") or []
    if act_issues:
        lines.extend(["", "## 2. 待热修 Actionable High 问题清单", ""])
        for a in act_issues:
            lines.append(f"- **[{a.get('code')}]** (`{a.get('target_id')}`): {a.get('detail')}")

    lines.extend(["", "## 3. 增量修订差异日志 (`revision_log`)", ""])
    if revision_log:
        for rev in revision_log:
            lines.append(
                f"- **#{rev.get('step', '')}** `{rev.get('timestamp', '')}` | replaces=`{rev.get('replaces_id') or '-'}` | note: {rev.get('note') or '-'} | collections=`{rev.get('collections_updated', [])}`"
            )
    else:
        lines.append("- 仅初始写入，无额外增量热修记录。")

    return "\n".join(lines) + "\n"


def assemble_all(
    ingest_report: dict,
    evidence_state: dict,
    draft_state: dict,
    audit_report: dict,
    out_dir: str,
    revision_log: list[dict] | None = None,
) -> dict:
    """
    Compile citations and write all target deliverables, evidence trace maps,
    and review boundary/diff reports into out_dir.
    """
    os.makedirs(out_dir, exist_ok=True)
    language = str(draft_state.get("language") or ingest_report.get("target_language") or "zh")
    style_res = ingest_report.get("style_resolution") or style_formatter.resolve_style_with_fallback(
        draft_state.get("target_style") or ingest_report.get("target_style") or "unknown",
        language=language,
    )
    target_style = style_res["resolved_style"]

    prose = prose_auditor._collect_prose_segments(draft_state)
    title = prose["title"] or (ingest_report.get("case_data") or {}).get("title") or ingest_report.get("case_id", "Introduction and Related Work")
    cmp_table_raw = evidence_matrix.build_comparison_table_data(evidence_state, language=language)

    # Collect all text sources containing citations in reading order
    table_cells = [str(c) for row in cmp_table_raw.get("rows", []) for c in row]
    ordered_keys = _collect_ordered_cited_keys([prose["intro_text"], prose["rw_text"]] + table_cells)

    key_to_rec = _build_record_lookup(ingest_report)
    cited_recs = []
    seen_rec_ids = set()
    key_to_num = {}

    if target_style in _AUTHOR_YEAR_STYLES:
        # Collect unique cited records, sort alphabetically per APA/author-year rules, assign a/b suffixes
        temp_recs = []
        for k in ordered_keys:
            rec = key_to_rec.get(k.lower())
            if rec:
                rid = rec.get("canonical_id") or id(rec)
                if rid not in seen_rec_ids:
                    seen_rec_ids.add(rid)
                    temp_recs.append(dict(rec))
        temp_recs.sort(key=style_formatter.author_year_sort_key)
        style_formatter.assign_author_year_suffixes(temp_recs, style=target_style)
        cited_recs = temp_recs
        # Update key_to_rec with disambiguated year_suffix records
        for idx, rec in enumerate(cited_recs, 1):
            if rec.get("canonical_id"):
                key_to_rec[str(rec["canonical_id"]).lower()] = rec
                key_to_num[str(rec["canonical_id"]).lower()] = idx
            for ck in (rec.get("cite_keys") or []):
                key_to_rec[str(ck).lower()] = rec
                key_to_num[str(ck).lower()] = idx
    else:
        for k in ordered_keys:
            rec = key_to_rec.get(k.lower())
            if rec:
                rid = rec.get("canonical_id") or id(rec)
                if rid not in seen_rec_ids:
                    seen_rec_ids.add(rid)
                    cited_recs.append(rec)
                    num = len(cited_recs)
                else:
                    num = cited_recs.index(rec) + 1 if rec in cited_recs else len(cited_recs)
                key_to_num[k.lower()] = num
                if rec.get("canonical_id"):
                    key_to_num[str(rec["canonical_id"]).lower()] = num
                for ck in (rec.get("cite_keys") or []):
                    key_to_num[str(ck).lower()] = num

    formatted_refs = [
        style_formatter.format_bibliography_entry(rec, target_style, index=i, language=language)
        for i, rec in enumerate(cited_recs, 1)
    ]

    # Build raw sections & footnotes first
    raw_sections, footnotes = _build_sections_and_annotations(prose, evidence_state, ingest_report, language)

    # Compile citations for Clean DOCX (no footnote suffix) & Annotated DOCX (with native footnote refs)
    clean_sections = []
    ann_sections = []
    for sec in raw_sections:
        c_paras = []
        a_paras = []
        for p in sec.get("paragraphs", []):
            compiled_txt = _compile_citations_in_text(p["text"], target_style, key_to_rec, key_to_num, latex_mode=False)
            c_paras.append({"text": compiled_txt})
            a_paras.append({
                "text": compiled_txt + (p.get("fn_suffix") or ""),
                "annotations": p.get("annotations") or [],
            })
        clean_sections.append({"heading": sec["heading"], "level": sec["level"], "paragraphs": c_paras})
        ann_sections.append({"heading": sec["heading"], "level": sec["level"], "paragraphs": a_paras})

    cmp_table_compiled = {
        "caption": cmp_table_raw["caption"],
        "headers": cmp_table_raw["headers"],
        "rows": [
            [_compile_citations_in_text(str(cell), target_style, key_to_rec, key_to_num, latex_mode=False) for cell in row]
            for row in cmp_table_raw["rows"]
        ],
        "highlight_last_row": True,
    }

    # 1. Write Clean & Annotated DOCX
    clean_docx_path = os.path.join(out_dir, "intro_related_work_clean.docx")
    ann_docx_path = os.path.join(out_dir, "intro_related_work_annotated.docx")
    docx_clean_res = docx_renderer.write_intro_rw_docx(
        clean_docx_path, title, clean_sections, comparison_table=cmp_table_compiled,
        references=formatted_refs, footnotes=None, language=language, annotated=False, style_mode=target_style,
    )
    docx_ann_res = docx_renderer.write_intro_rw_docx(
        ann_docx_path, title, ann_sections, comparison_table=cmp_table_compiled,
        references=formatted_refs, footnotes=footnotes, language=language, annotated=True, style_mode=target_style,
    )

    # 2. Write Markdown manuscript
    md_lines = [f"# {title}", ""]
    for sec in clean_sections:
        md_lines.extend(["#" * min(4, sec["level"] + 1) + f" {sec['heading']}", ""])
        for p in sec["paragraphs"]:
            md_lines.extend([p["text"], ""])
    if cmp_table_compiled["headers"]:
        hdrs = cmp_table_compiled["headers"]
        md_lines.extend([
            f"### {cmp_table_compiled['caption']}",
            "",
            "| " + " | ".join(hdrs) + " |",
            "|" + "|".join("-" for _ in hdrs) + "|",
        ])
        for r in cmp_table_compiled["rows"]:
            md_lines.append("| " + " | ".join(r) + " |")
        md_lines.append("")
    if formatted_refs:
        md_lines.extend(["## " + ("参考文献" if language.startswith("zh") else "References"), ""])
        md_lines.extend(formatted_refs)
        md_lines.append("")

    md_path = os.path.join(out_dir, "intro_related_work.md")
    with open(md_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(md_lines))

    # 3. Build 100%-synchronized BibTeX key map (reconciling merged dedup aliases) & write LaTeX + BibTeX
    key_to_bibkey = {}
    export_recs = []
    used_bib_keys = set()
    for rec in cited_recs:
        rec_cands = []
        for ok in ordered_keys:
            if key_to_rec.get(ok.lower()) is rec or (
                rec.get("canonical_id") and key_to_rec.get(ok.lower(), {}).get("canonical_id") == rec.get("canonical_id")
            ):
                clean_ok = re.sub(r"[^A-Za-z0-9_:\-]", "", str(ok))
                if clean_ok:
                    rec_cands.append(clean_ok)
        for ck in (rec.get("cite_keys") or []):
            clean_ck = re.sub(r"[^A-Za-z0-9_:\-]", "", str(ck))
            if clean_ck and not clean_ck.startswith(("ref_", "ris_", "enw_", "cnki_", "csl_")):
                rec_cands.append(clean_ck)
        chosen_key = None
        for cand in rec_cands:
            if cand not in used_bib_keys:
                chosen_key = cand
                used_bib_keys.add(chosen_key)
                break
        if not chosen_key:
            chosen_key = style_formatter._make_bib_key(rec, used_bib_keys)
        rec_exp = dict(rec)
        rec_exp["cite_keys"] = [chosen_key]
        export_recs.append(rec_exp)
        if rec.get("canonical_id"):
            key_to_bibkey[str(rec["canonical_id"]).lower()] = chosen_key
        for ck in (rec.get("cite_keys") or []):
            key_to_bibkey[str(ck).lower()] = chosen_key
        for ok in ordered_keys:
            if key_to_rec.get(ok.lower()) is rec or (
                rec.get("canonical_id") and key_to_rec.get(ok.lower(), {}).get("canonical_id") == rec.get("canonical_id")
            ):
                key_to_bibkey[ok.lower()] = chosen_key

    tex_lines = [
        f"% Target Style: {target_style}",
        f"% Title: {title}",
        "% Embeddable LaTeX section fragment (requires \\usepackage{booktabs} in host preamble)",
        "",
    ]
    for sec, raw_sec in zip(clean_sections, raw_sections):
        cmd_sec = "\\section" if sec["level"] <= 1 else "\\subsection"
        tex_heading = re.sub(r"^\d+(?:\.\d+)*\.?\s*", "", sec.get("heading", "")).strip() or sec.get("heading", "")
        tex_lines.append(f"{cmd_sec}{{{_escape_latex_text(tex_heading)}}}")
        tex_lines.append("")
        for raw_p in raw_sec["paragraphs"]:
            t_cite = _compile_citations_in_text(raw_p["text"], target_style, key_to_rec, key_to_num, latex_mode=True, key_to_bibkey=key_to_bibkey)
            tex_lines.append(_escape_latex_text(t_cite))
            tex_lines.append("")

    if cmp_table_raw["headers"]:
        ncols = len(cmp_table_raw["headers"])
        col_spec = "l" * ncols
        tex_lines.extend([
            "\\begin{table*}[t]",
            "\\centering",
            f"\\caption{{{_escape_latex_text(cmp_table_raw['caption'])}}}",
            f"\\begin{{tabular}}{{{col_spec}}}",
            "\\toprule",
            " & ".join(f"\\textbf{{{_escape_latex_text(h)}}}" for h in cmp_table_raw["headers"]) + " \\\\",
            "\\midrule",
        ])
        for r_idx, row in enumerate(cmp_table_raw["rows"]):
            cells_tex = []
            for cell in row:
                c_cite = _compile_citations_in_text(str(cell), target_style, key_to_rec, key_to_num, latex_mode=True, key_to_bibkey=key_to_bibkey)
                cells_tex.append(_escape_latex_text(c_cite))
            if r_idx == len(cmp_table_raw["rows"]) - 1:
                cells_tex[0] = f"\\textbf{{{cells_tex[0]}}}"
            tex_lines.append(" & ".join(cells_tex) + " \\\\")
        tex_lines.extend([
            "\\bottomrule",
            "\\end{tabular}",
            "\\end{table*}",
            "",
        ])

    tex_lines.extend(["\\bibliography{references_synced}", ""])
    tex_path = os.path.join(out_dir, "intro_related_work.tex")
    with open(tex_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(tex_lines))

    bib_text = style_formatter.export_bibtex(export_recs)
    bib_path = os.path.join(out_dir, "references_synced.bib")
    with open(bib_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(bib_text)

    # 4. Write Evidence Trace Map (JSON + MD) & Review Boundaries / Diff Report
    trace_map = _build_evidence_trace_map(ingest_report, evidence_state, audit_report)
    trace_json_path = os.path.join(out_dir, "evidence_trace_map.json")
    with open(trace_json_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(trace_map, f, ensure_ascii=False, indent=2)
        f.write("\n")

    trace_md_path = os.path.join(out_dir, "evidence_trace_map.md")
    with open(trace_md_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(_render_trace_map_md(trace_map))

    bnd_md_path = os.path.join(out_dir, "review_boundaries_and_diff.md")
    with open(bnd_md_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(_render_boundaries_and_diff_md(ingest_report, evidence_state, audit_report, revision_log or []))

    return {
        "title": title,
        "language": language,
        "target_style": target_style,
        "clean_sections": clean_sections,
        "ann_sections": ann_sections,
        "comparison_table": cmp_table_compiled,
        "formatted_references": formatted_refs,
        "compiled_citation_records": cited_recs,
        "footnotes": footnotes,
        "evidence_trace_map": trace_map,
        "docx_verification": {
            "clean": docx_clean_res.get("verification"),
            "annotated": docx_ann_res.get("verification"),
        },
        "files": [
            "intro_related_work_clean.docx",
            "intro_related_work_annotated.docx",
            "intro_related_work.md",
            "intro_related_work.tex",
            "references_synced.bib",
            "evidence_trace_map.md",
            "evidence_trace_map.json",
            "review_boundaries_and_diff.md",
        ],
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Multi-Genre Intro & Related Work Assembler")
    parser.add_argument("--ingest", required=True)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--draft", required=True)
    parser.add_argument("--audit", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()

    ing = _load_json_safe(args.ingest)
    ev = _load_json_safe(args.evidence)
    dr = _load_json_safe(args.draft)
    au = _load_json_safe(args.audit)
    res = assemble_all(ing, ev, dr, au, args.out_dir)
    print(json.dumps({"files": res["files"], "reference_count": len(res["formatted_references"])}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
