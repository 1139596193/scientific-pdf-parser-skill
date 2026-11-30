# Minimal Illustrative Workflow Example

> **Note**: This example illustrates generic CLI invocation of `scripts/tex_forge.py` on a hypothetical workspace. It does **not** represent formal contest inputs or test answers.

## 1. Probe Environment, Fonts, and Project Dependencies

```bash
python3 -B scripts/tex_forge.py probe \
  --project-dir /app/work/project \
  --work-dir /app/work/state \
  --output-dir /app/output \
  --case-json /input/case.json
```

## 2. Static Pre-Compile Lint (`--strict`)

```bash
python3 -B scripts/tex_forge.py lint \
  --project-dir /app/work/project \
  --work-dir /app/work/state \
  --strict
```

## 3. Multi-Pass Compile + PDF Visual & Overflow Inspection

```bash
python3 -B scripts/tex_forge.py compile \
  --project-dir /app/work/project \
  --work-dir /app/work/state \
  --engine auto \
  --bib-backend auto \
  --max-passes 4 \
  --inspect-pdf \
  --preview-dir /app/work/previews \
  --dpi 150
```

### Optional: Log-Only Diagnosis or Standalone PDF Inspection

```bash
python3 -B scripts/tex_forge.py compile \
  --project-dir /app/work/project \
  --work-dir /app/work/state \
  --parse-logs-only \
  --log-file /app/work/project/main.log \
  --blg-file /app/work/project/main.blg

python3 -B scripts/tex_forge.py inspect-pdf \
  --pdf /app/work/build/main.pdf \
  --preview-dir /app/work/previews \
  --work-dir /app/work/state \
  --dpi 150
```

## 4. Package Editable Deliverables & `result.json`

```bash
python3 -B scripts/tex_forge.py package \
  --project-dir /app/work/project \
  --work-dir /app/work/state \
  --output-dir /app/output \
  --case-json /input/case.json
```

## Illustrative Output Summary (`result.json` excerpt)

```json
{
  "case_id": "example_case_01",
  "status": "completed",
  "project_mode": "existing_latex",
  "main_tex": "main.tex",
  "lint_summary": { "error": 0, "warning": 0, "info": 0 },
  "compilation_summary": {
    "compiled": true,
    "engine_used": "pdflatex",
    "bib_backend_used": "bibtex",
    "converged": true,
    "total_passes": 4
  },
  "pdf_inspection_summary": {
    "passed": true,
    "page_count": 4,
    "overflow_count": 0,
    "glyph_issue_count": 0,
    "unresolved_token_count": 0,
    "blank_page_count": 0
  }
}
```
