#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
style_formatter.py - Deterministic 6-Style Citation Formatter & Lossless Exporter.
Supports:
  - gbt7714_numeric (GB/T 7714-2015 sequential numeric)
  - gbt7714_author_year (GB/T 7714-2015 author-year)
  - apa7 (APA 7th edition)
  - ieee (IEEE numeric)
  - nature (Nature style)
  - vancouver (Vancouver biomedical numeric)
Plus BibTeX / RIS / CSL-JSON lossless export & author-year a/b suffix disambiguation.
Top-level imports are strictly restricted to Python standard library.
"""

import argparse
import json
import re
import sys

CJK_RE = re.compile(r"[\u4e00-\u9fff]")

_STYLE_ALIASES = {
    "gbt7714": "gbt7714_numeric",
    "gbt7714_numeric": "gbt7714_numeric",
    "gb/t 7714": "gbt7714_numeric",
    "gb/t_7714": "gbt7714_numeric",
    "numeric": "gbt7714_numeric",
    "gbt7714_author_year": "gbt7714_author_year",
    "author_year": "gbt7714_author_year",
    "apa": "apa7",
    "apa7": "apa7",
    "ieee": "ieee",
    "nature": "nature",
    "vancouver": "vancouver",
    "springer_lncs": "springer_lncs",
    "lncs": "springer_lncs",
    "springer": "springer_lncs",
    "acl_acm": "acl_acm",
    "acl": "acl_acm",
    "acm": "acl_acm",
}

_UNKNOWN_STYLE_TOKENS = {"", "unknown", "unspecified", "none", "null", "auto", "default"}


def resolve_style_with_fallback(style: str | None, language: str = "en") -> dict:
    """
    Resolve a requested citation/venue style with safe fallback when target venue is unknown.
    Chinese defaults to gbt7714_numeric; English/other defaults to ieee.
    Returns explicit style_fallback_notice for advisory manual confirmation.
    """
    raw = str(style or "").strip()
    norm = re.sub(r"[\s\-]+", "_", raw.lower())
    lang_low = str(language or "en").strip().lower()
    is_zh = lang_low.startswith("zh") or "chinese" in lang_low

    if norm not in _UNKNOWN_STYLE_TOKENS and norm in _STYLE_ALIASES:
        return {
            "requested_style": raw,
            "resolved_style": _STYLE_ALIASES[norm],
            "is_fallback": False,
            "style_fallback_notice": None,
        }

    fallback = "gbt7714_numeric" if is_zh else "ieee"
    notice = {
        "code": "STYLE_ASSUMED",
        "severity": "advisory_medium",
        "requested_style": raw or "unknown",
        "fallback_style": fallback,
        "language": "zh" if is_zh else "en",
        "message": (
            f"Target venue/citation style '{raw or 'unknown'}' is unspecified or unrecognized; "
            f"safely fell back to '{fallback}' for {('Chinese' if is_zh else 'English')} manuscript. "
            "Please confirm target journal/conference style before submission."
        ),
    }
    return {
        "requested_style": raw or "unknown",
        "resolved_style": fallback,
        "is_fallback": True,
        "style_fallback_notice": notice,
    }


def normalize_style_name(style: str | None, language: str = "zh") -> str:
    res = resolve_style_with_fallback(style, language=language)
    return res["resolved_style"]


def _clean_punct_artifacts(s: str) -> str:
    """Eliminate broken punctuation artifacts like '()', ': .', 'et al..', '..' while preserving APA '...'."""
    if not s:
        return ""
    s = s.replace("...", "__APA_ELLIPSIS__")
    s = re.sub(r"\(\s*\)", "", s)
    s = re.sub(r"\[\s*\]", "", s)
    s = re.sub(r",\s*,+", ", ", s)
    s = re.sub(r",\s*\.", ".", s)
    s = re.sub(r":\s*\.", ".", s)
    s = re.sub(r"\.\s*\.", ".", s)
    s = re.sub(r"et al\.\.", "et al.", s)
    s = re.sub(r"\s{2,}", " ", s)
    s = re.sub(r"\s+([,.;:])", r"\1", s)
    s = s.replace("__APA_ELLIPSIS__", "...")
    return s.strip()


def _author_is_cjk(author: dict) -> bool:
    return bool(author.get("is_cjk") or CJK_RE.search((author.get("family") or "") + (author.get("raw") or "")))


def _initials_spaced(given: str, with_dots: bool = True) -> str:
    if not given:
        return ""
    # Split on spaces, dots, hyphens
    parts = [p for p in re.split(r"[\s.\-]+", given.strip()) if p]
    if not parts:
        return ""
    inits = []
    for p in parts:
        # Handle already-grouped uppercase initials like "JA"
        if p.isupper() and len(p) <= 3 and p.isalpha():
            for ch in p:
                inits.append(f"{ch}." if with_dots else ch)
        else:
            ch = p[0].upper()
            inits.append(f"{ch}." if with_dots else ch)
    return " ".join(inits) if with_dots else " ".join(inits)


def _initials_compact(given: str) -> str:
    if not given:
        return ""
    parts = [p for p in re.split(r"[\s.\-]+", given.strip()) if p]
    out = []
    for p in parts:
        if p.isupper() and len(p) <= 3 and p.isalpha():
            out.append(p)
        else:
            out.append(p[0].upper())
    return "".join(out)


def _format_author_gbt(author: dict) -> str:
    if _author_is_cjk(author):
        return (author.get("raw") or ((author.get("family") or "") + (author.get("given") or ""))).replace(" ", "")
    fam = (author.get("family") or "").strip().upper()
    giv_init = _initials_spaced(author.get("given") or "", with_dots=False)
    if fam and giv_init:
        return f"{fam} {giv_init}"
    return (author.get("raw") or fam).upper()


def _format_author_apa_nature(author: dict) -> str:
    if _author_is_cjk(author):
        return (author.get("raw") or ((author.get("family") or "") + (author.get("given") or ""))).replace(" ", "")
    fam = (author.get("family") or "").strip()
    giv_init = _initials_spaced(author.get("given") or "", with_dots=True)
    if fam and giv_init:
        return f"{fam}, {giv_init}"
    return author.get("raw") or fam


def _format_author_ieee(author: dict) -> str:
    if _author_is_cjk(author):
        return (author.get("raw") or ((author.get("family") or "") + (author.get("given") or ""))).replace(" ", "")
    fam = (author.get("family") or "").strip()
    giv_init = _initials_spaced(author.get("given") or "", with_dots=True)
    if giv_init and fam:
        return f"{giv_init} {fam}"
    return author.get("raw") or fam


def _format_author_vancouver(author: dict) -> str:
    if _author_is_cjk(author):
        return (author.get("raw") or ((author.get("family") or "") + (author.get("given") or ""))).replace(" ", "")
    fam = (author.get("family") or "").strip()
    giv_init = _initials_compact(author.get("given") or "")
    if fam and giv_init:
        return f"{fam} {giv_init}"
    return author.get("raw") or fam


def _first_author_surname_display(rec: dict) -> str:
    authors = rec.get("authors") or []
    if not authors:
        return "Anon"
    a0 = authors[0]
    if _author_is_cjk(a0):
        return (a0.get("raw") or ((a0.get("family") or "") + (a0.get("given") or ""))).replace(" ", "")
    return (a0.get("family") or a0.get("raw") or "Anon").strip()


def _second_author_surname_display(rec: dict) -> str:
    authors = rec.get("authors") or []
    if len(authors) < 2:
        return ""
    a1 = authors[1]
    if _author_is_cjk(a1):
        return (a1.get("raw") or ((a1.get("family") or "") + (a1.get("given") or ""))).replace(" ", "")
    return (a1.get("family") or a1.get("raw") or "").strip()


def _intext_author_display_label(rec: dict, style: str = "apa7") -> str:
    """Compute the exact in-text author display string used for author-year collision grouping."""
    st = normalize_style_name(style)
    authors = rec.get("authors") or []
    if not authors:
        return "Anon"
    is_zh = (rec.get("language") == "zh") or _author_is_cjk(authors[0])
    a1 = _first_author_surname_display(rec)
    a2 = _second_author_surname_display(rec)
    if len(authors) >= 3:
        return f"{a1}等" if is_zh else f"{a1} et al."
    if len(authors) == 2:
        if is_zh:
            return f"{a1}和{a2}"
        return f"{a1} & {a2}" if st in ("apa7", "gbt7714_author_year") else f"{a1} and {a2}"
    return a1


def _author_sort_tuple(author: dict) -> tuple[str, str]:
    """Return normalized (surname, initials_or_given) tuple for APA 7th / author-year sorting."""
    if not author:
        return ("", "")
    if _author_is_cjk(author):
        raw = (author.get("raw") or ((author.get("family") or "") + (author.get("given") or ""))).replace(" ", "")
        fam = (author.get("family") or raw).strip().lower()
        giv = (author.get("given") or "").strip().lower()
        return (fam, giv)
    fam = (author.get("family") or author.get("raw") or "").strip().lower()
    giv = _initials_spaced(author.get("given") or "", with_dots=False).lower()
    return (fam, giv)


def author_year_sort_key(rec: dict) -> tuple:
    """
    Canonical APA 7th (§9.44-9.46) / author-year bibliography sort key:
      1. Sequential author tuples (solo author precedes co-authored works with same 1st author;
         multi-author works compare 2nd, 3rd, ... author surnames/initials).
      2. Year ascending, then year_suffix ascending, then title ascending.
    """
    authors = rec.get("authors") or []
    auth_seq = tuple(_author_sort_tuple(a) for a in authors) if authors else (("", ""),)
    yr_raw = str(rec.get("year") or "").strip()
    yr_key = (0, int(yr_raw)) if yr_raw.isdigit() else (1, yr_raw)
    suf = (rec.get("year_suffix") or "").strip().lower()
    title = (rec.get("title") or "").strip().lower()
    return (auth_seq, yr_key, suf, title)


def assign_author_year_suffixes(records: list[dict], style: str = "apa7") -> list[dict]:
    """
    Clear previous year_suffix on all records (idempotent), then group by the actual
    in-text author display label + publication year under the target style.
    Assigns 'a', 'b', 'c', ... ONLY when >= 2 distinct canonical_ids share the exact
    same in-text author label and year, ordered identically to author_year_sort_key().
    """
    st = normalize_style_name(style)
    groups = {}
    for idx, rec in enumerate(records or []):
        rec["year_suffix"] = ""
        lbl = _intext_author_display_label(rec, style=st).lower()
        yr = str(rec.get("year") or "").strip()
        if lbl and yr:
            groups.setdefault((lbl, yr), []).append((idx, rec))

    for _k, items in groups.items():
        distinct_cids = {
            (r.get("canonical_id") or r.get("record_id") or str(i))
            for i, r in items
        }
        if len(distinct_cids) >= 2:
            items_sorted = sorted(items, key=lambda x: (author_year_sort_key(x[1]), x[0]))
            cid_to_suf = {}
            for _orig_idx, rec in items_sorted:
                cid = rec.get("canonical_id") or rec.get("record_id") or str(_orig_idx)
                if cid not in cid_to_suf:
                    s_idx = len(cid_to_suf)
                    cid_to_suf[cid] = chr(ord("a") + s_idx) if s_idx < 26 else f"z{s_idx}"
                rec["year_suffix"] = cid_to_suf[cid]
    return records


def _compress_numeric_list(nums: list[int], dash: str = "-", joiner: str = ", ", wrap_each: bool = False) -> str:
    if not nums:
        return ""
    uniq = sorted(set(int(x) for x in nums))
    ranges = []
    start = prev = uniq[0]
    for n in uniq[1:]:
        if n == prev + 1:
            prev = n
        else:
            ranges.append((start, prev))
            start = prev = n
    ranges.append((start, prev))

    tokens = []
    for a, b in ranges:
        if b - a >= 2:
            if wrap_each:
                tokens.append(f"[{a}]{dash}[{b}]")
            else:
                tokens.append(f"{a}{dash}{b}")
        elif b == a + 1:
            if wrap_each:
                tokens.append(f"[{a}]{joiner}[{b}]")
            else:
                tokens.append(f"{a}{joiner}{b}")
        else:
            tokens.append(f"[{a}]" if wrap_each else f"{a}")
    return joiner.join(tokens)


def format_intext_citation(
    records: list[dict],
    style: str,
    numbers: list[int] | None = None,
    narrative: bool = False,
) -> str:
    """Format in-text citation marker(s) for any of the 6 supported styles."""
    st = normalize_style_name(style)
    if st in ("gbt7714_numeric", "springer_lncs"):
        nums = numbers or [i + 1 for i in range(len(records))]
        return "[" + _compress_numeric_list(nums, dash="-", joiner=", ") + "]"
    if st == "ieee":
        nums = numbers or [i + 1 for i in range(len(records))]
        if len(nums) == 1:
            return f"[{nums[0]}]"
        return _compress_numeric_list(nums, dash="–", joiner=", ", wrap_each=True)
    if st == "nature":
        nums = numbers or [i + 1 for i in range(len(records))]
        return "[" + _compress_numeric_list(nums, dash="-", joiner=",") + "]"
    if st == "vancouver":
        nums = numbers or [i + 1 for i in range(len(records))]
        return "(" + _compress_numeric_list(nums, dash="-", joiner=", ") + ")"

    # Author-Year styles: gbt7714_author_year & apa7
    if not records:
        return ""

    def _one_ay(rec, is_apa=False, is_narr=False):
        authors = rec.get("authors") or []
        is_zh = (rec.get("language") == "zh") or (authors and _author_is_cjk(authors[0]))
        yr = f"{rec.get('year') or 'n.d.'}{rec.get('year_suffix') or ''}"
        a1 = _first_author_surname_display(rec)
        a2 = _second_author_surname_display(rec)

        if len(authors) >= 3:
            auth_str = f"{a1}等" if is_zh else f"{a1} et al."
        elif len(authors) == 2:
            if is_zh:
                auth_str = f"{a1}和{a2}"
            elif is_narr:
                auth_str = f"{a1} and {a2}"
            else:
                auth_str = f"{a1} & {a2}"
        else:
            auth_str = a1

        if is_narr:
            return f"{auth_str} ({yr})"
        return (auth_str, yr)

    if st == "apa7" or st == "acl_acm":
        if narrative and len(records) == 1:
            return _one_ay(records[0], is_apa=True, is_narr=True)
        # APA7 sorts multiple in-text citations alphabetically matching bibliography order, separated by '; '
        items = sorted(records, key=author_year_sort_key)
        parts = []
        for r in items:
            au, yr = _one_ay(r, is_apa=True, is_narr=False)
            parts.append(f"{au}, {yr}")
        return "(" + "; ".join(parts) + ")"

    # gbt7714_author_year
    if narrative and len(records) == 1:
        return _one_ay(records[0], is_apa=False, is_narr=True)
    parts = []
    for r in records:
        au, yr = _one_ay(r, is_apa=False, is_narr=False)
        parts.append(f"{au}, {yr}")
    return "(" + "; ".join(parts) + ")"


# ----------------------------------------------------------------------
# Bibliography Entry Formatters (6 Styles)
# ----------------------------------------------------------------------

def _format_gbt7714_authors(authors: list[dict], is_zh: bool) -> str:
    if not authors:
        return ""
    fmt_list = [_format_author_gbt(a) for a in authors[:3]]
    res = ", ".join(fmt_list)
    if len(authors) > 3:
        res += ", 等" if is_zh else ", et al"
    return res


def _format_gbt7714_entry(rec: dict, index: int | None = None, author_year: bool = False) -> str:
    authors = rec.get("authors") or []
    is_zh = (rec.get("language") == "zh") or (authors and _author_is_cjk(authors[0]))
    auth_str = _format_gbt7714_authors(authors, is_zh)
    title = (rec.get("title") or "").strip()
    dcode = (rec.get("doc_type_code") or "J").strip()
    etype = rec.get("entry_type", "journal")
    yr = f"{rec.get('year') or ''}{rec.get('year_suffix') or ''}".strip() if author_year else str(rec.get("year") or "").strip()
    venue = (rec.get("venue") or "").strip()
    vol = (rec.get("volume") or "").strip()
    iss = (rec.get("issue") or "").strip()
    pages = (rec.get("pages") or "").strip()
    pub = (rec.get("publisher") or "").strip()
    loc = (rec.get("location") or "").strip()
    doi = (rec.get("doi") or "").strip()
    arxiv_id = (rec.get("arxiv_id") or "").strip()
    url = (rec.get("url") or "").strip()
    acc_date = (rec.get("access_date") or "").strip()

    prefix = f"[{index}] " if (index is not None and not author_year) else ""

    if author_year:
        head = f"{auth_str}. {yr}. {title}[{dcode}]" if (auth_str and yr) else (f"{auth_str}. {title}[{dcode}]" if auth_str else f"{title}[{dcode}]")
    else:
        head = f"{auth_str}. {title}[{dcode}]" if auth_str else f"{title}[{dcode}]"

    tail_parts = []
    if etype == "conference":
        if venue:
            tail_parts.append(f"//{venue}")
        pub_block = ": ".join(p for p in (loc, pub) if p)
        yp_parts = [p for p in (pub_block, yr) if p]
        if yp_parts:
            sec = ", ".join(yp_parts)
            if pages:
                sec += f": {pages}"
            tail_parts.append(sec)
        elif pages:
            tail_parts.append(pages)
        body = head + ". " + ". ".join(p.lstrip("/") if i == 0 and not p.startswith("//") else p for i, p in enumerate(tail_parts))
        if tail_parts and tail_parts[0].startswith("//"):
            body = head + tail_parts[0] + (". " + ". ".join(tail_parts[1:]) if len(tail_parts) > 1 else "")
    elif etype == "thesis":
        pub_block = ": ".join(p for p in (loc, pub) if p)
        yp = ", ".join(p for p in (pub_block, yr) if p)
        body = f"{head}. {yp}" if yp else head
    elif etype in ("electronic", "preprint"):
        meta = []
        if venue:
            meta.append(venue)
        if yr and not author_year:
            date_tag = f"({yr})" + (f"[{acc_date}]" if acc_date else "")
            meta.append(date_tag)
        elif acc_date:
            meta.append(f"[{acc_date}]")
        if arxiv_id and not doi:
            meta.append(f"arXiv:{arxiv_id}")
        if url:
            meta.append(url)
        body = f"{head}. " + ". ".join(meta) if meta else head
    elif etype == "book":
        pub_block = ": ".join(p for p in (loc, pub) if p)
        yp = ", ".join(p for p in (pub_block, yr) if p)
        if pages:
            yp = f"{yp}: {pages}" if yp else pages
        body = f"{head}. {yp}" if yp else head
    else:
        # Journal / default
        vip = ""
        if vol and iss:
            vip = f"{vol}({iss})"
        elif vol:
            vip = vol
        elif iss:
            vip = f"({iss})"

        y_vip = ", ".join(p for p in (yr if not author_year else "", vip) if p)
        if pages:
            y_vip = f"{y_vip}: {pages}" if y_vip else pages
        v_str = ", ".join(p for p in (venue, y_vip) if p)
        body = f"{head}. {v_str}" if v_str else head

    if doi:
        body = f"{body}. DOI:{doi}"
    elif url and etype not in ("electronic", "preprint") and "OL" in dcode:
        body = f"{body}. {url}"

    res = prefix + body.rstrip(".") + "."
    return _clean_punct_artifacts(res)


def _format_apa7_entry(rec: dict) -> str:
    authors = rec.get("authors") or []
    if authors:
        if len(authors) > 20:
            first19 = [_format_author_apa_nature(a) for a in authors[:19]]
            last1 = _format_author_apa_nature(authors[-1])
            auth_str = ", ".join(first19) + ", ... " + last1
        elif len(authors) == 1:
            auth_str = _format_author_apa_nature(authors[0])
        else:
            fmt_all = [_format_author_apa_nature(a) for a in authors]
            auth_str = ", ".join(fmt_all[:-1]) + ", & " + fmt_all[-1]
    else:
        auth_str = ""

    yr = f"{rec.get('year') or 'n.d.'}{rec.get('year_suffix') or ''}"
    title = (rec.get("title") or "").strip()
    venue = (rec.get("venue") or "").strip()
    vol = (rec.get("volume") or "").strip()
    iss = (rec.get("issue") or "").strip()
    pages = (rec.get("pages") or "").strip()
    pub = (rec.get("publisher") or "").strip()
    doi = (rec.get("doi") or "").strip()
    url = (rec.get("url") or "").strip()

    parts = []
    if auth_str:
        parts.append(f"{auth_str} ({yr}).")
    else:
        parts.append(f"({yr}).")
    if title:
        parts.append(f"{title}.")

    src_bits = []
    if venue:
        v_fmt = f"*{venue}*"
        if vol and iss:
            v_fmt += f", *{vol}*({iss})"
        elif vol:
            v_fmt += f", *{vol}*"
        elif iss:
            v_fmt += f" ({iss})"
        if pages:
            v_fmt += f", {pages}"
        src_bits.append(v_fmt + ".")
    elif pub:
        src_bits.append(pub + ".")
    if src_bits:
        parts.extend(src_bits)

    if doi:
        parts.append(f"https://doi.org/{doi}")
    elif url:
        parts.append(url)

    return _clean_punct_artifacts(" ".join(parts))


def _format_ieee_entry(rec: dict, index: int | None = None) -> str:
    authors = rec.get("authors") or []
    if authors:
        if len(authors) > 6:
            auth_str = _format_author_ieee(authors[0]) + " et al."
        elif len(authors) == 1:
            auth_str = _format_author_ieee(authors[0])
        elif len(authors) == 2:
            auth_str = f"{_format_author_ieee(authors[0])} and {_format_author_ieee(authors[1])}"
        else:
            fmt_all = [_format_author_ieee(a) for a in authors]
            auth_str = ", ".join(fmt_all[:-1]) + ", and " + fmt_all[-1]
    else:
        auth_str = ""

    title = (rec.get("title") or "").strip()
    venue = (rec.get("venue") or "").strip()
    vol = (rec.get("volume") or "").strip()
    iss = (rec.get("issue") or "").strip()
    pages = (rec.get("pages") or "").strip().replace("-", "–")
    yr = (rec.get("year") or "").strip()
    doi = (rec.get("doi") or "").strip()

    prefix = f"[{index}] " if index is not None else ""
    segs = []
    if auth_str:
        segs.append(auth_str)
    if title:
        segs.append(f'"{title},"')
    if venue:
        segs.append(f"*{venue}*")
    if vol:
        segs.append(f"vol. {vol}")
    if iss:
        segs.append(f"no. {iss}")
    if pages:
        segs.append(f"pp. {pages}")
    if yr:
        segs.append(yr)
    if doi:
        segs.append(f"doi: {doi}")

    # Join properly avoiding double comma after title
    body = ""
    for seg in segs:
        if not body:
            body = seg
        elif body.endswith(',"'):
            body += " " + seg
        else:
            body += ", " + seg
    return _clean_punct_artifacts(prefix + body.rstrip(".,") + ".")


def _format_nature_entry(rec: dict, index: int | None = None) -> str:
    authors = rec.get("authors") or []
    if authors:
        if len(authors) > 5:
            auth_str = _format_author_apa_nature(authors[0]) + " *et al.*"
        elif len(authors) == 1:
            auth_str = _format_author_apa_nature(authors[0])
        else:
            fmt_all = [_format_author_apa_nature(a) for a in authors]
            auth_str = ", ".join(fmt_all[:-1]) + " & " + fmt_all[-1]
    else:
        auth_str = ""

    title = (rec.get("title") or "").strip()
    venue = (rec.get("venue_abbrev") or rec.get("venue") or "").strip()
    vol = (rec.get("volume") or "").strip()
    pages = (rec.get("pages") or "").strip().replace("-", "–")
    yr = (rec.get("year") or "").strip()

    prefix = f"{index}. " if index is not None else ""
    parts = []
    if auth_str:
        if auth_str.endswith("*et al.*"):
            parts.append(auth_str)
        else:
            parts.append(auth_str.rstrip(".") + ".")
    if title:
        parts.append(title.rstrip(".") + ".")

    tail = ""
    if venue:
        tail = f"*{venue}*"
    if vol:
        tail += f" **{vol}**" if tail else f"**{vol}**"
    if pages:
        tail += f", {pages}" if tail else pages
    if yr:
        tail += f" ({yr})" if tail else f"({yr})"
    if tail:
        parts.append(tail + ".")

    return _clean_punct_artifacts(prefix + " ".join(parts))


def _format_vancouver_entry(rec: dict, index: int | None = None) -> str:
    authors = rec.get("authors") or []
    if authors:
        if len(authors) > 6:
            auth_str = ", ".join(_format_author_vancouver(a) for a in authors[:6]) + ", et al"
        else:
            auth_str = ", ".join(_format_author_vancouver(a) for a in authors)
    else:
        auth_str = ""

    title = (rec.get("title") or "").strip()
    venue = (rec.get("venue_abbrev") or rec.get("venue") or "").strip()
    yr = (rec.get("year") or "").strip()
    vol = (rec.get("volume") or "").strip()
    iss = (rec.get("issue") or "").strip()
    pages = (rec.get("pages") or "").strip()

    prefix = f"{index}. " if index is not None else ""
    parts = []
    if auth_str:
        if auth_str.endswith("*et al.*"):
            parts.append(auth_str)
        else:
            parts.append(auth_str.rstrip(".") + ".")
    if title:
        parts.append(title.rstrip(".") + ".")
    if venue:
        parts.append(venue.rstrip(".") + ".")

    vip = ""
    if vol and iss:
        vip = f"{vol}({iss})"
    elif vol:
        vip = vol
    elif iss:
        vip = f"({iss})"
    tail = yr
    if vip:
        tail = f"{tail};{vip}" if tail else vip
    if pages:
        tail = f"{tail}:{pages}" if tail else pages
    if tail:
        parts.append(tail + ".")

    return _clean_punct_artifacts(prefix + " ".join(parts))


def format_bibliography_entry(rec: dict, style: str, index: int | None = None, language: str = "zh") -> str:
    """Format a single ReferenceRecord according to the target style."""
    st = normalize_style_name(style, language=language)
    if st == "gbt7714_numeric":
        return _format_gbt7714_entry(rec, index=index, author_year=False)
    if st == "gbt7714_author_year":
        return _format_gbt7714_entry(rec, index=None, author_year=True)
    if st in ("apa7", "acl_acm"):
        return _format_apa7_entry(rec)
    if st in ("ieee", "springer_lncs"):
        return _format_ieee_entry(rec, index=index)
    if st == "nature":
        return _format_nature_entry(rec, index=index)
    if st == "vancouver":
        return _format_vancouver_entry(rec, index=index)
    return _format_gbt7714_entry(rec, index=index, author_year=False)


# ----------------------------------------------------------------------
# Lossless Multi-Format Exporters (BibTeX / RIS / CSL-JSON)
# ----------------------------------------------------------------------

def _make_bib_key(rec: dict, used_keys: set) -> str:
    # Prefer existing clean cite_key
    for ck in (rec.get("cite_keys") or []):
        clean = re.sub(r"[^A-Za-z0-9_:\-]", "", str(ck))
        if clean and not clean.startswith(("ref_", "ris_", "enw_", "cnki_", "csl_")) and clean not in used_keys:
            used_keys.add(clean)
            return clean

    authors = rec.get("authors") or []
    fam = (authors[0].get("family") or "anon") if authors else "anon"
    if CJK_RE.search(fam):
        fam_ascii = "ref"
    else:
        fam_ascii = re.sub(r"[^A-Za-z0-9]", "", fam).lower() or "anon"
    yr = (rec.get("year") or "nd") + (rec.get("year_suffix") or "")
    base = f"{fam_ascii}{yr}"
    cand = base
    n = 2
    while cand in used_keys:
        cand = f"{base}_{n}"
        n += 1
    used_keys.add(cand)
    return cand


def _bib_escape(val: str) -> str:
    return str(val or "").replace("&", r"\&").replace("%", r"\%")


def export_bibtex(records: list[dict]) -> str:
    type_map = {
        "journal": "article",
        "conference": "inproceedings",
        "book": "book",
        "thesis": "phdthesis",
        "report": "techreport",
        "preprint": "misc",
        "electronic": "online",
        "standard": "misc",
        "patent": "misc",
        "other": "misc",
    }
    used = set()
    blocks = []
    for rec in (records or []):
        btype = type_map.get(rec.get("entry_type", "other"), "misc")
        bkey = _make_bib_key(rec, used)
        fields = []
        if rec.get("authors"):
            a_str = " and ".join(
                (a.get("raw") if _author_is_cjk(a) else f"{a.get('family', '')}, {a.get('given', '')}".strip(", "))
                for a in rec["authors"]
            )
            fields.append(("author", a_str))
        if rec.get("title"):
            fields.append(("title", f"{{{_bib_escape(rec['title'])}}}"))
        if rec.get("venue"):
            v_key = "booktitle" if btype == "inproceedings" else "journal"
            fields.append((v_key, _bib_escape(rec["venue"])))
        if rec.get("year"):
            fields.append(("year", rec["year"]))
        if rec.get("volume"):
            fields.append(("volume", rec["volume"]))
        if rec.get("issue"):
            fields.append(("number", rec["issue"]))
        if rec.get("pages"):
            fields.append(("pages", rec["pages"].replace("-", "--")))
        if rec.get("publisher"):
            fields.append(("publisher", _bib_escape(rec["publisher"])))
        if rec.get("location"):
            fields.append(("address", _bib_escape(rec["location"])))
        if rec.get("doi"):
            fields.append(("doi", rec["doi"]))
        if rec.get("arxiv_id"):
            fields.append(("eprint", rec["arxiv_id"]))
            fields.append(("archivePrefix", "arXiv"))
        if rec.get("url"):
            fields.append(("url", rec["url"]))

        lines = [f"@{btype}{{{bkey},"]
        for fk, fv in fields:
            lines.append(f"  {fk} = {{{fv}}},")
        lines.append("}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def export_ris(records: list[dict]) -> str:
    ty_map = {
        "journal": "JOUR",
        "conference": "CONF",
        "book": "BOOK",
        "thesis": "THES",
        "report": "RPRT",
        "preprint": "UNPB",
        "electronic": "ELEC",
        "standard": "STAND",
        "patent": "PAT",
        "other": "GEN",
    }
    blocks = []
    for rec in (records or []):
        ty = ty_map.get(rec.get("entry_type", "other"), "GEN")
        lines = [f"TY  - {ty}"]
        if rec.get("canonical_id"):
            lines.append(f"ID  - {rec['canonical_id']}")
        for a in (rec.get("authors") or []):
            nm = a.get("raw") if _author_is_cjk(a) else f"{a.get('family', '')}, {a.get('given', '')}".strip(", ")
            if nm:
                lines.append(f"AU  - {nm}")
        if rec.get("title"):
            lines.append(f"TI  - {rec['title']}")
        if rec.get("venue"):
            lines.append(f"JO  - {rec['venue']}")
        if rec.get("year"):
            lines.append(f"PY  - {rec['year']}")
        if rec.get("volume"):
            lines.append(f"VL  - {rec['volume']}")
        if rec.get("issue"):
            lines.append(f"IS  - {rec['issue']}")
        if rec.get("pages"):
            pg = rec["pages"]
            if "-" in pg:
                sp, ep = pg.split("-", 1)
                if sp:
                    lines.append(f"SP  - {sp}")
                if ep:
                    lines.append(f"EP  - {ep}")
            else:
                lines.append(f"SP  - {pg}")
        if rec.get("publisher"):
            lines.append(f"PB  - {rec['publisher']}")
        if rec.get("doi"):
            lines.append(f"DO  - {rec['doi']}")
        if rec.get("url"):
            lines.append(f"UR  - {rec['url']}")
        if rec.get("abstract"):
            lines.append(f"AB  - {rec['abstract']}")
        lines.append("ER  - ")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def export_csl_json(records: list[dict]) -> str:
    csl_type_map = {
        "journal": "article-journal",
        "conference": "paper-conference",
        "book": "book",
        "thesis": "thesis",
        "report": "report",
        "preprint": "article",
        "electronic": "webpage",
        "standard": "standard",
        "patent": "patent",
        "other": "document",
    }
    items = []
    for rec in (records or []):
        obj = {
            "id": rec.get("canonical_id") or rec.get("record_id") or "",
            "type": csl_type_map.get(rec.get("entry_type", "other"), "document"),
            "title": rec.get("title", ""),
        }
        if rec.get("authors"):
            obj["author"] = [
                {"literal": a["raw"]} if _author_is_cjk(a) else {"family": a.get("family", ""), "given": a.get("given", "")}
                for a in rec["authors"]
            ]
        if rec.get("year") and str(rec["year"]).isdigit():
            obj["issued"] = {"date-parts": [[int(rec["year"])]]}
        if rec.get("venue"):
            obj["container-title"] = rec["venue"]
        if rec.get("volume"):
            obj["volume"] = rec["volume"]
        if rec.get("issue"):
            obj["issue"] = rec["issue"]
        if rec.get("pages"):
            obj["page"] = rec["pages"]
        if rec.get("publisher"):
            obj["publisher"] = rec["publisher"]
        if rec.get("doi"):
            obj["DOI"] = rec["doi"]
        if rec.get("url"):
            obj["URL"] = rec["url"]
        if rec.get("abstract"):
            obj["abstract"] = rec["abstract"]
        items.append(obj)
    return json.dumps(items, ensure_ascii=False, indent=2) + "\n"


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="6-Style Citation Formatter & Exporter")
    parser.add_argument("--records-json", required=True)
    parser.add_argument("--style", default="gbt7714_numeric")
    args = parser.parse_args()
    with open(args.records_json, "r", encoding="utf-8") as f:
        data = json.load(f)
    recs = data.get("canonical_records", data.get("records", data)) if isinstance(data, dict) else data
    assign_author_year_suffixes(recs)
    for i, r in enumerate(recs, 1):
        print(format_bibliography_entry(r, args.style, index=i))


if __name__ == "__main__":
    main()
