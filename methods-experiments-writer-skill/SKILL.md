---
name: methods-experiments-writer
description: >-
  Drafts, restructures, reconciles, audits, and exports reproducible academic Methods and
  Experiments sections in Chinese, English, or bilingual workflows from heterogeneous
  engineering and lab artifacts (Python/R/C++ code, Jupyter notebooks, YAML/JSON/TOML/INI
  configs, requirements/Conda/Dockerfile specs, SLURM scripts, CSV/TSV/XLSX tables, logs,
  author drafts, and reference PDFs/bibliographies). Enforces zero-fabrication grounding,
  AST data-leakage detection, multi-seed arithmetic verification, equal-budget checks, and
  structured author confirmation checklists [AUTHOR_CONFIRM: Q-XX].
---

# Methods & Experiments Writer (`methods-experiments-writer`)

## 1. Core Scientific Principles (四维硬核标准 + 零脑补铁律)
1. **写得全 (6-Element Reproducibility Coverage)**: Every manuscript must cover all six core elements:
   - `method_steps`: ordered executable steps with explicit input, operation, output, termination/branch condition, and `source_ref`.
   - `experimental_setup`: separate training / validation / test workflows, hardware, software versions, random seeds, and repeat counts.
   - `parameters_and_sources`: parameter name, value, unit, target scope, and truth source (`config`/`code`/`log`/`author_confirm`), aligned verbatim with prose.
   - `datasets_and_splits`: dataset name, version, size, preprocessing, split ratio, randomization/stratification method, and subset roles.
   - `baselines_and_controls`: baseline versions, equal-budget parity verification (`epochs`/`hardware`/`split`), metrics, and statistical tests.
   - `reproducibility_and_limits`: exact execution commands, checklist items, and concrete failure modes / applicability boundaries (never vague boilerplate).
2. **写得准 (Truth-Source Priority & Non-Silent Arbitration)**:
   - Priority ranks: `log_metrics / table_data / env_spec / notebook_output (1) > config / code / notebook / slurm_script (2) > protocol_notes (3) > author_draft (4) > reference_pdf (5)`.
   - Never silently overwrite conflicting values. Keep both sources, cite the recommended engineering truth, and mark `[AUTHOR_CONFIRM: Q-XX]`.
   - Verify multi-seed means/stds arithmetically; never report a single best seed as the mean (`BEST_SEED_AS_MEAN`) or invert lower-is-better metric polarity (`MAE`/`RMSE`/`Loss`/`Latency`).
3. **做得着 (Leakage, Environment & Command Closure)**:
   - Surface AST-detected data leakage (`fit_transform` before `train_test_split` or test set in tuning/early stopping) explicitly; never write "no data leakage" when `leakage_risks` is non-empty.
   - Never fabricate missing GPUs, library versions, dataset versions, or numbers to replace `XX%` / `[TBD]`. Preserve missing slots via `[AUTHOR_CONFIRM: Q-XX]`.
4. **说得住 (5-Tier Epistemic & Statistical Guard)**:
   - Do not claim "significantly outperforms" / "显著优于" without `repeats >= 3` or explicit statistical testing (`p-value` / CI).
   - Do not claim "strictly fair comparison" / "严格同预算公平对比" when `equal_budget_status == "unverified"`.

## 2. Fast 4-Command CLI Pipeline
Run with `python3 -B /skills/weekly-skill/scripts/methods_exp_cli.py <subcommand> ...` (or `scripts/methods_exp_cli.py` locally).

### Step 1: `bootstrap` (Turn 1 — Full-Stack Ingestion & Early Partial `result.json`)
```bash
python3 -B scripts/methods_exp_cli.py bootstrap \
  --input-dir /input --work-dir /app/work --output-dir /app/output
```
Optional flags: `--case-json <path>`, `--language <auto|zh|en|bilingual>`, `--discipline <auto|ml_ai_computational|wet_lab_bio_chem|theory_simulation_quantum|general_imrad>`, `--venue <auto|gbt7714|ieee|apa7|nature|springer_lncs|acl_acm>`.
- Classifies heterogeneous inputs, runs Python AST parameter/seed/split/leakage probes, parses `.ipynb`/`.xlsx`/`.csv`/`.yaml`/`.toml`/`.log`/SLURM/env/DOCX/PDF/Bib, computes `ReproducibilityScorecard`, generates `Q-*` questions, and writes an early honest `partial` `/app/output/result.json`.

### Step 2: `inspect` (Turns 2–4 — Bounded Read-Only Inspection)
```bash
python3 -B scripts/methods_exp_cli.py inspect --work-dir /app/work --view overview --max-chars 12000
python3 -B scripts/methods_exp_cli.py inspect --work-dir /app/work --view conflicts --max-chars 12000
python3 -B scripts/methods_exp_cli.py inspect --work-dir /app/work --view ledger --max-chars 12000
python3 -B scripts/methods_exp_cli.py inspect --work-dir /app/work --view questions --max-chars 12000
```
- Allowed `--view` values: `overview`, `ledger`, `conflicts`, `questions`, `scorecard`, `sections`, `all`.
- Optional filters: `--section <section_id>`, `--max-chars <int>`.
- Inspect `conflicts`, `ledger`, and `questions` before patching so prose cites real parameter values, `Q-*` markers, and `[@cite_key]` keys verbatim.

### Step 3: `patch` (Turns 5–10 — Incremental Drafting & Anti-Tamper Protection)
Write a UTF-8 JSON payload to `/app/work/patch_01.json` (or pass `--patch-json '<json>'`) and apply:
```bash
python3 -B scripts/methods_exp_cli.py patch \
  --work-dir /app/work --patch-file /app/work/patch_01.json --note "Draft grounded methods and experiments"
```
Optional flags: `--replaces-id <section_id_or_item_id>`, `--patch-json <json>`, `--note <text>`.
Minimal `patch_01.json` skeleton:
```json
{
  "sections": [
    {
      "section_id": "sec_method_pipeline",
      "title": "3.1 Methodology and Executable Pipeline",
      "content_md": "Step 1 takes raw inputs X and normalizes features... [AUTHOR_CONFIRM: Q-03].",
      "linked_fact_ids": ["P-01"],
      "linked_question_ids": ["Q-03"]
    }
  ]
}
```
- Open `conflicts`, `leakage_risks`, and `placeholders_detected` are protected against silent deletion (`tamper_warnings`).

### Step 4: `finish` (Turns 11–16 — 8-Dim Audit, Multi-Format Build & Visual Previews)
```bash
python3 -B scripts/methods_exp_cli.py finish \
  --work-dir /app/work --output-dir /app/output --emit-chart auto
```
Optional flags: `--allow-partial-on-high`, `--skip-preview`, `--emit-chart <auto|always|never>`.
- Runs 8-dimension `methods_auditor`:
  1. `PROVENANCE_ALIGNMENT` (numbers, units, polarity, hardware & framework versions)
  2. `SIX_ELEMENTS_COVERAGE` (omitted facts vs honestly disclosed source gaps)
  3. `LEAKAGE_AND_FAIRNESS` (AST leakage disclosure & equal-budget claim guard)
  4. `SYMBOLS_AND_ABBR` (`glossary_abbr_guard`, balanced `$...$`, symbol disambiguation)
  5. `CONFLICT_AND_PLACEHOLDER_GUARD` (non-silent conflict & anti-placeholder hallucination)
  6. `EPISTEMIC_AND_LIMITATIONS` (banned vague limitations & statistical significance guard)
  7. `CITATION_CLOSURE` (`[@cite_key]` closure against ingested bibliography)
  8. `LANG_AND_SYNTAX` (target language match, no duplicate numbering or broken Markdown)
- Exit code `2` (`status="needs_patch"`): inspect `repair_instructions`, patch with `--replaces-id <section_id>`, and re-run `finish`.
- On pass (or `--allow-partial-on-high`), exports `methods_and_experiments.md`, `methods_and_experiments.docx` (Clean OOXML), `methods_and_experiments_redline.docx` + `change_diff_ledger.md` (when `author_draft` exists), `methods_and_experiments.tex` (`booktabs`), 6 CSV/MD reproducibility files, real-data `results_comparison_chart.png/.svg` (only when `>=2` methods share a verified metric), HTML/PDF/PNG previews, and final `result.json`.

## 3. Dual-Track Severity & Budget Policy (64 Requests / 900s / 16,384 Tokens)
- **`actionable_high` (MUST fix via `patch --replaces-id`)**: `FABRICATED_FACT`, `POLARITY_INVERSION`, `OMITTED_AVAILABLE_FACT`, `UNDISCLOSED_DATA_LEAKAGE`, `UNVERIFIED_EQUAL_BUDGET_CLAIM`, `ABBR_CONFLICT_EXPANSION`, `UNBALANCED_MATH_DELIMITERS`, `SILENT_CONFLICT_RESOLUTION`, `PLACEHOLDER_HALLUCINATED`, `VAGUE_LIMITATIONS`, `OVERCLAIMED_SIGNIFICANCE`, `OVERCLAIMED_L5_ASSERTION`, `UNRESOLVED_CITATION`, `TARGET_LANGUAGE_MISMATCH`, `ILLEGAL_CONTROL_CHARS`.
- **`advisory_high` (DO NOT fabricate to clear; finish exits 0 with `status="partial"`)**: `SOURCE_GAP_DISCLOSED` when raw materials lack logs, seeds, hardware/software versions, dataset versions/splits, or baseline equal-budget proof and prose honestly retains `[AUTHOR_CONFIRM: Q-XX]`.
- **Budget discipline**: Target 8–16 turns (`bootstrap` 1 -> `inspect` 2–3 -> `patch` 1–3 -> `finish`/fix 1–2). If approaching turn 50 or 750s, finalize safely with `finish --allow-partial-on-high`.

## 4. Boundary & Cross-Discipline Handling
| Boundary / Condition | Required Action |
|---|---|
| Missing logs / `XX%` / `[TBD]` | Never invent metrics. Preserve gap via `[AUTHOR_CONFIRM: Q-XX]`. |
| Config vs draft conflict | Cite recommended engineering source, keep both values, mark `[AUTHOR_CONFIRM: Q-XX]`. |
| AST data leakage detected | Disclose exact `file:Lline` risk; never state "no data leakage". |
| Unverified equal-budget / repeats < 3 | Drop "strictly fair" / "significantly outperforms"; request confirmation via `Q-XX`. |
| Wet-lab / simulation inputs | Select `wet_lab_bio_chem` or `theory_simulation_quantum` blueprint; preserve units (`°C`, `mol/L`, `V`, `qubits`, `shots`). |
| Unknown target venue / language switch | Safe fallback (`zh -> gbt7714_numeric`, `en -> ieee`); keep prose strictly in target language. |
