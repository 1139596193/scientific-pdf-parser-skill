# LaTeX Writer & Compiler Skill (`latex-writer-compiler`)

> **Disclaimer**: Local offline test metrics and WorkBuddy cold-start A/B evaluations reported in Section 6 are **Non-Official** engineering verification results only. They do not represent or substitute official platform evaluation scores.

---

## 1. Project Positioning & 5-Command Architecture

`latex-writer-compiler` pairs **direct native `.tex`/`.bib` editing** with **5 deterministic verification tools** (`scripts/tex_forge.py`) to solve four recurring failure modes in scientific LaTeX workflows:

1. **First-Error Cascade Trap**: Baseline Agents chase downstream `Undefined control sequence` or `Emergency stop` messages instead of fixing the root missing `.sty`, unclosed environment, or missing `$` in nested `\input{}` subfiles.
2. **Preamble Order & Conflicts**: Adding one package breaks another (`cleveref` before `hyperref`, `natbib`+`biblatex`, `cite`+`natbib`, `amssymb`+`newtxmath`, `geometry` overriding `IEEEtran`/`acmart`).
3. **Layout Anti-Hacks & Unconverged Refs**: `\resizebox`/`\scalebox` hides wide-table overflow instead of fixing column layout, while single-pass builds leave `[?]`/`??` or bare italic units (`$12 ms$`).
4. **Silent `exit 0` PDF Defects**: Compilers can exit `0` while producing edge overflows, column-gutter collisions, blank pages, or missing-glyph tofu (`U+FFFD`).

```text
  Native File Edits (.tex / .bib)
        ▲                 │
        │                 ▼
  [1. probe] ──► [2. lint --strict] ──► [3. compile --inspect-pdf] ──► [4. inspect-pdf] ──► [5. package]
   (X-ray &       (6 static checks,      (openout_any mirror,            (PNG previews,        (clean tree,
    early          zero-hack rules,       79-col unwrap,                  edge/gutter check,    Unified Diff,
    partial)       difflib bib hints)     root-vs-cascade)                tofu & ?? scan)       repro & JSON)
```

---

## 2. Directory Structure & Quick Start

### Package Inventory (`11` Files)

| Path | Responsibility |
|-|-|
| `SKILL.md` | Agent workflow contract (`name: latex-writer-compiler`), 5-step closed loop, and exception rules |
| `README.md` | Architecture, failure taxonomy, Non-Official verification log, and reuse guide |
| `examples/minimal_workflow.md` | Illustrative 5-command CLI invocation template (non-test example) |
| `resources/latex_rules.json` | 12 package conflict/order rules, 15 log error regexes, 8 template profiles, CJK font fallbacks, SI units |
| `scripts/_latex_common.py` | Pure-stdlib utilities (rule loader, safe encoding reader, `%` stripper, brace matcher, profile inference) |
| `scripts/env_prober.py` | Binary probing, `fc-list` CJK font snapshot, `resources.yaml` reader, dependency graph scan |
| `scripts/tex_linter.py` | 6-category static pre-compile linter with lexical state machine and `difflib` cite/ref suggestions |
| `scripts/compile_engine.py` | Isolated build mirror, multi-pass convergence (`xelatex`/`lualatex`/`pdflatex`/`tectonic` + `biber`/`bibtex`), 79-col log unwrapper & file-stack surgeon |
| `scripts/pdf_inspector.py` | Per-page PNG rendering, physical margin/2-col gutter overflow detector, tofu/`[?]`/`??`/blank-page audit |
| `scripts/delivery_packager.py` | Baseline snapshotter, early `partial` writer, `difflib.unified_diff` ledger, reproducibility manifest, recursive `output_contract` backfill |
| `scripts/tex_forge.py` | Unified 5-subcommand CLI (`probe`, `lint`, `compile`, `inspect-pdf`, `package`) with `<= 12,000` char JSON output |

### Standard 5-Step CLI Workflow

```bash
# 1. Probe environment, fonts, template, and write early partial result.json
python3 -B scripts/tex_forge.py probe \
  --project-dir /app/work/project --work-dir /app/work/state \
  --output-dir /app/output --case-json /input/case.json

# 2. Edit .tex / .bib natively, then run strict pre-compile static lint
python3 -B scripts/tex_forge.py lint \
  --project-dir /app/work/project --work-dir /app/work/state --strict

# 3. Compile with multi-pass convergence + immediate PDF visual/overflow inspection
python3 -B scripts/tex_forge.py compile \
  --project-dir /app/work/project --work-dir /app/work/state \
  --engine auto --bib-backend auto --max-passes 4 \
  --inspect-pdf --preview-dir /app/work/previews --dpi 150

# 4. (Optional) Standalone PDF inspection or log-only diagnosis
python3 -B scripts/tex_forge.py inspect-pdf \
  --pdf /app/work/state/build/main.pdf --preview-dir /app/work/previews --work-dir /app/work/state --dpi 150

# 5. Package clean editable sources, PDF/PNGs, diff_report.md, reproducibility_manifest.md, result.json
python3 -B scripts/tex_forge.py package \
  --project-dir /app/work/project --work-dir /app/work/state \
  --output-dir /app/output --case-json /input/case.json
```

---

## 3. Environment Dependencies, Compatibility & Pure-Stdlib Fallback

Every Python module under `scripts/` restricts **top-level imports** to the Python standard library (`Python 3.11+`) and local sibling modules. Optional libraries and CLI tools are probed dynamically inside functions:

| Component | Preferred Tool / Library | Dynamic Fallback / Degradation |
|-|-|-|
| TeX Compilation | TeX Live (`xelatex`, `lualatex`, `pdflatex` + `biber`, `bibtex`) | Falls back to `tectonic` only when no standard TeX engine exists; otherwise returns `status="compiler_unavailable"` (`partial`) |
| Package & Font Discovery | `kpsewhich`, `fc-list` | Falls back to local `.cls`/`.sty` catalog and `cjk_font_fallback_chains` in `resources/latex_rules.json` |
| PDF Render & Geometry | `pymupdf` (imported as `pymupdf`, never `fitz`) + `pdfplumber` | Falls back to `pdftoppm -png` for rendering; if unavailable, returns honest unverified status without crashing |
| YAML / Bytecode | `PyYAML` (`yaml.safe_load`) & `python3 -B` | Pure-stdlib parser fallback for `resources.yaml`; all files UTF-8 no BOM + LF, zero `__pycache__`/`.pyc` |

---

## 4. Diagnostic Innovations & Failure Mode Matrix

| Failure Mode / Trap | Root-Cause Mechanism | Deterministic Handling |
|-|-|-|
| `openout_any=p` Write Block | External `-output-directory` fails writing subfile `.aux` | `_mirror_project_to_build_dir` copies clean sources to `work_build_dir` and runs passes in `cwd=work_build_dir` with relative paths |
| 79-Column Wrapped Log Paths | TeX Live `max_print_line=79` splits long subfile paths across lines | `_unwrap_tex_log` rejoins wrapped paths/warnings before parenthesis file-stack tracking |
| Cascaded Error Storms | Missing `.sty`/`.cls`/font or `$` triggers downstream `Undefined control sequence` | `parse_tex_logs` isolates `is_root_cause=True` origins and folds cascades under `cascaded_from` |
| Preamble Package Conflicts | `cleveref` before `hyperref`, `natbib`+`biblatex`, `ulem` without `[normalem]` | `tex_linter.py` validates 12 rules against `latex_rules.json` before compiling |
| `\resizebox` Scaling Hack | Shrinks overflowing tables illegibly | `TABLE_RESIZEBOX_HACK` flags `\resizebox`/`\scalebox`/`\adjustbox` and recommends `tabularx`/`p{}`/`booktabs` |
| 2-Col vs 1-Col PDF Overflow | Naive heuristics misclassify CJK font-switched lines as two-column | `_detect_two_column_geometry` checks `>= 3` paired rows with `>= 10pt` gutter; detects `GEOMETRIC_EDGE_OVERFLOW` & `COLUMN_GUTTER_OVERFLOW` |
| Missing `.cls` / Font / Compiler | Offline or incomplete vendor templates fail builds | Never fabricates `.cls` or PDFs; records exact missing asset, CJK font fallbacks, and honest `status="partial"` |
| Data Conflicts & Placeholders | Conflicting numbers or `XX%` placeholders | Never guesses values; preserves originals, tags `% [AUTHOR_CONFIRM: ...]`, and logs into `result.json` & `diff_report.md` |

---

## 5. Scope, Supported Templates & Explicit Limitations

- **Supported Profiles (`resources/latex_rules.json`)**: `IEEEtran`, `acmart`, `llncs`/`svjour3`, `elsarticle`, `neurips`/`iclr`/`cvpr`/`icml`, `sn-jnl`/`nature`, `ctexart`/`ctexrep`/`ctexbook`/`thuthesis`/`ustcthesis`/`pkuthss`/`fduthesis`, `article`/`report`/`book`/`revtex4-2`.
- **No Auto-Install of Missing Vendor Classes**: Proprietary `.cls`/`.sty` files absent from the workspace are reported as `MISSING_CLASS_FILE` (`status="partial"`).
- **No Fabrication**: Missing data, citations, or `XX%` placeholders are never invented; unconfirmed items use `% [AUTHOR_CONFIRM: <reason>]`.
- **Dynamic TeX Macros**: Deep `\expandafter`/`\csname` metaprogramming relies on actual compiler logs (`compile --parse-logs-only` or full `compile`) beyond static regex checks.

---

## 6. Local Offline Verification & WorkBuddy A/B Records (Non-Official)

> **Non-Official Notice**: All tests and WorkBuddy cold-start A/B comparisons below were conducted locally offline for engineering validation and regression testing. They are **not** official platform benchmark scores.

### Offline Deterministic Test Suites (All Passed After Final Hotfixes)
- **Stage 1 Unit Suite (`7 / 7` OK)**: Dependency graph (`env_prober`), 10-rule lint + `difflib` bib recovery, 0-false-positive clean `.tex`, multi-file cascade log surgeon, graceful `compiler_unavailable`, PyMuPDF 3-page defect vs clean PDF, and UTF-8 LF / AST / `-W error::FutureWarning` hygiene.
- **Stage 2 E2E Suite (`7 / 7` OK)**: Full `probe -> lint -> edit -> inspect-pdf -> package` preserving nested `output_contract`, strict `completed` vs `partial` gating, `greenfield_migration` from `.md`, `sys.meta_path` third-party blocking (pure stdlib fallback), `SKILL.md` YAML + `tex_forge.py` AST `20/20` zero-drift, and Stage 1 regressions.
- **Stage 3 Stress Suite (`5 / 5` OK)**: Real `Tectonic 0.17.0` compilation on 2-column `IEEEtran` (`4.59s`, `completed`) and Chinese `ctexart` greenfield (`3.95s`, `completed`), 79-col log unwrapping, calibrated 2-col gutter collision vs clean 2-col control, and missing-`.cls` + conflict + no-compiler `partial` boundary.

### WorkBuddy External Cold-Start Dual-Blind A/B Comparison (`3` Cases × `2` Arms)

Both Baseline (no Skill) and With-Skill arms received identical read-only inputs and equal access to portable `Tectonic 0.17.0`:

| Case | Baseline (No-Skill) | With-Skill (`SKILL.md` + `tex_forge.py`) | Observed Quality Gain |
|-|-|-|-|
| **Case A** (`IEEEtran` cascade) | `completed`, 1p PDF; **1 lint warning** (`FLOAT_HARD_PLACEMENT_H`) | **`completed`**, 1p PDF; **0 errors, 0 warnings** (`[htbp]`) | Template-safe floats plus unified `previews/`, `diff_report.md`, `reproducibility_manifest.md`, `result.json` |
| **Case B** (`draft_zh.md` migration) | `completed`, 1p PDF; ad-hoc layout | **`completed`**, 2p PDF, **0 lint errors/warnings, 0 overflows, 0 tofu** | Standardized `ctexart` + `fontset=fandol`, upright SI units, `booktabs`+`tabularx` (no `\resizebox`), `2` PNG previews |
| **Case C** (Missing `.cls` + conflicts + `XX%`) | `partial`; preserved conflicts & `XX%` | **`partial`**; `5` `% [AUTHOR_CONFIRM: ...]` tags, `+40/-0` diff | Strict non-fabrication & nested `output_contract` preservation |

### Engine Defects Surfaced & Fixed from Empirical Runs
1. **Single-Column CJK False Positives (`pdf_inspector.py`)**: Case B surfaced `13` false `COLUMN_GUTTER_OVERFLOW` warnings on single-column CJK font-switched spans; calibrated `_detect_two_column_geometry` with `>= 10pt` paired gutter checks, dropping Case B false positives to `0`.
2. **Preamble Macro Masking (`tex_linter.py`)**: Masked `\documentclass{custom_journal}` (`_`) and `\usepackage[numbers,sort&compress]{natbib}` (`&`) before prose escape checks, eliminating false syntax errors in Case A/C.
3. **Nested Leaf Backfill & Mode Retention (`delivery_packager.py`, `tex_forge.py`)**: Added `engine_used`, `engine`, `total_passes` (`0` default), and `cjk_fonts` backfill and retained initial `greenfield_migration` mode during `package`.

---

## 7. Resource Reuse & Maintenance

- **Standalone Rules**: `resources/latex_rules.json` (`latex-rules/v1`) can be reused directly by external linters or CI checks.
- **Modular Python APIs**: `probe_environment_and_project()`, `lint_project()`, `parse_tex_logs()`, `compile_latex_project()`, `inspect_compiled_pdf()`, and `package_deliverables()` are directly importable without CLI wrappers.
- **Maintenance**: Keep `SKILL.md` `<= 8,192` bytes and verify CLI flags against `tex_forge.py` AST. Licensed under the MIT License.
