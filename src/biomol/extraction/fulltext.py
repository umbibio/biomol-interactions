"""A full paper as numbered text: open-access JATS XML from Europe PMC (or PubMed Central) to one run of numbered
sentences with section header lines.

    xml = fetch_xml("PMC8390444")               # cached under .cache/extraction/fulltext/ (git-ignored)
    paper = numbered_paper(xml)
    paper.text          # "## Title\\n[1] ...\\n## Abstract\\n[2] ...\\n## Results\\n### <subsection>\\n[40] ..."
    paper.section_of    # {1: "Title", 2: "Abstract", ..., 40: "Results", ..., 300: "Figure legend"}

Kept: title, abstract(s), the main text (every body section, Methods included) and figure legends, which go
last under "## Figure legends". Dropped: the reference list, acknowledgements, funding, author contributions,
competing interests, data availability, supplementary material, contributor information, ethics and consent
statements, footnotes, abbreviation lists, tables and formulas. Header lines are not
sentences: they carry no number and cannot be cited. Numbers run from start to end without a break.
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


def numbered_paper(xml: bytes) -> Paper:
    root = ET.fromstring(xml)
    article = root if root.tag == "article" else root.find(".//article")
    if article is None:
        raise ValueError("no <article> in the XML")
    paper = Paper()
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
    return paper
