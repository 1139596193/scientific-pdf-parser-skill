# Minimal CLI example

A generic walkthrough of the four commands. Nothing here is a scoring template: the
material below is a three-sentence toy paragraph, not a benchmark case.

## 1. Ingest

```bash
python3 scripts/translate_pipeline.py extract \
  --input-dir ./input --work-dir ./work --output-dir ./output
```

`extract` prints the case id, the dominant format, how many units are translatable versus
preserved versus needing manual review, and the batch count. Everything it writes lives in
`--work-dir`; `--output-dir` only receives an early, honest `result.json`.

Useful extra flags: `--case-json` (contract file outside `--input-dir`), `--source-file`
(ingest one file only), `--max-batch-words` / `--max-batch-units` (batch budget).

## 2. Lock the terminology

```bash
python3 scripts/translate_pipeline.py glossary --work-dir ./work
```

This writes `glossary_locked.json` with `status: unresolved` entries whose
`canonical_target` is still empty. Fill the target term, then recompile:

```bash
python3 scripts/translate_pipeline.py glossary --work-dir ./work \
  --glossary-file ./work/glossary_locked.json
```

## 3. Translate (plain text, one anchor per unit)

```markdown
## U0001
本节研究信道收缩系数随样本量变化的趋势。

## U0002
当 $n \ge 512$ 时，误差按 $\delta \le 10^{-3}$ 缩放，见式 (7)。
```

Anchors may also be `<!-- U0002 -->`, `% U0002`, `=== U0002 ===` or `[U0002]`. A JSON file
with `{"translations": [{"unit_id": "...", "translated_text": "..."}]}` is accepted too.

## 4. Audit, then package

```bash
python3 scripts/translate_pipeline.py audit --work-dir ./work \
  --translation-file ./work/translation.md --strict

python3 scripts/translate_pipeline.py package --work-dir ./work \
  --translation-file ./work/translation.md --output-dir ./output --format auto
```

`audit` prints one line per dimension (numbers and citations, formula integrity, locked
terminology, paragraph coverage, honesty/hygiene). `--strict` exits with code 2 as soon as a
hard failure remains. `package` renders the deliverables and re-validates the contract;
use `--format tex|docx|all` for extra formats, `--notes` for a run note, `--title` for a
document title.