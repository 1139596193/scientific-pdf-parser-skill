---
name: latex-writer-compiler
description: >-
  Deterministic LaTeX writing, template migration, static linting, multi-pass
  convergence compilation, file-stack root-cause log diagnosis, and PDF visual
  overflow/glyph verification workflow using tex_forge.py.
---

# LaTeX Writer & Compiler Skill

Use this Skill for any scientific LaTeX task: fixing broken builds, migrating Markdown/DOCX/PDF drafts into journal or thesis templates, repairing formulas/tables/bibliographies, diagnosing TeX logs, and verifying rendered PDF layouts.

## Core Principles

1. **Direct Native Editing**: Read and edit `.tex` and `.bib` files directly with native file tools. Never wrap edits in fragile JSON patches.
2. **Evidence & Source Fidelity**: Read actual input files (`/input/case.json`, `task.md`, source drafts, PDFs, `.bib`, `.log`). Never fabricate missing experimental numbers, citations, software state, or PDF outputs.
3. **Explicit Uncertainty & Traceability**: Mark missing facts, conflicting data, or unconfirmed assumptions inline using `% [AUTHOR_CONFIRM: <reason>]` and record them in change records so `package` surfaces them honestly.
4. **Early Safe Output**: Run `probe` with `--output-dir` at the start so a valid `partial` `result.json` (preserving all `output_contract` fields and `case_id`) is written immediately within budget.
5. **Dual-Lane Verification**: Never trust `exit 0` alone. Verify both source closure (`lint`) and rendered geometry/glyphs (`compile --inspect-pdf` or `inspect-pdf`).

## Tool Entry Point (`scripts/tex_forge.py`)

Run all commands via `python3 -B <skill_dir>/scripts/tex_forge.py <subcommand> ...`. Every command emits bounded JSON (`<= 12,000` chars) and saves full reports under `--work-dir`.

- `probe`: `--project-dir`, `--work-dir`, `--output-dir`, `--case-json`, `--main-tex`
- `lint`: `--project-dir`, `--work-dir`, `--main-tex`, `--strict`
- `compile`: `--project-dir`, `--work-dir`, `--main-tex`, `--engine`, `--bib-backend`, `--max-passes`, `--timeout`, `--parse-logs-only`, `--log-file`, `--blg-file`, `--inspect-pdf`, `--preview-dir`, `--dpi`, `--max-pages`
- `inspect-pdf`: `--pdf`, `--preview-dir`, `--work-dir`, `--dpi`, `--max-pages`
- `package`: `--project-dir`, `--work-dir`, `--output-dir`, `--case-json`, `--main-tex`, `--pdf`, `--preview-dir`, `--changes-json`, `--notes`

Consult `resources/latex_rules.json` when resolving package conflicts, log taxonomy, template restrictions, or CJK font fallbacks.

## 5-Step Fast Closed Loop (5–10 Turns)

### 1. Probe & Snapshot Baseline
Prepare the working copy under `/app/work/project` (never mutate `/input`), then run:

```bash
python3 -B <skill_dir>/scripts/tex_forge.py probe \
  --project-dir /app/work/project --work-dir /app/work/state \
  --output-dir /app/output --case-json /input/case.json
```

Inspect `project_mode` (`existing_latex` vs `greenfield_migration`), `recommended_engine` (`xelatex` / `lualatex` / `pdflatex` / `tectonic`), `recommended_bib_backend`, `fonts.recommended_cjk_main`, `tex_compiler_available`, and `missing_files`.

### 2. Direct Native Edits (6 Baselines)
1. **Root Causes First**: Fix missing `.cls`/`.sty`, fonts, unclosed `{}`/`\begin{}...\end{}`, and unpaired `$` before chasing downstream `Undefined control sequence` cascades.
2. **Preamble & Conflicts**: Load `hyperref` last, followed only by `cleveref`, `glossaries`, `algpseudocode`. Never mix `natbib`+`biblatex`, `cite`+`natbib`, `subfigure`/`subfig`+`subcaption`, `algorithm2e`+`algpseudocode`, or `amssymb`+`newtxmath`/`txfonts`. Use `\usepackage[normalem]{ulem}`. Avoid template-forbidden overrides (`geometry`/`caption` in `IEEEtran`/`acmart`/`llncs`).
3. **Math**: Replace `eqnarray` with `align`/`align*`. Escape `\sin`, `\log`, `\max`. Write upright units (`10\,\mathrm{ms}`, `\si{GHz}`).
4. **Tables & Floats**: Match `&` and `\multicolumn` counts to column spec. Use `booktabs` without `|`. **Never** wrap tables in `\resizebox`/`\scalebox`/`\adjustbox`—use `tabularx`, `p{...}`, `\tabcolsep`, or `longtable`. Include `\caption` and `\label`.
5. **Citation & Ref Closure**: Align every `\cite`/`\citep`/`\citet` with `.bib` entries (`author`/`editor`, `title`, `year`/`date`) and every `\ref`/`\eqref`/`\cref` with a unique `\label`.
6. **Greenfield Migration**: From `.md`/`.txt`/`.docx`/`.pdf` drafts, honor target `.cls`/`.sty` rules, keep factual numbers/citations intact, and tag gaps with `% [AUTHOR_CONFIRM: ...]`.

### 3. Pre-Compile Static Lint
```bash
python3 -B <skill_dir>/scripts/tex_forge.py lint \
  --project-dir /app/work/project --work-dir /app/work/state --strict
```
Fix every `error` (plus `TABLE_RESIZEBOX_HACK` / `MATH_BARE_UNIT` warnings) until exit `0`.

### 4. Multi-Pass Compile & PDF Dual Audit
```bash
python3 -B <skill_dir>/scripts/tex_forge.py compile \
  --project-dir /app/work/project --work-dir /app/work/state \
  --engine auto --bib-backend auto --max-passes 4 \
  --inspect-pdf --preview-dir /app/work/previews --dpi 150
```
Verify `compiled == true` and `pdf_inspection.passed == true` (zero `GEOMETRIC_EDGE_OVERFLOW`, `TOFU_OR_MISSING_GLYPH`, `[?]`/`??`, or `BLANK_OR_ORPHAN_PAGE`). Fix `overfull_boxes`/`MARGIN_PROTRUSION` and re-verify. Use `compile --parse-logs-only --log-file <path> --blg-file <path>` for existing logs, or `inspect-pdf --pdf <path> --preview-dir <dir> --work-dir /app/work/state` for standalone PDF checks.

### 5. Package Deliverables
```bash
python3 -B <skill_dir>/scripts/tex_forge.py package \
  --project-dir /app/work/project --work-dir /app/work/state \
  --output-dir /app/output --case-json /input/case.json
```
Writes clean editable sources (stripped of `.aux`/`.log`/`.fls`), compiled PDF, `previews/*.png`, `diff_report.md`, `reproducibility_manifest.md`, and `result.json`.

## Exception Handling Rules

- **Missing `.sty` Package**: Check if available in project or replaceable with standard TeX Live package (e.g., `booktabs`, `array`, `amsmath`). If unobtainable, document in `--notes` and accept honest `partial` status.
- **Missing CJK Font**: Match `fonts.recommended_cjk_main`/`installed_cjk_fonts` from `probe` (or `cjk_font_fallback_chains` in `resources/latex_rules.json`), update font config, and switch `--engine xelatex`.
- **Missing Template `.cls`**: Never invent a fake `.cls`. Document the missing vendor class in `% [AUTHOR_CONFIRM: ...]` and `--notes`, deliver clean sources, and keep `status="partial"`.
- **Error Cascades**: Always inspect `root_causes` (`is_root_cause=true`) in `compile` output rather than `cascaded_errors`.
- **Compiler Unavailable or Permission Denied**: Do not fabricate PDFs or `"completed"` status. Run `lint --strict` (and `compile --parse-logs-only` if `.log` exists), then `package` with honest `status="partial"`, complete `diff_report.md`, and `reproducibility_manifest.md`.
