# How local-ai-bench is built

*Français : [fr/architecture.md](fr/architecture.md)*

## The pattern: ports and adapters

A trial needs things from the outside world: a model to question, later a model to grade and a tool
that makes a model work on files. If a trial named a product ("call llama.cpp like this"), every new
engine would mean a change in every trial, and the code would fill up with `if engine == ...`.

So the trials only know **ports**: short descriptions of what they need, written in
[localbench/ports.py](../localbench/ports.py) without naming any product. An **adapter** translates
one port to one real tool. The adapter is chosen by its name in the settings, so adding an engine is
adding a file, and the trials do not change.

What differs between two engines that speak the same protocol is not code either: it is data. How a
server is told to stop thinking is a table in the settings (`[candidate.thinking]`), and a trial only
asks for the level named `off`.

```
bench.py                     entry point: python bench.py <trial | report | machine>
bench.example.toml           every setting, with its default
localbench/
  ports.py                   Candidate, Judge: what the trials need
  candidates/openai.py       adapter: any server with the OpenAI chat API
  trials/speed.py            a trial: what is sent, what is measured, how it is told
  trials/vision.py
  checks.py                  checks by program: amount, date, time, text...
  timing.py                  one timed question, the same for every adapter
  machine.py                 what is read on the computer, per system
  config.py                  defaults, then bench.toml, then the command line
  results.py                 the result file, the same envelope for every trial
  report.py                  the page to publish
  lang/en.json, fr.json      the messages
data/vision/fr-1/            documents and expected values of the vision trial
results/reference/           the reference runs shown next to yours in the report
tests/
```

## The three ports

**Candidate**: the model that takes the bench. `model_name()`, `describe()` (what goes into the result:
never a key) and `stream(request)`, which yields the answer piece by piece. The adapter does not time
anything: `timing.py` does, so that every engine is measured the same way.

**Judge**: a model that grades what a program cannot check. The port is written, no adapter yet, and
no trial uses it: everything `speed` and `vision` report is checked by program, which is free,
reproducible and comparable from one person to the next. When a trial needs a judge, the result will
say which one graded, in its `judge` field: two grades given by different judges cannot be compared.

**Agent tool**: what makes the model work on files (OpenCode, for instance), for the `office` trial.
Not written yet.

## Add a candidate adapter

1. Create `localbench/candidates/<name>.py` with a function `create(settings)` that returns an object
   with the three methods of `Candidate`. `settings` is the `[candidate]` table of the settings.
2. Translate a `Request` (prompt, images, maximum of tokens, temperature, thinking level) into a call
   to your tool, and yield a `Chunk` for each piece received: its text, whether it was reflection, and
   the token counts when the tool gives them.
3. Use it: `adapter = "<name>"` in `bench.toml`.

[candidates/openai.py](../localbench/candidates/openai.py) is about ninety lines and can serve as a
model.

## Add a trial

One file in `localbench/trials/`; its name becomes a command. It exposes `DEFAULTS`, `arguments`,
`settings_from`, `run`, `lines` and `table`: see the top of
[trials/\_\_init\_\_.py](../localbench/trials/__init__.py). Settings go to `[<trial>]` in `bench.toml`,
messages to `lang/*.json`, material to `data/<trial>/`.

## The result file

The same envelope for every trial:

```json
{
 "bench": {"name": "local-ai-bench", "version": "0.2.0", "trial": "vision", "date": "2026-12-28", "time": "11:04"},
 "machine": {"system": "Windows", "system_version": "11 (10.0.26300)", "architecture": "AMD64",
             "gpu": [{"name": "...", "vram_gb": 8, "vram_used_mb": 6360, "driver": "610.88", "source": "nvidia-smi"}],
             "ram_gb": 32, "ram_available_gb": 8.2, "cpu": "...", "cpu_threads": 16, "power": "mains", "python": "3.12.10"},
 "candidate": {"adapter": "openai", "model": "...", "place": "local", "engine": "..."},
 "judge": null,
 "note": "",
 "settings": {"data": "fr-1", "thinking": ["off", "low"], "runs": 3, "temperature": 0},
 "complete": true,
 "results": [{"id": "invoice", "thinking": "off", "run": 1, "expected": 4, "found": 4, "missing": [], "seconds": 9.9}]
}
```

`machine` is read just before the trial starts: `vram_used_mb` and `ram_available_gb` say what was
taken at that moment, the model included when it is already loaded. `place` is `local` for an address
on the computer itself, `remote` otherwise; the address is not written.

## What a check does

`checks.py` looks for an expected value in an answer. Each kind of value has one function, listed in
the `CHECKERS` table; a data file names the kind. An amount is compared as a number, so `2 415,29`,
`2,415.29` and `2415.29` are the same; a date is compared as a date, whatever its writing; a text is
compared without case, accents or Markdown emphasis. A check says whether the right value is there. It
does not see a wrong one written next to it.
