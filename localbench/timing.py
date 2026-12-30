"""One timed question. The times are taken here, the same way for every candidate adapter."""
from __future__ import annotations

import time

from .ports import Candidate, Request

MIN_TOKENS_FOR_SPEED = 20


def ask(candidate: Candidate, request: Request) -> dict:
    """Sends the request and measures: the wait before the first piece of answer (reflection counts as a
    piece), the total time, the writing speed after the first piece, and the reading speed: the tokens of the
    request over the wait. The wait holds the making of the first piece too, so it is a little under the real one."""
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
    prompt = usage.get("prompt_tokens")
    # Taken here, before the wait is rounded: on a fast card, a tenth of a second is a large part of it.
    reading = round(prompt / first) if prompt and first else None
    return {"prompt_tokens": prompt, "completion_tokens": written,
            "first_word_s": None if first is None else round(first, 1), "total_s": round(total, 1),
            "read_tokens_per_s": reading, "tokens_per_s": speed, "answer": "".join(pieces)}
