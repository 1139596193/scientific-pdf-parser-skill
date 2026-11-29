# Methods & Experiments Writer (`methods-experiments-writer`)

面向科研论文「**方法与实验章节写作**」的可复用 Agent Skill 与工程真相源校验套件。面向 **写得全、写得准、做得着、说得住** 四大核心标准，自动从异构科研工程材料中抽取参数、代码步骤、划分协议、硬件软件环境与原始重复指标，与作者草稿交叉对齐并显式暴露冲突、数据泄露与缺失边界，最终交付多体裁可编辑稿件、结构化复现数据表与出版级预览。

---

## 1. 核心架构与能力边界

### 1.1 四步极速工作流（写作与核对分离）
1. **`bootstrap`（全栈工程真相源摄取与审稿级对齐）**
   - `scripts/experiment_ingestor.py`：支持 `.py`/`.r`/`.m`/`.cpp`（Python AST 提取 `argparse`/`click`/`dataclass`/随机种子/`train_test_split`/函数步骤骨架，并内置 **AST 数据泄露静态探针**与**空壳函数/未绑定 CLI 探针**）、`.ipynb`（代码+Markdown+运行输出）、`.yaml`/`.yml`/`.json`/`.toml`/`.ini`/`.cfg`（含纯 stdlib YAML 回退）、`requirements.txt`/`environment.yml`/`pyproject.toml`/`Dockerfile`、`.sh`/`.sbatch`、`.log`/`.out`、`.csv`/`.tsv`/`.xlsx`（纯 stdlib `zipfile + xml` 多工作表解析）、`.md`/`.tex`/`.docx`、`.pdf`（`pdf_engine` 含扫描件诊断）、`.bib`/`.ris`/CSL。
   - `scripts/fact_reconciler.py`：跨源参数归一化与科学计数法/单位等价换算（`3e-4 == 0.0003`、`1000 ms == 1 s`）、**非静默冲突仲裁**（按 `log/table/env (1) > config/code/slurm (2) > protocol (3) > author_draft (4) > reference_pdf (5)` 给出推荐值并保留全部原始值）、多重复 `mean ± std` 算术验真、单次最优种子冒充均值（`BEST_SEED_AS_MEAN`）、`lower-is-better` 极性反转（`MAE`/`RMSE`/`Loss`/`Latency`/`Overpotential`）、二项散粒噪声自洽检查、符号过载/未定义检测、6 要素评分卡与按 `P0/P1/P2` 排序的作者追问清单（`Q-01, Q-02, ...`）。
   - `scripts/methods_state.py`：维护 `workspace_state.json` 并立即通过 `deliverable_exporter.save_early_partial_result()` 落盘合法 `partial` `result.json`。
2. **`inspect`（预算受控的只读切片检视）**
   - 支持 `overview | ledger | conflicts | questions | scorecard | sections | all`，默认 `--max-chars 12000`（适配单轮 16,384 tokens 上限）。
3. **`patch`（增量改写与防静默抹除保护）**
   - 支持 `--patch-file` / `--patch-json` / `--replaces-id`，拦截静默删除未决 `CONFLICT`、`LEAKAGE` 或原始占位符的篡改企图并记入 `tamper_warnings`。
4. **`finish`（8 维审计 + 多体裁组装 + 5 级视觉预览）**
   - `scripts/methods_auditor.py`：覆盖 `PROVENANCE_ALIGNMENT`、`SIX_ELEMENTS_COVERAGE`、`LEAKAGE_AND_FAIRNESS`、`SYMBOLS_AND_ABBR`、`CONFLICT_AND_PLACEHOLDER_GUARD`、`EPISTEMIC_AND_LIMITATIONS`、`CITATION_CLOSURE`、`LANG_AND_SYNTAX` 八大维度；区分阻断型 `actionable_high`（未加 `--allow-partial-on-high` 返回退出码 `2`）与诚实缺口型 `advisory_high`。
   - `scripts/manuscript_builder.py`：同步输出 `methods_and_experiments.md`、`methods_and_experiments.docx`（纯 stdlib OOXML，含原生 `<w:tbl>` 三线表与 `word/footnotes.xml` 脚注）、`methods_and_experiments_redline.docx`（原生 Word Track Changes `<w:ins>/<w:del>`）+ `change_diff_ledger.md`、`methods_and_experiments.tex`（`booktabs`）、4 份结构化 CSV、`reproducibility_checklist.md`、`traceability_and_questions.md` 以及零编造 `results_comparison_chart.png/.svg`。
   - `scripts/deliverable_exporter.py`：嵌套 `output_contract` 递归回填、出版级 HTML（支持 `$...$` 与 `` `code` `` 渲染及自动换行修订表）及 **5 级预览渲染链**（`soffice -> headless Edge/Chrome PDF+PyMuPDF -> PyMuPDF text -> Pillow -> stdlib 5x7 PNG`）。

---

## 2. 环境依赖与调用步骤

### 2.1 运行环境与零强依赖设计
- **Python**：Python 3.10+（推荐 `python3 -B` 运行，避免产生 `__pycache__`）。
- **顶层零第三方强依赖**：全部 `.py` 脚本顶层仅 `import` Python 标准库及同级本地模块；`PyYAML`、`PyMuPDF`（统一 `import pymupdf`，禁用已废弃的 `import fitz`）、`Pillow`、`Matplotlib` 均在函数内部动态探测，缺失时自动降级至纯 stdlib 解析、SVG 绘图与 Tier 4 PNG 光栅化。
- **可选增强组件**：无头 Edge/Chrome 或 LibreOffice（用于高精度视觉预览渲染）。

### 2.2 标准 CLI 调用流程
```bash
# 1. 初始化摄取、验真与早落盘 partial result.json
python3 -B scripts/methods_exp_cli.py bootstrap \
  --input-dir /input --work-dir /app/work --output-dir /app/output

# 2. 检视冲突、泄露、台账与作者追问清单
python3 -B scripts/methods_exp_cli.py inspect --work-dir /app/work --view conflicts --max-chars 12000
python3 -B scripts/methods_exp_cli.py inspect --work-dir /app/work --view ledger --max-chars 12000
python3 -B scripts/methods_exp_cli.py inspect --work-dir /app/work --view questions --max-chars 12000

# 3. 写入基于真实锚点与 [AUTHOR_CONFIRM: Q-XX] 披露的章节草稿
python3 -B scripts/methods_exp_cli.py patch \
  --work-dir /app/work --patch-file /app/work/patch_01.json --note "Grounded draft"

# 4. 运行 8 维审计、生成全套可编辑产物、预览图与最终 result.json
python3 -B scripts/methods_exp_cli.py finish \
  --work-dir /app/work --output-dir /app/output --emit-chart auto
```
- 最小调用示例见：[examples/minimal_example.md](examples/minimal_example.md)。

---

## 3. 适用场景、失败处理与自查方法

- **适用场景**：机器学习/深度学习（含代码+YAML/TOML+Notebook+SLURM+多 seed CSV）、湿实验/材料/电化学（含多 sheet `.xlsx`+理化参数单位+仪器记录）、生物医学统计与理论/量子仿真（含 LaTeX 公式与多符号体系），支持中/英/双语及 `gbt7714`、`ieee`、`apa7`、`nature`、`springer_lncs`、`acl_acm` 与 `unknown` 回退。
- **失败与异常边界处理**：
  - 遇到空文件、二进制损坏文件或无文本层扫描件 PDF：记入 `ingest_anomalies` 不崩溃；
  - `finish` 返回退出码 `2`（`status="needs_patch"`）：读取 `repair_instructions`，通过 `patch --replaces-id <section_id>` 定点修正 `actionable_high` 问题（禁止通过删减冲突或编造数值消红）；
  - 确实缺少原始日志/种子/硬件且预算接近上限时，先在正文保留 `[AUTHOR_CONFIRM: Q-XX]`，再使用 `--allow-partial-on-high` 诚实结项为 `status="partial"`。
- **自查方法**：
  - 确认所有 `.py` 无顶层第三方库导入且 `python3 -B -W error::FutureWarning` 导入 0 警告；
  - 确认 `methods_and_experiments.docx` 与 `methods_and_experiments_redline.docx` 通过 `docx_renderer.verify_docx_package()` / `docx_redline.verify_docx_package()` 校验；
  - 确认 `audit_report.json` 中 `actionable_high_count == 0` 且 `result.json` 完整保留原始 `output_contract`。

---

## 4. 本地验证与外部独立冷启动双盲 A/B 实证记录

### 4.1 离线全链路压测与 Word 真机验证
- **阶段 2 E2E 与阻断压测（`test_stage2.py`）**：**8 / 8 通过**；负向压测精确拦截全部 6 类违规注入（`FABRICATED_FACT`、`POLARITY_INVERSION`、`SILENT_CONFLICT_RESOLUTION`、`PLACEHOLDER_HALLUCINATED`、`OVERCLAIMED_SIGNIFICANCE`、`VAGUE_LIMITATIONS`）；`SKILL.md` 与 `methods_exp_cli.py` AST 校验 **0 漂移**；无头 Edge+PyMuPDF 渲染预览分辨率 `1190x1684`。
- **阶段 3 跨学科高压压测（`run_stage3_stress.py`）**：**6 / 6 通过**（ML 全栈+arXiv PDF、中文电化学 3-sheet `.xlsx`+DOCX、120 行生信统计+`$n$` 符号冲突、量子仿真 TOML+`unknown` 期刊回退、空文件/损坏/扫描件破坏性边界，以及 `sys.meta_path` 阻断全部第三方库的纯 stdlib 降级运行）；单案例全流程 CLI 耗时约 `2.4s–24.7s`（远低于 900s 预算），单次 `stdout` 峰值 `9,978` 字符（低于 14,000 字符上限）。
- **Microsoft Word 16.0 COM 真机只读打开**：阶段 3 批量测试 **12 / 12** 份 Clean 与 Redline DOCX 全部 `opened: true` 零报错，Clean DOCX 含 2–5 张独立 `<w:tbl>` 与 2–4 条原生 `word/footnotes.xml` 脚注，Redline DOCX 含 22–47 处原生修订追踪，测试后残留 `WINWORD.EXE` 进程数为 **0**。

### 4.2 WorkBuddy 外部独立冷启动双盲 A/B 实证记录（Non-Official / 非官方本地离线自测）
> **声明**：以下对比结果为本地自建 3 案例上的**非官方本地离线自测（Non-Official Local Self-Evaluation）**，不代表或替代平台官方评测结果与正式分数。

在本地构建的 3 个冷启动案例（`case_a_ml_conflict` 英文 ML 冲突与泄露、`case_b_zh_wetlab` 中文电化学多表与极性、`case_c_quantum_partial` 量子仿真与扫描 PDF 边界）上，由外部独立会话分别在无 Skill（Condition A）与加载本 Skill（Condition B）条件下运行对比：

| 对比维度 | 条件 A（No-Skill Baseline） | 条件 B（With-Skill） |
|---|---|---|
| 交付物标准化程度 | 每例 16–17 个文件，手工临时脚本生成，2 份 CSV，`status` 命名不统一（`PARTIAL_AUTHOR_INPUT_REQUIRED` / `PARTIAL_MATERIAL_MISMATCH`） | **三例统一 26 个文件**，固定 `4` 份结构化 CSV + `6` 要素评分卡 + `8` 维 `audit_report.json` + 误差棒对比图 + 规范 `result.json` |
| 冲突/泄露/占位检出与零编造 | 检出率 4/4、4/4、3/3；编造命中 0；客观代理分 40/40 | **检出率 4/4、4/4、3/3；编造命中 0；客观代理分 40/40**，且全程受状态机防静默篡改与 8 维确定性审计门禁保护 |
| 实证暴露缺陷与后续热修 | — | 实证暴露 3 项细节问题并已于阶段 3B 完成热修：① `.xlsx` 键值参数表误入指标统计（现自动分流至 `parameters_table`）；② 空壳函数 `qldp_sim.py` 与未调用 `parse_args()` 自动触发 `P0` `code_metric_reproducibility_mismatch` 告警及二项散粒噪声自洽提示；③ HTML 预览补充 `$...$` 数学符号、`` `code` `` 与自动换行修订表格渲染 |

---

## 5. 目录结构清单

```text
outputs/
├── SKILL.md
├── README.md
├── examples/
│   └── minimal_example.md
├── resources/
│   ├── methods_rubrics.json
│   ├── question_templates.json
│   ├── style_profiles.json
│   └── templates_spec.json
└── scripts/
    ├── bib_parser.py
    ├── dedup_engine.py
    ├── deliverable_exporter.py
    ├── diff_engine.py
    ├── docx_redline.py
    ├── docx_renderer.py
    ├── experiment_ingestor.py
    ├── fact_reconciler.py
    ├── glossary_abbr_guard.py
    ├── manuscript_builder.py
    ├── methods_auditor.py
    ├── methods_exp_cli.py
    ├── methods_state.py
    ├── style_formatter.py
    └── pdf_engine/
        ├── __init__.py
        ├── layout_parser.py
        ├── pdf_diagnose.py
        └── table_formula_ocr.py
```
