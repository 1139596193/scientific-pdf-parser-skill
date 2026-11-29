#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fact_reconciler.py - Review-Grade Truth-Source Alignment, Arithmetic Verification & Conflict Arbitration.

Top-level imports are strictly restricted to Python standard library.
Consumes IngestManifest from experiment_ingestor.py and produces:
  - Normalized & cross-checked parameter registry (with scientific notation & unit equivalence)
  - Multi-seed / multi-repeat arithmetic verification (mean/std, best-seed-as-mean, delta/polarity checks)
  - AST data-leakage risk aggregation, equal-budget check, and statistical sufficiency check
  - Math symbol consistency audit (overloading & high-frequency undefined symbols)
  - 6-element ExperimentLedger & ReproducibilityScorecard
  - Priority-ordered, deduplicated Author Confirmation Checklist (Q-01, Q-02, ...)
"""

import argparse
import json
import math
import os
import re
import statistics

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RESOURCES_DIR = os.path.normpath(os.path.join(SCRIPT_DIR, "..", "resources"))

_PARAM_ALIASES = {
    "learning_rate": "lr",
    "learn_rate": "lr",
    "lr": "lr",
    "bs": "batch_size",
    "batch_size": "batch_size",
    "train_batch_size": "batch_size",
    "epochs": "epochs",
    "epoch": "epochs",
    "num_epochs": "epochs",
    "max_epochs": "epochs",
    "seed": "seed",
    "seeds": "seed",
    "random_seed": "seed",
    "random_state": "random_state",
    "wd": "weight_decay",
    "weight_decay": "weight_decay",
    "hidden_dim": "hidden_dim",
    "d_model": "hidden_dim",
    "num_layers": "num_layers",
    "n_layers": "num_layers",
    "num_heads": "num_heads",
    "n_heads": "num_heads",
    "heads": "num_heads",
    "temp": "temperature",
    "temperature": "temperature",
    "conc": "concentration",
    "concentration": "concentration",
    "repeats": "num_repeats",
    "num_repeats": "num_repeats",
    "replicates": "num_repeats",
    "warmup": "warmup_steps",
    "warmup_steps": "warmup_steps",
}

_UNIT_SCALE = {
    "ms": ("time_s", 1e-3),
    "s": ("time_s", 1.0),
    "sec": ("time_s", 1.0),
    "min": ("time_s", 60.0),
    "h": ("time_s", 3600.0),
    "hr": ("time_s", 3600.0),
    "mv": ("volt_v", 1e-3),
    "v": ("volt_v", 1.0),
    "kv": ("volt_v", 1e3),
    "nm": ("conc_m", 1e-9),
    "μm": ("conc_m", 1e-6),
    "um": ("conc_m", 1e-6),
    "mm": ("conc_m", 1e-3),
    "m": ("conc_m", 1.0),
    "mol/l": ("conc_m", 1.0),
    "mg": ("mass_g", 1e-3),
    "g": ("mass_g", 1.0),
    "kg": ("mass_g", 1e3),
    "mah/g": ("spec_cap", 1.0),
    "mah g^-1": ("spec_cap", 1.0),
    "mah g-1": ("spec_cap", 1.0),
    "°c": ("temp_c", 1.0),
    "℃": ("temp_c", 1.0),
}

_LOWER_IS_BETTER_DEFAULT = {
    "mae", "rmse", "mse", "loss", "train_loss", "val_loss", "test_loss",
    "perplexity", "ppl", "latency", "runtime", "error", "error_rate", "wer", "cer", "eer", "overhead",
    "overpotential", "tafel_slope", "impedance", "resistance", "ic50",
}

_POS_IMPROVE_RE = re.compile(
    r"(?:outperform|better|improv|superior|faster|lower\s+error|lower\s+latency|reduce[ds]?\s+(?:error|loss|latency)|"
    r"优于|提升|提高|改善|降低(?:误差|延迟|损失))",
    re.I,
)


def _load_json_resource(filename: str) -> dict:
    path = os.path.join(RESOURCES_DIR, filename)
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _canonical_param_name(raw_name: str) -> tuple[str, str]:
    s = str(raw_name or "").strip()
    if "." in s:
        scope, leaf = s.rsplit(".", 1)
    else:
        scope, leaf = "global", s
    leaf_norm = leaf.lower().replace("-", "_").replace(" ", "_")
    canon = _PARAM_ALIASES.get(leaf_norm, leaf_norm)
    return canon, scope


def _classify_param_domain(canon_name: str, taxonomy: dict) -> str:
    low = canon_name.lower()
    for domain, spec in taxonomy.items():
        kws = [k.lower() for k in spec.get("keywords", [])]
        if low in kws:
            return domain
        for pat in spec.get("regex_patterns", []):
            if re.search(pat, low, re.I):
                return domain
    return "general"


def _normalize_numeric_unit(val, unit: str = "") -> tuple[float | None, str]:
    if isinstance(val, bool) or val is None:
        return None, ""
    num = None
    if isinstance(val, (int, float)):
        num = float(val)
    elif isinstance(val, str):
        s = val.strip()
        m = re.match(r"^([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*([A-Za-z°℃/^\-\d]*)$", s)
        if m:
            try:
                num = float(m.group(1))
                if not unit and m.group(2):
                    unit = m.group(2).strip()
            except ValueError:
                num = None
    if num is None:
        return None, ""
    u_key = (unit or "").strip().lower().replace(" ", "")
    if u_key == "mahg^-1":
        u_key = "mah g^-1"
    if u_key in _UNIT_SCALE:
        dim, factor = _UNIT_SCALE[u_key]
        return num * factor, dim
    return num, u_key


def _values_equivalent(v1, u1: str, v2, u2: str) -> bool:
    if isinstance(v1, list) and isinstance(v2, list):
        return len(v1) == len(v2) and all(_values_equivalent(a, u1, b, u2) for a, b in zip(v1, v2))
    if isinstance(v1, list) or isinstance(v2, list):
        return False
    n1, d1 = _normalize_numeric_unit(v1, u1)
    n2, d2 = _normalize_numeric_unit(v2, u2)
    if n1 is not None and n2 is not None:
        if d1 and d2 and d1 != d2:
            # One has unit dimension and the other differs
            return False
        return math.isclose(n1, n2, rel_tol=1e-7, abs_tol=1e-12)
    return str(v1).strip().lower() == str(v2).strip().lower()


def _source_rank(source_type: str, ranks: dict) -> int:
    return int(ranks.get(source_type, 9))


def _is_param_kv_table(tbl: dict) -> bool:
    """Detect key-value parameter tables (e.g., param | value | unit) so they feed parameters, not metrics."""
    headers = [str(h).lower().strip() for h in tbl.get("headers", [])]
    if not headers:
        return False
    has_key = any(h in ("param", "parameter", "key", "name", "参数", "参数名", "setting") for h in headers)
    has_val = any(h in ("value", "val", "取值", "数值", "参数值") for h in headers)
    has_method_or_seed = any(any(k in h for k in ("method", "model", "baseline", "seed", "repeat", "fold", "方法", "模型", "种子", "重复")) for h in headers)
    if has_key and has_val and not has_method_or_seed:
        return True
    sname = str(tbl.get("sheet_name", "")).lower()
    if any(k in sname for k in ("param", "config", "setting")) and has_val and not has_method_or_seed:
        return True
    return False


def _reconcile_parameters(manifest: dict, rubrics: dict) -> tuple[list[dict], list[dict]]:
    ranks = rubrics.get("truth_source_priority", {}).get("ranks", {})
    taxonomy = rubrics.get("cross_discipline_param_taxonomy", {})

    observations: dict[str, list[dict]] = {}

    def _add_obs(raw_name, val, unit, source_type, source_ref, extra_scope="global"):
        if val is None or val == "":
            return
        canon, scope = _canonical_param_name(raw_name)
        if scope == "global" and extra_scope != "global":
            scope = extra_scope
        obs = {
            "raw_name": raw_name,
            "value": val,
            "unit": unit or "",
            "target_scope": scope,
            "source_type": source_type,
            "source_ref": source_ref,
            "rank": _source_rank(source_type, ranks),
        }
        observations.setdefault(canon, []).append(obs)

    # 1. Configs (rank 2)
    for cfg in manifest.get("configs", []):
        for item in cfg.get("items", []):
            _add_obs(item["key"], item["value"], "", "config", item["source_ref"])

    # 2. Code AST params & seeds (rank 2)
    for ca in manifest.get("code_ast", []):
        src_type = "notebook" if "#cell" in ca.get("file", "") else "code"
        for p in ca.get("params", []):
            _add_obs(p["name"], p["value"], "", src_type, p["source_ref"], "code_cli")
        seed_vals = [s["value"] for s in ca.get("seeds", []) if s.get("value") is not None]
        if seed_vals:
            uniq_seeds = sorted(set(seed_vals), key=lambda x: str(x))
            val = uniq_seeds[0] if len(uniq_seeds) == 1 else uniq_seeds
            _add_obs("seed", val, "", src_type, ca["seeds"][0]["source_ref"], "random_seed")

    # 3. SLURM CLI params (rank 2)
    for sj in manifest.get("slurm_jobs", []):
        for cp in sj.get("cli_params", []):
            _add_obs(cp["name"], cp["value"], "", "slurm_script", cp["source_ref"], "slurm_cli")

    # 4. Logs & notebook outputs (rank 1)
    for lg in manifest.get("logs", []):
        for p in lg.get("params", []):
            _add_obs(p["name"], p["value"], p.get("unit", ""), p.get("source_type", "log_metrics"), p["source_ref"], "runtime_log")

    # 5. Parameter key-value tables (rank 1)
    for tbl in manifest.get("tables", []):
        if not _is_param_kv_table(tbl):
            continue
        headers = tbl.get("headers", [])
        key_col = next((h for h in headers if h.lower().strip() in ("param", "parameter", "key", "name", "参数", "参数名", "setting")), headers[0])
        val_col = next((h for h in headers if h.lower().strip() in ("value", "val", "取值", "数值", "参数值")), headers[1] if len(headers) > 1 else headers[0])
        unit_col = next((h for h in headers if h.lower().strip() in ("unit", "units", "单位")), None)
        for row in tbl.get("rows", []):
            pname = str(row.get(key_col, "")).strip()
            pval = row.get(val_col)
            punit = str(row.get(unit_col, "")).strip() if unit_col else ""
            if pname and pval not in (None, ""):
                _add_obs(pname, pval, punit, "table_data", str(row.get("_source_ref", tbl.get("source_ref", ""))), str(tbl.get("sheet_name", "table_data")))

    # 6. Author draft / protocol notes (rank 3/4)
    for dp in manifest.get("draft_params", []):
        _add_obs(dp["name"], dp["value"], dp.get("unit", ""), dp.get("source_type", "author_draft"), dp["source_ref"], "manuscript_prose")

    # 6. Env specs into parameter list? Keep env_specs separate in experimental_setup, but record python/torch if present.
    parameters = []
    conflicts = []
    p_idx = 1
    c_idx = 1

    for canon in sorted(observations.keys()):
        obs_list = observations[canon]
        obs_sorted = sorted(obs_list, key=lambda x: (x["rank"], x["source_ref"]))
        best = obs_sorted[0]
        domain = _classify_param_domain(canon, taxonomy)

        # Check equivalence across all observations
        distinct_groups: list[dict] = []
        for ob in obs_sorted:
            matched = False
            for grp in distinct_groups:
                if _values_equivalent(grp["value"], grp["unit"], ob["value"], ob["unit"]):
                    grp["refs"].append(ob)
                    matched = True
                    break
            if not matched:
                distinct_groups.append({"value": ob["value"], "unit": ob["unit"], "refs": [ob]})

        has_conflict = len(distinct_groups) > 1
        param_id = f"P-{p_idx:02d}"
        p_idx += 1

        # Prefer unit from any observation that provided one
        chosen_unit = best["unit"] or next((o["unit"] for o in obs_sorted if o["unit"]), "")
        param_entry = {
            "param_id": param_id,
            "name": canon,
            "domain": domain,
            "value": best["value"],
            "unit": chosen_unit,
            "target_scope": best["target_scope"],
            "source_ref": best["source_ref"],
            "source_type": best["source_type"],
            "all_observations": obs_sorted,
            "status": "CONFLICT" if has_conflict else "VERIFIED",
        }
        parameters.append(param_entry)

        if has_conflict:
            conflict_id = f"CONFLICT-P{c_idx:02d}"
            c_idx += 1
            conflicts.append({
                "conflict_id": conflict_id,
                "conflict_type": "parameter_mismatch",
                "param_id": param_id,
                "name": canon,
                "recommended_value": best["value"],
                "recommended_unit": chosen_unit,
                "recommended_source": f"{best['source_type']}:{best['source_ref']}",
                "all_values": [
                    {
                        "value": o["value"],
                        "unit": o["unit"],
                        "source_type": o["source_type"],
                        "source_ref": o["source_ref"],
                        "priority_rank": o["rank"],
                    }
                    for o in obs_sorted
                ],
                "resolution_status": "needs_author_confirmation",
                "summary": f"Parameter '{canon}' differs across sources: "
                + " vs ".join(f"{o['value']}{o['unit']} ({o['source_ref']})" for o in obs_sorted[:4]),
            })

    return parameters, conflicts


def _detect_col_role(headers: list[str]) -> tuple[str | None, str | None, list[str]]:
    method_col = None
    seed_col = None
    metric_cols = []
    skip_tokens = ("id", "note", "notes", "comment", "epoch", "step", "remark", "备注")
    for h in headers:
        hl = h.lower().strip()
        if method_col is None and any(k in hl for k in ("method", "model", "baseline", "approach", "system", "sample", "方法", "模型", "样品")):
            method_col = h
        elif seed_col is None and any(k in hl for k in ("seed", "repeat", "run", "fold", "replicate", "trial", "种子", "重复")):
            seed_col = h
        elif any(k == hl or hl.startswith(k + "_") for k in skip_tokens):
            continue
        else:
            metric_cols.append(h)
    return method_col, seed_col, metric_cols


def _scale_match(v_draft: float, v_table: float) -> tuple[bool, float]:
    """Check exact match or 0-1 vs 0-100% scale match; return (is_match, normalized_table_val)."""
    if math.isclose(v_draft, v_table, rel_tol=1e-3, abs_tol=0.05):
        return True, v_table
    if 0 < v_table <= 1.0 and v_draft > 1.0 and math.isclose(v_draft, v_table * 100.0, rel_tol=1e-3, abs_tol=0.05):
        return True, v_table * 100.0
    if 0 < v_draft <= 1.0 and v_table > 1.0 and math.isclose(v_draft * 100.0, v_table, rel_tol=1e-3, abs_tol=0.05):
        return True, v_table / 100.0
    return False, v_table


def _verify_tables_and_metrics(manifest: dict, rubrics: dict) -> tuple[list[dict], list[dict], int]:
    lower_better = set(
        rubrics.get("cross_discipline_param_taxonomy", {})
        .get("statistics_and_metrics", {})
        .get("lower_is_better_metrics", _LOWER_IS_BETTER_DEFAULT)
    )

    computed_stats: list[dict] = []
    metric_conflicts: list[dict] = []
    max_repeats = 0
    mc_idx = 1

    # 1. Compute exact mean/std/min/max per (table, method, metric)
    for tbl in manifest.get("tables", []):
        if _is_param_kv_table(tbl):
            continue
        headers = tbl.get("headers", [])
        rows = tbl.get("rows", [])
        if not headers or not rows:
            continue
        method_col, seed_col, metric_cols = _detect_col_role(headers)
        grouped: dict[str, dict[str, list[tuple[float, str]]]] = {}
        for r in rows:
            mname = str(r.get(method_col, "proposed_method")).strip() if method_col else "proposed_method"
            if not mname:
                mname = "proposed_method"
            sref = str(r.get("_source_ref", tbl.get("source_ref", "")))
            for mc in metric_cols:
                val = r.get(mc)
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    grouped.setdefault(mname, {}).setdefault(mc, []).append((float(val), sref))

        for mname, mdict in grouped.items():
            for mc, pairs in mdict.items():
                vals = [p[0] for p in pairs]
                n = len(vals)
                max_repeats = max(max_repeats, n)
                mean_v = statistics.mean(vals)
                std_v = statistics.stdev(vals) if n >= 2 else 0.0
                computed_stats.append({
                    "table_ref": tbl.get("source_ref", ""),
                    "sheet_name": tbl.get("sheet_name", ""),
                    "method": mname,
                    "metric": mc,
                    "metric_norm": mc.lower().strip(),
                    "n": n,
                    "values": vals,
                    "mean": round(mean_v, 6),
                    "std": round(std_v, 6),
                    "min": min(vals),
                    "max": max(vals),
                    "source_refs": [p[1] for p in pairs],
                    "direction": "lower_is_better" if any(lb in mc.lower() for lb in lower_better) else "higher_is_better",
                })

    # 2. Cross-check draft_metrics against computed table stats
    for dm in manifest.get("draft_metrics", []):
        m_key = dm["metric"].lower()
        d_val = float(dm["value"])
        d_ctx = dm.get("context", "").lower()

        # Find matching computed_stats by metric name (and method name if mentioned in context)
        candidates = [
            cs for cs in computed_stats
            if m_key == cs["metric_norm"] or m_key in cs["metric_norm"] or cs["metric_norm"] in m_key
        ]
        if not candidates:
            continue
        method_matched = [cs for cs in candidates if cs["method"].lower() in d_ctx]
        targets = method_matched if method_matched else candidates

        # Pick best candidate (exact match first, else closest / proposed)
        any_mean_match = any(_scale_match(d_val, cs["mean"])[0] for cs in targets)
        if any_mean_match:
            continue

        # Check whether draft reported single BEST seed instead of mean
        best_hit = None
        for cs in targets:
            extreme = cs["min"] if cs["direction"] == "lower_is_better" else cs["max"]
            is_best, _ = _scale_match(d_val, extreme)
            if is_best and cs["n"] >= 2:
                best_hit = cs
                break

        target_cs = best_hit or targets[0]
        if best_hit is not None:
            cid = f"CONFLICT-M{mc_idx:02d}"
            mc_idx += 1
            metric_conflicts.append({
                "conflict_id": cid,
                "conflict_type": "BEST_SEED_AS_MEAN",
                "metric": target_cs["metric"],
                "method": target_cs["method"],
                "draft_value": d_val,
                "draft_ref": dm["source_ref"],
                "computed_mean": target_cs["mean"],
                "computed_std": target_cs["std"],
                "computed_n": target_cs["n"],
                "recommended_value": f"{target_cs['mean']} ± {target_cs['std']}",
                "recommended_source": f"table_data:{target_cs['table_ref']}",
                "resolution_status": "needs_author_confirmation",
                "summary": f"Draft claims {target_cs['metric']}={d_val} ({dm['source_ref']}), which matches the single best repeat ({best_hit['max']}) rather than the {target_cs['n']}-run mean {target_cs['mean']} ± {target_cs['std']}.",
            })
        else:
            # Check if any single row matches, or pure discrepancy
            cid = f"CONFLICT-M{mc_idx:02d}"
            mc_idx += 1
            metric_conflicts.append({
                "conflict_id": cid,
                "conflict_type": "metric_mean_mismatch",
                "metric": target_cs["metric"],
                "method": target_cs["method"],
                "draft_value": d_val,
                "draft_ref": dm["source_ref"],
                "computed_mean": target_cs["mean"],
                "computed_std": target_cs["std"],
                "computed_n": target_cs["n"],
                "recommended_value": f"{target_cs['mean']} ± {target_cs['std']}",
                "recommended_source": f"table_data:{target_cs['table_ref']}",
                "resolution_status": "needs_author_confirmation",
                "summary": f"Draft reports {target_cs['metric']}={d_val} ({dm['source_ref']}), whereas raw table ({target_cs['table_ref']}) computes mean={target_cs['mean']} ± {target_cs['std']} (n={target_cs['n']}).",
            })

    # 3. Relative / absolute gain arithmetic & lower-is-better polarity inversion check
    # Compare pairs of methods sharing the same table & metric
    by_tbl_metric: dict[tuple[str, str], list[dict]] = {}
    for cs in computed_stats:
        by_tbl_metric.setdefault((cs["table_ref"], cs["metric_norm"]), []).append(cs)

    gain_re = re.compile(
        r"(?:improv(?:e[ds]?|ing)|gain(?:s|ed)?|higher\s+by|better\s+by|outperform(?:s|ed)?\s+by|提升|提高|高出|降低了?)\s*(?:by|了)?\s*([-+]?\d+(?:\.\d+)?)\s*(%|个百分点)?",
        re.I,
    )
    for blk in manifest.get("draft_blocks", []):
        btxt = blk.get("text", "")
        bref = blk.get("source_ref", "")
        blow = btxt.lower()

        # Lower-is-better polarity check
        for (_, m_norm), entries in by_tbl_metric.items():
            if len(entries) < 2:
                continue
            direction = entries[0]["direction"]
            if direction != "lower_is_better":
                continue
            if m_norm in blow and _POS_IMPROVE_RE.search(blow):
                # Find proposed vs baseline if identifiable
                base_entries = [e for e in entries if any(k in e["method"].lower() for k in ("base", "ref", "ctrl", "control", "sota", "prev"))]
                prop_entries = [e for e in entries if e not in base_entries]
                if base_entries and prop_entries:
                    b_mean = base_entries[0]["mean"]
                    p_mean = prop_entries[0]["mean"]
                    if p_mean > b_mean and not re.search(r"(?:worse|higher|degrad|升高|恶化|增加)", blow):
                        cid = f"CONFLICT-M{mc_idx:02d}"
                        mc_idx += 1
                        metric_conflicts.append({
                            "conflict_id": cid,
                            "conflict_type": "POLARITY_INVERSION",
                            "metric": entries[0]["metric"],
                            "method": prop_entries[0]["method"],
                            "draft_ref": bref,
                            "computed_mean": p_mean,
                            "baseline_mean": b_mean,
                            "recommended_value": f"{prop_entries[0]['method']}={p_mean} vs {base_entries[0]['method']}={b_mean} (lower is better -> proposed is worse)",
                            "recommended_source": f"table_data:{entries[0]['table_ref']}",
                            "resolution_status": "needs_author_confirmation",
                            "summary": f"Lower-is-better metric '{entries[0]['metric']}' is worse for {prop_entries[0]['method']} ({p_mean}) than {base_entries[0]['method']} ({b_mean}), contradicting improvement phrasing at {bref}.",
                        })

        # Gain arithmetic check
        for gm in gain_re.finditer(btxt):
            claimed_gain = float(gm.group(1))
            is_pct = gm.group(2) in ("%", "个百分点")
            for (_, m_norm), entries in by_tbl_metric.items():
                if len(entries) < 2 or m_norm not in blow:
                    continue
                base_entries = [e for e in entries if any(k in e["method"].lower() for k in ("base", "ref", "ctrl", "control"))]
                prop_entries = [e for e in entries if e not in base_entries]
                if not (base_entries and prop_entries):
                    continue
                b_v = base_entries[0]["mean"]
                p_v = prop_entries[0]["mean"]
                if b_v == 0:
                    continue
                abs_diff = abs(p_v - b_v)
                rel_pct = abs((p_v - b_v) / b_v) * 100.0
                # Check if claimed_gain matches abs_diff, abs_diff*100, or rel_pct
                matches = (
                    math.isclose(claimed_gain, abs_diff, rel_tol=0.02, abs_tol=0.15)
                    or (is_pct and math.isclose(claimed_gain, rel_pct, rel_tol=0.02, abs_tol=0.2))
                    or (is_pct and b_v <= 1.0 and p_v <= 1.0 and math.isclose(claimed_gain, abs_diff * 100.0, rel_tol=0.02, abs_tol=0.2))
                )
                if not matches:
                    cid = f"CONFLICT-M{mc_idx:02d}"
                    mc_idx += 1
                    metric_conflicts.append({
                        "conflict_id": cid,
                        "conflict_type": "ARITHMETIC_MISMATCH",
                        "metric": entries[0]["metric"],
                        "method": prop_entries[0]["method"],
                        "draft_value": claimed_gain,
                        "draft_ref": bref,
                        "recommended_value": f"abs_diff={round(abs_diff, 4)}, rel_pct={round(rel_pct, 2)}%",
                        "recommended_source": f"table_data:{entries[0]['table_ref']}",
                        "resolution_status": "needs_author_confirmation",
                        "summary": f"Claimed gain '{claimed_gain}{gm.group(2) or ''}' on {entries[0]['metric']} ({bref}) does not match table arithmetic ({p_v} vs {b_v}: diff={round(abs_diff, 4)}, rel={round(rel_pct, 2)}%).",
                    })

    return computed_stats, metric_conflicts, max_repeats


def _audit_symbols(manifest: dict) -> tuple[list[dict], list[dict]]:
    symbol_occurrences: dict[str, list[dict]] = {}
    symbol_defs: dict[str, list[dict]] = {}

    def_patterns = [
        re.compile(r"(?:where|let|denote|here)\s+\$?(\\[A-Za-z]+(?:_\{?[A-Za-z0-9]+\}?)?|[A-Za-z](?:_\{?[A-Za-z0-9]+\}?)?)\$?\s+(?:is|denotes|represents|stands\s+for|be)\s+([^.;,\n]{3,70})", re.I),
        re.compile(r"(?:其中|设|令)\s*\$?(\\[A-Za-z]+(?:_\{?[A-Za-z0-9]+\}?)?|[A-Za-z](?:_\{?[A-Za-z0-9]+\}?)?)\$?\s*(?:表示|代表|为|是)\s*([^。；，\n]{2,50})"),
    ]

    for blk in manifest.get("draft_blocks", []):
        txt = blk.get("text", "")
        ref = blk.get("source_ref", "")
        for pat in def_patterns:
            for m in pat.finditer(txt):
                sym = m.group(1).strip()
                meaning = re.sub(r"\s+", " ", m.group(2).strip()).lower()
                symbol_defs.setdefault(sym, []).append({"meaning": meaning, "source_ref": ref})

    for ms in manifest.get("math_symbols", []):
        sym = ms["symbol"]
        symbol_occurrences.setdefault(sym, []).append(ms)

    symbols_table = []
    symbol_issues = []
    sc_idx = 1
    su_idx = 1

    all_syms = sorted(set(symbol_occurrences.keys()) | set(symbol_defs.keys()))
    for sym in all_syms:
        occ = symbol_occurrences.get(sym, [])
        defs = symbol_defs.get(sym, [])
        distinct_meanings = []
        for d in defs:
            if not any(d["meaning"] == dm["meaning"] or d["meaning"] in dm["meaning"] or dm["meaning"] in d["meaning"] for dm in distinct_meanings):
                distinct_meanings.append(d)

        status = "VERIFIED"
        if len(distinct_meanings) >= 2:
            status = "SYMBOL_CONFLICT"
            symbol_issues.append({
                "issue_id": f"SYMBOL-CONFLICT-{sc_idx:02d}",
                "issue_type": "symbol_overloading",
                "symbol": sym,
                "definitions": distinct_meanings,
                "detail": f"Symbol '{sym}' is bound to conflicting definitions: " + " vs ".join(f"'{d['meaning']}' ({d['source_ref']})" for d in distinct_meanings),
            })
            sc_idx += 1
        elif len(distinct_meanings) == 0 and len(occ) >= 3:
            status = "SYMBOL_UNDEF"
            symbol_issues.append({
                "issue_id": f"SYMBOL-UNDEF-{su_idx:02d}",
                "issue_type": "undefined_high_freq_symbol",
                "symbol": sym,
                "count": len(occ),
                "source_refs": [o["source_ref"] for o in occ[:5]],
                "detail": f"Symbol '{sym}' appears {len(occ)} times in math expressions without an explicit definition.",
            })
            su_idx += 1

        symbols_table.append({
            "symbol": sym,
            "definition": "; ".join(d["meaning"] for d in distinct_meanings) if distinct_meanings else "[NEED_DEFINITION]",
            "unit_or_domain": "unspecified",
            "first_seen": (occ[0]["source_ref"] if occ else defs[0]["source_ref"]),
            "occurrences": len(occ),
            "consistency_status": status,
        })

    return symbols_table, symbol_issues


def _build_scorecard_and_gaps(
    manifest: dict,
    rubrics: dict,
    parameters: list[dict],
    conflicts: list[dict],
    leakage_risks: list[dict],
    computed_stats: list[dict],
    max_repeats: int,
    symbol_issues: list[dict],
) -> tuple[dict, dict, list[dict]]:
    # Build 6-element ledger
    method_steps = []
    for ca in manifest.get("code_ast", []):
        for st in ca.get("steps", []):
            method_steps.append({
                "step_name": st["name"],
                "input": ", ".join(st.get("inputs", [])) or "unspecified",
                "operation": st.get("operation", ""),
                "output": ", ".join(st.get("outputs", [])) or "unspecified",
                "condition": ", ".join(st.get("conditions", [])) or "none",
                "source_ref": st["source_ref"],
            })

    # Hardware & software env
    hw_items = []
    for sj in manifest.get("slurm_jobs", []):
        for res in sj.get("resources", []):
            hw_items.append({"spec": res["directive"], "source_ref": res["source_ref"]})
    for lg in manifest.get("logs", []):
        for hw in lg.get("hw_env", []):
            hw_items.append({"spec": hw["token"], "source_ref": hw["source_ref"]})

    sw_items = list(manifest.get("env_specs", []))

    # Seeds & repeats
    seed_obs = [p for p in parameters if p["name"] == "seed"]
    repeat_obs = [p for p in parameters if p["name"] == "num_repeats"]
    effective_repeats = max_repeats
    if repeat_obs and isinstance(repeat_obs[0]["value"], (int, float)):
        effective_repeats = max(effective_repeats, int(repeat_obs[0]["value"]))
    if seed_obs and isinstance(seed_obs[0]["value"], list):
        effective_repeats = max(effective_repeats, len(seed_obs[0]["value"]))

    # Datasets & splits
    datasets_splits = []
    for ca in manifest.get("code_ast", []):
        for sp in ca.get("splits", []):
            kw = sp.get("kwargs", {})
            datasets_splits.append({
                "dataset_id": f"DS-{len(datasets_splits)+1:02d}",
                "name": ", ".join(sp.get("args", [])) or "dataset",
                "version": "unspecified",
                "size": "unspecified",
                "preprocessing": "see code/draft",
                "split_ratio": f"test_size={kw.get('test_size', 'unspecified')}",
                "split_method": f"{sp['call']} (stratify={kw.get('stratify', 'unspecified')}, random_state={kw.get('random_state', 'unspecified')})",
                "subset_roles": "train / validation / test",
                "source_ref": sp["source_ref"],
            })

    # Baselines & equal-budget check
    all_text = "\n".join(b.get("text", "") for b in manifest.get("draft_blocks", []))
    has_equal_budget_evidence = bool(re.search(r"(?:equal[- ]budget|same\s+(?:epochs|split|budget)|同预算|相同(?:轮次|划分|预算))", all_text, re.I))
    has_stat_test = bool(re.search(r"(?:p\s*[<≤=]\s*0\.\d+|t-?test|wilcoxon|mann-?whitney|anova|confidence\s+interval|置信区间|显著性检验)", all_text, re.I))

    baselines_controls = []
    seen_methods = set()
    for cs in computed_stats:
        key = (cs["method"], cs["metric"])
        if key in seen_methods:
            continue
        seen_methods.add(key)
        baselines_controls.append({
            "method_name": cs["method"],
            "metric": cs["metric"],
            "baseline_version": "from_table_only",
            "equal_budget_status": "verified" if has_equal_budget_evidence else "unverified",
            "metric_summary": f"{cs['mean']} ± {cs['std']} (n={cs['n']})",
            "stats_method": "mean±std" + (" + stat_test" if has_stat_test else " (no_stat_test)"),
            "source_ref": cs["table_ref"],
            "verification_status": "CONFLICT" if any(c.get("method") == cs["method"] and c.get("metric") == cs["metric"] for c in conflicts) else "VERIFIED",
        })

    # Run commands
    run_commands = []
    for sj in manifest.get("slurm_jobs", []):
        for cmd in sj.get("commands", []):
            run_commands.append({"command": cmd["command"], "source_ref": cmd["source_ref"]})

    stats_sufficiency = "sufficient" if (effective_repeats >= 3 or has_stat_test) else "insufficient_for_significance_claim"

    ledger = {
        "method_steps": method_steps,
        "experimental_setup": {
            "train_val_test_split_roles": "separated" if datasets_splits else "unspecified",
            "hardware": hw_items,
            "software_env": sw_items,
            "random_seeds": seed_obs,
            "num_repeats": effective_repeats,
            "stats_sufficiency": stats_sufficiency,
        },
        "parameters": parameters,
        "datasets_splits": datasets_splits,
        "baselines_controls": baselines_controls,
        "reproducibility_limits": {
            "run_commands": run_commands,
            "placeholders_detected": manifest.get("placeholders", []),
            "ingest_anomalies": manifest.get("ingest_anomalies", []),
        },
        "reported_metrics": computed_stats,
    }

    # Build GAPs
    gaps: list[dict] = []
    g_idx = 1

    def _add_gap(category: str, element: str, severity: str, detail: str, refs: list[str], missing_fields: list[str] | None = None):
        nonlocal g_idx
        gaps.append({
            "gap_id": f"GAP-{g_idx:02d}",
            "category": category,
            "element": element,
            "severity": severity,
            "detail": detail,
            "evidence_refs": refs,
            "missing_fields": missing_fields or [],
        })
        g_idx += 1

    if not method_steps and not manifest.get("draft_blocks"):
        _add_gap("missing_hyperparams_seed_env", "method_steps", "advisory_high", "No executable method steps extracted from code or draft.", [], ["method_steps"])
    if not hw_items:
        _add_gap("missing_hyperparams_seed_env", "experimental_setup", "advisory_high", "Hardware specification (GPU/CPU/RAM) is missing from SLURM, logs, and draft.", [], ["hardware"])
    if not sw_items:
        _add_gap("missing_hyperparams_seed_env", "experimental_setup", "advisory_high", "Software/library versions (requirements/environment/logs) are missing.", [], ["software_env"])
    if not seed_obs and effective_repeats < 2:
        _add_gap("missing_hyperparams_seed_env", "experimental_setup", "advisory_high", "Random seeds and repeat count (>=2) are missing.", [], ["random_seeds", "num_repeats"])
    if not datasets_splits:
        _add_gap("dataset_version_or_split_unclear", "datasets_and_splits", "advisory_high", "Dataset version, size, or train/val/test split protocol not explicitly verified.", [], ["version", "size", "split_ratio", "split_method"])
    if not manifest.get("tables") and not manifest.get("logs"):
        _add_gap("missing_raw_logs_or_placeholders", "baselines_and_controls", "advisory_high", "Raw experimental logs or result tables (.csv/.xlsx/.log) are missing.", [], ["raw_logs_or_tables"])
    if manifest.get("placeholders"):
        _add_gap(
            "missing_raw_logs_or_placeholders",
            "parameters_and_sources",
            "advisory_high",
            f"Draft contains {len(manifest['placeholders'])} unfilled placeholder(s): " + ", ".join(p["token"] for p in manifest["placeholders"][:5]),
            [p["source_ref"] for p in manifest["placeholders"][:5]],
            ["placeholder_values"],
        )
    if baselines_controls and not has_equal_budget_evidence:
        _add_gap(
            "missing_ablation_or_baseline_budget",
            "baselines_and_controls",
            "advisory_high",
            "Baseline comparisons lack explicit equal-budget verification (epochs/hardware/split parity).",
            [b["source_ref"] for b in baselines_controls[:3]],
            ["equal_budget_status"],
        )
    if manifest.get("stat_claims") and stats_sufficiency != "sufficient":
        _add_gap(
            "insufficient_statistical_evidence",
            "baselines_and_controls",
            "actionable_high",
            "Draft claims statistical superiority without >=3 repeats or explicit significance testing.",
            [s["source_ref"] for s in manifest["stat_claims"][:3]],
            ["repeats_ge_3_or_stat_test"],
        )
    if manifest.get("target_venue", "unknown") in ("unknown", "", "auto"):
        _add_gap(
            "unknown_venue_or_language_switch",
            "reproducibility_and_limits",
            "advisory_medium",
            "Target venue style is unspecified; using safe fallback convention.",
            [],
            ["target_venue"],
        )

    # Code stub / disconnected CLI vs reported_metrics mismatch
    stub_sigs = []
    for ca in manifest.get("code_ast", []):
        stub_sigs.extend(ca.get("stub_signals", []))
    if stub_sigs and computed_stats:
        _add_gap(
            "code_metric_reproducibility_mismatch",
            "reproducibility_and_limits",
            "advisory_high",
            "; ".join(f"{s['source_ref']}: {s['detail']}" for s in stub_sigs[:3]),
            [s["source_ref"] for s in stub_sigs[:3]],
            ["executable_implementation"],
        )

    # Shot-noise binomial SE sanity check for [0,1] metrics when shots param is present
    shots_param = next((p for p in parameters if p["name"] == "shots" and isinstance(p.get("value"), (int, float)) and p["value"] > 0), None)
    if shots_param:
        n_shots = float(shots_param["value"])
        for cs in computed_stats:
            mv, sv = cs["mean"], cs["std"]
            if 0.0 < mv < 1.0 and sv > 0 and cs["n"] >= 2:
                binom_se = math.sqrt((mv * (1.0 - mv)) / n_shots)
                if sv < 0.6 * binom_se:
                    _add_gap(
                        "missing_hyperparams_seed_env",
                        "experimental_setup",
                        "advisory_medium",
                        f"Empirical std ({sv}) of {cs['method']} {cs['metric']}={mv} is <60% of binomial shot-noise SE ({binom_se:.4f} at shots={int(n_shots)}); confirm whether metrics come from exact statevector simulation or fixed shot seeds.",
                        [cs["table_ref"]],
                        ["shot_noise_protocol"],
                    )

    # Compute ReproducibilityScorecard
    six_spec = rubrics.get("six_core_elements", {})
    element_checks = {
        "method_steps": [
            ("steps_extracted", len(method_steps) > 0 or len(manifest.get("draft_blocks", [])) > 0),
            ("code_ast_steps", len(method_steps) > 0),
        ],
        "experimental_setup": [
            ("hardware", len(hw_items) > 0),
            ("software_env", len(sw_items) > 0),
            ("random_seeds", len(seed_obs) > 0),
            ("repeats_ge_2", effective_repeats >= 2),
        ],
        "parameters_and_sources": [
            ("params_present", len(parameters) > 0),
            ("no_param_conflicts", not any(c.get("conflict_type") == "parameter_mismatch" for c in conflicts)),
            ("no_placeholders", len(manifest.get("placeholders", [])) == 0),
        ],
        "datasets_and_splits": [
            ("split_detected", len(datasets_splits) > 0),
            ("no_data_leakage", len(leakage_risks) == 0),
        ],
        "baselines_and_controls": [
            ("metrics_tables_present", len(computed_stats) > 0),
            ("equal_budget_verified", has_equal_budget_evidence),
            ("no_metric_distortions", not any(c.get("conflict_type") in ("BEST_SEED_AS_MEAN", "metric_mean_mismatch", "POLARITY_INVERSION", "ARITHMETIC_MISMATCH") for c in conflicts)),
            ("stats_sufficient", stats_sufficiency == "sufficient"),
        ],
        "reproducibility_and_limits": [
            ("run_commands", len(run_commands) > 0),
            ("symbols_consistent", len(symbol_issues) == 0),
        ],
    }

    element_scores = {}
    total_weighted = 0.0
    total_weight = 0.0
    total_verified = 0
    total_conflicted = len(conflicts) + len(leakage_risks) + len(symbol_issues)
    total_missing = 0

    for eid, checks in element_checks.items():
        w = float(six_spec.get(eid, {}).get("weight", 16))
        passed = sum(1 for _, ok in checks if ok)
        total_c = len(checks)
        ratio = passed / max(1, total_c)
        total_verified += passed
        total_missing += (total_c - passed)
        total_weighted += w * ratio
        total_weight += w
        element_scores[eid] = {
            "weight": w,
            "passed_checks": passed,
            "total_checks": total_c,
            "score_pct": round(ratio * 100.0, 1),
            "checks": {name: ok for name, ok in checks},
        }

    scorecard = {
        "readiness_score_pct": round((total_weighted / max(1.0, total_weight)) * 100.0, 1),
        "verified_count": total_verified,
        "conflicted_count": total_conflicted,
        "missing_count": total_missing,
        "elements": element_scores,
    }
    return ledger, scorecard, gaps


def _build_author_questions(
    manifest: dict,
    q_templates: dict,
    conflicts: list[dict],
    leakage_risks: list[dict],
    symbol_issues: list[dict],
    gaps: list[dict],
) -> list[dict]:
    lang = "zh" if manifest.get("language") == "zh" else "en"
    templates = q_templates.get("templates", {})
    raw_questions: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()

    def _render_q(category: str, dedup_key: str, linked_ids: list[str], refs: list[str], fmt_kwargs: dict, override_priority: str | None = None):
        k = (category, dedup_key)
        if k in seen_keys:
            return
        seen_keys.add(k)
        tpl = templates.get(category, {})
        priority = override_priority or tpl.get("priority", "P1")
        q_tmpl = tpl.get(f"question_{lang}") or tpl.get("question_en") or "{detail}"
        try:
            q_text = q_tmpl.format(**fmt_kwargs)
        except Exception:
            q_text = q_tmpl
        raw_questions.append({
            "category": category,
            "priority": priority,
            "linked_ids": linked_ids,
            "evidence_refs": refs,
            "question_text": q_text,
            "why_it_matters": tpl.get(f"why_it_matters_{lang}", tpl.get("why_it_matters_en", "")),
            "expected_reply_format": tpl.get("expected_reply_format", "author confirmation"),
        })

    # 1. Parameter & Metric conflicts (P0)
    for c in conflicts:
        ctype = c.get("conflict_type", "")
        if ctype in ("BEST_SEED_AS_MEAN", "metric_mean_mismatch", "POLARITY_INVERSION", "ARITHMETIC_MISMATCH"):
            _render_q(
                "metric_arithmetic_or_best_seed_distortion",
                f"{ctype}:{c.get('metric')}:{c.get('method')}",
                [c["conflict_id"]],
                [c.get("draft_ref", ""), c.get("recommended_source", "")],
                {
                    "linked_ids": c["conflict_id"],
                    "detail": c.get("summary", ""),
                    "computed_stats": c.get("recommended_value", ""),
                },
                override_priority="P0",
            )
        else:
            _render_q(
                "cross_source_conflict",
                f"param:{c.get('name')}",
                [c["conflict_id"], c.get("param_id", "")],
                [v["source_ref"] for v in c.get("all_values", [])[:4]],
                {
                    "linked_ids": c["conflict_id"],
                    "conflict_summary": c.get("summary", ""),
                    "recommended_value": f"{c.get('recommended_value')}{c.get('recommended_unit', '')}",
                    "recommended_source": c.get("recommended_source", ""),
                },
                override_priority="P0",
            )

    # 2. Data leakage (P0)
    for lk in leakage_risks:
        _render_q(
            "data_leakage_risk",
            f"leak:{lk['source_ref']}:{lk['rule_id']}",
            [lk["leakage_id"]],
            [lk["source_ref"]],
            {
                "location": lk["source_ref"],
                "detail": lk["detail"],
            },
            override_priority="P0",
        )

    # 3. Gaps (P0/P1/P2)
    for g in gaps:
        cat = g["category"]
        _render_q(
            cat,
            f"gap:{cat}:{','.join(g.get('missing_fields', []))}",
            [g["gap_id"]],
            g.get("evidence_refs", []),
            {
                "linked_ids": g["gap_id"],
                "missing_fields": ", ".join(g.get("missing_fields", [])) or g["element"],
                "placeholders": g["detail"],
                "detail": g["detail"],
            },
        )

    # 4. Symbol issues (P2)
    for si in symbol_issues:
        _render_q(
            "symbol_conflict_or_undefined",
            f"sym:{si['symbol']}",
            [si["issue_id"]],
            si.get("source_refs", []),
            {
                "linked_ids": si["issue_id"],
                "detail": si["detail"],
            },
            override_priority="P2",
        )

    prio_rank = {"P0": 0, "P1": 1, "P2": 2}
    raw_questions.sort(key=lambda q: (prio_rank.get(q["priority"], 9), q["category"]))

    final_questions = []
    for idx, q in enumerate(raw_questions, 1):
        qid = f"Q-{idx:02d}"
        q["question_id"] = qid
        q["placeholder_token"] = f"[AUTHOR_CONFIRM: {qid}]"
        q["status"] = "open"
        final_questions.append(q)
    return final_questions


def reconcile_manifest(manifest: dict) -> dict:
    """Run deterministic cross-source reconciliation, verification, and scorecard construction."""
    rubrics = _load_json_resource("methods_rubrics.json")
    q_templates = _load_json_resource("question_templates.json")

    parameters, param_conflicts = _reconcile_parameters(manifest, rubrics)
    computed_stats, metric_conflicts, max_repeats = _verify_tables_and_metrics(manifest, rubrics)
    all_conflicts = param_conflicts + metric_conflicts

    leakage_risks = []
    lk_idx = 1
    seen_lk = set()
    for ca in manifest.get("code_ast", []):
        for sig in ca.get("leakage_signals", []):
            key = (sig["rule_id"], sig["source_ref"])
            if key in seen_lk:
                continue
            seen_lk.add(key)
            leakage_risks.append({
                "leakage_id": f"LEAKAGE-{lk_idx:02d}",
                "rule_id": sig["rule_id"],
                "severity": sig["severity"],
                "source_ref": sig["source_ref"],
                "detail": sig["detail"],
                "code_snippet": sig.get("code_snippet", ""),
                "resolution_status": "needs_author_confirmation",
            })
            lk_idx += 1

    symbols_table, symbol_issues = _audit_symbols(manifest)
    ledger, scorecard, gaps = _build_scorecard_and_gaps(
        manifest=manifest,
        rubrics=rubrics,
        parameters=parameters,
        conflicts=all_conflicts,
        leakage_risks=leakage_risks,
        computed_stats=computed_stats,
        max_repeats=max_repeats,
        symbol_issues=symbol_issues,
    )
    ledger["symbols_notation"] = symbols_table

    author_questions = _build_author_questions(
        manifest=manifest,
        q_templates=q_templates,
        conflicts=all_conflicts,
        leakage_risks=leakage_risks,
        symbol_issues=symbol_issues,
        gaps=gaps,
    )

    return {
        "schema_version": "1.0.0",
        "case_id": manifest.get("case_id", "unknown"),
        "language": manifest.get("language", "en"),
        "discipline": manifest.get("discipline", "general_imrad"),
        "target_venue": manifest.get("target_venue", "unknown"),
        "experiment_ledger": ledger,
        "reproducibility_scorecard": scorecard,
        "conflicts": all_conflicts,
        "leakage_risks": leakage_risks,
        "symbol_issues": symbol_issues,
        "gaps": gaps,
        "author_questions": author_questions,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile IngestManifest into verified ExperimentLedger and Scorecard.")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    with open(args.manifest, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    reconciled = reconcile_manifest(manifest)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "wb") as f:
        f.write((json.dumps(reconciled, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(json.dumps({
        "case_id": reconciled["case_id"],
        "conflicts": len(reconciled["conflicts"]),
        "leakage_risks": len(reconciled["leakage_risks"]),
        "symbol_issues": len(reconciled["symbol_issues"]),
        "gaps": len(reconciled["gaps"]),
        "questions": len(reconciled["author_questions"]),
        "readiness_score_pct": reconciled["reproducibility_scorecard"]["readiness_score_pct"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
