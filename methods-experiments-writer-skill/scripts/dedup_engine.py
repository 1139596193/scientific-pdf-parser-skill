#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dedup_engine.py - 4-Tier Explainable Reference Deduplication & Anti-False-Merge Engine.
Tier 1: Exact identifier match (DOI, arXiv ID, PMID, ISBN)
Tier 2: Cross-version & bilingual metadata match (title similarity + surname + year tolerance,
        plus Top-100 Chinese surname Hanzi <-> Pinyin matching)
Tier 3: Anti-false-merge guardrail (same author + same year + distinct title -> disambiguation_pairs;
        conflicting formal DOIs -> ambiguous_pairs)
Tier 4: Authority arbitration & field conflict ledger
Top-level imports are strictly restricted to Python standard library.
"""

import argparse
import difflib
import json
import re
import sys

# Top-100+ Chinese surname Hanzi -> Pinyin canonical mapping
_CN_SURNAME_PINYIN = {
    "张": "zhang", "李": "li", "王": "wang", "刘": "liu", "陈": "chen",
    "杨": "yang", "赵": "zhao", "黄": "huang", "周": "zhou", "吴": "wu",
    "徐": "xu", "孙": "sun", "胡": "hu", "朱": "zhu", "高": "gao",
    "林": "lin", "何": "he", "郭": "guo", "马": "ma", "罗": "luo",
    "梁": "liang", "宋": "song", "郑": "zheng", "谢": "xie", "韩": "han",
    "唐": "tang", "冯": "feng", "于": "yu", "董": "dong", "萧": "xiao",
    "肖": "xiao", "程": "cheng", "曹": "cao", "袁": "yuan", "邓": "deng",
    "许": "xu", "傅": "fu", "沈": "shen", "曾": "zeng", "彭": "peng",
    "吕": "lv", "苏": "su", "卢": "lu", "蒋": "jiang", "蔡": "cai",
    "贾": "jia", "丁": "ding", "魏": "wei", "薛": "xue", "叶": "ye",
    "阎": "yan", "余": "yu", "潘": "pan", "杜": "du", "戴": "dai",
    "夏": "xia", "钟": "zhong", "汪": "wang", "田": "tian", "任": "ren",
    "姜": "jiang", "范": "fan", "方": "fang", "石": "shi", "姚": "yao",
    "谭": "tan", "廖": "liao", "邹": "zou", "熊": "xiong", "金": "jin",
    "陆": "lu", "郝": "hao", "孔": "kong", "白": "bai", "崔": "cui",
    "康": "kang", "毛": "mao", "邱": "qiu", "秦": "qin", "江": "jiang",
    "史": "shi", "顾": "gu", "侯": "hou", "邵": "shao", "孟": "meng",
    "龙": "long", "万": "wan", "段": "duan", "雷": "lei", "钱": "qian",
    "汤": "tang", "尹": "yin", "黎": "li", "易": "yi", "常": "chang",
    "武": "wu", "乔": "qiao", "贺": "he", "赖": "lai", "龚": "gong",
    "文": "wen", "庞": "pang", "樊": "fan", "兰": "lan", "殷": "yin",
    "施": "shi", "陶": "tao", "洪": "hong", "翟": "zhai", "安": "an",
    "颜": "yan", "倪": "ni", "严": "yan", "牛": "niu", "温": "wen",
    "芦": "lu", "季": "ji", "俞": "yu", "章": "zhang", "鲁": "lu",
    "葛": "ge", "伍": "wu", "韦": "wei", "申": "shen", "尤": "you",
    "毕": "bi", "聂": "nie", "柴": "chai", "焦": "jiao", "向": "xiang",
    "柳": "liu", "邢": "xing", "欧阳": "ouyang", "司马": "sima",
    "上官": "shangguan", "诸葛": "zhuge", "夏侯": "xiahou",
}

_SURNAME_ALIASES = {"lyu": "lv", "lu": "lu", "hsiao": "xiao", "tsao": "cao", "chang": "zhang"}

_AUTHORITY_RANK = {
    "journal": 5,
    "conference": 4,
    "book": 3,
    "thesis": 3,
    "standard": 3,
    "patent": 3,
    "report": 3,
    "preprint": 2,
    "electronic": 1,
    "other": 1,
}

_CONFLICT_CHECK_FIELDS = ("year", "volume", "issue", "pages", "venue", "publisher", "doi")


def _normalize_title_for_match(title: str) -> str:
    if not title:
        return ""
    s = str(title).lower()
    s = re.sub(r"[{}]", "", s)
    s = re.sub(r"^(?:a|an|the)\s+", "", s.strip())
    s = re.sub(r"[^\w\u4e00-\u9fff\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _title_similarity(t1: str, t2: str) -> float:
    n1 = _normalize_title_for_match(t1)
    n2 = _normalize_title_for_match(t2)
    if not n1 or not n2:
        return 0.0
    if n1 == n2:
        return 1.0
    toks1 = set(n1.split())
    toks2 = set(n2.split())
    jacc = len(toks1 & toks2) / max(1, len(toks1 | toks2))
    seq = difflib.SequenceMatcher(None, n1, n2).ratio()
    return round(0.45 * jacc + 0.55 * seq, 4)


def _canonical_surname(rec: dict) -> str:
    authors = rec.get("authors") or []
    if not authors:
        return ""
    fam = (authors[0].get("family") or "").strip()
    if not fam:
        raw = (authors[0].get("raw") or "").strip()
        fam = raw.split()[0] if raw else ""
    if fam in _CN_SURNAME_PINYIN:
        return _CN_SURNAME_PINYIN[fam]
    low = re.sub(r"[^a-z]", "", fam.lower())
    return _SURNAME_ALIASES.get(low, low)


def _first_author_label(rec: dict) -> str:
    authors = rec.get("authors") or []
    if not authors:
        return ""
    return _canonical_surname(rec) + "|" + (authors[0].get("given") or "")[:1].lower()


def _parse_year_int(y_str: str):
    m = re.search(r"(1[89]\d{2}|20[0-3]\d)", str(y_str or ""))
    return int(m.group(1)) if m else None


def _is_arxiv_doi(doi: str) -> bool:
    return bool(doi and doi.lower().startswith("10.48550/arxiv."))


def _has_conflicting_formal_dois(r1: dict, r2: dict) -> bool:
    d1 = (r1.get("doi") or "").strip().lower()
    d2 = (r2.get("doi") or "").strip().lower()
    if not d1 or not d2 or d1 == d2:
        return False
    # Allow pairing when one side is an arXiv preprint DOI and the other is a formal publisher DOI
    if _is_arxiv_doi(d1) ^ _is_arxiv_doi(d2):
        return False
    return True


def _record_completeness_score(rec: dict) -> tuple:
    etype = rec.get("entry_type", "other")
    # Treat arXiv venues as preprint even if source marked misc/article
    if rec.get("arxiv_id") and not (rec.get("doi") and not _is_arxiv_doi(rec.get("doi", ""))):
        rank = _AUTHORITY_RANK["preprint"]
    else:
        rank = _AUTHORITY_RANK.get(etype, 1)
    core_fields = ("title", "authors", "year", "venue", "volume", "issue", "pages", "doi", "abstract", "publisher")
    filled = sum(1 for k in core_fields if rec.get(k))
    formal_doi_bonus = 1 if (rec.get("doi") and not _is_arxiv_doi(rec["doi"])) else 0
    return (rank, formal_doi_bonus, filled)


def _evaluate_pair(r1: dict, r2: dict) -> dict:
    """
    Evaluate two ReferenceRecords across Tiers 1-3.
    Returns {decision: 'merge'|'disambiguate'|'ambiguous'|'distinct', confidence, reason, detail}.
    """
    # Tier 1: Exact strong identifier match
    d1, d2 = (r1.get("doi") or "").lower(), (r2.get("doi") or "").lower()
    a1, a2 = (r1.get("arxiv_id") or "").lower(), (r2.get("arxiv_id") or "").lower()
    p1, p2 = (r1.get("pmid") or "").strip(), (r2.get("pmid") or "").strip()
    i1, i2 = (r1.get("isbn") or "").strip(), (r2.get("isbn") or "").strip()

    if d1 and d2 and d1 == d2:
        return {"decision": "merge", "tier": 1, "confidence": 1.0, "reason": "exact_identifier_match", "detail": f"Matched DOI {d1}"}
    if a1 and a2 and a1 == a2:
        return {"decision": "merge", "tier": 1, "confidence": 1.0, "reason": "exact_identifier_match", "detail": f"Matched arXiv ID {a1}"}
    if p1 and p2 and p1 == p2:
        return {"decision": "merge", "tier": 1, "confidence": 1.0, "reason": "exact_identifier_match", "detail": f"Matched PMID {p1}"}
    if i1 and i2 and i1 == i2:
        return {"decision": "merge", "tier": 1, "confidence": 1.0, "reason": "exact_identifier_match", "detail": f"Matched ISBN {i1}"}

    s1, s2 = _canonical_surname(r1), _canonical_surname(r2)
    y1, y2 = _parse_year_int(r1.get("year")), _parse_year_int(r2.get("year"))
    same_surname = bool(s1 and s2 and s1 == s2)
    same_year = (y1 is not None and y2 is not None and y1 == y2)
    year_close = (y1 is not None and y2 is not None and abs(y1 - y2) <= 2)

    # Compute max title similarity (including title_alt cross-checks)
    t_pairs = [
        _title_similarity(r1.get("title", ""), r2.get("title", "")),
        _title_similarity(r1.get("title_alt", ""), r2.get("title", "")),
        _title_similarity(r1.get("title", ""), r2.get("title_alt", "")),
        _title_similarity(r1.get("title_alt", ""), r2.get("title_alt", "")),
    ]
    tsim = max(t_pairs)

    # Check conflicting formal DOIs before auto-merging by title
    if tsim >= 0.72 and _has_conflicting_formal_dois(r1, r2):
        return {
            "decision": "ambiguous",
            "tier": 3,
            "confidence": tsim,
            "reason": "conflicting_formal_dois",
            "detail": f"Similar titles (sim={tsim:.2f}) but distinct formal DOIs: {d1} vs {d2}",
        }

    # Tier 2a: Cross-version / multi-db fuzzy match
    if tsim >= 0.88 and same_surname and (year_close or y1 is None or y2 is None):
        return {
            "decision": "merge",
            "tier": 2,
            "confidence": round(0.85 + 0.14 * tsim, 4),
            "reason": "title_author_cross_version_match",
            "detail": f"Title similarity {tsim:.2f} >= 0.88, matching surname '{s1}', year diff <= 2 ({y1} vs {y2})",
        }

    # Tier 2b: Bilingual (ZH <-> EN) duplicate recognition
    lang1, lang2 = r1.get("language", "en"), r2.get("language", "en")
    cross_lang = (lang1 != lang2) and ({lang1, lang2} <= {"zh", "en", "mixed"})
    if same_surname and cross_lang:
        alt_hit = max(
            _title_similarity(r1.get("title_alt", ""), r2.get("title", "")),
            _title_similarity(r1.get("title", ""), r2.get("title_alt", "")),
        )
        vol1, vol2 = (r1.get("volume") or "").strip(), (r2.get("volume") or "").strip()
        iss1, iss2 = (r1.get("issue") or "").strip(), (r2.get("issue") or "").strip()
        pg1, pg2 = (r1.get("pages") or "").strip(), (r2.get("pages") or "").strip()
        meta_exact = bool(same_year and vol1 and vol1 == vol2 and pg1 and pg1 == pg2 and (not iss1 or not iss2 or iss1 == iss2))
        if alt_hit >= 0.80 or meta_exact:
            why = f"title_alt match ({alt_hit:.2f})" if alt_hit >= 0.80 else f"matching year={y1}, vol={vol1}, pages={pg1}"
            return {
                "decision": "merge",
                "tier": 2,
                "confidence": 0.92,
                "reason": "bilingual_metadata_match",
                "detail": f"Bilingual duplicate ({lang1}/{lang2}) for surname '{s1}' via {why}",
            }

    # Tier 3: Anti-False-Merge Guardrail (same author + same year + distinct title)
    if same_surname and same_year and tsim < 0.72:
        return {
            "decision": "disambiguate",
            "tier": 3,
            "confidence": 1.0 - tsim,
            "reason": "same_author_year_distinct_title",
            "detail": f"Same first-author surname '{s1}' and year {y1}, but distinct titles (sim={tsim:.2f} < 0.72); forbid merge.",
        }

    if tsim >= 0.72 and same_surname:
        return {
            "decision": "ambiguous",
            "tier": 3,
            "confidence": tsim,
            "reason": "moderate_title_similarity_review",
            "detail": f"Moderate title similarity {tsim:.2f} for surname '{s1}' ({y1} vs {y2}); flagged for human check.",
        }

    return {"decision": "distinct", "tier": 0, "confidence": 0.0, "reason": "distinct_records", "detail": ""}


def _merge_cluster(cluster: list[dict], canon_id: str, edge_reasons: list[dict]) -> tuple[dict, list[dict]]:
    """Arbitrate authority winner, backfill empty fields, and emit field conflict ledger."""
    ranked = sorted(cluster, key=_record_completeness_score, reverse=True)
    winner = dict(ranked[0])
    winner["canonical_id"] = canon_id

    merged_keys = []
    merged_ids = []
    merged_sources = []
    prov = dict(winner.get("field_provenance") or {})
    conflicts = []

    for rec in ranked:
        rid = rec.get("record_id", "")
        if rid and rid not in merged_ids:
            merged_ids.append(rid)
        if rec.get("source_file") and rec["source_file"] not in merged_sources:
            merged_sources.append(rec["source_file"])
        for ck in (rec.get("cite_keys") or []):
            if ck and ck not in merged_keys:
                merged_keys.append(ck)

    winner["cite_keys"] = merged_keys
    winner["merged_source_ids"] = merged_ids

    # Preserve bilingual alt title if secondary has a different-language title
    for sec in ranked[1:]:
        w_lang = winner.get("language", "en")
        s_lang = sec.get("language", "en")
        if sec.get("title") and s_lang != w_lang and not winner.get("title_alt"):
            winner["title_alt"] = sec["title"]
            prov["title_alt"] = f"{sec.get('source_format', '')}:{sec.get('source_locator', sec.get('record_id', ''))}"
        elif sec.get("title_alt") and not winner.get("title_alt"):
            winner["title_alt"] = sec["title_alt"]

        # Backfill empty fields from secondary records
        for fk in ("abstract", "doi", "arxiv_id", "pmid", "isbn", "url", "volume", "issue", "pages", "publisher", "location", "venue", "year"):
            if not winner.get(fk) and sec.get(fk):
                winner[fk] = sec[fk]
                prov[fk] = f"{sec.get('source_format', '')}:{sec.get('source_locator', sec.get('record_id', ''))}"

        # Record non-empty field conflicts
        for fk in _CONFLICT_CHECK_FIELDS:
            wv = str(winner.get(fk) or "").strip()
            sv = str(sec.get(fk) or "").strip()
            if wv and sv and wv.lower() != sv.lower():
                # Skip expected preprint vs formal DOI pairing in conflict_ledger noise unless both are formal DOIs
                if fk == "doi" and (_is_arxiv_doi(wv) ^ _is_arxiv_doi(sv)):
                    continue
                conflicts.append({
                    "canonical_id": canon_id,
                    "field": fk,
                    "adopted_value": wv,
                    "adopted_from": winner.get("record_id"),
                    "conflicting_value": sv,
                    "conflicting_from": sec.get("record_id"),
                    "resolution_reason": f"Winner {winner.get('record_id')} ({winner.get('entry_type')}) outranked {sec.get('record_id')} ({sec.get('entry_type')}).",
                })

    winner["field_provenance"] = prov
    winner["merge_reasons"] = edge_reasons
    # Recompute missing_fields after backfill
    req_map = {
        "journal": ("title", "authors", "year", "venue", "volume", "pages"),
        "conference": ("title", "authors", "year", "venue"),
        "book": ("title", "authors", "year", "publisher"),
        "thesis": ("title", "authors", "year", "publisher"),
    }
    req = req_map.get(winner.get("entry_type", "other"), ("title", "year"))
    winner["missing_fields"] = [f for f in req if not winner.get(f)]
    return winner, conflicts


def deduplicate_references(records: list[dict]) -> dict:
    """
    Run 4-tier deduplication over parsed ReferenceRecords.
    Returns canonical_records, merge_groups, disambiguation_pairs, ambiguous_pairs,
    conflict_ledger, and key_redirect_map.
    """
    n = len(records or [])
    if n == 0:
        return {
            "canonical_records": [],
            "merge_groups": [],
            "disambiguation_pairs": [],
            "ambiguous_pairs": [],
            "conflict_ledger": [],
            "key_redirect_map": {},
        }

    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    disambiguation_pairs = []
    ambiguous_pairs = []
    merge_edges_by_pair = {}

    for i in range(n):
        for j in range(i + 1, n):
            ev = _evaluate_pair(records[i], records[j])
            dec = ev["decision"]
            if dec == "merge":
                union(i, j)
                merge_edges_by_pair[(i, j)] = ev
            elif dec == "disambiguate":
                disambiguation_pairs.append({
                    "record_ids": [records[i].get("record_id"), records[j].get("record_id")],
                    "cite_keys": (records[i].get("cite_keys") or []) + (records[j].get("cite_keys") or []),
                    "reason": ev["reason"],
                    "detail": ev["detail"],
                })
            elif dec == "ambiguous":
                ambiguous_pairs.append({
                    "record_ids": [records[i].get("record_id"), records[j].get("record_id")],
                    "cite_keys": (records[i].get("cite_keys") or []) + (records[j].get("cite_keys") or []),
                    "reason": ev["reason"],
                    "detail": ev["detail"],
                    "confidence": ev["confidence"],
                })

    clusters = {}
    for idx in range(n):
        clusters.setdefault(find(idx), []).append(idx)

    canonical_records = []
    merge_groups = []
    conflict_ledger = []
    key_redirect_map = {}

    for c_idx, (_root, member_indices) in enumerate(sorted(clusters.items(), key=lambda kv: min(kv[1])), 1):
        canon_id = f"ref_{c_idx:03d}"
        cluster_recs = [records[idx] for idx in member_indices]
        edge_reasons = []
        mset = set(member_indices)
        for (i, j), ev in merge_edges_by_pair.items():
            if i in mset and j in mset:
                edge_reasons.append({
                    "pair": [records[i].get("record_id"), records[j].get("record_id")],
                    "tier": ev["tier"],
                    "confidence": ev["confidence"],
                    "reason": ev["reason"],
                    "detail": ev["detail"],
                })

        canon_rec, conflicts = _merge_cluster(cluster_recs, canon_id, edge_reasons)
        canonical_records.append(canon_rec)
        conflict_ledger.extend(conflicts)

        if len(cluster_recs) > 1:
            merge_groups.append({
                "canonical_id": canon_id,
                "winner_record_id": canon_rec.get("record_id"),
                "merged_record_ids": [r.get("record_id") for r in cluster_recs],
                "merged_cite_keys": canon_rec.get("cite_keys", []),
                "reasons": edge_reasons,
            })

        for r in cluster_recs:
            rid = r.get("record_id")
            if rid:
                key_redirect_map[rid] = canon_id
            for ck in (r.get("cite_keys") or []):
                if ck:
                    key_redirect_map[ck] = canon_id

    return {
        "canonical_records": canonical_records,
        "merge_groups": merge_groups,
        "disambiguation_pairs": disambiguation_pairs,
        "ambiguous_pairs": ambiguous_pairs,
        "conflict_ledger": conflict_ledger,
        "key_redirect_map": key_redirect_map,
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="4-Tier Reference Deduplication Engine")
    parser.add_argument("--records-json", required=True, help="JSON file containing parsed ReferenceRecords")
    args = parser.parse_args()
    with open(args.records_json, "r", encoding="utf-8") as f:
        data = json.load(f)
    recs = data.get("records", data) if isinstance(data, dict) else data
    print(json.dumps(deduplicate_references(recs), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
