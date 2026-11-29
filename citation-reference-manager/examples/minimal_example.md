# 最小调用示例（Minimal Example — Not Official Evaluation Output）

> **Note**: All inputs and outputs below are synthetic minimal examples illustrating the 4-command interface. They are NOT official evaluation case results.

## 1. Synthetic Input Layout

```text
example_case/
├── case.json
├── task.md
├── draft.md
├── library.bib
└── formal.ris
```

Sample `draft.md`:
```markdown
# Example Manuscript
Recent work achieved a 14.2% gain in circuit fidelity. Invalid ref [99] should be removed.
```

## 2. Four-Command Invocation

```bash
# Step 1: Bootstrap workspace and stage early partial fallback
python3 -B "$SKILL_DIR/scripts/citation_pipeline.py" bootstrap \
  --input-dir ./example_case \
  --work-dir ./work \
  --output-dir ./output \
  --target-style gbt7714_numeric

# Step 2: Inspect dedup merge decisions and audit alerts
python3 -B "$SKILL_DIR/scripts/citation_pipeline.py" inspect \
  --work-dir ./work \
  --view dedup \
  --max-chars 6000

# Step 3: Patch citation insertion & dangling removal
python3 -B "$SKILL_DIR/scripts/citation_pipeline.py" patch \
  --work-dir ./work \
  --ops-inline '{"citation_ops":[{"op_id":"OP_1","op":"insert_citation","sentence_anchor":"Recent work achieved a 14.2% gain in circuit fidelity.","canonical_id":"ref_001"},{"op_id":"OP_2","op":"delete_citation","raw":"[99]"}]}'

# Step 4: Final audit, DOCX/Bib/RIS/CSL-JSON export, preview & validation
python3 -B "$SKILL_DIR/scripts/citation_pipeline.py" finish \
  --work-dir ./work \
  --output-dir ./output
```

## 3. Illustrative `finish` Output (Example Only)

```json
{
  "command": "finish",
  "case_id": "example_case_001",
  "status": "completed",
  "validation_passed": true,
  "actionable_high_count": 0,
  "advisory_high_count": 0,
  "overall_audit_score": 100.0,
  "preview_tier_used": "tier2_pymupdf_typeset",
  "deliverables": [
    "result.json",
    "manuscript_synced.md",
    "manuscript_clean.docx",
    "manuscript_redline.docx",
    "references_formatted.md",
    "references_cleaned.bib",
    "references_cleaned.ris",
    "references_cleaned.csl.json",
    "citation_audit_report.md",
    "preview/manuscript_clean.pdf",
    "preview/manuscript_clean_p1.png",
    "preview/manuscript_redline.pdf",
    "preview/manuscript_redline_p1.png"
  ]
}
```
