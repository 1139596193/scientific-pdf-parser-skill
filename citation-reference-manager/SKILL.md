---
name: citation-reference-manager
description: >-
  Deterministic, verifiable academic citation and reference management skill for Chinese and English
  manuscripts across Markdown, LaTeX, DOCX, PDF, and JATS XML (参考文献与引用管理、精准插引定位、
  全区编号连锁重排、4 级可解释去重与 2024a/b 消歧、BibTeX/RIS/ENW/CNKI/CSL-JSON 互转、
  GB/T 7714-2015/APA7/IEEE/Nature/Vancouver 规范排版、离线 DOI 防伪与论断级来源核验).
  Use when asked to insert citations, renumber references, deduplicate bibliographies, convert
  citation styles, synchronize in-text markers with reference lists, or audit claim-source alignment.
---

# Citation & Reference Management Skill

Execute publication-grade, source-faithful citation synchronization and verification within Harbor's execution budget (**64 model requests / 900 seconds / 16,384 tokens**). Every run enforces deterministic multi-format parsing, explainable deduplication, full-zone renumbering (`body`, `figure_caption`, `table_caption`, `footnote`, `appendix`, `bibliography_section`), and 6-dimension auditing.

---

## 1. Environment & Path Convention

Always invoke Python with `-B` (`python3 -B` on Linux/Harbor, `python -B` on Windows) to avoid bytecode pollution:

```bash
export SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
export INPUT_DIR="${INPUT_DIR:-/input}"
export WORK_DIR="${WORK_DIR:-/app/work}"
export OUTPUT_DIR="${OUTPUT_DIR:-/app/output}"
```

---

## 2. Four Core Guarantees & Anti-Hallucination Rules

1. **挂得对 (Claim-Level Positioning)**: Insert citations directly before terminal punctuation of the exact claim sentence needing attribution, never blindly at paragraph ends.
2. **编得顺 (Bidirectional Closure & Renumbering)**: Keep in-text markers, captions, footnotes, appendices, and reference lists synchronized in strict sequential or author-year order without dangling `[N]` or uncited manuscript bibliography entries.
3. **收得净 (Explainable Dedup & Anti-False-Merge)**: Merge preprints/formal versions and bilingual ZH/EN duplicates with field-level provenance and conflict ledgers; **never merge** distinct works sharing author+year (assign `2024a`/`2024b` only when in-text display labels actually collide).
4. **对得上 (Zero Fabrication & Offline Honesty)**:
   - **Never** invent missing DOIs, volume/issue/page numbers, authors, or abstracts from memory or domain labels.
   - Distinguish **`actionable_high`** (fixable programmatically via `patch`, e.g. numbering gaps, dangling `[99]`, uncited bib entries, broken punctuation) from **`advisory_high`** (requires human confirmation in `manual_review_items`/`uncertainty`, e.g. `DOI_PUBLISHER_MISMATCH`, `REVERSED_PAGE_RANGE`, `MISSING_CORE_METADATA`, `CLAIM_NUMERIC_FACT_MISMATCH`, `CLAIM_SOURCE_MISMATCH`).
   - Mark unverified DOIs honestly as `unverified_offline` and sources lacking abstract/fulltext as `unverifiable_no_source_text`.

---

## 3. Fast 4-Command Workflow (`citation_pipeline.py`)

### Step 1 — `bootstrap` (Ingest, Snapshot, Dedup, Initial Sync & Stage Early Fallback)
```bash
python3 -B "$SKILL_DIR/scripts/citation_pipeline.py" bootstrap \
  --input-dir "$INPUT_DIR" \
  --work-dir "$WORK_DIR" \
  --output-dir "$OUTPUT_DIR" \
  --target-style auto
```
Optional standalone / override flags: `--case-json`, `--manuscript` (repeatable), `--bib` (repeatable), `--sources` (repeatable), `--task-text`.
- Supported `--target-style` values: `auto`, `gbt7714_numeric`, `gbt7714_author_year`, `apa7`, `ieee`, `nature`, `vancouver`.
- Immediately writes an honest `status="partial"` (or `"blocked"` if manuscript is corrupt/empty) fallback `result.json` to `$OUTPUT_DIR`.
- Inspect stdout JSON: check `staged_status`, `target_style`, `merge_groups`, `dangling_citations`, `claim_batch_count`, `actionable_high_count`, and `advisory_high_count`. If `blocked == true`, jump directly to `finish`.

### Step 2 — `inspect` (Read-Only Workspace Slice Lookup)
```bash
python3 -B "$SKILL_DIR/scripts/citation_pipeline.py" inspect --work-dir "$WORK_DIR" --view summary --max-chars 6000
python3 -B "$SKILL_DIR/scripts/citation_pipeline.py" inspect --work-dir "$WORK_DIR" --view dedup --max-chars 6000
python3 -B "$SKILL_DIR/scripts/citation_pipeline.py" inspect --work-dir "$WORK_DIR" --view audit --max-chars 6000
python3 -B "$SKILL_DIR/scripts/citation_pipeline.py" inspect --work-dir "$WORK_DIR" --view batch --batch-index 0 --max-chars 6000
```
Supported `--view` values: `summary`, `batch` (with `--batch-index`), `dedup`, `audit`, `bib`, `manuscript`.

### Step 3 — `patch` (Apply Semantic Citation Ops, Claim Verifications & 1-Round Hotfix)
Write a patch JSON file (or pass `--ops-inline`) containing `citation_ops`, `claim_verifications`, and optional `manual_notes`:
```json
{
  "citation_ops": [
    {
      "op_id": "OP_01",
      "op": "insert_citation",
      "sentence_anchor": "The proposed attention module improves accuracy by 14.2%.",
      "canonical_id": "ref_001",
      "zone": "body",
      "reason": "Attributed quantitative claim to verified journal paper."
    },
    {
      "op_id": "OP_02",
      "op": "delete_citation",
      "raw": "[99]",
      "reason": "Removed dangling reference absent from bibliography."
    }
  ],
  "claim_verifications": [
    {
      "claim_id": "CLM_001",
      "claim_text": "The proposed attention module improves accuracy by 14.2% [1].",
      "canonical_id": "ref_001",
      "verdict": "supported",
      "rationale": "Matches abstract result (14.2% fidelity gain)."
    }
  ],
  "manual_notes": [
    "Confirmed DOI prefix mismatch on ref_006; flagged for author review."
  ]
}
```
Supported `citation_ops` actions: `insert_citation`, `replace_citation`, `delete_citation`, `reorder_sections`, `manual_merge`, `split_merge`, `update_metadata_verified`.
```bash
python3 -B "$SKILL_DIR/scripts/citation_pipeline.py" patch \
  --work-dir "$WORK_DIR" \
  --ops-json "$WORK_DIR/patch_01.json"
```
To replace an earlier op/claim during a targeted hotfix round, pass `--replaces-id OP_01,CLM_001`.

### Step 4 — `finish` (Final Audit, Editable Deliverables, 5-Tier Visual Preview & Validation)
```bash
python3 -B "$SKILL_DIR/scripts/citation_pipeline.py" finish \
  --work-dir "$WORK_DIR" \
  --output-dir "$OUTPUT_DIR"
```
Optional flags: `--skip-preview`, `--force-preview-tier`.
- Produces `result.json`, `manuscript_synced.<ext>`, `manuscript_clean.docx`, `manuscript_redline.docx`, `references_formatted.md`, `references_cleaned.bib`, `references_cleaned.ris`, `references_cleaned.csl.json`, `citation_audit_report.md`, and `preview/*.png` (via `soffice` -> `pymupdf` -> headless browser -> `Pillow` -> stdlib PNG fallback).
- When the input manuscript is `.docx`, `manuscript_clean.docx` and `manuscript_redline.docx` are the primary format-synced deliverables (with native OOXML tables, footnotes, and inline styles), while `manuscript_synced.md` serves as the companion structured plain-text view.
- Automatically runs `validate_output.py` to enforce contract completeness and honest `status`.

---

## 4. Reference Resources & Exception Handling

- Style formatting rules: see `references/style_rules_matrix.md`.
- Deduplication criteria, 27-publisher offline DOI prefix table, and claim alignment verdicts: see `references/dedup_and_verify_guide.md`.
- End-to-end minimal walkthrough: see `examples/minimal_example.md`.

| Exception Condition | Required Handling | Resulting `status` |
|-|-|-|
| Corrupt/blank scanned PDF or empty manuscript | Record in `blocked_reasons` & `uncertainty`; do not fabricate text | `blocked` |
| Unresolved `actionable_high` (dangling `[99]`, out-of-order numbering) | Apply `patch` fix or surface remaining issues honestly | `partial` if `actionable_high_count > 0` |
| Offline `DOI_PUBLISHER_MISMATCH`, `REVERSED_PAGE_RANGE`, or `MISSING_CORE_METADATA` | Preserve original value, flag in `manual_review_items` & `uncertainty` | `completed` (with `advisory_high` alerts documented) |
| Claim numeric or polarity conflict against source abstract/fulltext | Flag `CLAIM_NUMERIC_FACT_MISMATCH` / `CLAIM_SOURCE_MISMATCH` (`polarity_conflict`) | `completed` (with `manual_review_items`) |
