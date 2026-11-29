# Citation Style Rules Matrix (6 Supported Standards)

This reference summarizes deterministic formatting rules enforced by `scripts/style_formatter.py` and audited by `scripts/citation_auditor.py`.

| Style Key | Standard | In-Text Citation | Multi-Cite Compression / Sorting | Author Truncation (Bibliography) | Reference Entry Template & Key Punctuation |
|-|-|-|-|-|-|
| `gbt7714_numeric` | GB/T 7714—2015 顺序编码制 | `[1]` (DOCX optional superscript) | `[1, 3]`; 3+ consecutive -> `[1-3]` | >3 authors -> first 3 + `, 等` (ZH) or `, et al` (EN); EN surname ALL CAPS + initials without dots (`SMITH J A`) | `[1] 责任者. 题名[J]. 刊名, 年, 卷(期): 页码. DOI:10.xxxx.` (carries `[J]`/`[C]`/`[M]`/`[D]`/`[EB/OL]`) |
| `gbt7714_author_year` | GB/T 7714—2015 著者—出版年制 | `(张三, 2024)` / `(Smith et al., 2024a)` | Sorted, `; ` separated; `2024a/b` only on in-text label collision | Same as GB/T 7714—2015; no `[N]` prefix | `责任者. 年a. 题名[J]. 刊名, 卷(期): 页码. DOI:10.xxxx.` |
| `apa7` | APA 7th Edition | `(Smith & Jones, 2023)` / `Smith and Jones (2023)`; **3+ authors -> `et al.` from 1st citation** | Alphabetical by 1st author, `; ` separated; `2024a/b` only on in-text label collision | Up to 20 listed (`Surname, I. A., & Last, I. B.`); >20 -> first 19 + `, ... ` + last author | `Surname, I. A. (Year). Title. *Journal*, *Vol*(Issue), pages. https://doi.org/xxxx` |
| `ieee` | IEEE Numeric | `[1]` | `[1], [2]`; 3+ consecutive -> `[1]–[3]` | >6 authors -> 1st author + `et al.`; initials before surname (`J. A. Smith`) | `[1] J. A. Smith, "Title," *Journal*, vol. X, no. Y, pp. Z–W, Year, doi: ...` |
| `nature` | Nature Portfolio | `[1]` (DOCX superscript) | `[1,2]`, `[1-3]` | >5 authors -> 1st author + `*et al.*` | `1. Surname, I. A. Title. *Journal* **Vol**, pages (Year).` |
| `vancouver` | Vancouver / ICMJE | `(1)` | `(1, 2)`, `(1-3)` | >6 authors -> first 6 + `, et al`; compact initials (`Surname IA`) | `1. Surname IA. Title. Journal. Year;Vol(Issue):Pages.` |

## Zero-Broken-Punctuation Invariant
Missing fields (`volume`, `issue`, `pages`, `doi`, `url`) are omitted cleanly so outputs never contain `()`, `: .`, `, .`, or `et al..`.
