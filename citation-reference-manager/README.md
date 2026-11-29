# Citation & Reference Management Skill (`citation-reference-manager`)

Deterministic, zero-third-party-hard-dependency Skill for academic citation insertion, multi-zone renumbering, explainable deduplication, multi-format bibliography conversion, DOCX Track Changes generation, offline DOI anti-fake auditing, and claim-to-source verification.

---

## 1. Architecture & Directory Layout

- `SKILL.md`: Agent execution contract, 4-command workflow, and anti-hallucination guardrails.
- `scripts/citation_pipeline.py`: Fast 4-command CLI driver (`bootstrap` -> `inspect` -> `patch` -> `finish`).
- `scripts/case_ingestor.py`: Role classifier, SHA-256 provenance snapshots, PDF/DOCX/LaTeX/JATS ingestion, and claim batching.
- `scripts/bib_parser.py`: Pure stdlib parser for BibTeX (brace-depth state machine), RIS, EndNote (`.enw` & XML), CNKI (RefWorks & GB/T 7714 lines), CSL-JSON, JATS `<ref-list>`, LaTeX `\bibitem`, and plain text.
- `scripts/dedup_engine.py`: 4-tier deduplication (exact ID -> cross-version/bilingual surname+metadata -> anti-false-merge guardrails -> authority arbitration & conflict ledger).
- `scripts/style_formatter.py`: 6-style formatter (`gbt7714_numeric`, `gbt7714_author_year`, `apa7`, `ieee`, `nature`, `vancouver`), collision-aware `a/b` suffix disambiguation, and BibTeX/RIS/CSL-JSON export.
- `scripts/manuscript_sync.py`: Multi-zone scanner (`body`, `figure_caption`, `table_caption`, `footnote`, `appendix`, `bibliography_section`) with bracket false-positive guards and surgical sync.
- `scripts/evidence_aligner.py`: Claim-to-source alignment with numeric fact extraction and EN/ZH directional `polarity_conflict` detection.
- `scripts/citation_auditor.py`: 6-dimension auditor with 27-publisher offline DOI prefix anti-fake detection.
- `scripts/docx_citation.py`: Pure stdlib OOXML generator (superscript numeric citations, hanging indents, `<w:ins>`/`<w:del>` Track Changes, footnote/table extraction).
- `scripts/render_deliverables.py`: Dynamic `output_contract` adapter and 5-tier visual preview renderer (`soffice` -> `pymupdf` -> headless browser -> `Pillow` -> pure stdlib PNG).
- `scripts/validate_output.py`: Automated delivery gate checking schema, honest status, DOCX/PNG binary validity, and reverse-parseable bibliography exports.
- `scripts/pdf_engine/`: Multi-column PDF diagnosis, layout parsing, and optional OCR fallback.
- `references/` & `examples/`: Style rules matrix, dedup/verification guide, and minimal usage example.

---

## 2. Supported Formats & Citation Standards

- **Manuscript Inputs**: Markdown (`.md`), Plain Text (`.txt`), LaTeX (`.tex`), Word (`.docx` via pure stdlib OOXML), PDF (`.pdf` via `pymupdf`/`pdfplumber` dynamic probe with pure stdlib fallback), JATS XML (`.xml`).
- **Bibliography Inputs / Exports**: BibTeX (`.bib`), RIS (`.ris`), EndNote (`.enw`, XML), CNKI RefWorks/plain text, CSL-JSON (`.json`), JATS `<ref-list>`, LaTeX `\bibitem`.
- **Target Styles**: `gbt7714_numeric`, `gbt7714_author_year`, `apa7`, `ieee`, `nature`, `vancouver`.

---

## 3. Quick Start (4-Command CLI)

```bash
python3 -B scripts/citation_pipeline.py bootstrap --input-dir ./case_in --work-dir ./work --output-dir ./out --target-style auto
python3 -B scripts/citation_pipeline.py inspect --work-dir ./work --view summary --max-chars 6000
python3 -B scripts/citation_pipeline.py patch --work-dir ./work --ops-json ./work/ops.json
python3 -B scripts/citation_pipeline.py finish --work-dir ./work --output-dir ./out
```

Standalone file flags on `bootstrap`: `--case-json`, `--manuscript`, `--bib`, `--sources`, `--task-text`.
Inspection views on `inspect`: `--view summary|batch|dedup|audit|bib|manuscript`, `--batch-index`, `--max-chars`.
Patch options on `patch`: `--ops-json`, `--ops-inline`, `--replaces-id`.
Finish options on `finish`: `--skip-preview`, `--force-preview-tier`.

---

## 4. Known Limitations & Honest Verification Policy

- **Offline Execution**: Without live CrossRef/arXiv API access, DOI checks verify RFC syntax and 27-publisher prefix consistency; unverified DOIs are explicitly labeled `unverified_offline`.
- **Scanned / Corrupt PDFs**: Blank scanned PDFs without OCR text or corrupted PDF files trigger an honest `status="blocked"` report without hallucinating content.
- **Top-Level Standard Library Only**: All Python modules restrict top-level imports to Python standard library; optional `pymupdf`/`pdfplumber`/`PIL` are dynamically probed inside functions using `import pymupdf` (never deprecated `fitz`).

---

## 5. Local Non-Official External Blind Validation — Not Official Harbor Leaderboard Scores

> **Disclaimer**: All figures below come from **local, non-official, cold-start external blind A/B benchmarks** (`case_01` CN GB/T 7714 numeric, `case_02` EN LaTeX IEEE, `case_03` EN DOCX APA 7th) evaluated under our deterministic rubric (`blind_scorer.py` v2). They are **NOT** official Harbor evaluation leaderboard scores.

| Evaluation Group | Case 01 (`CN GB/T`) | Case 02 (`EN LaTeX IEEE`) | Case 03 (`EN DOCX APA7`) | Mean Score | Notes |
|---|---:|---:|---:|---:|---|
| **External Baseline A** (cold-start, no skill) | 100 | 100 | 100 | **100.00** | Hand-crafted ad-hoc scripts & local Office tooling; altered original prose in Case 01 (`38%` -> `14%`) and moved figure placement in Case 02. |
| **External Skill B (v1)** (initial cold-start) | 92 | 95 | 91 | **92.67** | Exposed 6 real v1 defects: OOXML `ContentType`/missing native footnotes & tables, literal `*...*` in DOCX/`\bibitem`, APA 7th multi-author sort order, GB/T 7714 extra space before `[3]`/`[4]`, `[[CITE:...]]` redline snippet leak, and `dim6` empty-matrix silent-100 loophole. |
| **External Skill B (v2)** (cold-start re-test) | 100 | 100 | 100 | **100.00** | Fixed all 6 v1 defects; all 6 externally generated `.docx` deliverables passed OOXML validation and read-only Microsoft Word opening with zero errors (`validate_output` 3/3 `passed: true`). |

- **Offline Regression & Determinism Gate**: `74/74 PASS` (0 import warnings), `3/3` independent end-to-end repeated runs achieved byte-for-byte `EXACT_MATCH` (`result.json`, `manuscript_synced.md`, `references_formatted.md`, `references_cleaned.bib`), and CLI AST checks passed with 0 drift.

### Key Engineering Advantages Over Strong Baseline Agents

1. **Zero Unauthorized Rewriting & Anti-Hallucination Boundary**: In Case 01, the strong no-skill baseline directly rewrote the manuscript's scientific claim (`-38%` -> `+14%`) and in Case 02 moved a figure block across sections. This Skill enforces strict separation between deterministic formatting/synchronization (`actionable_high`) and human-confirmed scientific judgment (`advisory_high`), preserving author prose and marking polarity conflicts/missing fields honestly without fabrication.
2. **Zero External Hard Dependencies & Cross-Platform Portability**: The no-skill baseline relied on host Word COM automation and ad-hoc temporary scripts that break inside headless Linux evaluation containers without Office installed. This Skill restricts top-level imports to Python standard library only, generates compliant OOXML `.docx` natively, and renders visual previews via a 5-tier fallback chain.
3. **Byte-Level Reproducibility**: Consolidating parsing, 4-tier deduplication, multi-zone renumbering, style formatting, and 6-dimension auditing behind the 4-command CLI yields `3/3` byte-identical `EXACT_MATCH` runs rather than prompt-to-prompt stochastic drift.
