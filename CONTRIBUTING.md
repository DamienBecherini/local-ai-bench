# Contributing

*Français : [docs/fr/contribuer.md](docs/fr/contribuer.md)*

Thank you for wanting to help. There are four ways, from the easiest to the longest. A pull request
that is not perfect is welcome: I finish it with you.

## 1. Send your results

The most useful thing, and it takes ten minutes. Run the trials, then `python bench.py report`, read
the page, and paste it in a [new issue](https://github.com/DamienBecherini/local-ai-bench/issues/new).
No name of person is needed, and the bench writes none.

What I could not try is what I need most: macOS, Windows 10, an AMD or Intel card, another engine
than the one I use, another agent tool than OpenCode.

## 2. Say what breaks

An issue with the command you typed, what was printed, your system and your version of Python.

## 3. Add a test to the bench

A test here is a task of the office trial or a document of the vision trial. Three rules:

- **A program can check it.** A function can tell a right result from a wrong one. No model grades
  anything here.
- **Invented data.** No real person, no real document.
- **The bench itself needs Python alone.** A tool your task needs (a browser, an office suite...)
  goes into the sandbox, not on the computer of the person: see below.

Then run `python -m unittest` (about a minute, nothing to install). The tests tell you what is
missing, and they run on Windows, Linux and macOS for every pull request.

Not sure the idea fits? Open an issue and say it in two lines first.

### A task of the office trial

New tasks go into the set `fr-2` (create it if you are the first): `fr-1` is published and stays as
it is, because results are compared on it. A set is two files, and `fr-1` shows twenty-four examples
of each.

1. **The task**, in `data/office/fr-2/tasks.json`: the request typed to the agent tool (`prompt`),
   the start files, the level (`simple`, `complex` or `hard`). The request names the file to produce
   and its format: a model must not have to guess what is checked.
2. **Its check**, in `localbench/tasks/fr_2.py`: a function that gets what the agent left (the files
   before, the files after, its last message) and returns criteria `(name, passed, detail)`, and its
   line in `CHECKS`. Accept every right way to write the answer.
3. **A test**, in `tests/test_office.py`: a right result passes, doing nothing fails.

If you can, give the task to a real model once, and say in the pull request which one and whether it
did it.

**A task that needs a tool.** Add the tool as an option of the sandbox image (`sandbox/Dockerfile`,
as `BROWSER=chromium` today), name it in the task (`"needs": ["browser"]`), and say in `OFFERS`
([tasks/tools.py](localbench/tasks/tools.py)) how it is found. Somebody who did not build the image
with that option sees the task skipped, and the rest runs. Free software only.

### A document of the vision trial

In `data/vision/fr-2/cases.json`: the image and its fingerprint, the question, and the values to
find, each with its kind (`text`, `amount`, `number`, `date`, `day`, `month`, `time`). You make the
image from invented data: not a scan of a real paper.

## 4. Add an engine, an agent tool or a sandbox

One file, an adapter, and the trials do not change:
[docs/architecture.md](docs/architecture.md) says how. A sandbox is the one place where a mistake
can hurt the person who runs the bench: say in the pull request how you tried it.

## Before you send a pull request

- `python -m unittest` passes on your computer.
- The description says what you ran, on which system, and what you could not try.

If a coding agent writes for you, it reads [AGENTS.md](AGENTS.md). Your contribution is published
under the licence of the project ([MIT](LICENSE)).
