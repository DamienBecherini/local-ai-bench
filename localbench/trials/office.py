"""Office trial: can the model do office work on files, through an agent tool?

Each task is a folder of invented files and a request, as a person would type it: sort these files,
build a table from these tickets, find when this contract ends. An agent tool (localbench/agents/) lets
the model read, write and run commands until it says it is done; a program then checks what it left
(localbench/tasks/). No judge.

A model that runs commands is not trusted: each task runs in a sandbox (localbench/sandboxes/) whose
only way out leads to the model. The result says which sandbox and which agent tool were used, and holds
scores only: no file, no message of the model. What the agent tool printed (every command, every answer)
can be kept in a folder of the computer to understand a run: --traces.
"""
from __future__ import annotations

import statistics
import time
from pathlib import Path

from .. import tasks
from ..ports import AgentTool, Candidate, Sandbox, SettingsError
from ..silence import Silence
from ..tasks.tools import OFFERS, Work
from ..words import duration, printable, said

DEFAULTS = {"data": "fr-1", "thinking": "low", "runs": 1, "only": [], "seconds": 420, "traces": ""}
NEEDS = ("sandbox", "agent")  # the adapters this trial uses besides the candidate, built from the settings of the same name
LONGEST_DETAIL = 200


def arguments(parser) -> None:
    parser.add_argument("--thinking", help="thinking level of the model (default low)")
    parser.add_argument("--runs", type=int, help="how many times each task is given (default 1)")
    parser.add_argument("--only", help="tasks to give, by name, comma-separated (default: all)")
    parser.add_argument("--seconds", type=int, help="time limit of one task (default 420)")
    parser.add_argument("--traces", help="folder where what the agent tool printed is kept, one file per task (default: not kept)")


def settings_from(options) -> dict:
    given = {name: getattr(options, name) for name in ("thinking", "runs", "seconds", "traces") if getattr(options, name) is not None}
    if options.only:
        given["only"] = [name.strip() for name in options.only.split(",") if name.strip()]
    return given


class CheckBox:
    """Where a check runs what the agent wrote: a new sandbox that holds the files the agent left, and nothing
    of what it started. In the sandbox of the task, a program left running or a setting of the home folder
    could answer in place of the work (seen in the review: every trial of the browser passed on an empty
    page). Opened only when a check asks for it."""

    def __init__(self, sandbox: Sandbox, files: dict[str, bytes]):
        self.sandbox, self.given, self.box = sandbox, files, None

    def opened(self):
        if self.box is None:
            self.box = self.sandbox.open()
            if self.given:
                self.box.put(self.given)
        return self.box

    def put(self, *arguments, **named):
        return self.opened().put(*arguments, **named)

    def run(self, *arguments, **named):
        return self.opened().run(*arguments, **named)

    def close(self) -> None:
        if self.box is not None:
            self.box.close()


def frozen(task: tasks.Task, outcome, seconds: float) -> dict:
    """The result of a task the agent tool or the sandbox did not carry to its end. It is kept, to be told, and counted
    nowhere: it says nothing of the model. `done` is false for whoever reads the file without knowing `frozen`."""
    return {"id": task.id, "level": task.level, "done": False, "frozen": True, "criteria": [], "seconds": seconds, "turns": outcome.turns,
            "tools": outcome.tools, "tokens_written": outcome.tokens_written, "tokens_read": outcome.tokens_read}


def attempt(task: tasks.Task, candidate: Candidate, sandbox: Sandbox, agent: AgentTool, settings: dict, model: str,
            keep=lambda trace: None) -> tuple[dict, list]:
    """Gives one task once. Returns the result and the criteria with their details (shown, not saved).
    What the agent tool printed is handed to `keep` as soon as it is known, whatever happens next."""
    trouble: list[Exception] = []

    def answer(method, path, kind, body):
        try:
            return candidate.forward(method, path, kind, body, settings["thinking"])
        except (OSError, SettingsError) as error:  # the model could not be asked: the task says nothing about the model
            trouble.append(error)
            raise

    box, silence = sandbox.open(), Silence(agent.patience)
    try:
        box.put(task.files)
        started, thought = time.perf_counter(), candidate.thought()
        outcome = agent.work(box, task.prompt, box.door(silence.through(answer)), model, settings["seconds"], silence.too_long)
        seconds = round(time.perf_counter() - started, 1)
        keep(outcome.trace)
        if trouble:
            raise trouble[0]
        if silence.frozen and not outcome.finished:  # before what the tool says of itself: it was stopped
            return frozen(task, outcome, seconds), []
        if outcome.problem:
            raise OSError(outcome.problem)
        try:
            left = box.files()
        except Exception as error:  # a result that cannot be read is a failed task, not a breakdown of the bench
            left, unreadable = None, repr(error)
    finally:
        box.close()
    if left is None:
        criteria = [("the result could be read", False, unreadable)]
    else:
        checking = CheckBox(sandbox, left)
        try:
            criteria = list(task.check(Work(dict(task.files), left, outcome.reply, checking)))
        except Exception as error:  # the same: what a model left must never stop the trial
            criteria = [("the result could be checked", False, repr(error))]
        finally:
            checking.close()
    if not outcome.finished:
        criteria.append(("finished in time", False, f"stopped at {settings['seconds']} s"))
    result = {"id": task.id, "level": task.level, "done": all(passed is not False for _, passed, _ in criteria),
              "criteria": [{"name": name, "passed": passed} for name, passed, _ in criteria], "seconds": seconds,
              "turns": outcome.turns, "tools": outcome.tools, "tokens_written": outcome.tokens_written, "tokens_read": outcome.tokens_read,
              "thinking_seen": candidate.thought() - thought}  # characters, counted outside the sandbox
    return result, criteria


def offers(sandbox: Sandbox, needs: set) -> dict:
    """What this sandbox holds of what the chosen tasks need: {need: what was found, "" when absent}.
    Looked at once, in a sandbox opened for that."""
    if not needs:
        return {}
    box = sandbox.open()
    try:
        return {need: OFFERS[need](box) for need in sorted(needs)}
    finally:
        box.close()


def run(candidate: Candidate, settings: dict, words: dict, say, sandbox: Sandbox, agent: AgentTool) -> dict:
    data, every = tasks.load(settings["data"])
    unknown = [name for name in settings["only"] if name not in [task.id for task in every]]
    if unknown:
        raise SettingsError(f"no task named {', '.join(map(str, unknown))} in the set {data['id']}")
    for name in ("runs", "seconds"):
        if not isinstance(settings[name], int) or settings[name] < 1:
            raise SettingsError(f"'{name}' is a whole number, 1 or more")
    chosen = [task for task in every if not settings["only"] or task.id in settings["only"]]
    for name, values in sandbox.notices():  # what this sandbox lets a model see: said before anything runs in it
        say(words[name].format(**values))
    offered = offers(sandbox, {need for task in chosen for need in task.needs})
    skipped = [task for task in chosen if not all(offered[need] for need in task.needs)]
    chosen = [task for task in chosen if task not in skipped]
    for task in skipped:
        say(words["office_skipped"].format(name=task.id, needs=", ".join(need for need in task.needs if not offered[need])))
    planned, results, problem, model = len(chosen) * settings["runs"], [], None, candidate.model_name()
    def keeper(name: str):
        def keep(trace: str) -> None:
            if settings["traces"]:
                kept = Path(settings["traces"])
                kept.mkdir(parents=True, exist_ok=True)
                (kept / f"{name}.txt").write_text(trace, encoding="utf-8", errors="replace", newline="\n")
        return keep

    try:
        for turn in range(1, settings["runs"] + 1):
            for task in chosen:
                result, criteria = attempt(task, candidate, sandbox, agent, settings, model, keeper(f"{task.id}-{turn}"))
                result["run"] = turn
                results.append(result)
                if result.get("frozen"):
                    say(words["office_frozen"].format(name=task.id, time=duration(result["seconds"], words)))
                    continue
                say(words["office_progress"].format(name=task.id, verdict=words["office_done" if result["done"] else "office_not_done"],
                                                    time=duration(result["seconds"], words), turns=result["turns"]))
                for name, passed, detail in criteria:
                    if passed is False:
                        say(words["office_criterion"].format(name=said(name, words), detail=printable(detail, LONGEST_DETAIL)).rstrip(" :"))
    except SettingsError as error:  # a setting that cannot be used: said as such when nothing was measured yet
        if not results:
            raise
        problem = words["office_failed"].format(error=printable(error))
    except Exception as error:  # whatever stops the trial, what was measured before is kept
        problem = words["office_failed"].format(error=printable(error if isinstance(error, OSError) else repr(error)))
    return {"settings": {"data": data["id"], "thinking": settings["thinking"], "runs": settings["runs"], "seconds": settings["seconds"],
                         "tasks": [task.id for task in chosen], "skipped": [task.id for task in skipped]},
            "sandbox": {**sandbox.describe(), **{need: found or "none" for need, found in offered.items()}}, "agent": agent.describe(),
            "results": results, "complete": len(results) == planned and not any(result.get("frozen") for result in results), "problem": problem}


# ---------------------------------------------------------------------------------------------------
# The result, in words.

def summary(document: dict) -> dict:
    """Per task: how many times it was given and done, the times, the criteria that failed, and how many times the
    agent tool froze (not counted as given)."""
    out: dict = {}
    for result in document["results"]:
        mine = out.setdefault(result["id"], {"given": 0, "done": 0, "seconds": [], "failed": {}, "frozen": 0})
        if result.get("frozen"):
            mine["frozen"] += 1
            continue
        mine["given"] += 1
        mine["done"] += result["done"]
        mine["seconds"].append(result["seconds"])
        for criterion in result["criteria"]:
            if criterion["passed"] is False:
                mine["failed"][criterion["name"]] = mine["failed"].get(criterion["name"], 0) + 1
    return out


def lines(document: dict, words: dict) -> list[str]:
    total = summary(document)
    given = sum(task["given"] for task in total.values())
    times = [seconds for task in total.values() for seconds in task["seconds"]]
    out = [words["office_line"].format(done=sum(task["done"] for task in total.values()), given=given,
                                       tasks=sum(task["given"] > 0 for task in total.values()),
                                       time=duration(statistics.median(times), words) if times else "-",
                                       agent=document.get("agent", {}).get("adapter", "?"),
                                       sandbox=document.get("sandbox", {}).get("tool") or document.get("sandbox", {}).get("adapter", "?"))]
    seen = [result["thinking_seen"] for result in document["results"] if "thinking_seen" in result]
    if seen:
        out.append(words["office_thinking" if any(seen) else "office_no_thinking"].format(
            level=document["settings"]["thinking"], characters=round(statistics.median(seen)), none=seen.count(0), given=len(seen)))
    if document["settings"].get("skipped"):
        out.append(words["office_skipped_line"].format(names=", ".join(document["settings"]["skipped"])))
    stuck = [name if task["frozen"] == 1 else f"{name} ({task['frozen']})" for name, task in total.items() if task["frozen"]]
    if stuck:
        out.append(words["office_frozen_line"].format(names=", ".join(stuck)))
    for name, task in total.items():
        if task["failed"]:
            failed = [said(criterion, words) if task["given"] == 1 else f"{said(criterion, words)} ({count}/{task['given']})"
                      for criterion, count in task["failed"].items()]
            out.append(words["office_missed"].format(name=name, criteria=", ".join(failed)))
    return out


def table(document: dict, reference: dict | None, words: dict) -> list[str]:
    """Markdown: one line per task, the reference run next to it."""
    mine, theirs = summary(document), summary(reference) if reference else {}
    theirs = {name: task for name, task in theirs.items() if name in mine}  # compare what both were given
    columns = [words["col_task"], words["col_done"], words["col_time"]] + ([words["col_ref"].format(name=words["col_done"])] if theirs else [])
    cell = lambda task: f"{task['done']} / {task['given']}" if task["given"] else words["office_frozen_cell"]  # noqa: E731
    out = ["| " + " | ".join(columns) + " |", "|---|" + "---:|" * (len(columns) - 1)]
    for name, task in mine.items():
        row = [name, cell(task), duration(statistics.median(task["seconds"]), words) if task["seconds"] else ""]
        out.append("| " + " | ".join(row + ([cell(theirs[name]) if name in theirs else ""] if theirs else [])) + " |")
    for name in document["settings"].get("skipped", []):
        out.append("| " + " | ".join([name, words["office_skipped_cell"], ""] + ([""] if theirs else [])) + " |")
    both = lambda total: "**{} / {}**".format(sum(task["done"] for task in total.values()), sum(task["given"] for task in total.values()))  # noqa: E731
    out.append("| " + " | ".join([f"**{words['total']}**", both(mine), ""] + ([both(theirs)] if theirs else [])) + " |")
    return out
