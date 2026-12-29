# Instructions for coding agents

A person sends what you write here as a pull request, under their name. Keep it small and easy to
review. [CONTRIBUTING.md](CONTRIBUTING.md) has the steps to add a task
(French: [docs/fr/contribuer.md](docs/fr/contribuer.md)).

## Three rules

1. **The bench itself needs Python alone.** `bench.py` and `localbench/` use Python 3.11 and its
   standard library: no `pip install`. A tool a task needs (a browser, an office suite...) goes into
   the sandbox, as an option of its image; the task names it in `needs` and is skipped where the
   option is missing.
2. **A program checks every result.** No model grades anything.
3. **Invented data only.** No real person, no real document, nothing read from the files of the
   person you work for.

## The tests tell you the rest

Run `python -m unittest`: about a minute, with no model, no container and no network. The tests check
what would otherwise be a rule to remember: a result file holds nothing private, every message and
every criterion has its text in every language, the published sets (`fr-1`) did not change, the speed
trial sends what it sent before. When one fails, its message says what to do.

## Worth knowing

- New tasks and documents go into the next set (`fr-2`; create it if you are the first), not into
  `fr-1`: the results already published are compared on it.
- A new engine, agent tool or sandbox is one new file, chosen by its name in the settings
  ([docs/architecture.md](docs/architecture.md)). No `if model == ...` in a trial.
- Code and comments in English. Windows, Linux and macOS: paths through `pathlib`, files read and
  written with `encoding="utf-8"`.
- Never loosen a sandbox to make a task pass.
- `README.md` and `README.fr.md` say the same thing: when one changes, the other does.
- Say what you ran and what you could not run. Do not write that something works when you did not
  run it.
- Commits in the name of the person: no `Co-Authored-By` line for an AI tool.
