#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
bib_parser.py - Pure Python Standard-Library Multi-Format Bibliography Parser.
Supports:
  - BibTeX (.bib) via brace-depth state machine (@string macros, # concat, LaTeX accents)
  - RIS (.ris)
  - EndNote (.enw and EndNote XML)
  - CNKI exports (RefWorks/NoteExpress tags & plain-text GB/T 7714 lines)
  - CSL-JSON (.json)
  - JATS XML (<ref-list>) and LaTeX (\\begin{thebibliography} / \\bibitem)
  - Plain-text fallback reference list parser
Top-level imports are strictly restricted to Python standard library.
"""

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
DOI_CLEAN_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+")
ARXIV_RE = re.compile(r"(?:arxiv\s*[:/]\s*|10\.48550/arXiv\.)([0-9]{4}\.[0-9]{4,5}(?:v\d+)?|[a-z\-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)", re.I)
YEAR_RE = re.compile(r"\b(1[89]\d{2}|20[0-3]\d)\b")

_LATEX_ACCENTS = [
    (r"\{\\'a\}|\\'a|\\'\{a\}", "á"), (r"\{\\'e\}|\\'e|\\'\{e\}", "é"),
    (r"\{\\'i\}|\\'i|\\'\{i\}", "í"), (r"\{\\'o\}|\\'o|\\'\{o\}", "ó"),
    (r"\{\\'u\}|\\'u|\\'\{u\}", "ú"), (r"\{\\'A\}|\\'A|\\'\{A\}", "Á"),
    (r"\{\\'E\}|\\'E|\\'\{E\}", "É"), (r"\{\\'c\}|\\'c|\\'\{c\}", "ć"),
    (r"\{\\'n\}|\\'n|\\'\{n\}", "ń"), (r"\{\\`a\}|\\`a|\\`\{a\}", "à"),
    (r"\{\\`e\}|\\`e|\\`\{e\}", "è"), (r"\{\\`o\}|\\`o|\\`\{o\}", "ò"),
    (r"\{\\`u\}|\\`u|\\`\{u\}", "ù"), (r'\{\\"a\}|\\"a|\\\"\{a\}', "ä"),
    (r'\{\\"e\}|\\"e|\\\"\{e\}', "ë"), (r'\{\\"i\}|\\"i|\\\"\{i\}', "ï"),
    (r'\{\\"o\}|\\"o|\\\"\{o\}', "ö"), (r'\{\\"u\}|\\"u|\\\"\{u\}', "ü"),
    (r'\{\\"A\}|\\"A|\\\"\{A\}', "Ä"), (r'\{\\"O\}|\\"O|\\\"\{O\}', "Ö"),
    (r'\{\\"U\}|\\"U|\\\"\{U\}', "Ü"), (r"\{\\~n\}|\\~n|\\~\{n\}", "ñ"),
    (r"\{\\~a\}|\\~a|\\~\{a\}", "ã"), (r"\{\\~o\}|\\~o|\\~\{o\}", "õ"),
    (r"\{\\^e\}|\\^e|\\^\{e\}", "ê"), (r"\{\\^a\}|\\^a|\\^\{a\}", "â"),
    (r"\{\\^o\}|\\^o|\\^\{o\}", "ô"), (r"\{\\c\{c\}\}|\\c c", "ç"),
    (r"\{\\ss\}|\\ss\b", "ß"), (r"\{\\aa\}|\\aa\b", "å"),
    (r"\{\\o\}|\\o\b", "ø"), (r"\{\\l\}|\\l\b", "ł"),
    (r"\\&", "&"), (r"\\%", "%"), (r"\\_", "_"), (r"\\#", "#"),
    (r"\\textendash\b", "–"), (r"\\textemdash\b", "—"),
]

_ENTRY_TYPE_MAP = {
    "article": ("journal", "J"),
    "jour": ("journal", "J"),
    "journal": ("journal", "J"),
    "journal article": ("journal", "J"),
    "journal-article": ("journal", "J"),
    "article-journal": ("journal", "J"),
    "inproceedings": ("conference", "C"),
    "conference": ("conference", "C"),
    "conf": ("conference", "C"),
    "cpaper": ("conference", "C"),
    "paper-conference": ("conference", "C"),
    "conference paper": ("conference", "C"),
    "proceedings": ("conference", "C"),
    "book": ("book", "M"),
    "inbook": ("book", "M"),
    "incollection": ("book", "M"),
    "chap": ("book", "M"),
    "chapter": ("book", "M"),
    "book section": ("book", "M"),
    "phdthesis": ("thesis", "D"),
    "mastersthesis": ("thesis", "D"),
    "thesis": ("thesis", "D"),
    "thes": ("thesis", "D"),
    "dissertation": ("thesis", "D"),
    "techreport": ("report", "R"),
    "report": ("report", "R"),
    "rprt": ("report", "R"),
    "standard": ("standard", "S"),
    "patent": ("patent", "P"),
    "pat": ("patent", "P"),
    "preprint": ("preprint", "EB/OL"),
    "unpublished": ("preprint", "EB/OL"),
    "online": ("electronic", "EB/OL"),
    "electronic": ("electronic", "EB/OL"),
    "elec": ("electronic", "EB/OL"),
    "webpage": ("electronic", "EB/OL"),
    "misc": ("other", "Z"),
    "gen": ("other", "Z"),
}

_REQUIRED_FIELDS_BY_TYPE = {
    "journal": ("title", "authors", "year", "venue", "volume", "pages"),
    "conference": ("title", "authors", "year", "venue"),
    "book": ("title", "authors", "year", "publisher"),
    "thesis": ("title", "authors", "year", "publisher"),
    "report": ("title", "authors", "year"),
    "standard": ("title", "year"),
    "patent": ("title", "authors", "year"),
    "preprint": ("title", "authors", "year"),
    "electronic": ("title", "url"),
    "other": ("title", "year"),
}


def decode_latex_accents(text: str) -> str:
    """Convert common LaTeX accent commands and dashes into clean Unicode."""
    if not text:
        return ""
    s = str(text)
    for pat, rep in _LATEX_ACCENTS:
        s = re.sub(pat, rep, s)
    s = s.replace("---", "—").replace("--", "–")
    # Strip protective outer braces around capitalized words while keeping math intact
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"\{([^{}$\\]+)\}", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def normalize_doi(raw: str) -> str:
    """Normalize DOI by stripping URL/prefix and trailing punctuation, lowercased."""
    if not raw:
        return ""
    s = str(raw).strip()
    s = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s, flags=re.I)
    s = re.sub(r"^doi\s*[:=]\s*", "", s, flags=re.I).strip()
    m = DOI_CLEAN_RE.search(s)
    if m:
        doi = m.group(0).rstrip(".,;)}>]\"' ")
        return doi.lower()
    return s.rstrip(".,;)}>]\"' ").lower()


def normalize_arxiv(raw: str) -> str:
    """Extract normalized arXiv identifier (without version suffix for matching)."""
    if not raw:
        return ""
    m = ARXIV_RE.search(str(raw).strip())
    if m:
        aid = m.group(1).lower()
        return re.sub(r"v\d+$", "", aid)
    return ""


def detect_text_language(text: str) -> str:
    if not text:
        return "en"
    cjk = len(CJK_CHAR_RE.findall(text))
    en = len(re.findall(r"[A-Za-z]{2,}", text))
    if cjk >= 2 and en >= 4 and cjk / max(1, en) >= 0.2:
        return "mixed"
    if cjk >= 2 and cjk >= en * 0.4:
        return "zh"
    return "en"


def parse_author_name(raw: str) -> dict:
    """
    Parse an individual author string into {family, given, raw, is_cjk}.
    Handles: '张三', 'Zhang, San', 'San Zhang', 'J. A. Smith', 'SMITH J A'.
    """
    s = decode_latex_accents(raw or "").strip().strip(",;")
    if not s:
        return {"family": "", "given": "", "raw": "", "is_cjk": False}

    # Chinese / CJK personal name
    if CJK_CHAR_RE.search(s) and not re.search(r"[A-Za-z]", s):
        compact = re.sub(r"\s+", "", s)
        # Handle 2-char compound surnames if recognizable, else 1-char surname
        compound_surnames = ("欧阳", "司马", "上官", "诸葛", "东方", "皇甫", "令狐", "夏侯", "公孙")
        if len(compact) >= 3 and compact[:2] in compound_surnames:
            return {"family": compact[:2], "given": compact[2:], "raw": s, "is_cjk": True}
        if len(compact) >= 2:
            return {"family": compact[0], "given": compact[1:], "raw": s, "is_cjk": True}
        return {"family": compact, "given": "", "raw": s, "is_cjk": True}

    # Format: "Family, Given" or "SMITH, J. A."
    if "," in s:
        parts = [p.strip() for p in s.split(",", 1)]
        fam = parts[0]
        giv = parts[1] if len(parts) > 1 else ""
        return {"family": fam, "given": giv, "raw": s, "is_cjk": bool(CJK_CHAR_RE.search(s))}

    tokens = s.split()
    if len(tokens) == 1:
        return {"family": tokens[0], "given": "", "raw": s, "is_cjk": bool(CJK_CHAR_RE.search(s))}

    # Format: "SMITH J A" or "SMITH JA" (GB/T 7714 uppercase surname first)
    if (
        tokens[0].isupper()
        and len(tokens[0]) >= 2
        and all(re.fullmatch(r"[A-Z]{1,3}\.?", t) for t in tokens[1:])
    ):
        fam = tokens[0].title()
        giv = " ".join(tokens[1:])
        return {"family": fam, "given": giv, "raw": s, "is_cjk": False}

    # Format: "San Zhang" or "J. A. Smith" -> last token is family name
    # Preserve multi-word lowercase particles like "van der Waals" or "de Vries"
    particles = {"van", "von", "de", "del", "della", "der", "la", "le", "di", "da"}
    fam_idx = len(tokens) - 1
    while fam_idx > 1 and tokens[fam_idx - 1].lower() in particles:
        fam_idx -= 1
    fam = " ".join(tokens[fam_idx:])
    giv = " ".join(tokens[:fam_idx])
    return {"family": fam, "given": giv, "raw": s, "is_cjk": bool(CJK_CHAR_RE.search(s))}


def _split_author_list(raw_authors, is_bibtex=False):
    if not raw_authors:
        return []
    if isinstance(raw_authors, list):
        items = []
        for a in raw_authors:
            if isinstance(a, dict):
                if "raw" in a and ("family" in a or "given" in a):
                    items.append(a)
                else:
                    fam = str(a.get("family") or "").strip()
                    giv = str(a.get("given") or "").strip()
                    lit = str(a.get("literal") or a.get("name") or "").strip()
                    if fam or giv:
                        raw_s = f"{fam}, {giv}".strip(", ")
                        items.append({"family": fam, "given": giv, "raw": raw_s, "is_cjk": bool(CJK_CHAR_RE.search(raw_s))})
                    elif lit:
                        items.append(parse_author_name(lit))
            elif isinstance(a, str) and a.strip():
                items.append(parse_author_name(a))
        return [x for x in items if x.get("raw") or x.get("family")]

    txt = str(raw_authors).strip()
    if is_bibtex:
        chunks = re.split(r"\s+and\s+", txt, flags=re.I)
    else:
        if ";" in txt:
            chunks = [c.strip() for c in txt.split(";")]
        elif re.search(r"[\u4e00-\u9fff]", txt):
            chunks = [c.strip() for c in re.split(r"[,，、;；]|\s+和\s+|\s+与\s+", txt)]
        elif " and " in txt.lower():
            # e.g. "Smith, J. and Doe, A." or "J. Smith, A. Doe, and B. Lee"
            tmp = re.split(r"\s+and\s+", txt, flags=re.I)
            chunks = []
            for seg in tmp:
                # Only split comma if not "Family, Given"
                if re.search(r"[A-Za-z]+\s*,\s*[A-Z]\.?", seg) and seg.count(",") == 1:
                    chunks.append(seg.strip())
                else:
                    chunks.extend([c.strip() for c in seg.split(",") if c.strip()])
        else:
            # Comma-separated "A. Smith, B. Jones" vs single "Smith, J."
            if txt.count(",") == 1 and len(txt.split(",")[1].strip().split()) <= 2:
                chunks = [txt]
            else:
                chunks = [c.strip() for c in txt.split(",") if c.strip()]

    out = []
    for c in chunks:
        c = re.sub(r"^(?:et\s+al\.?|等)$", "", c.strip(), flags=re.I).strip()
        if not c or c.lower() in ("et al", "et al.", "等"):
            continue
        out.append(parse_author_name(c))
    return out


def _infer_entry_and_doc_type(raw_type: str, venue: str = "", doi: str = "", url: str = "", arxiv_id: str = ""):
    rt = (raw_type or "").strip().lower()
    entry_type, doc_code = _ENTRY_TYPE_MAP.get(rt, ("other", "Z"))
    if entry_type == "other":
        v_low = (venue or "").lower()
        if arxiv_id or "arxiv" in v_low or "biorxiv" in v_low or "medrxiv" in v_low or "10.48550/" in (doi or "").lower():
            entry_type, doc_code = "preprint", "EB/OL"
        elif any(k in v_low for k in ("proceedings", "conference", "symposium", "workshop", "icml", "neurips", "cvpr", "acl", "aaai", "会议")):
            entry_type, doc_code = "conference", "C"
        elif venue:
            entry_type, doc_code = "journal", "J"
        elif url:
            entry_type, doc_code = "electronic", "EB/OL"
    if entry_type == "journal" and url and not (doi or venue):
        doc_code = "J/OL"
    if (arxiv_id or "arxiv" in (venue or "").lower() or "10.48550/" in (doi or "").lower()) and entry_type in ("other", "electronic", "preprint"):
        entry_type, doc_code = "preprint", "EB/OL"
    return entry_type, doc_code


def _finalize_record(rec: dict) -> dict:
    """Ensure full ReferenceRecord schema, normalize identifiers, infer language & missing_fields."""
    defaults = {
        "record_id": "",
        "canonical_id": "",
        "entry_type": "other",
        "doc_type_code": "Z",
        "title": "",
        "title_alt": "",
        "authors": [],
        "year": "",
        "year_suffix": "",
        "venue": "",
        "venue_abbrev": "",
        "volume": "",
        "issue": "",
        "pages": "",
        "publisher": "",
        "location": "",
        "doi": "",
        "arxiv_id": "",
        "pmid": "",
        "isbn": "",
        "url": "",
        "access_date": "",
        "abstract": "",
        "language": "en",
        "cite_keys": [],
        "source_file": "",
        "source_format": "plain_text",
        "source_locator": "",
        "raw_entry": "",
        "field_provenance": {},
        "missing_fields": [],
        "parse_warnings": [],
    }
    out = {**defaults, **rec}

    out["title"] = decode_latex_accents(out["title"]).strip().rstrip(".")
    out["title_alt"] = decode_latex_accents(out["title_alt"]).strip().rstrip(".")
    out["venue"] = decode_latex_accents(out["venue"]).strip()
    out["publisher"] = decode_latex_accents(out["publisher"]).strip()
    out["location"] = decode_latex_accents(out["location"]).strip()
    out["pages"] = re.sub(r"\s*[–—−-]+\s*", "-", str(out["pages"] or "").strip())
    out["doi"] = normalize_doi(out["doi"])

    # Extract arXiv ID from doi/url/venue/eprint if not explicitly set
    if not out["arxiv_id"]:
        for probe in (out["doi"], out["url"], out["venue"], out["raw_entry"]):
            aid = normalize_arxiv(probe)
            if aid:
                out["arxiv_id"] = aid
                break
    else:
        out["arxiv_id"] = normalize_arxiv("arXiv:" + str(out["arxiv_id"])) or str(out["arxiv_id"]).strip().lower()

    if out["year"]:
        ym = YEAR_RE.search(str(out["year"]))
        out["year"] = ym.group(1) if ym else str(out["year"]).strip()

    etype, dcode = _infer_entry_and_doc_type(
        out.get("entry_type"), out.get("venue"), out.get("doi"), out.get("url"), out.get("arxiv_id")
    )
    out["entry_type"] = etype
    if not rec.get("doc_type_code"):
        out["doc_type_code"] = dcode

    # Language inference from title + venue + authors
    lang_probe = " ".join([
        out["title"],
        out["venue"],
        " ".join(a.get("raw", "") for a in out["authors"][:3]),
    ])
    out["language"] = detect_text_language(lang_probe)

    # Field provenance
    prov = dict(out.get("field_provenance") or {})
    src_tag = f"{out['source_format']}:{out['source_locator'] or out['record_id']}"
    for fk in ("title", "authors", "year", "venue", "volume", "issue", "pages", "publisher", "doi", "arxiv_id", "url", "abstract"):
        if out.get(fk) and fk not in prov:
            prov[fk] = src_tag
    out["field_provenance"] = prov

    # Missing required fields audit
    req = _REQUIRED_FIELDS_BY_TYPE.get(out["entry_type"], ("title", "year"))
    missing = [f for f in req if not out.get(f)]
    out["missing_fields"] = missing
    return out


# ----------------------------------------------------------------------
# 1. BibTeX Brace-Depth State Machine Parser
# ----------------------------------------------------------------------

def _read_bib_value(text: str, pos: int, macros: dict):
    """Parse a BibTeX field value (supporting {...}, "...", bare tokens, and # concatenation)."""
    n = len(text)
    parts = []
    while pos < n:
        while pos < n and text[pos].isspace():
            pos += 1
        if pos >= n:
            break
        ch = text[pos]
        if ch == "{":
            depth = 1
            pos += 1
            start = pos
            while pos < n and depth > 0:
                if text[pos] == "\\" and pos + 1 < n:
                    pos += 2
                    continue
                if text[pos] == "{":
                    depth += 1
                elif text[pos] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                pos += 1
            if depth != 0:
                raise ValueError("Unclosed '{' in BibTeX field value")
            parts.append(text[start:pos])
            pos += 1
        elif ch == '"':
            pos += 1
            start = pos
            depth = 0
            while pos < n:
                if text[pos] == "\\" and pos + 1 < n:
                    pos += 2
                    continue
                if text[pos] == "{":
                    depth += 1
                elif text[pos] == "}":
                    depth = max(0, depth - 1)
                elif text[pos] == '"' and depth == 0:
                    break
                pos += 1
            if pos >= n:
                raise ValueError('Unclosed \'"\' in BibTeX field value')
            parts.append(text[start:pos])
            pos += 1
        else:
            start = pos
            while pos < n and text[pos] not in (",", "}", ")", "#", "\r", "\n"):
                pos += 1
            tok = text[start:pos].strip()
            parts.append(macros.get(tok.lower(), tok))

        while pos < n and text[pos].isspace():
            pos += 1
        if pos < n and text[pos] == "#":
            pos += 1
            continue
        break
    return "".join(parts), pos


def _parse_bibtex(text: str, source_file: str = ""):
    records = []
    warnings = []
    macros = {
        "jan": "January", "feb": "February", "mar": "March", "apr": "April",
        "may": "May", "jun": "June", "jul": "July", "aug": "August",
        "sep": "September", "oct": "October", "nov": "November", "dec": "December",
    }
    n = len(text)
    pos = 0
    seq = 0

    while pos < n:
        at_idx = text.find("@", pos)
        if at_idx == -1:
            break
        pos = at_idx + 1
        m_type = re.match(r"([A-Za-z]+)\s*([{(])", text[pos:])
        if not m_type:
            continue
        etype = m_type.group(1).lower()
        open_ch = m_type.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        pos += m_type.end()

        # Scan full entry body by brace/paren depth
        body_start = pos
        depth = 1
        in_quote = False
        while pos < n and depth > 0:
            c = text[pos]
            if c == "\\" and pos + 1 < n:
                pos += 2
                continue
            if c == '"' and depth == 1:
                in_quote = not in_quote
            elif not in_quote:
                if c == open_ch:
                    depth += 1
                elif c == close_ch:
                    depth -= 1
                    if depth == 0:
                        break
                elif c == "@" and depth == 1:
                    # Recover if previous entry forgot closing brace before next @type{
                    break
            pos += 1

        if depth != 0:
            snippet = text[at_idx : min(n, at_idx + 80)].replace("\n", " ")
            warnings.append(f"Corrupt BibTeX entry near offset {at_idx}: unclosed '{open_ch}' ({snippet}...)")
            # Try to advance past the broken header so remaining entries still parse
            next_at = text.find("\n@", at_idx + 1)
            pos = next_at if next_at != -1 else n
            continue

        body = text[body_start:pos]
        raw_entry = text[at_idx : pos + 1]
        pos += 1

        if etype in ("comment", "preamble"):
            continue
        if etype == "string":
            # Parse key = value
            eq_idx = body.find("=")
            if eq_idx != -1:
                m_key = body[:eq_idx].strip().lower()
                try:
                    m_val, _ = _read_bib_value(body, eq_idx + 1, macros)
                    macros[m_key] = m_val
                except Exception as se:
                    warnings.append(f"Failed @string macro {m_key}: {se}")
            continue

        # Regular BibTeX entry: cite_key, field1 = val1, ...
        comma_idx = body.find(",")
        if comma_idx == -1:
            warnings.append(f"Corrupt BibTeX @{etype} entry missing cite key comma near offset {at_idx}")
            continue
        cite_key = body[:comma_idx].strip()
        if not cite_key or "=" in cite_key:
            warnings.append(f"Invalid BibTeX cite key '{cite_key}' near offset {at_idx}")
            continue

        fields = {}
        fpos = comma_idx + 1
        blen = len(body)
        entry_broken = False
        while fpos < blen:
            while fpos < blen and body[fpos] in " \t\r\n,":
                fpos += 1
            if fpos >= blen:
                break
            eq_idx = body.find("=", fpos)
            if eq_idx == -1:
                leftover = body[fpos:].strip()
                if leftover:
                    warnings.append(f"Trailing unparsed text in @{etype}{{{cite_key}}}: {leftover[:40]}")
                break
            fname = body[fpos:eq_idx].strip().lower()
            if not re.fullmatch(r"[a-zA-Z0-9_\-]+", fname):
                warnings.append(f"Malformed field name '{fname}' in @{etype}{{{cite_key}}}")
                entry_broken = True
                break
            try:
                fval, fpos = _read_bib_value(body, eq_idx + 1, macros)
                fields[fname] = fval.strip()
            except Exception as fe:
                warnings.append(f"Error parsing field '{fname}' in @{etype}{{{cite_key}}}: {fe}")
                entry_broken = True
                break

        if entry_broken and not fields.get("title"):
            continue

        seq += 1
        venue = fields.get("journal") or fields.get("journaltitle") or fields.get("booktitle") or fields.get("howpublished") or ""
        arxiv_id = fields.get("eprint") or ""
        if fields.get("archiveprefix", "").lower() == "arxiv" and arxiv_id:
            arxiv_id = normalize_arxiv("arXiv:" + arxiv_id) or arxiv_id
        doi = fields.get("doi") or ""
        if etype == "misc" and (arxiv_id or "arxiv" in venue.lower() or "10.48550/" in doi.lower()):
            etype_norm = "preprint"
        else:
            etype_norm = etype

        rec = _finalize_record({
            "record_id": f"src_{seq:03d}",
            "entry_type": etype_norm,
            "title": fields.get("title", ""),
            "title_alt": fields.get("title_alt", "") or fields.get("origtitle", ""),
            "authors": _split_author_list(fields.get("author") or fields.get("editor", ""), is_bibtex=True),
            "year": fields.get("year") or fields.get("date", ""),
            "venue": venue,
            "volume": fields.get("volume", ""),
            "issue": fields.get("number") or fields.get("issue", ""),
            "pages": fields.get("pages", ""),
            "publisher": fields.get("publisher") or fields.get("school") or fields.get("institution", ""),
            "location": fields.get("address") or fields.get("location", ""),
            "doi": doi,
            "arxiv_id": arxiv_id,
            "pmid": fields.get("pmid", ""),
            "isbn": fields.get("isbn", ""),
            "url": fields.get("url", ""),
            "abstract": fields.get("abstract", ""),
            "cite_keys": [cite_key],
            "source_file": source_file,
            "source_format": "bibtex",
            "source_locator": cite_key,
            "raw_entry": raw_entry,
            "parse_warnings": [f"Entry partial warning in {cite_key}"] if entry_broken else [],
        })
        records.append(rec)

    return records, warnings


# ----------------------------------------------------------------------
# 2. RIS Parser
# ----------------------------------------------------------------------

def _parse_ris(text: str, source_file: str = ""):
    records = []
    warnings = []
    cur = None
    last_tag = None
    seq = 0

    def flush(obj):
        nonlocal seq
        if not obj:
            return
        seq += 1
        sp = obj.get("SP", "")
        ep = obj.get("EP", "")
        pages = f"{sp}-{ep}" if (sp and ep) else (sp or ep or obj.get("PG", ""))
        authors = [_split_author_list(a)[0] for a in obj.get("AUTHORS", []) if _split_author_list(a)]
        rec = _finalize_record({
            "record_id": f"src_{seq:03d}",
            "entry_type": obj.get("TY", "JOUR"),
            "title": obj.get("TI") or obj.get("T1", ""),
            "title_alt": obj.get("TT") or obj.get("T2", "") if obj.get("TI") and obj.get("JO") else "",
            "authors": authors,
            "year": obj.get("PY") or obj.get("Y1", ""),
            "venue": obj.get("JO") or obj.get("JF") or obj.get("T2") or obj.get("JA", ""),
            "venue_abbrev": obj.get("JA", ""),
            "volume": obj.get("VL", ""),
            "issue": obj.get("IS", ""),
            "pages": pages,
            "publisher": obj.get("PB", ""),
            "location": obj.get("CY", ""),
            "doi": obj.get("DO", ""),
            "isbn": obj.get("SN", ""),
            "url": obj.get("UR", ""),
            "abstract": obj.get("AB") or obj.get("N2", ""),
            "cite_keys": [obj["ID"]] if obj.get("ID") else [f"ris_{seq:03d}"],
            "source_file": source_file,
            "source_format": "ris",
            "source_locator": obj.get("ID") or f"entry_{seq}",
            "raw_entry": "\n".join(obj.get("RAW", [])),
        })
        records.append(rec)

    for line in text.splitlines():
        m = re.match(r"^([A-Z0-9]{2})\s{1,2}-\s*(.*)$", line.rstrip())
        if m:
            tag, val = m.group(1), m.group(2).strip()
            last_tag = tag
            if tag == "TY":
                if cur is not None:
                    warnings.append("RIS TY encountered before ER; auto-flushed previous entry.")
                    flush(cur)
                cur = {"TY": val, "AUTHORS": [], "RAW": [line]}
            elif cur is not None:
                cur["RAW"].append(line)
                if tag == "ER":
                    flush(cur)
                    cur = None
                    last_tag = None
                elif tag in ("AU", "A1", "A2"):
                    if val:
                        cur["AUTHORS"].append(val)
                else:
                    if tag in cur and cur[tag] and tag in ("AB", "N2"):
                        cur[tag] += " " + val
                    elif tag not in cur or not cur[tag]:
                        cur[tag] = val
        elif cur is not None and line.strip() and last_tag:
            cur["RAW"].append(line)
            if last_tag in ("AB", "N2", "TI", "T1"):
                cur[last_tag] = (cur.get(last_tag, "") + " " + line.strip()).strip()

    if cur is not None:
        warnings.append("RIS missing trailing ER - tag; auto-flushed last entry.")
        flush(cur)
    return records, warnings


# ----------------------------------------------------------------------
# 3. EndNote (.enw & XML) Parser
# ----------------------------------------------------------------------

def _parse_enw(text: str, source_file: str = ""):
    records = []
    warnings = []
    blocks = re.split(r"(?=^%0\s+)", text.strip(), flags=re.M)
    seq = 0
    for blk in blocks:
        blk = blk.strip()
        if not blk or not blk.startswith("%"):
            continue
        seq += 1
        fields = {"AUTHORS": []}
        for ln in blk.splitlines():
            m = re.match(r"^%([0-9A-Za-z@])\s+(.*)$", ln.strip())
            if not m:
                continue
            tag, val = m.group(1), m.group(2).strip()
            if tag == "A":
                fields["AUTHORS"].append(val)
            elif tag in ("R", "1") and ("10." in val or "doi" in val.lower()):
                fields["DOI"] = val
            else:
                fields[tag] = val
        authors = []
        for a in fields["AUTHORS"]:
            authors.extend(_split_author_list(a))
        rec = _finalize_record({
            "record_id": f"src_{seq:03d}",
            "entry_type": fields.get("0", "Journal Article"),
            "title": fields.get("T", ""),
            "authors": authors,
            "year": fields.get("D", ""),
            "venue": fields.get("J") or fields.get("B", ""),
            "volume": fields.get("V", ""),
            "issue": fields.get("N", ""),
            "pages": fields.get("P", ""),
            "publisher": fields.get("I", ""),
            "location": fields.get("C", ""),
            "doi": fields.get("DOI", ""),
            "isbn": fields.get("@", ""),
            "url": fields.get("U", ""),
            "abstract": fields.get("X", ""),
            "cite_keys": [fields.get("F") or f"enw_{seq:03d}"],
            "source_file": source_file,
            "source_format": "enw",
            "source_locator": f"entry_{seq}",
            "raw_entry": blk,
        })
        records.append(rec)
    return records, warnings


def _parse_endnote_xml(text: str, source_file: str = ""):
    records = []
    warnings = []
    try:
        root = ET.fromstring(text)
    except Exception as e:
        return [], [f"EndNote XML parse error: {e}"]

    def _txt(el, path):
        node = el.find(path)
        return "".join(node.itertext()).strip() if node is not None else ""

    seq = 0
    for rec_el in root.findall(".//record"):
        seq += 1
        ref_type_el = rec_el.find(".//ref-type")
        ref_type = ref_type_el.attrib.get("name", "Journal Article") if ref_type_el is not None else "Journal Article"
        authors = []
        for a_el in rec_el.findall(".//contributors/authors/author"):
            at = "".join(a_el.itertext()).strip()
            if at:
                authors.append(parse_author_name(at))
        rec = _finalize_record({
            "record_id": f"src_{seq:03d}",
            "entry_type": ref_type,
            "title": _txt(rec_el, ".//titles/title"),
            "venue": _txt(rec_el, ".//periodical/full-title") or _txt(rec_el, ".//titles/secondary-title"),
            "authors": authors,
            "year": _txt(rec_el, ".//dates/year"),
            "volume": _txt(rec_el, ".//volume"),
            "issue": _txt(rec_el, ".//number"),
            "pages": _txt(rec_el, ".//pages"),
            "publisher": _txt(rec_el, ".//publisher"),
            "location": _txt(rec_el, ".//pub-location"),
            "doi": _txt(rec_el, ".//electronic-resource-num"),
            "url": _txt(rec_el, ".//urls/related-urls/url"),
            "abstract": _txt(rec_el, ".//abstract"),
            "cite_keys": [f"enxml_{seq:03d}"],
            "source_file": source_file,
            "source_format": "endnote_xml",
            "source_locator": f"record_{seq}",
            "raw_entry": ET.tostring(rec_el, encoding="unicode")[:600],
        })
        records.append(rec)
    return records, warnings


# ----------------------------------------------------------------------
# 4. CNKI RefWorks / NoteExpress & Plain GB/T Line Parser
# ----------------------------------------------------------------------

def _parse_cnki(text: str, source_file: str = ""):
    records = []
    warnings = []
    # Check NoteExpress "{Reference Type}: ..." or RefWorks "RT ..."
    if re.search(r"^(?:RT\s+|{Reference Type})", text, flags=re.M):
        blocks = re.split(r"(?=^(?:RT\s+|{Reference Type}))", text.strip(), flags=re.M)
        seq = 0
        for blk in blocks:
            blk = blk.strip()
            if not blk:
                continue
            seq += 1
            fields = {"AUTHORS": []}
            for ln in blk.splitlines():
                ln_s = ln.strip()
                m_rw = re.match(r"^([A-Z0-9]{2})\s+(.+)$", ln_s)
                m_ne = re.match(r"^\{([^}]+)\}\s*:\s*(.+)$", ln_s)
                if m_rw:
                    tag, val = m_rw.group(1), m_rw.group(2).strip()
                    if tag in ("A1", "AU"):
                        fields["AUTHORS"].extend(_split_author_list(val))
                    elif tag in ("SP", "EP"):
                        fields[tag] = val
                    else:
                        fields[tag] = (fields.get(tag, "") + " " + val).strip() if tag == "AB" else val
                elif m_ne:
                    tag, val = m_ne.group(1).strip().lower(), m_ne.group(2).strip()
                    if tag in ("author", "authors"):
                        fields["AUTHORS"].extend(_split_author_list(val))
                    elif tag == "reference type":
                        fields["RT"] = val
                    elif tag == "title":
                        fields["T1"] = val
                    elif tag in ("journal", "periodical"):
                        fields["JF"] = val
                    elif tag == "year":
                        fields["YR"] = val
                    elif tag == "volume":
                        fields["VO"] = val
                    elif tag == "issue":
                        fields["IS"] = val
                    elif tag == "pages":
                        fields["OP"] = val
                    elif tag == "doi":
                        fields["DO"] = val
                    elif tag == "abstract":
                        fields["AB"] = val
            pages = fields.get("OP") or fields.get("PG") or ""
            if not pages and (fields.get("SP") or fields.get("EP")):
                pages = f"{fields.get('SP', '')}-{fields.get('EP', '')}".strip("-")
            rec = _finalize_record({
                "record_id": f"src_{seq:03d}",
                "entry_type": fields.get("RT", "Journal Article"),
                "title": fields.get("T1") or fields.get("TI", ""),
                "title_alt": fields.get("TT", ""),
                "authors": fields["AUTHORS"],
                "year": fields.get("YR") or fields.get("PY", ""),
                "venue": fields.get("JF") or fields.get("JO") or fields.get("T2", ""),
                "volume": fields.get("VO") or fields.get("VL", ""),
                "issue": fields.get("IS", ""),
                "pages": pages,
                "publisher": fields.get("PB", ""),
                "doi": fields.get("DO", ""),
                "url": fields.get("UR") or fields.get("LK", ""),
                "abstract": fields.get("AB", ""),
                "cite_keys": [f"cnki_{seq:03d}"],
                "source_file": source_file,
                "source_format": "cnki",
                "source_locator": f"entry_{seq}",
                "raw_entry": blk,
            })
            records.append(rec)
        return records, warnings

    # Otherwise parse CNKI plain GB/T 7714 lines
    return _parse_plain_text(text, source_file=source_file, fmt_override="cnki")


# ----------------------------------------------------------------------
# 5. CSL-JSON Parser
# ----------------------------------------------------------------------

def _parse_csl_json(text: str, source_file: str = ""):
    try:
        data = json.loads(text)
    except Exception as e:
        return [], [f"CSL-JSON parse error: {e}"]

    if isinstance(data, dict):
        items = data.get("references") or data.get("items") or [data]
    elif isinstance(data, list):
        items = data
    else:
        return [], ["CSL-JSON root must be list or object"]

    records = []
    warnings = []
    for idx, item in enumerate(items, 1):
        if not isinstance(item, dict):
            warnings.append(f"CSL-JSON item #{idx} is not an object")
            continue
        year = ""
        issued = item.get("issued") or {}
        if isinstance(issued, dict) and issued.get("date-parts"):
            dp = issued["date-parts"]
            if dp and isinstance(dp[0], list) and dp[0]:
                year = str(dp[0][0])
        elif item.get("year"):
            year = str(item["year"])

        cid = str(item.get("id") or f"csl_{idx:03d}")
        rec = _finalize_record({
            "record_id": f"src_{idx:03d}",
            "entry_type": item.get("type", "article-journal"),
            "title": item.get("title", ""),
            "title_alt": item.get("title-short", "") if item.get("title-short") != item.get("title") else "",
            "authors": _split_author_list(item.get("author") or []),
            "year": year,
            "venue": item.get("container-title", ""),
            "venue_abbrev": item.get("container-title-short", ""),
            "volume": str(item.get("volume", "") or ""),
            "issue": str(item.get("issue", "") or ""),
            "pages": str(item.get("page", "") or ""),
            "publisher": item.get("publisher", ""),
            "location": item.get("publisher-place", ""),
            "doi": item.get("DOI") or item.get("doi", ""),
            "pmid": str(item.get("PMID", "") or ""),
            "isbn": str(item.get("ISBN", "") or ""),
            "url": item.get("URL") or item.get("url", ""),
            "abstract": item.get("abstract", ""),
            "cite_keys": [cid],
            "source_file": source_file,
            "source_format": "csl_json",
            "source_locator": cid,
            "raw_entry": json.dumps(item, ensure_ascii=False)[:600],
        })
        records.append(rec)
    return records, warnings


# ----------------------------------------------------------------------
# 6. JATS <ref-list> & LaTeX \bibitem Parser
# ----------------------------------------------------------------------

def _parse_jats_reflist(text: str, source_file: str = ""):
    records = []
    warnings = []
    try:
        root = ET.fromstring(text)
    except Exception as e:
        return [], [f"JATS XML parse error: {e}"]

    seq = 0
    for ref_el in root.findall(".//ref"):
        seq += 1
        rid = ref_el.attrib.get("id") or f"jats_{seq:03d}"
        ec = ref_el.find(".//element-citation")
        mc = ref_el.find(".//mixed-citation")
        raw_txt = "".join(ref_el.itertext()).strip()
        if ec is not None:
            pub_type = ec.attrib.get("publication-type", "journal")
            title_el = ec.find("article-title") or ec.find("chapter-title") or ec.find("source")
            src_el = ec.find("source")
            authors = []
            for name_el in ec.findall(".//person-group/name"):
                sn = "".join(name_el.findtext("surname") or "").strip()
                gn = "".join(name_el.findtext("given-names") or "").strip()
                if sn or gn:
                    authors.append({"family": sn, "given": gn, "raw": f"{sn}, {gn}".strip(", "), "is_cjk": bool(CJK_CHAR_RE.search(sn + gn))})
            fpage = ec.findtext("fpage") or ""
            lpage = ec.findtext("lpage") or ""
            pages = f"{fpage}-{lpage}" if (fpage and lpage) else fpage
            doi = ""
            for pid in ec.findall("pub-id"):
                if pid.attrib.get("pub-id-type") == "doi":
                    doi = (pid.text or "").strip()
            rec = _finalize_record({
                "record_id": f"src_{seq:03d}",
                "entry_type": pub_type,
                "title": "".join(title_el.itertext()).strip() if title_el is not None else "",
                "authors": authors,
                "year": (ec.findtext("year") or "").strip(),
                "venue": "".join(src_el.itertext()).strip() if src_el is not None else "",
                "volume": (ec.findtext("volume") or "").strip(),
                "issue": (ec.findtext("issue") or "").strip(),
                "pages": pages,
                "doi": doi,
                "cite_keys": [rid],
                "source_file": source_file,
                "source_format": "jats",
                "source_locator": rid,
                "raw_entry": raw_txt,
            })
            records.append(rec)
        elif mc is not None or raw_txt:
            sub_recs, _ = _parse_plain_text(raw_txt, source_file=source_file, fmt_override="jats")
            if sub_recs:
                r = sub_recs[0]
                r["record_id"] = f"src_{seq:03d}"
                r["cite_keys"] = [rid]
                r["source_locator"] = rid
                records.append(r)
    return records, warnings


def _parse_latex_thebibliography(text: str, source_file: str = ""):
    records = []
    warnings = []
    m_env = re.search(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", text, flags=re.S)
    bib_body = m_env.group(0) if m_env else text
    items = re.split(r"\\bibitem\s*", bib_body)
    seq = 0
    for item in items[1:]:
        m = re.match(r"^(?:\[([^\]]*)\])?\{([^}]+)\}(.*)$", item.strip(), flags=re.S)
        if not m:
            continue
        seq += 1
        key = m.group(2).strip()
        body = re.sub(r"\\end\{thebibliography\}.*$", "", m.group(3), flags=re.S).strip()
        body_clean = re.sub(r"\\(?:newblock|emph|textit|textbf)\b", " ", body)
        body_clean = re.sub(r"\s+", " ", body_clean).strip()
        parsed, _ = _parse_plain_text(body_clean, source_file=source_file, fmt_override="latex_bibitem")
        if parsed:
            r = parsed[0]
            r["record_id"] = f"src_{seq:03d}"
            r["cite_keys"] = [key]
            r["source_format"] = "latex_bibitem"
            r["source_locator"] = key
            r["raw_entry"] = body
            records.append(r)
    return records, warnings


# ----------------------------------------------------------------------
# 7. Plain-Text Reference Line Fallback Parser
# ----------------------------------------------------------------------

def _parse_plain_text(text: str, source_file: str = "", fmt_override: str = "plain_text"):
    records = []
    warnings = []
    # Split entries by leading [N] or N. or blank lines
    lines = [ln.rstrip() for ln in text.splitlines()]
    entries = []
    buf = []
    for ln in lines:
        s = ln.strip()
        if not s:
            if buf:
                entries.append(" ".join(buf))
                buf = []
        elif re.match(r"^(?:\[\d+\]|\d+\.)\s+\S", s) and buf:
            entries.append(" ".join(buf))
            buf = [s]
        else:
            buf.append(s)
    if buf:
        entries.append(" ".join(buf))

    seq = 0
    for ent in entries:
        raw_ent = ent.strip()
        if not raw_ent or len(raw_ent) < 8:
            continue
        seq += 1
        # Strip leading [1] or 1.
        idx_m = re.match(r"^(?:\[(\d+)\]|(\d+)\.)\s+", raw_ent)
        cite_lbl = (idx_m.group(1) or idx_m.group(2)) if idx_m else str(seq)
        s = raw_ent[idx_m.end():].strip() if idx_m else raw_ent

        # Extract DOI & URL & arXiv
        doi = ""
        doi_m = re.search(r"(?:DOI|doi)\s*[:：]?\s*(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)|https?://(?:dx\.)?doi\.org/(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", s)
        if doi_m:
            doi = normalize_doi(doi_m.group(1) or doi_m.group(2))
            s = (s[:doi_m.start()] + " " + s[doi_m.end():]).strip()

        url = ""
        url_m = re.search(r"https?://\S+", s)
        if url_m:
            url = url_m.group(0).rstrip(".,;)")
            s = (s[:url_m.start()] + " " + s[url_m.end():]).strip()

        arxiv_id = normalize_arxiv(s) or normalize_arxiv(doi) or normalize_arxiv(url)

        # Extract GB/T [J]/[C]/[M]/[D]/[EB/OL] tag if present
        doc_tag = ""
        tag_m = re.search(r"\[(J/OL|EB/OL|J|C|M|D|R|S|P|Z)\]", s)
        if tag_m:
            doc_tag = tag_m.group(1)
            before_tag = s[:tag_m.start()].strip()
            after_tag = s[tag_m.end():].lstrip(". ,:")
        else:
            before_tag, after_tag = s, ""

        # Split authors and title from before_tag
        authors_raw, title = "", before_tag
        if ". " in before_tag or "。" in before_tag:
            sep_m = re.search(r"\.\s+|。\s*", before_tag)
            if sep_m:
                authors_raw = before_tag[:sep_m.start()].strip()
                title = before_tag[sep_m.end():].strip()
        elif not doc_tag:
            # English comma-separated "W. Li et al., Title, Venue, 2025."
            parts = [p.strip() for p in s.split(", ") if p.strip()]
            if len(parts) >= 3:
                authors_raw = parts[0]
                title = parts[1]
                after_tag = ", ".join(parts[2:])

        # Extract year, volume, issue, pages from after_tag (or whole string)
        tail = after_tag or s
        ym = YEAR_RE.search(tail)
        year = ym.group(1) if ym else ""
        volume, issue, pages, venue = "", "", "", ""
        vip_m = re.search(r"(\d+)\s*\(([^)]+)\)\s*:\s*(\d+\s*[-–—]\s*\d+)", tail)
        if vip_m:
            volume, issue, pages = vip_m.group(1), vip_m.group(2), vip_m.group(3)
        else:
            vp_m = re.search(r"(\d+)\s*:\s*(\d+\s*[-–—]\s*\d+)", tail)
            if vp_m:
                volume, pages = vp_m.group(1), vp_m.group(2)
            else:
                pg_m = re.search(r"(?:pp?\.\s*)?(\d+\s*[-–—]\s*\d+)", tail)
                if pg_m:
                    pages = pg_m.group(1)

        if after_tag:
            v_cand = re.split(r"[,，]\s*(?:1[89]\d{2}|20[0-3]\d)\b", after_tag)[0]
            v_cand = re.sub(r"^//", "", v_cand).strip(" .,;:")
            if not YEAR_RE.fullmatch(v_cand):
                venue = v_cand

        tag_to_etype = {
            "J": "journal", "J/OL": "journal", "C": "conference", "M": "book",
            "D": "thesis", "R": "report", "S": "standard", "P": "patent",
            "EB/OL": "electronic", "Z": "other",
        }
        etype = tag_to_etype.get(doc_tag, "preprint" if arxiv_id else ("journal" if venue else "other"))

        rec = _finalize_record({
            "record_id": f"src_{seq:03d}",
            "entry_type": etype,
            "doc_type_code": doc_tag,
            "title": title,
            "authors": _split_author_list(authors_raw),
            "year": year,
            "venue": venue,
            "volume": volume,
            "issue": issue,
            "pages": pages,
            "doi": doi,
            "arxiv_id": arxiv_id,
            "url": url,
            "cite_keys": [f"ref_{cite_lbl}"],
            "source_file": source_file,
            "source_format": fmt_override,
            "source_locator": f"line_{seq}",
            "raw_entry": raw_ent,
        })
        records.append(rec)
    return records, warnings


# ----------------------------------------------------------------------
# 8. Format Auto-Detection & Public Entrypoints
# ----------------------------------------------------------------------

def detect_bibliography_format(text: str, source_file: str = "") -> str:
    s = (text or "").lstrip("\ufeff \t\r\n")
    ext = os.path.splitext(source_file or "")[1].lower()

    if s.startswith("[") or s.startswith("{"):
        try:
            obj = json.loads(s)
            if isinstance(obj, list) or (isinstance(obj, dict) and ("references" in obj or "items" in obj or "title" in obj)):
                return "csl_json"
        except Exception:
            pass
    if "<records" in s and "<record" in s:
        return "endnote_xml"
    if "<ref-list" in s or ("<ref " in s and ("<element-citation" in s or "<mixed-citation" in s)):
        return "jats"
    if re.search(r"\\bibitem\b", s):
        return "latex_bibitem"
    if re.search(r"^@[A-Za-z]+\s*[{(]", s, flags=re.M):
        return "bibtex"
    if re.search(r"^TY\s{1,2}-\s+", s, flags=re.M) and re.search(r"^ER\s{1,2}-", s, flags=re.M):
        return "ris"
    if re.search(r"^%0\s+", s, flags=re.M):
        return "enw"
    if re.search(r"^(?:RT\s+|{Reference Type})", s, flags=re.M):
        return "cnki"
    if ext == ".bib":
        return "bibtex"
    if ext == ".ris":
        return "ris"
    if ext == ".enw":
        return "enw"
    if ext == ".json":
        return "csl_json"
    return "plain_text"


def parse_bibliography_text(text: str, source_file: str = "", fmt_hint: str = "auto") -> dict:
    """Unified bibliography parser entrypoint."""
    if not text or not text.strip():
        return {"records": [], "detected_format": "empty", "parse_warnings": ["Empty bibliography input"]}

    clean_text = text.lstrip("\ufeff")
    hint_aliases = {"bib": "bibtex", "csl": "csl_json", "tex": "latex_bibitem", "json": "csl_json"}
    norm_hint = hint_aliases.get((fmt_hint or "").lower(), fmt_hint)
    fmt = detect_bibliography_format(clean_text, source_file=source_file) if norm_hint in ("", "auto", None) else norm_hint

    dispatch = {
        "bibtex": _parse_bibtex,
        "ris": _parse_ris,
        "enw": _parse_enw,
        "endnote_xml": _parse_endnote_xml,
        "cnki": _parse_cnki,
        "csl_json": _parse_csl_json,
        "jats": _parse_jats_reflist,
        "latex_bibitem": _parse_latex_thebibliography,
        "plain_text": _parse_plain_text,
    }
    fn = dispatch.get(fmt, _parse_plain_text)
    records, warnings = fn(clean_text, source_file=source_file)
    return {
        "records": records,
        "detected_format": fmt,
        "parse_warnings": warnings,
    }


def parse_bibliography_file(path: str, fmt_hint: str = "auto") -> dict:
    """Read and parse a bibliography file from disk with graceful encoding handling."""
    if not path or not os.path.isfile(path):
        return {"records": [], "detected_format": "missing", "parse_warnings": [f"File not found: {path}"]}
    raw_bytes = open(path, "rb").read()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw_bytes.decode("utf-8", errors="replace")
    return parse_bibliography_text(text, source_file=os.path.basename(path), fmt_hint=fmt_hint)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Multi-Format Bibliography Parser")
    parser.add_argument("files", nargs="+", help="Bibliography files to parse")
    parser.add_argument("--fmt", default="auto", help="Optional format hint")
    args = parser.parse_args()
    all_recs = []
    all_warn = []
    for fp in args.files:
        res = parse_bibliography_file(fp, fmt_hint=args.fmt)
        all_recs.extend(res["records"])
        all_warn.extend(res["parse_warnings"])
    print(json.dumps({"count": len(all_recs), "warnings": all_warn, "records": all_recs}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
