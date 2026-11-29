#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
validate_output.py - Automated Delivery Gate for Citation & Reference Management Outputs.
Validates:
  1. result.json schema, case_id, and output_contract completeness
  2. Honest status alignment against actionable_high_count & blocked flags
  3. Deliverable file integrity (manuscript_synced.*, clean/redline DOCX, .bib/.ris/.csl.json re-parse, PNG headers & dimensions)
  4. Advisory/uncertainty verifiability (no silent drops)
Top-level imports are strictly restricted to Python standard library.
"""

import argparse
import json
import os
import struct
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import bib_parser
import docx_citation


def _check_png_valid(png_path: str) -> tuple[bool, tuple[int, int], str]:
    if not os.path.isfile(png_path):
        return False, (0, 0), "missing"
    data = open(png_path, "rb").read()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return False, (0, 0), "invalid_png_signature"
    if data[12:16] != b"IHDR":
        return False, (0, 0), "missing_ihdr"
    w, h = struct.unpack("!II", data[16:24])
    if w <= 0 or h <= 0:
        return False, (w, h), "zero_dimensions"
    return True, (w, h), "ok"


def validate_delivery(output_dir: str, case_json_path: str | None = None) -> dict:
    errors = []
    warnings = []
    checks = {}

    res_path = os.path.join(output_dir, "result.json")
    if not os.path.isfile(res_path):
        return {"passed": False, "errors": ["Missing result.json"], "warnings": [], "checks": {}}

    try:
        result = json.load(open(res_path, "r", encoding="utf-8"))
    except Exception as e:
        return {"passed": False, "errors": [f"Invalid JSON in result.json: {e}"], "warnings": [], "checks": {}}

    if not isinstance(result, dict):
        return {"passed": False, "errors": ["result.json root is not an object"], "warnings": [], "checks": {}}

    # 1. case_id & output_contract check
    case_id = result.get("case_id")
    if not case_id or not str(case_id).strip():
        errors.append("result.json missing non-empty case_id")

    if case_json_path and os.path.isfile(case_json_path):
        try:
            cj = json.load(open(case_json_path, "r", encoding="utf-8"))
            exp_cid = cj.get("case_id")
            if exp_cid and str(case_id) != str(exp_cid):
                errors.append(f"case_id mismatch: got '{case_id}', expected '{exp_cid}'")
            oc = cj.get("output_contract")
            if isinstance(oc, dict):
                req_fields = oc.get("required_fields") or oc.get("required") or [
                    k for k in oc.keys() if k not in ("type", "properties", "required", "required_fields")
                ]
                for rk in req_fields:
                    if rk not in result:
                        errors.append(f"Missing output_contract field '{rk}' in result.json")
                    else:
                        val = result[rk]
                        if isinstance(val, str) and val in ("string", "object", "list", "array"):
                            errors.append(f"Unfilled schema placeholder '{val}' in field '{rk}'")
        except Exception as e:
            warnings.append(f"Could not parse case.json for contract cross-check: {e}")

    # 2. Honest status check
    status = result.get("status")
    audit_sum = result.get("audit_summary") or {}
    act_high = int(audit_sum.get("actionable_high_count", 0))
    adv_high = int(audit_sum.get("advisory_high_count", 0))

    if status not in ("completed", "partial", "blocked"):
        errors.append(f"Invalid status '{status}'; must be completed|partial|blocked")
    if status == "completed" and act_high > 0:
        errors.append(f"Dishonest status='completed' while actionable_high_count={act_high}")

    # 3. Verifiability check: advisory_high items must not be silently dropped
    mri = result.get("manual_review_items") or []
    unc = result.get("uncertainty") or []
    if adv_high > 0 and len(mri) == 0 and len(unc) == 0:
        errors.append(f"advisory_high_count={adv_high} but manual_review_items and uncertainty are both empty")

    # 4. Deliverable files check
    d_man = result.get("deliverables_manifest") or {}
    files_listed = d_man.get("files") or []
    synced_candidates = [f for f in files_listed if f.startswith("manuscript_synced.")]
    if not synced_candidates:
        synced_candidates = [fn for fn in os.listdir(output_dir) if fn.startswith("manuscript_synced.")]
    if status != "blocked":
        if not synced_candidates:
            errors.append("Missing manuscript_synced.<ext>")
        else:
            sp = os.path.join(output_dir, synced_candidates[0])
            if not os.path.isfile(sp) or os.path.getsize(sp) == 0:
                errors.append(f"Empty or missing synced manuscript: {synced_candidates[0]}")
            checks["synced_manuscript"] = synced_candidates[0]

    # DOCX validation
    for dx_name in ("manuscript_clean.docx", "manuscript_redline.docx"):
        dx_p = os.path.join(output_dir, dx_name)
        v_dx = docx_citation.verify_docx_package(dx_p, expect_track_changes=False)
        checks[dx_name] = v_dx["valid"]
        if not v_dx["valid"]:
            errors.append(f"Invalid DOCX {dx_name}: {v_dx['missing_parts'] or v_dx['xml_parse_errors']}")

    # Bibliography exports reverse-parse check
    canon_cnt = len(result.get("canonical_references") or [])
    if canon_cnt > 0 and status != "blocked":
        for bf in ("references_cleaned.bib", "references_cleaned.ris", "references_cleaned.csl.json"):
            bp = os.path.join(output_dir, bf)
            if not os.path.isfile(bp):
                errors.append(f"Missing bibliography export: {bf}")
                continue
            parsed = bib_parser.parse_bibliography_file(bp)
            if len(parsed.get("records") or []) == 0:
                errors.append(f"Reverse-parse produced 0 records for {bf}")
            if parsed.get("parse_warnings"):
                errors.append(f"Reverse-parse warnings in {bf}: {parsed['parse_warnings']}")
            checks[f"reparse_{bf}"] = len(parsed.get("records") or [])

    # Preview PNG validation
    tier_used = d_man.get("preview_tier_used", "skipped")
    prev_files = d_man.get("preview_files") or []
    png_dims = {}
    if tier_used != "skipped":
        pngs = [p for p in prev_files if p.lower().endswith(".png")]
        if not pngs:
            errors.append("Preview tier active but no PNG previews listed")
        for p_rel in pngs:
            ok, dims, msg = _check_png_valid(os.path.join(output_dir, p_rel))
            png_dims[p_rel] = {"valid": ok, "width": dims[0], "height": dims[1], "msg": msg}
            if not ok:
                errors.append(f"Invalid PNG preview {p_rel}: {msg}")
    checks["preview_tier_used"] = tier_used
    checks["preview_pngs"] = png_dims

    return {
        "passed": len(errors) == 0,
        "status": status,
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Validate Citation Skill Output Directory")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--case-json", default=None)
    args = parser.parse_args()
    rep = validate_delivery(args.output_dir, case_json_path=args.case_json)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    if not rep["passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
