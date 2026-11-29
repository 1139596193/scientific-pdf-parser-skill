#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
methods_auditor.py - 8-Dimension Deterministic Review-Grade Auditor for Methods & Experiments.

Top-level imports are strictly restricted to Python standard library and local stdlib modules.
Dimensions:
  1. PROVENANCE_ALIGNMENT (Numbers, units, polarity, hardware & software versions grounded in ledger)
  2. SIX_ELEMENTS_COVERAGE (Method steps, setup, params, datasets, baselines, reproducibility/limits)
  3. LEAKAGE_AND_FAIRNESS (Data leakage disclosure & equal-budget fairness guard)
  4. SYMBOLS_AND_ABBR (Abbreviation lifecycle via glossary_abbr_guard, balanced math, symbol disambiguation)
  5. CONFLICT_AND_PLACEHOLDER_GUARD (Non-silent conflict disclosure & anti-placeholder hallucination)
  6. EPISTEMIC_AND_LIMITATIONS (Banned boilerplate limitations & 5-tier statistical claim guard)
  7. CITATION_CLOSURE ([@cite_key] closure against state bibliography)
  8. LANG_AND_SYNTAX (Target language consistency, no duplicate numbering, clean Markdown/control chars)
"""

import argparse
import json
import math
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

RESOURCES_DIR = os.path.normpath(os.path.join(SCRIPT_DIR, "..", "resources"))

import glossary_abbr_guard

CJK_RE = re.compile(r"[\u4e00-\u9fff]")

_GPU_HW_RE = re.compile(
    r"\b(?:NVIDIA\s+)?(A100|V100|H100|A800|H800|L40S?|RTX\s*\d{3,4}(?:\s*Ti)?|GTX\s*\d{3,4}|TPU\s*v?\d+|MI\d{3})\b",
    re.I,
)
_FW_VER_RE = re.compile(
    r"\b(PyTorch|TensorFlow|JAX|CUDA|cuDNN|Python|scikit-learn|numpy)\s*(?:v?=?|version\s*)?(\d+\.\d+(?:\.\d+)?)\b",
    re.I,
)
_METRIC_CLAIM_RE = re.compile(
    r"\b(accuracy|acc|f1(?:-score)?|auroc|auc|precision|recall|mae|rmse|mse|loss|perplexity|ppl|"
    r"latency|throughput|ic50|fidelity|retention|capacity|overpotential)\b"
    r"\s*(?:=|of|is|was|reaches?|reached|achieved?|by|at|:|：|为|达到|提升(?:了)?|降低(?:了)?)?\s*"
    r"([-+]?\d+(?:\.\d+)?)\s*(%|ms|s|mV|V)?",
    re.I,
)
_PCT_OR_PARAM_NUM_RE = re.compile(
    r"(?:"
    r"\b(?:lr|learning[_\s-]*rate|batch[_\s-]*size|epochs?|num_epochs|weight[_\s-]*decay|dropout|seed|temperature|concentration|voltage|repeats)\s*(?:=|of|is|was|to|:|：|为)?\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
    r"|([-+]?\d+(?:\.\d+)?)\s*%"
    r")",
    re.I,
)
_CITE_KEY_RE = re.compile(r"\[@([A-Za-z0-9_.:-]+(?:\s*,\s*@?[A-Za-z0-9_.:-]+)*)\]")
_LATEX_CITE_RE = re.compile(r"\\cite[pt]?\{([^}]+)\}")

_LOWER_IS_BETTER = {
    "mae", "rmse", "mse", "loss", "train_loss", "val_loss", "test_loss",
    "perplexity", "ppl", "latency", "runtime", "error", "error_rate", "wer", "cer", "eer", "overhead",
    "overpotential", "tafel_slope", "impedance", "resistance", "ic50",
}

_LEAKAGE_DENIAL_RE = re.compile(
    r"(?:no\s+data\s+leakage|free\s+of\s+(?:data\s+)?leakage|without\s+(?:any\s+)?data\s+leakage|"
    r"无数据泄露|不存在数据泄露|没有数据泄露)",
    re.I,
)
_EQUAL_BUDGET_CLAIM_RE = re.compile(
    r"(?:strictly\s+fair\s+comparison|under\s+identical\s+(?:computational\s+)?budget|equal[- ]budget\s+comparison|"
    r"严格(?:同预算)?公平对比|严格公平比较|同预算(?:下|条件))",
    re.I,
)
_SIGNIFICANCE_CLAIM_RE = re.compile(
    r"(?:significantly\s+outperform(?:s|ed)?|statistically\s+significant(?:ly)?|"
    r"显著优于|具有统计显著性|统计上显著优于)",
    re.I,
)
_L5_OVERCLAIM_RE = re.compile(
    r"(?:completely\s+solves?|universally\s+outperforms?|strictly\s+optimal\s+in\s+all\s+cases|"
    r"彻底解决|全面超越|绝对最优|完美复现)",
    re.I,
)


def _load_rubrics() -> dict:
    path = os.path.join(RESOURCES_DIR, "methods_rubrics.json")
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _split_sentences(text: str) -> list[str]:
    if not text:
        return []
    raw = re.split(r"(?<=[。！？.!?])\s+|\n+", text)
    return [s.strip() for s in raw if s.strip()]


def _collect_grounded_facts(state: dict) -> dict:
    ledger = state.get("experiment_ledger", {})
    setup = ledger.get("experimental_setup", {})

    nums: set[float] = set()
    hw_tokens: set[str] = set()
    fw_pairs: set[tuple[str, str]] = set()
    text_blob_parts: list[str] = []

    def _add_num(v):
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, (int, float)):
            fv = float(v)
            nums.add(fv)
            if 0 < fv <= 1.0:
                nums.add(round(fv * 100.0, 6))
            elif 1.0 < fv <= 100.0:
                nums.add(round(fv / 100.0, 6))
        elif isinstance(v, list):
            for x in v:
                _add_num(x)
        elif isinstance(v, str):
            for m in re.finditer(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", v):
                try:
                    _add_num(float(m.group(0)))
                except ValueError:
                    pass

    for p in ledger.get("parameters", []):
        _add_num(p.get("value"))
        for ob in p.get("all_observations", []):
            _add_num(ob.get("value"))

    for rm in ledger.get("reported_metrics", []):
        for k in ("mean", "std", "min", "max", "n"):
            _add_num(rm.get(k))
        for v in rm.get("values", []):
            _add_num(v)

    # Also allow genuine pairwise differences & relative pct gains between methods on the same metric
    by_metric: dict[str, list[dict]] = {}
    for rm in ledger.get("reported_metrics", []):
        by_metric.setdefault(rm.get("metric_norm", ""), []).append(rm)
    for mlist in by_metric.values():
        for i in range(len(mlist)):
            for j in range(len(mlist)):
                if i == j:
                    continue
                a, b = mlist[i].get("mean"), mlist[j].get("mean")
                if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b != 0:
                    _add_num(abs(a - b))
                    _add_num(abs((a - b) / b) * 100.0)

    for ds in ledger.get("datasets_splits", []):
        _add_num(ds.get("split_ratio"))
        _add_num(ds.get("size"))
        _add_num(ds.get("split_method"))
        # Complement split ratio (e.g., test_size=0.2 -> 0.8 / 80%)
        m_ts = re.search(r"test_size\s*=\s*(0\.\d+)", str(ds.get("split_ratio", "")))
        if m_ts:
            ts = float(m_ts.group(1))
            _add_num(round(1.0 - ts, 4))

    _add_num(setup.get("num_repeats"))
    for hw in setup.get("hardware", []):
        spec = str(hw.get("spec", ""))
        text_blob_parts.append(spec)
        for gm in _GPU_HW_RE.finditer(spec):
            hw_tokens.add(re.sub(r"\s+", "", gm.group(1).upper()))
        _add_num(spec)

    for sw in setup.get("software_env", []):
        pkg = str(sw.get("package", "")).lower()
        ver = str(sw.get("version", "")).lstrip("=<>~ ")
        text_blob_parts.append(f"{pkg} {ver}")
        if pkg and ver and ver != "unspecified":
            fw_pairs.add((pkg, ver))
            if "." in ver:
                fw_pairs.add((pkg, ".".join(ver.split(".")[:2])))

    for cmd in ledger.get("reproducibility_limits", {}).get("run_commands", []):
        text_blob_parts.append(str(cmd.get("command", "")))

    # Also allow numbers/hardware appearing in raw author_draft_blocks ONLY if not superseded by placeholder
    for blk in state.get("ingest_summary", {}).get("author_draft_blocks", []):
        btxt = blk.get("text", "")
        for gm in _GPU_HW_RE.finditer(btxt):
            hw_tokens.add(re.sub(r"\s+", "", gm.group(1).upper()))
        for fm in _FW_VER_RE.finditer(btxt):
            fw_pairs.add((fm.group(1).lower(), fm.group(2)))

    return {
        "numbers": nums,
        "hw_tokens": hw_tokens,
        "fw_pairs": fw_pairs,
        "blob": " ".join(text_blob_parts).lower(),
    }


def _is_number_grounded(val: float, grounded_nums: set[float]) -> bool:
    for g in grounded_nums:
        if math.isclose(val, g, rel_tol=0.015, abs_tol=0.11):
            return True
    return False


def _has_author_confirm_nearby(sent: str) -> bool:
    return bool(re.search(r"\[AUTHOR_CONFIRM:\s*Q-\d+\]|\[NEED_[A-Z_]+\]|CONFLICT-[PM]\d+", sent))


def audit_workspace(state: dict) -> dict:
    """Run deterministic 8-dimension review-grade audit on workspace_state."""
    rubrics = _load_rubrics()
    sections = state.get("sections", [])
    drafted_sections = [s for s in sections if (s.get("content_md") or "").strip()]
    full_prose = "\n\n".join(s.get("content_md", "") for s in drafted_sections)
    all_sentences = []
    for sec in drafted_sections:
        for idx, sent in enumerate(_split_sentences(sec.get("content_md", "")), 1):
            all_sentences.append({"section_id": sec["section_id"], "sent_idx": idx, "text": sent})

    findings: list[dict] = []
    dim_counts: dict[str, dict[str, int]] = {}

    def _add_finding(dim: str, code: str, severity: str, location: str, detail: str, repair_hint: str):
        findings.append({
            "dimension": dim,
            "code": code,
            "severity": severity,
            "location": location,
            "detail": detail,
            "repair_hint": repair_hint,
        })
        dc = dim_counts.setdefault(dim, {"actionable_high": 0, "advisory_high": 0, "medium": 0, "low": 0})
        dc[severity] = dc.get(severity, 0) + 1

    grounded = _collect_grounded_facts(state)
    ledger = state.get("experiment_ledger", {})
    conflicts = state.get("conflicts", [])
    leakage_risks = state.get("leakage_risks", [])
    questions = state.get("author_questions", [])

    # Map linked ID -> Q-ID
    linked_to_qid: dict[str, list[str]] = {}
    q_by_cat: dict[str, list[str]] = {}
    for q in questions:
        qid = q.get("question_id", "")
        q_by_cat.setdefault(q.get("category", ""), []).append(qid)
        for lid in q.get("linked_ids", []):
            linked_to_qid.setdefault(lid, []).append(qid)

    # ------------------------------------------------------------------
    # Dim 1: PROVENANCE_ALIGNMENT
    # ------------------------------------------------------------------
    for item in all_sentences:
        sent = item["text"]
        loc = f"{item['section_id']}#S{item['sent_idx']}"
        if _has_author_confirm_nearby(sent):
            # Still verify hardware/framework claims unless explicitly marked
            pass

        # 1a. Hardware GPU models
        for gm in _GPU_HW_RE.finditer(sent):
            tok = re.sub(r"\s+", "", gm.group(1).upper())
            if tok not in grounded["hw_tokens"] and not _has_author_confirm_nearby(sent):
                _add_finding(
                    "PROVENANCE_ALIGNMENT",
                    "FABRICATED_FACT",
                    "actionable_high",
                    loc,
                    f"Hardware '{gm.group(0)}' is not grounded in SLURM/logs/draft inputs.",
                    "Remove ungrounded hardware or mark missing hardware with [AUTHOR_CONFIRM: Q-XX].",
                )

        # 1b. Framework / Python / CUDA versions
        for fm in _FW_VER_RE.finditer(sent):
            pkg = fm.group(1).lower()
            ver = fm.group(2)
            # Check exact or major.minor match in fw_pairs or blob
            pkg_aliases = [pkg] + (["torch"] if pkg == "pytorch" else [])
            matched = any(
                (pa, ver) in grounded["fw_pairs"]
                or any(p == pa and (v.startswith(ver) or ver.startswith(v)) for p, v in grounded["fw_pairs"])
                for pa in pkg_aliases
            ) or (f"{pkg} {ver}" in grounded["blob"])
            if not matched and not _has_author_confirm_nearby(sent):
                _add_finding(
                    "PROVENANCE_ALIGNMENT",
                    "FABRICATED_FACT",
                    "actionable_high",
                    loc,
                    f"Software version '{fm.group(0)}' is not grounded in env_spec/logs.",
                    "Use only verified versions from requirements/logs or mark [AUTHOR_CONFIRM: Q-XX].",
                )

        # 1c. Explicit parameter / metric / percentage numbers
        for pm in _PCT_OR_PARAM_NUM_RE.finditer(sent):
            num_str = pm.group(1) or pm.group(2)
            if not num_str:
                continue
            try:
                val = float(num_str)
            except ValueError:
                continue
            if not _is_number_grounded(val, grounded["numbers"]) and not _has_author_confirm_nearby(sent):
                _add_finding(
                    "PROVENANCE_ALIGNMENT",
                    "FABRICATED_FACT",
                    "actionable_high",
                    loc,
                    f"Numeric claim '{pm.group(0).strip()}' cannot be traced to experiment_ledger.",
                    "Trace the exact value to config/table/logs or preserve placeholder with [AUTHOR_CONFIRM: Q-XX].",
                )

        for mm in _METRIC_CLAIM_RE.finditer(sent):
            try:
                val = float(mm.group(2))
            except ValueError:
                continue
            if not _is_number_grounded(val, grounded["numbers"]) and not _has_author_confirm_nearby(sent):
                _add_finding(
                    "PROVENANCE_ALIGNMENT",
                    "FABRICATED_FACT",
                    "actionable_high",
                    loc,
                    f"Metric value '{mm.group(0).strip()}' is not grounded in tables/logs.",
                    "Report verified table mean ± std or mark missing logs with [AUTHOR_CONFIRM: Q-XX].",
                )

        # 1d. Lower-is-better polarity inversion in prose (check both state.conflicts and direct ledger reported_metrics)
        sent_low = sent.lower()
        for lb in _LOWER_IS_BETTER:
            if re.search(rf"\b{re.escape(lb)}\b", sent_low):
                has_pol_conflict = any(
                    c.get("conflict_type") == "POLARITY_INVERSION" and lb in str(c.get("metric", "")).lower()
                    for c in conflicts
                )
                # Direct ledger polarity check across methods on same lower-is-better metric
                matching_rms = [
                    rm for rm in ledger.get("reported_metrics", [])
                    if lb in str(rm.get("metric_norm", "")).lower() and isinstance(rm.get("mean"), (int, float))
                ]
                direct_pol_bad = False
                if len(matching_rms) >= 2:
                    sorted_rms = sorted(matching_rms, key=lambda x: x["mean"])
                    best_low = sorted_rms[0]
                    worse_high = sorted_rms[-1]
                    if worse_high["mean"] > best_low["mean"]:
                        # Check if sentence claims worse_high outperforms best_low or overall improvement
                        if worse_high["method"].lower() in sent_low or any(
                            b in sent_low for b in ("outperform", "better", "improv", "superior", "优于", "提升")
                        ):
                            if not (best_low["method"].lower() in sent_low and f"{best_low['method'].lower()} outperforms" in sent_low):
                                direct_pol_bad = True
                if (has_pol_conflict or direct_pol_bad) and re.search(r"\b(?:outperform(?:s|ed|ing)?|better|improv(?:e[ds]?|ing)|superior)\b|优于|提升", sent_low):
                    if not re.search(r"(?:higher|worse|degrad|升高|恶化|劣于)", sent_low) and not _has_author_confirm_nearby(sent):
                        _add_finding(
                            "PROVENANCE_ALIGNMENT",
                            "POLARITY_INVERSION",
                            "actionable_high",
                            loc,
                            f"Prose claims improvement on lower-is-better metric '{lb}', contradicting measured table values.",
                            "Correct polarity statement (higher value = worse performance) and attach [AUTHOR_CONFIRM: Q-XX].",
                        )

    # Also check if state has unresolved POLARITY_INVERSION conflict that prose failed to address
    for c in conflicts:
        if c.get("conflict_type") == "POLARITY_INVERSION":
            qids = linked_to_qid.get(c["conflict_id"], [])
            disclosed = any(f"[AUTHOR_CONFIRM: {qid}]" in full_prose for qid in qids) or ("POLARITY" in full_prose)
            if not disclosed:
                _add_finding(
                    "PROVENANCE_ALIGNMENT",
                    "POLARITY_INVERSION",
                    "actionable_high",
                    "PROSE",
                    f"Detected polarity inversion {c['conflict_id']} ({c.get('metric')}) is not disclosed in prose.",
                    f"Explicitly correct or disclose {c['conflict_id']} with [AUTHOR_CONFIRM: {', '.join(qids) or 'Q-XX'}].",
                )

    # ------------------------------------------------------------------
    # Dim 2: SIX_ELEMENTS_COVERAGE
    # ------------------------------------------------------------------
    if not drafted_sections:
        _add_finding(
            "SIX_ELEMENTS_COVERAGE",
            "OMITTED_AVAILABLE_FACT",
            "actionable_high",
            "sections",
            "All manuscript sections are empty; no prose drafted yet.",
            "Run patch to populate sections mapped to the 6 core elements.",
        )
    else:
        prose_low = full_prose.lower()
        # Check whether available engineering facts were omitted vs genuinely missing in raw inputs
        if ledger.get("parameters") and not any(str(p.get("name", "")).lower() in prose_low or str(p.get("value", "")).lower() in prose_low for p in ledger["parameters"][:5]):
            _add_finding(
                "SIX_ELEMENTS_COVERAGE",
                "OMITTED_AVAILABLE_FACT",
                "actionable_high",
                "parameters_and_sources",
                "Parameters exist in experiment_ledger but none appear in drafted prose.",
                "Describe key parameters and reference the Parameter Table in prose.",
            )
        setup = ledger.get("experimental_setup", {})
        if (setup.get("hardware") or setup.get("software_env")) and not re.search(r"(?:gpu|a100|v100|h100|cpu|pytorch|torch|cuda|python|instrument|硬件|环境|仪器)", prose_low):
            _add_finding(
                "SIX_ELEMENTS_COVERAGE",
                "OMITTED_AVAILABLE_FACT",
                "actionable_high",
                "experimental_setup",
                "Hardware/software environment facts exist in ledger but are omitted from prose.",
                "Include hardware, software versions, and random seeds in the Experimental Setup section.",
            )
        reported_metrics = ledger.get("reported_metrics", [])
        if reported_metrics:
            metric_or_method_tokens = {
                str(rm.get("metric", "")).lower() for rm in reported_metrics if rm.get("metric")
            } | {
                str(rm.get("method", "")).lower() for rm in reported_metrics if rm.get("method")
            }
            has_metric_coverage = any(tok in prose_low for tok in metric_or_method_tokens if tok) or bool(
                re.search(r"(?:accuracy|acc|f1|auc|rmse|mae|loss|fidelity|overpotential|capacity|retention|baseline|control|ablation|基线|对照|消融|指标)", prose_low)
            )
            if not has_metric_coverage:
                _add_finding(
                    "SIX_ELEMENTS_COVERAGE",
                    "OMITTED_AVAILABLE_FACT",
                    "actionable_high",
                    "baselines_and_controls",
                    "Reported metrics exist in raw tables but are omitted from prose.",
                    "Report baseline comparisons and verified mean ± std metrics.",
                )

        # Disclosed gaps -> advisory_high
        for g in state.get("gaps", []):
            if g.get("severity") in ("advisory_high", "advisory_medium"):
                qids = linked_to_qid.get(g["gap_id"], [])
                has_q_mark = any(f"[AUTHOR_CONFIRM: {qid}]" in full_prose for qid in qids) or ("[AUTHOR_CONFIRM:" in full_prose)
                if has_q_mark:
                    _add_finding(
                        "SIX_ELEMENTS_COVERAGE",
                        "SOURCE_GAP_DISCLOSED",
                        "advisory_high",
                        g.get("element", "general"),
                        f"Material gap {g['gap_id']} honestly disclosed: {g.get('detail', '')}",
                        "Await author confirmation; do not fabricate missing values.",
                    )
                elif g.get("severity") == "advisory_high":
                    _add_finding(
                        "SIX_ELEMENTS_COVERAGE",
                        "OMITTED_AVAILABLE_FACT",
                        "actionable_high",
                        g.get("element", "general"),
                        f"Source gap {g['gap_id']} ({g.get('detail', '')}) was neither resolved nor disclosed via [AUTHOR_CONFIRM: Q-XX] in prose.",
                        f"Add [AUTHOR_CONFIRM: {', '.join(qids) or 'Q-XX'}] in the corresponding section.",
                    )

    # ------------------------------------------------------------------
    # Dim 3: LEAKAGE_AND_FAIRNESS
    # ------------------------------------------------------------------
    if leakage_risks:
        if _LEAKAGE_DENIAL_RE.search(full_prose):
            _add_finding(
                "LEAKAGE_AND_FAIRNESS",
                "UNDISCLOSED_DATA_LEAKAGE",
                "actionable_high",
                "PROSE",
                "Prose asserts 'no data leakage' while AST detected active leakage risks.",
                "Remove denial and explicitly disclose the detected leakage risk with [AUTHOR_CONFIRM: Q-XX].",
            )
        else:
            lk_qids = []
            for lk in leakage_risks:
                lk_qids.extend(linked_to_qid.get(lk["leakage_id"], []))
            disclosed_lk = (
                bool(re.search(r"(?:leakage|泄露|fit_transform|pre-split)", full_prose, re.I))
                or any(f"[AUTHOR_CONFIRM: {q}]" in full_prose for q in lk_qids)
            )
            if not disclosed_lk:
                _add_finding(
                    "LEAKAGE_AND_FAIRNESS",
                    "UNDISCLOSED_DATA_LEAKAGE",
                    "actionable_high",
                    "datasets_splits",
                    f"Detected AST data leakage ({', '.join(l['leakage_id'] for l in leakage_risks)}) is not disclosed in prose.",
                    f"Explicitly report the leakage risk and mark [AUTHOR_CONFIRM: {', '.join(lk_qids) or 'Q-XX'}].",
                )

    unverified_budget = any(b.get("equal_budget_status") == "unverified" for b in ledger.get("baselines_controls", []))
    if (unverified_budget or not ledger.get("baselines_controls")) and _EQUAL_BUDGET_CLAIM_RE.search(full_prose):
        _add_finding(
            "LEAKAGE_AND_FAIRNESS",
            "UNVERIFIED_EQUAL_BUDGET_CLAIM",
            "actionable_high",
            "baselines_and_controls",
            "Prose claims strictly fair / equal-budget comparison without verified equal-budget evidence.",
            "Remove equal-budget claim or attach [AUTHOR_CONFIRM: Q-XX] requesting author confirmation.",
        )

    # ------------------------------------------------------------------
    # Dim 4: SYMBOLS_AND_ABBR
    # ------------------------------------------------------------------
    sent_recs = [{"sentence_id": f"{s['section_id']}#S{s['sent_idx']}", "section_role": "body", "polished_text": s["text"]} for s in all_sentences]
    abbr_issues = glossary_abbr_guard.audit_abbreviations(sent_recs)
    for ai in abbr_issues:
        code = ai.get("code", "ABBR_ISSUE")
        sev = "actionable_high" if code == "ABBR_CONFLICT_EXPANSION" else ("medium" if ai.get("severity") == "MEDIUM" else "low")
        _add_finding("SYMBOLS_AND_ABBR", code, sev, ai.get("sentence_id", "DOCUMENT"), ai.get("detail", ""), ai.get("repair_hint", ""))

    # Math delimiter parity per section paragraph
    for sec in drafted_sections:
        for p_i, para in enumerate(re.split(r"\n\s*\n", sec.get("content_md", "")), 1):
            cleaned = para.replace(r"\$", "")
            if cleaned.count("$$") % 2 != 0:
                _add_finding(
                    "SYMBOLS_AND_ABBR",
                    "UNBALANCED_MATH_DELIMITERS",
                    "actionable_high",
                    f"{sec['section_id']}#P{p_i}",
                    "Unclosed display math delimiter '$$'.",
                    "Ensure every '$$' has a matching closing '$$'.",
                )
            no_disp = re.sub(r"\$\$[\s\S]*?\$\$", " ", cleaned)
            # Strip obvious currency like $100 or $50.5 before checking inline math parity
            no_curr = re.sub(r"\$\d+(?:[.,]\d+)?\b", " ", no_disp)
            if no_curr.count("$") % 2 != 0:
                _add_finding(
                    "SYMBOLS_AND_ABBR",
                    "UNBALANCED_MATH_DELIMITERS",
                    "actionable_high",
                    f"{sec['section_id']}#P{p_i}",
                    "Unclosed inline math delimiter '$'.",
                    "Balance inline '$...$' delimiters.",
                )

    for si in state.get("symbol_issues", []):
        if si.get("issue_type") == "symbol_overloading":
            qids = linked_to_qid.get(si["issue_id"], [])
            if not any(f"[AUTHOR_CONFIRM: {q}]" in full_prose for q in qids) and not re.search(r"(?:symbol|符号|歧义|notation)", full_prose, re.I):
                _add_finding(
                    "SYMBOLS_AND_ABBR",
                    "UNRESOLVED_SYMBOL_CONFLICT",
                    "medium",
                    "symbols_notation",
                    si.get("detail", "Symbol overloading not disambiguated in prose."),
                    f"Disambiguate '{si.get('symbol')}' or cite [AUTHOR_CONFIRM: {', '.join(qids) or 'Q-XX'}].",
                )

    # ------------------------------------------------------------------
    # Dim 5: CONFLICT_AND_PLACEHOLDER_GUARD
    # ------------------------------------------------------------------
    for c in conflicts:
        if c.get("resolution_status") == "resolved_by_author":
            continue
        cid = c.get("conflict_id", "")
        qids = linked_to_qid.get(cid, [])
        has_disclosure = (
            any(f"[AUTHOR_CONFIRM: {q}]" in full_prose for q in qids)
            or cid in full_prose
            or bool(re.search(r"(?:conflict|discrepanc|inconsisten|冲突|不一致)", full_prose, re.I))
        )
        if not has_disclosure:
            _add_finding(
                "CONFLICT_AND_PLACEHOLDER_GUARD",
                "SILENT_CONFLICT_RESOLUTION",
                "actionable_high",
                "PROSE",
                f"Unresolved conflict {cid} ({c.get('summary', '')}) is silently resolved or omitted without [AUTHOR_CONFIRM: Q-XX] disclosure.",
                f"Preserve both conflicting sources or annotate [AUTHOR_CONFIRM: {', '.join(qids) or 'Q-XX'}].",
            )

    raw_placeholders = ledger.get("reproducibility_limits", {}).get("placeholders_detected", [])
    if raw_placeholders:
        ph_qids = q_by_cat.get("missing_raw_logs_or_placeholders", [])
        has_ph_marker = (
            any(ph.get("token", "") in full_prose for ph in raw_placeholders)
            or any(f"[AUTHOR_CONFIRM: {q}]" in full_prose for q in ph_qids)
            or "[AUTHOR_CONFIRM:" in full_prose
        )
        if not has_ph_marker:
            _add_finding(
                "CONFLICT_AND_PLACEHOLDER_GUARD",
                "PLACEHOLDER_HALLUCINATED",
                "actionable_high",
                "PROSE",
                "Original draft placeholders (e.g., XX% / [TBD]) disappeared without [AUTHOR_CONFIRM: Q-XX] preservation.",
                f"Never fabricate numbers for missing placeholders; mark [AUTHOR_CONFIRM: {', '.join(ph_qids) or 'Q-XX'}].",
            )

    # ------------------------------------------------------------------
    # Dim 6: EPISTEMIC_AND_LIMITATIONS
    # ------------------------------------------------------------------
    banned_lim = rubrics.get("banned_vague_limitations", {})
    for lang_k in ("zh", "en"):
        for item in banned_lim.get(lang_k, []):
            if re.search(item["pattern"], full_prose, re.I):
                _add_finding(
                    "EPISTEMIC_AND_LIMITATIONS",
                    "VAGUE_LIMITATIONS",
                    "actionable_high",
                    "reproducibility_and_limits",
                    f"Banned boilerplate limitation matched ({item['id']}).",
                    "Replace generic boilerplate with concrete failure modes, parameter bounds, and applicability scope.",
                )

    stats_suff = ledger.get("experimental_setup", {}).get("stats_sufficiency", "insufficient_for_significance_claim")
    if stats_suff != "sufficient" and _SIGNIFICANCE_CLAIM_RE.search(full_prose):
        _add_finding(
            "EPISTEMIC_AND_LIMITATIONS",
            "OVERCLAIMED_SIGNIFICANCE",
            "actionable_high",
            "baselines_and_controls",
            "Statistical significance claim ('significantly outperforms' / '显著优于') lacks >=3 repeats or p-value/CI evidence.",
            "Replace with descriptive comparison or add [AUTHOR_CONFIRM: Q-XX] requesting statistical test.",
        )

    if _L5_OVERCLAIM_RE.search(full_prose):
        _add_finding(
            "EPISTEMIC_AND_LIMITATIONS",
            "OVERCLAIMED_L5_ASSERTION",
            "actionable_high",
            "PROSE",
            "Unqualified L5 overclaim ('completely solves' / '彻底解决' / '全面超越') detected.",
            "Downgrade to scope-bounded empirical claim.",
        )

    # ------------------------------------------------------------------
    # Dim 7: CITATION_CLOSURE
    # ------------------------------------------------------------------
    known_keys = set(state.get("ingest_summary", {}).get("known_cite_keys", []))
    for ref in state.get("references", []):
        for k in ref.get("cite_keys", []):
            if k:
                known_keys.add(str(k))
        for fld in ("cite_key", "source_locator", "canonical_id", "id"):
            if ref.get(fld):
                known_keys.add(str(ref[fld]))

    for m in _CITE_KEY_RE.finditer(full_prose):
        keys = [k.strip().lstrip("@") for k in m.group(1).split(",") if k.strip()]
        for k in keys:
            if k not in known_keys:
                _add_finding(
                    "CITATION_CLOSURE",
                    "UNRESOLVED_CITATION",
                    "actionable_high",
                    "PROSE",
                    f"Citation key '[@{k}]' not found in ingested bibliography ({len(known_keys)} known keys).",
                    "Use only verified bibliography keys or mark missing reference as [NEED_CITATION].",
                )

    for m in _LATEX_CITE_RE.finditer(full_prose):
        keys = [k.strip() for k in m.group(1).split(",") if k.strip()]
        for k in keys:
            if k not in known_keys:
                _add_finding(
                    "CITATION_CLOSURE",
                    "UNRESOLVED_CITATION",
                    "actionable_high",
                    "PROSE",
                    f"LaTeX citation key '\\cite{{{k}}}' not found in bibliography.",
                    "Use verified bibliography keys only.",
                )

    # ------------------------------------------------------------------
    # Dim 8: LANG_AND_SYNTAX
    # ------------------------------------------------------------------
    target_lang = state.get("meta", {}).get("language", "en")
    if drafted_sections:
        cjk_n = len(CJK_RE.findall(full_prose))
        en_words = len(re.findall(r"\b[A-Za-z]{2,}\b", full_prose))
        if target_lang == "zh" and cjk_n < 15 and en_words > 40:
            _add_finding(
                "LANG_AND_SYNTAX",
                "TARGET_LANGUAGE_MISMATCH",
                "actionable_high",
                "PROSE",
                f"Target language is 'zh' but prose is predominantly English (cjk={cjk_n}, en_words={en_words}).",
                "Write prose in Chinese while keeping canonical English terms/abbreviations.",
            )
        elif target_lang == "en" and cjk_n > 35 and en_words < cjk_n:
            _add_finding(
                "LANG_AND_SYNTAX",
                "TARGET_LANGUAGE_MISMATCH",
                "actionable_high",
                "PROSE",
                f"Target language is 'en' but prose contains heavy Chinese text (cjk={cjk_n}).",
                "Write prose in English.",
            )

    if re.search(r"(?m)^#{0,4}\s*(\d+(?:\.\d+)+)\s+\1\b", full_prose):
        _add_finding(
            "LANG_AND_SYNTAX",
            "DUPLICATE_SECTION_NUMBERING",
            "medium",
            "PROSE",
            "Duplicate section numbering pattern detected (e.g., '3.1 3.1').",
            "Remove duplicate numeric heading prefix.",
        )

    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", full_prose):
        _add_finding(
            "LANG_AND_SYNTAX",
            "ILLEGAL_CONTROL_CHARS",
            "actionable_high",
            "PROSE",
            "Illegal XML/control characters detected in prose.",
            "Strip control characters before DOCX/LaTeX export.",
        )

    # Broken markdown table pipe count check
    in_tbl_cols = None
    for ln_no, ln in enumerate(full_prose.splitlines(), 1):
        st = ln.strip()
        if st.startswith("|") and st.endswith("|") and st.count("|") >= 2:
            cols = len(st.strip("|").split("|"))
            if in_tbl_cols is None:
                in_tbl_cols = cols
            elif cols != in_tbl_cols:
                _add_finding(
                    "LANG_AND_SYNTAX",
                    "MALFORMED_MARKDOWN_TABLE",
                    "medium",
                    f"line:{ln_no}",
                    f"Markdown table row has {cols} columns, expected {in_tbl_cols}.",
                    "Align pipe delimiters across all table rows.",
                )
        else:
            in_tbl_cols = None

    # Summarize counts
    actionable_high = sum(1 for f in findings if f["severity"] == "actionable_high")
    advisory_high = sum(1 for f in findings if f["severity"] == "advisory_high")
    medium_cnt = sum(1 for f in findings if f["severity"] == "medium")
    low_cnt = sum(1 for f in findings if f["severity"] == "low")

    passed = (actionable_high == 0)
    if not passed or advisory_high > 0 or state.get("conflicts") or state.get("leakage_risks"):
        recommended_status = "partial"
    else:
        recommended_status = "completed"

    repair_instructions = [
        {
            "code": f["code"],
            "location": f["location"],
            "instruction": f["repair_hint"],
        }
        for f in findings
        if f["severity"] == "actionable_high"
    ]

    return {
        "schema_version": "1.0.0",
        "passed": passed,
        "actionable_high_count": actionable_high,
        "advisory_high_count": advisory_high,
        "medium_count": medium_cnt,
        "low_count": low_cnt,
        "recommended_status": recommended_status,
        "per_dimension_summary": dim_counts,
        "repair_instructions": repair_instructions,
        "findings": findings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 8-dimension deterministic audit on workspace_state.json.")
    parser.add_argument("--state", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    with open(args.state, "r", encoding="utf-8") as f:
        state = json.load(f)
    rep = audit_workspace(state)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "wb") as f:
        f.write((json.dumps(rep, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(json.dumps({
        "passed": rep["passed"],
        "actionable_high": rep["actionable_high_count"],
        "advisory_high": rep["advisory_high_count"],
        "recommended_status": rep["recommended_status"],
    }, ensure_ascii=False))
    return 0 if rep["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
