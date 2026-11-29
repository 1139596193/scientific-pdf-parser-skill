# Intro & Related Work Writer (`intro-related-work-writer`)

面向科研论文「引言（Introduction）与相关工作（Related Work）」写作、改写、分组对比、研究空白推导与贡献核对的确定性 Agent Skill。

## 1. 核心定位与方法论

针对通用 Agent 在学术引言与相关工作写作中常见的四类顽疾——**空转套话开篇、逐篇摘要流水账、研究空白无文献推导依据、贡献声称与实验数据/图表脱节或编造数字**——本 Skill 采用**“写作与核对分离”**架构：

1. **四维质量标准**：
   - **立得住**：基于 CARS 4 大逻辑块（背景问题、相关工作衔接、研究空白、动机与贡献），禁用中英文空转套话黑名单；
   - **分得清**：强制按问题/方法/技术路线构建 `TaxonomyRoute` 并导出 6 维对比真表，反流水账连接词与连续摘要句首检测；
   - **说得实**：每条 `GapItem` 须溯源至 `EvidenceCard` 局限或 `ConflictRecord` 冲突（纯作者推理须显式标为 `author_judgment` / `[AUTHOR_JUDGMENT]`）；
   - **对得上**：从作者底稿自动抽取 `AuthorFactRegistry`（`AF-*` 锚点 + 数值与方向极性），贡献条目须绑定真实 `AF-*` 锚点并经过 5 级认知强度护栏；
   - **统一编译**：正文使用 `[@cite_key]` 占位，汇编器按目标体例自动编号并保证正文引文与参考文献列表 100% 双向闭合。

## 2. 目录与模块架构

```text
outputs/
├── SKILL.md                        # Agent 技能指令与 4 命令契约（<= 12 KB）
├── README.md                       # 完整使用说明、方法论与边界文档
├── resources/
│   ├── writing_rubrics.json        # CARS 信号、套话黑名单、反流水账规则、5 级认知梯、边界占位符
│   ├── style_profiles.json         # 6 种引文/排版体例规范及 unknown 回退策略
│   └── templates_spec.json         # 6 列路线对比表架构与 5 模块溯源映射规范
└── scripts/
    ├── intro_rw_cli.py             # 极速 4 命令驱动器（bootstrap / inspect / patch / finish）
    ├── source_ingestor.py          # 角色四分流、防跨论文串扰、双定位符 PDF 解析、AuthorFactRegistry
    ├── evidence_matrix.py          # 证据图谱 CRUD、--replaces-id 热修、图谱校验与对比表导出
    ├── prose_auditor.py            # 6 维确定性审计引擎与双轨告警分层（actionable vs advisory）
    ├── manuscript_assembler.py     # [@cite_key] 编译器与 DOCX/MD/LaTeX/Bib/溯源报告组装器
    ├── docx_renderer.py            # 纯标准库 OOXML 渲染器（原生真表、脚注、上标、高亮行）
    ├── render_deliverables.py      # 5 级视觉预览链与嵌套 output_contract 适配器
    ├── style_formatter.py          # 6+2 体例格式化与 unknown 安全回退
    ├── bib_parser.py               # BibTeX/RIS/ENW/EndNote XML/CNKI/CSL-JSON 解析
    ├── dedup_engine.py             # 4 级文献去重与防误合并引擎
    └── pdf_engine/                 # 双栏保序 PDF 解析、诊断与表格公式处理
```

## 3. 适用学科、语种与引文格式支持

- **适用学科**：计算机科学、量子信息与物理、人工智能/机器学习、生物医学与工程实证类科研论文（中英文期刊、会议论文与学位论文引言/综述章节）。
- **语种支持**：中文（`zh`）、英文（`en`）、中英双语（`bilingual`），支持跨语种参考文献（如英文参考 PDF 支撑中文引言写作）的术语一致性提示。
- **引文与排版体例**：支持 `gbt7714`（顺序编码 `gbt7714_numeric` 与著者-出版年 `gbt7714_author_year`）、`ieee`、`apa7`、`nature`、`vancouver`、`springer_lncs`、`acl_acm`。
  - **未知格式安全回退**：当目标期刊或体例未知时，中文默认回退至 `gbt7714_numeric`，英文默认回退至 `ieee`，并在交付物中保留 `[STYLE_ASSUMED]` 人工确认项。

## 4. 运行环境与零三方依赖降级矩阵

所有 Python 脚本顶层**仅导入 Python 标准库**，第三方库全部采用函数内延迟导入与纯标准库降级：

| 能力 | 首选路径 | 降级路径（无三方依赖/无系统工具） |
|---|---|---|
| PDF 解析 | `pymupdf` / `pdfplumber`（通过 `pdf_engine` 双栏保序） | 纯标准库流解码回退 + 损坏/扫描件显式标注 `pdf_unreadable_or_scanned` |
| DOCX 生成 | 纯标准库 `zipfile` + `ElementTree`（`docx_renderer.py`） | 零依赖直接产出合规 OOXML（原生 `<w:tbl>` 真表与 `word/footnotes.xml`） |
| 视觉预览渲染 | Tier 1 LibreOffice + PyMuPDF | Tier 2.5 无头 Edge/Chrome → Tier 2 PyMuPDF 排版 → Tier 3 Pillow → Tier 4 纯 stdlib 5x7 位图 PNG |
| 文献解析/去重/格式化 | 纯标准库（`bib_parser.py`, `dedup_engine.py`, `style_formatter.py`） | 零依赖离线运行，内置 27 家出版商 DOI 前缀校验 |

## 5. 快速上手与最小调用示例

### 5.1 标准 4 命令调用流程

```bash
# 1. 摄取输入材料并落盘保底 result.json
python3 -B scripts/intro_rw_cli.py bootstrap \
  --input-dir /input --work-dir /app/work --output-dir /app/output

# 2. 按需只读切片检查作者事实与参考论文定位符
python3 -B scripts/intro_rw_cli.py inspect --work-dir /app/work --target author_facts --max-chars 6000
python3 -B scripts/intro_rw_cli.py inspect --work-dir /app/work --target paper --id REF_PAPER_001 --section limitations

# 3. 写入证据卡、路线分组、空白推导、贡献锚点与正文草稿（使用 [@cite_key]）
python3 -B scripts/intro_rw_cli.py patch \
  --work-dir /app/work --payload-file /app/work/patch_01.json --note "Initial structured draft"

# 4. 运行 6 维审计、多格式汇编与视觉预览渲染
python3 -B scripts/intro_rw_cli.py finish --work-dir /app/work --output-dir /app/output
```

### 5.2 最小示意输入与输出（Illustrative Example）

以下为结构化示意（非正式评测案例）：
- **示意输入**：`draft/method.md`（含 `Table 1` 提升 `+4.3%`）+ `refs/paper_a.pdf` + `refs.bib`（含 `@li2026qdp`、`@farokhi2026`）。
- **示意输出清单（`/app/output`）**：
  - `intro_related_work_clean.docx`（干净可投版，含原生路线对比真表与同步参考文献）
  - `intro_related_work_annotated.docx`（含 `word/footnotes.xml` 来源脚注与边界标注）
  - `intro_related_work.md`、`intro_related_work.tex`、`references_synced.bib`
  - `evidence_trace_map.md` / `evidence_trace_map.json`（5 模块溯源映射）
  - `review_boundaries_and_diff.md`（人工确认项与 `revision_log` 差异）
  - `audit_report.json`、`result.json` 与 `preview/*.png` 视觉预览图

## 6. 已知边界与异常处理

- 本工具链完全离线运行，不通过外部网络抓取未提供全文的文献，对仅提供 `.bib`/`.ris` 题录的条目自动标记 `[UNVERIFIED_REF]`（`bib_only_no_fulltext`）。
- 对作者底稿中存在的 `XX%`、`[TBD]` 等占位符，严禁在贡献段编造性能数值，审计器会自动拦截 `suspected_fabricated_metric`。
- 当材料本身存在结构性缺口（空文献库、无参考 PDF、纯扫描件、作者材料不足等），`finish` 正常以 `completed_with_advisories` 完成并完整保留人工确认清单。

## 7. Local Benchmark & Validation (Non-Official)

> 说明：以下全部数据均为离线本地验证（Non-Official Local Validation），不构成官方榜单或线上评测分数。

### 7.1 分阶段自动化回归测试（Local Regression Suites）

| 测试套件 | 覆盖范围 | 通过情况 |
|---|---|---|
| Stage 1 底座与证据图谱 | 底座移植、PDF 诊断/版面解析、去重与引用格式、EvidenceMatrix 状态机、OOXML 渲染 | **28 / 28 PASS** |
| Stage 2 审计、汇编与 CLI | 6 维 `prose_auditor`、多体裁 `manuscript_assembler`、4 命令 CLI E2E 热修、AST 零漂移 | **33 / 33 PASS** |
| Stage 3 跨学科高压压测 | 4 篇长双栏真实 PDF（量子隐私/IEEE）、电化学（GB/T 7714）、缺陷拦截与热修（APA7）、损坏 PDF 与材料匮乏优雅降级 | **22 / 22 PASS** |
| Stage 4B v2 定向加固与重放 | P0–P2 六项修复单元测试 + 3 案例无损 v2 重放 + 盲评打分器 + Word COM 实机核验 | **14 / 14 PASS** |
| **合计** | **全链路确定性验证** | **97 / 97 PASS** |

- **真实 Microsoft Word COM 只读核验（`ReadOnly=True, OpenAndRepair=False`）**：
  - Stage 3 高压用例 S1–S4：**8 / 8 DOCXs** 零报错正常打开（均含正文段落、对比真表及 `word/footnotes.xml` 脚注）。
  - 外部双盲 A/B 测试 v1 产物（Baseline A 6 份 + Treatment B 6 份）：**12 / 12 DOCXs** 零报错正常打开。
  - v2 无损重放产物（Case 01–03 Clean + Annotated）：**6 / 6 DOCXs** 零报错正常打开。

### 7.2 外部冷启动双盲对照与 v2 无损重放（WorkBuddy Blind A/B, Non-Official）

使用不依赖文件名约定的客观 100 分制盲评脚本对 3 个独立跨学科盲测案例进行评估：

| 盲测案例 | Baseline A（无 Skill） | Treatment B v1（加载 Skill） | Treatment B v2 无损重放 | v2 净增益（vs A） |
|---|---:|---:|---:|---:|
| `case_01_en_quantum_ieee`（IEEE 英文量子隐私） | 92.00 | 100.00 | **100.00** | **+8.00** |
| `case_02_zh_battery_gbt`（GB/T 7714 中文固态电池） | 92.00 | 100.00 | **100.00** | **+8.00** |
| `case_03_en_bio_apa_conflict`（APA 冲突消解与材料缺口） | 90.00 | 100.00 | **100.00** | **+10.00** |
| **3 案均值（Mean）** | **91.33** | **100.00** | **100.00** | **+8.67** |

### 7.3 v2 定向补强摘要（针对 v1 冷启动产物深检发现的 6 类细节缺陷）

1. **`[P0-1]` 对比表引文统一编译与防断词截断**：`Key Works` 列统一包裹 `[@cite_key]` 并同步编译为对应体裁格式，同时以句/词边界智能截断替代硬切片，消除英文单词截断。
2. **`[P0-2]` 指标提取防误判与 `IC50`/`F1` 数值解析修正**：为短单位添加 `(?![A-Za-z])` 后缀边界并屏蔽 `Fig. 2`、`Table 1` 等结构编号，消除 `2 shows -> 2 s` 与 `6 multi-center -> 6 m` 误报，并正确解析 `IC50 = 12.4 nM` 比较符右侧数值。
3. **`[P1-1]` Trace 预览 HTML 脚注上标渲染**：将 `[fn:fnN]` / `[^N]` 转为 `<sup class="fn-ref">[N]</sup>` 并在 Trace 视图底部渲染独立 `Source Footnotes` 列表。
4. **`[P1-2]` LaTeX 章节防双重编号与片段化兼容**：自动剥离 `\section{}` / `\subsection{}` 前导手工编号，并将顶部裸 `\usepackage{booktabs}` 改为宿主导言区注释说明。
5. **`[P1-3]` DOCX 行内 LaTeX 数学清洗**：在 `docx_renderer.py` 中将配对 `$...$` 数学表达式（如 `$\mathcal{P}_{\mathrm{dyn}} \le 0.08$`）转换为可读 Unicode（`P_dyn ≤ 0.08`），同时完整保留 `$100` 等货币符号与 `.tex` 原始公式。
6. **`[P2-1]` `SKILL.md` 冷启动防呆增强**：补充 `inspect` 前置强制要求、`pdf_missing_in_bib` 处置规范、`--replaces-id` 缺省局部合并语义及 DOCX/LaTeX 排版提示（严格控制在 12 KB 上限内）。
