#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""translate_pipeline.py - unified, zero-friction CLI for academic literature translation.

Four sub-commands wrap the deterministic engine that ships with this skill:

    extract   ingest source material -> source_units.json + batches + non-fatal early result
    glossary  mine domain terms      -> glossary_locked.json (model-editable) + glossary_compiled.json
    audit     score a translation    -> 5 high-value dimensions, exit 2 on hard failure
    package   assemble deliverables  -> result.json + md/tex/docx + preview PNG, contract preserved

Design rules enforced by the project:
  * top-level imports are Python standard library only (sibling modules are imported lazily);
  * every artifact is UTF-8 without BOM and uses LF line endings;
  * stdout/stderr are forced to UTF-8 and the printed report is capped at 10,000 characters;
  * no third-party renderer is required: docx and PNG writers below are pure standard library
    (Pillow is used only if it happens to be importable, and only inside the preview helper).

The model never has to squeeze a whole paper through a JSON patch: it writes a normal
Markdown/LaTeX file with one anchor line per unit (``## U0014``) and this CLI maps it back.
"""

import argparse
import collections
import datetime
import json
import os
import re
import shutil
import struct
import sys
import zipfile
import zlib

sys.dont_write_bytecode = True

VERSION = "2.0.0"

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

MAX_STDOUT_CHARS = 10000

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z\-']*")

ANCHOR_PATTERNS = [
    re.compile(r"^\s*#{1,6}\s*\[\s*(U\d{3,5})\s*[|\]]"),           # ### [U0014 | p.2 | paragraph]
    re.compile(r"^\s*#{1,6}\s*(U\d{3,5})\s*[:：]?\s*$"),            # ## U0014
    re.compile(r"^\s*<!--\s*(U\d{3,5})\s*-->\s*$"),                  # <!-- U0014 -->
    re.compile(r"^\s*%\s*(U\d{3,5})\s*$"),                           # % U0014   (LaTeX)
    re.compile(r"^\s*={3,}\s*(U\d{3,5})\s*={3,}\s*$"),               # === U0014 ===
    re.compile(r"^\s*\[\s*(U\d{3,5})\s*\]\s*$"),                     # [U0014]
    re.compile(r"^\s*(U\d{3,5})\s*[:：]\s*$"),                       # U0014:
]

TEX_LIKE_RE = re.compile(r"(\\[A-Za-z]+|\$[^$]*\$|\\begin\{|\\end\{)")
MATH_DOLLAR_RE = re.compile(r"(?<!\\)\$")
PLACEHOLDER_RES = [
    re.compile(r"<insert\s+translation>", re.IGNORECASE),
    re.compile(r"\[insert\s+.*?\]", re.IGNORECASE),
    re.compile(r"\b(?:TODO|TBD|FIXME)\b"),
]


# --------------------------------------------------------------------------------------
# tiny helpers
# --------------------------------------------------------------------------------------
class Printer:
    """Collect the report, then print at most MAX_STDOUT_CHARS characters."""

    def __init__(self, limit=MAX_STDOUT_CHARS):
        self.buf = []
        self.limit = limit

    def __call__(self, text=""):
        self.buf.append(str(text))

    def flush(self):
        payload = "\n".join(self.buf)
        if len(payload) > self.limit:
            head = payload[: self.limit - 320]
            payload = head + "\n... [output truncated to %d chars]" % self.limit
        stream = sys.stdout
        try:
            stream.write(payload + "\n")
            stream.flush()
        except UnicodeEncodeError:
            stream.buffer.write((payload + "\n").encode("utf-8", "replace"))
            stream.flush()


def _setup_streams():
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _import_sibling(name):
    import importlib

    return importlib.import_module(name)


def _ensure_dir(path):
    if path and not os.path.isdir(path):
        os.makedirs(path, exist_ok=True)
    return path


def _read_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_json(path, obj):
    _ensure_dir(os.path.dirname(os.path.abspath(path)))
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(obj, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def _read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read()


def _write_text(path, text):
    _ensure_dir(os.path.dirname(os.path.abspath(path)))
    if not text.endswith("\n"):
        text += "\n"
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _sha256_file(path, limit=None):
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1 << 20)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _human_bytes(num):
    if num < 1024:
        return "%d B" % num
    if num < 1024 * 1024:
        return "%.1f KB" % (num / 1024.0)
    return "%.1f MB" % (num / 1048576.0)


def _cjk_ratio(text):
    if not text:
        return 0.0
    return len(CJK_RE.findall(text)) / float(len(text))


def _now():
    return datetime.datetime.now().replace(microsecond=0).isoformat()


def _die(message, code=1):
    sys.stderr.write("[translate_pipeline] ERROR: %s\n" % message)
    raise SystemExit(code)


# --------------------------------------------------------------------------------------
# input staging
# --------------------------------------------------------------------------------------
def _fingerprint_tree(root):
    """Return {relative_path: sha256} for every regular file under root."""
    result = {}
    root = os.path.abspath(root)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in (".git", "__pycache__"))
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            if not os.path.isfile(path):
                continue
            rel = os.path.relpath(path, root).replace("\\", "/")
            result[rel] = _sha256_file(path)
    return result


def _prepare_input_view(input_dir, case_json, work_dir):
    """Materialise a read-only input view that always contains case.json.

    The real /input directory is never written to.  When ``--case-json`` points at a
    contract file that is not inside ``input_dir``, the material is copied once into
    ``<work-dir>/_input_view`` so the deterministic renderer can read the contract.
    """
    if not case_json:
        return input_dir
    case_json = os.path.abspath(case_json)
    if not os.path.isfile(case_json):
        _die("case json not found: %s" % case_json)
    if os.path.isfile(os.path.join(input_dir, "case.json")):
        return input_dir
    view = os.path.join(work_dir, "_input_view")
    _ensure_dir(view)
    for dirpath, dirnames, filenames in os.walk(input_dir):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__")]
        rel_dir = os.path.relpath(dirpath, input_dir)
        target_dir = view if rel_dir == "." else os.path.join(view, rel_dir)
        _ensure_dir(target_dir)
        for name in filenames:
            src = os.path.join(dirpath, name)
            dst = os.path.join(target_dir, name)
            if os.path.abspath(src) == case_json:
                continue
            try:
                shutil.copyfile(src, dst)
            except Exception:
                pass
    shutil.copyfile(case_json, os.path.join(view, "case.json"))
    return view


# --------------------------------------------------------------------------------------
# extract
# --------------------------------------------------------------------------------------
def cmd_extract(args):
    out = Printer()
    input_dir = os.path.abspath(args.input_dir)
    work_dir = os.path.abspath(args.work_dir)
    if not os.path.isdir(input_dir):
        _die("input dir not found: %s" % input_dir)
    _ensure_dir(work_dir)

    view_dir = _prepare_input_view(input_dir, args.case_json, work_dir)
    ingestor = _import_sibling("case_ingestor")
    manifest = ingestor.ingest_case(
        view_dir,
        work_dir,
        single_file=args.source_file,
        max_batch_words=args.max_batch_words,
        max_batch_units=args.max_batch_units,
    )

    fingerprints = _fingerprint_tree(view_dir)
    _write_json(os.path.join(work_dir, "input_fingerprints.json"), {
        "captured_at": _now(),
        "input_dir": view_dir,
        "source_file": os.path.abspath(args.source_file) if args.source_file else None,
        "files": fingerprints,
    })

    units_data = _read_json(os.path.join(work_dir, "source_units.json"), {}) or {}
    units = units_data.get("units", [])
    expected = [u for u in units if u.get("translate_policy") == "translate"]

    if args.output_dir:
        out_dir = os.path.abspath(args.output_dir)
        renderer = _import_sibling("render_deliverables")
        renderer.render_deliverables(work_dir, out_dir, input_dir=view_dir, is_final=False)
        _finalize_result(os.path.join(out_dir, "result.json"), view_dir, mapping=None,
                         dirs=[(out_dir, "output/"), (work_dir, "work/"), (view_dir, "input/")])

    scope = manifest.get("scope_constraint") or {}
    out("[extract] case_id       : %s" % manifest.get("case_id"))
    out("[extract] dominant      : %s (%s)" % (manifest.get("dominant_format"),
                                               manifest.get("language_direction")))
    out("[extract] units         : %d total / %d translatable / %d preserved / %d manual"
        % (len(units), len(expected),
           sum(1 for u in units if u.get("translate_policy") == "preserve_source"),
           sum(1 for u in units if u.get("translate_policy") == "manual_review_asset")))
    out("[extract] batches       : %d (work dir has the per-batch payloads)" % manifest.get("batch_count", 0))
    out("[extract] scope         : %s" % json.dumps(scope, ensure_ascii=False))
    if manifest.get("untranslatable_asset_count"):
        out("[extract] WARNING       : %d unit(s) need manual visual inspection (honest partial expected)"
            % manifest["untranslatable_asset_count"])
    out("[extract] work dir      : %s" % work_dir)
    if args.output_dir:
        out("[extract] early result  : %s (status follows the honest-status rules)"
            % os.path.join(os.path.abspath(args.output_dir), "result.json"))
    out("[extract] next          : translate_pipeline.py glossary --work-dir %s" % work_dir)
    out.flush()
    return 0


# --------------------------------------------------------------------------------------
# glossary
# --------------------------------------------------------------------------------------
def _looks_do_not_translate(term):
    term = (term or "").strip()
    if not term:
        return False
    if CJK_RE.search(term):
        return True
    if re.search(r"[\\$^_{}=<>]", term):
        return True
    letters = [c for c in term if c.isalpha()]
    if letters and all(c.isupper() for c in letters) and len(term) <= 12:
        return True
    if re.fullmatch(r"[A-Za-z]{1,6}[-/]?[A-Za-z0-9]{0,8}", term) and not re.search(r"[a-z]{3}", term):
        return True
    return False


def _normalise_glossary_pairs(raw):
    """Accept list / dict-of-term-lists from a user glossary file."""
    items = raw
    if isinstance(raw, dict):
        for key in ("terms", "glossary", "entries", "items"):
            if isinstance(raw.get(key), list):
                items = raw[key]
                break
    pairs = []
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            src = item.get("source_term") or item.get("source") or item.get("term") or item.get("en")
            tgt = (item.get("canonical_target") or item.get("target")
                   or item.get("translation") or item.get("zh") or item.get("canonical"))
            if not src or not tgt:
                continue
            pairs.append({
                "source_term": str(src).strip(),
                "canonical_target": str(tgt).strip(),
                "aliases": [str(x).strip() for x in (item.get("aliases") or []) if str(x).strip()],
                "forbidden_targets": [str(x).strip() for x in (item.get("forbidden_targets") or [])
                                      if str(x).strip()],
                "do_not_translate": bool(item.get("do_not_translate", False)),
                "rationale": str(item.get("rationale") or "user supplied glossary").strip(),
            })
    return pairs


def _load_user_glossary(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".json":
        return _normalise_glossary_pairs(_read_json(path, {}))
    extractor = _import_sibling("term_extractor")
    try:
        parsed = extractor.parse_external_glossary_file(path)
    except Exception:
        parsed = None
    pairs = _normalise_glossary_pairs(parsed) if parsed else []
    if not pairs and ext in (".md", ".txt", ".csv"):
        pairs = _parse_glossary_tables(_read_text(path))
    return pairs


def _parse_glossary_tables(text):
    """Best-effort markdown/csv table parser: source | target."""
    pairs = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
        elif "," in line:
            cells = [c.strip() for c in line.split(",")]
        elif "\t" in line:
            cells = [c.strip() for c in line.split("\t")]
        else:
            continue
        if len(cells) < 2 or not cells[0] or not cells[1]:
            continue
        if re.fullmatch(r"[-: ]+", cells[0]) or cells[0].lower() in ("source", "source_term", "term", "en"):
            continue
        pairs.append({"source_term": cells[0], "canonical_target": cells[1],
                      "aliases": [], "forbidden_targets": [], "do_not_translate": False,
                      "rationale": "user supplied glossary"})
    return pairs


def cmd_glossary(args):
    out = Printer()
    work_dir = os.path.abspath(args.work_dir)
    units_path = os.path.join(work_dir, "source_units.json")
    if not os.path.isfile(units_path):
        _die("source_units.json missing in %s (run extract first)" % work_dir)

    units_data = _read_json(units_path, {}) or {}
    manifest = _read_json(os.path.join(work_dir, "ingest_manifest.json"), {}) or {}
    case_id = units_data.get("case_id") or manifest.get("case_id") or "unknown_case"
    source_lang = args.source_lang if args.source_lang != "auto" else units_data.get("source_language", "en")
    target_lang = args.target_lang or units_data.get("target_language", "zh")

    extractor = _import_sibling("term_extractor")
    candidates = {}
    try:
        extractor.extract_candidates(work_dir, max_terms=args.max_terms)
    except Exception as exc:  # mining is best effort: never block the pipeline
        out("[glossary] WARNING: candidate mining failed (%s); continuing" % exc)
    candidates = _read_json(os.path.join(work_dir, "term_candidates.json"), {}) or {}
    cand_list = candidates.get("candidates", []) or []

    terms = []
    seen = set()
    for cand in cand_list[: args.max_terms]:
        src = str(cand.get("source_term") or "").strip()
        if not src:
            continue
        key = src.lower()
        if key in seen:
            continue
        seen.add(key)
        dnt = _looks_do_not_translate(src)
        terms.append({
            "source_term": src,
            "canonical_target": src if dnt else "",
            "aliases": [str(a) for a in (cand.get("aliases") or [])],
            "allowed_target_variants": [],
            "forbidden_targets": [],
            "do_not_translate": dnt,
            "status": "locked" if dnt else "unresolved",
            "frequency": cand.get("frequency", 0),
            "unit_spread": cand.get("unit_spread", 0),
            "rationale": "auto: freq=%s units=%s" % (cand.get("frequency", 0), cand.get("unit_spread", 0)),
        })

    if args.glossary_file:
        path = os.path.abspath(args.glossary_file)
        if not os.path.isfile(path):
            _die("glossary file not found: %s" % path)
        for pair in _load_user_glossary(path):
            key = pair["source_term"].lower()
            if key in seen:
                for term in terms:
                    if term["source_term"].lower() == key:
                        term.update({
                            "canonical_target": pair["canonical_target"] or term["canonical_target"],
                            "aliases": sorted(set(term["aliases"]) | set(pair["aliases"])),
                            "forbidden_targets": sorted(set(term["forbidden_targets"]) | set(pair["forbidden_targets"])),
                            "do_not_translate": pair["do_not_translate"] or term["do_not_translate"],
                            "status": "locked",
                            "rationale": pair["rationale"],
                        })
                continue
            seen.add(key)
            terms.append({
                "source_term": pair["source_term"],
                "canonical_target": pair["canonical_target"],
                "aliases": pair["aliases"],
                "allowed_target_variants": [],
                "forbidden_targets": pair["forbidden_targets"],
                "do_not_translate": pair["do_not_translate"],
                "status": "locked",
                "frequency": 0,
                "unit_spread": 0,
                "rationale": pair["rationale"],
            })

    for index, term in enumerate(terms, start=1):
        term["term_id"] = "T%03d" % index

    locked = {
        "schema_version": "2.0.0",
        "case_id": case_id,
        "source_language": source_lang,
        "target_language": target_lang,
        "generated_at": _now(),
        "total_terms": len(terms),
        "locked_terms": sum(1 for t in terms if t["status"] == "locked"),
        "unresolved_terms": sum(1 for t in terms if t["status"] == "unresolved"),
        "terms": terms,
    }
    locked_path = os.path.join(work_dir, "glossary_locked.json")
    _write_json(locked_path, locked)

    compiled_ok = False
    try:
        extractor.compile_glossary(work_dir, locked_path)
        compiled_ok = True
    except Exception as exc:
        out("[glossary] WARNING: compile failed (%s)" % exc)

    compiled = _read_json(os.path.join(work_dir, "glossary_compiled.json"), {}) or {}
    unresolved = [t for t in terms if t["status"] == "unresolved"]

    out("[glossary] case_id       : %s" % case_id)
    out("[glossary] language      : %s -> %s" % (source_lang, target_lang))
    out("[glossary] candidates    : %d" % len(cand_list))
    out("[glossary] locked        : %d / %d (compiled=%s, enforced_terms=%d)"
        % (len(terms) - len(unresolved), len(terms), compiled_ok,
           compiled.get("total_locked_terms", 0)))
    if unresolved:
        out("[glossary] to fill       : %d term(s) still need a canonical_target" % len(unresolved))
        for term in unresolved[:25]:
            out("             %-4s %-42s freq=%-3s units=%s"
                % (term["term_id"], term["source_term"][:42], term["frequency"], term["unit_spread"]))
        if len(unresolved) > 25:
            out("             ... %d more" % (len(unresolved) - 25))
        out("[glossary] how to fill   : edit %s (add \"canonical_target\": \"中文术语\")"
            % locked_path)
        out("[glossary]               : then rerun glossary --work-dir %s --glossary-file %s"
            % (work_dir, locked_path))
    out("[glossary] next          : translate, then audit --work-dir %s --translation-file <file>" % work_dir)
    out.flush()
    return 0


# --------------------------------------------------------------------------------------
# translation input
# --------------------------------------------------------------------------------------
def _match_anchor(line):
    for pattern in ANCHOR_PATTERNS:
        match = pattern.match(line)
        if match:
            return match.group(1).upper()
    return None


def _parse_json_translations(path):
    raw = _read_json(path, {})
    mapping = {}
    if isinstance(raw, dict):
        items = raw.get("translations")
        if isinstance(items, list):
            iterable = items
        else:
            iterable = []
            for key, value in raw.items():
                if key in ("case_id", "metadata", "status"):
                    continue
                if isinstance(value, str):
                    iterable.append({"unit_id": key, "translated_text": value})
                elif isinstance(value, dict):
                    record = dict(value)
                    record.setdefault("unit_id", key)
                    iterable.append(record)
    elif isinstance(raw, list):
        iterable = raw
    else:
        iterable = []
    for item in iterable:
        if not isinstance(item, dict):
            continue
        uid = str(item.get("unit_id") or "").upper()
        text = item.get("translated_text") or item.get("target_text") or item.get("translation") or ""
        if not uid:
            continue
        mapping[uid] = {
            "unit_id": uid,
            "translated_text": str(text),
            "rationale": str(item.get("rationale") or ""),
            "uncertainty": str(item.get("uncertainty") or item.get("note") or ""),
        }
    return mapping, {"mode": "json", "anchors": len(mapping), "duplicates": [], "blocks": len(mapping)}


def _parse_text_translations(path):
    text = _read_text(path)
    lines = text.splitlines()
    anchors = []
    for index, line in enumerate(lines):
        uid = _match_anchor(line)
        if uid:
            anchors.append((index, uid))
    mapping = {}
    duplicates = []
    info = {"mode": "anchored" if anchors else "flat", "anchors": len(anchors),
            "duplicates": duplicates, "blocks": 0}
    if anchors:
        for pos, (line_no, uid) in enumerate(anchors):
            end = anchors[pos + 1][0] if pos + 1 < len(anchors) else len(lines)
            body = "\n".join(lines[line_no + 1:end]).strip("\n").strip()
            if uid in mapping:
                duplicates.append(uid)
            mapping[uid] = {"unit_id": uid, "translated_text": body, "rationale": "", "uncertainty": ""}
        return mapping, info
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    info["blocks"] = len(blocks)
    info["_blocks"] = blocks
    return mapping, info


def _load_translation_file(path):
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        _die("translation file not found: %s" % path)
    if os.path.splitext(path)[1].lower() == ".json":
        return _parse_json_translations(path)
    return _parse_text_translations(path)


def _align_flat_blocks(units, info):
    """Map un-anchored paragraphs onto translatable units, in reading order."""
    blocks = info.get("_blocks") or []
    expected = [u for u in units if u.get("translate_policy") == "translate"]
    mapping = {}
    for unit, block in zip(expected, blocks):
        mapping[unit["unit_id"]] = {"unit_id": unit["unit_id"], "translated_text": block,
                                    "rationale": "", "uncertainty": ""}
    info["mode"] = "flat_aligned" if blocks else "flat_aligned_empty"
    info["aligned_blocks"] = len(mapping)
    info["unaligned"] = len(mapping) != len(expected)
    return mapping


def _write_translations(work_dir, mapping, case_id):
    records = []
    for uid in sorted(mapping):
        record = mapping[uid]
        records.append({
            "unit_id": uid,
            "translated_text": record.get("translated_text", ""),
            "rationale": record.get("rationale", ""),
            "uncertainty": record.get("uncertainty", ""),
        })
    _write_json(os.path.join(work_dir, "translations.json"),
                {"case_id": case_id, "translations": records})
    merged = {}
    for uid in sorted(mapping):
        merged[uid] = {"unit_id": uid,
                       "translated_text": mapping[uid].get("translated_text", ""),
                       "rationale": mapping[uid].get("rationale", ""),
                       "uncertainty": mapping[uid].get("uncertainty", "")}
    _write_json(os.path.join(work_dir, "merged_translations.json"), merged)
    return records


# --------------------------------------------------------------------------------------
# audit
# --------------------------------------------------------------------------------------
def _prepare_work(work_dir, out=None):
    locked_path = os.path.join(work_dir, "glossary_locked.json")
    compiled_path = os.path.join(work_dir, "glossary_compiled.json")
    if os.path.isfile(locked_path):
        if (not os.path.isfile(compiled_path)
                or os.path.getmtime(locked_path) > os.path.getmtime(compiled_path)):
            try:
                _import_sibling("term_extractor").compile_glossary(work_dir, locked_path)
                if out:
                    out("[audit] recompiled glossary from glossary_locked.json")
            except Exception as exc:
                if out:
                    out("[audit] WARNING: glossary recompile skipped (%s)" % exc)
    fp_path = os.path.join(work_dir, "unit_fingerprints.json")
    units_path = os.path.join(work_dir, "source_units.json")
    if (not os.path.isfile(fp_path)
            or (os.path.isfile(units_path) and os.path.getmtime(units_path) > os.path.getmtime(fp_path))):
        try:
            _import_sibling("entity_guard").run_entity_guard(work_dir)
            if out:
                out("[audit] refreshed unit_fingerprints.json")
        except Exception as exc:
            if out:
                out("[audit] WARNING: fingerprint refresh skipped (%s)" % exc)


def _formula_issues(units, mapping):
    issues = []
    for unit in units:
        if unit.get("translate_policy") != "translate":
            continue
        uid = unit["unit_id"]
        record = mapping.get(uid)
        if not record:
            continue
        src = unit.get("source_text", "") or ""
        tgt = record.get("translated_text", "") or ""
        if not TEX_LIKE_RE.search(src) and not TEX_LIKE_RE.search(tgt):
            continue
        src_dollars = len(MATH_DOLLAR_RE.findall(src))
        tgt_dollars = len(MATH_DOLLAR_RE.findall(tgt))
        if src_dollars % 2 == 0 and tgt_dollars % 2 == 1:
            issues.append({"unit_id": uid, "dimension": "FORMULA_INTEGRITY",
                           "code": "FORMULA_DELIMITER_UNBALANCED", "severity": "error",
                           "message": "Unbalanced inline-math '$' delimiter in the translation (%d markers)."
                                      % tgt_dollars})
            continue
        src_env = collections.Counter(re.findall(r"\\begin\{([A-Za-z*]+)\}", src))
        tgt_begin = collections.Counter(re.findall(r"\\begin\{([A-Za-z*]+)\}", tgt))
        tgt_end = collections.Counter(re.findall(r"\\end\{([A-Za-z*]+)\}", tgt))
        for env in tgt_begin:
            if tgt_begin[env] != tgt_end.get(env, 0):
                issues.append({"unit_id": uid, "dimension": "FORMULA_INTEGRITY",
                               "code": "FORMULA_ENV_UNBALANCED", "severity": "error",
                               "message": "LaTeX environment '%s' opened %d time(s) but closed %d time(s)."
                                          % (env, tgt_begin[env], tgt_end.get(env, 0))})
        for env in src_env:
            if env not in tgt_begin and env in ("equation", "align", "gather", "eqnarray"):
                issues.append({"unit_id": uid, "dimension": "FORMULA_INTEGRITY",
                               "code": "FORMULA_ENV_DROPPED", "severity": "warning",
                               "message": "Source '%s' environment is missing from the translation." % env})
    return issues


NUM_TOKEN_RE = re.compile(r"(?<![\w.^])\d+(?:[.,]\d+)*(?:\s?%)?")
CITE_KEY_RE = re.compile(r"\\cite[pt]?\*?\{([^}]*)\}")
AT_CITE_RE = re.compile(r"\[@([^\]]+)\]")
BRACKET_REF_RE = re.compile(r"\[[\d,\s\-–]+\]")


def _numeric_issues(units, mapping):
    """Strict literal-number invariant: every source numeral must survive translation.

    The engine fingerprints numbers on text with math masked out, so a numeral that only
    lives inside ``$...$`` would otherwise be invisible to the audit.  This check runs on
    the raw source text and therefore also protects numbers nested in formulas.
    """
    issues = []
    for unit in units:
        if unit.get("translate_policy") != "translate":
            continue
        uid = unit["unit_id"]
        record = mapping.get(uid)
        if not record:
            continue
        src = str(unit.get("source_text") or "")
        tgt = str(record.get("translated_text") or "")
        if not src or not tgt:
            continue
        masked = BRACKET_REF_RE.sub(" ", src)
        masked = CITE_KEY_RE.sub(" ", masked)
        masked = AT_CITE_RE.sub(" ", masked)
        target_clean = re.sub(r"[,\s\u00a0\uff0c]", "", tgt)
        missing = []
        for token in NUM_TOKEN_RE.findall(masked):
            normalized = token.replace("%", "").replace(" ", "").replace(",", "")
            if not normalized or normalized in (".", "-"):
                continue
            if normalized in target_clean:
                continue
            missing.append(token.strip())
        if missing:
            issues.append({
                "unit_id": uid,
                "dimension": "ENTITY_FIDELITY",
                "code": "NUMBER_LITERAL_MISSING",
                "severity": "error",
                "message": "Source numeral(s) missing from the translation: %s"
                           % ", ".join(sorted(set(missing))[:6]),
            })
    return issues


def _citation_key_issues(units, mapping):
    issues = []
    for unit in units:
        if unit.get("translate_policy") != "translate":
            continue
        uid = unit["unit_id"]
        record = mapping.get(uid)
        if not record:
            continue
        src = str(unit.get("source_text") or "")
        tgt = str(record.get("translated_text") or "")
        keys = []
        for group in CITE_KEY_RE.findall(src):
            keys.extend(k.strip() for k in group.split(",") if k.strip())
        for group in AT_CITE_RE.findall(src):
            keys.extend(k.strip() for k in group.split(";") if k.strip())
        lost = [k for k in keys if k and k not in tgt]
        if lost:
            issues.append({
                "unit_id": uid,
                "dimension": "ENTITY_FIDELITY",
                "code": "CITATION_KEY_MISSING",
                "severity": "error",
                "message": "Citation key(s) lost in translation: %s" % ", ".join(sorted(set(lost))[:6]),
            })
    return issues


def _hygiene_issues(units, mapping, target_lang):
    issues = []
    by_id = {u["unit_id"]: u for u in units}
    for uid, record in mapping.items():
        text = record.get("translated_text", "") or ""
        if not text:
            continue
        for pattern in PLACEHOLDER_RES:
            match = pattern.search(text)
            if match:
                issues.append({"unit_id": uid, "dimension": "HYGIENE",
                               "code": "PLACEHOLDER_LEAK", "severity": "error",
                               "message": "Placeholder marker '%s' leaked into the translation." % match.group(0)})
                break
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffd]", text):
            issues.append({"unit_id": uid, "dimension": "HYGIENE",
                           "code": "GARBLED_TEXT", "severity": "error",
                           "message": "Control characters or U+FFFD replacement glyph detected."})
        unit = by_id.get(uid)
        if not unit or unit.get("translate_policy") != "translate":
            continue
        if target_lang == "zh" and len(text) >= 40 and _cjk_ratio(text) < 0.05:
            issues.append({"unit_id": uid, "dimension": "HYGIENE",
                           "code": "TARGET_LANGUAGE_MISSING", "severity": "warning",
                           "message": "Translation of a long unit contains almost no Chinese characters."})
    return issues


def _dimension_row(key, title, failed, notes):
    return {"key": key, "title": title, "failed": failed,
            "status": "PASS" if failed == 0 else "FAIL", "notes": notes}


def _build_summary(report, extra_issues, parse_info, unit_count, target_lang):
    metrics = report.get("metrics", {})
    issues = list(report.get("issues", [])) + list(extra_issues)
    by_dim = collections.Counter(i.get("dimension", "?") for i in issues)
    codes = collections.Counter(i.get("code", "?") for i in issues)
    errors = sum(1 for i in issues if i.get("severity") == "error")
    warnings = sum(1 for i in issues if i.get("severity") == "warning")

    entity_fail = sum(by_dim.get(k, 0) for k in ("ENTITY_FIDELITY",))
    formula_fail = by_dim.get("FORMULA_INTEGRITY", 0) + codes.get("INLINE_MATH_MISSING", 0)
    term_fail = by_dim.get("TERM_CONSISTENCY", 0)
    coverage_fail = by_dim.get("COVERAGE", 0) + by_dim.get("LENGTH_ANOMALY", 0)
    hygiene_fail = by_dim.get("HYGIENE", 0) + by_dim.get("FORMAT_HYGIENE", 0)

    rows = [
        _dimension_row("entity", "数值/单位/引用保真", entity_fail,
                       "entity_fidelity=%.1f%% (%d/%d)"
                       % (100.0 * metrics.get("entity_fidelity_rate", 1.0),
                          metrics.get("passed_entity_checks", 0), metrics.get("total_entity_checks", 0))),
        _dimension_row("formula", "公式与 LaTeX 完整性", formula_fail,
                       "inline-math delimiters + \\begin/\\end environments"),
        _dimension_row("term", "锁定术语一致性", term_fail,
                       "term_consistency=%.1f%% (%d/%d)"
                       % (100.0 * metrics.get("term_consistency_rate", 1.0),
                          metrics.get("passed_term_checks", 0), metrics.get("total_term_checks", 0))),
        _dimension_row("coverage", "段落覆盖率（防漏译）", coverage_fail,
                       "coverage=%.1f%% (%d/%d)"
                       % (100.0 * metrics.get("coverage_rate", 0.0),
                          metrics.get("covered_units", 0), metrics.get("expected_translatable_units", 0))),
        _dimension_row("hygiene", "诚实标注与输出卫生", hygiene_fail,
                       "placeholder / garble / untranslated residue"),
    ]
    strict_failed = (errors > 0
                     or metrics.get("coverage_rate", 0.0) < 1.0
                     or parse_info.get("unaligned", False)
                     or bool(parse_info.get("duplicates")))
    return {
        "case_id": report.get("case_id"),
        "generated_at": _now(),
        "audit_status": report.get("audit_status", "unknown"),
        "target_language": target_lang,
        "units_in_source": unit_count,
        "translation_entries": len(parse_info.get("unit_ids", [])) if parse_info.get("unit_ids") else None,
        "parse": {k: v for k, v in parse_info.items() if not k.startswith("_")},
        "metrics": metrics,
        "dimensions": rows,
        "issue_counts": {"error": errors, "warning": warnings,
                         "by_dimension": dict(by_dim), "by_code": dict(codes)},
        "issues": issues,
        "strict_failed": strict_failed,
    }


def _render_summary(summary, out):
    metrics = summary["metrics"]
    out("[audit] case=%s  status=%s  errors=%d  warnings=%d"
        % (summary["case_id"], summary["audit_status"],
           summary["issue_counts"]["error"], summary["issue_counts"]["warning"]))
    out("[audit] %-24s %-6s %s" % ("dimension", "state", "detail"))
    for row in summary["dimensions"]:
        out("[audit] %-24s %-6s %s" % (row["title"], row["status"], row["notes"]))
    out("[audit] coverage %.1f%% (%d/%d) | terms %.1f%% (%d/%d) | entities %.1f%% (%d/%d)"
        % (100.0 * metrics.get("coverage_rate", 0.0), metrics.get("covered_units", 0),
           metrics.get("expected_translatable_units", 0),
           100.0 * metrics.get("term_consistency_rate", 1.0),
           metrics.get("passed_term_checks", 0), metrics.get("total_term_checks", 0),
           100.0 * metrics.get("entity_fidelity_rate", 1.0),
           metrics.get("passed_entity_checks", 0), metrics.get("total_entity_checks", 0)))
    parse = summary["parse"]
    out("[audit] input mode=%s anchors=%s blocks=%s duplicates=%s"
        % (parse.get("mode"), parse.get("anchors"), parse.get("blocks"),
           len(parse.get("duplicates") or [])))
    if summary["issues"]:
        out("[audit] first issues:")
        for issue in summary["issues"][:12]:
            out("        [%-7s] %s %s: %s" % (issue.get("severity"), issue.get("unit_id"),
                                              issue.get("code"), issue.get("message")))
        if len(summary["issues"]) > 12:
            out("        ... %d more (see work dir/audit_summary.json)" % (len(summary["issues"]) - 12))


def _run_audit(work_dir, translation_file, out):
    units_path = os.path.join(work_dir, "source_units.json")
    if not os.path.isfile(units_path):
        _die("source_units.json missing in %s (run extract first)" % work_dir)
    units_data = _read_json(units_path, {}) or {}
    units = units_data.get("units", [])
    case_id = units_data.get("case_id", "unknown_case")
    target_lang = units_data.get("target_language", "zh")

    mapping, info = _load_translation_file(translation_file)
    if info.get("mode") == "flat":
        mapping = _align_flat_blocks(units, info)
        if out is not None:
            out("[audit] no unit anchors found: aligned %d paragraph block(s) in document order"
                % len(mapping))
    info["unit_ids"] = sorted(mapping)
    unknown = [u for u in mapping if u not in {x["unit_id"] for x in units}]
    if unknown:
        info["unknown_units"] = unknown

    _write_translations(work_dir, mapping, case_id)
    _prepare_work(work_dir, out)
    report, _queue = _import_sibling("translation_verifier").verify_translations(
        work_dir, os.path.join(work_dir, "translations.json"))
    extra = (_formula_issues(units, mapping)
             + _numeric_issues(units, mapping)
             + _citation_key_issues(units, mapping)
             + _hygiene_issues(units, mapping, target_lang))
    summary = _build_summary(report, extra, info, len(units), target_lang)
    _write_json(os.path.join(work_dir, "audit_summary.json"), summary)
    return summary, mapping, units, case_id


def cmd_audit(args):
    out = Printer()
    work_dir = os.path.abspath(args.work_dir)
    summary, _mapping, _units, _case = _run_audit(work_dir, args.translation_file, out)
    _render_summary(summary, out)
    if args.source_file:
        fingerprints = _read_json(os.path.join(work_dir, "input_fingerprints.json"), {}) or {}
        recorded = (fingerprints.get("files") or {})
        current = _sha256_file(os.path.abspath(args.source_file))
        if current not in recorded.values():
            out("[audit] WARNING: --source-file does not match any file ingested by extract")
        else:
            out("[audit] --source-file verified against the ingestion fingerprint")
    if summary["strict_failed"]:
        out("[audit] STRICT: hard failure (exit 2) - repair the listed units before packaging")
        out.flush()
        return 2
    out("[audit] STRICT: pass" if args.strict else "[audit] pass (use --strict to fail hard)")
    out.flush()
    return 0


# --------------------------------------------------------------------------------------
# deliverables: extra artifacts
# --------------------------------------------------------------------------------------
def _glossary_rows(work_dir):
    compiled = _read_json(os.path.join(work_dir, "glossary_compiled.json"), {}) or {}
    rows = []
    for term in compiled.get("terms", []):
        rows.append({
            "term_id": term.get("term_id", ""),
            "source_term": term.get("source_term", ""),
            "canonical_target": term.get("canonical_target", ""),
            "aliases": "; ".join(term.get("aliases") or []),
            "forbidden_targets": "; ".join(term.get("forbidden_targets") or []),
            "do_not_translate": "yes" if term.get("do_not_translate") else "no",
            "matched_units": str(term.get("matched_unit_count", 0)),
        })
    return rows


def _write_glossary_table(work_dir, output_dir):
    rows = _glossary_rows(work_dir)
    header = ["term_id", "source_term", "canonical_target", "aliases",
              "forbidden_targets", "do_not_translate", "matched_units"]
    lines = [",".join(header)]
    for row in rows:
        lines.append(",".join('"%s"' % str(row[key]).replace('"', '""') for key in header))
    csv_path = os.path.join(output_dir, "glossary_table.csv")
    with open(csv_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines) + "\n")
    md_lines = ["# Term Table", "",
                "| " + " | ".join(header) + " |",
                "|" + "|".join(["---"] * len(header)) + "|"]
    for row in rows:
        md_lines.append("| " + " | ".join(str(row[key]) for key in header) + " |")
    md_path = os.path.join(output_dir, "glossary_table.md")
    _write_text(md_path, "\n".join(md_lines))
    return [csv_path, md_path]


def _write_provenance(summary, work_dir, output_dir, mapping):
    units = (_read_json(os.path.join(work_dir, "source_units.json"), {}) or {}).get("units", [])
    lines = [
        "# Translation Audit and Provenance",
        "",
        "- Case: `%s`" % summary["case_id"],
        "- Generated: %s" % summary["generated_at"],
        "- Audit status: `%s`" % summary["audit_status"],
        "- Hard failure: `%s`" % ("yes" if summary["strict_failed"] else "no"),
        "",
        "## Dimension Summary",
        "",
        "| Dimension | State | Detail |",
        "|---|---|---|",
    ]
    for row in summary["dimensions"]:
        lines.append("| %s | %s | %s |" % (row["title"], row["status"], row["notes"]))
    lines += ["", "## Unit Provenance", "",
              "| Unit | Pages | Section | Policy | Src chars | Tgt chars | Anchors |",
              "|---|---|---|---|---|---|---|"]
    for unit in units:
        if unit.get("translate_policy") == "scope_excluded":
            continue
        uid = unit["unit_id"]
        span = unit.get("page_span") or [1, 1]
        record = mapping.get(uid, {})
        lines.append("| %s | p.%s-p.%s | %s | %s | %d | %d | %d |" % (
            uid, span[0], span[1], unit.get("section_path", "Main"),
            unit.get("translate_policy", "translate"),
            len(unit.get("source_text", "")), len(record.get("translated_text", "")),
            len(unit.get("evidence_anchors") or [])))
    if summary["issues"]:
        lines += ["", "## Remaining Issues", ""]
        for issue in summary["issues"]:
            lines.append("- `[%s]` %s `%s`: %s" % (issue.get("severity", "?"), issue.get("unit_id", "?"),
                                                   issue.get("code", "?"), issue.get("message", "")))
    path = os.path.join(output_dir, "translation_audit_and_provenance.md")
    _write_text(path, "\n".join(lines))
    return path


def _document_blocks(units, mapping):
    """Return [(kind, title, unit_id, text)] in reading order."""
    blocks = []
    last_section = None
    for unit in units:
        if unit.get("translate_policy") == "scope_excluded":
            continue
        section = unit.get("section_path") or "Main"
        if section != last_section:
            blocks.append(("section", section, None, ""))
            last_section = section
        uid = unit["unit_id"]
        record = mapping.get(uid, {})
        text = (record.get("translated_text") or "").strip()
        policy = unit.get("translate_policy", "translate")
        if not text and policy == "preserve_source":
            text = (unit.get("source_text") or "").strip()
        if not text:
            continue
        kind = "heading" if unit.get("unit_type") in ("title", "heading") else "para"
        blocks.append((kind, unit.get("unit_type", "paragraph"), uid, text))
    return blocks


def _boundary_note(units):
    manual = [u for u in units if u.get("translate_policy") == "manual_review_asset"]
    if not manual:
        return ("Honest boundary: no translatable text was extracted from the supplied material "
                "(no machine-readable text layer, or an empty document); nothing was translated "
                "and no text was invented.")
    pages = []
    for unit in manual:
        span = unit.get("page_span") or [1, 1]
        pages.append("p.%s-p.%s" % (span[0], span[1]))
    return ("Honest boundary: no machine-readable text layer could be extracted from %d asset(s) (%s). "
            "Visual inspection or external high-DPI OCR is required before any translation is produced; "
            "no text was invented." % (len(manual), ", ".join(pages[:8])))


def _write_markdown_document(units, mapping, output_dir, case_id):
    blocks = _document_blocks(units, mapping)
    lines = ["# %s" % case_id, ""]
    if not blocks:
        lines += ["> %s" % _boundary_note(units), ""]
    for kind, _sub, _uid, text in blocks:
        if kind == "section":
            lines += ["", "## %s" % text, ""]
        elif kind == "heading":
            lines += ["", "### %s" % text, ""]
        else:
            lines += [text, ""]
    path = os.path.join(output_dir, "translated_document.md")
    _write_text(path, "\n".join(lines))
    return path


def _write_tex_document(units, mapping, output_dir, case_id, title):
    blocks = _document_blocks(units, mapping)
    head = [
        r"\documentclass[UTF8]{ctexart}",
        r"\usepackage{amsmath,amssymb,graphicx,hyperref}",
        r"\title{%s}" % _tex_escape(title or case_id),
        r"\date{}",
        r"\begin{document}",
        r"\maketitle",
        "",
    ]
    body = []
    if not blocks:
        body.append(r"\noindent " + _tex_escape(_boundary_note(units)))
        body.append("")
    for kind, _sub, _uid, text in blocks:
        if kind == "section":
            body.append(r"\section*{%s}" % _tex_escape(text))
        elif kind == "heading":
            body.append(r"\subsection*{%s}" % _tex_escape(text))
        else:
            body.append(text)
            body.append("")
    tail = [r"\end{document}"]
    path = os.path.join(output_dir, "translated_document.tex")
    _write_text(path, "\n".join(head + body + tail))
    return path


def _tex_escape(text):
    text = str(text or "")
    for old, new in (("\\", r"\textbackslash{}"), ("&", r"\&"), ("%", r"\%"), ("$", r"\$"),
                     ("#", r"\#"), ("_", r"\_"), ("{", r"\{"), ("}", r"\}"),
                     ("~", r"\textasciitilde{}"), ("^", r"\textasciicircum{}")):
        text = text.replace(old, new)
    return text


def _xml_escape(text):
    return (str(text or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _write_docx_document(units, mapping, output_dir, case_id, title):
    """Minimal valid OOXML package built with zipfile only."""
    paragraphs = []
    paragraphs.append(("title", title or case_id))
    blocks = _document_blocks(units, mapping)
    if not blocks:
        paragraphs.append(("p", _boundary_note(units)))
    for kind, _sub, _uid, text in blocks:
        if kind == "section":
            paragraphs.append(("h1", text))
        elif kind == "heading":
            paragraphs.append(("h2", text))
        else:
            for chunk in str(text).split("\n"):
                if chunk.strip():
                    paragraphs.append(("p", chunk.strip()))
    body = []
    for style, text in paragraphs:
        size = {"title": 36, "h1": 30, "h2": 26}.get(style, 22)
        bold = "<w:b/>" if style in ("title", "h1", "h2") else ""
        body.append(
            '<w:p><w:pPr><w:spacing w:after="120"/><w:jc w:val="both"/></w:pPr>'
            '<w:r><w:rPr>%s<w:rFonts w:ascii="Times New Roman" w:eastAsia="Microsoft YaHei"/>'
            '<w:sz w:val="%d"/></w:rPr><w:t xml:space="preserve">%s</w:t></w:r></w:p>'
            % (bold, size, _xml_escape(text)))
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body>%s<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
                '<w:pgMar w:top="1418" w:right="1418" w:bottom="1418" w:left="1418"/></w:sectPr>'
                '</w:body></w:document>' % "".join(body))
    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                     '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '</Relationships>')
    path = os.path.join(output_dir, "translated_document.docx")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, payload in (("[Content_Types].xml", content_types),
                              ("_rels/.rels", rels),
                              ("word/document.xml", document)):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, payload.encode("utf-8"))
    return path


def _png_chunk(kind, payload):
    import binascii

    chunk = kind + payload
    return (struct.pack(">I", len(payload)) + chunk
            + struct.pack(">I", binascii.crc32(chunk) & 0xFFFFFFFF))


def _write_layout_png(path, width, height, line_ratios):
    """Fallback preview: pure-stdlib grayscale page with one bar per text line."""
    raw = bytearray()
    top = int(height * 0.10)
    left = int(width * 0.10)
    max_w = int(width * 0.80)
    for row in range(height):
        raw.append(0)  # filter type 0
        line = bytearray(b"\xff" * width)
        raw.extend(line)
    step = max(8, int(height * 0.030))
    y = top
    for ratio in line_ratios:
        if y >= height - top:
            break
        bar_w = max(8, int(max_w * max(0.08, min(1.0, ratio))))
        for dy in range(max(2, step // 3)):
            if y + dy >= height:
                break
            start = 3 + (y + dy) * (width + 1) + left
            raw[start:start + bar_w] = b"\x33" * bar_w
        y += step
    compressed = zlib.compress(bytes(raw), 9)
    with open(path, "wb") as handle:
        handle.write(b"\x89PNG\r\n\x1a\n")
        handle.write(_png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)))
        handle.write(_png_chunk(b"IDAT", compressed))
        handle.write(_png_chunk(b"IEND", b""))
    return path


def _write_preview_png(units, mapping, output_dir, case_id):
    blocks = _document_blocks(units, mapping)
    text_lines = []
    for kind, _sub, _uid, text in blocks:
        if kind == "section":
            text_lines.append(("h", text))
        elif kind == "heading":
            text_lines.append(("h", text))
        else:
            text_lines.append(("p", text))
    path = os.path.join(output_dir, "preview_page1.png")
    try:
        from PIL import Image, ImageDraw, ImageFont  # lazy, optional

        width, height = 1240, 1754
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        font_path = None
        for candidate in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simsun.ttc",
                          r"C:\Windows\Fonts\simhei.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
            if os.path.exists(candidate):
                font_path = candidate
                break
        body_font = ImageFont.truetype(font_path, 26) if font_path else ImageFont.load_default()
        head_font = ImageFont.truetype(font_path, 32) if font_path else body_font
        margin, y, line_h = 96, 96, 40
        draw.text((margin, y), case_id, fill="black", font=head_font)
        y += line_h * 2
        for kind, text in text_lines:
            font = head_font if kind == "h" else body_font
            if kind == "h":
                y += 10
            for paragraph in str(text).split("\n"):
                chunk = ""
                for char in paragraph:
                    trial = chunk + char
                    if draw.textlength(trial, font=font) > width - 2 * margin:
                        draw.text((margin, y), chunk, fill="black", font=font)
                        y += line_h
                        chunk = char
                        if y > height - margin:
                            image.save(path, "PNG")
                            return path
                    else:
                        chunk = trial
                if chunk:
                    draw.text((margin, y), chunk, fill="black", font=font)
                    y += line_h
                if y > height - margin:
                    image.save(path, "PNG")
                    return path
        image.save(path, "PNG")
        return path
    except Exception:
        ratios = []
        for kind, text in text_lines:
            ratios.append(0.55 if kind == "h" else min(1.0, max(0.15, len(str(text)) / 90.0)))
        return _write_layout_png(path, 1240, 1754, ratios)


def _package_format(name, manifest):
    if name != "auto":
        return name
    dominant = (manifest.get("dominant_format") or "").lower()
    if dominant in ("latex", "tex"):
        return "all"
    return "docx"


# --------------------------------------------------------------------------------------
# package
# --------------------------------------------------------------------------------------
def _finalize_result(result_path, view_dir, mapping=None, dirs=()):
    """Make the delivered result.json contract-typed, self-describing and path-free.

    * echoes the untouched nested ``output_contract`` next to the mapped flat fields;
    * coerces mapped values to the contract's declared JSON types (``sources`` is a dict
      internally while contracts commonly ask for an array);
    * fills a string ``translation`` field with the actual translated text instead of a
      progress pointer, and states the boundary honestly when nothing was translated;
    * rewrites absolute local directories to neutral placeholders.
    """
    if not os.path.isfile(result_path):
        return
    result = _read_json(result_path, {}) or {}
    if not isinstance(result, dict):
        return

    contract = None
    if view_dir:
        case_data = _read_json(os.path.join(view_dir, "case.json"), {}) or {}
        contract = case_data.get("output_contract") if isinstance(case_data, dict) else None

    if contract:
        types = {}
        props = contract.get("properties") if isinstance(contract, dict) else None
        for name, schema in (props or {}).items():
            types[name] = schema.get("type") if isinstance(schema, dict) else schema

        if mapping and types.get("translation") == "string":
            pieces = []
            for value in mapping.values():
                text_value = value if isinstance(value, str) else None
                if text_value is None and isinstance(value, dict):
                    for key in ("translated_text", "text", "target", "translation"):
                        candidate = value.get(key)
                        if isinstance(candidate, str) and candidate.strip():
                            text_value = candidate
                            break
                if isinstance(text_value, str) and text_value.strip():
                    pieces.append(text_value.strip())
            if pieces:
                result["translation"] = "\n\n".join(pieces)

        for name, expected in types.items():
            if name not in result:
                continue
            value = result[name]
            if expected == "string" and not isinstance(value, str):
                result[name] = json.dumps(value, ensure_ascii=False)
            elif expected == "array" and not isinstance(value, list):
                result[name] = [value] if value not in (None, "") else []
            elif expected == "object" and not isinstance(value, dict):
                result[name] = {"value": value}

        if types.get("translation") == "string" and not str(result.get("translation") or "").strip():
            result["translation"] = (
                "No translatable text was extracted from the supplied material; "
                "see translated_document.md for the explicit boundary note.")
        result["output_contract"] = contract

        if mapping is not None and not any(
                (isinstance(v, str) and v.strip())
                or (isinstance(v, dict) and any(isinstance(v.get(k), str) and v.get(k).strip()
                                                for k in ("translated_text", "text", "target", "translation")))
                for v in mapping.values()):
            unc = result.setdefault("uncertainty", [])
            if not any(isinstance(u, dict) and u.get("category") == "no_translatable_text" for u in unc):
                unc.append({
                    "unit_id": "GLOBAL",
                    "page_span": [1, 1],
                    "category": "no_translatable_text",
                    "reason": "No machine-readable text layer was found in the supplied material.",
                    "recommended_action": ("Provide a text-based copy, or run external high-DPI OCR "
                                           "and ingest the resulting text."),
                })

    text = json.dumps(result, ensure_ascii=False, indent=2)
    for path, alias in dirs:
        if not path:
            continue
        absolute = os.path.abspath(path)
        for variant in (absolute, absolute.replace("\\", "/"), json.dumps(absolute)[1:-1]):
            text = text.replace(variant, alias)
    try:
        result = json.loads(text)
    except ValueError:
        pass
    _write_json(result_path, result)


def _amend_result_json(result_path, status, notes, formats, artifacts, summary):
    result = _read_json(result_path, {}) or {}
    if summary["issue_counts"]["error"] > 0 and result.get("status") == "success":
        result["status"] = "partial_with_warnings"
        result.setdefault("uncertainty", []).append({
            "unit_id": "GLOBAL",
            "page_span": [1, 1],
            "category": "unresolved_audit_error",
            "reason": "%d audit error(s) remain after packaging." % summary["issue_counts"]["error"],
            "recommended_action": "Repair the flagged units and re-run package.",
        })
    if notes:
        result["notes"] = notes
    result["deliverable_formats"] = formats
    result["audit_dimensions"] = [
        {"dimension": row["key"], "title": row["title"], "status": row["status"], "detail": row["notes"]}
        for row in summary["dimensions"]
    ]
    existing = [a for a in (result.get("artifacts") or []) if isinstance(a, str)]
    for artifact in artifacts:
        if artifact not in existing:
            existing.append(artifact)
    result["artifacts"] = existing
    result["status"] = status
    _write_json(result_path, result)
    return result


def cmd_package(args):
    out = Printer()
    work_dir = os.path.abspath(args.work_dir)
    output_dir = os.path.abspath(args.output_dir)
    _ensure_dir(output_dir)

    summary, mapping, units, case_id = _run_audit(work_dir, args.translation_file, out)
    manifest = _read_json(os.path.join(work_dir, "ingest_manifest.json"), {}) or {}
    input_dir = args.case_json and os.path.dirname(os.path.abspath(args.case_json)) or manifest.get("input_dir")
    view_dir = _prepare_input_view(input_dir, args.case_json, work_dir) if input_dir else None

    renderer = _import_sibling("render_deliverables")
    rendered = renderer.render_deliverables(work_dir, output_dir, input_dir=view_dir, is_final=True)

    new_artifacts = []
    for path in _write_glossary_table(work_dir, output_dir):
        new_artifacts.append(os.path.basename(path))
    new_artifacts.append(os.path.basename(_write_provenance(summary, work_dir, output_dir, mapping)))
    new_artifacts.append(os.path.basename(_write_markdown_document(units, mapping, output_dir, case_id)))

    fmt = _package_format(args.format, manifest)
    formats = ["md"]
    if fmt in ("all", "tex"):
        new_artifacts.append(os.path.basename(
            _write_tex_document(units, mapping, output_dir, case_id, args.title)))
        formats.append("tex")
    if fmt in ("all", "docx"):
        new_artifacts.append(os.path.basename(
            _write_docx_document(units, mapping, output_dir, case_id, args.title)))
        formats.append("docx")
    if fmt in ("all", "docx", "md"):
        new_artifacts.append(os.path.basename(
            _write_preview_png(units, mapping, output_dir, case_id)))
        formats.append("png")

    result_path = os.path.join(output_dir, "result.json")
    final_status = rendered.get("status", "partial")
    if summary["issue_counts"]["error"] > 0 and final_status == "success":
        final_status = "partial_with_warnings"
    _amend_result_json(result_path, final_status, args.notes, formats, new_artifacts, summary)
    _finalize_result(result_path, view_dir, mapping=mapping,
                     dirs=[(output_dir, "output/"), (work_dir, "work/"), (view_dir, "input/")])

    validator = _import_sibling("validate_output")
    ok, report = validator.validate_output(output_dir, input_dir=view_dir, strict=False)
    _write_json(os.path.join(work_dir, "validation_report.json"), {
        "generated_at": _now(), "valid": ok, "report": report})

    total = 0
    out("[package] case_id       : %s" % case_id)
    out("[package] status        : %s (audit %s, %d errors, %d warnings)"
        % (final_status, summary["audit_status"],
           summary["issue_counts"]["error"], summary["issue_counts"]["warning"]))
    out("[package] formats       : %s" % ", ".join(formats))
    for path in sorted(os.listdir(output_dir)):
        full = os.path.join(output_dir, path)
        if os.path.isfile(full):
            size = os.path.getsize(full)
            total += size
            out("[package]   %-46s %s" % (path, _human_bytes(size)))
    out("[package] total         : %d file(s), %s" % (len(os.listdir(output_dir)), _human_bytes(total)))
    out("[package] validation    : %s" % ("PASS" if ok else "FAIL (%d error(s))" % report.get("error_count", 0)))
    if not ok:
        for error in report.get("errors", [])[:10]:
            out("[package]   [%s] %s" % (error.get("code"), error.get("message")))
        out.flush()
        return 3
    out.flush()
    return 0


# --------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------
def build_parser():
    parser = argparse.ArgumentParser(
        prog="translate_pipeline.py",
        description="Unified 4-command CLI for faithful academic literature translation (v%s)." % VERSION,
    )
    parser.add_argument("--version", action="version", version="translate_pipeline " + VERSION)
    sub = parser.add_subparsers(dest="command")

    p_extract = sub.add_parser("extract", help="ingest source material into work dir")
    p_extract.add_argument("--input-dir", required=True, help="directory with the case material (case.json/task.md/paper)")
    p_extract.add_argument("--work-dir", required=True, help="working directory for intermediate artifacts")
    p_extract.add_argument("--output-dir", default=None, help="optional: write an honest partial result.json early")
    p_extract.add_argument("--case-json", default=None, help="optional case.json with the output contract")
    p_extract.add_argument("--source-file", default=None, help="optional single source file to ingest")
    p_extract.add_argument("--max-batch-words", type=int, default=1600, help="batch word budget")
    p_extract.add_argument("--max-batch-units", type=int, default=25, help="batch unit budget")
    p_extract.set_defaults(func=cmd_extract)

    p_glossary = sub.add_parser("glossary", help="mine and lock the domain glossary")
    p_glossary.add_argument("--work-dir", required=True, help="working directory created by extract")
    p_glossary.add_argument("--glossary-file", default=None, help="optional user/benchmark glossary (json/csv/md)")
    p_glossary.add_argument("--source-lang", default="auto", help="source language (default: auto)")
    p_glossary.add_argument("--target-lang", default="zh", help="target language (default: zh)")
    p_glossary.add_argument("--max-terms", type=int, default=60, help="maximum mined terms")
    p_glossary.set_defaults(func=cmd_glossary)

    p_audit = sub.add_parser("audit", help="deterministic 5-dimension audit of a translation")
    p_audit.add_argument("--work-dir", required=True, help="working directory created by extract")
    p_audit.add_argument("--translation-file", required=True, help="markdown/tex/json translation to audit")
    p_audit.add_argument("--source-file", default=None, help="optional source file to cross-check")
    p_audit.add_argument("--glossary-file", default=None, help="optional glossary to (re)compile before audit")
    p_audit.add_argument("--strict", action="store_true", help="exit with code 2 on any hard failure")
    p_audit.set_defaults(func=cmd_audit)

    p_package = sub.add_parser("package", help="render final deliverables into output dir")
    p_package.add_argument("--work-dir", required=True, help="working directory created by extract")
    p_package.add_argument("--translation-file", required=True, help="final markdown/tex/json translation")
    p_package.add_argument("--output-dir", required=True, help="directory for the deliverables")
    p_package.add_argument("--case-json", default=None, help="optional case.json with the output contract")
    p_package.add_argument("--format", default="auto", choices=["auto", "md", "tex", "docx", "all"],
                           help="deliverable formats (auto = md + docx + preview PNG)")
    p_package.add_argument("--notes", default=None, help="optional note recorded in result.json")
    p_package.add_argument("--title", default=None, help="optional document title")
    p_package.set_defaults(func=cmd_package)

    return parser


def main(argv=None):
    _setup_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    if args.command in ("audit", "package") and getattr(args, "glossary_file", None):
        _prepare_locked_glossary(args)
    try:
        return args.func(args)
    except SystemExit:
        raise
    except Exception as exc:
        import traceback

        traceback.print_exc()
        sys.stderr.write("[translate_pipeline] FAILED: %s\n" % exc)
        return 1


def _prepare_locked_glossary(args):
    """Fold a user glossary into glossary_locked.json before auditing/packaging."""
    work_dir = os.path.abspath(args.work_dir)
    locked_path = os.path.join(work_dir, "glossary_locked.json")
    locked = _read_json(locked_path, {}) or {"terms": []}
    existing = {str(t.get("source_term", "")).lower(): t for t in locked.get("terms", [])}
    for pair in _load_user_glossary(os.path.abspath(args.glossary_file)):
        key = pair["source_term"].lower()
        if key in existing:
            existing[key]["canonical_target"] = pair["canonical_target"] or existing[key].get("canonical_target", "")
            existing[key]["status"] = "locked"
            continue
        locked.setdefault("terms", []).append({
            "term_id": "T%03d" % (len(locked["terms"]) + 1),
            "source_term": pair["source_term"],
            "canonical_target": pair["canonical_target"],
            "aliases": pair["aliases"],
            "allowed_target_variants": [],
            "forbidden_targets": pair["forbidden_targets"],
            "do_not_translate": pair["do_not_translate"],
            "status": "locked",
            "frequency": 0,
            "unit_spread": 0,
            "rationale": pair["rationale"],
        })
    _write_json(locked_path, locked)


if __name__ == "__main__":
    raise SystemExit(main())