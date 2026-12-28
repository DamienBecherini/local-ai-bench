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
from ..tasks.tools import OFFERS, Work
from ..words import duration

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


def attempt(task: tasks.Task, candidate: Candidate, sandbox: Sandbox, agent: AgentTool, settings: dict, model: str) -> tuple[dict, list, str]:
    """Gives one task once. Returns the result, the criteria with their details (shown, not saved) and
    what the agent tool printed (kept in a file when asked, never in the result)."""
    trouble: list[Exception] = []

    def answer(method, path, kind, body):
        try:
            return candidate.forward(method, path, kind, body, settings["thinking"])
        except (OSError, SettingsError) as error:  # the model could not be asked: the task says nothing about the model
            trouble.append(error)
            raise

    box = sandbox.open()
    try:
        box.put(task.files)
        started, thought = time.perf_counter(), candidate.thought()
        outcome = agent.work(box, task.prompt, box.door(answer), model, settings["seconds"])
        seconds = round(time.perf_counter() - started, 1)
        if trouble:
            raise trouble[0]
        if outcome.problem:
            raise OSError(outcome.problem)
        try:
            criteria = list(task.check(Work(dict(task.files), box.files(), outcome.reply, box)))
        except Exception as error:  # a result that cannot be read is a failed task, not a breakdown of the bench
            criteria = [("the result could be checked", False, repr(error))]
    finally:
        box.close()
    if not outcome.finished:
        criteria.append(("finished in time", False, f"stopped at {settings['seconds']} s"))
    result = {"id": task.id, "level": task.level, "done": all(passed is not False for _, passed, _ in criteria),
              "criteria": [{"name": name, "passed": passed} for name, passed, _ in criteria], "seconds": seconds,
              "turns": outcome.turns, "tools": outcome.tools, "tokens_written": outcome.tokens_written, "tokens_read": outcome.tokens_read,
              "thinking_seen": candidate.thought() - thought}  # characters, counted outside the sandbox
    return result, criteria, outcome.trace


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
    offered = offers(sandbox, {need for task in chosen for need in task.needs})
    skipped = [task for task in chosen if not all(offered[need] for need in task.needs)]
    chosen = [task for task in chosen if task not in skipped]
    for task in skipped:
        say(words["office_skipped"].format(name=task.id, needs=", ".join(need for need in task.needs if not offered[need])))
    planned, results, problem, model = len(chosen) * settings["runs"], [], None, candidate.model_name()
    try:
        for turn in range(1, settings["runs"] + 1):
            for task in chosen:
                result, criteria, trace = attempt(task, candidate, sandbox, agent, settings, model)
                result["run"] = turn
                if settings["traces"]:
                    kept = Path(settings["traces"])
                    kept.mkdir(parents=True, exist_ok=True)
                    (kept / f"{task.id}-{turn}.txt").write_text(trace, encoding="utf-8", newline="\n")
                results.append(result)
                say(words["office_progress"].format(name=task.id, verdict=words["office_done" if result["done"] else "office_not_done"],
                                                    time=duration(result["seconds"], words), turns=result["turns"]))
                for name, passed, detail in criteria:
                    if passed is False:
                        say(words["office_criterion"].format(name=name, detail=" ".join(str(detail).split())[:LONGEST_DETAIL]).rstrip(" :"))
    except OSError as error:
        problem = words["office_failed"].format(error=str(error)[:300])
    return {"settings": {"data": data["id"], "thinking": settings["thinking"], "runs": settings["runs"], "seconds": settings["seconds"],
                         "tasks": [task.id for task in chosen], "skipped": [task.id for task in skipped]},
            "sandbox": {**sandbox.describe(), **{need: found or "none" for need, found in offered.items()}}, "agent": agent.describe(),
            "results": results, "complete": len(results) == planned, "problem": problem}


# ---------------------------------------------------------------------------------------------------
# The result, in words.

def summary(document: dict) -> dict:
    """Per task: how many times it was given and done, the median time, and the criteria that failed."""
    out: dict = {}
    for result in document["results"]:
        mine = out.setdefault(result["id"], {"given": 0, "done": 0, "seconds": [], "failed": {}})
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
    out = [words["office_line"].format(done=sum(task["done"] for task in total.values()), given=given, tasks=len(total),
                                       time=duration(statistics.median(result["seconds"] for result in document["results"]), words),
                                       agent=document.get("agent", {}).get("adapter", "?"),
                                       sandbox=document.get("sandbox", {}).get("adapter", "?"))]
    seen = [result["thinking_seen"] for result in document["results"] if "thinking_seen" in result]
    if seen:
        out.append(words["office_thinking" if any(seen) else "office_no_thinking"].format(
            level=document["settings"]["thinking"], characters=round(statistics.median(seen)), none=seen.count(0), given=len(seen)))
    if document["settings"].get("skipped"):
        out.append(words["office_skipped_line"].format(names=", ".join(document["settings"]["skipped"])))
    for name, task in total.items():
        if task["failed"]:
            failed = [criterion if task["given"] == 1 else f"{criterion} ({count}/{task['given']})" for criterion, count in task["failed"].items()]
            out.append(words["office_missed"].format(name=name, criteria=", ".join(failed)))
    return out


def table(document: dict, reference: dict | None, words: dict) -> list[str]:
    """Markdown: one line per task, the reference run next to it."""
    mine, theirs = summary(document), summary(reference) if reference else {}
    theirs = {name: task for name, task in theirs.items() if name in mine}  # compare what both were given
    columns = [words["col_task"], words["col_done"], words["col_time"]] + ([words["col_ref"].format(name=words["col_done"])] if theirs else [])
    cell = lambda task: f"{task['done']} / {task['given']}"  # noqa: E731
    out = ["| " + " | ".join(columns) + " |", "|---|" + "---:|" * (len(columns) - 1)]
    for name, task in mine.items():
        row = [name, cell(task), duration(statistics.median(task["seconds"]), words)]
        out.append("| " + " | ".join(row + ([cell(theirs[name]) if name in theirs else ""] if theirs else [])) + " |")
    for name in document["settings"].get("skipped", []):
        out.append("| " + " | ".join([name, words["office_skipped_cell"], ""] + ([""] if theirs else [])) + " |")
    both = lambda total: "**{} / {}**".format(sum(task["done"] for task in total.values()), sum(task["given"] for task in total.values()))  # noqa: E731
    out.append("| " + " | ".join([f"**{words['total']}**", both(mine), ""] + ([both(theirs)] if theirs else [])) + " |")
    return out
