# Deduplication, Offline DOI Anti-Fake & Claim Alignment Guide

## 1. 4-Tier Deduplication & Anti-False-Merge (`dedup_engine.py`)
1. **Tier 1 (Exact Identifier Match, confidence `1.0`)**: Identical normalized DOI, arXiv ID, PMID, or ISBN.
2. **Tier 2 (Cross-Version & Bilingual Metadata Match)**:
   - Normalized title similarity `>= 0.88` + matching canonical first-author surname + year difference `<= 2` (merges arXiv preprints with formal journal/conference publications).
   - Built-in 100+ Chinese surname Hanzi <-> Pinyin map (e.g., `张<->Zhang`, `李<->Li`, `王<->Wang`, `陈<->Chen`, `刘<->Liu`) matching bilingual `title_alt` or identical `year + volume + pages`; preserves both `title` and `title_alt`.
3. **Tier 3 (Anti-False-Merge Guardrails)**:
   - Same author + same year + title similarity `< 0.72` -> **forbidden to merge**; logged to `disambiguation_pairs`.
   - Similar titles with conflicting formal DOIs (excluding `10.48550/arXiv.*` vs formal publisher DOI) -> logged to `ambiguous_pairs` for manual review.
4. **Tier 4 (Authority Arbitration & Conflict Ledger)**:
   - Priority: `journal` > `conference` > `book/thesis/standard/patent/report` > `preprint` > `electronic/other`.
   - Empty fields are backfilled from secondary records; differing non-empty values (`volume`, `issue`, `pages`, `year`, `venue`) are preserved in `conflict_ledger`.

## 2. Offline DOI Prefix vs Publisher Anti-Fake Table (27 Publishers)
`citation_auditor.py` validates DOI syntax (`^10\.\d{4,9}/[-._;()/:a-zA-Z0-9]+$`) and checks whether an exclusive journal/publisher conflicts with the DOI registrant prefix (flagging `DOI_PUBLISHER_MISMATCH` as `advisory_high`):
- `10.1038`: Nature / Springer Nature | `10.1109`: IEEE | `10.1145`: ACM | `10.1016`: Elsevier | `10.1007`: Springer
- `10.1126`: AAAS / Science | `10.1021`: ACS | `10.1039`: RSC | `10.1002`: Wiley | `10.1093`: Oxford University Press
- `10.1017`: Cambridge University Press | `10.1080`: Taylor & Francis | `10.1371`: PLOS | `10.3389`: Frontiers | `10.3390`: MDPI
- `10.48550`: arXiv | `10.1103`: APS | `10.1063`: AIP | `10.1088`: IOP | `10.1073`: PNAS
- `10.1097`: Wolters Kluwer | `10.1177`: SAGE | `10.1056`: NEJM | `10.1136`: BMJ
- `10.1360`: Science China / 中国科学 | `10.11897`: 计算机学报 | `10.13328`: 软件学报

All DOIs without local fulltext or live lookup carry `verification_status: "unverified_offline"`.

## 3. Claim-to-Source Verdicts (`evidence_aligner.py`)
- **`supported`**: Term overlap, sliding-window similarity, numeric facts, and directional polarity align with cited abstract/fulltext.
- **`partially_supported`**: Topic overlaps, but quantitative facts (`missing_numeric_facts`) or exact scope require verification.
- **`unsupported_mismatch`**: Low semantic overlap, mismatched metrics, or directional `polarity_conflict` (e.g., claim asserts increase while source states decrease).
- **`unverifiable_no_source_text`**: Source record lacks both abstract and fulltext; honestly marked instead of guessing from title alone.
