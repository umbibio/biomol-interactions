"""One extraction: paper id + numbered text in, checked relationships out. Standalone, so it can become a graph
node later.

    run = extract("38969256", numbered_text)
    run.status          # "passed first time" | "passed after retry" | "failed"
    run.relationships   # CheckedRelationship rows: the model's fields + quote + citation

How it works:
1. The instructions are the prompt file `config.PROMPT_PATH`, word for word; the user message is the numbered
   text. The model may call find_sentence as often as it likes, up to `MAX_TOOL_CALLS`; every call is logged.
2. Its final answer is checked against `schema.Extraction`. If the check fails, the errors are sent back once and
   the model is asked to fix them. If the second answer fails too, the run is recorded as failed. Nothing is
   repaired in code.
3. Code then copies the cited sentences into `quote` and checks that both molecule names appear in them (loose:
   case, spacing, hyphens and Greek letters ignored). If not, the row is marked "citation unclear" and kept.

Every raw model answer is cached under `.cache/extraction/` (git-ignored), keyed by the whole request, so a rerun
costs nothing. Several workers (threads or processes) may share the cache: a cache file is written whole or not at
all (temporary file, then rename), and a lock file per request lets only one worker call the API for it; any other
worker asking for the same request waits, then reads the cached answer. `cached_complete` reads the cache only and
never calls the API, for replaying an earlier run at no cost.

Rate limits: a 429 answer is waited out and retried (the wait the server asks for, else a growing wait), up to
`RATE_LIMIT_MAX_WAIT_S` in total per call; it is counted, not treated as a failure. An exhausted quota
("insufficient_quota") is not retried. Connection errors, timeouts and server errors get `TRANSIENT_TRIES` tries.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import random
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from biomol.gene_recognition.text import normalize_cased

from . import config
from .schema import CheckedRelationship, Extraction
from .sentences import find_sentence, parse_numbered

log = logging.getLogger(__name__)

FIND_SENTENCE_TOOL = {
    "type": "function",
    "name": "find_sentence",
    "description": "Give a few words from the sentence you want to cite. Returns the 3 closest matching sentences "
                   "with their numbers.",
    "parameters": {
        "type": "object",
        "properties": {"words": {"type": "string", "description": "a few words from the sentence"}},
        "required": ["words"],
        "additionalProperties": False,
    },
}
RETRY_MESSAGE = ("Your answer failed the format check:\n{errors}\n"
                 "Fix these problems and return only the corrected JSON.")
RATE_LIMIT_MAX_WAIT_S = 900.0   # per model call: total time spent waiting out 429s before giving up
TRANSIENT_TRIES = 3             # per model call: tries on connection errors, timeouts and 5xx (as the SDK's default)

# The model call: (instructions, input items so far, tools) -> {"text", "tool_calls": [{"call_id", "name",
# "arguments"}], "output": [items to append to the input], "usage": {...}, "_cache_hit", "_elapsed_s"}.
Complete = Callable[[str, list[dict], list[dict]], dict]


CURATION_MARKER = "---"       # a line of exactly this ends the prompt; what follows is the curation note


def sent_part(text: str) -> str:
    """The part of a prompt file that is sent to the model: everything before the first line that is exactly
    `CURATION_MARKER`. After it comes the curation note, which records how that version was made."""
    out = []
    for line in text.splitlines(keepends=True):
        if line.rstrip("\r\n") == CURATION_MARKER:
            break
        out.append(line)
    return "".join(out)


def prompt() -> str:
    return sent_part(config.PROMPT_PATH.read_text())


def prompt_sha256() -> str:
    """The sha256 of the text actually sent, so the hash in a sheet name identifies what produced the answers."""
    return hashlib.sha256(prompt().encode()).hexdigest()


@dataclass
class ExtractionRun:
    paper_id: str
    status: str = "failed"                   # "passed first time" | "passed after retry" | "failed"
    result: Extraction | None = None
    relationships: list[CheckedRelationship] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)     # format errors and other failures, in order
    tool_calls: list[dict] = field(default_factory=list)  # {"words", "returned": [numbers]}
    calls: list[dict] = field(default_factory=list)       # one per model call: tokens, cost, cached or not


# --- the model call ---------------------------------------------------------------------------------------------

def _summarise(response: dict) -> dict:
    """The parts of a Responses API answer the loop needs."""
    output = response.get("output") or []
    text = "".join(c.get("text", "") for item in output if item.get("type") == "message"
                   for c in item.get("content") or [] if c.get("type") == "output_text")
    calls = [{"call_id": i["call_id"], "name": i["name"], "arguments": i["arguments"]}
             for i in output if i.get("type") == "function_call"]
    return {"text": text or None, "tool_calls": calls, "output": output, "usage": response.get("usage") or {},
            "model": response.get("model")}


def _payload(instructions: str, items: list[dict], tools: list[dict]) -> dict:
    payload = {"model": config.MODEL, "instructions": instructions, "input": items, "tools": tools,
               "store": False, "include": ["reasoning.encrypted_content"]}
    if config.REASONING_EFFORT:
        payload["reasoning"] = {"effort": config.REASONING_EFFORT}
    return payload


def _cache_path(payload: dict) -> tuple[str, Path]:
    key = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return key, config.CACHE / "responses" / key[:2] / f"{key}.json"


def _read_cached(path: Path) -> dict | None:
    """A cached answer, or None. Files are only ever renamed into place whole, so a file that exists is complete."""
    if not path.exists():
        return None
    return {**_summarise(json.loads(path.read_text())["response"]), "_cache_hit": True, "_elapsed_s": 0.0}


def _write_whole(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


@contextmanager
def _request_lock(path: Path) -> Iterator[None]:
    """One worker per request, across threads and processes (flock on a lock file beside the cache file)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


_client_lock = threading.Lock()
_client_obj = None


def _client():
    """One OpenAI client shared by all workers. The SDK's own retries are off: `_create` does them, so they can be
    counted."""
    global _client_obj
    with _client_lock:
        if _client_obj is None:
            from openai import OpenAI
            _client_obj = OpenAI(max_retries=0, **({"base_url": config.BASE_URL} if config.BASE_URL else {}))
        return _client_obj


def _retry_after(e: Exception) -> float | None:
    headers = getattr(getattr(e, "response", None), "headers", None) or {}
    for name, scale in (("retry-after-ms", 1000.0), ("retry-after", 1.0)):
        try:
            return float(headers.get(name)) / scale
        except (TypeError, ValueError):
            continue
    return None


def _create(payload: dict) -> tuple[dict, dict]:
    """The API call with retries: (response, {"rate_limit": n, "other": n, "waited_s": seconds})."""
    import openai

    retries = {"rate_limit": 0, "other": 0, "waited_s": 0.0}
    while True:
        try:
            response = _client().responses.create(**payload)
            return response.model_dump(mode="json", exclude_none=True), retries
        except openai.RateLimitError as e:
            if getattr(e, "code", None) == "insufficient_quota":
                raise
            delay = _retry_after(e) or min(60.0, 2.0 ** retries["rate_limit"]) * (0.5 + random.random())
            if retries["waited_s"] + delay > RATE_LIMIT_MAX_WAIT_S:
                raise
            retries["rate_limit"] += 1
            log.warning("rate limited; retry %d in %.0f s", retries["rate_limit"], delay)
        except (openai.APIConnectionError, openai.InternalServerError) as e:   # timeouts are connection errors
            if retries["other"] + 1 >= TRANSIENT_TRIES:
                raise
            retries["other"] += 1
            delay = min(30.0, 2.0 ** retries["other"]) * (0.5 + random.random())
            log.warning("%s; retry %d in %.0f s", type(e).__name__, retries["other"], delay)
        time.sleep(delay)
        retries["waited_s"] = round(retries["waited_s"] + delay, 1)


def openai_complete(instructions: str, items: list[dict], tools: list[dict]) -> dict:
    """One call to the OpenAI Responses API, cached on disk by the whole request. (gpt-6.1-terra takes function
    tools together with reasoning only on this API, not on chat completions.) Nothing is stored at OpenAI: the
    reasoning comes back encrypted and is sent back with the next call. No response format is forced: the model's
    own text is what the format check reads."""
    payload = _payload(instructions, items, tools)
    key, path = _cache_path(payload)
    cached = _read_cached(path)
    if cached is not None:
        return cached
    with _request_lock(path):
        cached = _read_cached(path)              # another worker may have fetched it while this one waited
        if cached is not None:
            return cached
        t0 = time.monotonic()
        response, retries = _create(payload)
        elapsed = round(time.monotonic() - t0, 2)
        _write_whole(path, json.dumps({"request_sha256": key,
                                       "prompt_sha256": hashlib.sha256(instructions.encode()).hexdigest(),
                                       "elapsed_s": elapsed, "retries": retries,
                                       "fetched_at": datetime.now(timezone.utc).isoformat(), "response": response},
                                      ensure_ascii=False))
    return {**_summarise(response), "_cache_hit": False, "_elapsed_s": elapsed, "_retries": retries}


class NotCached(Exception):
    """`cached_complete` found no cached answer for the request."""


def cached_complete(instructions: str, items: list[dict], tools: list[dict]) -> dict:
    """Like `openai_complete`, but from the cache only: a request that is not cached raises NotCached, so a replay
    of an earlier run can never spend money."""
    _, path = _cache_path(_payload(instructions, items, tools))
    cached = _read_cached(path)
    if cached is None:
        raise NotCached(path.name)
    return cached


def _usage(answer: dict) -> dict:
    u = answer.get("usage") or {}
    in_t, out_t = u.get("input_tokens", 0), u.get("output_tokens", 0)
    cached_t = (u.get("input_tokens_details") or {}).get("cached_tokens") or 0
    reasoning_t = (u.get("output_tokens_details") or {}).get("reasoning_tokens") or 0
    details = u.get("input_tokens_details") or {}
    writes = details.get("cache_write_tokens_details") or {}
    w30, w12 = writes.get("ttl_30m_tokens") or 0, writes.get("ttl_12h_tokens") or 0
    if not writes and details.get("cache_write_tokens"):      # no split given: the default 30-minute write
        w30 = details["cache_write_tokens"]
    retries = answer.get("_retries") or {}
    return {"model": answer.get("model") or config.MODEL, "prompt_tokens": in_t, "cached_tokens": cached_t,
            "cache_write_tokens": w30 + w12, "completion_tokens": out_t, "reasoning_tokens": reasoning_t,
            "cost_usd": config.cost_usd(config.MODEL, in_t, cached_t, out_t, w30, w12),
            "cache_hit": bool(answer.get("_cache_hit")), "elapsed_s": answer.get("_elapsed_s"),
            "rate_limit_retries": retries.get("rate_limit", 0), "other_retries": retries.get("other", 0),
            "waited_s": retries.get("waited_s", 0.0)}


# --- the checks after the model answers -------------------------------------------------------------------------

def name_in(name: str, text: str) -> bool:
    """Is `name` written in `text`? Loose: case, and up to 3 spaces or punctuation marks between its letters, are
    ignored ('PM X' is 'PMX', 'Ca2+-ATPase (PMCA)' is 'Ca2 ATPase PMCA'), Greek letters match their names, and it
    may not sit inside a longer word."""
    chars = [c for c in normalize_cased(name).casefold() if c.isalnum()]
    if not chars:
        return False
    body = r"[^a-z0-9]{0,3}".join(re.escape(c) for c in chars)
    return re.search(rf"(?<![a-z0-9]){body}(?![a-z0-9])", normalize_cased(text).casefold()) is not None


def add_checks(extraction: Extraction, sentences: dict[int, str]) -> list[CheckedRelationship]:
    """Copy the cited sentences into `quote` and check both molecules are named in them. A side counts as named
    when its molecule name or its state name is there: a mark row names the histone in molecule_b and the mark in
    state_b ("histone H3" + "H3K9ac"), and the sentence usually writes only the mark. Every row is kept."""
    out = []
    for r in extraction.relationships:
        missing_numbers = [n for n in r.sentence_numbers if n not in sentences]
        quote = " ".join(sentences[n] for n in r.sentence_numbers if n in sentences)
        missing_names = [f"{name} / {state}" if state else name
                         for name, state in ((r.molecule_a, r.state_a), (r.molecule_b, r.state_b))
                         if not (name_in(name, quote) or (state and name_in(state, quote)))]
        problems = ([f"sentence {n} is not in the text" for n in missing_numbers]
                    + [f"{x!r} is not in the cited sentences" for x in missing_names])
        out.append(CheckedRelationship(**r.model_dump(), quote=quote,
                                       citation="citation unclear" if problems else "ok",
                                       citation_note="; ".join(problems)))
    return out


# --- the extraction ---------------------------------------------------------------------------------------------

def _errors(e: ValidationError) -> str:
    lines = []
    for err in e.errors(include_url=False):
        where = ".".join(str(x) for x in err["loc"]) or "(whole answer)"
        got = json.dumps(err.get("input"), ensure_ascii=False)
        lines.append(f"- {where}: {err['msg']}" + (f" (got {got[:120]})" if err["type"] != "json_invalid" else ""))
    return "\n".join(lines)


_tool_log_lock = threading.Lock()


def _log_tool_call(path: Path | None, entry: dict) -> None:
    """Append one line to the shared tool-call log; one writer at a time (thread lock, and flock across processes)."""
    log.info("find_sentence %s", json.dumps(entry, ensure_ascii=False))
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"logged_at": datetime.now(timezone.utc).isoformat(), **entry}, ensure_ascii=False) + "\n"
        with _tool_log_lock, path.open("a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.write(line)


def extract(paper_id: str, numbered_text: str, complete: Complete | None = None,
            tool_log: Path | None = config.CACHE / "tool_calls.jsonl", instructions: str | None = None) -> ExtractionRun:
    """Run the prompt on one numbered text. `complete` is the model call (default: cached OpenAI); tests pass a fake
    one. `instructions` replaces the prompt file's text (to replay a run made with an earlier prompt). Never raises on
    a bad answer: the run comes back with status "failed" and the errors."""
    complete = complete or openai_complete
    sentences = parse_numbered(numbered_text)
    run = ExtractionRun(paper_id)
    instructions = prompt() if instructions is None else instructions
    items: list[dict] = [{"role": "user", "content": numbered_text}]
    attempt = 1
    while True:
        try:
            answer = complete(instructions, items, [FIND_SENTENCE_TOOL])
        except Exception as e:                      # an API error is a failed run, not a crash
            run.errors.append(f"model call failed: {type(e).__name__}: {e}")
            return run
        run.calls.append(_usage(answer))
        items.extend(answer["output"])
        if answer["tool_calls"]:
            for t in answer["tool_calls"]:
                if len(run.tool_calls) >= config.MAX_TOOL_CALLS:
                    run.errors.append(f"more than {config.MAX_TOOL_CALLS} tool calls")
                    return run
                try:
                    words = json.loads(t["arguments"])["words"]
                    found = find_sentence(str(words), sentences) if t["name"] == "find_sentence" else []
                    reply = "\n".join(f"[{n}] {s}" for n, s in found) or "no matching sentence"
                except (json.JSONDecodeError, KeyError, TypeError) as e:
                    words, found, reply = t["arguments"], [], f"bad tool arguments: {e}"
                entry = {"paper_id": paper_id, "words": words, "returned": [n for n, _ in found],
                         "replayed_from_cache": bool(answer.get("_cache_hit"))}
                run.tool_calls.append(entry)
                _log_tool_call(tool_log, entry)
                items.append({"type": "function_call_output", "call_id": t["call_id"], "output": reply})
            continue
        try:
            run.result = Extraction.model_validate_json(answer["text"] or "",
                                                        context={"n_sentences": len(sentences)})
        except ValidationError as e:
            run.errors.append(f"attempt {attempt}:\n{_errors(e)}")
            if attempt == 2:
                return run
            attempt = 2
            items.append({"role": "user", "content": RETRY_MESSAGE.format(errors=_errors(e))})
            continue
        run.status = "passed first time" if attempt == 1 else "passed after retry"
        run.relationships = add_checks(run.result, sentences)
        return run
