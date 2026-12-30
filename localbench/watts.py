"""The power limit of an NVIDIA card while it works: the same card goes at two speeds in two laptops, or once its
owner has limited it.

It is read during the trial, not before. A laptop shares its power between the processor and the card: at rest,
mine announces 60 W, and works at 50. Only what is read while the card is busy counts. Nothing is written when
that never happens (a model on another computer or on the processor) or when the driver does not tell.
"""
from __future__ import annotations

import contextlib
import re
import statistics
import threading
from typing import Iterator

from .machine import run

EVERY_SECONDS = 5  # one call of nvidia-smi: a few hundredths of a second of processor
BUSY = 50  # percent of use from which the card is said to work
FIELDS = "enforced.power.limit,power.max_limit,utilization.gpu"


def parse(output: str) -> list[tuple[float | None, ...]]:
    """One entry per card: limit in force and highest limit in watts, use in percent; None for "[N/A]"."""
    rows = [[field.strip() for field in line.split(",")] for line in output.splitlines()]
    return [tuple(float(field) if re.fullmatch(r"\d+(\.\d+)?", field) else None for field in row) for row in rows if len(row) == 3]


def summary(readings: list[list[tuple[float | None, ...]]]) -> list[dict]:
    """For each card, the median limit of the moments it was working, and the highest one it accepts."""
    cards = []
    for moments in zip(*readings):  # the readings of one card
        limits = [limit for limit, _, use in moments if limit and use is not None and use >= BUSY]
        most = moments[-1][1]
        cards.append({**({"power_limit_w": round(statistics.median(limits))} if limits else {}),
                      **({"power_max_w": round(most)} if limits and most else {})})
    return cards


@contextlib.contextmanager
def watched(cards: list[dict]) -> Iterator[None]:
    """Around a trial: adds to each card of the result what was read while it worked."""
    ours = [card for card in cards if card.get("source") == "nvidia-smi"]
    over, readings = threading.Event(), []

    def watch() -> None:
        while not over.wait(1 if not readings else EVERY_SECONDS):
            found = parse(run("nvidia-smi", f"--query-gpu={FIELDS}", "--format=csv,noheader,nounits"))
            if len(found) != len(ours):  # an old driver that does not know these fields: not worth asking again
                return
            readings.append(found)

    watcher = threading.Thread(target=watch, daemon=True)
    if ours:
        watcher.start()
    try:
        yield
    finally:
        over.set()
        if ours:
            watcher.join(5)
            for card, found in zip(ours, summary(list(readings))):
                card.update(found)
