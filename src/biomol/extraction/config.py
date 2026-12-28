"""The one place the extraction model is set. Change `MODEL` (or set LLM_EXTRACT_MODEL in .env) to swap it.

By default, calls use OpenAI's Responses API (`extract.openai_complete`), with nothing stored at OpenAI and the
encrypted reasoning sent back each turn. Set `LLM_API_MODE=chat` to use the Chat Completions API instead
(`extract.chat_completions_complete`), which works with local OpenAI-compatible servers (vLLM, SGLang, Ollama) via
`LLM_BASE_URL`. Set `LLM_EXTRACT_REASONING_EFFORT` to empty for a model that takes no reasoning effort.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")

MODEL = os.environ.get("LLM_EXTRACT_MODEL") or "gpt-6.1-terra"
REASONING_EFFORT = os.environ.get("LLM_EXTRACT_REASONING_EFFORT", "low") or None
BASE_URL = os.environ.get("LLM_BASE_URL") or None
API_MODE = (os.environ.get("LLM_API_MODE") or "responses").strip().lower()   # "responses" | "chat"
STRUCTURED_OUTPUTS = os.environ.get("LLM_STRUCTURED_OUTPUTS", "0").strip().lower() not in ("0", "false", "no")
# Off by default: a schema in the payload is part of the cache key, so turning it on puts every answer
# cached before it out of reach. Set LLM_STRUCTURED_OUTPUTS=1 to send one.
USE_FIND_SENTENCE_TOOL = os.environ.get("LLM_USE_FIND_SENTENCE_TOOL", "1").strip().lower() not in ("0", "false", "no")

PROMPT_VERSION = os.environ.get("LLM_EXTRACT_PROMPT_VERSION") or "v2"
# v3 (prompts/extract_v3.txt) is kept as an archive: it was measured on 2026-12-26 and is not what runs.
PROMPT_PATH = Path(__file__).with_name("prompts") / f"extract_{PROMPT_VERSION}.txt"
MAX_TOOL_CALLS = 20          # per test; going past it is recorded as a failure

# Raw model answers, tool-call log and fetched paper text. Git-ignored: it holds paper text.
CACHE = ROOT / ".cache" / "extraction"

# USD per 1M tokens, standard tier, short context.
# A model not listed here (a local one) is reported with cost "unknown".
PRICES = {
    "gpt-6.1-terra": {"input": 1.00, "cached_input": 0.05, "output": 5.00},
    "gpt-6.2-sol": {"input": 2.00, "cached_input": 0.10, "output": 10.00, "cache_write_30m": 2.50,
                    "cache_write_12h": 5.00},
    "gpt-5.4": {"input": 2.50, "cached_input": 0.25, "output": 15.00},
    "gpt-5.4-mini": {"input": 0.75, "cached_input": 0.075, "output": 4.50},
}


def cost_usd(model: str, prompt_tokens: int, cached_tokens: int, completion_tokens: int,
             write_30m_tokens: int = 0, write_12h_tokens: int = 0) -> float | None:
    p = PRICES.get(model)
    if p is None:
        return None
    w30 = write_30m_tokens if "cache_write_30m" in p else 0
    w12 = write_12h_tokens if "cache_write_12h" in p else 0
    return ((prompt_tokens - cached_tokens - w30 - w12) * p["input"] + cached_tokens * p["cached_input"]
            + w30 * p.get("cache_write_30m", 0) + w12 * p.get("cache_write_12h", 0)
            + completion_tokens * p["output"]) / 1e6
