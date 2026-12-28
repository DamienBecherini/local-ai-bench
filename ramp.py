#!/usr/bin/env python3
"""context-ramp: how fast is a local LLM when the context grows?

One file, standard library only. It talks to a local server that speaks the OpenAI chat API
(streaming), sends the same invented text to everybody at growing sizes, and measures for each size:

- the wait before the first word (the time the model needs to read the context);
- the writing speed after that (tokens per second);
- whether the model found a fact hidden in the middle of the text.

    python ramp.py                                  # server on http://127.0.0.1:8080
    python ramp.py --url http://127.0.0.1:8083      # another port
    python ramp.py --steps 100000,200000            # long test: needs a large context window

The result is a few lines of text to share, and a JSON file next to them. Nothing is sent anywhere
except to the server given by --url. Documentation: README.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import locale
import math
import os
import platform
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

VERSION = "0.1.0"
DEFAULT_URL = "http://127.0.0.1:8080"
DEFAULT_STEPS = (2000, 8000, 30000, 60000)
ANSWER_TOKENS = 300
MIN_TOKENS_FOR_SPEED = 20
KEY_VARIABLE = "RAMP_API_KEY"

# What the person reads, per language. The text sent to the model stays in English for everybody,
# so that two results can be compared whatever the language of the person.
MESSAGES = {
    "en": {
        "server": "Server: {url}, model: {model}",
        "no_server": "No answer from {url}. Is the model started? ({error})",
        "no_model": "The server lists no model: give one with --model.",
        "calibrating": "Warm-up and calibration...",
        "running": "About {target} tokens: reading...",
        "too_big": "about {target} tokens: refused by the server, probably more than its context window. "
                   "Stopped here.",
        "failed": "about {target} tokens: error, stopped here ({error})",
        "header": "context-ramp {version}, {date}",
        "hardware": "GPU: {gpu} | RAM: {ram} | CPU: {cpu}",
        "model": "Model: {model}",
        "note": "Note: {note}",
        "line": "{tokens} tokens: first word after {wait}, then {speed}, hidden fact {fact}",
        "speed": "{value} tokens/s",
        "no_speed": "answer too short to measure the speed",
        "found": "found",
        "missed": "NOT found",
        "seconds": "{value} s",
        "minutes": "{minutes} min {seconds} s",
        "saved": "Saved: {path}",
        "share": "Lines to share:",
        "unknown": "unknown",
        "gb": "{value} GB",
        "decimal": ".",
    },
    "fr": {
        "server": "Serveur : {url}, modèle : {model}",
        "no_server": "Pas de réponse de {url}. Le modèle est-il démarré ? ({error})",
        "no_model": "Le serveur ne liste aucun modèle : donnez-en un avec --model.",
        "calibrating": "Mise en route et étalonnage...",
        "running": "Environ {target} jetons : lecture en cours...",
        "too_big": "environ {target} jetons : refusé par le serveur, sans doute plus que sa fenêtre de contexte. "
                   "Arrêt ici.",
        "failed": "environ {target} jetons : erreur, arrêt ici ({error})",
        "header": "context-ramp {version}, {date}",
        "hardware": "Carte : {gpu} | RAM : {ram} | Processeur : {cpu}",
        "model": "Modèle : {model}",
        "note": "Note : {note}",
        "line": "{tokens} jetons : premier mot après {wait}, puis {speed}, fait caché {fact}",
        "speed": "{value} jetons/s",
        "no_speed": "réponse trop courte pour mesurer la vitesse",
        "found": "trouvé",
        "missed": "NON trouvé",
        "seconds": "{value} s",
        "minutes": "{minutes} min {seconds} s",
        "saved": "Enregistré : {path}",
        "share": "Lignes à partager :",
        "unknown": "inconnu",
        "gb": "{value} Go",
        "decimal": ",",
    },
}

# ---------------------------------------------------------------------------------------------------
# The invented text. Same seed, same text for everybody: no library random generator, whose
# choices have changed between Python versions.

PEOPLE = ("Ada Moreau", "Tomas Lindqvist", "Priya Raman", "Jonas Weber", "Ines Carvalho", "Mateo Rossi",
          "Hana Kovac", "Olivier Brandt", "Sofia Nakamura", "Leo Fontaine", "Marta Sorensen", "Yusuf Demir")
TEAMS = ("logistics", "customer support", "finance", "the workshop", "purchasing", "the design office",
         "quality control", "the web team", "human resources", "the warehouse")
PROJECTS = ("Heron", "Quartz", "Saffron", "Tundra", "Lantern", "Marble", "Orchard", "Compass", "Juniper",
            "Harbour", "Meridian", "Thistle", "Cobalt", "Willow")
STATUSES = ("is two weeks late because a supplier changed a reference",
            "is on schedule and the first tests went well",
            "is blocked until the customer signs the amended quote",
            "moved faster than planned after the new tool arrived",
            "needs a second review, the measurements do not match the plan",
            "was paused while the team handled an urgent repair",
            "is nearly finished, only the documentation is missing",
            "has to be re-planned, two people are away next month")
ACTIONS = ("call the supplier again", "send the updated schedule", "check the invoices against the orders",
           "prepare the demonstration", "write the summary for the customer", "order the missing parts",
           "book the meeting room", "update the price list", "test the backup", "train the two newcomers")
PLACES = ("the Lyon office", "the Porto workshop", "the Ghent warehouse", "the Turin showroom",
          "the Leipzig office", "the Nantes depot")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")
CODE_WORDS = ("amber", "falcon", "granite", "meadow", "copper", "lagoon", "walnut", "ember", "harvest",
              "pebble", "ribbon", "summit")
FACT = "Reminder for everybody: the access code of the archive room at the Lisbon office is {code}."
QUESTION = ("Question 1: what is the access code of the archive room at the Lisbon office? "
            "Answer on the first line with the code only.\n"
            "Question 2: then summarise these notes in ten bullet points, one sentence each.")


def numbers(seed: int):
    """An endless, reproducible series of integers (a 64-bit linear congruential generator)."""
    state = seed
    while True:
        state = (state * 6364136223846793005 + 1442695040888963407) % 2 ** 64
        yield state >> 33


def note(index: int, draw) -> str:
    pick = lambda options: options[next(draw) % len(options)]  # noqa: E731
    day, month = 1 + next(draw) % 28, pick(MONTHS)
    spent = 500 + next(draw) % 48000
    return (f"Note {index}, {day} {month}. {pick(PEOPLE)} from {pick(TEAMS)} reported that project "
            f"{pick(PROJECTS)} {pick(STATUSES)}. Spent so far: {spent} euros out of {spent + 1000 + next(draw) % 20000}. "
            f"{pick(PEOPLE)} will {pick(ACTIONS)} before {1 + next(draw) % 28} {pick(MONTHS)}. "
            f"The meeting took place at {pick(PLACES)}.")


def secret_code(target: int) -> str:
    draw = numbers(target)
    return f"{CODE_WORDS[next(draw) % len(CODE_WORDS)]}-{CODE_WORDS[next(draw) % len(CODE_WORDS)]}-{10 + next(draw) % 90}"


def corpus(characters: int, target: int) -> str:
    """Invented meeting notes, at least `characters` long, with one fact in the middle."""
    draw, notes, size = numbers(20261228), [], 0
    while size < characters:
        notes.append(note(len(notes) + 1, draw))
        size += len(notes[-1]) + 1
    notes.insert(len(notes) // 2, FACT.format(code=secret_code(target)))
    return "\n".join(notes)


# ---------------------------------------------------------------------------------------------------
# The computer, as far as it can be read without any extra library. Names of hardware only.

def run(*command: str) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=15).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def graphics_cards() -> list[tuple[str, int | None]]:
    """Name and memory in gigabytes of each NVIDIA card; nothing without nvidia-smi."""
    cards = []
    for line in run("nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits").splitlines():
        name, _, megabytes = line.rpartition(",")
        cards.append((name.strip(), round(int(megabytes) / 1024)) if megabytes.strip().isdigit() else (line.strip(), None))
    return cards


def ram_gigabytes() -> int | None:
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (name, ctypes.c_ulonglong) for name in ("total", "free", "c", "d", "e", "f", "g")]
            status = Status()
            status.length = ctypes.sizeof(Status)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            total = status.total
        elif sys.platform == "darwin":
            total = int(run("sysctl", "-n", "hw.memsize"))
        else:
            fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
            total = int(fields["MemTotal"].split()[0]) * 1024
        return math.ceil(total / 2 ** 30)  # 31.4 GB seen by the system is a 32 GB computer
    except (OSError, ValueError, KeyError, AttributeError):
        return None


def cpu_name() -> str:
    try:
        if sys.platform == "win32":
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        if sys.platform == "darwin":
            return run("sysctl", "-n", "machdep.cpu.brand_string")
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor()


# ---------------------------------------------------------------------------------------------------
# The server.

class Refused(Exception):
    """The server answered with an HTTP error: its status and the start of its message."""

    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status, self.body = status, body


def request(url: str, body: dict | None = None):
    headers = {"Content-Type": "application/json"}
    if os.environ.get(KEY_VARIABLE):
        headers["Authorization"] = "Bearer " + os.environ[KEY_VARIABLE].strip()
    data = json.dumps(body).encode() if body is not None else None
    try:
        return urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=3600)
    except urllib.error.HTTPError as error:
        raise Refused(error.code, error.read().decode("utf-8", "replace")) from None


def first_model(base: str) -> str | None:
    with request(base + "/v1/models") as answer:
        models = json.load(answer).get("data") or []
    return models[0]["id"] if models else None


def ask(base: str, model: str, prompt: str, tokens: int) -> dict:
    """One streamed question. Times are measured here, the same way for every engine."""
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0.4,
            "max_tokens": tokens, "stream": True, "stream_options": {"include_usage": True},
            # Thinking off where the engine knows this switch (llama.cpp and its relatives): the wait
            # measured is then the reading of the context, not a reflection of variable length.
            "chat_template_kwargs": {"enable_thinking": False}}
    started = time.perf_counter()
    first, pieces, chunks, usage = None, [], 0, {}
    with request(base + "/v1/chat/completions", body) as answer:
        for raw in answer:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:") or line == "data: [DONE]":
                continue
            event = json.loads(line[5:])
            usage = event.get("usage") or usage
            delta = (event.get("choices") or [{}])[0].get("delta") or {}
            text = delta.get("content") or ""
            if text or delta.get("reasoning_content"):
                chunks += 1
                first = first if first is not None else time.perf_counter() - started
            pieces.append(text)
    total = time.perf_counter() - started
    written = usage.get("completion_tokens") or chunks
    speed = None
    if first is not None and written >= MIN_TOKENS_FOR_SPEED and total > first:
        speed = round((written - 1) / (total - first), 1)
    return {"prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": written,
            "first_word_s": None if first is None else round(first, 1), "total_s": round(total, 1),
            "tokens_per_s": speed, "answer": "".join(pieces)}


def measure(base: str, model: str, target: int, characters_per_token: float) -> dict:
    text = corpus(int(target * characters_per_token), target)
    # A unique first line: the engine cannot reuse what it read for the previous size.
    prompt = f"Reference {uuid.uuid4()}.\nHere are meeting notes.\n\n{text}\n\n{QUESTION}"
    result = ask(base, model, prompt, ANSWER_TOKENS)
    result.update(target=target, fact_found=secret_code(target) in result["answer"].lower(),
                  text_sha256=hashlib.sha256(text.encode()).hexdigest()[:12])
    return result


def calibrate(base: str, model: str) -> float:
    """Characters per token of this text for this model, from a short question. Also warms the model up."""
    sample = corpus(6000, 0)
    tokens = ask(base, model, sample + "\n\nAnswer with the single word: ready.", 8)["prompt_tokens"]
    return len(sample) / tokens if tokens else 3.6


# ---------------------------------------------------------------------------------------------------
# The report.

def decimal(value: float, words: dict) -> str:
    return f"{value:.1f}".replace(".", words["decimal"])


def duration(seconds: float, words: dict) -> str:
    if seconds < 90:
        return words["seconds"].format(value=decimal(seconds, words))
    return words["minutes"].format(minutes=int(seconds // 60), seconds=int(seconds % 60))


def report(results: list[dict], context: dict, words: dict) -> list[str]:
    gigabytes = lambda value: words["gb"].format(value=value) if value else ""  # noqa: E731
    cards = " + ".join(f"{name} {gigabytes(memory)}".strip() for name, memory in context["gpu"])
    lines = [words["header"].format(version=VERSION, date=context["date"]),
             words["hardware"].format(gpu=cards or words["unknown"], cpu=context["cpu"] or words["unknown"],
                                      ram=gigabytes(context["ram_gb"]) or words["unknown"]),
             words["model"].format(model=context["model"])]
    if context["note"]:
        lines.append(words["note"].format(note=context["note"]))
    for result in results:
        speed = words["speed"].format(value=decimal(result["tokens_per_s"], words)) if result["tokens_per_s"] else words["no_speed"]
        lines.append(words["line"].format(
            tokens=f"{result['prompt_tokens'] or result['target']:,}".replace(",", " "),
            wait=duration(result["first_word_s"] or result["total_s"], words), speed=speed,
            fact=words["found"] if result["fact_found"] else words["missed"]))
    return lines


def language() -> str:
    try:
        code = (locale.getlocale()[0] or os.environ.get("LANG") or "").lower()
    except ValueError:
        code = ""
    return "fr" if code.startswith("fr") else "en"


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Speed of a local LLM as the context grows.")
    parser.add_argument("--url", default=DEFAULT_URL, help=f"address of the local server (default {DEFAULT_URL})")
    parser.add_argument("--model", help="model name, when the server offers several (default: the first one)")
    parser.add_argument("--steps", default=",".join(map(str, DEFAULT_STEPS)),
                        help="context sizes to try, in tokens, comma-separated")
    parser.add_argument("--pause", type=int, default=0, help="seconds of rest between two sizes, to let the PC cool down")
    parser.add_argument("--gpu", help="name of the graphics card, when it is not found (no nvidia-smi)")
    parser.add_argument("--note", default="", help="a short remark added to the result (laptop on battery...)")
    parser.add_argument("--lang", choices=sorted(MESSAGES), default=language(), help="language of the messages")
    parser.add_argument("--output", default=".", help="folder for the result files (default: here)")
    options = parser.parse_args(arguments)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    words, base = MESSAGES[options.lang], options.url.rstrip("/").removesuffix("/v1")
    steps = sorted(int(step) for step in options.steps.split(",") if step.strip())

    try:
        model = options.model or first_model(base)
    except (OSError, Refused, ValueError) as error:
        print(words["no_server"].format(url=base, error=str(error)[:120]), file=sys.stderr)
        return 2
    if not model:
        print(words["no_model"], file=sys.stderr)
        return 2
    print(words["server"].format(url=base, model=model), flush=True)
    context = {"version": VERSION, "date": datetime.now().strftime("%Y-%m-%d"), "model": model,
               "gpu": [(options.gpu, None)] if options.gpu else graphics_cards(), "ram_gb": ram_gigabytes(), "cpu": cpu_name(),
               "system": platform.system(), "note": options.note}

    results: list[dict] = []
    try:
        print(words["calibrating"], flush=True)
        ratio = calibrate(base, model)
        for index, target in enumerate(steps):
            if index and options.pause:
                time.sleep(options.pause)
            print(words["running"].format(target=f"{target:,}".replace(",", " ")), flush=True)
            results.append(measure(base, model, target, ratio))
    except Refused as error:
        key = "too_big" if error.status in (400, 413) or "context" in error.body.lower() else "failed"
        target = steps[len(results)] if len(results) < len(steps) else "?"
        print(words[key].format(target=target, error=str(error)[:160]), file=sys.stderr)
    except (OSError, ValueError) as error:
        target = steps[len(results)] if len(results) < len(steps) else "?"
        print(words["failed"].format(target=target, error=str(error)[:160]), file=sys.stderr)

    if not results:
        return 1
    lines = report(results, context, words)
    folder = Path(options.output)
    folder.mkdir(parents=True, exist_ok=True)
    name = folder / f"ramp-{datetime.now():%Y%m%d-%H%M}"
    name.with_suffix(".txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    saved = [{key: value for key, value in result.items() if key != "answer"} for result in results]
    name.with_suffix(".json").write_text(json.dumps({"context": context, "results": saved}, indent=1,
                                                    ensure_ascii=False) + "\n", encoding="utf-8")
    print("\n" + words["share"] + "\n")
    print("\n".join(lines))
    print("\n" + words["saved"].format(path=name.with_suffix(".txt")))
    return 0 if len(results) == len(steps) else 1


if __name__ == "__main__":
    sys.exit(main())
