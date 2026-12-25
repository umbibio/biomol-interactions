"""Extraction step 1: sentence numbering, find_sentence, the format check and the quote copy. Fake model answers
only; no API calls. All text here is made up."""
import json

import pytest
from pydantic import ValidationError

from biomol.extraction import config
from biomol.extraction.extract import add_checks, extract, name_in, sent_part
from biomol.extraction.schema import Extraction
from biomol.extraction.sentences import find_sentence, number_sentences, parse_numbered, split_sentences

TEXT = ("Kinase X is expressed in P. falciparum blood stages (Smith et al. 2019). Recombinant Kinase X "
        "phosphorylated Protein Y at Ser50 in vitro (Fig. 2A). Parasites were grown at 4% hematocrit, e.g. in "
        "human red cells. Knockdown of Factor Z reduced Gene W transcripts.")


def relationship(**over):
    r = {"molecule_a": "Kinase X", "molecule_b": "Protein Y", "type_a": "protein", "type_b": "protein",
         "state_a": "", "state_b": "",
         "part_of_a": "", "part_of_b": "", "tag_a": "", "tag_b": "", "organism_a": "not stated",
         "organism_b": "not stated", "source": "this paper", "cited_ref": "", "effect": "phosphorylates",
         "effect_note": "", "complex_members": [], "regulation_level": "", "site": "Ser50", "site_resolved": "yes",
         "what_changed": "modification", "modification_type": "phosphorylation", "readout": "phosphorylation of Protein Y",
         "authors_conclusion": "", "experiment": "in vitro kinase assay", "evidence_type": ["purified proteins or in vitro assay"],
         "direction": "not measured", "direct": "yes", "used_to_measure": "", "screen_hit": "no", "followed_up": "no", "followup_experiment": "",
         "disagrees_with_earlier": "no", "context": "purified proteins", "hedged": "no", "hedge_words": "",
         "sentence_numbers": [2], "note": "in vitro assay"}
    r.update(over)
    return r


def extraction(rels, **over):
    """A whole answer in the v2.1 shape: summary, assay_notes and the rows."""
    return {"summary": "s", "assay_notes": [], "relationships": rels, **over}


def answer(content=None, tool_words=None):
    """A fake model answer: either a final text or one find_sentence call."""
    calls = ([{"call_id": "call_1", "name": "find_sentence", "arguments": json.dumps({"words": tool_words})}]
             if tool_words is not None else [])
    output = [{"type": "function_call", **c} for c in calls] or [
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": content}]}]
    return {"text": content, "tool_calls": calls, "output": output,
            "usage": {"input_tokens": 100, "output_tokens": 10}}


def fake(*responses):
    it = iter(responses)
    seen = []

    def complete(instructions, items, tools):
        seen.append(list(items))
        return next(it)
    complete.seen = seen
    return complete


# --- numbering ---

def test_split_keeps_abbreviations_inside_sentences():
    s = split_sentences(TEXT)
    assert len(s) == 4
    assert s[0].startswith("Kinase X") and s[0].endswith("2019).")
    assert s[1].endswith("(Fig. 2A).")
    assert "e.g. in human" in s[2]


def test_numbering_round_trips():
    s = split_sentences(TEXT)
    numbered = number_sentences(s)
    assert numbered.splitlines()[1].startswith("[2] Recombinant Kinase X")
    assert parse_numbered(numbered) == dict(enumerate(s, 1))


# --- find_sentence ---

def test_find_sentence_matches_loosely_and_returns_three():
    sentences = dict(enumerate(split_sentences(TEXT), 1))
    found = find_sentence("recombinant kinase x phosphorylates protein y", sentences)
    assert len(found) == 3
    assert found[0][0] == 2                          # 'phosphorylates' still finds 'phosphorylated'
    assert find_sentence("knock-down of factor Z", sentences)[0][0] == 4
    assert find_sentence("", sentences) == []


# --- the format check ---

def test_check_accepts_a_good_answer():
    e = Extraction.model_validate_json(json.dumps(extraction([relationship()])), context={"n_sentences": 4})
    assert e.relationships[0].effect == "phosphorylates" and e.assay_notes == []


def test_check_accepts_the_full_output_example_of_prompt_v2():
    """The JSON in the prompt's own FULL OUTPUT EXAMPLE must pass as written, so the check and the prompt agree.
    Its text is a tube experiment on the right molecule with the site named, so the effect is the verb."""
    text = sent_part((config.PROMPT_PATH.parent / "extract_v2.txt").read_text())
    example = text[text.index('{"summary"', text.index("FULL OUTPUT EXAMPLE")):text.rindex("}") + 1]
    e = Extraction.model_validate_json(example, context={"n_sentences": 2})
    assert len(e.relationships) == 1 and e.relationships[0].direct == "yes"
    assert e.relationships[0].effect == "phosphorylates" and e.relationships[0].direction == "increase"
    assert e.assay_notes == []


def test_a_measured_non_effect_is_a_row_and_its_conclusion_is_its_own_field():
    """v2.4: a measured non-effect is kept, as effect "no effect" with direction "not measured". What the authors
    make of it goes in authors_conclusion, apart from what was measured in readout."""
    rel = relationship(effect="no effect", direction="not measured",
                       readout="no interaction in yeast two-hybrid",
                       authors_conclusion="the two proteins do not interact directly")
    e = Extraction.model_validate(extraction([rel]))
    assert e.relationships[0].effect == "no effect"
    assert e.relationships[0].authors_conclusion == "the two proteins do not interact directly"


def test_a_row_without_authors_conclusion_fails_the_check():
    """The field is required and empty is the answer when the authors say nothing, so a missing one is a format
    fault, not something code fills in."""
    rel = relationship()
    del rel["authors_conclusion"]
    with pytest.raises(ValidationError):
        Extraction.model_validate(extraction([rel]))


def test_the_prompt_sent_stops_at_the_curation_note(monkeypatch, tmp_path):
    """The curation note after the --- line records how a version was made; it is not sent, and the hash that names
    a sheet covers only what was sent."""
    import hashlib

    from biomol.extraction.extract import prompt, prompt_sha256
    body = "FIELDS\n- direction: increase / decrease / not measured\n\n"
    path = tmp_path / "extract_v2.txt"
    path.write_text(body + "---\nCURATION NOTE (not part of the prompt)\nVersion: extract_v2.2\n")
    monkeypatch.setattr(config, "PROMPT_PATH", path)
    assert prompt() == body and "CURATION" not in prompt()
    assert prompt_sha256() == hashlib.sha256(body.encode()).hexdigest()
    assert sent_part("no marker here\n") == "no marker here\n"
    assert sent_part("a\n--- not alone\nb\n") == "a\n--- not alone\nb\n"      # only a line that is exactly ---


@pytest.mark.parametrize("ok", [{"effect": "depends on", "what_changed": "modification", "direct": "unknown",
                                 "modification_type": "methylation"},
                                {"effect": "binds", "what_changed": "binding", "modification_type": ""},
                                {"molecule_b": "histone H3", "type_b": "protein state", "state_b": "H3K9ac",
                                 "site": "K9", "direction": "increase"},
                                {"effect": "member of", "complex_members": ["W", "X", "Y"], "type_b": "complex"},
                                {"regulation_level": "candidate direct target"}, {"type_a": "gene or DNA"},
                                {"disagrees_with_earlier": "yes"}])
def test_check_accepts_v2_values(ok):
    Extraction.model_validate_json(json.dumps(extraction([relationship(**ok)])), context={"n_sentences": 4})


@pytest.mark.parametrize("bad", [{"effect": "stimulates"}, {"direct": "Yes"}, {"direct": "not clear"},
                                 {"source": "this study"}, {"evidence_type": ["western blot"]},
                                 {"evidence_type": "structure"}, {"hedged": "maybe"}, {"what_changed": "level"},
                                 {"what_changed": "methylation"}, {"type_a": "gene"}, {"type_a": "Protein"},
                                 {"regulation_level": "regulated"}, {"site_resolved": ""}, {"screen_hit": "No"},
                                 {"complex_members": "W, X"}, {"disagrees_with_earlier": "yes, earlier work disagrees"},
                                 {"disagrees_with_earlier": "Yes"}, {"modification_type": "methylated"},
                                 {"modification_type": "Phosphorylation"}, {"type_b": "histone mark"},
                                 {"type_a": "lab tool"}, {"direction": "not stated"}, {"direction": "Increase"},
                                 {"direction": ""}, {"state_b": None},
                                 {"sentence_numbers": ["2"]}, {"sentence_numbers": [9]},
                                 {"effect": "other", "effect_note": ""}, {"extra_field": "x"}])
def test_check_rejects_a_bad_value(bad):
    with pytest.raises(ValidationError):
        Extraction.model_validate_json(json.dumps(extraction([relationship(**bad)])), context={"n_sentences": 4})


def test_check_rejects_a_missing_field_and_non_json():
    r = relationship()
    del r["site"]
    with pytest.raises(ValidationError):
        Extraction.model_validate_json(json.dumps(extraction([r])))
    with pytest.raises(ValidationError):
        Extraction.model_validate_json('```json\n{"summary": "s", "assay_notes": [], "relationships": []}\n```')
    with pytest.raises(ValidationError):                                   # assay_notes is not optional
        Extraction.model_validate_json(json.dumps({"summary": "s", "relationships": []}))


@pytest.mark.parametrize("notes", [[{"tool": "anti-Y antibody", "measured": "X -> Y", "experiment": "western blot"}],
                                   []])
def test_check_accepts_assay_notes(notes):
    e = Extraction.model_validate_json(json.dumps(extraction([], assay_notes=notes)))
    assert len(e.assay_notes) == len(notes)


@pytest.mark.parametrize("note", [{"tool": "", "measured": "X -> Y", "experiment": "western blot"},
                                  {"tool": "anti-Y antibody", "measured": "X -> Y"},
                                  {"tool": "anti-Y antibody", "measured": "X -> Y", "experiment": "wb", "why": "x"},
                                  "anti-Y antibody"])
def test_check_rejects_a_bad_assay_note(note):
    with pytest.raises(ValidationError):
        Extraction.model_validate_json(json.dumps(extraction([], assay_notes=[note])))


# --- the quote copy and the citation check ---

def test_quote_copy_and_citation_check_keep_every_row():
    sentences = dict(enumerate(split_sentences(TEXT), 1))
    e = Extraction.model_validate(extraction([
        relationship(),
        relationship(molecule_a="Factor Z", molecule_b="Gene W", sentence_numbers=[1, 4]),
        relationship(molecule_b="Protein Q"),
    ]))
    rows = add_checks(e, sentences)
    assert len(rows) == 3
    assert rows[0].quote == sentences[2] and rows[0].citation == "ok"
    assert rows[1].quote == f"{sentences[1]} {sentences[4]}" and rows[1].citation == "ok"
    assert rows[2].citation == "citation unclear" and "Protein Q" in rows[2].citation_note


def test_a_state_name_counts_as_naming_its_side():
    """A mark row names the histone in molecule_b and the mark in state_b; the sentence usually writes only the
    mark, so either form counts (otherwise every mark row would be "citation unclear")."""
    mark = dict(molecule_a="PfGCN5", molecule_b="histone H3", type_b="protein state", state_b="H3K9ac",
                site="K9", effect="acetylates", modification_type="acetylation", sentence_numbers=[1])
    e = Extraction.model_validate(extraction([relationship(**mark),
                                             relationship(**{**mark, "state_b": "H3K14ac"})]))
    rows = add_checks(e, {1: "PfGCN5 acetylates H3K9ac at active promoters."})
    assert rows[0].citation == "ok"
    assert rows[1].citation == "citation unclear" and "histone H3 / H3K14ac" in rows[1].citation_note


def test_name_in_is_loose():
    assert name_in("PMX", "cleaved by PM X in vitro")
    assert name_in("pfgcn5", "PfGCN5 acetylates")
    assert name_in("α-tubulin", "alpha-tubulin binds")
    assert name_in("plasma membrane Ca2+-ATPase (PMCA)", "the plasma membrane Ca2+-ATPase (PMCA) binds")
    assert name_in("PtdIns(3)P", "binds PtdIns(3)P lipids")
    assert not name_in("AP2-G", "AP2-G5 was knocked out")


# --- the extraction loop, with fake model answers ---

def test_extract_runs_the_tool_then_passes_first_time():
    numbered = number_sentences(split_sentences(TEXT))
    good = json.dumps(extraction([relationship()]))
    complete = fake(answer(tool_words="Kinase X phosphorylated Protein Y"), answer(good))
    run = extract("test", numbered, complete=complete, tool_log=None)
    assert run.status == "passed first time"
    assert len(run.tool_calls) == 1
    call = run.tool_calls[0]
    assert call["words"] == "Kinase X phosphorylated Protein Y" and call["returned"][0] == 2
    assert len(call["returned"]) == 3
    assert complete.seen[1][-1]["type"] == "function_call_output"
    assert complete.seen[1][-1]["output"].startswith("[2] ")
    assert run.relationships[0].citation == "ok"


def test_extract_retries_once_with_the_error():
    numbered = number_sentences(split_sentences(TEXT))
    bad = json.dumps(extraction([relationship(effect="stimulates")]))
    good = json.dumps(extraction([]))
    complete = fake(answer(bad), answer(good))
    run = extract("test", numbered, complete=complete, tool_log=None)
    assert run.status == "passed after retry"
    retry = complete.seen[1][-1]
    assert retry["role"] == "user" and "relationships.0.effect" in retry["content"]
    assert run.relationships == []


def test_extract_records_failure_after_second_bad_answer():
    numbered = number_sentences(split_sentences(TEXT))
    run = extract("test", numbered, complete=fake(answer("not json"), answer('{"summary": ""}')), tool_log=None)
    assert run.status == "failed" and run.result is None and len(run.errors) == 2


def test_extract_stops_at_the_tool_call_cap(monkeypatch):
    monkeypatch.setattr(config, "MAX_TOOL_CALLS", 2)
    numbered = number_sentences(split_sentences(TEXT))
    run = extract("test", numbered, complete=fake(*[answer(tool_words="Kinase")] * 5), tool_log=None)
    assert run.status == "failed" and "tool calls" in run.errors[-1]


# --- the shared cache, several workers, and rate limits (fake API client; no network) ---

class FakeClient:
    """Stands in for the OpenAI client: counts calls, raises the given errors first, then answers `text`."""

    def __init__(self, errors=(), text='{"summary": "s", "assay_notes": [], "relationships": []}', delay=0.0):
        import threading
        self.calls, self.errors, self.text, self.delay = 0, list(errors), text, delay
        self.lock = threading.Lock()
        self.responses = self

    def create(self, **payload):
        import time
        with self.lock:
            self.calls += 1
            error = self.errors.pop(0) if self.errors else None
        if error:
            raise error
        time.sleep(self.delay)
        out = {"model": payload["model"], "usage": {"input_tokens": 5, "output_tokens": 1},
               "output": [{"type": "message", "content": [{"type": "output_text", "text": self.text}]}]}
        return type("R", (), {"model_dump": lambda self, **kw: out})()


def api_error(kind, code=None, headers=None):
    import httpx2
    import openai
    request = httpx2.Request("POST", "https://api.openai.com/v1/responses")
    if kind == "connection":
        return openai.APIConnectionError(request=request)
    response = httpx2.Response(429, request=request, headers=headers or {})
    return openai.RateLimitError("rate limited", response=response, body={"code": code})


def use_fake(monkeypatch, tmp_path, client):
    from biomol.extraction import extract as ex
    monkeypatch.setattr(config, "CACHE", tmp_path)
    monkeypatch.setattr(ex, "_client", lambda: client)
    return ex


def test_two_workers_asking_for_the_same_request_make_one_api_call(monkeypatch, tmp_path):
    import threading
    ex = use_fake(monkeypatch, tmp_path, client := FakeClient(delay=0.3))
    barrier, answers = threading.Barrier(3), []

    def ask():
        barrier.wait()
        answers.append(ex.openai_complete("instructions", [{"role": "user", "content": "x"}], []))

    threads = [threading.Thread(target=ask) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert client.calls == 1
    assert sorted(a["_cache_hit"] for a in answers) == [False, True, True]
    assert len({a["text"] for a in answers}) == 1
    cached = list((tmp_path / "responses").rglob("*.json"))
    assert len(cached) == 1 and json.loads(cached[0].read_text())["response"]["model"] == config.MODEL
    assert not list((tmp_path / "responses").rglob("*.tmp"))        # written whole, then renamed


def test_a_rate_limit_is_waited_out_and_is_not_a_failure(monkeypatch, tmp_path):
    import time
    ex = use_fake(monkeypatch, tmp_path, client := FakeClient(errors=[
        api_error("rate", "rate_limit_exceeded", {"retry-after-ms": "10"}), api_error("rate", "rate_limit_exceeded"),
        api_error("connection")]))
    waits = []
    monkeypatch.setattr(time, "sleep", waits.append)
    run = ex.extract("t", number_sentences(split_sentences(TEXT)), tool_log=None)
    assert run.status == "passed first time" and client.calls == 4
    assert run.calls[0]["rate_limit_retries"] == 2 and run.calls[0]["other_retries"] == 1
    assert waits[0] == 0.01                                          # the wait the server asked for


def test_an_exhausted_quota_is_not_retried(monkeypatch, tmp_path):
    ex = use_fake(monkeypatch, tmp_path, client := FakeClient(errors=[api_error("rate", "insufficient_quota")]))
    run = ex.extract("t", number_sentences(split_sentences(TEXT)), tool_log=None)
    assert run.status == "failed" and client.calls == 1 and "RateLimitError" in run.errors[0]


def test_cached_complete_reads_the_cache_and_never_calls_the_api(monkeypatch, tmp_path):
    ex = use_fake(monkeypatch, tmp_path, FakeClient())
    items = [{"role": "user", "content": "x"}]
    with pytest.raises(ex.NotCached):
        ex.cached_complete("instructions", items, [])
    ex.openai_complete("instructions", items, [])
    monkeypatch.setattr(ex, "_client", lambda: pytest.fail("cached_complete called the API"))
    assert ex.cached_complete("instructions", items, [])["_cache_hit"] is True
