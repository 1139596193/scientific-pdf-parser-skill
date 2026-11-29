#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
prose_auditor.py - 6-Dimension Deterministic Introduction & Related Work Auditor.
Dimensions:
  1. CARS Intro Skeleton & Anti-Cliché Detection
  2. Related Work Taxonomy & Anti-Laundry-List Synthesis Check
  3. Research Gap Causal Closure & Explicit Literature Conflict Disclosure
  4. Contribution-Experiment Alignment, Numeric/Polarity Check, Anti-Fabrication & Epistemic Guard
  5. 5-Element Citation Coverage, Bidirectional Closure & 27-Publisher DOI Prefix Anti-Fake Check
  6. Target Language Consistency & Dual-Track Severity Stratification (actionable vs advisory)
Top-level imports are strictly restricted to Python standard library + local stdlib modules.
"""

import argparse
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RESOURCES_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "resources"))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import evidence_matrix

CJK_RE = re.compile(r"[\u4e00-\u9fff]")

DOI_SYNTAX_RE = re.compile(r"^10\.\d{4,9}/[-._;()/:a-zA-Z0-9]+$")

# 27 major scholarly publisher DOI prefixes (ported from citation_auditor.py)
DOI_PUBLISHER_PREFIXES = {
    "10.1038": {"publisher": "Nature / Springer Nature", "keywords": ["nature", "scientific reports", "nature communications", "nature machine intelligence"]},
    "10.1109": {"publisher": "IEEE", "keywords": ["ieee", "transactions on"]},
    "10.1145": {"publisher": "ACM", "keywords": ["acm", "sigmod", "siggraph", "chi ", "communications of the acm"]},
    "10.1016": {"publisher": "Elsevier", "keywords": ["elsevier", "cell ", "lancet", "sciencedirect", "artificial intelligence"]},
    "10.1007": {"publisher": "Springer", "keywords": ["springer", "lecture notes in computer science", "lncs"]},
    "10.1126": {"publisher": "AAAS / Science", "keywords": ["science", "science advances", "science robotics"]},
    "10.1021": {"publisher": "ACS", "keywords": ["acs ", "journal of the american chemical society", "jacs", "analytical chemistry"]},
    "10.1039": {"publisher": "RSC", "keywords": ["royal society of chemistry", "rsc", "chemical communications"]},
    "10.1002": {"publisher": "Wiley", "keywords": ["wiley", "advanced materials", "angewandte chemie"]},
    "10.1093": {"publisher": "Oxford University Press", "keywords": ["oxford", "bioinformatics", "nucleic acids research"]},
    "10.1017": {"publisher": "Cambridge University Press", "keywords": ["cambridge", "journal of fluid mechanics"]},
    "10.1080": {"publisher": "Taylor & Francis", "keywords": ["taylor & francis", "taylor and francis"]},
    "10.1371": {"publisher": "PLOS", "keywords": ["plos one", "plos biology", "plos computational biology", "plos"]},
    "10.3389": {"publisher": "Frontiers", "keywords": ["frontiers in"]},
    "10.3390": {"publisher": "MDPI", "keywords": ["mdpi", "sensors", "molecules", "applied sciences"]},
    "10.48550": {"publisher": "arXiv", "keywords": ["arxiv"]},
    "10.1103": {"publisher": "APS", "keywords": ["physical review", "phys. rev."]},
    "10.1063": {"publisher": "AIP", "keywords": ["aip", "journal of chemical physics", "applied physics letters"]},
    "10.1088": {"publisher": "IOP", "keywords": ["iop", "journal of physics"]},
    "10.1073": {"publisher": "PNAS", "keywords": ["pnas", "proceedings of the national academy of sciences"]},
    "10.1097": {"publisher": "Wolters Kluwer", "keywords": ["wolters kluwer", "lippincott"]},
    "10.1177": {"publisher": "SAGE", "keywords": ["sage", "international journal of robotics research"]},
    "10.1056": {"publisher": "NEJM", "keywords": ["new england journal of medicine", "nejm"]},
    "10.1136": {"publisher": "BMJ", "keywords": ["bmj", "british medical journal"]},
    "10.1360": {"publisher": "Science China / 中国科学", "keywords": ["中国科学", "science china"]},
    "10.11897": {"publisher": "计算机学报", "keywords": ["计算机学报", "chinese journal of computers"]},
    "10.13328": {"publisher": "软件学报", "keywords": ["软件学报", "journal of software"]},
}

_EXCLUSIVE_VENUE_OWNER = [
    (re.compile(r"^nature(?:\s+[a-z]+)?$", re.I), {"10.1038", "10.1007"}, "Nature / Springer Nature"),
    (re.compile(r"\bieee\s+trans|\bieee\s+access|\bieee\b", re.I), {"10.1109"}, "IEEE"),
    (re.compile(r"\bacm\s+trans|\bcommunications of the acm\b|\bsigmod\b|\bsigkdd\b", re.I), {"10.1145"}, "ACM"),
    (re.compile(r"^science$|^science\s+(?:advances|robotics|immunology)$", re.I), {"10.1126"}, "AAAS / Science"),
    (re.compile(r"\bplos\s+(?:one|biology|genetics|medicine|computational biology)\b", re.I), {"10.1371"}, "PLOS"),
    (re.compile(r"\bfrontiers\s+in\b", re.I), {"10.3389"}, "Frontiers"),
    (re.compile(r"\bnew england journal of medicine\b|\bnejm\b", re.I), {"10.1056"}, "NEJM"),
    (re.compile(r"\bpnas\b|\bproceedings of the national academy of sciences\b", re.I), {"10.1073"}, "PNAS"),
    (re.compile(r"^计算机学报$"), {"10.11897"}, "计算机学报"),
    (re.compile(r"^软件学报$"), {"10.13328"}, "软件学报"),
    (re.compile(r"\bphysical review\b", re.I), {"10.1103"}, "APS"),
    (re.compile(r"\barxiv\b", re.I), {"10.48550"}, "arXiv"),
]

_CITE_PLACEHOLDER_BLK_RE = re.compile(r"\[(@[A-Za-z0-9_:\-]+(?:\s*[;,]\s*@[A-Za-z0-9_:\-]+)*)\]")
_LATEX_CITE_BLK_RE = re.compile(r"\\(?:cite[tp]?|textcite|parencite|autocite)\*?(?:\[[^\]]*\])*\{([^}]+)\}")
_NUM_CITE_BLK_RE = re.compile(r"\[\s*(\d+(?:\s*(?:[-–—]{1,3}|,|;)\s*\d+)*)\s*\]")
_AY_CITE_RE = re.compile(
    r"\(([A-Z][A-Za-z'\-]+(?:\s+et\s+al\.?|\s+(?:and|&)\s+[A-Z][A-Za-z'\-]+)?|[\u4e00-\u9fff]{2,4}等?),\s*((?:19|20)\d{2}[a-z]?)\)"
)

_BOUNDARY_CITE_MARKER_RE = re.compile(r"\[(?:NEED_CITATION|AUTHOR_JUDGMENT)\]")
_CONFLICT_CUE_RE = re.compile(
    r"(?:冲突|矛盾|不一致|分歧|相反|争议|不同结论|conflict|contradict|inconsistent|diverg|disagree|contrary|whereas|however|on the other hand|\[SOURCE_CONFLICT\])",
    re.I,
)

_POS_POLARITY_RE = re.compile(
    r"(?:提升|提高|增长|上升|优于|显著改善|改善|增强|加快|突破|increase[ds]?|improv(?:e[ds]?|ing)|higher|outperform(?:s|ed|ing)?|boost(?:s|ed)?|gain(?:s|ed)?|exceed(?:s|ed)?)",
    re.I,
)
_NEG_POLARITY_RE = re.compile(
    r"(?:下降|降低|减少|恶化|劣于|减弱|衰退|变慢|开销减小|decrease[ds]?|reduc(?:e[ds]?|ing)|lower|degrad(?:e[ds]?|ing)|drop(?:s|ped)?|declin(?:e[ds]?|ing)|worse)",
    re.I,
)

_STRUCTURAL_REF_RE = re.compile(
    r"(?:\b(?:Fig(?:ure)?s?\.?|Tables?|Tabs?\.?|Sections?|Secs?\.?|Eq(?:uation)?s?\.?|Ref(?:erence)?s?\.?|Theorems?|Lemmas?|Algorithms?|Algs?\.?|Appendices|Appendix)\s*[A-Za-z]?\d+(?:\.\d+)*|"
    r"(?:图|表|节|式|公式|定理|引理|算法|文献)\s*\d+(?:\.\d+)*)",
    re.I,
)
_PRECISE_METRIC_RE = re.compile(
    r"(?:"
    r"(?<![A-Za-z0-9_])(?:[pPrR]|AUC|F1|BLEU|ROUGE|RMSE|MAE|MSE|Acc(?:uracy)?|Fidelity|Latency|Throughput|IC50|EC50|OR|HR)\s*[=:≈<>≤≥]\s*[-+]?\d+(?:\.\d+)?(?:\s*(?:%|(?:nM|μM|uM|mM)(?![A-Za-z])))?"
    r"|[-+]?\d+(?:\.\d+)?\s*(?:%|‰|×|倍|个百分点|次循环|°C|(?:percent|x|fold|mAh(?:\s*/\s*g|\s*g\^\{?-?1\}?|\s*·\s*g\^\{?-?1\}?)?|Wh/kg|mW/cm\^?2|cycles?|nM|μM|uM|mM|mol/L|pg/mL|ng/mL|bp|kb|Mb|ms|s|min|h|m|km|mg|g|kg|dB|GB|MB|KB|mV|V|K|A)(?![A-Za-z]))"
    r")",
    re.I,
)

_SUMMARY_OPENER_PATTERNS = [
    re.compile(
        r"^(?:[A-Z][A-Za-z'\-]+(?:\s+et\s+al\.?)?\s*(?:\((?:19|20)\d{2}[a-z]?\)|\[(?:@[A-Za-z0-9_:\-]+|\d+)\])\s*(?:proposed|presented|introduced|studied|investigated|developed|showed|demonstrated|explored|designed|formulated))",
        re.I,
    ),
    re.compile(
        r"^(?:\[(?:\d+|@[A-Za-z0-9_:\-]+)\]\s*(?:提出|研究|设计|采用|构建|给出|探讨|分析|表明|开发)了?)"
    ),
    re.compile(
        r"^(?:[\u4e00-\u9fff]{2,4}(?:等)?(?:\((?:19|20)\d{2}[a-z]?\)|\[(?:\d+|@[A-Za-z0-9_:\-]+)\])?\s*(?:提出|研究|设计|采用|构建|给出|探讨|分析|开发)了)"
    ),
    re.compile(
        r"^(?:In\s+(?:19|20)\d{2},?\s+[A-Z][A-Za-z'\-]+|(?:\d{4})\s*年[，,]\s*[\u4e00-\u9fff]{2,4})",
        re.I,
    ),
]

_CARS_MOVES = (
    "background_problem",
    "related_work_transition",
    "research_gap",
    "core_motivation_and_contributions",
)

_PROOF_ANCHOR_RE = re.compile(r"\b(?:theorem|lemma|proposition|corollary|proof)\b|定理|引理|命题|推论|严格证明", re.I)


def _load_rubrics() -> dict:
    p = os.path.join(RESOURCES_DIR, "writing_rubrics.json")
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _extract_doi_prefix(doi: str) -> str:
    m = re.match(r"^(10\.\d{4,9})/", (doi or "").strip())
    return m.group(1) if m else ""


def _check_doi_publisher_consistency(rec: dict) -> dict:
    doi = str(rec.get("doi") or "").strip().lower()
    if not doi:
        return {"status": "no_doi", "detail": ""}
    if not DOI_SYNTAX_RE.match(doi):
        return {"status": "invalid_doi_syntax", "detail": f"Malformed DOI syntax: '{doi}'."}
    prefix = _extract_doi_prefix(doi)
    prefix_info = DOI_PUBLISHER_PREFIXES.get(prefix)
    venue = str(rec.get("venue") or "").strip()
    publisher = str(rec.get("publisher") or "").strip()

    for v_pat, allowed_prefixes, owner_name in _EXCLUSIVE_VENUE_OWNER:
        if venue and v_pat.search(venue):
            if prefix not in allowed_prefixes:
                p_name = prefix_info["publisher"] if prefix_info else f"prefix {prefix}"
                return {
                    "status": "doi_publisher_mismatch",
                    "detail": f"Venue '{venue}' belongs to {owner_name} (expected {sorted(allowed_prefixes)}), but DOI '{doi}' has prefix {prefix} ({p_name}).",
                }

    if publisher and prefix_info:
        pub_low = publisher.lower()
        for other_pref, other_info in DOI_PUBLISHER_PREFIXES.items():
            if other_pref != prefix and other_info["publisher"].lower() == pub_low:
                return {
                    "status": "doi_publisher_mismatch",
                    "detail": f"Publisher '{publisher}' conflicts with DOI prefix {prefix} ({prefix_info['publisher']}).",
                }

    return {"status": "ok", "detail": ""}


def _get_block_text(obj) -> str:
    if obj is None:
        return ""
    if isinstance(obj, str):
        return obj.strip()
    if isinstance(obj, dict):
        return str(obj.get("text") or "").strip()
    return str(obj).strip()


def _collect_prose_segments(draft_state: dict) -> dict:
    """Normalize draft_state (or draft_sections) into structured text views."""
    ds = draft_state.get("draft_sections") if isinstance(draft_state.get("draft_sections"), dict) else draft_state
    intro = ds.get("introduction") if isinstance(ds.get("introduction"), dict) else {}
    rw = ds.get("related_work") if isinstance(ds.get("related_work"), dict) else {}

    intro_moves = {}
    for mv in _CARS_MOVES:
        intro_moves[mv] = _get_block_text(intro.get(mv) if mv in intro else ds.get(mv))

    rw_overview = _get_block_text(rw.get("overview"))
    rw_routes = []
    raw_routes = rw.get("routes")
    if isinstance(raw_routes, list):
        for r in raw_routes:
            if isinstance(r, dict):
                rw_routes.append({
                    "route_id": str(r.get("route_id") or "").strip(),
                    "heading": str(r.get("heading") or "").strip(),
                    "text": _get_block_text(r),
                })
    elif isinstance(raw_routes, dict):
        for rk, rv in raw_routes.items():
            rw_routes.append({
                "route_id": str(rk),
                "heading": str(rv.get("heading") or rk) if isinstance(rv, dict) else str(rk),
                "text": _get_block_text(rv),
            })

    rw_closing = _get_block_text(rw.get("closing_synthesis") or ds.get("closing_synthesis"))
    rw_all_parts = [p for p in ([rw_overview] + [r["text"] for r in rw_routes] + [rw_closing]) if p]
    intro_all_parts = [intro_moves[m] for m in _CARS_MOVES if intro_moves[m]]
    all_prose = "\n\n".join(intro_all_parts + rw_all_parts)

    return {
        "title": str(ds.get("title") or draft_state.get("title") or "").strip(),
        "intro_moves": intro_moves,
        "rw_overview": rw_overview,
        "rw_routes": rw_routes,
        "rw_closing": rw_closing,
        "rw_text": "\n\n".join(rw_all_parts),
        "intro_text": "\n\n".join(intro_all_parts),
        "all_prose": all_prose,
    }


def _extract_citations_from_text(text: str) -> dict:
    keys = []
    nums = []
    author_years = []
    if not text:
        return {"keys": [], "nums": [], "author_years": []}

    for m in _CITE_PLACEHOLDER_BLK_RE.finditer(text):
        for part in re.split(r"[;,]", m.group(1)):
            ck = part.strip().lstrip("@").strip()
            if ck and ck not in keys:
                keys.append(ck)

    for m in _LATEX_CITE_BLK_RE.finditer(text):
        for part in m.group(1).split(","):
            ck = part.strip()
            if ck and ck not in keys:
                keys.append(ck)

    for m in _NUM_CITE_BLK_RE.finditer(text):
        spec = m.group(1)
        for part in re.split(r"[,;]", spec):
            part = part.strip()
            rm = re.match(r"^(\d+)\s*[-–—]{1,3}\s*(\d+)$", part)
            if rm:
                a, b = int(rm.group(1)), int(rm.group(2))
                if 0 < b - a <= 50:
                    for n in range(a, b + 1):
                        if n not in nums:
                            nums.append(n)
            elif part.isdigit():
                n = int(part)
                if n not in nums:
                    nums.append(n)

    for m in _AY_CITE_RE.finditer(text):
        au = m.group(1).strip()
        yr = m.group(2).strip()
        author_years.append((au, yr))

    return {"keys": keys, "nums": nums, "author_years": author_years}


def _detect_polarity(text: str) -> int:
    pos = bool(_POS_POLARITY_RE.search(text or ""))
    neg = bool(_NEG_POLARITY_RE.search(text or ""))
    if pos and not neg:
        return 1
    if neg and not pos:
        return -1
    return 0


def _extract_metric_numbers(text: str) -> list[tuple[str, float, str]]:
    """Return [(raw_token, float_val, unit_lower)] excluding inline citation brackets."""
    cleaned = _CITE_PLACEHOLDER_BLK_RE.sub(" ", text or "")
    cleaned = _LATEX_CITE_BLK_RE.sub(" ", cleaned)
    cleaned = _NUM_CITE_BLK_RE.sub(" ", cleaned)
    cleaned = _STRUCTURAL_REF_RE.sub(" ", cleaned)
    out = []
    for m in _PRECISE_METRIC_RE.finditer(cleaned):
        raw = m.group(0).strip()
        cmp_m = re.search(r"[=:≈<>≤≥]\s*([-+]?\d+(?:\.\d+)?)", raw)
        nm = cmp_m if cmp_m else re.search(r"([-+]?\d+(?:\.\d+)?)", raw)
        if not nm:
            continue
        val = float(nm.group(1))
        unit = raw[nm.end():].strip().lower()
        if not unit:
            pref = raw[:nm.start()].strip().lower()
            unit = pref.rstrip("=:≈<>≤≥ ")
        out.append((raw, val, unit))
    return out


def _numbers_match(v1: float, v2: float, tol: float = 1e-3) -> bool:
    if abs(v1 - v2) <= max(tol, 0.01 * max(abs(v1), abs(v2))):
        return True
    # Also match signed vs absolute percentage magnitude when polarity is checked separately
    if abs(abs(v1) - abs(v2)) <= max(tol, 0.01 * max(abs(v1), abs(v2))):
        return True
    return False


def _audit_dim1_cars_and_cliche(prose: dict, rubrics: dict) -> list[dict]:
    issues = []
    moves = prose["intro_moves"]
    for mv in _CARS_MOVES:
        if len(moves.get(mv, "")) < 10:
            issues.append({
                "dimension": "dim1_cars_and_cliche",
                "severity": "actionable_high",
                "code": "missing_cars_move",
                "target_id": mv,
                "detail": f"Introduction is missing required CARS move '{mv}' (or text < 10 chars).",
            })

    cliche_cfg = rubrics.get("cliche_patterns") or {}
    all_cliches = list(cliche_cfg.get("zh") or []) + list(cliche_cfg.get("en") or [])
    if not all_cliches:
        all_cliches = [
            {"id": "ZH_CLICHE_WIDESPREAD_ATTENTION", "pattern": r"近年来.{0,30}(?:受到了?|引起了?).{0,10}(?:广泛关注|高度重视)", "suggestion": "改为直接切入具体科学瓶颈。"},
            {"id": "ZH_CLICHE_RAPID_DEV", "pattern": r"随着.{1,30}的(?:快速|飞速|迅猛)发展", "suggestion": "删除空转时间状语。"},
            {"id": "ZH_CLICHE_WELL_KNOWN", "pattern": r"众所周知|显而易见|毋庸置疑", "suggestion": "改为引用文献支撑。"},
            {"id": "EN_CLICHE_WIDESPREAD_ATTENTION", "pattern": r"(?:has|have)\s+(?:attracted|received)\s+(?:widespread|increasing)\s+attention\s+in\s+recent\s+years", "suggestion": "Lead with the concrete bottleneck."},
            {"id": "EN_CLICHE_RAPID_DEV", "pattern": r"with\s+the\s+(?:rapid|fast)\s+(?:development|growth)\s+of", "suggestion": "State technical setting directly."},
            {"id": "EN_CLICHE_WELL_KNOWN", "pattern": r"it\s+is\s+(?:well\s+known|widely\s+acknowledged)\s+that", "suggestion": "Cite primary evidence."},
        ]

    for c_item in all_cliches:
        pat = re.compile(c_item["pattern"], re.I)
        m = pat.search(prose["all_prose"])
        if m:
            issues.append({
                "dimension": "dim1_cars_and_cliche",
                "severity": "actionable_high",
                "code": "empty_cliche_detected",
                "target_id": c_item.get("id", "cliche"),
                "matched_text": m.group(0),
                "suggestion": c_item.get("suggestion", "Replace boilerplate with concrete problem formulation."),
                "detail": f"Detected empty cliché '{m.group(0)}'. {c_item.get('suggestion', '')}",
            })
    return issues


_ABBREV_DOT_RE = re.compile(r"\b(?:et\s+al|Fig|Figs|Tab|Tabs|Eq|Eqs|Sec|Secs|Dr|Prof|Vol|No|pp|vs|e\.g|i\.e|etc)\.", re.I)


def _split_sentences_safe(para: str) -> list[str]:
    """Split paragraph into sentences without breaking on academic abbreviations like 'et al.'."""
    if not para:
        return []
    masked = _ABBREV_DOT_RE.sub(lambda m: m.group(0)[:-1] + "@@DOT@@", para)
    parts = re.split(r"(?<=[.?!。！？])\s+|(?<=[。！？])", masked)
    return [p.replace("@@DOT@@", ".").strip() for p in parts if len(p.strip()) >= 8]


def _audit_dim2_taxonomy_and_laundry_list(prose: dict, evidence_state: dict, rubrics: dict) -> list[dict]:
    issues = []
    routes = evidence_state.get("taxonomy_routes") or []
    cards = evidence_state.get("evidence_cards") or []
    cited_all = _extract_citations_from_text(prose["all_prose"])
    n_refs = max(len(cards), len(cited_all["keys"]), len(cited_all["nums"]))

    if len(routes) < 2:
        if n_refs >= 4:
            issues.append({
                "dimension": "dim2_taxonomy_and_synthesis",
                "severity": "actionable_high",
                "code": "flat_related_work_no_taxonomy",
                "target_id": "taxonomy_routes",
                "detail": f"Corpus has {n_refs} references (>= 4) but only {len(routes)} TaxonomyRoute (< 2). Group related work into >= 2 comparative routes.",
            })
        elif n_refs >= 1:
            issues.append({
                "dimension": "dim2_taxonomy_and_synthesis",
                "severity": "advisory_medium",
                "code": "flat_related_work_no_taxonomy",
                "target_id": "taxonomy_routes",
                "detail": f"Small corpus ({n_refs} references < 4) has {len(routes)} TaxonomyRoute (< 2); consider thematic grouping if scope permits.",
            })

    # Anti-laundry-list detector over related_work paragraphs
    ll_rules = rubrics.get("laundry_list_rules") or {}
    conn_cfg = ll_rules.get("contrast_synthesis_connectors") or {}
    connectors = [c.lower() for c in (list(conn_cfg.get("zh") or []) + list(conn_cfg.get("en") or []))]
    if not connectors:
        connectors = ["相比之下", "然而", "区别于", "共同局限于", "in contrast", "unlike", "whereas", "nevertheless", "collectively suffer from", "while both", "however"]

    rw_paras = [p.strip() for p in re.split(r"\n+", prose["rw_text"]) if p.strip()]
    for p_idx, para in enumerate(rw_paras, 1):
        sents = _split_sentences_safe(para)
        consec = 0
        max_consec = 0
        for sent in sents:
            s_low = sent.lower()
            has_conn = any(c in s_low for c in connectors)
            is_opener = any(pat.match(sent) for pat in _SUMMARY_OPENER_PATTERNS)
            if is_opener and not has_conn:
                consec += 1
                max_consec = max(max_consec, consec)
            elif has_conn:
                consec = 0
            else:
                consec = 0
        if max_consec >= 3:
            issues.append({
                "dimension": "dim2_taxonomy_and_synthesis",
                "severity": "actionable_high",
                "code": "related_work_laundry_list",
                "target_id": f"rw_para_{p_idx}",
                "detail": f"Related work paragraph #{p_idx} contains {max_consec} consecutive single-paper summary openers without comparative/synthesis connectors.",
            })

    return issues


def _audit_dim3_gap_and_conflicts(prose: dict, evidence_state: dict, ingest_report: dict) -> list[dict]:
    issues = []
    mat_res = evidence_matrix.validate_evidence_matrix(evidence_state, ingest_report)
    for it in mat_res.get("issues") or []:
        issues.append({
            "dimension": "dim3_gap_and_conflicts",
            "severity": it["severity"],
            "code": it["code"],
            "target_id": it.get("target_id", ""),
            "detail": it.get("detail", ""),
        })

    # Prose citation closure for non-author_judgment gaps
    card_map = {c.get("card_id"): c for c in (evidence_state.get("evidence_cards") or []) if c.get("card_id")}
    gap_and_rw_text = (prose["intro_moves"].get("research_gap", "") + "\n" + prose["rw_text"]).lower()
    cited_gap_rw = _extract_citations_from_text(prose["intro_moves"].get("research_gap", "") + "\n" + prose["rw_text"])
    cited_keys_low = {k.lower() for k in cited_gap_rw["keys"]}

    for g in (evidence_state.get("gap_items") or []):
        if g.get("derivation_type") == "author_judgment":
            continue
        for cid in (g.get("supporting_card_ids") or []):
            card = card_map.get(cid)
            if not card:
                continue
            ck = (card.get("cite_key") or "").strip()
            if ck and ck.lower() not in cited_keys_low and ck.lower() not in gap_and_rw_text:
                issues.append({
                    "dimension": "dim3_gap_and_conflicts",
                    "severity": "actionable_high",
                    "code": "gap_evidence_not_cited_in_prose",
                    "target_id": g.get("gap_id", ""),
                    "detail": f"GapItem '{g.get('gap_id')}' relies on card '{cid}' ({ck}), but '{ck}' is not cited in Related Work or Research Gap prose.",
                })

    # Explicit conflict disclosure check
    all_low = prose["all_prose"].lower()
    cited_all_low = {k.lower() for k in _extract_citations_from_text(prose["all_prose"])["keys"]}
    for cf in (evidence_state.get("conflict_records") or []):
        cka = (cf.get("cite_key_a") or "").strip().lower()
        ckb = (cf.get("cite_key_b") or "").strip().lower()
        has_both = (cka in cited_all_low or cka in all_low) and (ckb in cited_all_low or ckb in all_low)
        has_cue = bool(_CONFLICT_CUE_RE.search(prose["all_prose"]))
        if not (has_both and has_cue):
            issues.append({
                "dimension": "dim3_gap_and_conflicts",
                "severity": "actionable_high",
                "code": "undisclosed_literature_conflict",
                "target_id": cf.get("conflict_id", ""),
                "detail": f"ConflictRecord '{cf.get('conflict_id')}' ({cf.get('cite_key_a')} vs {cf.get('cite_key_b')}) is not explicitly disclosed with both citations and conflict/divergence phrasing in prose.",
            })

    return issues


def _audit_dim4_contribution_alignment(prose: dict, evidence_state: dict, ingest_report: dict, rubrics: dict) -> list[dict]:
    issues = []
    reg = (ingest_report or {}).get("author_fact_registry") or {}
    facts = reg.get("facts") or []
    fact_map = {f.get("fact_id"): f for f in facts if f.get("fact_id")}
    placeholders = reg.get("author_missing_placeholders") or []
    author_full_text = "\n".join(d.get("text", "") for d in ((ingest_report or {}).get("author_documents") or []))

    contrib_prose = prose["intro_moves"].get("core_motivation_and_contributions", "")
    contribs = evidence_state.get("contribution_items") or []

    # Collect all verified numbers across AuthorFactRegistry + verified reference papers/cards
    known_source_vals = []
    for f in facts:
        for _raw, fv, _u in _extract_metric_numbers(f.get("text", "")):
            known_source_vals.append(fv)
        for m_str in (f.get("metrics") or []):
            for _raw, fv, _u in _extract_metric_numbers(m_str):
                known_source_vals.append(fv)
    for c in (evidence_state.get("evidence_cards") or []):
        for fld in ("key_findings", "verbatim_anchor", "method_summary"):
            for _raw, fv, _u in _extract_metric_numbers(c.get(fld, "")):
                known_source_vals.append(fv)
    for rp in ((ingest_report or {}).get("reference_papers") or []):
        for _raw, fv, _u in _extract_metric_numbers(rp.get("raw_excerpt", "")):
            known_source_vals.append(fv)
        for sec_list in (rp.get("sections") or {}).values():
            for blk in (sec_list or []):
                for _raw, fv, _u in _extract_metric_numbers(blk.get("text", "") if isinstance(blk, dict) else str(blk)):
                    known_source_vals.append(fv)

    # 1. Numeric & polarity consistency per ContributionItem
    for ct in contribs:
        ct_id = ct.get("contrib_id", "")
        claim_txt = ct.get("claim_text", "")
        bound_facts = [fact_map[fid] for fid in (ct.get("author_fact_ids") or []) if fid in fact_map]
        if not bound_facts:
            continue

        claim_nums = _extract_metric_numbers(claim_txt)
        bound_text = " ".join(f.get("text", "") for f in bound_facts)
        bound_nums = _extract_metric_numbers(bound_text)
        # Include prose metrics in the contribution section if prose mirrors the claim
        if bound_nums and claim_nums:
            for raw_c, val_c, _u_c in claim_nums:
                if not any(_numbers_match(val_c, val_b) for _rb, val_b, _ub in bound_nums):
                    issues.append({
                        "dimension": "dim4_contribution_alignment",
                        "severity": "actionable_high",
                        "code": "contribution_numeric_or_polarity_mismatch",
                        "target_id": ct_id,
                        "detail": f"Contribution '{ct_id}' claims metric '{raw_c}' which deviates from bound author facts {ct.get('author_fact_ids')}.",
                    })

        # Polarity check against bound facts
        claim_pol = _detect_polarity(claim_txt)
        bound_pols = [f.get("polarity", 0) for f in bound_facts if f.get("polarity", 0) != 0]
        if claim_pol != 0 and bound_pols and all(bp == -claim_pol for bp in bound_pols):
            issues.append({
                "dimension": "dim4_contribution_alignment",
                "severity": "actionable_high",
                "code": "contribution_numeric_or_polarity_mismatch",
                "target_id": ct_id,
                "detail": f"Contribution '{ct_id}' reverses direction polarity ({claim_pol}) relative to bound author facts ({bound_pols}).",
            })

    # Also check contribution prose sentences directly against bound author metric facts
    if contrib_prose and facts:
        prose_nums = _extract_metric_numbers(contrib_prose)
        author_metric_facts = [f for f in facts if f.get("category") == "experimental_metric"]
        if author_metric_facts:
            all_af_nums = []
            for f in author_metric_facts:
                all_af_nums.extend(_extract_metric_numbers(f.get("text", "")))
            for raw_p, val_p, _u_p in prose_nums:
                if all_af_nums and not any(_numbers_match(val_p, val_a) for _ra, val_a, _ua in all_af_nums):
                    # Could be referencing a verified paper; only flag if not in known_source_vals
                    if not any(_numbers_match(val_p, kv) for kv in known_source_vals):
                        issues.append({
                            "dimension": "dim4_contribution_alignment",
                            "severity": "actionable_high",
                            "code": "contribution_numeric_or_polarity_mismatch",
                            "target_id": "core_motivation_and_contributions",
                            "detail": f"Contribution prose states metric '{raw_p}' not matching any AuthorFactRegistry or verified source value.",
                        })

        # Direct sentence polarity check when prose cites exact metric value from an AuthorFact
        for sent in re.split(r"(?<=[.?!。！？])\s+|(?<=[。！？])", contrib_prose):
            s_pol = _detect_polarity(sent)
            if s_pol == 0:
                continue
            s_nums = _extract_metric_numbers(sent)
            if not s_nums:
                continue
            for af in author_metric_facts:
                af_pol = af.get("polarity", 0)
                if af_pol == 0 or af_pol != -s_pol:
                    continue
                af_nums = _extract_metric_numbers(af.get("text", ""))
                if any(_numbers_match(vp, va) for _rp, vp, _up in s_nums for _ra, va, _ua in af_nums):
                    issues.append({
                        "dimension": "dim4_contribution_alignment",
                        "severity": "actionable_high",
                        "code": "contribution_numeric_or_polarity_mismatch",
                        "target_id": af.get("fact_id", "core_motivation_and_contributions"),
                        "detail": f"Contribution prose reverses polarity ({s_pol} vs {af_pol}) on metric anchored by {af.get('fact_id')}.",
                    })

    # 2. Anti-fabrication check when author draft contains placeholders (XX% / [TBD])
    if placeholders and contrib_prose:
        for raw_p, val_p, _u_p in _extract_metric_numbers(contrib_prose):
            if not any(_numbers_match(val_p, kv) for kv in known_source_vals):
                issues.append({
                    "dimension": "dim4_contribution_alignment",
                    "severity": "actionable_high",
                    "code": "suspected_fabricated_metric",
                    "target_id": "core_motivation_and_contributions",
                    "detail": f"Author material has unfilled placeholders ({len(placeholders)}), yet contribution prose states ungrounded metric '{raw_p}'. Keep [NEED_AUTHOR_DATA] instead of fabricating numbers.",
                })

    # 3. Overclaiming / Epistemic L5 exaggeration check
    ladder = rubrics.get("epistemic_hedging_ladder") or {}
    exagg = ladder.get("ungrounded_exaggeration_triggers") or {}
    l5 = (ladder.get("levels") or {}).get("L5_conclusive_causal") or {}
    triggers = list(exagg.get("zh") or []) + list(exagg.get("en") or []) + list(l5.get("zh") or []) + list(l5.get("en") or [])
    if not triggers:
        triggers = ["首次", "彻底解决", "全面超越", "前所未有", "first to", "completely solves", "universally outperforms", "proves beyond doubt"]

    has_proof_in_author = bool(_PROOF_ANCHOR_RE.search(author_full_text))
    contrib_check_texts = [("core_motivation_and_contributions", contrib_prose)] + [
        (ct.get("contrib_id", "CT"), ct.get("claim_text", "")) for ct in contribs
    ]
    for tid, txt in contrib_check_texts:
        if not txt:
            continue
        for trig in triggers:
            is_ascii = bool(re.match(r"^[A-Za-z\s\-]+$", trig))
            pat = re.compile(rf"\b{re.escape(trig)}\b" if is_ascii else re.escape(trig), re.I)
            m = pat.search(txt)
            if not m:
                continue
            # Allow if exact term or proof anchor exists in author source
            in_author = bool(pat.search(author_full_text))
            if in_author or (has_proof_in_author and trig.lower() in ("prove", "证明", "确证")):
                continue
            issues.append({
                "dimension": "dim4_contribution_alignment",
                "severity": "actionable_high",
                "code": "overclaiming_contribution",
                "target_id": tid,
                "matched_text": m.group(0),
                "detail": f"Ungrounded absolute/L5 claim '{m.group(0)}' in '{tid}' without matching certainty or proof anchor in author manuscript.",
            })

    return issues


def _audit_dim5_citations_and_doi(
    prose: dict,
    evidence_state: dict,
    ingest_report: dict,
    references_list: list[dict] | None = None,
) -> list[dict]:
    issues = []
    bib_entries = (ingest_report or {}).get("bib_entries") or []
    ref_papers = (ingest_report or {}).get("reference_papers") or []
    cards = evidence_state.get("evidence_cards") or []

    # Build known cite key map -> record
    known_map = {}
    for b in bib_entries:
        cid = b.get("canonical_id") or b.get("record_id")
        if cid:
            known_map[str(cid).lower()] = b
        for ck in (b.get("cite_keys") or []):
            known_map[str(ck).lower()] = b
    for rp in ref_papers:
        if rp.get("paper_id"):
            known_map.setdefault(str(rp["paper_id"]).lower(), rp)
        if rp.get("cite_key"):
            known_map.setdefault(str(rp["cite_key"]).lower(), rp)

    cited = _extract_citations_from_text(prose["all_prose"])
    cited_keys_low = {k.lower() for k in cited["keys"]}

    # 1. Ghost citations
    for k in cited["keys"]:
        if k.lower() not in known_map:
            issues.append({
                "dimension": "dim5_citations_and_doi",
                "severity": "actionable_high",
                "code": "ghost_citation",
                "target_id": k,
                "detail": f"Prose cites '{k}', which does not exist in bibliography or reference papers.",
            })
    active_ref_pool = references_list if references_list is not None else bib_entries
    for n in cited["nums"]:
        if n < 1 or (active_ref_pool and n > len(active_ref_pool)):
            issues.append({
                "dimension": "dim5_citations_and_doi",
                "severity": "actionable_high",
                "code": "ghost_citation",
                "target_id": f"[{n}]",
                "detail": f"Numeric citation '[{n}]' exceeds reference list length ({len(active_ref_pool)}).",
            })

    # 2. Uncited references (bidirectional closure)
    # Check against explicit references_list (or bib_entries when references_list is None) + evidence_cards
    num_to_key = {}
    if active_ref_pool:
        for idx, rec in enumerate(active_ref_pool, 1):
            c_keys = []
            if isinstance(rec, dict):
                if rec.get("canonical_id"):
                    c_keys.append(str(rec["canonical_id"]).lower())
                if rec.get("paper_id"):
                    c_keys.append(str(rec["paper_id"]).lower())
                if rec.get("cite_key"):
                    c_keys.append(str(rec["cite_key"]).lower())
                c_keys.extend(str(ck).lower() for ck in (rec.get("cite_keys") or []))
            num_to_key[idx] = c_keys
            is_cited_by_key = any(ck in cited_keys_low for ck in c_keys)
            is_cited_by_num = idx in cited["nums"]
            # Check author-year fallback match
            is_cited_by_ay = False
            if isinstance(rec, dict) and cited["author_years"]:
                yr = str(rec.get("year") or "").strip()
                aus = rec.get("authors") or []
                fam = (aus[0].get("family") or aus[0].get("raw") or "").lower() if aus and isinstance(aus[0], dict) else ""
                for ay_au, ay_yr in cited["author_years"]:
                    if yr and yr == ay_yr and fam and fam[:3] in ay_au.lower():
                        is_cited_by_ay = True
                        break
            if not (is_cited_by_key or is_cited_by_num or is_cited_by_ay):
                lbl = c_keys[0] if c_keys else f"ref_{idx}"
                issues.append({
                    "dimension": "dim5_citations_and_doi",
                    "severity": "actionable_high",
                    "code": "uncited_reference",
                    "target_id": lbl,
                    "detail": f"Reference '{lbl}' is present in bibliography/reference list but never cited in prose.",
                })

    # Also ensure every EvidenceCard created for Intro/RW is actually cited in prose
    for card in cards:
        ck = str(card.get("cite_key") or "").strip()
        if ck and ck.lower() not in cited_keys_low:
            # Allow if matched via numeric citation
            if not any(ck.lower() in num_to_key.get(n, []) for n in cited["nums"]):
                issues.append({
                    "dimension": "dim5_citations_and_doi",
                    "severity": "actionable_high",
                    "code": "uncited_reference",
                    "target_id": ck,
                    "detail": f"EvidenceCard '{card.get('card_id')}' ({ck}) is defined in evidence_state but uncited in prose.",
                })

    # 3. 3-element metadata check (author, year, title/venue) + 27-publisher DOI check
    checked_ids = set()
    for rec in active_ref_pool:
        if not isinstance(rec, dict):
            continue
        rid = str(rec.get("canonical_id") or rec.get("paper_id") or (rec.get("cite_keys") or ["ref"])[0])
        if rid in checked_ids:
            continue
        checked_ids.add(rid)
        has_au = bool(rec.get("authors"))
        has_yr = bool(str(rec.get("year") or "").strip())
        has_src = bool(str(rec.get("title") or "").strip() or str(rec.get("venue") or "").strip())
        if not (has_au and has_yr and has_src):
            missing_f = [nm for ok, nm in ((has_au, "authors"), (has_yr, "year"), (has_src, "title/venue")) if not ok]
            issues.append({
                "dimension": "dim5_citations_and_doi",
                "severity": "actionable_high",
                "code": "incomplete_citation_metadata",
                "target_id": rid,
                "detail": f"Reference '{rid}' is missing required citation metadata fields: {missing_f}.",
            })
        doi_chk = _check_doi_publisher_consistency(rec)
        if doi_chk["status"] in ("invalid_doi_syntax", "doi_publisher_mismatch"):
            issues.append({
                "dimension": "dim5_citations_and_doi",
                "severity": "actionable_high",
                "code": "suspicious_doi_format_or_prefix",
                "target_id": rid,
                "detail": doi_chk["detail"],
            })

    # 4. 5-element citation coverage check
    def _has_cite_or_marker(txt: str) -> bool:
        if not txt or len(txt.strip()) < 10:
            return True  # Empty CARS moves are already flagged in dim1
        c = _extract_citations_from_text(txt)
        if c["keys"] or c["nums"] or c["author_years"]:
            return True
        if _BOUNDARY_CITE_MARKER_RE.search(txt):
            return True
        return False

    coverage_slots = [
        ("background_problem", prose["intro_moves"].get("background_problem", "")),
        ("related_work_transition", prose["intro_moves"].get("related_work_transition", "")),
        ("research_gap", prose["intro_moves"].get("research_gap", "")),
    ]
    if prose["rw_routes"]:
        for r in prose["rw_routes"]:
            coverage_slots.append((f"route:{r['route_id'] or r['heading'] or 'unnamed'}", r["text"]))
    elif prose["rw_text"]:
        coverage_slots.append(("related_work_body", prose["rw_text"]))

    # 5th slot: motivation / baseline comparison claims
    mot_txt = prose["intro_moves"].get("core_motivation_and_contributions", "")
    if mot_txt:
        # Check if comparative baseline cues exist without any citation or boundary marker
        if re.search(r"(?:相比|优于|区别于|现有方法|基线|unlike|compared\s+with|outperform|baseline|existing\s+methods?)", mot_txt, re.I):
            coverage_slots.append(("motivation_baseline_comparison", mot_txt))

    for slot_name, slot_txt in coverage_slots:
        if not _has_cite_or_marker(slot_txt):
            issues.append({
                "dimension": "dim5_citations_and_doi",
                "severity": "actionable_high",
                "code": "missing_citation_coverage",
                "target_id": slot_name,
                "detail": f"Critical rhetorical slot '{slot_name}' lacks any citation or honest boundary marker ([NEED_CITATION]/[AUTHOR_JUDGMENT]).",
            })

    return issues


def _audit_dim6_language_and_stratification(prose: dict, ingest_report: dict) -> list[dict]:
    issues = []
    target_lang = str((ingest_report or {}).get("target_language") or "zh").strip().lower()
    clean_prose = _CITE_PLACEHOLDER_BLK_RE.sub(" ", prose["all_prose"])
    clean_prose = _LATEX_CITE_BLK_RE.sub(" ", clean_prose)
    cjk_cnt = len(CJK_RE.findall(clean_prose))
    en_words = len(re.findall(r"\b[A-Za-z]{2,}\b", clean_prose))

    if clean_prose.strip():
        if target_lang == "zh" and cjk_cnt < 15 and en_words >= 15:
            issues.append({
                "dimension": "dim6_language_and_stratification",
                "severity": "actionable_high",
                "code": "target_language_mismatch",
                "target_id": "target_language",
                "detail": f"Target language is 'zh', but generated prose contains only {cjk_cnt} CJK characters vs {en_words} English words.",
            })
        elif target_lang == "en" and cjk_cnt > 12:
            issues.append({
                "dimension": "dim6_language_and_stratification",
                "severity": "actionable_high",
                "code": "target_language_mismatch",
                "target_id": "target_language",
                "detail": f"Target language is 'en', but generated prose contains {cjk_cnt} CJK characters.",
            })

    # Map structural anomalies from ingest_report cleanly into advisory track (NEVER actionable_high!)
    for anom in ((ingest_report or {}).get("anomalies") or []):
        sev = anom.get("severity", "advisory_medium")
        if sev == "actionable_high":
            sev = "advisory_high"
        issues.append({
            "dimension": "dim6_language_and_stratification",
            "severity": sev,
            "code": anom.get("code", "ingest_anomaly"),
            "target_id": anom.get("target", ""),
            "detail": anom.get("detail", ""),
        })

    # Preserve author_missing_placeholders as advisory_high notice
    phs = ((ingest_report or {}).get("author_fact_registry") or {}).get("author_missing_placeholders") or []
    if phs:
        issues.append({
            "dimension": "dim6_language_and_stratification",
            "severity": "advisory_high",
            "code": "author_missing_placeholders_present",
            "target_id": "AuthorFactRegistry",
            "detail": f"Author material contains {len(phs)} unfilled placeholder(s) (e.g. '{phs[0].get('marker')}'); retain [NEED_AUTHOR_DATA] rather than fabricating metrics.",
        })

    return issues


def run_full_audit(
    ingest_report: dict,
    evidence_state: dict,
    draft_state: dict,
    references_list: list[dict] | None = None,
) -> dict:
    """Execute full 6-dimension deterministic audit and produce dual-track stratified audit_report."""
    rubrics = _load_rubrics()
    prose = _collect_prose_segments(draft_state or {})

    all_issues = []
    all_issues.extend(_audit_dim1_cars_and_cliche(prose, rubrics))
    all_issues.extend(_audit_dim2_taxonomy_and_laundry_list(prose, evidence_state or {}, rubrics))
    all_issues.extend(_audit_dim3_gap_and_conflicts(prose, evidence_state or {}, ingest_report or {}))
    all_issues.extend(_audit_dim4_contribution_alignment(prose, evidence_state or {}, ingest_report or {}, rubrics))
    all_issues.extend(_audit_dim5_citations_and_doi(prose, evidence_state or {}, ingest_report or {}, references_list=references_list))
    all_issues.extend(_audit_dim6_language_and_stratification(prose, ingest_report or {}))

    actionable_high = [i for i in all_issues if i["severity"] == "actionable_high"]
    advisory_high = [i for i in all_issues if i["severity"] == "advisory_high"]
    advisory_medium = [i for i in all_issues if i["severity"] in ("advisory_medium", "medium")]
    info_items = [i for i in all_issues if i["severity"] == "info"]

    if len(actionable_high) > 0:
        rec_status = "needs_patch"
    elif len(advisory_high) > 0:
        rec_status = "completed_with_advisories"
    else:
        rec_status = "ready"

    dim_counts = {}
    for d in (
        "dim1_cars_and_cliche",
        "dim2_taxonomy_and_synthesis",
        "dim3_gap_and_conflicts",
        "dim4_contribution_alignment",
        "dim5_citations_and_doi",
        "dim6_language_and_stratification",
    ):
        d_issues = [i for i in all_issues if i["dimension"] == d]
        dim_counts[d] = {
            "actionable_high": sum(1 for i in d_issues if i["severity"] == "actionable_high"),
            "advisory_high": sum(1 for i in d_issues if i["severity"] == "advisory_high"),
            "advisory_medium": sum(1 for i in d_issues if i["severity"] in ("advisory_medium", "medium")),
        }

    return {
        "schema_version": "intro_rw_audit_report/v1",
        "case_id": (ingest_report or {}).get("case_id", (evidence_state or {}).get("case_id", "unknown")),
        "recommended_status": rec_status,
        "actionable_high_count": len(actionable_high),
        "advisory_high_count": len(advisory_high),
        "advisory_medium_count": len(advisory_medium),
        "info_count": len(info_items),
        "dimension_summary": dim_counts,
        "actionable_high_issues": actionable_high,
        "advisory_high_issues": advisory_high,
        "advisory_medium_issues": advisory_medium,
        "all_issues": all_issues,
        "extracted_citation_keys": _extract_citations_from_text(prose["all_prose"])["keys"],
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="6-Dimension Intro & Related Work Prose Auditor")
    parser.add_argument("--ingest", required=True)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--draft", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    with open(args.ingest, "r", encoding="utf-8") as f:
        ing = json.load(f)
    with open(args.evidence, "r", encoding="utf-8") as f:
        ev = json.load(f)
    with open(args.draft, "r", encoding="utf-8") as f:
        dr = json.load(f)

    rep = run_full_audit(ing, ev, dr)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(json.dumps({
        "recommended_status": rep["recommended_status"],
        "actionable_high_count": rep["actionable_high_count"],
        "advisory_high_count": rep["advisory_high_count"],
        "advisory_medium_count": rep["advisory_medium_count"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
