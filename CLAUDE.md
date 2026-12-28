# CLAUDE.md — Biomolecular Interaction Knowledge Base (Plasmodium main, Toxoplasma dev set)

**The project is being rebuilt one component at a time, and the prose documents are not back yet.**
This file, the root `README.md` and the per-component READMEs are the whole map:
- `README.md` — what the project does, how a run works, and how to run it
- `genes/README.md` — the gene dictionary of each organism, where its names come from, how to rebuild it
- `Benchmark/pf_generif/README.md` — the gene-recognition test, its pass bar, and the scores
- `Benchmark/pf_checked/README.md` — the same recogniser on the hand-checked rows in `review/`

Everything else written before 2026-11-13 (`README.md`, `STATUS.md`, `docs/CURATION_GUIDE.md`,
`docs/WHAT_WE_LEARNED.md`, `docs/LABELING_GUIDELINES.md`, `docs/OUTPUT_FORMAT.md`,
`docs/literature/`, `docs/AGENTIC_DESIGN.md`, `docs/HANDOFF.md`, `docs/PROJECT_CONTEXT.md`,
`docs/EVIDENCE_SCHEMA.md`, `docs/FINDINGS.md`, `docs/RELIABILITY.md`, `docs/WHAT_TO_SEND_US.md`) is
**gone from the working tree**. They live in the git history of the original working repository at
tag `workflow-v2.2`, which this shared repository does not carry: its history starts at the first
commit here. Do not send a session to read them; in the original repository, recover one with
`git show workflow-v2.2:<path>` if it is actually needed.

## What this project is

A research project to recover **low-throughput, experimentally validated "gold standard"
interactions** from the literature, cheaply and reliably, and turn them into an evidence-backed
knowledge base. The PI's own examples: kinase A phosphorylates protein B; protein A interacts with
protein B, for example by X-ray crystallography; increasing a TF suppresses a gene, validated by
RT-qPCR.

**The PI's four questions:** (1) can we identify relevant papers; (2) can we automatically extract
such **causal** relationships; (3) how much programmatically vs agentic AI, or a combination;
(4) can we keep the cost low, with open-source models and paid models to validate a subset.

**Scope: *Toxoplasma gondii* and *Plasmodium* only.** The main deliverable is a ***Plasmodium*
knowledge base** of typed biomolecules and evidence-backed relationships, including **signed causal
relationships** (+ activation, − repression) suitable for Bayesian inference. ***Toxoplasma* is the
development set.** Keep organism-specific things (vocabulary, PubMed organism term, taxon IDs) in
config, not in logic.

**Interaction families, all five in scope:** protein–protein binding and complexes;
post-translational modifications; transcriptional regulation, TF to gene; histone modifications
(readers, writers, erasers); interactions between **any** biomolecules, including RNA.

**Our decisions, not the PI's:** named natural small molecules count as partners, synthetic
compounds do not; and the histone-source rule with its variant exception. Both were written up in
`docs/CURATION_GUIDE.md` §7, now only at tag `workflow-v2.2` in the original repository.

The goal is **not** "two gene names in one sentence". It is: what relationship do the
*experiments* support, how strongly, and with what sign.

## Evidence tiers (PI) — keep them apart

| tier | what goes in it |
|---|---|
| **targeted gold standard** | targeted, species-resolved, experimentally supported findings |
| **high-throughput-reported / inhibitor-or-genetic-only** | an interaction reported in the main text of a BioID, IP-MS, mass-spec, inhibitor-only or genetic paper. Kept, its own tier. A targeted confirmation in the same paper promotes it to targeted |
| **data-driven dataset registry** | the full high-throughput datasets, registered for separate reprocessing |
| **parasite–host table** | parasite to host pairs. Separate, never discarded |

**ChIP** is a separate data-curation and reprocessing project. A relationship an author only
asserts goes to the author claims table.

## Where the project is

**Rebuilt one component at a time, benchmark first.** The pipeline and its CLI were removed; what
exists now is:
1. one gene dictionary per organism, one row per name (`genes/<organism>/gene_dictionary.tsv`);
2. gene name recognition, code only, no AI (`src/biomol/gene_recognition/`), scored on NCBI
   GeneRIFs. It **fails** its pass bar: 80.1% found / 68.8% correct on the held-out rows against a
   bar of 85% / 75%, which was set before the first run. Later changes (description subphrases, the
   merged dictionary) are scored on the practice rows only: 77.0% found / 64.8% correct;
3. the hand-checked answer key, growing in `review/` one batch at a time;
4. relationship extraction (`src/biomol/extraction/`): the prompt (word for word, not to be edited; a
   change is a new version), the strict answer check, the find_sentence tool, the disk cache, and
   `stage3.py`, which runs the batch-3 papers and lists candidates for each hand-checked row. It
   answers two questions: does the model reply in our format, and what did it write? Whether a row is
   right is decided by reading the paper. After the model answers, code adds only what it can check:
   `tier.py` sorts each row into an evidence tier, `link.py` looks names up in the gene dictionary,
   `schema.qa_flags` flags fields that contradict each other, and `export_kb.py` writes the signed
   edges. None of them drops or alters a row. `judging.py` builds the reader's pages of the judging
   workbook (read_me, summary, columns, relationships, parasite_host); they are views and compute
   nothing. `extract_v3.txt` is an archive of a prompt measured on 2026-12-26, not what runs. The
   earlier trial and stage-2 runs (prompts v1 and v1b) are in the original repository's git history,
   at commits 8dd5a28 and earlier.

The answer key is the goal: about 60 human-checked papers across all five families. There is no
accuracy figure for the whole pipeline, because there is no pipeline right now.

## Working rules for Claude Code
- **This is a research codebase.** Prefer small, testable experiments over a big system. Build the
  simplest baseline first, then compare smarter approaches against it.
- **Agents judge, code checks facts.** Use code for downloading, ID mapping, deduplication,
  caching, schema validation, exact-quote checking and sign arithmetic. Do not add another
  hand-written list or regex to make a judgement a reader should make.
- **Track cost.** Log tokens, model and time for every LLM call. Cache every API and LLM response
  on disk so nothing is paid for twice.
- **Never invent** papers, PMIDs, DOIs, gene IDs or results. If something can't be verified, mark
  it unverified.
- **Never assume species.** A molecule is species-resolved only if the paper pins it down.
- **Every extracted relationship must point to its evidence:** PMID, the quoted sentence, and the
  experiment. No quote → not accepted. Quotes are checked by code against the source text.
- **Separate what the authors claim from what the experiment shows**, and record `sign` strictly
  (`+`, `−`, `unknown`; binding alone is `unknown`).
- **The AI never writes the answer key.** It may propose rows; a person decides every one.
- **Respect APIs:** NCBI E-utilities max 3 req/s (10 with an API key, read from env
  `NCBI_API_KEY`); set `tool` and `email` params. Only download full text from the PMC open-access
  subset / Europe PMC OA. No scraping paywalled publishers. VEuPathDB needs an API key sent as a
  Bearer token. The shared rate-limited client (`biomol.data.http`) went with the pipeline: code
  that fetches now has to carry its own delay and its own on-disk cache under `.cache/`.
- **Ask before** large downloads (>1 GB), long-running jobs, or anything that spends paid API money
  beyond a small test (over $1).
- Keep secrets in `.env` (never commit it). `.cache/`, `papers/*/*/`, `Context/`, the judging
  workbooks in `review/` and PDFs are git-ignored, so **deleting them cannot be undone**. Never
  commit full text.
- Make the model state its uncertainty explicitly ("needs review" + reason) rather than silently
  picking an answer.
- **No number in any document that is not backed by a named commit** whose data and code reproduce
  it (the evaluators print their scores), **or by a committed data file.**
- **Do not create extra files unless the user asks.** Results, comparisons, audits, before/after
  tables and per-row listings go in the reply, not in new files. A benchmark folder holds its data
  and one short results summary (its `README.md`), nothing else. Do not make files for the user to
  check gene IDs, and do not ask the user to pick genes by hand: a name found in the gene dictionary
  is accepted; when several genes share it, the gene whose ID the paper prints is used, and
  otherwise it stays marked ambiguous.
- **Two identical LLM runs differ**: about 11% of screening labels and 31% of extracted
  relationships. Do not credit a change with a difference smaller than that from single runs.
- **A test split is read once.** Tuning is done on the practice rows only; a held-out file is the
  final test, and after it is read nothing may be changed and re-scored on it.
- **Hard cases are a separate check.** The two text–data-conflict pairs
  (`40558503 PfGCN5 → AP2-P`, `32094587 MORC → HDAC3`) test whether the conflict is flagged; they
  never enter the main scores. The fixture went with the pipeline (tag `workflow-v2.2`, original repository only).
- **One-off data-making code lives in `tmp/`**, which is git-ignored and never committed. What gets
  committed is the data it produced and the notes saying how.

## Conventions
- Outputs as TSV/CSV/JSONL, never a spreadsheet binary.
- Gene IDs: ToxoDB ME49 IDs (`TGME49_xxxxxx`) are the canonical key for *Toxoplasma*; GT1
  (`TGGT1_`) and previous IDs are aliases. PlasmoDB `PF3D7_xxxxxxx` is the key for *P. falciparum*;
  old `PFxxxxxx` / `MAL…` IDs are aliases.
- Nothing human goes into a commit. The human work was deleted on 2026-11-23; only Kourosh's three
  original BEL files (`BEL_LargeCorpus.rels`, `BEL_LargeCorpus.ents`, `MeSH.txt`) are kept, untouched,
  in `Benchmark/bel_original/`, which is git-ignored, and no code reads them.
