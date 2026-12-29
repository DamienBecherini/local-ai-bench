# Contributing

*Français : [docs/fr/contribuer.md](docs/fr/contribuer.md)*

Thank you for wanting to help. There are four ways, from the easiest to the longest. If a coding
agent writes for you, it reads [AGENTS.md](AGENTS.md): the rules are there, and they are the same for
you.

## 1. Send your results

The most useful thing, and it takes ten minutes. Run the trials, then `python bench.py report`, read
the page, and paste it in a [new issue](https://github.com/DamienBecherini/local-ai-bench/issues/new).
Or add the `.json` files of `my-results` in a pull request, as the bench wrote them, in
`results/community/<card and memory>/` (`rtx4070-12gb`, `m3-max-64gb`...). No name of person is
needed, and the bench writes none.

What I could not try is what I need most: macOS, Windows 10, an AMD or Intel card, another engine
than the one I use, another agent tool than OpenCode.

## 2. Say what breaks

An issue with the command you typed, what was printed, your system and your version of Python. A
result file helps: it holds your hardware and your numbers, no user name and no path.

## 3. Add a test to the bench

A test here is a task of the office trial or a document of the vision trial. Open an issue first and
say in two lines what the task shows about a model: it saves you the work when the idea does not fit.

Three rules decide what fits:

- **A program can check it.** The task has one right result, and a function can tell a right one from
  a wrong one. No model grades anything here.
- **Invented data.** No real person, no real document.
- **A new set.** The sets `fr-1` are frozen, because the results already published are compared on
  them. A new task goes into a new set (`fr-2`, `en-1`...), which the person chooses with
  `data = "<set>"` in the `[office]` or `[vision]` table of `bench.toml`.

### A task of the office trial

1. `data/office/<set>/tasks.json`: the request typed to the agent tool (`prompt`), the start files
   (`files` for text, `binary` for the others, each with its fingerprint), the level (`simple`,
   `complex` or `hard`), and `"needs": ["browser"]` when the check needs one. The request names the
   file to produce and its format: a model must not have to guess what is checked.

   A task of a real use case may need a tool the sandbox does not hold yet (an office suite, a PDF
   reader...). Add it as an option of the image (`sandbox/Dockerfile`, as `BROWSER=chromium`), name
   it in `needs`, and say in `OFFERS` ([tasks/tools.py](localbench/tasks/tools.py)) how it is found.
   Somebody who did not build the image with that option sees the task skipped, and the rest runs.
   The tool is free software, and nothing is installed on the computer of the person: the bench
   itself keeps to Python alone.
2. `localbench/tasks/<set>.py`: a function that gets what the agent left (`Work`: the files before,
   the files after, its last message) and returns criteria `(name, passed, detail)`, and its line in
   `CHECKS`. [tasks/fr_1.py](localbench/tasks/fr_1.py) has twenty-four examples;
   [tasks/tools.py](localbench/tasks/tools.py) and [checks.py](localbench/checks.py) read a table, an
   amount or a date whatever its writing. Ask for what was requested, and accept every right way to
   write it.
3. The name of each criterion, in French, in the table `said` of `localbench/lang/fr.json`.
4. Tests, in `tests/test_office.py`: a right result passes, doing nothing fails, and the mistake the
   task is there to catch fails.
5. Give the task to a real model, once, and say in the pull request which model, whether it did it,
   and why not when it did not. A task every model does, or none, teaches little.

### A document of the vision trial

`data/vision/<set>/cases.json`: the image and its fingerprint, the question, and the values to find,
each with its kind (`text`, `amount`, `number`, `date`, `day`, `month`, `time`). The image is made by
you from invented data: not a scan of a real paper.

## 4. Add an engine, an agent tool or a sandbox

One file, an adapter, and the trials do not change:
[docs/architecture.md](docs/architecture.md) says how. A sandbox adapter is the one place where a
mistake can hurt the person who runs the bench: say in the pull request what it guarantees, what it
does not, and how you tried it.

## Before you send a pull request

- `python -m unittest` passes on your computer, with nothing installed but Python 3.11 or later: the
  tests need no model, no container and no tool of a task. They then run on Windows, Linux and macOS
  for every pull request.
- The description says what you ran, on which system, and what you could not try.
- One subject per pull request. `README.md` and `README.fr.md` change together when a number or a
  behaviour they state changes.
- Your commits are in your name. If an AI tool helped, say so in the description; no `Co-Authored-By`
  line for it in the commits.

Your contribution is published under the licence of the project ([MIT](LICENSE)).
