# biomol-interactions

Extracting experimentally supported biomolecular interactions from the
scientific literature, with the evidence attached.

Papers report that one molecule acts on another: a kinase phosphorylates a
substrate, a methyltransferase deposits a histone mark, a knockout changes a
transcript. This project reads the paper and records that relationship
together with what was measured, the experiment behind it, and the sentences
it came from.

Current organism is *Plasmodium falciparum*. The approach is meant to carry
over to *Toxoplasma gondii*.

## How a run works

1. The paper is read from a cached PubMed Central XML. A run fetches nothing;
   papers are downloaded once, ahead of time.
2. Title, abstract, body and figure legends are split into sentences, and
   every sentence is numbered. Those numbers are the only link back to the
   paper.
3. The whole numbered paper goes to the model in one call, never split. The
   model may call `find_sentence` to get a sentence back, up to 150 times per
   paper. It answers with rows.
4. The answer is checked against a strict schema. A malformed answer costs one
   retry with the errors attached; a second failure marks that paper failed and
   the other papers carry on.
5. Code then copies the quote from the sentences each row cites and checks that
   both molecule names appear in it. A bad citation marks the row. Code never
   removes or alters a row, and never decides one is wrong.
6. The result is a spreadsheet a person reads. Whether a row is right is
   decided by reading the paper.

Four papers run at once, and every model answer is cached on disk, so replaying
a run costs nothing.

## What a row records

The molecules on each side with their type, organism, state and site; the
effect and its direction; what was measured and what it came to; what the
authors concluded, kept separate from the measurement; the experiment and
evidence type; whether the finding is from this paper or cited from earlier
work; and the sentence numbers it rests on.

Keeping the observation apart from the authors' reading of it is deliberate.
The two can differ, and both matter.

## Where it stands

Two models are compared on the same prompt: `gpt-6.2-sol` and `gpt-6.1-terra`,
the second about a quarter of the cost. On the 13-paper batch, the most recent
run produced 640 rows for $4.61 and 409 rows for $1.20 respectively.

51 papers have been used so far, 37 in development and 14 in testing, with no
overlap. The hand-curated reference rows live in `review/`. Fresh papers are
still needed for a held-out evaluation, since every paper used so far has
informed the prompt.

## Running it

```
uv sync
cp .env.example .env            # add your OpenAI API key
LLM_EXTRACT_MODEL=gpt-6.2-sol uv run python -m biomol.extraction.stage3
```

That prints the inputs, a cost estimate and the cached baseline without
spending anything. Add `--run` to make the model calls.

```
uv run pytest
```

## What is deliberately not here

Paper full text, downloaded caches, PDFs and the judging workbooks are never
committed; they hold publisher content. API keys are never committed. See
`.gitignore`. The reference tables in `review/` carry short quoted sentences as
evidence, which is standard for an interaction table.

## Layout

```
src/biomol/extraction/      the pipeline: prompt, schema, model call, checks
src/biomol/gene_recognition/ gene and alias matching
src/biomol/extraction/prompts/extract_v2.txt
                            the prompt, with a curation note after the ---
                            marker recording every version and why
review/                     hand-curated reference rows
genes/                      gene dictionaries for Plasmodium and Toxoplasma
Benchmark/                  held-out and practice sets
tests/                      118 tests
```
