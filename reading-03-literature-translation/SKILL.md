---
name: academic-literature-translation
description: >-
  Faithful academic literature translation for papers, preprints, theses and technical
  reports (PDF, LaTeX, DOCX, Markdown, HTML, TXT). Use when the user asks to translate a
  scientific document into Chinese (or into another target language) while preserving every
  number, unit, formula, citation key, figure/table reference and section structure, and
  when a locked terminology list, a per-unit coverage audit or bilingual deliverables
  (Markdown, LaTeX, DOCX plus a preview image) are required. Scanned PDFs and partial text
  layers are reported as an explicit honest boundary instead of invented content.
---

# 学术文献翻译（保真优先）

面向科研论文、预印本、学位论文与技术报告的精读级翻译。目标不是"读起来通顺"，而是**可信**：数值、公式、引用、术语、段落覆盖逐项可核对。

## 何时使用

- 用户要求把英文（或其他语言）科研文献翻译为中文，或要求中英对照、术语统一、术语表。
- 输入是 PDF（含扫描件）、LaTeX 源码、DOCX、Markdown、HTML、TXT。
- 要求交付可直接编辑的译稿（Markdown / LaTeX / DOCX）以及审计与来源映射报告。

## 四步零摩擦工作流

每一步只做一件事，全部命令在 `scripts/` 目录下执行（`python3` 可用 `py -3` 或本机解释器替代）。

### 1. extract — 解析输入，建立单元与批次

```bash
python3 scripts/translate_pipeline.py extract --input-dir ./input --work-dir ./work --output-dir ./output
```

- `--input-dir`：材料目录（通常含 `case.json`、`task.md` 与论文文件）；`--work-dir`：中间产物目录。
- `--output-dir`（可选）：立刻落盘一份**诚实的** `result.json`（保留原始嵌套 `output_contract`），避免中途失败时无交付。
- `--case-json`：契约文件不在输入目录时显式指定；`--source-file`：只解析指定文件。
- `--max-batch-words`、`--max-batch-units`：批次切分预算，默认 1600 词 / 25 单元，一般无需修改。

产物：`source_units.json`（每单元含 `unit_id`、`page_span`、`section_path`、`translate_policy`）、`ingest_manifest.json`、`batches/`。

### 2. glossary — 挖掘并锁定术语

```bash
python3 scripts/translate_pipeline.py glossary --work-dir ./work
```

- 输出 `glossary_locked.json`（待补 `canonical_target`）与 `glossary_compiled.json`（已编译、可强制校验）。
- `--glossary-file`：并入用户或赛题给定的术语表（JSON/CSV/Markdown 均可）；`--source-lang`、`--target-lang` 默认 `auto`/`zh`；`--max-terms` 控制候选上限。
- 把 `glossary_locked.json` 中 `status` 为 `unresolved` 的条目的 `canonical_target` 填成中文译名，再执行一次 `glossary --work-dir ./work --glossary-file ./work/glossary_locked.json` 即可生效（`audit`/`package` 也会自动重编译）。

### 3. 模型原生翻译 — 直接写译稿，不塞 JSON

新建 `work/translation.md`，每个单元一行锚点，正文紧随其后：

```markdown
## U0014
局部差分隐私（LDP）是一种统计隐私模型，见定义 1 [6]……

## U0015
对两个概率分布 $p$ 与 $q$，全变差距离由 $2^{-1}\|p-q\|_1$ 界定 [7]。
```

- 锚点也支持 `<!-- U0014 -->`、`% U0014`（LaTeX）、`=== U0014 ===`、`[U0014]`。
- 不含锚点时按空行段落顺序对齐；单元数不匹配会被审计判为覆盖不足，请补锚点。
- 也可直接给 JSON（`{"translations": [{"unit_id": "...", "translated_text": "..."}]}`）。

### 4. audit → package — 审计后出包

```bash
python3 scripts/translate_pipeline.py audit --work-dir ./work --translation-file ./work/translation.md --strict
python3 scripts/translate_pipeline.py package --work-dir ./work --translation-file ./work/translation.md --output-dir ./output --format auto
```

- `audit`：`--source-file` 可核对源文件指纹，`--glossary-file` 可临时并入术语表；`--strict` 在硬失败时退出码 2。
- `package`：`--output-dir` 为交付目录，`--format` 取 `auto|md|tex|docx|all`，`--notes` 写入 `result.json`，`--title` 设定文档标题，`--case-json` 指定契约。
- 审计/出包会刷新 `verification_report.json`、`repair_queue.json`、`audit_summary.json`。

## 五个高分硬指标（审计即按此打分）

1. **数值不变量**：数字、百分比、统计量、单位逐字保留，含公式内部的数值。
2. **公式与标记零损坏**：`$…$`、`$$…$$`、`\begin/\end` 成对；`\cite{}`、`[@key]`、图表公式编号原样保留。
3. **术语前后一致**：锁定术语全书同一译法，不得中途换词或使用禁用译名。
4. **段落全覆盖**：不得漏译、整段跳译，不得把中文段落留成英文。
5. **诚实标注**：扫描件、缺页、公式不可读、权限不足时标注 `partial` / `unable_to_process` 并说明边界，绝不编造。

## 诚实边界处置

- 无文字层或 OCR 失败：`translate_policy` 记为 `manual_review_asset`，交付物写明需人工复核，`status` 不得为 `success`。
- 只译到一部分：`status: partial`，在 `uncertainty` 中逐条列出未完成单元。
- 契约字段缺失或类型不符：先修 `result.json`，`package` 会调用 `validate_output` 复核，失败退出码 3。

## 交付物

`result.json`（含嵌套 `output_contract`）、`bilingual_parallel.md`、`translated_document.md/.tex/.docx`、`glossary.md/.json`、`glossary_table.csv/.md`、`verification_report.md`、`translation_audit_and_provenance.md`、`preview_page1.png`。

## 运行约束

- 全部文件 UTF-8 无 BOM、LF 换行；顶层依赖仅 Python 标准库；PDF 解析按需探测 PyMuPDF/pdfplumber/poppler/tesseract，缺失时降级而不崩溃。
- 中间产物只写 `--work-dir`，交付物只写 `--output-dir`；单次标准输出上限 10,000 字符，长报告落在 `audit_summary.json`。