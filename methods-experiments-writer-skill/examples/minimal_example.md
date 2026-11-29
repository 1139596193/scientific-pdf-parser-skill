# 最小调用示例（Minimal Illustrative Example）

> **声明**：本文件为说明接口与完整使用流程的**最小示意示例（Illustrative Example）**，其中的输入与输出均为示意样例，不冒充官方正式评测案例或基准成绩。

---

## 1. 示意输入目录（`/tmp/demo_input`）

1. `case.json`
```json
{
  "case_id": "DEMO-METHODS-001",
  "target_venue": "ieee",
  "output_contract": {
    "deliverable": {
      "manuscript_md": "",
      "clean_docx": "",
      "redline_docx": "",
      "latex_tex": ""
    },
    "status": ""
  }
}
```

2. `config.yaml`
```yaml
optimizer:
  lr: 3e-4
  batch_size: 64
seeds: [42, 123, 2024]
```

3. `metrics.csv`
```csv
method,seed,accuracy
OurModel,42,83.5
OurModel,123,84.0
OurModel,2024,85.1
Baseline,42,80.0
Baseline,123,80.2
Baseline,2024,79.8
```

4. `draft.md`
```markdown
We train OurModel with lr = 1e-3 and batch_size = 64.
OurModel achieves accuracy = 85.1% across runs, and ablation improves F1 by XX%.
```

---

## 2. 完整 4 步调用命令

```bash
# Step 1: 摄取、交叉验真并早落盘 partial result.json
python3 -B scripts/methods_exp_cli.py bootstrap \
  --input-dir /tmp/demo_input \
  --work-dir /tmp/demo_work \
  --output-dir /tmp/demo_output

# Step 2: 检视冲突与追问清单
python3 -B scripts/methods_exp_cli.py inspect --work-dir /tmp/demo_work --view conflicts
python3 -B scripts/methods_exp_cli.py inspect --work-dir /tmp/demo_work --view questions

# Step 3: 提交诚实保留冲突与占位标记的草稿 patch
python3 -B scripts/methods_exp_cli.py patch \
  --work-dir /tmp/demo_work \
  --patch-file /tmp/demo_work/patch_01.json \
  --note "Grounded draft preserving conflicts and placeholders"

# Step 4: 执行 8 维审计并导出 DOCX/LaTeX/CSV/预览图与 result.json
python3 -B scripts/methods_exp_cli.py finish \
  --work-dir /tmp/demo_work \
  --output-dir /tmp/demo_output \
  --emit-chart auto
```

---

## 3. 示意输出（Illustrative Output）

1. `bootstrap` 标准输出示例：
```json
{
  "status": "bootstrapped_partial",
  "case_id": "DEMO-METHODS-001",
  "language": "en",
  "discipline": "ml_ai_computational",
  "target_venue": "ieee",
  "counts": {
    "conflicts": 2,
    "leakage_risks": 0,
    "gaps": 4,
    "p0_questions": 3
  },
  "early_result_json": "/tmp/demo_output/result.json"
}
```

2. `patch_01.json` 示意载荷：
```json
{
  "sections": [
    {
      "section_id": "sec_exp_setup",
      "content_md": "Training uses batch_size = 64. Configuration specifies lr = 0.0003 (3e-4) and seeds [42, 123, 2024], whereas the author draft states lr = 1e-3 [AUTHOR_CONFIRM: Q-01]."
    },
    {
      "section_id": "sec_baselines_results",
      "content_md": "Across 3 seeds in metrics.csv, OurModel obtains mean accuracy = 84.2% (84.2 ± 0.82), while the draft value 85.1% reflects the single best seed [AUTHOR_CONFIRM: Q-02]; Baseline obtains 80.0%. Ablation gain remains XX% [AUTHOR_CONFIRM: Q-03]."
    }
  ]
}
```

3. `finish` 最终落盘产物示例（`/tmp/demo_output/`）：
- `methods_and_experiments.md` / `methods_and_experiments.docx` / `methods_and_experiments_redline.docx` / `methods_and_experiments.tex`
- `parameters_table.csv`、`datasets_splits_table.csv`、`baselines_results_table.csv`、`symbols_notation_table.csv`
- `reproducibility_checklist.md`、`traceability_and_questions.md`、`change_diff_ledger.md`
- `results_comparison_chart.png`、`methods_and_experiments_preview.pdf`、`preview_clean_p1.png`、`result.json`
