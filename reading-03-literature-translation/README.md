# 学术文献翻译 Skill（v2）

面向科研文献的精读级翻译技能包：把 PDF / LaTeX / DOCX / Markdown / HTML 材料解析为可核对的翻译单元，产出**保真**的中文译稿与双语对照材料。

- 入口：`scripts/translate_pipeline.py`（四个子命令：`extract` → `glossary` → `audit` → `package`）
- 依赖：Python 3.8+，顶层仅标准库；PDF 解析在运行时探测 PyMuPDF / pdfplumber / poppler / tesseract，缺失即降级
- 契约：输出 `result.json` 始终保留赛题 `output_contract` 的嵌套结构，`status` 只取 `success` / `partial` / `partial_with_warnings` / `unable_to_process`

## 快速开始

```bash
python3 scripts/translate_pipeline.py extract   --input-dir ./input --work-dir ./work --output-dir ./output
python3 scripts/translate_pipeline.py glossary  --work-dir ./work
# 按 SKILL.md 的锚点格式写 work/translation.md（模型直接编辑 Markdown，不必拼 JSON 补丁）
python3 scripts/translate_pipeline.py audit     --work-dir ./work --translation-file ./work/translation.md --strict
python3 scripts/translate_pipeline.py package   --work-dir ./work --translation-file ./work/translation.md --output-dir ./output --format auto
```

`audit` 退出码：`0` 通过、`2` 硬失败（`--strict`）、`1` 运行错误。`package` 退出码：`0` 交付校验通过、`3` 契约校验失败。

## 目录结构

```text
outputs/
├── SKILL.md                     技能说明（触发条件与四步工作流）
├── README.md                    本文件
├── GITHUB_URL.txt               作品仓库地址
├── examples/minimal_example.md  通用 CLI 用法示例
├── resources/academic_invariants.json   学术不变量（单位、逻辑标记、停用词、模板泄漏模式）
└── scripts/
    ├── translate_pipeline.py    统一 CLI：extract / glossary / audit / package
    ├── case_ingestor.py         多格式解析 → 翻译单元、范围约束、批次
    ├── term_extractor.py        术语候选挖掘、术语表校验与编译
    ├── entity_guard.py          数值/单位/引用/公式/逻辑标记指纹
    ├── translation_verifier.py  六维确定性审计（覆盖、长度、术语、实体、逻辑、卫生）
    ├── render_deliverables.py   双语对照、术语表、审计报告、result.json 契约映射
    ├── validate_output.py       交付契约与诚实性硬校验
    └── pdf_engine/              PDF 版面解析、诊断分流、表格公式 OCR
```

## 交付物

`result.json`、`bilingual_parallel.md`、`translated_document.md`（按 `--format` 追加 `.tex` / `.docx` / `preview_page1.png`）、`glossary.md`、`glossary.json`、`glossary_table.csv`、`glossary_table.md`、`verification_report.md`、`translation_audit_and_provenance.md`。

## 设计要点

1. **零摩擦输入**：模型直接写带 `## U0014` 锚点的 Markdown/LaTeX/纯文本译稿，CLI 负责映射回单元；也接受 JSON。
2. **确定性审计**：五类硬指标（数值不变量、公式与标记完整性、术语一致性、段落覆盖率、诚实与卫生）全部由规则判定，不依赖模型自评；数值检查覆盖公式内部。
3. **诚实优先**：扫描件、缺页、不可读资产记为 `manual_review_asset`，宁可 `partial` 也不编造；`validate_output` 会拒绝 `success` 下存在空译或占位符的交付。
4. **可回溯**：每个交付附带 `translation_audit_and_provenance.md`（单元页范围、来源锚点、未决问题）。

## 非官方本地验证记录

在本机（Windows，Python 3.11，仅标准库 + 可选 PyMuPDF/Pillow 环境）以离线方式验证：

| 验证项 | 结果 |
|---|---|
| 英文论文片段（含公式、数值、`\cite{}`）四命令闭环 | `status=success`，五维审计全 PASS |
| 篡改数值 / 破坏 `$` 定界符 / 漏译单元 / 混用术语 | `audit --strict` 退出码 2，四类问题全部命中 |
| 损坏 PDF、无文字层 PDF | 不崩溃，`unable_to_process` 或 `partial`，边界说明完整 |
| 交付契约校验（嵌套 `output_contract`） | `validate_output` PASS |

> 上述为本地离线自测结论，不代表平台正式评分。

## 许可与来源

本技能包为参赛作品，内容原创；`resources/academic_invariants.json` 仅包含通用学术写作不变量（SI 单位、逻辑标记、模板泄漏模式），不含任何第三方受限文本。