#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
methods_state.py - Writing-vs-Verification Separation State Machine for Methods & Experiments.

Top-level imports are strictly restricted to Python standard library.
Manages workspace_state.json with:
  - Full reproducible schema (meta, ingest_summary, experiment_ledger, reproducibility_scorecard,
    conflicts, leakage_risks, symbol_issues, gaps, author_questions, sections, change_log, audit_report)
  - Compact budget-bounded inspect views (overview / ledger / conflicts / questions / scorecard / sections)
  - Incremental patch with --replaces-id support and anti-silent-erasure protection for open
    CONFLICT, LEAKAGE, and raw placeholder records
  - Atomic UTF-8 (no BOM) + LF persistence
"""

import copy
import datetime
import json
import os

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RESOURCES_DIR = os.path.normpath(os.path.join(SCRIPT_DIR, "..", "resources"))


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_templates_spec() -> dict:
    path = os.path.join(RESOURCES_DIR, "templates_spec.json")
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def init_workspace_state(manifest: dict, reconciled: dict) -> dict:
    """Initialize workspace_state.json from IngestManifest and Reconciled ledger."""
    spec = _load_templates_spec()
    blueprints = spec.get("discipline_blueprints", {})
    disc = reconciled.get("discipline") or manifest.get("discipline") or "general_imrad"
    bp = blueprints.get(disc) or blueprints.get("general_imrad") or {}
    lang = reconciled.get("language") or manifest.get("language") or "en"
    title_key = "title_zh" if lang == "zh" else "title_en"

    sections = []
    for sec in bp.get("sections", []):
        sections.append({
            "section_id": sec["section_id"],
            "title": sec.get(title_key) or sec.get("title_en") or sec["section_id"],
            "mapped_elements": sec.get("mapped_elements", []),
            "required_slots": sec.get("required_slots", []),
            "content_md": "",
            "linked_fact_ids": [],
            "linked_question_ids": [],
            "status": "skeleton",
        })

    if not sections:
        sections = [{
            "section_id": "sec_methods_exp",
            "title": "3 方法与实验" if lang == "zh" else "3 Methods and Experiments",
            "mapped_elements": ["method_steps", "experimental_setup", "parameters_and_sources"],
            "required_slots": [],
            "content_md": "",
            "linked_fact_ids": [],
            "linked_question_ids": [],
            "status": "skeleton",
        }]

    known_cite_keys = []
    for ref in manifest.get("references", []):
        for k in ref.get("cite_keys", []):
            if k and str(k) not in known_cite_keys:
                known_cite_keys.append(str(k))
        ck = ref.get("cite_key") or ref.get("source_locator") or ref.get("canonical_id")
        if ck and str(ck) not in known_cite_keys:
            known_cite_keys.append(str(ck))

    ingest_summary = {
        "file_count": len(manifest.get("files", [])),
        "files_by_role": {},
        "anomaly_count": len(manifest.get("ingest_anomalies", [])),
        "anomalies": manifest.get("ingest_anomalies", []),
        "tables_count": len(manifest.get("tables", [])),
        "code_files_count": len(manifest.get("code_ast", [])),
        "env_packages_count": len(manifest.get("env_specs", [])),
        "references_count": len(manifest.get("references", [])),
        "known_cite_keys": known_cite_keys,
        "has_author_draft": any(f.get("role") == "author_draft" for f in manifest.get("files", [])),
        "author_draft_blocks": manifest.get("draft_blocks", []),
    }
    for f in manifest.get("files", []):
        r = f.get("role", "other")
        ingest_summary["files_by_role"][r] = ingest_summary["files_by_role"].get(r, 0) + 1

    state = {
        "schema_version": "1.0.0",
        "meta": {
            "case_id": reconciled.get("case_id") or manifest.get("case_id", "unknown"),
            "language": lang,
            "discipline": disc,
            "target_venue": reconciled.get("target_venue") or manifest.get("target_venue", "unknown"),
            "output_contract": manifest.get("output_contract", {}),
            "status": "partial",
            "created_at": _utc_now(),
            "updated_at": _utc_now(),
        },
        "ingest_summary": ingest_summary,
        "references": copy.deepcopy(manifest.get("references", [])),
        "experiment_ledger": copy.deepcopy(reconciled.get("experiment_ledger", {})),
        "reproducibility_scorecard": copy.deepcopy(reconciled.get("reproducibility_scorecard", {})),
        "conflicts": copy.deepcopy(reconciled.get("conflicts", [])),
        "leakage_risks": copy.deepcopy(reconciled.get("leakage_risks", [])),
        "symbol_issues": copy.deepcopy(reconciled.get("symbol_issues", [])),
        "gaps": copy.deepcopy(reconciled.get("gaps", [])),
        "author_questions": copy.deepcopy(reconciled.get("author_questions", [])),
        "sections": sections,
        "change_log": [
            {
                "seq": 1,
                "timestamp": _utc_now(),
                "action": "init_workspace_state",
                "note": f"Bootstrapped {len(sections)} section skeletons under discipline={disc}, lang={lang}.",
            }
        ],
        "tamper_warnings": [],
        "audit_report": {},
    }
    return state


def _truncate_json(obj, max_chars: int) -> str:
    txt = json.dumps(obj, ensure_ascii=False, indent=2)
    if len(txt) <= max_chars:
        return txt
    return txt[: max(200, max_chars - 60)] + "\n... [TRUNCATED_FOR_BUDGET]"


def build_inspect_view(
    state: dict,
    view: str = "overview",
    section_id: str | None = None,
    compact: bool = True,
    max_chars: int = 6000,
) -> dict:
    """Return a compact, budget-safe read-only view of workspace_state."""
    view_norm = (view or "overview").lower().strip()
    payload: dict = {"view": view_norm, "case_id": state.get("meta", {}).get("case_id", "")}

    if view_norm == "overview":
        payload["meta"] = state.get("meta", {})
        payload["ingest_summary"] = state.get("ingest_summary", {})
        payload["scorecard_summary"] = {
            "readiness_score_pct": state.get("reproducibility_scorecard", {}).get("readiness_score_pct"),
            "verified_count": state.get("reproducibility_scorecard", {}).get("verified_count"),
            "conflicted_count": state.get("reproducibility_scorecard", {}).get("conflicted_count"),
            "missing_count": state.get("reproducibility_scorecard", {}).get("missing_count"),
        }
        payload["counts"] = {
            "conflicts": len(state.get("conflicts", [])),
            "leakage_risks": len(state.get("leakage_risks", [])),
            "symbol_issues": len(state.get("symbol_issues", [])),
            "gaps": len(state.get("gaps", [])),
            "author_questions": len(state.get("author_questions", [])),
            "sections": [{"section_id": s["section_id"], "status": s["status"]} for s in state.get("sections", [])],
        }
    elif view_norm == "ledger":
        ledger = state.get("experiment_ledger", {})
        if compact:
            payload["experiment_ledger"] = {
                "method_steps": ledger.get("method_steps", [])[:25],
                "experimental_setup": ledger.get("experimental_setup", {}),
                "parameters": [
                    {k: p.get(k) for k in ("param_id", "name", "domain", "value", "unit", "source_ref", "status")}
                    for p in ledger.get("parameters", [])[:40]
                ],
                "datasets_splits": ledger.get("datasets_splits", [])[:15],
                "baselines_controls": ledger.get("baselines_controls", [])[:20],
                "reproducibility_limits": ledger.get("reproducibility_limits", {}),
                "symbols_notation": ledger.get("symbols_notation", [])[:25],
            }
        else:
            payload["experiment_ledger"] = ledger
    elif view_norm == "conflicts":
        payload["conflicts"] = state.get("conflicts", [])
        payload["leakage_risks"] = state.get("leakage_risks", [])
        payload["symbol_issues"] = state.get("symbol_issues", [])
    elif view_norm == "questions":
        payload["author_questions"] = state.get("author_questions", [])
        payload["gaps"] = state.get("gaps", [])
    elif view_norm == "scorecard":
        payload["reproducibility_scorecard"] = state.get("reproducibility_scorecard", {})
    elif view_norm == "sections":
        secs = state.get("sections", [])
        if section_id:
            secs = [s for s in secs if s.get("section_id") == section_id]
        if compact and not section_id:
            payload["sections"] = [
                {
                    "section_id": s.get("section_id"),
                    "title": s.get("title"),
                    "status": s.get("status"),
                    "chars": len(s.get("content_md", "")),
                    "linked_fact_ids": s.get("linked_fact_ids", []),
                    "linked_question_ids": s.get("linked_question_ids", []),
                }
                for s in secs
            ]
        else:
            payload["sections"] = secs
    else:
        payload["error"] = f"Unknown inspect view: {view_norm}"

    serialized = json.dumps(payload, ensure_ascii=False)
    if len(serialized) > max_chars:
        payload["_rendered_truncated"] = _truncate_json(payload, max_chars)
    return payload


def _has_explicit_resolution(rec: dict) -> bool:
    return (
        rec.get("resolution_status") == "resolved_by_author"
        and bool(str(rec.get("author_resolution_note", "")).strip())
    )


def apply_patch(
    state: dict,
    patch_payload: dict,
    replaces_id: str | None = None,
    note: str = "",
) -> dict:
    """Incrementally patch sections or ledger entries with anti-silent-erasure protection."""
    tamper_warnings: list[dict] = []
    updated_items: list[str] = []

    # 1. Anti-silent-erasure check for open conflicts, leakage_risks, and raw placeholders
    if "conflicts" in patch_payload and isinstance(patch_payload["conflicts"], list):
        incoming_by_id = {c.get("conflict_id"): c for c in patch_payload["conflicts"] if c.get("conflict_id")}
        merged_conflicts = []
        for old_c in state.get("conflicts", []):
            cid = old_c.get("conflict_id")
            if cid not in incoming_by_id:
                if not _has_explicit_resolution(old_c):
                    tamper_warnings.append({
                        "code": "TAMPER_BLOCKED_CONFLICT_DELETE",
                        "target_id": cid,
                        "detail": f"Blocked silent deletion of unresolved conflict {cid}.",
                        "timestamp": _utc_now(),
                    })
                    merged_conflicts.append(old_c)
                    continue
            else:
                inc = incoming_by_id[cid]
                if inc.get("resolution_status") == "resolved_by_author" and not str(inc.get("author_resolution_note", "")).strip():
                    tamper_warnings.append({
                        "code": "TAMPER_BLOCKED_UNATTESTED_RESOLVE",
                        "target_id": cid,
                        "detail": f"Blocked resolving {cid} without author_resolution_note.",
                        "timestamp": _utc_now(),
                    })
                    merged_conflicts.append(old_c)
                    continue
                merged_conflicts.append(inc)
        for cid, inc in incoming_by_id.items():
            if not any(c.get("conflict_id") == cid for c in merged_conflicts):
                merged_conflicts.append(inc)
        state["conflicts"] = merged_conflicts
        updated_items.append("conflicts")

    if "leakage_risks" in patch_payload and isinstance(patch_payload["leakage_risks"], list):
        incoming_lk = {l.get("leakage_id"): l for l in patch_payload["leakage_risks"] if l.get("leakage_id")}
        merged_lk = []
        for old_l in state.get("leakage_risks", []):
            lid = old_l.get("leakage_id")
            if lid not in incoming_lk and not _has_explicit_resolution(old_l):
                tamper_warnings.append({
                    "code": "TAMPER_BLOCKED_LEAKAGE_DELETE",
                    "target_id": lid,
                    "detail": f"Blocked silent deletion of unresolved data leakage risk {lid}.",
                    "timestamp": _utc_now(),
                })
                merged_lk.append(old_l)
            elif lid in incoming_lk:
                merged_lk.append(incoming_lk[lid])
        for lid, inc in incoming_lk.items():
            if not any(l.get("leakage_id") == lid for l in merged_lk):
                merged_lk.append(inc)
        state["leakage_risks"] = merged_lk
        updated_items.append("leakage_risks")

    # Protect raw placeholders from silent wipe
    old_placeholders = state.get("experiment_ledger", {}).get("reproducibility_limits", {}).get("placeholders_detected", [])
    if "placeholders_detected" in patch_payload:
        inc_ph = patch_payload.get("placeholders_detected")
        if isinstance(inc_ph, list) and len(inc_ph) < len(old_placeholders):
            tamper_warnings.append({
                "code": "TAMPER_BLOCKED_PLACEHOLDER_WIPE",
                "target_id": "placeholders_detected",
                "detail": "Blocked silent removal of detected raw placeholders.",
                "timestamp": _utc_now(),
            })

    # 2. Patch meta fields safely
    if isinstance(patch_payload.get("meta"), dict):
        for k in ("target_venue", "language", "discipline", "status"):
            if k in patch_payload["meta"]:
                state["meta"][k] = patch_payload["meta"][k]
                updated_items.append(f"meta.{k}")

    # 3. Patch experiment_ledger sub-collections incrementally
    ledger = state.setdefault("experiment_ledger", {})
    for list_key, id_key in (
        ("method_steps", "step_name"),
        ("parameters", "param_id"),
        ("datasets_splits", "dataset_id"),
        ("baselines_controls", "method_name"),
        ("symbols_notation", "symbol"),
    ):
        inc_list = patch_payload.get(list_key)
        if not isinstance(inc_list, list):
            continue
        existing = ledger.setdefault(list_key, [])
        if replaces_id:
            replaced = False
            for idx, item in enumerate(existing):
                if item.get(id_key) == replaces_id:
                    if len(inc_list) == 1:
                        existing[idx] = inc_list[0]
                    replaced = True
                    break
            if not replaced:
                existing.extend(inc_list)
        else:
            by_id = {it.get(id_key): i for i, it in enumerate(existing) if it.get(id_key)}
            for it in inc_list:
                key_val = it.get(id_key)
                if key_val and key_val in by_id:
                    existing[by_id[key_val]].update(it)
                else:
                    existing.append(it)
        updated_items.append(list_key)

    if isinstance(patch_payload.get("experimental_setup"), dict):
        ledger.setdefault("experimental_setup", {}).update(patch_payload["experimental_setup"])
        updated_items.append("experimental_setup")

    if isinstance(patch_payload.get("reproducibility_limits"), dict):
        rl = ledger.setdefault("reproducibility_limits", {})
        for k, v in patch_payload["reproducibility_limits"].items():
            if k == "placeholders_detected" and old_placeholders and isinstance(v, list) and len(v) < len(old_placeholders):
                tamper_warnings.append({
                    "code": "TAMPER_BLOCKED_PLACEHOLDER_WIPE",
                    "target_id": "reproducibility_limits.placeholders_detected",
                    "detail": "Blocked silent removal of raw placeholders inside reproducibility_limits.",
                    "timestamp": _utc_now(),
                })
                continue
            rl[k] = v
        updated_items.append("reproducibility_limits")

    # 4. Patch sections (supports list of sections or dict keyed by section_id)
    sections = state.setdefault("sections", [])
    sec_index = {s["section_id"]: i for i, s in enumerate(sections) if s.get("section_id")}

    incoming_sections = patch_payload.get("sections")
    if isinstance(incoming_sections, dict):
        incoming_sections = [{"section_id": k, **v} if isinstance(v, dict) else {"section_id": k, "content_md": str(v)} for k, v in incoming_sections.items()]

    if isinstance(incoming_sections, list):
        for inc_sec in incoming_sections:
            sid = inc_sec.get("section_id") or replaces_id
            if not sid:
                continue
            if replaces_id and sid == replaces_id and sid in sec_index:
                old_sec = sections[sec_index[sid]]
                new_sec = copy.deepcopy(old_sec)
                new_sec.update(inc_sec)
                new_sec.setdefault("status", "drafted")
                if new_sec.get("content_md"):
                    new_sec["status"] = inc_sec.get("status", "drafted")
                sections[sec_index[sid]] = new_sec
                updated_items.append(f"section:{sid}(replaced)")
            elif sid in sec_index:
                sections[sec_index[sid]].update(inc_sec)
                if inc_sec.get("content_md"):
                    sections[sec_index[sid]]["status"] = inc_sec.get("status", "drafted")
                updated_items.append(f"section:{sid}")
            else:
                new_entry = {
                    "section_id": sid,
                    "title": inc_sec.get("title", sid),
                    "mapped_elements": inc_sec.get("mapped_elements", []),
                    "required_slots": inc_sec.get("required_slots", []),
                    "content_md": inc_sec.get("content_md", ""),
                    "linked_fact_ids": inc_sec.get("linked_fact_ids", []),
                    "linked_question_ids": inc_sec.get("linked_question_ids", []),
                    "status": inc_sec.get("status", "drafted" if inc_sec.get("content_md") else "skeleton"),
                }
                sections.append(new_entry)
                sec_index[sid] = len(sections) - 1
                updated_items.append(f"section:{sid}(added)")

    state["meta"]["updated_at"] = _utc_now()
    if state["meta"].get("status") == "partial" and any(s.get("content_md") for s in sections):
        state["meta"]["status"] = "drafting"

    if tamper_warnings:
        state.setdefault("tamper_warnings", []).extend(tamper_warnings)

    seq = len(state.get("change_log", [])) + 1
    state.setdefault("change_log", []).append({
        "seq": seq,
        "timestamp": _utc_now(),
        "action": "apply_patch",
        "replaces_id": replaces_id,
        "updated_items": updated_items,
        "tamper_warnings_count": len(tamper_warnings),
        "note": note,
    })

    return {
        "updated_items": updated_items,
        "tamper_warnings": tamper_warnings,
        "status": state["meta"]["status"],
    }


def save_state(state: dict, path: str) -> None:
    """Atomically save state as UTF-8 (no BOM) with LF line endings."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    tmp_path = f"{path}.tmp.{os.getpid()}"
    content = (json.dumps(state, ensure_ascii=False, indent=2) + "\n").replace("\r\n", "\n")
    with open(tmp_path, "wb") as f:
        f.write(content.encode("utf-8"))
    os.replace(tmp_path, path)


def load_state(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)
