*[Version française](fr/architecture.md)*

# How local-ai-bench is built

## The pattern: ports and adapters

A trial needs things from the outside world: a model to question, a tool that makes a model work on
files, a place where that tool can do no harm, later a model to grade. If a trial named a product ("call llama.cpp like this"), every new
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
  ports.py                   Candidate, Sandbox, AgentTool, Judge: what the trials need
  candidates/openai.py       adapter: any server with the OpenAI chat API
  sandboxes/docker.py        adapter: a container without network (Docker, Podman)
  sandboxes/appcontainer.py  adapter: the AppContainer of Windows, for a computer without a container tool;
                             its head says what it guarantees and what it does not
  sandboxes/inside.py        the small server copied into a sandbox: its only way out
  sandboxes/taskkill.py      copied into the Windows sandbox: stops a program without WMI, which is refused there
  door.py                    the other end of that way out, held by the bench
  silence.py                 tells an agent tool that froze from a model that is slow
  agents/opencode.py         adapter: OpenCode
  trials/speed.py            a trial: what is sent, what is measured, how it is told
  trials/vision.py
  trials/office.py
  trials/fidelity.py
  tasks/fr_1.py              what a right result looks like for each task of the set fr-1
  tasks/drive_browser.py     copied into a sandbox: opens a page written by a model and plays a scenario
  checks.py                  checks by program: amount, date, time, text...
  timing.py                  one timed question, the same for every adapter
  machine.py                 what is read on the computer, per system
  awake.py                   the computer kept awake during a trial, one way per system
  watts.py                    the power limit of the card, read while it works
  config.py                  defaults, then bench.toml, then the command line
  results.py                 the result file, the same envelope for every trial
  report.py                  the page to publish
  lang/en.json, fr.json      the messages
data/vision/fr-1/            documents and expected values of the vision trial
data/office/fr-1/            requests and start files of the office trial
data/fidelity/mix-1/         texts of the fidelity trial
sandbox/Dockerfile           the image of the sandbox, to build on your computer
results/reference/           the reference runs shown next to yours in the report
tests/
```

## The four ports

**Candidate**: the model that takes the bench. `model_name()`, `describe()` (what goes into the result:
never a key), `cautions()` (what the person should know before the trial starts: a key about to travel
unencrypted) and `stream(request)`, which yields the answer piece by piece. The adapter does not time
anything: `timing.py` does, so that every engine is measured the same way. `forward(...)` passes on a
question written by an agent tool, and adds what must stay outside the sandbox: the key, and the way
this server is told to think; `thought()` says how much thinking the answers passed on have carried.
`next_word(request, most)` gives what the model finds most likely as the first word of its answer,
with the probabilities, for the fidelity trial; an empty list when the server does not tell.

**Sandbox**: where a model that acts is allowed to work. `open()` gives a new, empty work folder;
files are copied in and read back in memory, a command runs with a time limit, and `door(answer)`
opens the one way out. `describe()` says what the sandbox guarantees, and goes into the result: two
sandboxes do not protect the same way.

**Agent tool**: the program that lets the model read, write and run commands until it says it is done
(OpenCode, for instance). `work(box, prompt, model_url, model, seconds)` types one request to the tool
inside a sandbox and returns its last message, how many times it asked the model and whether it ended
in time. `patience(answer)` says how long the tool can stay without asking the model anything after an
answer: past that, the tool or the sandbox is frozen (`silence.py`). The task is stopped, marked `frozen`
in the result, and counted neither as done nor as failed.

**Judge**: a model that grades what a program cannot check. The port is written, no adapter yet, and
no trial uses it: everything the trials report is checked or computed by program, which is free,
reproducible and comparable from one person to the next. When a trial needs a judge, the result will
say which one graded, in its `judge` field: two grades given by different judges cannot be compared.

## A model that acts: the office trial

In the office trial the model runs commands. Nothing it writes is trusted, so each task gets a new
sandbox, thrown away afterwards:

```
 your computer                          │  sandbox: no network, no file of yours
                                        │
 the model  ◄── candidate ◄── door.py ◄─┼── inside.py ◄── agent tool ──► the files of the task
 (and its key)                          │   (127.0.0.1)
```

- The files of the task are copied in through the pipe of a command, and what the agent left is read
  back the same way, into memory. Nothing is shared between the computer and the sandbox: no folder,
  no port.
- The sandbox has no network at all. The agent tool talks to a small server on its own `127.0.0.1`
  ([sandboxes/inside.py](../localbench/sandboxes/inside.py)), which writes each question to its
  standard output. The bench reads it ([door.py](../localbench/door.py)) and hands it to the candidate,
  and to nothing else. The key is added there: it never enters the sandbox.
- Everything that comes out of the sandbox was written by programs the model controls, and is read
  as such. The door takes messages of a bounded size and serves a few requests at once; the candidate
  lets through the list of models and a chat question, rewritten with its own model name and refused
  when it names an address to fetch. What a command prints and the files it leaves are read up to a
  fixed size. A file name, an event of the agent tool or a text built to cost minutes to a check
  fails the task, never the trial.
- A program then checks what was left ([tasks/](../localbench/tasks/)): which files exist, what they
  hold, what the agent said. The checks that have to run something written by the model run it in a
  sandbox too, and in a new one, which holds the files the agent left and nothing of what it started:
  a corrected calculation with node, a web application in a headless browser driven by
  [tasks/drive_browser.py](../localbench/tasks/drive_browser.py), through the debugging pipe of the
  browser and with the standard library only.
- A task says what it needs from the sandbox besides python3 and node (`"needs": ["browser"]`). The
  trial looks once at what the sandbox holds; a task whose need is not met is skipped, the bench says
  so and the result lists it. The browser is an option of the image (`--build-arg BROWSER=chromium`).
- The result holds scores only: the name of each criterion and whether it passed. No file and no
  message of the model is saved.

A task set is data plus checks: `data/office/<set>/tasks.json` holds the requests and the start files,
`localbench/tasks/<set>.py` says what a right result looks like.

## Add a candidate adapter

1. Create `localbench/candidates/<name>.py` with a function `create(settings)` that returns an object
   with the methods of `Candidate`. `settings` is the `[candidate]` table of the settings.
2. Translate a `Request` (prompt, images, maximum of tokens, temperature, thinking level) into a call
   to your tool, and yield a `Chunk` for each piece received: its text, whether it was reflection, and
   the token counts when the tool gives them.
3. Use it: `adapter = "<name>"` in `bench.toml`.

[candidates/openai.py](../localbench/candidates/openai.py) is under two hundred and fifty lines and can serve
as a model. A sandbox or an agent tool is added the same way: one file in `localbench/sandboxes/` or
`localbench/agents/`, named in the `[sandbox]` or `[agent]` table.

## Add a trial

One file in `localbench/trials/`; its name becomes a command. It exposes `DEFAULTS`, `arguments`,
`settings_from`, `run`, `lines` and `table`: see the top of
[trials/\_\_init\_\_.py](../localbench/trials/__init__.py). Settings go to `[<trial>]` in `bench.toml`,
messages to `lang/*.json`, material to `data/<trial>/`.

A trial whose method is not settled says `BETA = True` in its file, as `fidelity` does. It then
runs only when the person asks for it (`--beta`, or `beta = true` in `bench.toml`), and its result
and the report say that it is a beta trial. Nothing else changes: no test on the name of a trial.

## The result file

The same envelope for every trial; a trial where the model acts adds `sandbox` and `agent`:

```json
{
 "bench": {"name": "local-ai-bench", "version": "0.2.0", "trial": "vision", "date": "2026-12-28", "time": "11:04"},
 "machine": {"system": "Windows", "system_version": "11 (10.0.26300)", "architecture": "AMD64",
             "gpu": [{"name": "...", "vram_gb": 8, "vram_used_mb": 6360, "driver": "610.88", "source": "nvidia-smi",
                      "power_limit_w": 50, "power_max_w": 65}],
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
taken at that moment, the model included when it is already loaded. `power_limit_w` is the exception:
the limit in force on an NVIDIA card is read during the trial (`watts.py`), when the card is working,
because a laptop announces a higher one at rest. `power_max_w` is the highest the card accepts. Both are
absent when the card never worked, or when the driver does not give them. `place` is `local` for an address
on the computer itself, `remote` otherwise; the address is not written.

## What a check does

`checks.py` looks for an expected value in an answer. Each kind of value has one function, listed in
the `CHECKERS` table; a data file names the kind. An amount is compared as a number, so `2 415,29`,
`2,415.29` and `2415.29` are the same; a date is compared as a date, whatever its writing; a text is
compared without case, accents or Markdown emphasis. A check says whether the right value is there. It
does not see a wrong one written next to it.
