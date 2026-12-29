# Instructions for coding agents

Read this before you change anything in this repository. What you write here is sent as a pull request
by a person, under their name: they must be able to run it and to stand behind it.
[CONTRIBUTING.md](CONTRIBUTING.md) says the same to people, with the steps
(French: [docs/fr/contribuer.md](docs/fr/contribuer.md)).

## What must stay true

local-ai-bench lets anybody measure what a local AI model can do on their own computer, and compare
with other people. Three things are never traded for a feature:

1. **It starts with Python alone, on every system, and a test says what else it needs.**
2. **Two results can be compared.**
3. **It does no harm on the computer of the person who runs it, and takes nothing private from it.**

## The rules

### It runs everywhere

- The bench itself, what runs on the computer of the person (`bench.py`, `localbench/`), uses Python
  3.11 and its standard library only: no `pip install`, no requirements file. That is what lets
  anybody run a first trial in two minutes, and read the code before trusting it.
- A test of a real use case often needs a tool: a browser, an office suite, a PDF reader. It is
  welcome, and the tool goes where the model works, not on the computer of the person:
  - it is an option of the image of the sandbox (`sandbox/Dockerfile`, a `--build-arg` as
    `BROWSER=chromium`), free software, at a version the file names; the Windows sandbox takes it from
    what the person has already installed;
  - the task says that it needs it (`"needs": [...]` in the data) and `OFFERS` in
    `localbench/tasks/tools.py` says how it is found in a sandbox;
  - without the tool the task is skipped: the bench says so, the result lists it, nothing else fails;
  - the pull request says what the option adds to the size of the image.
- A trial that would need a library on the computer itself (none does today): open an issue first. It
  would be optional, loaded by that trial only, and the other trials would never ask for it.
- Windows, Linux and macOS. Paths through `pathlib`; files read and written with `encoding="utf-8"`,
  and written with `newline="\n"`. What differs from one system to the next is one function or one
  table per system (see `localbench/machine.py`, `localbench/awake.py`), not an `if` in a trial.
- `python -m unittest` passes with no model, no graphics card, no container and no network, in about
  a minute. A test that needs a real container or the Windows sandbox is skipped until the person asks
  for it (see the top of `tests/test_sandbox.py`). Do not add a test that needs a model.
- Nothing is downloaded when the bench runs, and it talks to one address: the one given by `--url`.

### Two results can be compared

- What is sent to the model is the same for everybody, whatever the language and the system of the
  person. Only the messages the person reads change with the language.
- A published set of data is frozen: `data/vision/fr-1`, `data/office/fr-1` and their checks
  (`localbench/tasks/fr_1.py`). Do not add, remove or change a task or a document there: the results
  already published would stop comparing. New material goes into a new set, with a new name (`fr-2`,
  `en-1`...). A check that was wrong can be fixed: the pull request says which tasks it touches.
  `tests/golden/` freezes what the speed trial sends, for the same reason.
- Everything is checked by a program. No model grades anything: do not add a judge to make a task
  easier to write. A task that a program cannot check does not belong here yet.
- The version (`localbench/__init__.py`) changes when what is sent or measured changes.
- A result file is never edited by hand. `results/reference/` holds the runs of the maintainer;
  `results/community/` takes the files of other people as the bench wrote them.

### No harm, nothing private

- Invented data only: no real person, no real document, nothing taken from the files of the person you
  work for. Do not read their documents to write an example.
- A result file holds no user name, no computer name, no path, no address and no key; the result of
  the office trial holds scores only, nothing the model wrote (`tests/test_safety.py`).
- A model acts inside a sandbox only: no network, no file of the person. Never loosen a sandbox
  adapter, `localbench/door.py` or `localbench/sandboxes/inside.py` to make a task pass. A change
  there needs the real tests (a real container, or the Windows sandbox once built), and the pull
  request says on which system they ran.
- A key is read from an environment variable (`key_env`) and goes to the model server only: never into
  a file, a result, a message or a sandbox.

### How the code is written

- Ports and adapters: read [docs/architecture.md](docs/architecture.md) first. A new engine, agent
  tool or sandbox is a new file in its folder, chosen by its name in the settings. No
  `if model == ...` and no `if engine == ...` in a trial: what differs between two tools is data, in
  the settings.
- Code, comments and commit messages in English. What the person reads goes to
  `localbench/lang/*.json`, in every language. The name of a criterion is in English in the code, and
  has its text in the table `said` of every other language. Tests check both.
- `README.md` and `README.fr.md` say the same thing. When a change touches a number or a behaviour
  they state, both change in the same commit. Numbers are floors ("more than 180 tests").
- Write only what was run. "Not tried on macOS" stays written until somebody tried, and says who.
- One subject per pull request, as small as it can be, with its tests: a right result passes, a wrong
  one fails.

## Before you say it is done

- `python -m unittest` passes. Say on which system and with which version of Python.
- What you could not run (no container tool, no Windows, no model), you say. You do not write that it
  works.
- The commits are in the name of the person who sends the pull request. No `Co-Authored-By` line and
  no "generated with" line for an AI tool: the description of the pull request says which tool helped.
