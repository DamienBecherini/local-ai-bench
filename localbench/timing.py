"""One timed question. The times are taken here, the same way for every candidate adapter."""
from __future__ import annotations

import time

from .ports import Candidate, Request

MIN_TOKENS_FOR_SPEED = 20


def ask(candidate: Candidate, request: Request) -> dict:
    """Sends the request and measures: the wait before the first piece of answer (reflection counts as a
    piece), the total time, and the writing speed after the first piece."""
    started = time.perf_counter()
    first, pieces, chunks, usage = None, [], 0, {}
    for chunk in candidate.stream(request):
        usage = chunk.usage or usage
        if chunk.text or chunk.thinking:
            chunks += 1
            first = first if first is not None else time.perf_counter() - started
        pieces.append(chunk.text)
    total = time.perf_counter() - started
    written = usage.get("completion_tokens") or chunks
    speed = None
    if first is not None and written >= MIN_TOKENS_FOR_SPEED and total > first:
        speed = round((written - 1) / (total - first), 1)
    return {"prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": written,
            "first_word_s": None if first is None else round(first, 1), "total_s": round(total, 1),
            "tokens_per_s": speed, "answer": "".join(pieces)}
