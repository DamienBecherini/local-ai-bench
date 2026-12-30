"""The command line: python bench.py <trial>, python bench.py report, python bench.py machine."""
from __future__ import annotations

import argparse
import contextlib
import importlib
import json
import sys
import tomllib
from pathlib import Path

from . import awake, config, machine, report, results, trials, watts, words as wording
from .ports import Refused, SettingsError

TRIALS = trials.names()
FOLDERS = {"sandbox": "sandboxes", "agent": "agents"}  # a trial names what it needs (NEEDS); the adapters live here


def adapter(kind: str, name) -> object:
    """The adapter module named in the settings: the file localbench/<kind>/<name>.py, and nothing else."""
    if not isinstance(name, str) or not name.isidentifier():
        raise SettingsError(f"'{name}' is not the name of an adapter (a file of localbench/{kind}/)")
    try:
        module = importlib.import_module(f"{__package__}.{kind}.{name}")
    except ModuleNotFoundError:
        module = None
    if not hasattr(module, "create"):  # absent, or a file of that folder that is no adapter
        raise SettingsError(f"no adapter named '{name}' in localbench/{kind}/")
    return module


def parser() -> argparse.ArgumentParser:
    main = argparse.ArgumentParser(prog="bench.py", description="What can an AI model really do on this computer?")
    commands = main.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--lang", choices=wording.languages(), help="language of the messages (default: the language of the system)")
    common.add_argument("--output", help=f"folder of the result files (default: {config.DEFAULTS['output']})")
    common.add_argument("--config", help=f"settings file (default: {config.DEFAULT_FILE} of the current folder, when it exists)")
    run = argparse.ArgumentParser(add_help=False)
    run.add_argument("--url", help=f"address of the server (default {config.DEFAULTS['candidate']['url']})")
    run.add_argument("--model", help="model name, when the server offers several (default: the first one)")
    run.add_argument("--engine", help='what serves the model, for the result: "llama.cpp b6123, context 65536"')
    run.add_argument("--gpu", help="name of the graphics card, when it is not found or wrong")
    run.add_argument("--note", help='a short remark added to the result: "browser open"...')
    for name in TRIALS:
        module = importlib.import_module(f"{trials.__name__}.{name}")
        summary = (module.__doc__ or "").strip().splitlines()[0]
        command = commands.add_parser(name, parents=[common, run], help=summary + (" (beta: runs only with --beta)" if trials.beta(module) else ""))
        if trials.beta(module):
            command.add_argument("--beta", action="store_true", help="run this trial although it is still in beta: its method is not settled")
        module.arguments(command)
    commands.add_parser("report", parents=[common], help="one page to publish, from the results of the output folder")
    commands.add_parser("machine", parents=[common], help="show what the bench reads on this computer")
    return main


def given(options, trial) -> dict:
    """The command line, in the shape of the settings file."""
    top = {key: value for key, value in (("language", options.lang), ("output", options.output),
                                         ("note", getattr(options, "note", None)), ("gpu", getattr(options, "gpu", None)),
                                         ("beta", getattr(options, "beta", None))) if value}
    candidate = {key: getattr(options, key, None) for key in ("url", "model", "engine")}
    top["candidate"] = {key: value for key, value in candidate.items() if value}
    if trial:
        top[options.command] = trial.settings_from(options)
    return top


def run_trial(name: str, trial, settings: dict, words: dict) -> int:
    place = settings["candidate"]
    candidate = adapter("candidates", place["adapter"]).create(place)
    others = {kind: adapter(FOLDERS[kind], settings[kind].get("adapter")).create(settings[kind]) for kind in getattr(trial, "NEEDS", ())}
    for caution in candidate.cautions():
        print(words.get(caution, caution), file=sys.stderr)
    try:
        model = candidate.model_name()
    except (OSError, Refused, ValueError) as error:
        print(words["no_server"].format(url=place["url"], error=str(error)[:120]), file=sys.stderr)
        return 2
    if not model:
        print(words["no_model"], file=sys.stderr)
        return 2
    print(words["server"].format(url=place["url"].rstrip("/").removesuffix("/v1"), model=results.public_model(model)), flush=True)
    computer = machine.describe(settings["gpu"] or None)  # read before the trial: what was free at the start
    with awake.kept() if settings["awake"] else contextlib.nullcontext(None) as kept:
        if kept is not None:  # None: the person asked the bench not to try
            print(words["awake" if kept else "not_awake"], file=sys.stdout if kept else sys.stderr, flush=True)
        with watts.watched(computer["gpu"]):
            outcome = trial.run(candidate, settings[name], words, lambda text: print(text, flush=True), **others)
    if outcome["problem"]:
        print(outcome["problem"], file=sys.stderr)
    if not outcome["results"]:
        return 1
    doc = results.document(name, computer, {**candidate.describe(), "engine": place["engine"]}, settings["note"], outcome)
    lines = results.header(doc, words) + ([words["beta_result"]] if trials.beta(trial) else []) + trial.lines(doc, words)
    saved = results.save(doc, lines, Path(settings["output"]))
    print("\n" + words["share"] + "\n")
    print("\n".join(lines))
    print("\n" + words["saved"].format(path=saved))
    print(words["next_report"])
    return 0 if outcome["complete"] else 1


def main(arguments: list[str] | None = None) -> int:
    options = parser().parse_args(arguments)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    trial = importlib.import_module(f"{trials.__name__}.{options.command}") if options.command in TRIALS else None
    try:
        settings = config.load(options.config, {options.command: trial.DEFAULTS} if trial else {}, given(options, trial))
    except (OSError, tomllib.TOMLDecodeError, ValueError) as error:
        print(wording.load(options.lang or wording.system_language())["bad_settings"].format(error=error), file=sys.stderr)
        return 2
    if settings["language"] and settings["language"] not in wording.languages():
        error = f"language '{settings['language']}' is not one of: {', '.join(wording.languages())}"
        print(wording.load(wording.system_language())["bad_settings"].format(error=error), file=sys.stderr)
        return 2
    words = wording.load(settings["language"] or wording.system_language())
    if not isinstance(settings["beta"], bool):
        print(words["bad_settings"].format(error=f"beta is true or false, not {settings['beta']!r}"), file=sys.stderr)
        return 2
    if trial and trials.beta(trial) and not settings["beta"]:  # said before anything is sent to the server
        print(words["beta_off"].format(trial=options.command), file=sys.stderr)
        return 2
    if trial:
        file, held = config.read(options.config)
        if file:  # said before anything runs: a file can name a program to run, or where the key goes
            print(words["settings_file"].format(path=wording.printable(file)), flush=True)
            for name, value in config.worth_showing(held):
                print(words["settings_sets"].format(name=name, value=wording.printable(json.dumps(value, ensure_ascii=False))), flush=True)
        try:
            return run_trial(options.command, trial, settings, words)
        except SettingsError as error:  # a setting the trial cannot use: unknown thinking level, altered data file...
            print(words["bad_settings"].format(error=error), file=sys.stderr)
            return 2
    if options.command == "machine":
        print(words["machine_intro"] + "\n")
        print(json.dumps(machine.describe(), indent=1, ensure_ascii=False))
        print("\n" + words["machine_fix"])
        return 0
    path, lines = report.make(Path(settings["output"]), words)
    if not path:
        print(words["no_results"].format(folder=settings["output"]), file=sys.stderr)
        return 1
    print("\n".join(lines))
    print("\n" + words["report_saved"].format(path=path))
    print(words["how_to_share"].format(url=report.ISSUES))
    return 0
