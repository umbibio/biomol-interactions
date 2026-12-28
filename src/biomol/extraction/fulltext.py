"""A full paper as numbered text: open-access JATS XML from Europe PMC (or PubMed Central) to one run of numbered
sentences with section header lines, plus a parsed reference map (`paper.references`) for resolving earlier-work
citations to PMIDs/DOIs.

    xml = fetch_xml("PMC8390444")               # cached under .cache/extraction/fulltext/ (git-ignored)
    paper = numbered_paper(xml)
    paper.text          # "## Title\\n[1] ...\\n## Abstract\\n[2] ...\\n## Results\\n### <subsection>\\n[40] ..."
    paper.section_of    # {1: "Title", 2: "Abstract", ..., 40: "Results", ..., 300: "Figure legend"}
    paper.references    # {"1": {"label": "1", "pmid": "...", "doi": "...", "title": "...", "year": "..."}}

Kept: title, abstract(s), the main text (every body section, Methods included) and figure legends, which go
last under "## Figure legends". When `include_tables=True`, table captions and compact tables (<= 25 rows) are also
included under "## Tables". Dropped from `paper.text`: the reference list (parsed separately into `paper.references`),
acknowledgements, funding, author contributions, competing interests, data availability, supplementary material,
contributor information, ethics and consent statements, footnotes, abbreviation lists, and formulas.
"""
from __future__ import annotations

import os
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

import requests

from . import config
from .sentences import split_sentences

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
DROP_SECTION = re.compile(r"acknowledg|funding|financial support|author.{0,3}contribution|competing interest|"
                          r"conflicts? of interest|declaration of interest|data availability|availability of data|"
                          r"supplementary|supporting information|contributor information|institutional review board|"
                          r"informed consent|ethics statement|footnotes|abbreviations|online content", re.I)
_SKIP = {"fig", "fig-group", "table-wrap", "table-wrap-group", "ref-list", "supplementary-material", "disp-formula",
         "title", "label"}
MAX_INLINE_TABLE_ROWS = 25


def fetch_xml(pmcid: str) -> bytes:
    """Open-access full-text XML, from Europe PMC, else from PubMed Central. Cached; fetched at most once."""
    path = config.CACHE / "fulltext" / f"{pmcid}.xml"
    if path.exists():
        return path.read_bytes()
    time.sleep(0.4)
    r = requests.get(f"{EPMC}/{pmcid}/fullTextXML", timeout=60)
    if r.status_code != 200 or b"<body" not in r.content:
        params = {"db": "pmc", "id": pmcid.removeprefix("PMC"), "tool": "biomol",
                  "email": os.environ.get("NCBI_EMAIL", "")}
        if os.environ.get("NCBI_API_KEY"):
            params["api_key"] = os.environ["NCBI_API_KEY"]
        time.sleep(0.4)
        r = requests.get(EUTILS, params=params, timeout=60)
    r.raise_for_status()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(r.content)
    return r.content


def _text(el: ET.Element | None) -> str:
    return "" if el is None else re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def section_label(title: str) -> str:
    """The section column: Introduction, Results, Discussion, Methods, ... or the title itself."""
    t = title.lower()
    if "result" in t and "discussion" in t:
        return "Results and discussion"
    for word, label in (("intro", "Introduction"), ("background", "Introduction"), ("result", "Results"),
                        ("discussion", "Discussion"), ("method", "Methods"), ("materials", "Methods"),
                        ("experimental procedure", "Methods"), ("conclusion", "Conclusion")):
        if word in t:
            return label
    return title or "Main text"


@dataclass
class Paper:
    lines: list[str] = field(default_factory=list)
    section_of: dict[int, str] = field(default_factory=dict)
    dropped_sections: list[str] = field(default_factory=list)
    references: dict[str, dict[str, str]] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def header(self, line: str) -> None:
        self.lines.append(line)

    def add(self, paragraph: str, section: str) -> None:
        for s in split_sentences(paragraph):
            n = len(self.section_of) + 1
            self.section_of[n] = section
            self.lines.append(f"[{n}] {s}")


def _paragraphs(el: ET.Element) -> list[str]:
    """Paragraph texts directly in `el` (not in its subsections), leaving out figures, tables and formulas."""
    out = []
    for child in el:
        if child.tag == "p":
            out.append(_text(_without(child)))
        elif child.tag not in _SKIP and child.tag != "sec":
            out += _paragraphs(child)
    return [p for p in out if p]


def _without(p: ET.Element) -> ET.Element:
    """A copy of a paragraph without the figures, tables and formulas some papers put inside it."""
    copy = ET.Element(p.tag)
    copy.text = p.text
    for child in p:
        if child.tag in _SKIP - {"title", "label"}:
            keep = ET.Element("span")
            keep.tail = child.tail
            copy.append(keep)
        else:
            copy.append(child)
    return copy


def _section(paper: Paper, sec: ET.Element, label: str, depth: int) -> None:
    title = _text(sec.find("title"))
    if DROP_SECTION.search(title):
        paper.dropped_sections.append(title)
        return
    if depth == 0:
        label = section_label(title or sec.get("sec-type", ""))
    paper.header(("##" if depth == 0 else "###") + " " + (title or label))
    for p in _paragraphs(sec):
        paper.add(p, label)
    for sub in sec.findall("sec"):
        _section(paper, sub, label, depth + 1)


def _parse_references(article: ET.Element) -> dict[str, dict[str, str]]:
    """Parse `<ref-list>/<ref>` elements into a lookup dict keyed by label, 1-based index, and XML id."""
    refs: dict[str, dict[str, str]] = {}
    for idx, ref in enumerate(article.iter("ref"), 1):
        label = _text(ref.find("label")).rstrip(".")
        ref_id = (ref.get("id") or "").strip()
        pmid = ""
        doi = ""
        pmcid = ""
        for pid in ref.iter("pub-id"):
            ptype = (pid.get("pub-id-type") or "").lower()
            val = _text(pid)
            if ptype == "pmid" and not pmid:
                pmid = val
            elif ptype == "doi" and not doi:
                doi = val
            elif ptype == "pmcid" and not pmcid:
                pmcid = val
        title = _text(ref.find(".//article-title"))
        year = _text(ref.find(".//year"))
        citation = _text(ref.find("mixed-citation") or ref.find("element-citation") or ref)
        entry = {
            "label": label or str(idx),
            "ref_id": ref_id,
            "pmid": pmid,
            "doi": doi,
            "pmcid": pmcid,
            "title": title,
            "year": year,
            "citation": citation,
        }
        for k in (entry["label"], str(idx), ref_id):
            if k:
                refs.setdefault(k, entry)
    return refs


def resolve_cited_ref(cited_ref: str, references: dict[str, dict[str, str]]) -> tuple[str, str]:
    """Resolve a cited_ref string like '[12]' or '[12, 14]' against `paper.references`.
    Returns `(pmids_joined, dois_joined)` (empty strings if unresolved)."""
    if not cited_ref or not references:
        return "", ""
    pmids: list[str] = []
    dois: list[str] = []
    # Match exact ref_id first, then numeric reference markers inside brackets/commas.
    tokens = [cited_ref.strip()] + re.findall(r"\d+", cited_ref)
    seen: set[str] = set()
    for tok in tokens:
        entry = references.get(tok)
        if not entry:
            continue
        key = entry.get("label") or tok
        if key in seen:
            continue
        seen.add(key)
        if entry.get("pmid"):
            pmids.append(entry["pmid"])
        if entry.get("doi"):
            dois.append(entry["doi"])
    return "; ".join(dict.fromkeys(pmids)), "; ".join(dict.fromkeys(dois))


def _table_lines(tw: ET.Element) -> list[str]:
    """Extract caption and compact table rows (<= MAX_INLINE_TABLE_ROWS) as readable text lines."""
    lines: list[str] = []
    cap = tw.find("caption")
    if cap is not None:
        title = _text(cap.find("title"))
        if title:
            lines.append(title)
        for p in cap.findall("p"):
            t = _text(p)
            if t:
                lines.append(t)
    rows = list(tw.iter("tr"))
    if 0 < len(rows) <= MAX_INLINE_TABLE_ROWS:
        for tr in rows:
            cells = [_text(c) for c in tr if c.tag in ("th", "td")]
            if any(cells):
                lines.append(" | ".join(cells))
    return lines


def numbered_paper(xml: bytes, include_tables: bool = False) -> Paper:
    root = ET.fromstring(xml)
    article = root if root.tag == "article" else root.find(".//article")
    if article is None:
        raise ValueError("no <article> in the XML")
    paper = Paper(references=_parse_references(article))
    meta = article.find("front/article-meta")
    paper.header("## Title")
    paper.add(_text(meta.find("title-group/article-title")) if meta is not None else "", "Title")
    for ab in (meta.findall("abstract") if meta is not None else []):
        if ab.get("abstract-type") in ("graphical", "teaser", "toc"):
            continue
        name = _text(ab.find("title")) or "Abstract"
        paper.header(f"## {name}")
        for p in _paragraphs(ab) + [p for s in ab.iter("sec") for p in _paragraphs(s)]:
            paper.add(p, "Abstract")
    body = article.find("body")
    if body is not None:
        loose = _paragraphs(body)
        if loose:
            paper.header("## Main text")
            for p in loose:
                paper.add(p, "Main text")
        for sec in body.findall("sec"):
            _section(paper, sec, "", 0)
    figs = list(article.iter("fig"))
    if figs:
        paper.header("## Figure legends")
        for fig in figs:
            cap = fig.find("caption")
            paper.header(f"### {_text(fig.find('label')) or 'Figure'}")
            if cap is not None:
                title = _text(cap.find("title"))
                if title:
                    paper.add(title, "Figure legend")
                for p in cap.findall("p"):
                    paper.add(_text(p), "Figure legend")
    if include_tables:
        tables = list(article.iter("table-wrap"))
        if tables:
            paper.header("## Tables")
            for tw in tables:
                paper.header(f"### {_text(tw.find('label')) or 'Table'}")
                for line in _table_lines(tw):
                    paper.add(line, "Table")
    return paper
