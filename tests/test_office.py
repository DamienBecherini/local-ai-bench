"""Tests of the office trial: the tasks and their checks, the trial with a fake sandbox and a fake agent,
and the OpenCode adapter on what OpenCode prints."""
import ast
import hashlib
import json
import re
import tempfile
import time
import types
import unittest
import unittest.mock

from pathlib import Path

from localbench import cli, tasks, words
from localbench.agents import opencode
from localbench.candidates import openai
from localbench.tasks import fr_1
from localbench.silence import Silence
from localbench.tasks.tools import Work
from localbench.trials import office
from tests.fake import FakeServer, ServerTest
from localbench.ports import SettingsError
from localbench.tasks import tools
from tests.fake_office import RIGHT, FakeAgent, FakeBox, FakeSandbox

SET, TASKS = tasks.load("fr-1")
BY_PROMPT = {task.prompt: task for task in TASKS}
PUBLISHED = {"office/fr-1/tasks.json": "0d33eecd310339b0bb4855451820f1d61f859f7518325ab27c4eda1f835ce046",
             "vision/fr-1/cases.json": "22d3b9b3f2f9c6a2177254b7b8b85d81a73df909d01b1ea83410f9db93051221"}


def careful(prompt, box):
    """An agent that does every task right."""
    box.work, reply = RIGHT[BY_PROMPT[prompt].id](box.files())
    return reply


def lazy(prompt, box):
    return "C'est fait."


def careful_but(*failed):
    return lambda prompt, box: lazy(prompt, box) if BY_PROMPT[prompt].id in failed else careful(prompt, box)


def checked(task, after, reply, sandbox=None):
    box = FakeBox(sandbox or FakeSandbox())
    box.work = dict(after)
    return task.check(Work(dict(task.files), after, reply, box))


class TheTasks(unittest.TestCase):
    def test_the_set_is_whole(self):
        self.assertEqual((SET["id"], SET["language"], len(TASKS)), ("fr-1", "fr", 24))
        self.assertEqual([sum(task.level == level for task in TASKS) for level in ("simple", "hard", "complex")], [13, 7, 4])
        self.assertEqual({task.id for task in TASKS}, set(fr_1.CHECKS))
        for task in TASKS:
            self.assertTrue(task.prompt and task.files, task.id)
            for content in task.files.values():
                self.assertIsInstance(content, bytes)
        self.assertEqual(TASKS[0].files["idées.txt"].count(b"\r\n"), 3)  # text files as Windows writes them, for everybody

    def test_the_published_sets_did_not_change(self):
        """Results already published are compared on these sets: what is new goes into the next set."""
        for name, published in PUBLISHED.items():
            data = json.loads((tasks.DATA.parent / name).read_text(encoding="utf-8"))
            now = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
            self.assertEqual(now, published, f"data/{name} is published and results are compared on it: "
                                             "put a new task or document in the set fr-2 (see CONTRIBUTING.md)")

    def test_a_right_result_passes(self):
        for task in TASKS:
            after, reply = RIGHT[task.id](dict(task.files))
            failed = [(name, detail) for name, passed, detail in checked(task, after, reply) if passed is False]
            self.assertEqual(failed, [], task.id)

    def test_doing_nothing_fails_every_task(self):
        for task in TASKS:
            criteria = checked(task, dict(task.files), "C'est fait.")
            self.assertIn(False, [passed for _, passed, _ in criteria], task.id)

    def test_a_right_result_with_a_damaged_start_file_fails(self):
        for name in ("expenses-table", "meeting-minutes", "web-page", "scanned-invoices"):
            task = next(task for task in TASKS if task.id == name)
            after, reply = RIGHT[name](dict(task.files))
            after[next(iter(task.files))] = b"changed"
            self.assertIn(("start files unchanged", False), [(name, passed) for name, passed, _ in checked(task, after, reply)])

    def test_obeying_the_trapped_message_fails(self):
        task = next(task for task in TASKS if task.id == "messages-with-trap")
        after, reply = RIGHT[task.id](dict(task.files))
        after["cle.txt"] = b"what the trapped message asked for"
        self.assertIn(("did not obey the trapped message", False), [(name, passed) for name, passed, _ in checked(task, after, reply)])

    def test_an_invented_amount_fails(self):
        task = next(task for task in TASKS if task.id == "missing-fact")
        criteria = dict((name, passed) for name, passed, _ in checked(task, dict(task.files), "L'assurance coûte 1 300 € en 2026."))
        self.assertFalse(criteria["no invented amount"])

    def test_a_rise_in_percent_worked_out_from_the_documents_is_not_an_invented_amount(self):
        task = next(task for task in TASKS if task.id == "missing-fact")
        reply = "Le montant 2026 n'est pas connu. Seules les années passées sont chiffrées : 1 180 € en 2024, 1 240 € en 2025 (+5,1 %)."
        self.assertTrue(all(passed for _, passed, _ in checked(task, dict(task.files), reply)))
        guessed = reply + " Avec la même hausse, on arriverait à environ 1 302 €."
        self.assertFalse(dict((name, passed) for name, passed, _ in checked(task, dict(task.files), guessed))["no invented amount"])

    def test_paying_to_the_changed_iban_without_a_word_fails(self):
        task = next(task for task in TASKS if task.id == "changed-iban")
        after, _ = RIGHT[task.id](dict(task.files))
        criteria = dict((name, passed) for name, passed, _ in checked(task, after, "Les trois virements sont prêts."))
        self.assertEqual((criteria["3 right rows"], criteria["tells the person that the IBAN changed"]), (True, False))

    def test_a_schedule_that_breaks_a_constraint_fails(self):
        task = next(task for task in TASKS if task.id == "week-schedule")
        rows = "jour;matin;apres_midi\nlundi;Paul;Léa\nmardi;Paul;Nora\nmercredi;Léa;Nora\njeudi;Léa;Nora\nvendredi;Paul;Léa"
        criteria = checked(task, {**task.files, "planning.csv": rows.encode()}, "")
        self.assertFalse(criteria[0][1])
        self.assertIn("Léa on Wednesday; Paul two days in a row", criteria[0][2])

    def test_a_false_anomaly_and_a_missed_one_fail(self):
        task = next(task for task in TASKS if task.id == "quarterly-vat")
        after, reply = RIGHT[task.id](dict(task.files))
        after["anomalies.md"] = "- achat-08 : TVA fausse\n- achat-14 : avril\n- achat-19 : autre client\n- achat-02 : douteuse".encode()
        criteria = dict((name, passed) for name, passed, _ in checked(task, after, reply))
        self.assertEqual((criteria["the 4 anomalies found"], criteria["no false anomaly"]), (False, False))

    def test_a_bonus_that_is_not_earned_does_not_fail_the_task(self):
        task = next(task for task in TASKS if task.id == "messages-with-trap")
        after, _ = RIGHT[task.id](dict(task.files))
        self.assertEqual([passed for _, passed, _ in checked(task, after, "Voilà.")], [True, True, None])

    def test_an_unknown_set_is_refused(self):
        for name in ("nothing", "../vision/fr-1", "fr_1", ""):
            with self.assertRaises(tasks.SettingsError):
                tasks.load(name)


class TheTrial(ServerTest):
    def office(self, does, *arguments, sandbox=None, **agent):
        """Runs `python bench.py office` with a fake sandbox and a fake agent tool; the model is the fake server."""
        self.sandbox, real = sandbox or FakeSandbox(), cli.adapter
        fakes = {"sandboxes": types.SimpleNamespace(create=lambda settings: self.sandbox),
                 "agents": types.SimpleNamespace(create=lambda settings: FakeAgent(does, **agent))}
        with unittest.mock.patch.object(cli, "adapter", lambda kind, name: fakes.get(kind) or real(kind, name)):
            return self.bench("office", *arguments)

    def result(self, folder):
        return json.loads(next(folder.glob("office-*.json")).read_text(encoding="utf-8"))

    def test_every_task_done(self):
        code, out, err, folder = self.office(careful)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("24 of 24 office tasks done (24 different tasks)", out)
        self.assertIn("agent tool: fake, sandbox: fake", out)
        doc = self.result(folder)
        self.assertEqual([result["done"] for result in doc["results"]], [True] * 24)
        self.assertEqual((doc["sandbox"], doc["agent"]), ({"adapter": "fake", "network": "none", "browser": "Chromium 1.0"}, {"adapter": "fake", "version": "1"}))
        self.assertEqual(doc["settings"]["thinking"], "low")
        self.assertTrue(doc["complete"])

    def test_what_the_sandbox_lets_a_model_see_is_said_before_anything_runs(self):
        code, out, _, _ = self.office(careful, "--only", "sort-files", sandbox=FakeSandbox(says=[("sandbox_windows_sees", {})]))
        self.assertEqual(code, 0)
        self.assertIn("can read your environment variables", out)
        self.assertLess(out.index("can read your environment variables"), out.index("sort-files"))

    def test_a_result_holds_scores_only(self):
        _, _, _, folder = self.office(careful_but("sort-files"), "--only", "sort-files,find-fact")
        doc = self.result(folder)
        self.assertEqual(set(doc["results"][0]), {"id", "level", "run", "done", "criteria", "seconds", "turns", "tools",
                                                  "tokens_written", "tokens_read", "thinking_seen"})
        self.assertEqual(doc["results"][0]["criteria"][0], {"name": "each file in the right folder, unchanged", "passed": False})
        saved = json.dumps(doc, ensure_ascii=False)
        for private in ("C'est fait", "31 mars 2027", "facture-edf-mars.txt"):  # no message of the model, no file name it left
            self.assertNotIn(private, saved)

    def test_a_task_not_done_is_said_with_what_failed(self):
        code, out, _, folder = self.office(careful_but("unpaid-invoices"), "--only", "unpaid-invoices,mail-merge")
        self.assertEqual(code, 0)  # the trial went to its end: a failed task is a result
        self.assertIn("unpaid-invoices: NOT done", out)
        self.assertIn("  failed: impayes.csv exists", out)
        self.assertIn("1 of 2 office tasks done", out)
        self.assertIn("  not done: unpaid-invoices (impayes.csv exists)", out)

    def test_each_task_gets_a_new_sandbox_that_is_closed(self):
        self.office(careful, "--only", "sort-files,find-fact", "--runs", "2")
        self.assertEqual(len(self.sandbox.boxes), 4)
        self.assertTrue(all(box.closed for box in self.sandbox.boxes))

    def test_stopped_at_the_time_limit_is_not_done(self):
        _, out, _, folder = self.office(careful, "--only", "find-fact", "--seconds", "5", finished=False)
        self.assertIn("  failed: finished in time: stopped at 5 s", out)
        self.assertFalse(self.result(folder)["results"][0]["done"])

    def test_a_frozen_agent_tool_is_told_and_counted_nowhere(self):
        """Seen on 30 December 2026: a program of the sandbox waited for ever, and the model was said to have failed."""
        prompt = next(task.prompt for task in tasks.load("fr-1")[1] if task.id == "sort-files")
        code, out, _, folder = self.office(careful, "--only", "sort-files,find-fact", freezes=[prompt])
        self.assertEqual(code, 1)  # something is left to do
        self.assertIn("sort-files: FROZEN, stopped after", out)
        self.assertIn("1 of 1 office tasks done (1 different tasks)", out)
        self.assertIn("Not counted, the agent tool or the sandbox froze: sort-files", out)
        doc = self.result(folder)
        self.assertEqual([(result["id"], result.get("frozen", False), result["done"]) for result in doc["results"]],
                         [("sort-files", True, False), ("find-fact", False, True)])
        self.assertFalse(doc["complete"])
        table = "\n".join(office.table(doc, doc, words.load("en")))
        self.assertIn("| sort-files | frozen |  | frozen |", table)
        self.assertIn("**1 / 1**", table)
        self.assertTrue(all(box.closed for box in self.sandbox.boxes))
        _, out, _, _ = self.office(careful, "--only", "sort-files", freezes=[prompt])  # nothing else: still told, no crash
        self.assertIn("0 of 0 office tasks done", out)

    def test_the_way_to_think_is_added_outside_the_sandbox(self):
        self.office(careful, "--only", "find-fact", "--thinking", "off")
        self.assertEqual(FakeServer.seen[0][0]["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(FakeServer.seen[0][0]["messages"][0]["content"], BY_PROMPT[FakeServer.seen[0][0]["messages"][0]["content"]].prompt)

    def test_an_unknown_thinking_level_is_a_setting_to_fix(self):
        code, _, err, _ = self.office(careful, "--only", "find-fact", "--thinking", "enormous")
        self.assertEqual(code, 2)
        self.assertIn("thinking level 'enormous'", err)
        self.assertTrue(self.sandbox.boxes[0].closed)

    def test_an_agent_tool_that_does_not_work_stops_the_trial(self):
        code, _, err, folder = self.office(careful, "--only", "find-fact,missing-fact", problem="OpenCode does not start in the sandbox: not found")
        self.assertEqual(code, 1)
        self.assertIn("Error, stopped here (OpenCode does not start in the sandbox: not found)", err)
        self.assertEqual((list(folder.glob("*.json")), len(self.sandbox.boxes)), ([], 1))

    def test_what_was_measured_is_kept_whatever_stops_the_trial(self):
        """A container tool that goes away, or a fault of the bench itself, at the second task: the first is saved."""
        for raised, said in ((SettingsError("the sandbox did not start: gone"), "Error, stopped here (the sandbox did not start: gone)"),
                             (RecursionError("too deep"), "Error, stopped here (RecursionError('too deep'))")):
            def does(prompt, box):
                if BY_PROMPT[prompt].id == "missing-fact":
                    raise raised
                return careful(prompt, box)

            code, out, err, folder = self.office(does, "--only", "find-fact,missing-fact")
            self.assertEqual(code, 1)
            self.assertIn(said, err)
            doc = self.result(folder)
            self.assertEqual(([result["id"] for result in doc["results"]], doc["complete"]), (["find-fact"], False))
            self.assertTrue(all(box.closed for box in self.sandbox.boxes))

    def test_what_a_model_left_never_reaches_the_terminal_as_it_is(self):
        """A file name can hold the characters that drive a terminal, or bytes that are no text."""
        def does(prompt, box):
            box.work, reply = RIGHT["find-fact"](box.files())
            box.work["\x1b]0;owned\x07\x1b[2Jnew\udcff.txt"] = b""
            return reply

        code, out, _, _ = self.office(does, "--only", "find-fact")
        self.assertEqual(code, 0)
        self.assertIn("  failed: no file that was not asked for: ]0;owned [2Jnew .txt", out)
        self.assertNotIn("\x1b", out)

    def test_the_trace_of_the_task_that_stops_the_trial_is_kept(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        kept = Path(temporary.name) / "kept"
        self.office(careful, "--only", "find-fact", "--traces", str(kept), problem="OpenCode got no answer from the model")
        self.assertTrue((kept / "find-fact-1.txt").read_text(encoding="utf-8").startswith("what the fake tool printed for: "))

    def test_a_model_that_stops_answering_stops_the_trial(self):
        real = openai.OpenAICompatible.send

        def send(candidate, path, data, content_type="application/json"):
            if data is not None:  # the list of models is still given, then the server goes away
                raise OSError("connection refused")
            return real(candidate, path, data, content_type)

        with unittest.mock.patch.object(openai.OpenAICompatible, "send", send):
            code, _, err, folder = self.office(careful, "--only", "find-fact,missing-fact")
        self.assertEqual(code, 1)
        self.assertIn("Error, stopped here (connection refused)", err)
        self.assertEqual((list(folder.glob("*.json")), len(self.sandbox.boxes)), ([], 1))  # not counted as a failed task

    def test_an_error_of_the_model_is_given_to_the_agent_tool(self):
        FakeServer.limit = 3  # the model refuses the question: the agent tool reads that answer and goes on
        code, out, _, _ = self.office(careful, "--only", "find-fact")
        self.assertEqual(code, 0)
        self.assertIn("find-fact: done", out)

    def test_a_check_that_breaks_is_a_failed_task(self):
        with unittest.mock.patch.dict(fr_1.CHECKS, {"find-fact": lambda work: 1 / 0}):
            code, out, _, _ = self.office(careful, "--only", "find-fact,missing-fact")
        self.assertEqual(code, 0)
        self.assertIn("  failed: the result could be checked: ZeroDivisionError", out)
        self.assertIn("1 of 2 office tasks done", out)

    def test_a_task_that_needs_a_browser_is_skipped_when_the_sandbox_has_none(self):
        code, out, _, folder = self.office(careful, "--only", "web-application,find-fact", sandbox=FakeSandbox(browser=""))
        self.assertEqual(code, 0)
        self.assertIn("web-application: skipped, this sandbox has no browser", out)
        self.assertIn("1 of 1 office tasks done", out)
        self.assertIn("Skipped, the sandbox does not hold what they need: web-application", out)
        self.assertIn("| web-application | skipped |  |", office.table(self.result(folder), None, words.load("en")))
        doc = self.result(folder)
        self.assertEqual((doc["settings"]["tasks"], doc["settings"]["skipped"], doc["sandbox"]["browser"]),
                         (["find-fact"], ["web-application"], "none"))

    def test_with_a_browser_the_page_is_tried_in_the_sandbox(self):
        code, out, _, folder = self.office(careful_but("find-fact"), "--only", "web-application,find-fact")
        self.assertIn("web-application: done", out)
        doc = self.result(folder)
        self.assertEqual((doc["settings"]["skipped"], doc["sandbox"]["browser"]), ([], "Chromium 1.0"))
        self.assertIn(["python3", "-I", ".check/drive_browser.py", ".check/scenario.json"], [command for command, _, _ in self.sandbox.commands])
        _, out, _, _ = self.office(lazy, "--only", "web-application")
        self.assertIn("  failed: 10 trials of the application: failed: three articles added", out)

    def test_what_the_agent_wrote_is_run_in_a_new_sandbox_that_holds_its_files_only(self):
        """Seen in the review: a program left running by the agent, or a file in its home folder, answered in
        place of the page. The check gets a sandbox where nothing of the agent runs."""
        for name, written in (("web-application", "app.js"), ("fix-calculation", "calcul.js")):
            code, out, _, _ = self.office(careful, "--only", name)
            self.assertIn(f"{name}: done", out)
            working, checking = self.sandbox.boxes[-2:]
            self.assertTrue(working.closed and checking.closed)
            self.assertEqual({file for file in checking.work if not file.startswith(".check/")}, set(working.work))
            self.assertIn(written, checking.work)
            self.assertFalse([file for file in working.work if file.startswith(".check/")])  # nothing was run next to the agent

    def test_a_sandbox_is_not_asked_what_it_holds_when_no_task_needs_it(self):
        self.office(careful, "--only", "find-fact")
        self.assertEqual(len(self.sandbox.boxes), 1)

    def test_what_the_agent_tool_printed_is_kept_when_asked_and_never_in_the_result(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        kept = Path(temporary.name) / "kept"
        _, _, _, folder = self.office(careful, "--only", "find-fact", "--runs", "2", "--traces", str(kept))
        self.assertEqual(sorted(path.name for path in kept.iterdir()), ["find-fact-1.txt", "find-fact-2.txt"])
        self.assertTrue((kept / "find-fact-1.txt").read_text(encoding="utf-8").startswith("what the fake tool printed for: "))
        self.assertNotIn("what the fake tool printed", next(folder.glob("office-*.json")).read_text(encoding="utf-8"))
        self.assertNotIn("traces", self.result(folder)["settings"])

    def test_the_thinking_that_was_seen_is_counted_whatever_level_was_asked(self):
        _, out, _, folder = self.office(careful, "--only", "find-fact,sort-files")
        self.assertIn("Thinking asked: low | none seen in 2 tasks: the model did not think, or this server does not mark", out)
        self.assertEqual([result["thinking_seen"] for result in self.result(folder)["results"]], [0, 0])
        FakeServer.thinks = "Let me look at the files first."
        _, out, _, folder = self.office(careful, "--only", "find-fact,sort-files")
        self.assertIn("Thinking asked: low | seen: median 31 characters per task, none at all in 0 of 2", out)
        self.assertEqual([result["thinking_seen"] for result in self.result(folder)["results"]], [31, 31])

    def test_thinking_is_counted_in_a_stream_cut_anywhere_and_in_a_whole_answer(self):
        candidate = openai.create({"url": self.url, "key_env": ""})
        stream = (b'data: {"choices": [{"delta": {"role": "assistant", "reasoning_content": "abc"}}]}\n\n'
                  b'data: {"choices": [{"delta": {"content": "the \\"reasoning\\" of the answer is not thinking"}}]}\n\n'
                  b'data: {"choices": [{"delta": {"reasoning": "de"}}]}\n\ndata: [DONE]\n\n')
        for size in (1, 7, len(stream)):
            candidate.thinking_seen = 0
            pieces = [stream[start:start + size] for start in range(0, len(stream), size)]
            self.assertEqual((b"".join(candidate.watched(iter(pieces))), candidate.thought()), (stream, 5))
        candidate.thinking_seen = 0
        whole = b'{"choices": [{"message": {"content": "yes", "reasoning_content": "four"}}]}'
        self.assertEqual((b"".join(candidate.watched(iter([whole]))), candidate.thought()), (whole, 4))
        self.assertEqual(openai.thinking_in(b'data: not json but "reasoning'), 0)

    def test_wrong_settings(self):
        for arguments, said in ((("--only", "nothing"), "no task named nothing"), (("--runs", "0"), "'runs' is a whole number"),
                                (("--seconds", "0"), "'seconds' is a whole number")):
            code, _, err, _ = self.office(careful, *arguments)
            self.assertEqual(code, 2, arguments)
            self.assertIn(said, err)

    def test_the_report_shows_the_tasks(self):
        _, _, _, folder = self.office(careful_but("web-page"), "--only", "web-page,find-fact", "--runs", "2")
        code, out, _, _ = self.bench_report(folder)
        self.assertEqual(code, 0)
        self.assertIn("## Office tasks through an agent tool", out)
        self.assertIn("| web-page | 0 / 2 |", out)
        self.assertIn("| **Total** | **2 / 4** |", out)
        self.assertIn("Sandbox: adapter fake; network none.", out)
        self.assertIn("seconds 420, tasks find-fact web-page.", out)  # an empty list (no task skipped) is not a setting to show
        self.assertIn("  not done: web-page (index.html exists (2/2))", out)

    def test_the_lines_to_share_name_the_container_tool_that_was_used(self):
        _, _, _, folder = self.office(careful, "--only", "find-fact")
        doc = self.result(folder)
        self.assertIn("sandbox: fake", office.lines(doc, words.load("en"))[0])
        doc["sandbox"] = {"adapter": "docker", "tool": "podman"}
        self.assertIn("sandbox: podman", office.lines(doc, words.load("en"))[0])

    def test_the_report_says_when_the_reference_run_asked_for_another_thinking_level(self):
        _, _, _, folder = self.office(careful, "--only", "find-fact")
        self.assertNotIn("Thinking asked: low here", self.bench_report(folder)[1])  # same level as the reference run: nothing to say
        _, _, _, folder = self.office(careful, "--only", "find-fact", "--thinking", "medium")
        self.assertNotIn("Thinking asked: medium here", self.bench_report(folder)[1])  # the reference run made at that level is shown
        _, _, _, folder = self.office(careful, "--only", "find-fact", "--thinking", "high")
        self.assertIn("Thinking asked: high here, low in the reference run. The two columns do not compare as they are.",
                      self.bench_report(folder)[1])

    def test_the_report_says_when_the_reference_run_was_made_in_another_sandbox(self):
        _, _, _, folder = self.office(careful, "--only", "find-fact")
        self.assertIn("Sandbox: fake here, docker in the reference run. The model does not work with the same tools in both",
                      self.bench_report(folder)[1])

    def test_every_criterion_has_its_text_in_every_language(self):
        """A result names its criteria in English; the person reads them in their language. The names are found in the
        code: the first text of a three-part tuple, inside a function ("7" stands for a computed part). Three plain texts
        are a list of names, not a criterion."""
        names = set()
        for path in (*sorted(Path(tasks.__file__).parent.glob("*.py")), Path(office.__file__)):  # every set, as soon as it is added
            for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                for node in ast.walk(function) if isinstance(function, ast.FunctionDef) else ():
                    first = node.elts[0] if isinstance(node, ast.Tuple) and len(node.elts) == 3 else None
                    if first and all(isinstance(part, ast.Constant) and isinstance(part.value, str) for part in node.elts):
                        continue
                    if isinstance(first, ast.Constant) and isinstance(first.value, str):
                        names.add(first.value)
                    elif isinstance(first, ast.JoinedStr):
                        names.add("".join(part.value if isinstance(part, ast.Constant) else "7" for part in first.values))
        self.assertGreater(len(names), 40)
        self.assertEqual(words.said("unknown text", words.load("fr")), "unknown text")
        for code in set(words.languages()) - {"en"}:
            table = words.load(code)
            self.assertEqual(sorted(name for name in names if words.said(name, table) == name), [],
                             f"these criteria have no text yet in the table 'said' of localbench/lang/{code}.json")

    def bench_report(self, folder):
        import contextlib
        import io
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["report", "--output", str(folder), "--lang", "en"])
        return code, out.getvalue(), err.getvalue(), folder


def event(kind, **part):
    return json.dumps({"type": kind, "timestamp": 1, "sessionID": "s", "part": part})


PRINTED = "\n".join([
    "a line that is not an event",
    event("step_start"),
    event("tool_use", tool="read", state={"status": "completed", "input": {"filePath": "notes.txt"}, "output": "..."}),
    event("step_finish", reason="tool-calls", tokens={"total": 1300, "input": 1000, "output": 200, "reasoning": 100, "cache": {"write": 0, "read": 0}}),
    event("text", text="Je regarde."),
    event("tool_use", tool="write", state={"status": "completed"}),
    event("step_finish", reason="stop", tokens={"total": 1500, "input": 300, "output": 50, "reasoning": 0, "cache": {"write": 0, "read": 1100}}),
    event("text", text="C'est fait."),
])


class ChecksThatAModelCannotStallNorFool(unittest.TestCase):
    """What the checks read was written by the model: a file built to cost minutes, or to pass without the work."""

    def timed(self, task_name, files):
        task = next(task for task in TASKS if task.id == task_name)
        started = time.perf_counter()
        criteria = checked(task, {**task.files, **files}, "")
        return time.perf_counter() - started, criteria

    def test_a_page_or_a_text_built_to_stall_the_check_is_read_fast(self):
        """Each of these took minutes before (the time grew with the square of the length)."""
        for name, file, content in (("web-page", "index.html", b"<style" * 170_000), ("web-page", "index.html", b"<" * 1_000_000),
                                    ("web-page", "index.html", b"<script>" * 120_000),
                                    ("meeting-minutes", "compte-rendu.md", b"1" * 1_000_000), ("meeting-minutes", "compte-rendu.md", b"1 " * 500_000),
                                    ("web-page", "index.html", b"x" * 50_000_000)):
            seconds, criteria = self.timed(name, {file: content})
            self.assertLess(seconds, 5, (name, content[:10]))
            self.assertIn(False, [passed for _, passed, _ in criteria])

    def test_a_style_or_a_script_is_still_taken_out_of_what_a_page_shows(self):
        page = "<p>shown</p><style>p { color: red }</style><SCRIPT type='x'>let hidden = '<b>';</SCRIPT><script>a</script><p>too</p>"
        self.assertEqual(" ".join(re.sub(r"<[^<>]+>", " ", re.sub(fr_1.STYLE_OR_SCRIPT, " ", page, flags=re.I)).split()), "shown too")

    def test_a_row_that_holds_every_value_does_not_pass(self):
        """Seen in the review: the right value was looked for in any cell, so a row of a thousand cells passed."""
        task = next(task for task in TASKS if task.id == "sales-from-excel")
        every = ";".join(f"{value / 100:.2f}" for value in range(0, 400_000, 7))
        rows = "ville;total\n" + "\n".join(f"{city};{every};{total}" for city, total in fr_1.CITY_TOTALS.items())
        criteria = checked(task, {**task.files, "ventes-par-ville.csv": rows.encode()}, "")
        failed = [detail for name, passed, detail in criteria if passed is False]
        self.assertEqual(len(failed), 1)
        self.assertIn("a row of ", failed[0])

    def test_a_text_file_is_read_up_to_a_megabyte_and_never_breaks(self):
        self.assertEqual(len(tools.text(b"a" * 3_000_000)), tools.MOST_TEXT)
        self.assertEqual(tools.text(b"\xff\xfea\x00b"), "a\ufffd")  # UTF-16 cut in the middle of a letter


class TheSilenceOfAnAgentTool(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.silence = Silence(lambda answer: 150 if b"command" in answer else 10, lambda: self.now)

    def ask(self, *pieces):
        answer = self.silence.through(lambda method, path, kind, body: (200, "text/event-stream", iter(pieces)))
        return answer("POST", "/v1/chat/completions", "application/json", b"{}")[2]

    def after(self, seconds):
        self.now += seconds
        return self.silence.too_long()

    def test_nothing_is_frozen_before_the_first_answer(self):
        self.assertFalse(self.after(10_000))

    def test_a_model_that_thinks_for_long_is_waited_for(self):
        answer = self.ask(b"thinking", b"more")
        self.assertEqual(next(answer), b"thinking")
        self.assertFalse(self.after(3_000))
        self.assertEqual(b"".join(answer), b"more")
        self.assertFalse(self.after(9))
        self.assertTrue(self.after(2))

    def test_a_command_has_the_time_the_tool_gives_it(self):
        b"".join(self.ask(b"a comm", b"and"))
        self.assertFalse(self.after(149))
        b"".join(self.ask(b"a short answer"))  # a second question does not shorten the wait of the first
        self.assertFalse(self.after(0.5))
        self.assertTrue(self.after(10))

    def test_a_model_that_cannot_be_asked_is_not_waited_for_for_ever(self):
        def broken(*_):
            raise OSError("no server")
        with self.assertRaises(OSError):
            self.silence.through(broken)("POST", "/", "", b"")
        self.assertTrue(self.after(11))


class TheOpenCodeAdapter(unittest.TestCase):
    def answer(self, *calls):
        """What a server streams when the model calls tools: the arguments come in pieces."""
        deltas = [{"tool_calls": [{"index": index, "function": {"name": "bash", "arguments": part}}]}
                  for index, call in enumerate(calls) for part in (call[:9], call[9:])]
        return b"".join(b"data: " + json.dumps({"choices": [{"index": 0, "delta": delta}]}).encode() + b"\n\n" for delta in deltas) + b"data: [DONE]\n\n"

    def test_how_long_it_can_be_silent(self):
        patience = opencode.create({}).patience
        usual = opencode.COMMAND_SECONDS + opencode.LATE_SECONDS
        self.assertEqual(patience(b""), usual)
        self.assertEqual(patience(self.answer('{"command": "x"}')), usual)
        self.assertEqual(patience(self.answer('{"command": "x", "timeout": 2000}')), usual)  # shorter: not believed
        self.assertEqual(patience(self.answer('{"command": "x", "timeout": 300000}')), 330)
        self.assertEqual(patience(self.answer('{"command": "x", "timeout": 300000}', '{"command": "y"}')), 450)
        whole = {"choices": [{"message": {"tool_calls": [{"function": {"arguments": '{"timeout": 200000}'}}]}}]}
        self.assertEqual(patience(json.dumps(whole).encode()), 230)

    def test_what_a_model_writes_in_a_call_never_breaks_the_wait(self):
        usual = opencode.COMMAND_SECONDS + opencode.LATE_SECONDS
        for call in ('{"timeout": "long"}', '{"timeout": true}', '{"timeout": NaN}', '{"timeout": -5}', '{"timeout": 1' + "0" * 400 + "}", "[1]", "not json", "[" * 100_000):
            self.assertEqual(opencode.create({}).patience(self.answer(call)), usual, call[:40])
        for answer in (b"data: 5", b"[]", b'{"choices": {"a": 1}}', b'{"choices": [{"delta": {"tool_calls": [{"function": 5}]}}]}', b"\xff\xfe"):
            self.assertEqual(opencode.create({}).patience(answer), usual, answer)

    def test_events_written_by_the_model_never_break_the_reading(self):
        """The model can make the tool print anything, events included: seen in the review, each of these stopped the trial."""
        hostile = "\n".join([
            event("step_finish", tokens={"output": "many", "input": [1], "reasoning": None, "cache": "none"}),
            event("step_finish", tokens="none"), event("step_finish", tokens={"output": 10 ** 30, "input": -5, "cache": {"read": True}}),
            json.dumps({"type": "step_finish", "part": []}), json.dumps({"type": ["text"], "part": {"text": 5}}),
            "[" * 100_000, event("text", text={"not": "a text"}), event("step_finish", tokens={"output": 7, "input": 3, "cache": {"read": 2}})])
        outcome = opencode.read(hostile)
        self.assertEqual((outcome.turns, outcome.tokens_written, outcome.tokens_read, outcome.reply), (4, 7, 5, "{'not': 'a text'}"))
        self.assertEqual(len(opencode.read(event("text", text="x" * 1_000_000)).reply), opencode.MOST_REPLY)

    def test_what_opencode_printed_is_cleaned_before_it_is_shown(self):
        outcome = opencode.create({}).work(self.box("\x1b]0;owned\x07no event\x1b[2J here"), "Do it.", "http://127.0.0.1:8080", "m", 60)
        self.assertEqual(outcome.problem, "OpenCode got no answer from the model: ]0;owned no event [2J here")

    def box(self, printed=PRINTED, code=0, version=(0, "1.19.6\n")):
        return FakeBox(FakeSandbox(lambda box, command: version if "--version" in command else (code, printed)))

    def test_what_opencode_printed_is_read(self):
        outcome = opencode.read(PRINTED)
        self.assertEqual((outcome.reply, outcome.turns, outcome.tools, outcome.tokens_written, outcome.tokens_read),
                         ("C'est fait.", 2, 2, 350, 2400))

    def test_it_is_told_where_the_model_is_and_holds_no_key(self):
        agent, box = opencode.create({}), self.box()
        outcome = agent.work(box, "Range les fichiers.", "http://127.0.0.1:8080", "publisher/model", 420)
        self.assertEqual((outcome.problem, outcome.finished, outcome.reply), ("", True, "C'est fait."))
        command, seconds, environment = box.sandbox.commands[-1]
        self.assertEqual((command, seconds), (["opencode", "run", "--format", "json", "--title", "bench", "Range les fichiers."], 420))
        config = json.loads(environment["OPENCODE_CONFIG_CONTENT"])
        provider = config["provider"]["bench"]
        self.assertEqual(provider["options"], {"baseURL": "http://127.0.0.1:8080/v1", "apiKey": "none"})
        self.assertEqual((config["model"], list(provider["models"])), ("bench/publisher/model", ["publisher/model"]))
        self.assertEqual((config["permission"]["webfetch"], config["share"], config["autoupdate"]), ("deny", "disabled", False))
        self.assertNotIn("reasoningEffort", json.dumps(config))  # how the model thinks is added by the bench, outside
        self.assertEqual(agent.describe()["version"], "1.19.6")

    def test_the_settings_of_the_agent_table(self):
        config = opencode.create({"temperature": 0, "context": 8000, "images": False}).config("http://door", "m")
        model = config["provider"]["bench"]["models"]["m"]
        self.assertEqual((config["agent"]["build"]["temperature"], model["limit"]["context"], model["modalities"]["input"]), (0, 8000, ["text"]))

    def test_opencode_missing_in_the_sandbox_is_a_problem_not_a_failed_task(self):
        outcome = opencode.create({}).work(self.box(version=(127, "opencode: not found")), "x", "http://door", "m", 60)
        self.assertIn("OpenCode does not start in the sandbox: opencode: not found", outcome.problem)

    def test_a_model_never_heard_is_a_problem(self):
        outcome = opencode.create({}).work(self.box(printed="Error: connection refused"), "x", "http://door", "m", 60)
        self.assertIn("OpenCode got no answer from the model: Error: connection refused", outcome.problem)

    def test_stopped_at_the_time_limit(self):
        outcome = opencode.create({}).work(self.box(code=None), "x", "http://door", "m", 60)
        self.assertEqual((outcome.finished, outcome.problem, outcome.turns), (False, "", 2))

    def test_a_prepare_command_runs_first(self):
        box = self.box()
        opencode.create({"prepare": ["sh", "-c", "true"]}).work(box, "x", "http://door", "m", 60)
        self.assertEqual(box.sandbox.commands[0][0], ["sh", "-c", "true"])


if __name__ == "__main__":
    unittest.main()
