"""The reader's half of a judging workbook: the tabs a person actually works in.

`stage3.write_sheet` builds the data tabs; this module builds the five that come before them (read_me,
summary, columns, relationships, parasite_host). They are views of rows that already exist: nothing here
counts anything new, drops a row, or changes one. The only figure measured for these tabs is how long a
run took, which `stage3.main` times and passes in.

Every explanation here is meant for a careful reader who has not seen the code, so the wording is plain
and a term is explained where it first appears. The field explanations are the prompt's own definitions
(the FIELDS section of the prompt file, plus the sections it points to) put into plainer words; where the
prompt defines nothing, the row says so rather than making something up.
"""
from __future__ import annotations

import typing

from .schema import AssayNote, Relationship

# The order the working view sorts tiers in: the ones a curator most wants to read come first.
TIER_ORDER = ["targeted_gold_standard", "high_throughput_or_indirect", "parasite_host", "earlier_work_lead",
              "chip_occupancy", "non_effect_or_rejected", ""]

VIEW_COLUMNS = ["id", "paper_id", "tier",
                "molecule_a", "state_a", "molecule_b", "state_b",
                "effect", "direction", "source",
                "readout", "experiment", "evidence_type",
                "quote", "sentence_numbers", "citation", "qa_flags",
                "verdict", "curator_note"]

VIEW_WIDTHS = {"id": 7, "paper_id": 11, "tier": 22, "molecule_a": 18, "state_a": 14, "molecule_b": 18,
               "state_b": 14, "effect": 14, "direction": 12, "source": 12, "readout": 44, "experiment": 34,
               "evidence_type": 26, "quote": 70, "sentence_numbers": 12, "citation": 14, "qa_flags": 30,
               "verdict": 10, "curator_note": 34}

VERDICTS = "correct,wrong,unsure"

# What each tab holds, one plain line each, in the order the tabs appear.
TABS = [
    ("read_me", "This page. What the file is and what we are asking you to do."),
    ("summary", "What this run was: the day it ran, the model, how long it took, how much it cost."),
    ("columns", "Every column in this file: what it means, what it can hold, and an example from this run."),
    ("relationships", "The working page. Every row, with the columns you need to judge it, and two empty "
                      "columns for your answer."),
    ("parasite_host", "The rows where a host or mosquito molecule is on one side, on their own page as well."),
    ("all_model_rows", "Every row with all of its columns, for when you want a field the working page leaves out."),
    ("duplicates", "Rows that may say the same thing twice, grouped, with the fields that differ inside each group."),
    ("assay_notes", "Lab tools, such as an antibody or a reporter, that measured a relationship. A tool is never "
                    "a relationship itself, so it is never a row."),
    ("counts", "Plain counts for each paper, this run beside the run before it."),
    ("papers", "One line per paper: its length, what it cost, whether it worked, and the model's summary of it."),
    ("checked_vs_model", "For each row a person has already checked by hand, the model rows that might match it."),
    ("field_use", "How often each field was filled in, and which values it held."),
]

# The four opening paragraphs of read_me.
INTRO = [
    ("What we are building",
     "We are building a list of relationships between molecules in malaria and Toxoplasma parasites, taken "
     "from published papers, with the evidence for each one kept beside it. We only want relationships that an "
     "experiment supports. Two names in one sentence is not enough. Every row has to point back to the paper, "
     "the sentence and the experiment it came from, so anyone can check it."),
    ("What one row is",
     "A row is one claim: molecule A does something to molecule B, in one paper. The claim itself is in the "
     "effect column, and direction says which way the amount went, up or down. If the paper measured the same "
     "pair in two different ways, that is two rows, one for each measurement. Writing the same claim twice is a "
     "mistake, and the duplicates page lists the rows we suspect of it."),
    ("Who wrote what",
     "Two different things filled this file in. The model read the paper and wrote the molecules, the effect, "
     "the readout (what was measured) and the other judgements. The code then added only what it can check by "
     "itself: it copies the cited sentence into quote, checks that both molecule names appear in it and says so "
     "in citation, notes fields that contradict each other in qa_flags, looks up gene IDs, and puts the row in a "
     "tier, which is a group that says what kind of evidence the row rests on. The code never decides whether a "
     "row is right, and it never changes or removes a row."),
    ("What we ask you to do",
     "Go to the relationships page and read a row with its quote. Decide whether the claim is right, and put "
     "correct, wrong or unsure in the verdict column. If anything needs saying, say it in curator_note, in your "
     "own words. Leave both empty for a row you did not get to. Nothing you write is read by the code: your "
     "answers are the answer key we are building, and only a person writes that."),
]

# Plain-English meaning of every column that appears in the workbook. The relationship fields follow the
# prompt's FIELDS section and the sections it refers to; the rest describe what the code puts there.
MEANING: dict[str, str] = {
    # --- added by the sheet ---
    "id": "The row's name in this file, m001 and so on. Use it when you want to point at a row.",
    "paper_id": "The PubMed number of the paper the row came from.",
    "section": "Which part of the paper the cited sentences sit in, such as Results or Methods.",
    "dup_group": "If this row is in a group of rows that may say the same thing twice, the group's name "
                 "(d001 and so on). Empty if it is not.",
    "candidate_for_csv_rows": "If this row might match a row a person has already checked by hand, the line "
                              "numbers of those checked rows.",
    "verdict": "Yours to fill in: is the claim right? Choose correct, wrong or unsure.",
    "curator_note": "Yours to fill in: anything worth saying about the row, in your own words.",
    # --- the two molecules ---
    "molecule_a": "The molecule that does the thing, named as the paper names it, without any experiment tag.",
    "molecule_b": "The molecule it is done to, named as the paper names it. For binding, being in one complex, "
                  "proximity and co-purification the order does not matter.",
    "type_a": "What kind of thing molecule A is.",
    "type_b": "What kind of thing molecule B is.",
    "state_a": "The modified form of molecule A, written as the paper writes it, such as H3K9ac. Empty when the "
               "paper names no modified form.",
    "state_b": "The modified form of molecule B, such as H3K9ac. Empty when the paper names no modified form.",
    "part_of_a": "Which part of a bigger molecule A is, when the paper means a part rather than the whole.",
    "part_of_b": "Which part of a bigger molecule B is.",
    "tag_a": "A tag added in the lab (such as GFP or HA) that was taken off the name of molecule A.",
    "tag_b": "A tag added in the lab that was taken off the name of molecule B.",
    "organism_a": "The organism molecule A comes from, as the paper gives it. Where it comes from, not where it "
                  "was tested: a parasite protein made in bacteria is still a parasite protein. \"not stated\" "
                  "when the paper does not say.",
    "organism_b": "The organism molecule B comes from, on the same rule as organism_a.",
    # --- the claim ---
    "source": "Whether this paper did the work (\"this paper\") or is repeating something an earlier paper "
              "reported (\"earlier work\").",
    "cited_ref": "The reference marker, such as [12], when the row is repeating an earlier paper.",
    "effect": "What A does to B. This is the claim the row makes.",
    "effect_note": "When effect is \"other\", a few words saying what it actually is.",
    "complex_members": "For a row about a named complex, the members the paper names.",
    "regulation_level": "For gene regulation only, how far the evidence goes: \"regulates\" means A was removed "
                        "or added and the gene's level changed; \"candidate direct target\" means A was found "
                        "sitting on that gene; \"direct regulation\" means the gene's own site was shown to "
                        "matter. Empty for rows that are not gene regulation.",
    "site": "The exact position on B that was modified, such as Ser50 or K9, when the experiment showed it. "
            "Empty when it was not shown.",
    "site_resolved": "Whether the experiment pinned down that exact position. \"no\" when the change was seen "
                     "but not where it happened.",
    "what_changed": "What was actually different: the amount of messenger RNA, the amount of protein, activity, "
                    "a modification, binding, location, the share of cells, or parasite growth.",
    "modification_type": "The chemical change, such as phosphorylation or acetylation, on rows that are about "
                         "one. Empty on rows that are not.",
    "direction": "Which way A pushes B: increase, decrease, or not measured. It is A's effect on B, not the "
                 "change that was seen in the experiment. Rows that report no measured change, such as binding, "
                 "say \"not measured\".",
    "direct": "Whether A acts on B itself with nothing in between. \"yes\" for a tube experiment with both "
              "molecules in it, a structure, or a response tied to the binding site; \"no\" when the paper says "
              "the effect runs through something else; \"unknown\" for everything else, including anything seen "
              "only in cells.",
    # --- the evidence ---
    "readout": "What the experiment measured and what it came to, close to the paper's own words. This is the "
               "observation, not what anyone makes of it. \"share of cells with protein Y\" and \"amount of "
               "protein Y per cell\" are different measurements, and the field keeps them apart.",
    "authors_conclusion": "What the authors say the result means, in their words. Empty when they do not say. It "
                          "is kept apart from readout on purpose: what was seen and what they make of it are two "
                          "things, and both matter.",
    "author_interpretation": "Whether the authors take the result to support the relationship, reject it, or "
                             "leave it open. The prompt in use does not ask the model for this field, so every "
                             "row reads \"not stated\" until a prompt does.",
    "experiment": "The experiments behind the row, named as the paper names them.",
    "evidence_type": "What kind of evidence it is, in our own short list: a tube assay with purified proteins, a "
                     "structure, pulled down together from cells, a one-on-one test, a large screen, A removed "
                     "or added and then B measured, a drug or inhibitor only, or not clear.",
    "used_to_measure": "When both molecules are the host's, the parasite relationship this row helps explain, "
                       "written as \"A -> B\". Empty when it explains nothing in the paper.",
    "screen_hit": "Whether the row came out of a large screen, meaning a method such as proximity labelling or "
                  "pulldown mass spectrometry that returns a long list of partners at once.",
    "followed_up": "Whether the authors then tested that screen hit on its own. This is what keeps a screen and "
                   "the focused test that followed it from being counted as two findings.",
    "followup_experiment": "The name of that focused experiment, when there was one.",
    "disagrees_with_earlier": "Whether this row disagrees with what an earlier paper reported. The reason is in "
                              "note.",
    "context": "Where it was tested, such as blood-stage parasites, gametocytes or purified proteins.",
    "hedged": "Whether the paper hedged the claim. The prompt asks for yes or no and does not say what counts as "
              "hedging, so this is the model's reading.",
    "hedge_words": "The hedging words themselves, when there were any. The prompt gives no further definition.",
    "sentence_numbers": "The numbered sentences the row is taken from. Every sentence in the paper is numbered "
                        "before the model reads it, so a row can point at exactly the sentence it used.",
    "note": "One short line from the model on how it decided.",
    # --- added by the code, after the model answered ---
    "quote": "The cited sentences themselves, copied out of the paper by the code. This is what to read first.",
    "citation": "Whether both molecule names actually appear in the quoted sentences. \"ok\" if they do, "
                "\"citation unclear\" if not. A row is never removed for this.",
    "citation_note": "What was wrong when citation is unclear, such as a name that is not in the sentence, and "
                     "sometimes a nearby sentence that may be the one the model meant.",
    "qa_flags": "Fields that contradict each other, found by the code, in plain words. For example a row that "
                "names a modified form but does not say its type is a protein state. A flag is a thing to look "
                "at, not a verdict.",
    "cited_pmid": "When the row repeats an earlier paper, that paper's PubMed number, looked up by the code in "
                  "this paper's reference list.",
    "cited_doi": "The same reference's DOI, when the reference list gives one.",
    "tier": "Which group of evidence the row belongs to, worked out by the code from the fields: a targeted gold "
            "standard finding, a large-screen or indirect one, a parasite-to-host pair, a claim cited from an "
            "earlier paper, occupancy on DNA alone, or a measured non-effect. No row is dropped by this.",
    "gene_ids_a": "The gene number for molecule A in PlasmoDB or ToxoDB, found by the code in our gene "
                  "dictionary. Empty when the name is not in it, or when the molecule is not a parasite gene "
                  "product. Several numbers mean the name matches several genes.",
    "gene_ids_b": "The same for molecule B.",
}

# The other tabs' own columns.
MEANING.update({
    "group": "The group's name, d001 and so on.",
    "rows": "How many rows: on the duplicates page, how many are in the group; on the papers page, how many "
            "the paper produced.",
    "row_ids": "Which rows they are, by id.",
    "organisms": "The organisms the grouped rows give for each side.",
    "differs_in": "The fields whose values are not the same across the group.",
    "differences": "Those differing values, written out, so the group can be judged without leaving the page.",
    "tool": "The lab tool, such as an antibody or a stain.",
    "measured": "The relationship that tool measured, written as \"A -> B\".",
    "pmcid": "The paper's PubMed Central number, which is where the full text came from.",
    "title": "The paper's title.",
    "xml_source": "Which copy of the full text was used.",
    "sentences": "How many numbered sentences the paper came to.",
    "checked_rows": "How many rows of this paper a person has already checked by hand.",
    "status": "Whether the model answered in our format first time, needed one correction, or failed.",
    "assay_notes": "How many lab tools were listed for the paper.",
    "tool_calls": "How many times the model looked a sentence number up while reading this paper.",
    "model_calls": "How many requests the paper took.",
    "input_tokens": "Tokens sent for this paper. A token is roughly three quarters of a word.",
    "cached_tokens": "How many of those tokens were already in the model's own short-term cache, which costs less.",
    "cache_write_tokens": "How many were written into that cache.",
    "output_tokens": "Tokens the model wrote back.",
    "reasoning_tokens": "How many of those it spent thinking before answering. They are charged like any other.",
    "rate_limit_retries": "How many times the request had to wait and be sent again because we were going too "
                          "fast.",
    "waited_s": "How many seconds that waiting came to.",
    "cost_usd": "What the paper cost, in US dollars.",
    "errors": "Anything that went wrong on this paper.",
    "ai_summary": "The model's own summary of the paper.",
    "csv_row": "The line number of the hand-checked row in our checked-rows file.",
    "checked_a": "The first molecule as the person who checked it wrote it.",
    "checked_b": "The second molecule as they wrote it.",
    "checked_effect": "The relationship as they wrote it.",
    "checked_what_changed": "What they recorded as having changed.",
    "checked_sentence": "The sentence they took it from.",
    "n_candidates": "How many model rows might match this checked row.",
    "candidates": "Those model rows, by id, with a short description of each.",
    "candidate_quotes": "The quoted sentences of those model rows, so the match can be judged here.",
    "found": "Yours to fill in: did the model find this checked relationship at all?",
    "effect_matches": "Yours to fill in: does the model's relationship say the same thing as the checked one?",
    "your_note": "Yours to fill in: anything worth saying about this checked row.",
    "field": "The field being counted.",
    "counted": "What is being counted about it, such as how often it was filled in.",
    "of": "How many rows that was out of.",
    "value": "One value the field held.",
})

YOURS = {"verdict", "curator_note", "found", "effect_matches", "your_note"}
# Everything the model is asked for, read off the answer format: its rows, its assay notes, and the summary it
# writes for each paper, which the papers page calls ai_summary.
WRITTEN_BY_MODEL = set(Relationship.model_fields) | set(AssayNote.model_fields) | {"ai_summary"}


def written_by(column: str) -> str:
    """Who put the value there, in the plainest words: the reader, the model, or the code. Anything the model was
    not asked for and the reader does not fill in was worked out by the code."""
    if column in YOURS:
        return "you"
    return "the model" if column in WRITTEN_BY_MODEL else "the code"


def allowed_values(column: str) -> str:
    """What a column can hold, taken from the answer format itself so nothing is invented."""
    field = Relationship.model_fields.get(column)
    if field is None:
        return ""
    annotation = field.annotation
    args = typing.get_args(annotation)
    if typing.get_origin(annotation) is list:
        inner = typing.get_args(args[0]) if args else ()
        if inner:
            return "a list, each one of: " + ", ".join(f'"{v}"' if v == "" else str(v) for v in inner)
        return "a list"
    if args and all(isinstance(a, str) for a in args):
        return ", ".join('""' if v == "" else str(v) for v in args)
    if annotation is str:
        return "free text, or empty"
    if annotation is int:
        return "a number"
    return ""


def tier_sort_key(row: dict) -> tuple:
    """Paper first, then tier in reading order, then the row's own order in the paper."""
    tier = row["rel"].tier or ""
    return (row["paper_id"], TIER_ORDER.index(tier) if tier in TIER_ORDER else len(TIER_ORDER), row["index"])


def read_me_rows() -> list[list[str]]:
    rows = [[part, text] for part, text in INTRO]
    rows.append(["", ""])
    rows.append(["The pages in this file", "Each page is listed below in the order it appears."])
    rows += [[name, what] for name, what in TABS]
    return rows


def _spell_out(seconds: float | None) -> str:
    if seconds is None:
        return "not recorded"
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} seconds"
    minutes, rest = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} minutes {rest} seconds"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} hours {minutes} minutes"


def summary_rows(facts: dict) -> list[list[str]]:
    """The run in plain words, one fact per line, then a block a reader can ignore.

    `facts` holds the figures `stage3` already has: nothing is recounted here.
    """
    cached = facts["model_calls"] - facts["new_calls"]
    how_long = _spell_out(facts["elapsed_s"])
    if facts["new_calls"] == 0 and facts["model_calls"]:
        how_long += " (every answer came from our own saved copies, so this is how long the file took to "
        how_long += "rebuild, not how long the model took)"
    cost = facts["cost"]
    if facts["new_calls"] == 0 and facts["model_calls"]:
        cost += " (what these answers cost when the model first wrote them; rebuilding the file cost nothing)"
    rows = [
        ["Day this file was made", facts["date"]],
        ["Model", facts["model"]],
        ["How long it took", how_long],
        ["Papers read", str(facts["papers"])],
        ["Rows written", str(facts["rows"])],
        ["Requests to the model", f"{facts['model_calls']}"
                                  + (f" ({cached} answered from our saved copies)" if cached else "")],
        ["Times the model looked a sentence up", str(facts["tool_calls"])],
        ["Words sent in", f"{facts['input_tokens']:,} tokens (a token is about three quarters of a word)"],
        ["Words written back", f"{facts['output_tokens']:,} tokens"],
        ["Cost", cost],
        ["", ""],
        ["For our records", "You can ignore this block. It is here so this file can be traced back to the "
                            "exact wording and code that produced it."],
        ["Prompt file", facts["prompt_file"]],
        ["Prompt hash", facts["prompt_sha256"]],
        ["Commit", facts["commit"]],
    ]
    return rows


def column_rows(columns: list[str], examples: dict[str, str],
                extra_meaning: dict[str, str] | None = None) -> list[list[str]]:
    """One line per column of the workbook: what it means, what it can hold, who wrote it, a real example."""
    out = []
    for name in columns:
        meaning = MEANING.get(name) or (extra_meaning or {}).get(name)
        if meaning is None:
            meaning = "No definition exists for this column yet, in the prompt or in the code."
        example = examples.get(name) or "(no value anywhere in this run)"
        out.append([name, meaning, allowed_values(name), written_by(name), example])
    return out


def _shorten(value) -> str:
    text = ", ".join(str(v) for v in value) if isinstance(value, (list, tuple)) else str(value)
    text = " ".join(text.split())
    return text if len(text) <= 90 else text[:87] + "..."


def example_values(mrows: list[dict], extra: dict[str, str]) -> dict[str, str]:
    """The first value each column actually holds in this run, shortened. Examples are taken, never written."""
    found = dict(extra)
    for name in YOURS:
        found.setdefault(name, "(empty: this one is yours to fill in)")
    for m in mrows:
        for name, value in m["rel"].model_dump().items():
            if name in found:
                continue
            if _shorten(value).strip():
                found[name] = _shorten(value)
    return found


def examples_from(columns: list[str], rows: list[list], into: dict[str, str]) -> None:
    """Add an example for each of a page's own columns: the first value that page actually holds."""
    for i, name in enumerate(columns):
        if into.get(name):
            continue
        for row in rows:
            if i < len(row) and _shorten(row[i]).strip():
                into[name] = _shorten(row[i])
                break
