"""Extraction stage 3: prompt v2 on the full text of the batch-3 papers, compared with the hand-checked batch-3 rows.

    LLM_EXTRACT_MODEL=gpt-6.2-sol uv run python -m biomol.extraction.stage3          # free: inputs, estimate, baseline
    LLM_EXTRACT_MODEL=gpt-6.2-sol uv run python -m biomol.extraction.stage3 --run    # call the model (cached), sheet

Settings: prompt v2, reasoning effort medium (as in stage 2), at most 150 tool calls per paper; the model comes from
LLM_EXTRACT_MODEL (config.MODEL). One model call sequence per paper on its full text; the paper is never split.
Papers run in parallel, `--workers` at a time (default 4; 1 runs them one after another, as before). Everything in
the sheet and the report is in paper order, whatever order the papers finish in. A paper that fails is reported and
the others carry on.

**Papers**: the distinct paper_id values of review/pf_batch03_interactions.csv, in file order, that Europe PMC marks
open access and whose PMC XML is already cached under .cache/downloads/pf_batch03/ (`pmc/`, else `pmc_ncbi/`).
Nothing is fetched. Any other paper is reported as skipped, with its number of checked rows.

**Comparison**: for each checked row, the model rows of the same paper whose two names match it in either order
after light normalisation (`side_keys`: the molecule name, and the state name for a mark). Code never decides that a
model row is right or wrong: it lists candidates, and a person fills in `found` and `effect_matches`. There is no
score against the checked rows.

**Counts** (`tallies`), per paper, next to the same counts for the previous run (the prompt as committed in
`PREVIOUS_RUN`, replayed from the cache, so it costs nothing): plain tallies of what the model wrote (rows, duplicate
groups, rows carrying a state, earlier-work rows, "other" rows). Lab tools are no longer rows: prompt v2.1 puts them
in `assay_notes`, which are counted and listed on their own. Code checks facts and people judge: whether a row is
right is decided by reading the paper, never by code. No row is removed or changed.

**Duplicates** (`duplicate_groups`): rows of one paper that name the same two molecules (normalised as for the
comparison, in either order) with the same source and the same effect, and with no clash: "not stated" matches any
organism but two different organisms for one molecule (a parasite and a human kinase) are two relationships; an empty
state or site matches any but two different named states (H3K9ac, H3K14ac) or named sites are two rows. Two different
claims about one pair are two rows under ONE ROW PER RELATIONSHIP, so they are not duplicates; the pairs that carry
more than one effect are counted on their own line. Code reports the groups and the fields that differ inside each
group.

The sheet (review/<date>_batch3_<model>.xlsx, one per model and day) holds paper text: it is git-ignored and must
never be committed. An existing sheet is never overwritten. Its "run" tab carries the provenance the file name does
not: the date, model, prompt version and sha256, commit, papers, rows and cost.
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime
import json
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from . import config, judging
from .export_kb import export_bayesian_kb
from .extract import ExtractionRun, cached_complete, extract, prompt, prompt_sha256, sent_part
from .fulltext import Paper, numbered_paper
from .link import link_relationships
from .names import candidates, matching_pairs, name_key, organism, row_keys, sites
from .schema import Relationship
from .tier import classify_tier

PROMPT_VERSION = "v2"
REASONING_EFFORT = "medium"
MAX_TOOL_CALLS = 150
WORKERS = 4
ROWS = config.ROOT / "review" / "pf_batch03_interactions.csv"
DOWNLOADS = config.ROOT / ".cache" / "downloads" / "pf_batch03"
SHEET_DIR = config.ROOT / "review"
WHAT = "batch3"            # file names are <date>_<what>_<model>.xlsx; the provenance is in the sheet's "run" tab
PROMPT_FILE = f"src/biomol/extraction/prompts/extract_{PROMPT_VERSION}.txt"
# Earlier runs on the same 13 papers, measured, each from its own report at the commit named. They are printed as
# reference lines because every one of them answered in a format the current check rejects, so their cached answers
# cannot be replayed. Run 2's duplicate groups were counted with the old key, which left effect out, so that one
# figure is not like for like; its prompt hash is of the whole file, as `prompt()` hashed it then.
RECORD = [("run 2", "9ad029e", "prompt c0f72121, cap 100",
           {"gpt-6.2-sol": {"rows": 622, "dup_groups": 17, "earlier_work": 224, "other": 80, "cost_usd": 4.195},
            "gpt-6.1-terra": {"rows": 403, "dup_groups": 4, "earlier_work": 129, "other": 36, "cost_usd": 1.135}}),
          ("the v2.3 run", "e9208df", "prompt d45685da, cap 150",
           {"gpt-6.2-sol": {"rows": 563, "dup_groups": 6, "earlier_work": 248, "other": 76, "cost_usd": 3.912},
            "gpt-6.1-terra": {"rows": 375, "dup_groups": 3, "earlier_work": 128, "other": 43, "cost_usd": 1.125}})]
PREVIOUS_RUN = "db57d7f"   # the commit whose extract_v2.txt the previous run used; its answers are in the cache
# Fields that say how one claim was measured and written up, not what it claims (WRITE_UP), and fields that say
# where it was read or put it in other words (WORDING). A duplicate group that differs only in these is the same
# claim written twice. A group differing in anything else differs in what it claims, and a person decides it.
WRITE_UP = ("readout", "experiment")
WORDING = ("sentence_numbers", "note", "authors_conclusion", "context")
NEW_FIELDS = ["type_a", "type_b", "state_a", "state_b", "part_of_a", "part_of_b", "tag_a", "tag_b",
              "complex_members", "regulation_level", "site_resolved", "modification_type", "readout",
              "authors_conclusion", "author_interpretation", "used_to_measure", "screen_hit", "followed_up", "followup_experiment",
              "disagrees_with_earlier"]
SPREAD_FIELDS = ["effect", "regulation_level", "direction", "direct", "site_resolved", "screen_hit",
                 "modification_type", "author_interpretation", "tier"]
# Plain tallies of what the model wrote. Code does not judge whether a row is right: that is done by reading papers.
COUNTS = [("rows", "rows"), ("dup_groups", "duplicate groups"), ("largest_group", "largest duplicate group"),
          ("state_rows", "rows with a state filled"), ("earlier_work", "earlier-work rows"),
          ("other", 'effect "other"'), ("no_effect", 'effect "no effect"'),
          ("conclusion_rows", "rows with authors_conclusion filled")]


def use_settings() -> None:
    config.PROMPT_VERSION = PROMPT_VERSION
    config.PROMPT_PATH = config.PROMPT_PATH.with_name(f"extract_{PROMPT_VERSION}.txt")
    config.REASONING_EFFORT = REASONING_EFFORT
    config.MAX_TOOL_CALLS = MAX_TOOL_CALLS


# --- duplicates and counts ---------------------------------------------------------------------------------------

def _slot(organism_name: str, state: str) -> tuple[str | None, str]:
    """What one side of a row must agree on to be the same molecule: its organism, where None is "not stated" and
    matches anything, and its state (a mark or other modified form), which must match exactly.

    An empty state is a state of its own and no longer matches a named one (2026-12-27, after reading the papers
    behind five groups on the 2026-12-26 sol sheet). A row naming a mark and a row leaving the state empty are
    usually two measurements: on 33839154 the H3K9me3 row is the anti-H3K9me3 blot and the state-less row is the
    assay on free histone against the nucleosome, which is about the substrate and not a mark; on 40156869 one row
    is total Pf H2B.Z and the other acetylated Pf H2B.Z, each ChIPed separately. Both are two rows."""
    return organism(organism_name), name_key(state)


def _clash(x: tuple, y: tuple, states: bool = True) -> bool:
    """Whether two sides cannot be the same molecule. `states=False` compares the organisms only, for the one case
    that is the same claim whatever the state says: the same finding cited from the same earlier paper twice."""
    (org_x, state_x), (org_y, state_y) = x, y
    if org_x and org_y and org_x != org_y:
        return True
    return states and state_x != state_y


def _merge(x: tuple, y: tuple) -> tuple:
    return (x[0] or y[0], x[1] or y[1])


def _one_cited_finding(a, b) -> bool:
    """Whether two rows are one finding cited from the same earlier paper, written twice. A paper often states a
    cited result in the Introduction and again in the Discussion, and the model writes a row for each: on 40156869
    sentences 28 and 390 gave two rows apiece for PfSir2A and PfSir2B on Pf H2B.Z, both citing [14], one naming the
    acetylated form and one not. Neither row carries an experiment or a readout, because neither measured anything
    here, which is what separates this from two measurements of one pair.

    The same claim, so the effect and the direction must match, and the states and sites may differ only by one
    side being empty. Two different named marks cited from one reference (H3K9ac and H3K14ac from [55], H3K4me2
    and H3K4me3 from [35]) are two claims, as they are anywhere else: measured on the 2026-12-26 answers, letting
    this rule cross two named states took sol from 14 groups to 28 by reuniting exactly the mark pairs the state
    rule separates."""
    ref = a.cited_ref.strip()
    if not (a.source == b.source == "earlier work"
            and bool(ref) and ref == b.cited_ref.strip()
            and (a.effect, a.direction) == (b.effect, b.direction)
            and not any(r.experiment.strip() or r.readout.strip() for r in (a, b))):
        return False
    for x, y in ((a.state_a, b.state_a), (a.state_b, b.state_b)):
        key_x, key_y = name_key(x), name_key(y)
        if key_x and key_y and key_x != key_y:
            return False
    sites_a, sites_b = sites(a.site), sites(b.site)
    return not (sites_a and sites_b and not sites_a & sites_b)


def duplicate_groups(rels: list) -> list[list[int]]:
    """Groups of two or more rows (indexes into `rels`, one paper's rows) that make the same claim: the same two
    molecules, in either order (each side matched on its molecule name and its state name, as in `side_keys`), the
    same source, the same effect, the same direction, and no clash:
    - organisms: "not stated" matches any, but two different organisms for one molecule are not duplicates;
    - states: the state must match exactly. Two named states (H3K9ac and H3K14ac) are two relationships, and so are
      a named state and an empty one, which is usually a second measurement rather than the same claim;
    - sites: the site must match too. An empty site no longer matches a named one, and rows naming different sites
      are not duplicates (one row per named site is allowed); two site lists match if they share a position.
    One narrow exception (`_one_cited_finding`) crosses the state and site rules: two earlier-work rows for the same
    pair citing the same reference, neither carrying an experiment or a readout, are one cited finding written
    twice, however their states read.
    Effect is part of the key because ONE ROW PER RELATIONSHIP calls two different claims about one pair two rows
    ("A binds B" and "A phosphorylates B" can both be true); a measured consequence (activates, inhibits) is then
    its own row by the same rule. Pairs carrying more than one effect are counted by `pairs_with_several_effects`.
    A row joins a group when it matches a row in it and clashes with nothing in the group. Rows are taken in order,
    so a row that could join two groups that clash with each other joins the first, and the two stay apart."""
    n = len(rels)
    keys = row_keys(rels)
    parent, flip = list(range(n)), [False] * n          # flip: names reversed relative to the parent row
    slots = [[_slot(r.organism_a, r.state_a), _slot(r.organism_b, r.state_b)] for r in rels]  # per root, its order
    site_sets = [sites(r.site) for r in rels]                                      # per group root

    def find(i: int) -> tuple[int, bool]:
        if parent[i] == i:
            return i, False
        root, f = find(parent[i])
        parent[i], flip[i] = root, flip[i] ^ f
        return root, flip[i]

    def join(i: int, j: int, reversed_: bool, cited_twice: bool = False) -> bool:
        (ri, fi), (rj, fj) = find(i), find(j)
        if ri == rj:
            return True
        f = fi ^ reversed_ ^ fj                          # group j's order relative to group i's
        a, b = slots[rj][::-1] if f else slots[rj]
        x, y = slots[ri]
        if _clash(x, a, states=not cited_twice) or _clash(y, b, states=not cited_twice):
            return False
        if not cited_twice and (bool(site_sets[ri]) != bool(site_sets[rj])
                                or (site_sets[ri] and not site_sets[ri] & site_sets[rj])):
            return False
        parent[rj], flip[rj] = ri, f
        slots[ri], site_sets[ri] = [_merge(x, a), _merge(y, b)], site_sets[ri] | site_sets[rj]
        return True

    for i, j, reversed_ in matching_pairs(keys):
        if (rels[i].source, rels[i].effect, rels[i].direction) == (rels[j].source, rels[j].effect,
                                                                    rels[j].direction):
            join(i, j, reversed_)
    for i, j, reversed_ in matching_pairs(keys):         # the one cited finding written twice, whatever its state
        if _one_cited_finding(rels[i], rels[j]):
            join(i, j, reversed_, cited_twice=True)
    groups = collections.defaultdict(list)
    for i in range(n):
        groups[find(i)[0]].append(i)
    return sorted((g for g in groups.values() if len(g) > 1), key=lambda g: g[0])


def pairs_with_several_effects(rels: list) -> list[tuple[str, str, list[str]]]:
    """(molecule_a, molecule_b, the effects) for each pair of one paper, from one source, whose rows carry more than
    one effect. ONE ROW PER RELATIONSHIP allows this, so it is never a fault; before the December prompt these rows
    were duplicates, and this keeps that signal in sight. Names are matched as in `duplicate_groups`."""
    parent = list(range(len(rels)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j, _ in matching_pairs(row_keys(rels)):
        if rels[i].source == rels[j].source:
            parent[find(j)] = find(i)
    effects: dict[int, list[str]] = collections.defaultdict(list)
    for i, r in enumerate(rels):
        if r.effect not in effects[find(i)]:
            effects[find(i)].append(r.effect)
    return [(rels[i].molecule_a, rels[i].molecule_b, effects[i]) for i in sorted(effects) if len(effects[i]) > 1]


def _comparable(v):
    return json.dumps(sorted(v) if isinstance(v, list) else v, ensure_ascii=False)


def differing_fields(rows: list) -> list[str]:
    """The model's own fields (not the quote or the citation check) whose values are not all the same."""
    return [f for f in Relationship.model_fields if len({_comparable(getattr(r, f)) for r in rows}) > 1]


def tallies(rels: list) -> dict[str, int]:
    """The counts for a list of rows (one paper's): tallies of what the model wrote, no judgement."""
    groups = duplicate_groups(rels)
    return {"rows": len(rels),
            "dup_groups": len(groups), "largest_group": max((len(g) for g in groups), default=0),
            "state_rows": sum(bool(r.state_a or r.state_b) for r in rels),
            "earlier_work": sum(r.source == "earlier work" for r in rels),
            "other": sum(r.effect == "other" for r in rels),
            "no_effect": sum(r.effect == "no effect" for r in rels),
            "conclusion_rows": sum(bool(r.authors_conclusion.strip()) for r in rels)}


def assay_notes(run: ExtractionRun) -> list:
    """The run's assay notes (lab tools that measured a relationship). Prompt v2.1 keeps lab tools out of the
    relationships list, so these are reported on their own."""
    return list(run.result.assay_notes) if run.result else []


def other_notes(rels: list, n: int = 10) -> list[tuple[str, int]]:
    """The commonest effect_note values of the "other" rows (case, spacing and a final full stop ignored)."""
    notes = (re.sub(r"\s+", " ", r.effect_note).strip().rstrip(".").casefold() for r in rels if r.effect == "other")
    return collections.Counter(notes).most_common(n)


def paper_tallies(papers: list[dict], runs: dict[str, ExtractionRun]) -> dict[str, dict[str, int]]:
    """Per paper, and "all": the counts. Duplicate groups never cross papers, so the totals are sums (the largest
    group is the largest of any paper)."""
    out = {p["paper_id"]: tallies(runs[p["paper_id"]].relationships) for p in papers}
    total = {k: sum(f[k] for f in out.values()) for k, _ in COUNTS}
    total["largest_group"] = max((f["largest_group"] for f in out.values()), default=0)
    return {**out, "all": total}


def duplicate_summary(papers: list[dict], runs: dict[str, ExtractionRun]) -> dict:
    groups = [[runs[p["paper_id"]].relationships[i] for i in g]
              for p in papers for g in duplicate_groups(runs[p["paper_id"]].relationships)]
    fields = collections.Counter(f for g in groups for f in differing_fields(g))
    differ = [set(differing_fields(g)) for g in groups]
    write_up, both = set(WRITE_UP), set(WRITE_UP) | set(WORDING)
    counts = {"identical": sum(not d for d in differ),
              "write_up_only": sum(bool(d) and d <= write_up for d in differ),
              "write_up_and_wording": sum(bool(d) and not d <= write_up and d <= both for d in differ)}
    return {"groups": len(groups), "rows": sum(map(len, groups)), "largest": max(map(len, groups), default=0),
            "fields": fields.most_common(), **counts,
            "claim_differs": len(groups) - sum(counts.values())}


# --- inputs -----------------------------------------------------------------------------------------------------

def _record(pmid: str) -> dict:
    path = DOWNLOADS / "epmc" / f"{pmid}.json"
    if not path.exists():
        return {}
    j = json.loads(path.read_text())
    results = (j.get("resultList") or {}).get("result") or []
    return next((r for r in results if r.get("pmid") == pmid), results[0] if results else {})


def _xml_path(pmcid: str) -> Path | None:
    return next((p for p in (DOWNLOADS / "pmc" / f"{pmcid}.xml", DOWNLOADS / "pmc_ncbi" / f"{pmcid}.xml")
                 if p.exists()), None)


def prepare() -> tuple[list[dict], list[dict]]:
    """(papers to run, papers skipped). Every checked row is kept, numbered by its line in the CSV (header = 1)."""
    rows = [dict(r, csv_row=i) for i, r in enumerate(csv.DictReader(ROWS.open(newline="")), 2)]
    run, skipped = [], []
    for pmid in dict.fromkeys(r["paper_id"] for r in rows):
        checked = [r for r in rows if r["paper_id"] == pmid]
        rec = _record(pmid)
        pmcid = rec.get("pmcid") or ""
        xml = _xml_path(pmcid) if pmcid else None
        if rec.get("isOpenAccess") != "Y" or xml is None:
            reason = "not open access" if rec.get("isOpenAccess") != "Y" else "no cached PMC XML"
            skipped.append({"paper_id": pmid, "reason": reason, "checked": checked})
            continue
        run.append({"paper_id": pmid, "pmcid": pmcid, "title": rec.get("title", ""), "checked": checked,
                    "xml_source": xml.parent.name, "full": numbered_paper(xml.read_bytes())})
    return run, skipped


# --- running the papers -----------------------------------------------------------------------------------------

def high_cost(paper: dict) -> float:
    """The high estimate for one paper (see `estimate`); 0 when the model has no price. Used by the budget stop,
    which therefore also holds back a paper whose answer is already cached once spending is near the budget."""
    p = config.PRICES.get(config.MODEL)
    if p is None:
        return 0.0
    base = len(prompt()) / 4 + len(paper["full"].text) / 4
    return (sum(base + 3000 * k for k in range(8)) * max(p.get("cache_write_30m", 0), p["input"])
            + 30_000 * p["output"]) / 1e6


def _new_cost(run: ExtractionRun) -> float:
    return sum(c["cost_usd"] or 0 for c in run.calls if not c["cache_hit"])


def run_papers(papers: list[dict], workers: int = WORKERS, budget: float | None = None,
               run_one=None) -> dict[str, ExtractionRun]:
    """Run every paper, `workers` at a time, and return the runs in paper order. A paper that raises is recorded as
    failed and the others carry on. With a budget, a paper is started only if the money spent so far, plus the high
    estimates of the papers still running, plus its own high estimate, stays within it."""
    def _default_run_one(paper_item: dict) -> ExtractionRun:
        r = extract(paper_item["paper_id"], paper_item["full"].text,
                    references=getattr(paper_item["full"], "references", None))
        if r.relationships:
            r.relationships = link_relationships(r.relationships, paper_item["full"].text)
        return r

    run_one = run_one or _default_run_one
    lock = threading.Lock()
    state = {"spent": 0.0, "reserved": 0.0, "done": 0}

    def work(p: dict) -> ExtractionRun:
        high = high_cost(p) if budget is not None else 0.0
        with lock:
            if budget is not None and state["spent"] + state["reserved"] + high > budget:
                state["done"] += 1
                print(f"[{state['done']}/{len(papers)}] {p['paper_id']}: not run (budget ${budget:.2f}: "
                      f"${state['spent']:.2f} spent, ${state['reserved']:.2f} in flight, this paper up to "
                      f"${high:.2f})", flush=True)
                return ExtractionRun(p["paper_id"], status="not run", errors=["not run: budget stop"])
            state["reserved"] += high
        try:
            run = run_one(p)
        except Exception as e:                          # a crash in one paper must not stop the others
            run = ExtractionRun(p["paper_id"], errors=[f"crashed: {type(e).__name__}: {e}"])
        with lock:
            state["reserved"] -= high
            state["spent"] += _new_cost(run)
            state["done"] += 1
            waits = sum(c.get("rate_limit_retries", 0) for c in run.calls)
            print(f"[{state['done']}/{len(papers)}] {p['paper_id']}: {run.status}, {len(run.relationships)} rows, "
                  f"{len(run.tool_calls)} tool calls" + (f", {waits} rate-limit retries" if waits else "")
                  + f" (new spending so far ${state['spent']:.2f})", flush=True)
        return run

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {p["paper_id"]: pool.submit(work, p) for p in papers}
    return {pid: f.result() for pid, f in futures.items()}


def previous_prompt() -> str | None:
    """The prompt text the previous run used, from git; None if git cannot give it."""
    try:
        return subprocess.run(["git", "show", f"{PREVIOUS_RUN}:{PROMPT_FILE}"], cwd=config.ROOT, check=True,
                              capture_output=True, text=True, encoding="utf-8").stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def replay_previous(papers: list[dict]) -> dict[str, ExtractionRun] | None:
    """The previous run on this model, rebuilt from the cache only (never a paid call); None if its prompt is
    unavailable, or if not one paper comes back (then there is no baseline and the reason is printed). A paper whose
    answers are not all cached comes back failed with a NotCached error; one whose cached answer no longer passes the
    current format check comes back failed with that error, which is what a change to the answer format does."""
    text = previous_prompt()
    if text is None:
        return None
    text = sent_part(text)                                  # as it would be sent today, note stripped
    runs = {p["paper_id"]: extract(p["paper_id"], p["full"].text, complete=cached_complete, tool_log=None,
                                   instructions=text) for p in papers}
    if not any(_passed(r) for r in runs.values()):
        why = collections.Counter(
            "its answers are not in the cache" if "NotCached" in r.errors[0]
            else "its cached answers no longer pass the current format check (the answer format changed)"
            for r in runs.values() if r.errors)
        print(f"No baseline: the previous run ({PREVIOUS_RUN}) does not replay on {config.MODEL}: "
              + "; ".join(f"{h} ({n} paper(s))" for h, n in why.most_common()))
        return None
    return runs


def _replayed(run: ExtractionRun | None) -> bool:
    return run is not None and not any("NotCached" in e for e in run.errors)


def _all_replayed(papers: list[dict], previous: dict[str, ExtractionRun] | None) -> bool:
    return bool(previous) and all(_replayed(previous.get(p["paper_id"])) for p in papers)


def estimate(papers: list[dict], previous: dict[str, ExtractionRun] | None) -> None:
    """~4 characters per token. Typical: 4 model calls per paper (stage 2 averaged about 3), each resending the
    prompt and paper (written to the cache on the first call, read from it after) plus about 3,000 new tokens of
    conversation per call, and 15,000 output tokens (stage 2 averaged 8,400 with half as many fields). High: 8
    calls, 30,000 output tokens, all input at the cache-write price (or plain input price if higher). Run 1's
    measured cost on the same model and papers is printed too: it is the better guide."""
    p = config.PRICES.get(config.MODEL)
    if p is None:
        print(f"No official price for {config.MODEL} in config.PRICES: the cost cannot be estimated and will print "
              f"as unknown.")
        return
    write = p.get("cache_write_30m", p["input"])
    sys_t = len(prompt()) / 4
    low = high = 0.0
    for x in papers:
        base = sys_t + len(x["full"].text) / 4
        low += (base * write + 3 * (base * p["cached_input"] + 3000 * write) + 15_000 * p["output"]) / 1e6
        high += high_cost(x)
    print(f"Estimate for {len(papers)} papers on {config.MODEL}: formula about ${low:.2f} typical, ${high:.2f} high. "
          f"Answers already in the cache cost nothing.")
    if _all_replayed(papers, previous):
        runs = [previous[x["paper_id"]] for x in papers]
        cost = sum(c["cost_usd"] or 0 for r in runs for c in r.calls)
        print(f"The previous run on {config.MODEL} (prompt at {PREVIOUS_RUN}), measured: ${cost:.3f} for "
              f"{sum(len(r.relationships) for r in runs)} rows, {sum(len(r.calls) for r in runs)} model calls.")
    else:
        print(f"The previous run on {config.MODEL} does not replay in full (see above): no measured cost to "
              f"compare, and no baseline column in the counts.")


# --- the sheet ---------------------------------------------------------------------------------------------------

def _value(v) -> str:
    return "; ".join(map(str, v)) if isinstance(v, list) else str(v)


def _short(r, rid: str) -> str:
    effect = r.effect + (f" ({r.site})" if r.site else "") + (f": {r.effect_note}" if r.effect_note else "")
    a = r.molecule_a + (f" [{r.state_a}]" if r.state_a else "")
    b = r.molecule_b + (f" [{r.state_b}]" if r.state_b else "")
    return (f"{rid} | {a} -> {b} | {effect} | direction: {r.direction} | level: {r.regulation_level or '-'} | "
            f"changed: {r.what_changed} | direct: {r.direct} | {r.source} | {'; '.join(r.evidence_type)} | "
            f"sentences {r.sentence_numbers}")


def model_rows(papers: list[dict], runs: dict[str, ExtractionRun]) -> list[dict]:
    """Every model row with an id (m001, ...), its paper, its sections, its duplicate group (d001, ...) if any, and
    the checked rows it is a candidate for."""
    out, n, d = [], 0, 0
    for p in papers:
        rels = runs[p["paper_id"]].relationships
        hits = collections.defaultdict(list)
        for c in p["checked"]:
            for i, _ in candidates(c, rels):
                hits[i].append(str(c["csv_row"]))
        group_of = {}
        for g in duplicate_groups(rels):
            d += 1
            group_of.update({i: f"d{d:03d}" for i in g})
        for i, r in enumerate(rels):
            n += 1
            sections = list(dict.fromkeys(p["full"].section_of.get(k, "?") for k in r.sentence_numbers))
            out.append({"id": f"m{n:03d}", "paper_id": p["paper_id"], "index": i, "rel": r,
                        "section": "; ".join(sections), "dup_group": group_of.get(i, ""),
                        "candidate_for_csv_rows": ", ".join(hits[i])})
    return out


def comparison(papers: list[dict], runs: dict[str, ExtractionRun], mrows: list[dict]) -> list[dict]:
    ids = {(m["paper_id"], m["index"]): m["id"] for m in mrows}
    out = []
    for p in papers:
        run = runs[p["paper_id"]]
        for c in p["checked"]:
            cand = candidates(c, run.relationships)
            if run.status in ("failed", "not run"):
                status = "paper failed" if run.status == "failed" else "paper not run (budget stop)"
            else:
                status = f"{len(cand)} candidate(s)" if cand else "no candidate found"
            rels = run.relationships
            out.append({
                "csv_row": c["csv_row"], "paper_id": p["paper_id"], "checked_a": c["gene_a/molecule"],
                "checked_b": c["gene_b"], "checked_effect": c["effect_of_a_on_b"],
                "checked_what_changed": c.get("what_changed", ""), "checked_sentence": c["sentence"],
                "status": status, "n_candidates": len(cand),
                "candidates": "\n".join(_short(rels[i], ids[p["paper_id"], i]) + ("" if o == "same order"
                                        else " (names reversed)") for i, o in cand),
                "candidate_quotes": "\n".join(f"{ids[p['paper_id'], i]}: {rels[i].quote}" for i, _ in cand),
                "found": "", "effect_matches": "", "your_note": "",
            })
    return out


def duplicate_rows(mrows: list[dict]) -> list[dict]:
    """One line per duplicate group: its rows, organisms, and each field that differs with every row's value."""
    by_group = collections.defaultdict(list)
    for m in mrows:
        if m["dup_group"]:
            by_group[m["dup_group"]].append(m)
    out = []
    for gid, ms in by_group.items():
        rels = [m["rel"] for m in ms]
        fields = differing_fields(rels)
        out.append({
            "group": gid, "paper_id": ms[0]["paper_id"], "source": rels[0].source,
            "molecule_a": " / ".join(dict.fromkeys(r.molecule_a for r in rels)),
            "molecule_b": " / ".join(dict.fromkeys(r.molecule_b for r in rels)),
            "rows": len(ms), "row_ids": ", ".join(m["id"] for m in ms),
            "organisms": " | ".join(dict.fromkeys(f"{r.organism_a} / {r.organism_b}" for r in rels)),
            "differs_in": ", ".join(fields),
            "differences": "\n".join(f"{f}: " + " | ".join(f"{m['id']}={_value(getattr(m['rel'], f))}" for m in ms)
                                     for f in fields),
        })
    return out


def field_use(rels: list) -> tuple[list[tuple], list[tuple]]:
    """(filled counts for the new fields, value spreads). A text or list field counts as filled when it is not
    empty; a yes/no field is counted by its "yes" answers."""
    filled = []
    for f in NEW_FIELDS:
        vals = [getattr(r, f) for r in rels]
        if f in ("site_resolved", "screen_hit", "followed_up", "disagrees_with_earlier"):
            filled.append((f, "yes", sum(v == "yes" for v in vals), len(vals)))
        else:
            filled.append((f, "filled", sum(bool(v) for v in vals), len(vals)))
    spread = [(f, v or '""', n) for f in SPREAD_FIELDS
              for v, n in collections.Counter(getattr(r, f) for r in rels).most_common()]
    return filled, spread


def _sheet(wb: Workbook, title: str, columns: list[str], rows: list[list], widths: dict[str, int],
           wrap: bool = True, first: bool = False):
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    ws.append(columns)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="D9E1F2")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for r in rows:
        ws.append(r)
    for i, col in enumerate(columns, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = widths.get(col, 12)
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(vertical="top", wrap_text=wrap)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def _dropdown(ws, columns: list[str], col: str, choices: str) -> None:
    letter = ws.cell(1, columns.index(col) + 1).column_letter
    dv = DataValidation(type="list", formula1=f'"{choices}"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"{letter}2:{letter}{max(ws.max_row, 2)}")


def model_name() -> str:
    """The short name of the model for a file name: gpt-6.2-sol -> sol."""
    return config.MODEL.rsplit("-", 1)[-1]


def sheet_path() -> Path:
    """One sheet per model and prompt text, so a new prompt never writes over a sheet someone has been filling in."""
    return SHEET_DIR / f"{datetime.date.today():%Y-%m-%d}_{WHAT}_{model_name()}.xlsx"


def _passed(run: ExtractionRun | None) -> bool:
    return run is not None and run.status in ("passed first time", "passed after retry") and _replayed(run)


def _state(run: ExtractionRun | None) -> str:
    if run is None:
        return "?"
    return "not cached" if not _replayed(run) else run.status


def compared_papers(papers: list[dict], runs: dict[str, ExtractionRun],
                    previous: dict[str, ExtractionRun] | None) -> list[dict]:
    """The papers that passed in this run and, when a previous run is given, in that one too: the only ones the
    totals are over."""
    return [p for p in papers if _passed(runs.get(p["paper_id"]))
            and (previous is None or _passed(previous.get(p["paper_id"])))]


def count_table(papers: list[dict], runs: dict[str, ExtractionRun],
                previous: dict[str, ExtractionRun] | None) -> list[list]:
    """Per paper, then "all": for each count, the previous run's (empty when none is given) and this run's. A run
    that failed, did not run or is not cached shows that instead of counts, since its empty row list would count as
    zeros; "all" sums only the papers that passed in both runs, and its label says how many."""
    rows = []
    for p in papers:
        now, before = runs.get(p["paper_id"]), (previous or {}).get(p["paper_id"])
        f_now = tallies(now.relationships) if _passed(now) else None
        f_before = tallies(before.relationships) if _passed(before) else None
        cells = [p["paper_id"]]
        for k, _ in COUNTS:
            cells += ["" if previous is None else (f_before[k] if f_before else _state(before)),
                      f_now[k] if f_now else _state(now)]
        rows.append(cells)
    both = compared_papers(papers, runs, previous)
    t_now = paper_tallies(both, runs)["all"]
    t_before = paper_tallies(both, previous)["all"] if previous is not None else None
    cells = [f"all ({len(both)} papers)"]
    for k, _ in COUNTS:
        cells += ["" if t_before is None else t_before[k], t_now[k]]
    return rows + [cells]


def summary_facts(papers: list[dict], runs: dict[str, ExtractionRun], elapsed_s: float | None) -> dict:
    """The figures the summary tab states, every one of them already counted elsewhere: the per-paper numbers the
    papers tab holds, added up, plus the provenance the file name drops. `elapsed_s` is the only thing measured
    for the tab: how long the whole run actually took, wall clock."""
    rs = [runs[p["paper_id"]] for p in papers]
    calls = [c for x in rs for c in x.calls]
    cost = [c["cost_usd"] for c in calls]
    return {"date": f"{datetime.date.today():%Y-%m-%d}",
            "model": config.MODEL,
            "elapsed_s": elapsed_s,
            "papers": len(papers),
            "rows": sum(len(x.relationships) for x in rs),
            "assay_notes": sum(len(assay_notes(x)) for x in rs),
            "model_calls": len(calls),
            "new_calls": sum(not c["cache_hit"] for c in calls),
            "tool_calls": sum(len(x.tool_calls) for x in rs),
            "input_tokens": sum(c["prompt_tokens"] for c in calls),
            "output_tokens": sum(c["completion_tokens"] for c in calls),
            "cost": "unknown" if None in cost else f"${sum(c or 0 for c in cost):.3f}",
            "prompt_file": f"{PROMPT_FILE} ({config.PROMPT_VERSION}, effort {config.REASONING_EFFORT}, at most "
                           f"{config.MAX_TOOL_CALLS} tool calls)",
            "prompt_sha256": prompt_sha256(),
            "commit": _commit()}


def view_rows(mrows: list[dict]) -> list[dict]:
    """The working view's rows: values that already exist, in reading order (paper, then tier). No row is left
    out and none is changed."""
    out = []
    for m in sorted(mrows, key=judging.tier_sort_key):
        r = m["rel"]
        row = {"id": m["id"], "paper_id": m["paper_id"], "tier": r.tier or classify_tier(r),
               "verdict": "", "curator_note": ""}
        for c in judging.VIEW_COLUMNS:
            if c not in row:
                row[c] = _value(getattr(r, c))
        out.append(row)
    return out


def _commit() -> str:
    """The commit the code and prompt are at, with "+ uncommitted changes" when the tree is dirty."""
    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=config.ROOT, check=True,
                              capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "src", "tests"], cwd=config.ROOT, check=True,
                               capture_output=True, text=True).stdout.strip()
        return head + (" + uncommitted changes" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _paper_rows(papers: list[dict], skipped: list[dict], runs: dict[str, ExtractionRun],
                paper_cols: list[str]) -> list[list]:
    """One line per paper, as the papers tab has always held it."""
    rows = []
    for p in papers:
        run, calls = runs[p["paper_id"]], runs[p["paper_id"]].calls
        cost = [c["cost_usd"] for c in calls]
        rows.append([p["paper_id"], p["pmcid"], p["title"], p["xml_source"], len(p["full"].section_of),
                     len(p["checked"]), run.status, len(run.relationships), len(assay_notes(run)),
                     len(run.tool_calls), len(calls),
                     *[sum(c.get(k, 0) for c in calls) for k in ("prompt_tokens", "cached_tokens",
                                                                 "cache_write_tokens", "completion_tokens",
                                                                 "reasoning_tokens", "rate_limit_retries",
                                                                 "waited_s")],
                     "unknown" if None in cost else round(sum(cost), 4), "\n".join(run.errors),
                     run.result.summary if run.result else ""])
    for s in skipped:
        rows.append([s["paper_id"], "", "", "", "", len(s["checked"]), f"skipped: {s['reason']}",
                     *[""] * (len(paper_cols) - 7)])
    return rows


def _view_sheet(wb: Workbook, title: str, rows: list[dict], first: bool = False):
    """One of the two working pages: the same columns, a light band per paper, the header and the id column held
    in place, and an empty verdict to choose from."""
    cols = judging.VIEW_COLUMNS
    ws = _sheet(wb, title, cols, [[x[c] for c in cols] for x in rows], judging.VIEW_WIDTHS, first=first)
    ws.freeze_panes = "B2"
    _dropdown(ws, cols, "verdict", judging.VERDICTS)
    band, shade, paper = PatternFill("solid", fgColor="F2F2F2"), False, None
    for i, x in enumerate(rows, start=2):
        if x["paper_id"] != paper:
            paper, shade = x["paper_id"], not shade
        if shade:
            for c in ws[i]:
                c.fill = band
    return ws


def write_sheet(papers: list[dict], skipped: list[dict], runs: dict[str, ExtractionRun],
                previous: dict[str, ExtractionRun] | None, elapsed_s: float | None = None) -> None:
    """The judging workbook: five pages for the reader first, then the data pages they come from.

    The reader's pages are views. They hold no figure that is not already in the pages behind them, except how
    long the run took, which `main` times.
    """
    wb = Workbook()
    mrows = model_rows(papers, runs)
    view = view_rows(mrows)
    comp = comparison(papers, runs, mrows)
    dups = duplicate_rows(mrows)
    filled, spread = field_use([m["rel"] for m in mrows])

    fields = ["molecule_a", "molecule_b", *[f for f in mrows[0]["rel"].model_dump() if f not in
                                            ("molecule_a", "molecule_b")]] if mrows else []
    all_rows_cols = ["id", "paper_id", "section", "dup_group", "candidate_for_csv_rows", *fields]
    dup_cols = ["group", "paper_id", "source", "molecule_a", "molecule_b", "rows", "row_ids", "organisms",
                "differs_in", "differences"]
    assay_cols = ["paper_id", "tool", "measured", "experiment"]
    count_cols = ["paper_id"] + [f"{k}_{when}" for k, _ in COUNTS for when in ("previous", "now")]
    paper_cols = ["paper_id", "pmcid", "title", "xml_source", "sentences", "checked_rows", "status", "rows",
                  "assay_notes", "tool_calls", "model_calls", "input_tokens", "cached_tokens",
                  "cache_write_tokens", "output_tokens", "reasoning_tokens", "rate_limit_retries", "waited_s",
                  "cost_usd", "errors", "ai_summary"]
    comp_cols = list(comp[0]) if comp else []
    field_use_cols = ["field", "counted", "rows", "of", "value"]

    # 1. read_me
    _sheet(wb, "read_me", ["part", "text"], judging.read_me_rows(), {"part": 26, "text": 118}, first=True)

    # 2. summary (this replaces the old run tab; the provenance it held is the block at the bottom)
    facts = summary_facts(papers, runs, elapsed_s)
    _sheet(wb, "summary", ["what", "value"], judging.summary_rows(facts), {"what": 36, "value": 96})

    # 3. columns: every column of this workbook, once, in the order the pages use them
    seen, ordered = set(), []
    for cols in (judging.VIEW_COLUMNS, all_rows_cols, dup_cols, assay_cols, count_cols, paper_cols, comp_cols,
                 field_use_cols):
        for c in cols:
            if c not in seen:
                seen.add(c)
                ordered.append(c)
    counts_meaning = {f"{k}_{when}": f"{label}, {'in the run before this one' if when == 'previous' else 'in this run'}"
                      for k, label in COUNTS for when in ("previous", "now")}
    examples = judging.example_values(mrows, {"id": mrows[0]["id"] if mrows else "",
                                              "paper_id": papers[0]["paper_id"] if papers else "",
                                              "tier": view[0]["tier"] if view else ""})
    count_rows = count_table(papers, runs, previous)
    paper_rows = _paper_rows(papers, skipped, runs, paper_cols)
    for cols, rows_of_tab in ((judging.VIEW_COLUMNS, [[x[c] for c in judging.VIEW_COLUMNS] for x in view]),
                              (all_rows_cols, [[m["id"], m["paper_id"], m["section"], m["dup_group"],
                                                m["candidate_for_csv_rows"]] for m in mrows]),
                              (dup_cols, [[x[c] for c in dup_cols] for x in dups]),
                              (assay_cols, [[p["paper_id"], a.tool, a.measured, a.experiment]
                                            for p in papers for a in assay_notes(runs[p["paper_id"]])]),
                              (count_cols, count_rows),
                              (paper_cols, paper_rows),
                              (comp_cols, [[x[c] for c in comp_cols] for x in comp]),
                              (field_use_cols, [list(x) for x in filled]),
                              (["field", "value", "rows"], [list(x) for x in spread])):
        judging.examples_from(cols, rows_of_tab, examples)
    _sheet(wb, "columns", ["name", "what_it_means", "values", "written_by", "example"],
           judging.column_rows(ordered, examples, counts_meaning),
           {"name": 24, "what_it_means": 86, "values": 40, "written_by": 13, "example": 44})

    # 4 and 5. the working pages
    _view_sheet(wb, "relationships", view)
    _view_sheet(wb, "parasite_host", [x for x in view if x["tier"] == "parasite_host"])

    # the data pages, unchanged
    _sheet(wb, "all_model_rows", all_rows_cols,
           [[m["id"], m["paper_id"], m["section"], m["dup_group"], m["candidate_for_csv_rows"],
             *[_value(getattr(m["rel"], f)) for f in fields]] for m in mrows],
           {"quote": 80, "readout": 30, "authors_conclusion": 30, "experiment": 30, "note": 40,
            "evidence_type": 30, "complex_members": 24,
            "molecule_a": 18, "molecule_b": 18, "context": 24, "citation_note": 24, "section": 14}, wrap=False)

    _sheet(wb, "duplicates", dup_cols, [[x[c] for c in dup_cols] for x in dups],
           {"molecule_a": 20, "molecule_b": 20, "row_ids": 24, "organisms": 30, "differs_in": 40,
            "differences": 100, "source": 12})

    _sheet(wb, "assay_notes", assay_cols,
           [[p["paper_id"], a.tool, a.measured, a.experiment]
            for p in papers for a in assay_notes(runs[p["paper_id"]])],
           {"paper_id": 12, "tool": 30, "measured": 34, "experiment": 34})

    _sheet(wb, "counts", count_cols, count_rows, {"paper_id": 16})

    _sheet(wb, "papers", paper_cols, paper_rows, {"title": 40, "errors": 40, "ai_summary": 60, "status": 18})

    ws = _sheet(wb, "checked_vs_model", comp_cols, [[x[c] for c in comp_cols] for x in comp],
                {"checked_a": 16, "checked_b": 16, "checked_effect": 12, "checked_what_changed": 14,
                 "checked_sentence": 60, "status": 16, "n_candidates": 8, "candidates": 70, "candidate_quotes": 70,
                 "found": 10, "effect_matches": 10, "your_note": 30, "csv_row": 7, "paper_id": 10})
    for col in ("found", "effect_matches"):
        _dropdown(ws, comp_cols, col, "yes,no,unsure")

    fu = _sheet(wb, "field_use", ["field", "counted", "rows", "of"], [list(x) for x in filled],
                {"field": 24, "counted": 26})
    fu.append([])
    fu.append(["field", "value", "rows"])
    for c in fu[fu.max_row]:
        c.font = Font(bold=True)
    for x in spread:
        fu.append(list(x))
    fu.auto_filter.ref = None
    wb.save(sheet_path())


# --- printed report (counts only, no paper text) ----------------------------------------------------------------

def print_counts(papers: list[dict], runs: dict[str, ExtractionRun], previous: dict[str, ExtractionRun] | None,
                 title: str) -> None:
    """The counts per paper and in total: "previous -> this run" when a previous run is given and fully cached, else
    just the counts of `runs`."""
    table = count_table(papers, runs, previous)
    print(f"\n{title}")
    for i, (_, label) in enumerate(COUNTS):
        print(f"   ({chr(97 + i)}) {label}")
    print("   " + "paper".ljust(17) + "".join(f"({chr(97 + i)})".rjust(11) for i in range(len(COUNTS))))
    for row in table:
        pairs = zip(row[1::2], row[2::2])
        print("   " + str(row[0]).ljust(17) + "".join((str(n) if b == "" else f"{b}->{n}").rjust(11) for b, n in pairs))
    print("   (a run that failed or did not run shows that instead of counts; \"all\" sums only the papers that "
          "passed" + (" in both runs)" if previous is not None else ")"))


def print_record_reference() -> None:
    """The measured figures of the earlier runs on this model, from `RECORD`. None of them replays under the current
    format check, so these lines stand in for the comparison."""
    for label, commit, how, figures in RECORD:
        r = figures.get(config.MODEL)
        if r is None:
            continue
        print(f"\n{label.capitalize()}, from the record ({how}, at commit {commit}, {config.MODEL}): "
              f"{r['rows']} rows, {r['dup_groups']} duplicate groups, {r['earlier_work']} earlier-work rows, "
              f"{r['other']} \"other\" rows, ${r['cost_usd']:.3f}.")


def report(papers: list[dict], skipped: list[dict], runs: dict[str, ExtractionRun],
           previous: dict[str, ExtractionRun] | None, workers: int) -> None:
    rs = [runs[p["paper_id"]] for p in papers]
    rels = [r for x in rs for r in x.relationships]
    calls = [c for x in rs for c in x.calls]
    new = [c for c in calls if not c["cache_hit"]]
    both = compared_papers(papers, runs, previous)
    prev_rels = [r for p in papers for r in previous[p["paper_id"]].relationships
                 if _passed(previous.get(p["paper_id"]))] if previous else []
    over = "" if len(both) == len(papers) else f" (over the {len(both)} papers that passed in both runs)"

    def money(cs):
        v = [c["cost_usd"] for c in cs]
        return "unknown" if None in v else f"${sum(v):.3f}"

    print(f"\nModel {config.MODEL}, prompt {config.PROMPT_VERSION} (sha256 {prompt_sha256()[:8]}), effort "
          f"{config.REASONING_EFFORT}, {workers} worker(s)")
    print(f"Papers run: {len(papers)}; skipped: " + (", ".join(f"{s['paper_id']} ({s['reason']}, "
                                                                f"{len(s['checked'])} checked row(s))"
                                                                for s in skipped) or "none"))
    print(f"Format: {dict(collections.Counter(x.status for x in rs))}")
    for p, x in zip(papers, rs):
        for e in x.errors:
            lines = e.splitlines()
            fields = collections.Counter(re.sub(r"\.\d+\.", ".", ln[2:].split(":")[0]) for ln in lines[1:]
                                         if ln.startswith("- "))
            what = ", ".join(f"{f} x{n}" for f, n in fields.most_common()) or lines[0]
            print(f"Failure/retry {p['paper_id']} ({x.status}): {lines[0].rstrip(':')}: {what}")
    print(f"Rate-limit retries: {sum(c.get('rate_limit_retries', 0) for c in calls)} (waited "
          f"{sum(c.get('waited_s', 0) for c in calls):.0f} s); other retried errors: "
          f"{sum(c.get('other_retries', 0) for c in calls)}")
    print(f"Model rows: {len(rels)} (previous run: {len(prev_rels) if previous else '?'}); per paper: "
          + ", ".join(f"{p['paper_id']} {len(x.relationships)}" for p, x in zip(papers, rs)))
    print(f"Citation ok: {sum(r.citation == 'ok' for r in rels)} of {len(rels)}")
    print(f"Assay notes (lab tools, kept out of the rows): {sum(len(assay_notes(x)) for x in rs)}; per paper: "
          + ", ".join(f"{p['paper_id']} {len(assay_notes(x))}" for p, x in zip(papers, rs)))
    odd = sum(((bool(r.state_a) or bool(r.part_of_a)) and r.type_a != "protein state")
              or ((bool(r.state_b) or bool(r.part_of_b)) and r.type_b != "protein state")
              for r in rels)
    print(f'Rows with a state/part filled whose type is not "protein state": {odd}')
    flagged = sum(bool(getattr(r, "qa_flags", None)) for r in rels)
    print(f"Rows with cross-field QA flags: {flagged} of {len(rels)}")
    tier_counts = collections.Counter(getattr(r, "tier", "") or classify_tier(r) for r in rels)
    print("Evidence tiers: " + (", ".join(f"{k} {v}" for k, v in tier_counts.most_common()) or "none"))
    print_counts(papers, runs, previous,
                 f"Counts (tallies of what the model wrote), the previous run (prompt at {PREVIOUS_RUN}, from the "
                 f"cache) -> this run:" if previous
                 else "Counts (tallies of what the model wrote), this run (no previous run to compare with):")

    for label, rr in (("this run", runs), (f"the previous run ({PREVIOUS_RUN})", previous)):
        if rr is None:
            continue
        s = duplicate_summary(both, rr)
        print(f"\nDuplicate groups, {label}{over}: {s['groups']} groups holding {s['rows']} rows, "
              f"largest {s['largest']}")
        print("   fields that differ inside groups (number of groups): "
              + ", ".join(f"{f} {n}" for f, n in s["fields"]))
        print(f"   of those groups: {s['identical']} differ in nothing at all; {s['write_up_only']} only in "
              f"{' or '.join(WRITE_UP)}; {s['write_up_and_wording']} only in those plus {', '.join(WORDING)}; "
              f"{s['claim_differs']} differ in a field that says what the row claims, for a person to decide")
    several = [(p["paper_id"], *x) for p in both for x in pairs_with_several_effects(runs[p["paper_id"]].relationships)]
    print(f"\nSame pair, more than one effect{over}: {len(several)} pair(s). ONE ROW PER RELATIONSHIP allows this "
          f"(two different claims about one pair are two rows), so these are not duplicates and no row is removed.")
    for pid, a_name, b_name, effects in several[:15]:
        print(f"   {pid}  {a_name} - {b_name}: " + ", ".join(effects))
    if len(several) > 15:
        print(f"   ... and {len(several) - 15} more (see all_model_rows in the sheet)")
    print_record_reference()

    ids = {p["paper_id"] for p in both}
    for label, rr in (("this run", runs), (f"the previous run ({PREVIOUS_RUN})", previous)):
        if rr is None:
            continue
        print(f'\nEffect "other", ten commonest effect_note values, {label}{over}:')
        for note, n in other_notes([r for pid in ids for r in rr[pid].relationships]):
            print(f"   {n:>3}  {note}")

    filled, spread = field_use(rels)
    print("\nField use (new fields):")
    for f, what, n, of in filled:
        print(f"   {f}: {n} of {of} {what}")
    for f in SPREAD_FIELDS:
        print(f"   {f}: " + ", ".join(f"{v} {n}" for g, v, n in spread if g == f))
    print(f"\nTool calls: {sum(len(x.tool_calls) for x in rs)}; per paper: {[len(x.tool_calls) for x in rs]}")
    print(f"Tokens: {sum(c['prompt_tokens'] for c in calls):,} in ({sum(c['cached_tokens'] for c in calls):,} cached, "
          f"{sum(c['cache_write_tokens'] for c in calls):,} cache writes), "
          f"{sum(c['completion_tokens'] for c in calls):,} out ({sum(c['reasoning_tokens'] for c in calls):,} "
          f"reasoning); {len(calls)} model calls")
    print(f"Cost: {money(calls)}; spent in this run: {money(new)} ({len(new)} new calls)")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--workers", type=int, default=WORKERS, help="papers run at the same time (1: one after another)")
    ap.add_argument("--export-kb", type=Path, default=None,
                    help="optional: export edges.tsv and complex_nodes.tsv for Bayesian inference to this directory")
    ap.add_argument("--budget", type=float, default=None,
                    help="optional: start no paper whose high estimate could take new spending past this (USD)")
    args = ap.parse_args(argv)
    use_settings()
    papers, skipped = prepare()
    for p in papers:
        full: Paper = p["full"]
        secs = collections.Counter(full.section_of.values())
        print(f"{p['paper_id']}\t{p['pmcid']} ({p['xml_source']})\t{len(full.section_of)} sentences, "
              f"~{len(full.text) // 4:,} tokens\t{dict(secs)}\tchecked rows {len(p['checked'])}")
    for s in skipped:
        print(f"{s['paper_id']}\tskipped: {s['reason']}\tchecked rows {len(s['checked'])}")
    previous = replay_previous(papers)
    if not args.run:
        estimate(papers, previous)
        if _all_replayed(papers, previous):
            print_counts(papers, previous, None,
                         f"Counts, the previous run (prompt at {PREVIOUS_RUN}, from the cache):")
        print_record_reference()
        print(f"Sheet for a run: {sheet_path().relative_to(config.ROOT)}"
              + (" (EXISTS: --run will refuse to overwrite it)" if sheet_path().exists() else ""))
        return
    if sheet_path().exists():
        sys.exit(f"{sheet_path().relative_to(config.ROOT)} exists; move or rename it first (it may hold your "
                 f"judgements). Nothing was run.")
    started = time.monotonic()
    runs = run_papers(papers, args.workers, args.budget)
    elapsed_s = time.monotonic() - started
    write_sheet(papers, skipped, runs, previous, elapsed_s)
    report(papers, skipped, runs, previous, args.workers)
    print(f"\nWrote {sheet_path().relative_to(config.ROOT)} (git-ignored; holds paper text)")
    if args.export_kb is not None:
        edges_p, comp_p = export_bayesian_kb({p["paper_id"]: runs[p["paper_id"]].relationships for p in papers},
                                             args.export_kb)
        print(f"Exported Bayesian KB TSVs: {edges_p}, {comp_p}")


if __name__ == "__main__":
    main()
