#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
experiment_ingestor.py - Full-Stack Scientific Engineering Truth-Source Ingestor.

Top-level imports are strictly restricted to Python standard library and local stdlib modules.
Supports code (.py/.r/.m/.cpp), Jupyter notebooks (.ipynb), configs (.yaml/.yml/.json/.toml/.ini/.cfg),
environment specs (requirements.txt/environment.yml/pyproject.toml/Dockerfile), SLURM/shell scripts,
logs (.log/.out/.err), tables (.csv/.tsv/.xlsx via pure stdlib zip+xml), drafts (.md/.tex/.docx/.txt),
PDFs (via pdf_engine), and bibliographies (via bib_parser + dedup_engine).
"""

import argparse
import ast
import configparser
import csv
import hashlib
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

try:
    import tomllib
except ImportError:  # pragma: no cover
    tomllib = None

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import bib_parser
import dedup_engine
import docx_renderer
import pdf_engine

CJK_RE = re.compile(r"[\u4e00-\u9fff]")

_PLACEHOLDER_RE = re.compile(
    r"(?:\bXX\s*%|\bXX\b|\[TBD\]|\[TODO\]|\[PLACEHOLDER\]|\[待补充\]|\[待定\]|待补充|待完善|待填|\?\?\?)",
    re.I,
)

_SCALER_CLASSES = {
    "StandardScaler", "MinMaxScaler", "RobustScaler", "MaxAbsScaler",
    "Normalizer", "TfidfVectorizer", "CountVectorizer", "PCA",
    "SelectKBest", "SMOTE", "SimpleImputer", "OrdinalEncoder", "OneHotEncoder",
}

_SPLIT_CALL_NAMES = {
    "train_test_split", "KFold", "StratifiedKFold", "GroupKFold",
    "TimeSeriesSplit", "RepeatedStratifiedKFold", "random_split",
}

_SEED_CALL_PATTERNS = {
    "random.seed", "np.random.seed", "numpy.random.seed",
    "torch.manual_seed", "torch.cuda.manual_seed", "torch.cuda.manual_seed_all",
    "tf.random.set_seed", "seed_everything", "pl.seed_everything",
}

_TEST_VAR_TOKENS = ("test_loader", "x_test", "y_test", "test_ds", "test_set", "test_data")
_TUNING_CONTEXT_TOKENS = ("early_stop", "earlystop", "patience", "best_val", "best_loss", "best_acc", "scheduler", "gridsearch", "optuna")

_ENV_FILENAMES = {
    "requirements.txt", "environment.yml", "environment.yaml",
    "pyproject.toml", "dockerfile", "pip_freeze.txt", "conda.yml",
}

_PROTOCOL_KEYWORDS = ("protocol", "lab_notes", "procedure", "sop", "experimental_notes", "实验记录", "操作规程")

_SYMBOL_MATH_RE = re.compile(r"\$\$([^$]+?)\$\$|\$([^$\n]+?)\$|\\begin\{equation\*?\}(.*?)\\end\{equation\*?\}", re.S)
_SYMBOL_TOKEN_RE = re.compile(r"(\\[A-Za-z]+(?:_\{?[A-Za-z0-9]+\}?)?|[A-Za-z](?:_\{?[A-Za-z0-9,]+\}?)?)")
_SYMBOL_IGNORE = {
    "sin", "cos", "tan", "exp", "log", "ln", "max", "min", "arg", "sup", "inf",
    "sum", "prod", "frac", "sqrt", "text", "mathrm", "mathcal", "mathbf", "left",
    "right", "leq", "geq", "neq", "approx", "times", "cdot", "pm", "in", "for", "if",
}

_PARAM_PROSE_PATTERNS = [
    re.compile(
        r"\b(learning[_\s-]*rate|lr|batch[_\s-]*size|epochs?|num_epochs|weight[_\s-]*decay|dropout|"
        r"warmup(?:_steps)?|hidden[_\s-]*dim|d_model|num_layers|heads|num_heads|k_fold|"
        r"random[_\s-]*(?:seed|state)|seeds?|temperature|temp|concentration|ph|pressure|"
        r"voltage|current[_\s-]*density|scan[_\s-]*rate|mass[_\s-]*loading|replicates|qubits|shots|"
        r"epsilon|delta|tolerance|grid_size)\b"
        r"\s*(?:=|of|is|was|set\s+to|:|：|为)?\s*`?"
        r"(\[[^\]]+\]|[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?:\s*,\s*[-+]?\d+(?:\.\d+)?)*)`?"
        r"(?:\s*(°C|mAh\s*g\^-?1|mAh/g|mV\s*s\^-?1|mV/s|mg\s*cm\^-?2|mA\s*cm\^-?2|mol/L|M|mM|μM|nM|V|mV|kPa|MPa|h|min|ms|s|GB|MB|epochs?|layers?|qubits?|shots?))?",
        re.I,
    ),
    re.compile(
        r"(学习率|批大小|批次大小|训练轮次|轮数|随机种子|重复次数|温度|浓度|电压|电流密度|扫描速率|负载量|样本量)"
        r"\s*(?:为|设为|设置为|取|约|=|:|：)?\s*"
        r"(\[[^\]]+\]|[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?:\s*[,，]\s*[-+]?\d+(?:\.\d+)?)*)"
        r"(?:\s*(°C|℃|mAh\s*g\^-?1|mAh/g|mV/s|mg/cm²|mA/cm²|mol/L|M|mM|V|mV|kPa|MPa|h|min|ms|s|次|轮|折))?",
    ),
]

_ZH_PARAM_ALIASES = {
    "学习率": "lr",
    "批大小": "batch_size",
    "批次大小": "batch_size",
    "训练轮次": "epochs",
    "轮数": "epochs",
    "随机种子": "seed",
    "重复次数": "num_repeats",
    "温度": "temperature",
    "浓度": "concentration",
    "电压": "voltage",
    "电流密度": "current_density",
    "扫描速率": "scan_rate",
    "负载量": "mass_loading",
    "样本量": "sample_size",
}

_METRIC_PROSE_RE = re.compile(
    r"\b(accuracy|acc|f1(?:-score)?|auroc|auc|precision|recall|mae|rmse|mse|loss|perplexity|ppl|"
    r"latency|throughput|ic50|fidelity|retention|capacity|overpotential)\b"
    r"\s*(?:=|of|is|was|reaches?|reached|achieved?|at|:|：|为|达到)?\s*"
    r"([-+]?\d+(?:\.\d+)?)\s*(%|ms|s|mV|V|mAh\s*g\^-?1|mAh/g|nM|μM)?",
    re.I,
)


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _detect_language_text(text: str) -> str:
    if not text:
        return "en"
    cjk_count = len(CJK_RE.findall(text))
    latin_words = len(re.findall(r"\b[A-Za-z]{2,}\b", text))
    if cjk_count >= 15 and latin_words >= 30:
        return "bilingual" if cjk_count / max(1, cjk_count + latin_words) < 0.75 else "zh"
    if cjk_count >= 10:
        return "zh"
    return "en"


def _is_mostly_binary(raw: bytes) -> bool:
    if not raw:
        return False
    sample = raw[:4096]
    if b"\x00" in sample:
        return True
    non_print = sum(1 for b in sample if b < 9 or (13 < b < 32))
    return (non_print / len(sample)) > 0.15


def _safe_read_text(path: str) -> tuple[str | None, str | None]:
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as exc:
        return None, f"unreadable_file: {exc}"
    if len(raw) == 0:
        return "", "empty_file"
    if _is_mostly_binary(raw):
        return None, "binary_or_garbled_file"
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            return text.replace("\r\n", "\n").replace("\r", "\n"), None
        except UnicodeDecodeError:
            continue
    return None, "encoding_decode_failed"


def _parse_scalar(val: str):
    s = val.strip()
    if not s:
        return ""
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "none", "~"):
        return None
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(p) for p in inner.split(",")]
    try:
        if re.fullmatch(r"[-+]?\d+", s):
            return int(s)
        if re.fullmatch(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?", s):
            return float(s)
    except ValueError:
        pass
    return s


def _strip_yaml_comment(line: str) -> str:
    in_sq = False
    in_dq = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif ch == "#" and not in_sq and not in_dq:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx]
    return line


def _parse_yaml_stdlib(text: str) -> dict:
    """Pure-stdlib indentation-aware YAML subset parser supporting nested dicts, lists, and scalars."""
    root: dict = {}
    stack: list[tuple[int, object]] = [(-1, root)]
    lines = text.splitlines()
    idx = 0
    while idx < len(lines):
        raw = _strip_yaml_comment(lines[idx]).rstrip()
        idx += 1
        if not raw.strip() or raw.strip() in ("---", "..."):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        stripped = raw.strip()
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]

        if stripped.startswith("- "):
            item_str = stripped[2:].strip()
            if not isinstance(parent, list):
                continue
            if ":" in item_str and not item_str.startswith(("'", '"', "[")):
                k, _, v = item_str.partition(":")
                obj = {k.strip(): _parse_scalar(v) if v.strip() else {}}
                parent.append(obj)
                stack.append((indent + 1, obj))
            else:
                parent.append(_parse_scalar(item_str))
            continue

        if ":" not in stripped:
            continue
        key, _, val_part = stripped.partition(":")
        key = key.strip().strip('"').strip("'")
        val_part = val_part.strip()
        if not isinstance(parent, dict):
            continue
        if val_part:
            parent[key] = _parse_scalar(val_part)
        else:
            # Look ahead to determine whether nested container is list or dict
            next_is_list = False
            for j in range(idx, len(lines)):
                nxt = _strip_yaml_comment(lines[j]).rstrip()
                if not nxt.strip():
                    continue
                nxt_indent = len(nxt) - len(nxt.lstrip(" "))
                if nxt_indent > indent and nxt.strip().startswith("- "):
                    next_is_list = True
                break
            container: object = [] if next_is_list else {}
            parent[key] = container
            stack.append((indent, container))
    return root


def _parse_yaml_with_fallback(text: str) -> tuple[object, str]:
    try:
        import yaml  # dynamic import per zero-top-level-3p rule
        loaded = yaml.safe_load(text)
        return (loaded if loaded is not None else {}), "pyyaml"
    except Exception:
        return _parse_yaml_stdlib(text), "stdlib_yaml_fallback"


def _flatten_dict(obj, prefix: str = "") -> list[tuple[str, object]]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            kp = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, dict):
                out.extend(_flatten_dict(v, kp))
            else:
                coerced = _parse_scalar(v) if isinstance(v, str) else v
                out.append((kp, coerced))
    return out


def classify_file_role(rel_path: str, case_json: dict | None = None) -> str:
    rel_norm = rel_path.replace("\\", "/")
    base = os.path.basename(rel_norm)
    low = base.lower()
    low_path = rel_norm.lower()
    _, ext = os.path.splitext(low)

    if case_json:
        for role_hint_key in ("file_roles", "roles"):
            mapping = case_json.get(role_hint_key)
            if isinstance(mapping, dict) and rel_norm in mapping:
                return str(mapping[rel_norm])

    if low in ("case.json", "task.md"):
        return "task_spec"
    if low in _ENV_FILENAMES or low.startswith("requirements") and ext == ".txt":
        return "env_spec"
    if ext in (".sh", ".sbatch", ".pbs") or low == "makefile":
        return "slurm_script"
    if low.endswith(".csl.json") or ext in (".bib", ".ris", ".enw"):
        return "bibliography"
    if ext in (".yaml", ".yml", ".toml", ".ini", ".cfg", ".json"):
        return "config"
    if ext in (".py", ".r", ".m", ".cpp", ".cc", ".c", ".cu"):
        return "code"
    if ext == ".ipynb":
        return "notebook"
    if ext in (".log", ".out", ".err"):
        return "log_metrics"
    if ext in (".csv", ".tsv", ".xlsx"):
        return "table_data"
    if ext in (".png", ".jpg", ".jpeg", ".svg"):
        return "image_asset"
    if ext == ".pdf":
        if any(tok in low_path for tok in ("fig", "figures/", "chart", "plot")):
            return "image_asset"
        if any(tok in low_path for tok in ("draft", "manuscript", "methods", "paper_draft")):
            return "author_draft"
        return "reference_pdf"
    if ext in (".md", ".tex", ".docx", ".txt"):
        if any(tok in low_path for tok in ("ref", "bib", "cnki")):
            return "bibliography" if "cnki" in low_path or "ref" in low_path and ext == ".txt" else "author_draft"
        if any(tok in low_path for tok in ("log", "metric", "stdout", "eval_out")):
            return "log_metrics"
        if any(tok in low_path for tok in _PROTOCOL_KEYWORDS):
            return "protocol_notes"
        return "author_draft"
    return "other"


def _ast_name(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _ast_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    if isinstance(node, ast.Call):
        return _ast_name(node.func)
    return ""


def _ast_literal(node):
    if node is None:
        return None
    try:
        return ast.literal_eval(node)
    except Exception:
        try:
            return ast.unparse(node)
        except Exception:
            return None


def _collect_var_names(node) -> set[str]:
    names = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            names.add(sub.id)
    return names


def _analyze_scope_leakage(stmts: list, loc_prefix: str, lines: list[str], assigned_scalers: dict[str, str]) -> list[dict]:
    signals = []
    local_scalers = dict(assigned_scalers)
    first_split_line = None

    # Pass 1: record scaler instantiations and split calls
    events = []
    for stmt in stmts:
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Assign) and isinstance(sub.value, ast.Call):
                cname = _ast_name(sub.value.func).split(".")[-1]
                if cname in _SCALER_CLASSES:
                    for tgt in sub.targets:
                        if isinstance(tgt, ast.Name):
                            local_scalers[tgt.id] = cname
            if isinstance(sub, ast.Call):
                fn = _ast_name(sub.func)
                short_fn = fn.split(".")[-1]
                ln = getattr(sub, "lineno", getattr(stmt, "lineno", 1))
                if short_fn in _SPLIT_CALL_NAMES:
                    if first_split_line is None or ln < first_split_line:
                        first_split_line = ln
                    events.append(("split", ln, fn, sub))
                elif isinstance(sub.func, ast.Attribute) and sub.func.attr in ("fit_transform", "fit"):
                    recv = _ast_name(sub.func.value)
                    recv_base = recv.split(".")[-1]
                    is_scaler = (
                        recv_base in local_scalers
                        or recv_base in _SCALER_CLASSES
                        or any(k in recv_base.lower() for k in ("scaler", "vectorizer", "encoder", "pca", "imputer", "normalizer"))
                    )
                    if is_scaler:
                        arg_names = set()
                        for a in sub.args:
                            arg_names.update(_collect_var_names(a))
                        events.append(("fit", ln, f"{recv}.{sub.func.attr}", arg_names))

    # Detect pre-split fit_transform on full feature matrix
    for kind, ln, desc, arg_names in events:
        if kind != "fit":
            continue
        is_train_var = any("train" in v.lower() or v.lower().endswith("_tr") for v in arg_names)
        before_split = (first_split_line is not None and ln < first_split_line)
        if (before_split and not is_train_var) or (first_split_line is None and not is_train_var and any(v.lower() in ("x", "features", "data", "df", "x_all") for v in arg_names)):
            snippet = lines[ln - 1].strip() if 1 <= ln <= len(lines) else desc
            signals.append({
                "rule_id": "LEAK_PRE_SPLIT_FIT",
                "severity": "high",
                "source_ref": f"{loc_prefix}:L{ln}",
                "lineno": ln,
                "detail": f"{desc} called on unsplit features {sorted(arg_names)} before train/test split (split at L{first_split_line})" if first_split_line else f"{desc} called on full features {sorted(arg_names)} without train-only isolation",
                "code_snippet": snippet,
            })

    # Detect test set variable used inside tuning / early stopping
    for stmt in stmts:
        txt_block = ""
        try:
            txt_block = ast.unparse(stmt).lower()
        except Exception:
            continue
        if any(t in txt_block for t in _TEST_VAR_TOKENS) and any(c in txt_block for c in _TUNING_CONTEXT_TOKENS):
            ln = getattr(stmt, "lineno", 1)
            snippet = lines[ln - 1].strip() if 1 <= ln <= len(lines) else txt_block[:120]
            signals.append({
                "rule_id": "LEAK_TEST_IN_TUNING_OR_EARLYSTOP",
                "severity": "high",
                "source_ref": f"{loc_prefix}:L{ln}",
                "lineno": ln,
                "detail": "Test split variable appears inside early-stopping, scheduler, or hyperparameter tuning logic.",
                "code_snippet": snippet,
            })
    return signals


def extract_python_ast(code_text: str, loc_prefix: str) -> dict:
    """Deep AST extraction for parameters, seeds, splits, function steps, stub probes, and data leakage signals."""
    result = {
        "params": [],
        "seeds": [],
        "splits": [],
        "steps": [],
        "leakage_signals": [],
        "stub_signals": [],
        "parse_error": None,
    }
    try:
        tree = ast.parse(code_text)
    except SyntaxError as exc:
        result["parse_error"] = f"SyntaxError at line {exc.lineno}: {exc.msg}"
        return result

    lines = code_text.splitlines()
    assigned_scalers: dict[str, str] = {}

    # Top-level constants and dataclass defaults
    for node in tree.body:
        if isinstance(node, ast.Assign):
            val = _ast_literal(node.value)
            if isinstance(node.value, ast.Call):
                cname = _ast_name(node.value.func).split(".")[-1]
                if cname in _SCALER_CLASSES:
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Name):
                            assigned_scalers[tgt.id] = cname
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and (tgt.id.isupper() or tgt.id.lower() in ("lr", "seed", "epochs", "batch_size")):
                    if val is not None and not isinstance(val, (dict, set)) and len(str(val)) <= 120:
                        result["params"].append({
                            "name": tgt.id,
                            "value": val,
                            "type": type(val).__name__,
                            "source_ref": f"{loc_prefix}:L{node.lineno}",
                            "kind": "constant",
                        })
        elif isinstance(node, ast.ClassDef):
            is_dc = any("dataclass" in _ast_name(d).lower() for d in node.decorator_list)
            if is_dc:
                for item in node.body:
                    if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) and item.value is not None:
                        val = _ast_literal(item.value)
                        result["params"].append({
                            "name": item.target.id,
                            "value": val,
                            "type": _ast_name(item.annotation) or type(val).__name__,
                            "source_ref": f"{loc_prefix}:L{item.lineno}",
                            "kind": "dataclass_field",
                        })

    # Walk all calls for argparse/click/typer, seeds, and splits
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = _ast_name(node.func)
            short_fn = fn.split(".")[-1]
            ln = getattr(node, "lineno", 1)

            # argparse add_argument
            if short_fn == "add_argument":
                flags = [_ast_literal(a) for a in node.args if isinstance(_ast_literal(a), str)]
                kw = {k.arg: _ast_literal(k.value) for k in node.keywords if k.arg}
                if flags:
                    raw_name = max(flags, key=len).lstrip("-").replace("-", "_")
                    result["params"].append({
                        "name": raw_name,
                        "value": kw.get("default"),
                        "type": str(kw.get("type", "")) or (type(kw.get("default")).__name__ if kw.get("default") is not None else "str"),
                        "help": kw.get("help", ""),
                        "source_ref": f"{loc_prefix}:L{ln}",
                        "kind": "argparse",
                    })
            # click.option / typer
            elif fn.endswith(".option") or short_fn == "option":
                flags = [_ast_literal(a) for a in node.args if isinstance(_ast_literal(a), str)]
                kw = {k.arg: _ast_literal(k.value) for k in node.keywords if k.arg}
                if flags:
                    raw_name = max(flags, key=len).lstrip("-").replace("-", "_")
                    result["params"].append({
                        "name": raw_name,
                        "value": kw.get("default"),
                        "type": str(kw.get("type", "")),
                        "help": kw.get("help", ""),
                        "source_ref": f"{loc_prefix}:L{ln}",
                        "kind": "click_option",
                    })

            # Seed calls (only record concrete literal seeds, not runtime loop/arg variable names)
            if fn in _SEED_CALL_PATTERNS or short_fn in ("manual_seed", "manual_seed_all", "seed_everything", "set_seed"):
                seed_val = None
                if node.args:
                    try:
                        seed_val = ast.literal_eval(node.args[0])
                    except Exception:
                        seed_val = None
                result["seeds"].append({
                    "call": fn,
                    "value": seed_val,
                    "source_ref": f"{loc_prefix}:L{ln}",
                })

            # Data split calls
            if short_fn in _SPLIT_CALL_NAMES:
                kw = {k.arg: _ast_literal(k.value) for k in node.keywords if k.arg}
                args_repr = [_ast_name(a) or str(_ast_literal(a)) for a in node.args[:3]]
                result["splits"].append({
                    "call": short_fn,
                    "args": args_repr,
                    "kwargs": kw,
                    "source_ref": f"{loc_prefix}:L{ln}",
                })

    # Function skeletons for Method Steps
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = (ast.get_docstring(node) or "").strip().splitlines()[0] if ast.get_docstring(node) else ""
            args = [a.arg for a in node.args.args]
            calls = []
            returns = []
            conditions = []
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    cn = _ast_name(sub.func)
                    if cn and cn not in calls and len(calls) < 10:
                        calls.append(cn)
                elif isinstance(sub, ast.Return) and sub.value is not None:
                    try:
                        returns.append(ast.unparse(sub.value)[:60])
                    except Exception:
                        pass
                elif isinstance(sub, ast.If):
                    try:
                        conditions.append(ast.unparse(sub.test)[:60])
                    except Exception:
                        pass
            result["steps"].append({
                "name": node.name,
                "inputs": args,
                "operation": doc or ", ".join(calls[:5]) or node.name,
                "outputs": returns[:3],
                "conditions": conditions[:3],
                "source_ref": f"{loc_prefix}:L{node.lineno}",
            })
            # Hollow stub probe: body (excluding docstring) is trivial pass/.../return without using args
            body_no_doc = list(node.body)
            if body_no_doc and isinstance(body_no_doc[0], ast.Expr) and isinstance(getattr(body_no_doc[0], "value", None), ast.Constant) and isinstance(body_no_doc[0].value.value, str):
                body_no_doc = body_no_doc[1:]
            if len(body_no_doc) <= 1:
                is_trivial = (not body_no_doc) or isinstance(body_no_doc[0], ast.Pass) or (
                    isinstance(body_no_doc[0], ast.Expr) and isinstance(getattr(body_no_doc[0], "value", None), ast.Constant) and body_no_doc[0].value.value is Ellipsis
                ) or (
                    isinstance(body_no_doc[0], ast.Return) and (body_no_doc[0].value is None or isinstance(body_no_doc[0].value, (ast.Name, ast.Constant)))
                )
                if is_trivial:
                    used_names = set()
                    for st in body_no_doc:
                        used_names.update(_collect_var_names(st))
                    unused_args = [a for a in args if a not in used_names and a != "self"]
                    if unused_args or not body_no_doc or isinstance(body_no_doc[0], ast.Pass):
                        result["stub_signals"].append({
                            "func_name": node.name,
                            "unused_args": unused_args,
                            "source_ref": f"{loc_prefix}:L{node.lineno}",
                            "detail": f"Function '{node.name}' has trivial stub body and unused parameter(s) {unused_args}; cannot execute real experiment.",
                        })
            result["leakage_signals"].extend(_analyze_scope_leakage(node.body, loc_prefix, lines, assigned_scalers))

    # Detect argparse defined without parse_args() call in standalone .py scripts
    if "#cell" not in loc_prefix and any(p.get("kind") == "argparse" for p in result["params"]):
        has_parse = any(
            isinstance(n, ast.Call) and _ast_name(n.func).split(".")[-1] in ("parse_args", "parse_known_args")
            for n in ast.walk(tree)
        )
        if not has_parse:
            result["stub_signals"].append({
                "func_name": "__module__",
                "unused_args": [],
                "source_ref": f"{loc_prefix}:L1",
                "detail": "Script defines argparse arguments without calling parse_args(); CLI entry/config binding may be incomplete.",
            })

    # Module-level leakage analysis
    result["leakage_signals"].extend(_analyze_scope_leakage(tree.body, loc_prefix, lines, assigned_scalers))
    return result


def parse_env_spec(text: str, rel_path: str) -> list[dict]:
    entries = []
    low = os.path.basename(rel_path).lower()
    if low == "pyproject.toml" and tomllib is not None:
        try:
            data = tomllib.loads(text)
            deps = data.get("project", {}).get("dependencies", [])
            for d in deps:
                m = re.match(r"^\s*([A-Za-z0-9_.-]+)\s*([=<>!~]+.+)?", str(d))
                if m:
                    entries.append({
                        "package": m.group(1).lower(),
                        "version": (m.group(2) or "unspecified").strip(),
                        "source_ref": f"{rel_path}::project.dependencies",
                    })
            req_py = data.get("project", {}).get("requires-python")
            if req_py:
                entries.append({"package": "python", "version": str(req_py), "source_ref": f"{rel_path}::requires-python"})
            return entries
        except Exception:
            pass

    for ln, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if low.endswith((".yml", ".yaml")):
            m = re.match(r"^-\s*([A-Za-z0-9_.-]+)\s*(?:==|=|>=|<=)\s*([^\s#]+)", s)
            if m:
                entries.append({"package": m.group(1).lower(), "version": m.group(2), "source_ref": f"{rel_path}:L{ln}"})
        elif low == "dockerfile":
            if s.upper().startswith("FROM "):
                entries.append({"package": "base_image", "version": s[5:].strip(), "source_ref": f"{rel_path}:L{ln}"})
            elif "pip install" in s:
                for m in re.finditer(r"([A-Za-z0-9_.-]+)==([^\s\\]+)", s):
                    entries.append({"package": m.group(1).lower(), "version": m.group(2), "source_ref": f"{rel_path}:L{ln}"})
        else:
            s_clean = s.split("#", 1)[0].strip()
            m = re.match(r"^([A-Za-z0-9_.-]+)\s*([=<>!~]{1,2})\s*([^\s;]+)", s_clean)
            if m:
                entries.append({"package": m.group(1).lower(), "version": f"{m.group(2)}{m.group(3)}".lstrip("="), "source_ref": f"{rel_path}:L{ln}"})
    return entries


def parse_slurm_script(text: str, rel_path: str) -> dict:
    resources = []
    commands = []
    cli_params = []
    for ln, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s:
            continue
        if s.upper().startswith("#SBATCH"):
            rest = s[7:].strip()
            resources.append({"directive": rest, "source_ref": f"{rel_path}:L{ln}"})
            for m in re.finditer(r"--([A-Za-z0-9_-]+)(?:=|\s+)([^\s]+)", rest):
                cli_params.append({
                    "name": m.group(1).replace("-", "_"),
                    "value": _parse_scalar(m.group(2)),
                    "source_ref": f"{rel_path}:L{ln}",
                })
        elif not s.startswith("#") and any(tok in s for tok in ("python", "torchrun", "accelerate", "srun", "mpirun", "bash ", "./")):
            commands.append({"command": s, "source_ref": f"{rel_path}:L{ln}"})
            for m in re.finditer(r"--([A-Za-z0-9_-]+)(?:=|\s+)([^\s\\]+)", s):
                cli_params.append({
                    "name": m.group(1).replace("-", "_"),
                    "value": _parse_scalar(m.group(2)),
                    "source_ref": f"{rel_path}:L{ln}",
                })
    return {"resources": resources, "commands": commands, "cli_params": cli_params}


def parse_csv_tsv_text(text: str, rel_path: str, delimiter: str = ",") -> dict:
    rows = []
    headers = []
    reader = csv.reader(text.splitlines(), delimiter=delimiter)
    all_rows = [r for r in reader if any(c.strip() for c in r)]
    if not all_rows:
        return {"headers": [], "rows": [], "source_ref": rel_path}
    headers = [h.strip() for h in all_rows[0]]
    for r_idx, row in enumerate(all_rows[1:], 2):
        rec = {}
        for c_idx, h in enumerate(headers):
            key = h or f"col_{c_idx + 1}"
            raw_val = row[c_idx].strip() if c_idx < len(row) else ""
            rec[key] = _parse_scalar(raw_val)
        rec["_source_ref"] = f"{rel_path}:R{r_idx}"
        rows.append(rec)
    return {"headers": headers, "rows": rows, "source_ref": rel_path}


def _col_letters_to_idx(ref: str) -> int:
    m = re.match(r"^([A-Za-z]+)", ref)
    if not m:
        return 0
    idx = 0
    for ch in m.group(1).upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def parse_xlsx_stdlib(path: str, rel_path: str) -> tuple[list[dict], list[dict]]:
    """Pure-stdlib XLSX parser using zipfile + xml.etree.ElementTree (zero openpyxl)."""
    sheets_out = []
    anomalies = []
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = set(zf.namelist())
            shared_strings: list[str] = []
            if "xl/sharedStrings.xml" in names:
                ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in ss_root.findall(".//{*}si"):
                    parts = [t.text or "" for t in si.findall(".//{*}t")]
                    shared_strings.append("".join(parts))

            # Map sheet rId -> target path
            rels_map: dict[str, str] = {}
            if "xl/_rels/workbook.xml.rels" in names:
                rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
                for rel in rels_root.findall(".//{*}Relationship"):
                    rid = rel.attrib.get("Id", "")
                    tgt = rel.attrib.get("Target", "").lstrip("/")
                    if not tgt.startswith("xl/"):
                        tgt = f"xl/{tgt}"
                    rels_map[rid] = tgt

            sheet_entries: list[tuple[str, str]] = []
            if "xl/workbook.xml" in names:
                wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
                for sh in wb_root.findall(".//{*}sheet"):
                    sname = sh.attrib.get("name", "Sheet")
                    rid = ""
                    for ak, av in sh.attrib.items():
                        if ak.endswith("}id") or ak == "id":
                            rid = av
                            break
                    target = rels_map.get(rid, "")
                    if target in names:
                        sheet_entries.append((sname, target))

            if not sheet_entries:
                for n in sorted(names):
                    if re.match(r"^xl/worksheets/sheet\d+\.xml$", n):
                        sheet_entries.append((os.path.basename(n).replace(".xml", ""), n))

            for sname, spath in sheet_entries:
                s_root = ET.fromstring(zf.read(spath))
                raw_rows: list[list[object]] = []
                for row_el in s_root.findall(".//{*}sheetData/{*}row"):
                    cells_dict: dict[int, object] = {}
                    max_col = -1
                    for c_el in row_el.findall("{*}c"):
                        ref = c_el.attrib.get("r", "")
                        col_idx = _col_letters_to_idx(ref) if ref else (max_col + 1)
                        max_col = max(max_col, col_idx)
                        ctype = c_el.attrib.get("t", "")
                        val = ""
                        if ctype == "inlineStr":
                            parts = [t.text or "" for t in c_el.findall(".//{*}t")]
                            val = "".join(parts)
                        else:
                            v_el = c_el.find("{*}v")
                            raw_v = v_el.text if (v_el is not None and v_el.text is not None) else ""
                            if ctype == "s" and raw_v.isdigit():
                                s_i = int(raw_v)
                                val = shared_strings[s_i] if 0 <= s_i < len(shared_strings) else raw_v
                            elif ctype in ("str", "e"):
                                val = raw_v
                            elif ctype == "b":
                                val = raw_v == "1"
                            else:
                                val = _parse_scalar(raw_v) if raw_v != "" else ""
                        cells_dict[col_idx] = val
                    if max_col >= 0:
                        row_list = [cells_dict.get(i, "") for i in range(max_col + 1)]
                        if any(str(x).strip() != "" for x in row_list):
                            raw_rows.append(row_list)

                if raw_rows:
                    headers = [str(h).strip() or f"col_{i + 1}" for i, h in enumerate(raw_rows[0])]
                    row_dicts = []
                    for r_idx, rvals in enumerate(raw_rows[1:], 2):
                        rec = {headers[i]: (rvals[i] if i < len(rvals) else "") for i in range(len(headers))}
                        rec["_source_ref"] = f"{rel_path}::{sname}:R{r_idx}"
                        row_dicts.append(rec)
                    sheets_out.append({
                        "sheet_name": sname,
                        "headers": headers,
                        "rows": row_dicts,
                        "source_ref": f"{rel_path}::{sname}",
                    })
    except Exception as exc:
        anomalies.append({
            "file": rel_path,
            "code": "xlsx_parse_error",
            "detail": str(exc),
        })
    return sheets_out, anomalies


def parse_log_lines(text: str, rel_path: str, source_type: str = "log_metrics") -> dict:
    hw_env = []
    params = []
    metrics = []
    warnings_errs = []

    hw_re = re.compile(r"\b(NVIDIA\s+[A-Za-z0-9_-]+|A100|V100|H100|RTX\s*\d+|CUDA\s*[\d.]+|PyTorch\s*[\d.]+|Python\s*[\d.]+)\b", re.I)
    kv_re = re.compile(r"\b(lr|learning_rate|batch_size|epochs?|seed|weight_decay|dropout|hidden_dim|num_layers|shots|temperature|voltage)\s*[=:]\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)", re.I)
    metric_re = re.compile(
        r"\b(val_acc|test_acc|train_acc|accuracy|acc|f1|auroc|auc|precision|recall|mae|rmse|mse|val_loss|test_loss|loss|perplexity|ppl|latency|throughput|fidelity|retention)\b"
        r"\s*[=:]\s*([-+]?\d+(?:\.\d+)?)\s*(%|ms|s)?",
        re.I,
    )
    err_re = re.compile(r"(CUDA out of memory|OOM|Killed|Traceback|RuntimeError|Interrupted)", re.I)

    for ln, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s:
            continue
        loc = f"{rel_path}:L{ln}"
        for m in hw_re.finditer(s):
            hw_env.append({"token": m.group(1), "source_ref": loc, "source_type": source_type})
        for m in kv_re.finditer(s):
            params.append({
                "name": m.group(1).lower(),
                "value": _parse_scalar(m.group(2)),
                "unit": "",
                "source_ref": loc,
                "source_type": source_type,
            })
        for m in metric_re.finditer(s):
            metrics.append({
                "metric": m.group(1).lower(),
                "value": float(m.group(2)),
                "unit": m.group(3) or "",
                "context": s[:140],
                "source_ref": loc,
                "source_type": source_type,
            })
        if err_re.search(s):
            warnings_errs.append({"line": s[:160], "source_ref": loc})
    return {"hw_env": hw_env, "params": params, "metrics": metrics, "errors": warnings_errs}


def _extract_prose_signals(text: str, rel_path: str, source_type: str = "author_draft") -> dict:
    blocks = []
    draft_params = []
    draft_metrics = []
    placeholders = []
    math_symbols = []
    stat_claims = []

    raw_paras = re.split(r"\n\s*\n", text.strip()) if text.strip() else []
    for p_idx, para in enumerate(raw_paras, 1):
        p_clean = para.strip()
        if not p_clean:
            continue
        loc = f"{rel_path}#P{p_idx}"
        blocks.append({"block_id": f"P{p_idx}", "source_ref": loc, "text": p_clean})

        # Placeholders
        for m in _PLACEHOLDER_RE.finditer(p_clean):
            placeholders.append({"token": m.group(0), "context": p_clean[:160], "source_ref": loc})

        # Parameters in prose
        for pat in _PARAM_PROSE_PATTERNS:
            for m in pat.finditer(p_clean):
                raw_name = m.group(1).strip()
                norm_name = _ZH_PARAM_ALIASES.get(raw_name, raw_name.lower().replace(" ", "_").replace("-", "_"))
                val_raw = m.group(2).strip()
                unit = (m.group(3) or "").strip() if m.lastindex and m.lastindex >= 3 else ""
                draft_params.append({
                    "name": norm_name,
                    "raw_name": raw_name,
                    "value": _parse_scalar(val_raw),
                    "unit": unit,
                    "source_ref": loc,
                    "source_type": source_type,
                    "context": p_clean[:140],
                })

        # Metrics in prose
        for m in _METRIC_PROSE_RE.finditer(p_clean):
            draft_metrics.append({
                "metric": m.group(1).lower(),
                "value": float(m.group(2)),
                "unit": (m.group(3) or "").strip(),
                "source_ref": loc,
                "source_type": source_type,
                "context": p_clean[:180],
            })

        # Statistical / fairness wording
        if re.search(r"(显著优于|统计显著|significantly\s+outperform|p\s*<\s*0\.\d+|同预算|equal[- ]budget|strictly\s+fair)", p_clean, re.I):
            stat_claims.append({"claim": p_clean[:200], "source_ref": loc})

        # Math symbols & nearby context definitions
        for mm in _SYMBOL_MATH_RE.finditer(p_clean):
            expr = (mm.group(1) or mm.group(2) or mm.group(3) or "").strip()
            for sm in _SYMBOL_TOKEN_RE.finditer(expr):
                sym = sm.group(1).lstrip("\\")
                if sym.lower() in _SYMBOL_IGNORE or len(sym) == 0:
                    continue
                if len(sym) == 1 or "_" in sym or sm.group(1).startswith("\\"):
                    math_symbols.append({
                        "symbol": sm.group(1),
                        "context": p_clean[:220],
                        "source_ref": loc,
                    })

    return {
        "blocks": blocks,
        "draft_params": draft_params,
        "draft_metrics": draft_metrics,
        "placeholders": placeholders,
        "math_symbols": math_symbols,
        "stat_claims": stat_claims,
    }


def _detect_discipline(all_text: str, tables: list, code_ast_list: list) -> str:
    low = all_text.lower()
    scores = {
        "ml_ai_computational": 0,
        "wet_lab_bio_chem": 0,
        "theory_simulation_quantum": 0,
    }
    ml_kw = ("pytorch", "tensorflow", "epoch", "learning_rate", "batch_size", "cuda", "gpu", "train_test_split", "f1", "auc", "rmse", "transformer")
    wet_kw = ("ph", "temperature", "concentration", "catalyst", "voltage", "mah", "xrd", "ic50", "pbmc", "scrna", "replicates", "electrolyte", "°c", "扫描速率", "电解液")
    theo_kw = ("qubit", "shots", "epsilon", "delta", "superchannel", "pauli", "hamiltonian", "monte_carlo", "grid_size", "theorem", "noise_model")
    for k in ml_kw:
        if k in low:
            scores["ml_ai_computational"] += 1
    for k in wet_kw:
        if k in low:
            scores["wet_lab_bio_chem"] += 1
    for k in theo_kw:
        if k in low:
            scores["theory_simulation_quantum"] += 1
    if code_ast_list and scores["ml_ai_computational"] >= 1:
        scores["ml_ai_computational"] += 1
    best, best_sc = max(scores.items(), key=lambda x: x[1])
    return best if best_sc >= 2 else "general_imrad"


def ingest_experiment_case(
    input_dir: str,
    case_json_path: str | None = None,
    language_override: str = "auto",
    style_override: str = "auto",
) -> dict:
    """Ingest all heterogeneous engineering and writing artifacts into a standardized IngestManifest."""
    manifest: dict = {
        "schema_version": "1.0.0",
        "case_id": "unknown_case",
        "language": "en",
        "discipline": "general_imrad",
        "target_venue": "unknown",
        "output_contract": {},
        "files": [],
        "code_ast": [],
        "notebook_cells": [],
        "configs": [],
        "env_specs": [],
        "slurm_jobs": [],
        "tables": [],
        "logs": [],
        "draft_blocks": [],
        "draft_params": [],
        "draft_metrics": [],
        "placeholders": [],
        "math_symbols": [],
        "stat_claims": [],
        "references": [],
        "reference_pdfs": [],
        "ingest_anomalies": [],
    }

    if not os.path.isdir(input_dir):
        manifest["ingest_anomalies"].append({"file": input_dir, "code": "input_dir_missing", "detail": "Input directory does not exist."})
        return manifest

    # Load case.json and task.md if present
    case_json: dict = {}
    resolved_cj = case_json_path or os.path.join(input_dir, "case.json")
    if os.path.isfile(resolved_cj):
        txt, err = _safe_read_text(resolved_cj)
        if txt is not None:
            try:
                case_json = json.loads(txt)
            except Exception as exc:
                manifest["ingest_anomalies"].append({"file": "case.json", "code": "case_json_parse_error", "detail": str(exc)})
        elif err:
            manifest["ingest_anomalies"].append({"file": "case.json", "code": err, "detail": "Could not read case.json"})

    task_md_text = ""
    task_md_path = os.path.join(input_dir, "task.md")
    if os.path.isfile(task_md_path):
        t_txt, _ = _safe_read_text(task_md_path)
        if t_txt:
            task_md_text = t_txt

    manifest["case_id"] = str(case_json.get("case_id") or case_json.get("id") or os.path.basename(os.path.abspath(input_dir)))
    manifest["output_contract"] = case_json.get("output_contract", {}) if isinstance(case_json.get("output_contract"), dict) else {}
    manifest["target_venue"] = str(
        style_override if style_override != "auto" else (case_json.get("target_venue") or case_json.get("style") or "unknown")
    )

    all_text_parts = [task_md_text]
    raw_bib_records = []

    # Deterministic file traversal
    rel_files = []
    for root, dirs, files in os.walk(input_dir):
        dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", ".git", ".ipynb_checkpoints"))
        for fname in sorted(files):
            full = os.path.join(root, fname)
            rel = os.path.relpath(full, input_dir).replace("\\", "/")
            rel_files.append((rel, full))

    for idx, (rel, full) in enumerate(rel_files, 1):
        role = classify_file_role(rel, case_json)
        try:
            size_bytes = os.path.getsize(full)
            sha256 = _sha256_file(full)
        except OSError as exc:
            manifest["ingest_anomalies"].append({"file": rel, "code": "stat_or_permission_error", "detail": str(exc)})
            continue

        file_rec = {
            "file_id": f"F-{idx:03d}",
            "rel_path": rel,
            "role": role,
            "size_bytes": size_bytes,
            "sha256": sha256,
        }
        manifest["files"].append(file_rec)

        if size_bytes == 0:
            manifest["ingest_anomalies"].append({"file": rel, "code": "empty_file", "detail": "File has 0 bytes."})
            continue

        _, ext = os.path.splitext(rel.lower())

        # Binary-structured formats: .xlsx, .docx, .pdf
        if ext == ".xlsx":
            sheets, xlsx_anom = parse_xlsx_stdlib(full, rel)
            manifest["tables"].extend(sheets)
            manifest["ingest_anomalies"].extend(xlsx_anom)
            continue

        if ext == ".docx":
            try:
                doc_struct = docx_renderer.extract_docx_structured(full)
                blocks = doc_struct.get("blocks", [])
                para_texts = [b.get("text", "") for b in blocks if b.get("block_type") != "table" and b.get("text", "").strip()]
                joined = "\n\n".join(para_texts)
                all_text_parts.append(joined)
                prose = _extract_prose_signals(joined, rel, "author_draft")
                manifest["draft_blocks"].extend(prose["blocks"])
                manifest["draft_params"].extend(prose["draft_params"])
                manifest["draft_metrics"].extend(prose["draft_metrics"])
                manifest["placeholders"].extend(prose["placeholders"])
                manifest["math_symbols"].extend(prose["math_symbols"])
                manifest["stat_claims"].extend(prose["stat_claims"])
                t_idx = 0
                for blk in blocks:
                    if blk.get("block_type") == "table" and blk.get("rows"):
                        t_idx += 1
                        tbl = blk["rows"]
                        headers = [str(c).strip() for c in tbl[0]]
                        rows = []
                        for r_i, r in enumerate(tbl[1:], 2):
                            row_d = {headers[ci] if ci < len(headers) else f"col_{ci+1}": _parse_scalar(str(cv)) for ci, cv in enumerate(r)}
                            row_d["_source_ref"] = f"{rel}::table{t_idx}:R{r_i}"
                            rows.append(row_d)
                        manifest["tables"].append({"sheet_name": f"docx_table_{t_idx}", "headers": headers, "rows": rows, "source_ref": f"{rel}::table{t_idx}"})
            except Exception as exc:
                manifest["ingest_anomalies"].append({"file": rel, "code": "docx_parse_error", "detail": str(exc)})
            continue

        if ext == ".pdf":
            if role == "image_asset":
                continue
            try:
                diag = pdf_engine.diagnose_pdf(full)
                layout = pdf_engine.parse_layout(full)
                pages = layout.get("pages", [])
                extracted_blocks = []
                for pg in pages:
                    pno = pg.get("page_num", 1)
                    for b_i, blk in enumerate(pg.get("blocks", []), 1):
                        btxt = blk.get("text", "").strip()
                        if btxt:
                            extracted_blocks.append({"page": pno, "block_id": f"p{pno}|b_{b_i}", "text": btxt})
                total_chars = sum(len(b["text"]) for b in extracted_blocks)
                if total_chars < 40:
                    manifest["ingest_anomalies"].append({
                        "file": rel,
                        "code": "pdf_unreadable_or_scanned",
                        "detail": f"Extracted only {total_chars} chars; diagnosis={diag.get('recommended_route', 'unknown')}.",
                    })
                else:
                    joined = "\n\n".join(b["text"] for b in extracted_blocks)
                    all_text_parts.append(joined)
                    if role == "author_draft":
                        prose = _extract_prose_signals(joined, rel, "author_draft")
                        manifest["draft_blocks"].extend(prose["blocks"])
                        manifest["draft_params"].extend(prose["draft_params"])
                        manifest["draft_metrics"].extend(prose["draft_metrics"])
                        manifest["placeholders"].extend(prose["placeholders"])
                        manifest["math_symbols"].extend(prose["math_symbols"])
                        manifest["stat_claims"].extend(prose["stat_claims"])
                    else:
                        manifest["reference_pdfs"].append({
                            "file": rel,
                            "num_pages": len(pages),
                            "blocks": extracted_blocks[:120],
                        })
            except Exception as exc:
                manifest["ingest_anomalies"].append({"file": rel, "code": "pdf_unreadable_or_scanned", "detail": f"pdf_parse_error: {exc}"})
            continue

        if role == "image_asset":
            continue

        # Text-based formats
        text, err = _safe_read_text(full)
        if text is None:
            manifest["ingest_anomalies"].append({"file": rel, "code": err or "unreadable_file", "detail": f"Cannot decode {rel}"})
            continue

        if role == "task_spec":
            continue

        if role == "code":
            all_text_parts.append(text)
            if ext == ".py":
                ast_res = extract_python_ast(text, rel)
                ast_res["file"] = rel
                manifest["code_ast"].append(ast_res)
                if ast_res.get("parse_error"):
                    manifest["ingest_anomalies"].append({"file": rel, "code": "python_syntax_error", "detail": ast_res["parse_error"]})
            else:
                prose = _extract_prose_signals(text, rel, "code")
                manifest["draft_params"].extend(prose["draft_params"])

        elif role == "notebook":
            try:
                nb = json.loads(text)
                cells = nb.get("cells", [])
                for c_idx, cell in enumerate(cells, 1):
                    ctype = cell.get("cell_type", "")
                    src = cell.get("source", [])
                    cell_text = "".join(src) if isinstance(src, list) else str(src)
                    all_text_parts.append(cell_text)
                    cell_loc = f"{rel}#cell{c_idx}"
                    if ctype == "markdown":
                        prose = _extract_prose_signals(cell_text, cell_loc, "protocol_notes")
                        manifest["draft_blocks"].extend(prose["blocks"])
                        manifest["draft_params"].extend(prose["draft_params"])
                        manifest["draft_metrics"].extend(prose["draft_metrics"])
                        manifest["placeholders"].extend(prose["placeholders"])
                        manifest["math_symbols"].extend(prose["math_symbols"])
                        manifest["notebook_cells"].append({"cell_id": cell_loc, "cell_type": "markdown", "chars": len(cell_text)})
                    elif ctype == "code":
                        ast_res = extract_python_ast(cell_text, cell_loc)
                        ast_res["file"] = cell_loc
                        manifest["code_ast"].append(ast_res)
                        out_texts = []
                        for out in cell.get("outputs", []):
                            if "text" in out:
                                t = out["text"]
                                out_texts.append("".join(t) if isinstance(t, list) else str(t))
                            elif isinstance(out.get("data"), dict) and "text/plain" in out["data"]:
                                tp = out["data"]["text/plain"]
                                out_texts.append("".join(tp) if isinstance(tp, list) else str(tp))
                        joined_out = "\n".join(out_texts).strip()
                        if joined_out:
                            parsed_out = parse_log_lines(joined_out, f"{cell_loc}:output", source_type="notebook_output")
                            parsed_out["file"] = f"{cell_loc}:output"
                            manifest["logs"].append(parsed_out)
                        manifest["notebook_cells"].append({"cell_id": cell_loc, "cell_type": "code", "chars": len(cell_text), "has_output": bool(joined_out)})
            except Exception as exc:
                manifest["ingest_anomalies"].append({"file": rel, "code": "ipynb_parse_error", "detail": str(exc)})

        elif role == "config":
            all_text_parts.append(text)
            parsed_cfg = None
            parser_used = ""
            if ext == ".json":
                try:
                    parsed_cfg = json.loads(text)
                    parser_used = "stdlib_json"
                except Exception as exc:
                    manifest["ingest_anomalies"].append({"file": rel, "code": "json_parse_error", "detail": str(exc)})
            elif ext == ".toml":
                if tomllib is not None:
                    try:
                        parsed_cfg = tomllib.loads(text)
                        parser_used = "stdlib_tomllib"
                    except Exception as exc:
                        manifest["ingest_anomalies"].append({"file": rel, "code": "toml_parse_error", "detail": str(exc)})
            elif ext in (".ini", ".cfg"):
                cp = configparser.ConfigParser()
                try:
                    cp.read_string(text)
                    parsed_cfg = {sec: {k: _parse_scalar(v) for k, v in cp.items(sec)} for sec in cp.sections()}
                    if cp.defaults():
                        parsed_cfg["DEFAULT"] = {k: _parse_scalar(v) for k, v in cp.defaults().items()}
                    parser_used = "stdlib_configparser"
                except Exception as exc:
                    manifest["ingest_anomalies"].append({"file": rel, "code": "ini_parse_error", "detail": str(exc)})
            else:
                parsed_cfg, parser_used = _parse_yaml_with_fallback(text)

            if isinstance(parsed_cfg, dict):
                flat = [{"key": kp, "value": val, "source_ref": f"{rel}::{kp}"} for kp, val in _flatten_dict(parsed_cfg)]
                manifest["configs"].append({"file": rel, "parser": parser_used, "items": flat})

        elif role == "env_spec":
            all_text_parts.append(text)
            manifest["env_specs"].extend(parse_env_spec(text, rel))

        elif role == "slurm_script":
            all_text_parts.append(text)
            slurm_res = parse_slurm_script(text, rel)
            slurm_res["file"] = rel
            manifest["slurm_jobs"].append(slurm_res)

        elif role == "table_data":
            all_text_parts.append(text)
            delim = "\t" if ext == ".tsv" else ","
            tbl = parse_csv_tsv_text(text, rel, delimiter=delim)
            tbl["sheet_name"] = os.path.basename(rel)
            manifest["tables"].append(tbl)

        elif role == "log_metrics":
            all_text_parts.append(text)
            log_res = parse_log_lines(text, rel, source_type="log_metrics")
            log_res["file"] = rel
            manifest["logs"].append(log_res)

        elif role == "bibliography":
            try:
                parsed_bib = bib_parser.parse_bibliography_text(text, source_file=rel)
                if isinstance(parsed_bib, dict):
                    raw_bib_records.extend(parsed_bib.get("records", []))
                elif isinstance(parsed_bib, list):
                    raw_bib_records.extend(parsed_bib)
            except Exception as exc:
                manifest["ingest_anomalies"].append({"file": rel, "code": "bib_parse_error", "detail": str(exc)})

        elif role in ("author_draft", "protocol_notes"):
            all_text_parts.append(text)
            prose = _extract_prose_signals(text, rel, role)
            manifest["draft_blocks"].extend(prose["blocks"])
            manifest["draft_params"].extend(prose["draft_params"])
            manifest["draft_metrics"].extend(prose["draft_metrics"])
            manifest["placeholders"].extend(prose["placeholders"])
            manifest["math_symbols"].extend(prose["math_symbols"])
            manifest["stat_claims"].extend(prose["stat_claims"])

    if raw_bib_records:
        try:
            deduped = dedup_engine.deduplicate_references(raw_bib_records)
            manifest["references"] = (
                deduped.get("canonical_records") or deduped.get("unique_records") or raw_bib_records
            ) if isinstance(deduped, dict) else raw_bib_records
        except Exception:
            manifest["references"] = raw_bib_records

    combined_text = "\n".join(all_text_parts)
    if language_override != "auto":
        manifest["language"] = language_override
    else:
        pref_text = "\n".join(b["text"] for b in manifest["draft_blocks"]) or task_md_text or combined_text
        manifest["language"] = _detect_language_text(pref_text)

    manifest["discipline"] = _detect_discipline(combined_text, manifest["tables"], manifest["code_ast"])
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest heterogeneous experimental engineering artifacts.")
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--case-json", default=None)
    parser.add_argument("--lang", default="auto")
    parser.add_argument("--style", default="auto")
    args = parser.parse_args()

    manifest = ingest_experiment_case(
        input_dir=args.input_dir,
        case_json_path=args.case_json,
        language_override=args.lang,
        style_override=args.style,
    )
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "wb") as f:
        f.write((json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(json.dumps({
        "case_id": manifest["case_id"],
        "files": len(manifest["files"]),
        "anomalies": len(manifest["ingest_anomalies"]),
        "discipline": manifest["discipline"],
        "language": manifest["language"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
