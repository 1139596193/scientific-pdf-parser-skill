---
name: intro-related-work-writer
description: >-
  Drafts, restructures, verifies, and formats academic Introduction and Related Work
  sections in Chinese, English, or bilingual workflows. Trigger on requests such as
  写引言, 整理相关工作, 综述按路线分组对比, 推导研究空白, 核对贡献对齐, 补引用,
  改写或校对引言与相关工作, or drafting/reviewing Introduction and Related Work from
  author drafts, experimental notes, multi-paper PDFs, and BibTeX/RIS/ENW/CSL libraries,
  including degraded boundaries (missing author data, empty bibliography, missing fulltext
  PDFs, conflicting literature conclusions, unknown target venue, or language switching).
---

# Intro & Related Work Writer (`intro-related-work-writer`)

## 1. Core Principles (写作与核对分离 + 四维硬核标准)
1. **立得住 (Grounded Territory)**：引言首段直切领域脉络、具体问题与技术约束；严禁“近年来受到广泛关注”“随着……的快速发展”“众所周知”等空转套话。
2. **分得清 (Taxonomic Synthesis)**：相关工作必须按**问题/方法/技术路线**构建 `TaxonomyRoute` 分组比较（文献 $\ge 4$ 篇时至少 2 条路线），比较机制、适用条件与共同局限；严禁逐篇摘要拼接的流水账。
3. **说得实 (Traceable Gap & Conflict Disclosure)**：研究空白（`GapItem`）须由已引文献的共同局限、未覆盖场景或跨文献冲突推出，并在正文实际引用支撑文献；冲突结论须并列呈现并标注 `[SOURCE_CONFLICT]`；无文献支撑的作者推理须标记 `derivation_type="author_judgment"` 与 `[AUTHOR_JUDGMENT]`。
4. **对得上 (Contribution-Fact Closure)**：每条贡献（`ContributionItem`）必须绑定 `AuthorFactRegistry` 中的真实锚点 `AF-*`，数值与增减极性不得反转，严禁编造数字填平 `XX%`/`[TBD]`，严禁无证据使用 L5 绝对夸大词（“首次”“彻底解决”“全面超越”）。
5. **写作与核对分离 + `[@cite_key]` 统一编译**：正文草稿统一使用 `[@cite_key]` 占位；禁止手写或手改 `[1]` 序号。终稿编译由确定性汇编器按目标体例自动编号并同步参考文献表。

## 2. Fast 4-Command Pipeline (CLI Contract)
All commands run via `python3 -B scripts/intro_rw_cli.py <subcommand> ...` (use `/skills/weekly-skill/scripts/intro_rw_cli.py` in Harbor).

### Step 1: `bootstrap` (Turn 1 — Immediate Ingestion & Early Partial `result.json`)
```bash
python3 -B scripts/intro_rw_cli.py bootstrap \
  --input-dir /input --work-dir /app/work --output-dir /app/output
```
Optional flags: `--case-json <path>`, `--style <auto|gbt7714_numeric|gbt7714_author_year|ieee|apa7|nature|vancouver|springer_lncs|acl_acm>`, `--lang <auto|zh|en|bilingual>`.
- Classifies inputs into 4 isolated roles (`author_manuscript`, `reference_paper`, `bibliography`, `venue_spec`).
- Extracts `AuthorFactRegistry` (`AF-*` + `author_missing_placeholders`), parses & deduplicates bibliography, slices reference PDFs with `(page, block_id)` dual locators, and immediately saves a fallback `partial` `result.json` preserving all `output_contract` fields.

### Step 2: `inspect` (Turns 2–5 — Targeted Read-Only Slicing)
```bash
python3 -B scripts/intro_rw_cli.py inspect --work-dir /app/work --target author_facts --max-chars 6000
python3 -B scripts/intro_rw_cli.py inspect --work-dir /app/work --target bib --max-chars 6000
python3 -B scripts/intro_rw_cli.py inspect --work-dir /app/work --target paper --id REF_PAPER_001 --section limitations --max-chars 6000
```
- Allowed `--target` values: `overview`, `paper`, `author_facts`, `bib`, `anomalies`, `state`, `audit`.
- Optional filters: `--id <paper_id|cite_key>`, `--section <abstract|introduction|related_work|method_summary|experiments_findings|limitations_discussion|conclusion>`, `--max-chars <int>`.
- Always run `inspect` (`author_facts`, `bib`, `paper`) before your first `patch` so IDs (`AF-*`, `cite_key`, `source_file`, `locator`) match parsed reality verbatim.
- For `pdf_missing_in_bib` / abstract-only entries (`bib_only_no_fulltext`): set `evidence_status: "bib_abstract_only"`, restrict `key_findings` to `.bib` abstract claims, and never invent full-text metrics.

### Step 3: `patch` (Turns 6–12 — Evidence Graph & Prose State Updates)
Write a UTF-8 JSON payload to `/app/work/patch_01.json` containing:
- `evidence_cards`: `[card_id, cite_key, source_file, locator, route_id, problem_scope, method_summary, key_findings, applicable_conditions, limitations, verbatim_anchor, evidence_status]`
- `taxonomy_routes`: `[route_id, name, grouping_axis, description, card_ids, shared_strengths, shared_limitations, contrast_with_this_work]`
- `conflicts` (`conflict_records`): `[conflict_id, topic, cite_key_a, claim_a, cite_key_b, claim_b, resolution_note]`
- `gaps` (`gap_items`): `[gap_id, statement, derivation_type, supporting_card_ids, supporting_conflict_ids, how_this_work_addresses, author_fact_ids]`
- `contributions` (`contribution_items`): `[contrib_id, claim_text, claim_category, author_fact_ids, scope_caveat, epistemic_level]`
- `draft_sections`: `title`, `introduction` (`background_problem`, `related_work_transition`, `research_gap`, `core_motivation_and_contributions`), `related_work` (`overview`, `routes: [{route_id, heading, text}]`, `closing_synthesis`), `manual_notes`.

```bash
python3 -B scripts/intro_rw_cli.py patch \
  --work-dir /app/work --payload-file /app/work/patch_01.json --note "Initial evidence graph and draft"
```
Minimal legal `patch_01.json` skeleton (exact keys — do not rename):
```json
{
  "evidence_cards": [{"card_id": "EC-01", "cite_key": "key1", "source_file": "refs/p1.pdf", "locator": "p1|b_1", "route_id": "R-01", "method_summary": "...", "key_findings": "...", "applicable_conditions": "...", "limitations": "...", "verbatim_anchor": "...", "evidence_status": "verified_fulltext"}],
  "taxonomy_routes": [{"route_id": "R-01", "name": "Track A", "grouping_axis": "Mechanism", "card_ids": ["EC-01"], "shared_limitations": "...", "contrast_with_this_work": "..."}],
  "conflicts": [{"conflict_id": "CF-01", "topic": "...", "cite_key_a": "key1", "claim_a": "...", "cite_key_b": "key2", "claim_b": "...", "resolution_note": "..."}],
  "gaps": [{"gap_id": "GAP-01", "statement": "...", "derivation_type": "shared_limitation", "supporting_card_ids": ["EC-01"], "supporting_conflict_ids": [], "how_this_work_addresses": "...", "author_fact_ids": ["AF-001"]}],
  "contributions": [{"contrib_id": "CT-01", "claim_text": "...", "claim_category": "method", "author_fact_ids": ["AF-001"], "scope_caveat": "...", "epistemic_level": "L3"}],
  "draft_sections": {
    "title": "...",
    "introduction": {"background_problem": "...[@key1].", "related_work_transition": "...", "research_gap": "...", "core_motivation_and_contributions": "..."},
    "related_work": {"overview": "...", "routes": [{"route_id": "R-01", "heading": "Track A", "text": "...[@key1]."}], "closing_synthesis": "..."}
  }
}
```
- Omitting `--replaces-id` merges partial updates cleanly by record ID or `draft_sections` key without wiping sibling fields; pass `--replaces-id <id>` for surgical replacement of a single card, route, gap, contribution, CARS move key, or `route_id`.

### Step 4: `finish` (Turns 13–18 — 6-Dim Audit, Assembly, Preview & Finalize)
```bash
python3 -B scripts/intro_rw_cli.py finish --work-dir /app/work --output-dir /app/output
```
Optional flags: `--skip-render` (skip PNG preview rendering), `--allow-partial-on-high` (budget-exhaustion fallback: exits 0 with `status="partial"` even if `actionable_high > 0`).
- Runs 6-dimension `prose_auditor`, compiles `[@cite_key]` via `manuscript_assembler`, writes `intro_related_work_clean.docx`, `intro_related_work_annotated.docx`, `intro_related_work.md`, `intro_related_work.tex`, `references_synced.bib`, `evidence_trace_map.md/.json`, `review_boundaries_and_diff.md`, `audit_report.json`, visual PNG previews, and final `result.json`.
- Inline math in `$...$` is automatically converted to Unicode in `.docx` outputs while preserved intact in `intro_related_work.tex`; `intro_related_work.tex` is emitted as an embeddable section fragment requiring `\usepackage{booktabs}` in the host preamble.
- If `finish` returns exit code `2` (`status="needs_patch"`), inspect `actionable_high_issues`, run targeted `patch --replaces-id ...`, and re-run `finish`.

## 3. Budget Quota (64 Requests / 900s / 16,384 Tokens)
- **Target completion**: 10–18 turns total (`bootstrap` 1 turn -> `inspect` 2–5 turns -> `patch` 1–3 turns -> `finish` + hot-fix 1–3 turns).
- **Early safety net**: `bootstrap` already writes a valid `result.json`. If approaching turn 50 or timeout, finalize with `finish --allow-partial-on-high` rather than leaving empty `/app/output`.

## 4. Dual-Track Severity Redlines (严禁编造消红)
- **`actionable_high` (MUST fix via `patch --replaces-id`)**: `missing_cars_move`, `empty_cliche_detected`, `flat_related_work_no_taxonomy`, `related_work_laundry_list`, `fabricated_cite_key`, `ungrounded_gap`, `gap_evidence_not_cited_in_prose`, `undisclosed_literature_conflict`, `ungrounded_contribution`, `contribution_numeric_or_polarity_mismatch`, `suspected_fabricated_metric`, `overclaiming_contribution`, `ghost_citation`, `uncited_reference`, `incomplete_citation_metadata`, `suspicious_doi_format_or_prefix`, `missing_citation_coverage`, `target_language_mismatch`.
- **`advisory_high` / `advisory_medium` (DO NOT fabricate to clear; finish exits 0 with `completed_with_advisories`)**: structural material gaps (`empty_bibliography`, `no_reference_pdfs`, `pdf_unreadable_or_scanned`, `insufficient_author_material`, `author_missing_placeholders_present`, `bib_only_no_fulltext`, `unknown_target_venue`, `language_switch_detected`, `author_judgment_gap`).

## 5. Exception & Boundary Handling Quick-Reference
| Anomaly / Boundary | Required Behavior & Honest Marker |
|---|---|
| `empty_bibliography` | Do NOT invent references. Mark missing citations with `[NEED_CITATION]` and list in `review_boundaries_and_diff.md`. |
| `bib_only_no_fulltext` / `no_reference_pdfs` | Set card `evidence_status="bib_abstract_only"` (or `unverified_no_source`); do not fabricate experimental details; mark `[UNVERIFIED_REF]`. |
| `pdf_unreadable_or_scanned` | Report unreadable file honestly; exclude corrupted text from evidence cards; do not guess contents. |
| `insufficient_author_material` / `XX%`, `[TBD]` | Never fill placeholders with guessed numbers. Preserve `[NEED_AUTHOR_DATA]` in contributions and comparison table. |
| `unknown_target_venue` | Rely on safe fallback (`zh -> gbt7714_numeric`, `en -> ieee`) and retain `[STYLE_ASSUMED]` for manual confirmation. |
| Cross-paper conflict (`ConflictRecord`) | Cite both `cite_key_a` and `cite_key_b` with differing conditions/results and mark `[SOURCE_CONFLICT]`. |
| `language_switch_detected` | Keep prose strictly in target language while preserving canonical English/Chinese technical terms and exact citations. |
