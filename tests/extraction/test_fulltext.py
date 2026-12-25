"""Full text as numbered sentences with section headers. A made-up JATS article; no network."""
from biomol.extraction.fulltext import numbered_paper
from biomol.extraction.sentences import parse_numbered

XML = b"""<article><front><article-meta>
<title-group><article-title>Kinase X phosphorylates Protein Y</article-title></title-group>
<abstract><p>Kinase X is studied here. It phosphorylates Protein Y.</p></abstract>
<abstract abstract-type="graphical"><p>Graphical abstract text.</p></abstract>
</article-meta></front>
<body>
<sec sec-type="intro"><title>Introduction</title><p>Protein Y is known to bind Z [1].</p></sec>
<sec><title>Results</title>
  <sec><title>Kinase X acts on Protein Y</title>
    <p>Recombinant Kinase X phosphorylated Protein Y (Fig. 1A).<fig id="f1"><label>Fig. 1</label>
      <caption><title>Kinase X phosphorylates Protein Y.</title><p>In vitro kinase assay.</p></caption></fig>
    Knockdown of Kinase X reduced it.</p>
    <table-wrap><caption><p>Table text.</p></caption></table-wrap>
  </sec>
</sec>
<sec><title>Acknowledgements</title><p>We thank everyone.</p></sec>
<sec><title>Author contributions</title><p>A did B.</p></sec>
</body>
<back><ref-list><ref><mixed-citation>Smith J. A paper. 2019.</mixed-citation></ref></ref-list></back>
</article>"""


def test_numbered_paper_keeps_and_drops_the_right_parts():
    paper = numbered_paper(XML)
    text = paper.text
    sentences = parse_numbered(text)
    assert list(sentences) == list(range(1, len(sentences) + 1))         # one run, start to end
    assert text.splitlines()[0] == "## Title" and sentences[1].startswith("Kinase X phosphorylates")
    assert "## Introduction" in text and "## Results" in text and "### Kinase X acts on Protein Y" in text
    assert "## Figure legends" in text and "### Fig. 1" in text
    for gone in ("Graphical", "Table text", "We thank", "A did B", "Smith J"):
        assert gone not in text
    assert paper.dropped_sections == ["Acknowledgements", "Author contributions"]
    by_section = {}
    for n, s in sentences.items():
        by_section.setdefault(paper.section_of[n], []).append(s)
    assert by_section["Title"] == ["Kinase X phosphorylates Protein Y"]
    assert len(by_section["Abstract"]) == 2
    assert by_section["Introduction"] == ["Protein Y is known to bind Z [1]."]
    assert by_section["Results"][0].startswith("Recombinant Kinase X") and "In vitro" not in by_section["Results"][0]
    assert by_section["Figure legend"] == ["Kinase X phosphorylates Protein Y.", "In vitro kinase assay."]
