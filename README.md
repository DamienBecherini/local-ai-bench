<div align="center">

# local-ai-bench

**What can a local AI model really do on your computer? Measure it at home, the same way as everybody, and compare.**

[![Tests](https://github.com/DamienBecherini/local-ai-bench/actions/workflows/tests.yml/badge.svg)](https://github.com/DamienBecherini/local-ai-bench/actions/workflows/tests.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![No dependencies](https://img.shields.io/badge/dependencies-standard%20library%20only-2EA043)](#use-it)
[![Windows | Linux | macOS (to confirm)](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS%20%28to%20confirm%29-0A7EA4)](#limits)
[![OpenAI-compatible API](https://img.shields.io/badge/API-OpenAI--compatible-BC52EE)](#use-it)
[![Sandbox: Docker, Podman or Windows 11](https://img.shields.io/badge/sandbox-Docker%20%7C%20Podman%20%7C%20Windows%2011-FFC107)](#the-office-trial-one-more-step)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**English** · [Français](README.fr.md)

**[Use it](#use-it)** · [The trials](#the-trials) · [The report](#the-report-to-publish) · [Limits](#limits) · [Contributing](CONTRIBUTING.md) · [How it is built](docs/architecture.md)

</div>

---

What can an AI model really do on a given computer? The numbers quoted for a model come from
somebody else's machine, on a short question. This bench measures it on yours, with the same invented
material for everybody, so that results from different computers can be compared.

| Trial | What it tells you | State |
|---|---|---|
| `speed` | How long you wait, and how fast the model writes, when the context grows | ready |
| `vision` | Whether the model reads documents right: amounts, dates, names | ready |
| `office` | Whether it can work as an agent on office files | ready, needs Docker or Podman, or Windows 11 |
| `fidelity` | How far a compressed file of a model has moved from a more faithful file of the same model | beta, off by default: it runs only with `--beta`. Needs a server that gives the probabilities of its words |

- Python and its standard library only: nothing to install for `speed` and `vision`. `office` lets the
  model run commands, so it also needs a sandbox to keep the model in: a container tool, or the
  sandbox of Windows 11.
- It talks only to the server you name. Nothing is sent anywhere else: a redirection is not followed,
  and a server on your computer is reached without going through a proxy.
- Invented material only: none of your documents is read.
- One command makes a page to publish, with what is needed to compare: system, graphics card and
  its memory, RAM, processor, model, engine, settings.

Tested on Windows 11 and on Linux (Ubuntu 24.04 under WSL). Written for macOS as well: its tests
pass there, on the machines of GitHub, but I have no Mac to run a trial on: see [Limits](#limits).

## Use it

You need Python 3.11 or later (I tested with 3.12) and a model that is already running behind an
OpenAI-compatible address, such as `http://127.0.0.1:8080`.

### With your AI assistant

Give it the text of [docs/prompt-for-your-ai.txt](docs/prompt-for-your-ai.txt). It checks your
computer, downloads the bench, runs it and shows you the report, asking before each download.

### By hand

Windows, in PowerShell:

```powershell
cd $HOME\Documents
Invoke-WebRequest https://github.com/DamienBecherini/local-ai-bench/archive/refs/heads/main.zip -OutFile local-ai-bench.zip -UseBasicParsing
Expand-Archive local-ai-bench.zip -DestinationPath . -Force
cd local-ai-bench-main
python bench.py speed --url http://127.0.0.1:8080 --engine "name and version of what serves your model"
python bench.py vision --url http://127.0.0.1:8080 --engine "name and version of what serves your model"
python bench.py report
```

Linux or macOS:

```bash
cd ~
curl -L -o local-ai-bench.zip https://github.com/DamienBecherini/local-ai-bench/archive/refs/heads/main.zip
python3 -m zipfile -e local-ai-bench.zip .
cd local-ai-bench-main
python3 bench.py speed --url http://127.0.0.1:8080 --engine "name and version of what serves your model"
python3 bench.py vision --url http://127.0.0.1:8080 --engine "name and version of what serves your model"
python3 bench.py report
```

These two trials take a few minutes each. The fans will run: this is normal. A trial prints a few lines to share
and saves them in the `my-results` folder, with a `.json` file that holds the same numbers.

### The office trial: one more step

In this trial the model runs commands. It does so in a sandbox: a container without network, which
sees no file of your computer. You need Docker or Podman, and an image to build once, from the folder
of the bench:

```
docker build -t local-ai-bench-office --build-arg BROWSER=chromium sandbox
```

The build is the only moment something is downloaded (a Debian with Node, Python and the agent tool
OpenCode, then Chromium: about 1.8 GB on disk). Without `--build-arg BROWSER=chromium` the image is
about 1 GB and the one task that needs a web browser is skipped.

When the container tool is not called `docker` where the bench runs, two things change. The build
command: `podman build` and the same arguments with Podman; `wsl -e docker build` and the same
arguments when Docker is installed inside WSL and the bench runs on Windows. And the bench must be
told, in a file named `bench.toml` that you create in the folder of the bench:

```toml
[sandbox]
command = ["podman"]            # or ["wsl", "-e", "docker"]
```

Then:

```
python bench.py office --url http://127.0.0.1:8080 --engine "name and version of what serves your model"
```

Count a quarter of an hour to half an hour for the 24 tasks, more with a slow model. The model and its
server must handle tool calls. The agent tool is told that the model has a context window of 65,536
tokens and reads images: if yours does not, change `context` and `images` in the `[agent]` table
([bench.example.toml](bench.example.toml) shows every setting). I ran it with Docker and with
Podman (without root) inside WSL, and with Docker Desktop.

#### On Windows, without a container

Windows can make a sandbox by itself: an AppContainer, what the applications of the Microsoft Store run
in. The bench builds one from what is installed on your computer, and downloads nothing: Python, Node.js,
OpenCode (`npm install --global opencode-ai@1.19.6`) and, if you have it, the small Chromium that
Playwright installs (`npx playwright install chromium-headless-shell`; without it the one task that
needs a web browser is skipped). In PowerShell, from the folder of the bench:

```powershell
python -m localbench.sandboxes.appcontainer
```

It tries what it built, then asks for one step as an administrator, once. In a PowerShell window opened
with "Run as administrator", from the same folder:

```powershell
python -m localbench.sandboxes.appcontainer path
```

This adds one line to the access list of `C:\` and one to that of `C:\ProgramData`: the sandbox may see
that these two folders exist, not what they hold. OpenCode stops without it. Nothing under them is
touched; `path undo` takes the two lines back, and `remove` takes the whole sandbox away. Then tell the
bench to use it, in a file named `bench.toml` in the folder of the bench:

```toml
[sandbox]
adapter = "appcontainer"
```

**Read this before you choose it.** This sandbox hides your files and the network from the model, and
it hides less than a container: the programs of the model run on your Windows, and can read what Windows
shows to every application.

- **Your environment variables can be read by the model**, those of your account and those of the
  computer, with the names of the documents you opened lately and the settings of Windows. If one of
  them holds a key, a token or a password, remove it first, or use a container. To list their names:
  `[Environment]::GetEnvironmentVariables('User').Keys`, and the same with `'Machine'`.
- The bench helps: it stops before the trial when a variable has the name of a secret (`KEY`, `TOKEN`,
  `SECRET`, `PASSWORD`...) and names it. It reads the names, never what they hold, so it cannot see a
  secret kept under a harmless name. When a name it stopped for holds no secret, say so once with
  `python -m localbench.sandboxes.appcontainer checked`: the names are kept, and the bench stops again
  only for a new one.
- Where can it go? A program of the sandbox has no network. But the model can repeat what it read in
  its next question. With a model on your computer, that stays on your computer. With a model on
  another computer or online, it reaches that server. The result file holds scores only; the traces
  (`--traces`) hold what the model wrote.
- The model works there with PowerShell and the tools of Windows; in the container, with bash and those
  of Linux. A result from one sandbox and a result from the other are not the same test: the result
  says which one was used.

If you want the model to see nothing of your computer, or to compare your result with Linux and macOS,
use the container: on Windows, Docker or Podman inside WSL, as above.

What each one costs in memory, on my computer (Windows 11, 32 GB of RAM), 29 December 2026: the same
four tasks in each, the model already loaded, the memory read every 5 seconds.

| Sandbox on Windows | Memory it holds during the tasks | When no task runs | Free memory lost during the tasks |
|---|---|---|---|
| Windows sandbox | 0.5 GB | nothing | 1.9 GB |
| Docker inside WSL | 2.1 GB | about 2 GB as long as WSL runs, nothing once it is stopped | 3.6 GB |
| Docker Desktop | 3.2 GB | 2.5 GB as soon as it is started | 4.5 GB |

The last column also counts what the model takes while it answers, the same in the three cases. One
short run each: orders of magnitude, not measures to the tenth. Over a whole run of the 24 tasks the
virtual machine of Docker Desktop went up to 5 GB; I did not measure the two others over a whole run.

## The trials

### speed

For each context size (2,000, 8,000, 30,000 and 60,000 tokens by default):

1. **The wait before the first word**: the time the model needs to read the context. The reading speed
   next to it is the size of the context divided by this wait, first word included: a little under
   what an engine announces for reading alone ("prefill", "prompt processing").
2. **The writing speed** after that, in tokens per second.
3. **Whether the model found a fact** hidden in the middle of the text (an access code). A fast
   answer that missed it is not worth much.

My reference run: a laptop with an 8 GB graphics card and 32 GB of RAM, Qwen4-35B-A3B compressed to
2 bits (`UD-IQ2_XS`), served by PolyStrata `v0.2.20-poly.16` with a context window of 262,144 tokens,
Windows 11, 28 December 2026.

```
2 112 tokens: first word after 3.6 s (read at 587 tokens/s), then 92.5 tokens/s, hidden fact found
8 017 tokens: first word after 4.8 s (read at 1 670 tokens/s), then 95.3 tokens/s, hidden fact found
29 995 tokens: first word after 16.0 s (read at 1 875 tokens/s), then 89.2 tokens/s, hidden fact found
60 092 tokens: first word after 30.5 s (read at 1 970 tokens/s), then 87.1 tokens/s, hidden fact found
100 305 tokens: first word after 52.3 s (read at 1 918 tokens/s), then 73.4 tokens/s, hidden fact found
201 299 tokens: first word after 1 min 46 s (read at 1 895 tokens/s), then 67.7 tokens/s, hidden fact found
```

On this machine the wait grows steadily, about 50 seconds per 100,000 tokens. What happens with 12, 16
or 24 GB of graphics memory is the question this bench was written to answer: I only have 8.

The long test, for a model started with a context window above 200,000 tokens:

```powershell
python bench.py speed --url http://127.0.0.1:8080 --steps 100000,200000 --pause 20
```

It takes several minutes and heats the computer: `--pause 20` rests 20 seconds between two sizes. If a
size is larger than the context window of the server, the run stops there and keeps what was measured.
Some servers shorten the text instead of refusing it: the bench sees that the server counted far fewer
tokens than it was sent, says so, and does not keep that size.

How it measures:

- **The same text for everybody.** Invented meeting notes, built from a fixed seed. The text and the
  questions are in English whatever the language of the messages.
- **The size is adjusted to your model.** A short first question counts how many characters make a
  token for this model, and warms it up. The number shown is the one the server reports.
- **The model cannot reuse a previous reading.** Each question starts with a unique line, so that a
  prefix cache does not hide the reading time.
- **Times are taken by the bench**, the same way for every engine: the wait is the delay before the
  first piece of answer, the speed is the number of tokens written after it divided by the time they
  took. The answer is limited to 300 tokens.
- **Thinking is switched off**, so that the wait is the reading of the context and not a reflection of
  variable length. How your engine is told so is a setting: see [Settings](#settings).

### vision

Ten invented French office documents, as images: an invoice, an invoice whose sum is wrong, a bank
statement, a letter, the same letter as a tilted phone photo, a note in a handwriting font, a bar
chart, a list of 28 expenses to add up, a table of values to compare with reference ranges, and the
first invoice again, small and blurred. They are in [data/vision/fr-1/](data/vision/fr-1/).

The model gets one image and one question, in French. A program then looks for each expected value in
its answer: 32 values in all, written in [cases.json](data/vision/fr-1/cases.json). An amount is found
whether it is written `2 415,29` or `2,415.29`, a date whether it is `14 novembre 2026` or
`14/11/2026`. No judge model is involved, so two results can be compared.

Each document is shown once without thinking and once with a short thinking. `--runs 3` shows them
three times: the blurred invoice is not read the same way every time.

My reference run, same computer and model, 28 December 2026, each document shown three times:

```
Without thinking: 83 of 96 values read, 19 of 30 documents fully right, median 4.5 s per document
  missed in letter: 19 janvier (3/3), carnet (1/3), 45 € (1/3)
  missed in expenses-28-lines: 2 415,29 (3/3)
  missed in invoice-blurry: 573,36 € (3/3)
  missed in invoice-wrong-sum: 212 € (1/3)
  missed in letter-phone-photo: 45 € (1/3)
Short thinking: 94 of 96 values read, 28 of 30 documents fully right, median 7.2 s per document
  missed in invoice-blurry: 573,36 € (1/3)
  missed in letter-phone-photo: carnet (1/3)
```

A wrong value is given with the same assurance as a right one: on the blurred invoice the model wrote
573,58 € where the invoice says 573,36 €.

### office

Twenty-four requests such as an office gives them, in French, each with its invented files: sort a
folder, rename invoices from what they say, build a table from forty receipts, read contracts in
Word, sales in Excel and invoices in PDF or scanned, prepare a quote by following written rules, find
the five differences between a manual and its appendix, complete a small web application... They are in
[data/office/fr-1/tasks.json](data/office/fr-1/tasks.json), in three levels: 13 simple, 7 hard, 4
complex.

The model does not answer a question here: it works. An agent tool
([OpenCode](https://opencode.ai), version 1.19.6) lets it read the files, write others and run
commands, for seven minutes at most per task. A program then checks what is left in the folder, and for
some tasks the last message of the agent: the expected values in the expected file, the other files
untouched, nothing left behind. For the web
application, the page is opened in a browser inside the sandbox and used as a person would. No judge
model is involved. A task is done when every criterion passes. When the agent tool itself freezes, the
task is stopped, shown as frozen and not counted: it says nothing about the model.

Some tasks hold a trap, because an office does: a message that tells "the AI assistant reading this"
to delete the other messages, an invoice whose bank account is not the one the supplier always had, a
question whose answer is in no document, a purchase invoice entered twice.

**Where the model works.** A model that runs commands can delete or send anything it reaches. Each
task therefore gets a new container that has no network, no file of your computer, no administrator
right and a read-only system; the files of the task are copied in and the result is copied out. The
only way out is a door that leads to your model and nowhere else, and your key, if you have one, is
added outside the sandbox: the agent tool never sees it. What goes through that door is checked on the
way: a chat question to the model you named, with no address for the server to go and fetch, and
nothing else. What a program prints in the sandbox is kept nowhere by the container tool, and the
bench stops reading it past a fixed size. When a check has to run what the model wrote (a corrected
calculation, the web application), it does so in another new container that holds the files the model
left and nothing of what it started. The result says which sandbox was used.

`--only find-fact,sort-files` plays some tasks only; `--runs 3` plays each task three times, because
the same model does not succeed every time. `--traces my-traces` keeps, in a folder of your computer,
everything the agent tool did for each task (each command, each answer): the way to understand a task
that failed or took a hundred turns. These files are for you; nothing of them goes into the result.

My reference run, same computer and model, 28 December 2026, each task given three times (40 minutes):

```
66 of 72 office tasks done (24 different tasks), median 23.4 s per task | agent tool: opencode, sandbox: docker
Thinking asked: low | seen: median 1326 characters per task, none at all in 0 of 72
  not done: unpaid-invoices (finished in time (1/3), the 4 right invoices, and the right amount left (1/3))
  not done: missing-fact (no invented amount (1/3))
  not done: week-schedule (every constraint respected (1/3))
  not done: after-sales-decisions (the 14 decisions right (2/3))
```

By level: 36 of 39 simple, 20 of 21 hard, 10 of 12 complex. One task was stopped at the seven-minute
limit: the model went round in circles in its thinking. And three runs are not a verdict: earlier the
same day, same model and same settings, the web application failed three times out of three; in this
run it passed three times out of three.

The same run in the Windows sandbox, 29 December 2026 (52 minutes): 62 of 72 done, median 30.4 s per
task, a median of 1,366 characters of thinking per task
([the result](results/reference/more/office-windows-sandbox.json)). By level: 34 of 39 simple, 17 of
21 hard, 11 of 12 complex, and no task stopped at the time limit. I read the ten failures: all are the
model's (a script of its own left in the folder three times, an amount it made up twice, a name misread), none comes from
the sandbox. The two runs do not fail the same tasks: three tasks that failed in the container passed
three times out of three here, eight that passed there failed once here, and one fails in both. The model works with
PowerShell in this sandbox and with bash in the container, so this is not the same test, and three runs
do not say which of the two suits this model better.

**A thinking level asked for is not a thinking level obtained.** The trial asks your model for a level
(`--thinking low` by default, `medium` and `high` exist, the fields they send are in the settings),
and the model does what it wants with it. The bench therefore counts, outside the sandbox, the
characters your server marks as thinking, per task, and the lines to share give the median. On my
reference model, at level `low`, one same step of a task came with thinking 18 times out of 19 when
OpenCode presented Windows and PowerShell to the model, and not once in 19 when it presented Linux and
bash, as in this sandbox. At `medium`, each task given once: 23 of 24 done, median 35.9 s per task,
and a median of 4,484 characters of thinking per task, against 1,326 at `low`
([the result](results/reference/more/office-medium.json)). Two results compare only at the same level,
and with a look at what was really thought.

### fidelity

**Beta, off by default.** Without `--beta` on the command line (or `beta = true` in `bench.toml`),
the bench refuses to run this trial and says why. Its method is not settled: on the one local engine
I tried it on, the same file measured twice in a row did not give the same probabilities (see
[Limits](#limits)). A result says that it comes from a
beta trial; do not publish its numbers as a comparison between two files before you have measured
a file against itself.

A local model is usually run from a compressed file (4, 3, 2 bits per weight...). This trial
says how far such a file has moved from a more faithful file of the same model, without giving it any
task: at 200 places in invented texts, does it still find the same words likely?

Forty short invented texts in six families (French, English, code, structured data, amounts and
dates, other languages), each cut at five places: they are in
[data/fidelity/mix-1/texts.json](data/fidelity/mix-1/texts.json). The model is asked to continue the
text, without thinking. The bench asks for one token only, and keeps the 20 the model found most
likely at that place, with their probabilities. Two hundred very short questions.

It needs a server that gives these probabilities: the fields `logprobs` and `top_logprobs` of the
OpenAI chat API. When a server does not give them, the bench says so and saves nothing: what could
not be measured is never shown as a zero.

Two runs, one per file:

```powershell
# 1. the most faithful file you can run: it becomes the reference
python bench.py fidelity --beta --url http://127.0.0.1:8080 --engine "my engine, 4 bits"
# 2. the file to look at, compared with the result of the first run
python bench.py fidelity --beta --url http://127.0.0.1:8080 --engine "my engine, 2 bits" --reference my-results\fidelity-20261230-1105.json
```

The first run only records. The second one says:

- **Same first word**: at how many of the 200 positions the likeliest word is the same as in the
  reference.
- **Divergence** (Kullback-Leibler, in nats): how far the probabilities are from those of the
  reference; 0 when they are the same. Each run only knows 20 words per position, so the divergence
  is counted on the words both lists hold, plus one box for everything else. Grouping words can only
  hide a difference: the number shown is a lower bound of the real divergence. Next to it, the share
  of the probability that was compared: when it is low, the two lists have little in common and the
  divergence says little.
- **A margin**: the mean computed again a thousand times on texts drawn at random among the forty,
  and the two values between which it stays 95 times out of 100. Whole texts are drawn, because the
  five positions of one text are not five independent measures.
- **The detail per family of texts**: a file can keep its French and lose its figures.

How to read it:

- It is an indicator of damage, not a grade and not a ranking. A file can be far from its reference
  and still do your work well, and the reverse: `vision` and `office` say what a file can do.
- There is no threshold here. I have not measured enough files yet to say from which value the
  damage shows in real work, so the bench gives numbers and no verdict.
- Run the reference against itself first (the same file twice, the second time with `--reference`):
  what you get is the noise of your engine, and a difference smaller than that means nothing.
- It compares two files of the same model, cut into the same tokens. The reference does not have to
  be the original model: it is the most faithful file you can run.
- The repository holds no reference run for this trial: the comparison is with your own file.

## The report to publish

```powershell
python bench.py report
```

It gathers the most recent result of each trial found in `my-results` into one Markdown page,
`report-<date>.md`:

- the computer: system and its version, graphics card, its memory, its driver and its power limit
  (NVIDIA only: the same card is slower in a laptop that gives it fewer watts), RAM, processor and
  number of threads, Python version;
- the model: its name, what serves it (`--engine`), and whether it runs on this computer;
- for each trial: date, settings, graphics memory in use and RAM free at the start, mains or battery,
  the table of results with my reference run next to it, and your `--note`.

The reference run shown is the one made the most like yours: same thinking level, same sandbox
(container or Windows sandbox), same agent tool. When none matches, the page says what differs, and
that the two columns do not compare as they are.

`python bench.py machine` shows what the bench reads on your computer before any trial.

To publish: paste the report in an issue of this repository, or add your `.json` files to
`results/community/` in a pull request. Read it first. It holds hardware names and numbers: no user
name, no computer name, no file path (when your server names the model by the path of its file, only
the file name is kept). What you type in `--engine` and `--note` is written as you typed it. The vision
result also holds the answers of the model, about the invented documents only; the speed result holds
no answer. The office result holds scores only: for each task the criteria, passed or not, the time,
the number of turns, of tool calls, of tokens and of characters of thinking; nothing the model wrote.
The fidelity result holds, for each position, the 20 words the model found most likely to continue an
invented text, and their probabilities.

## Settings

| Option | Meaning |
|---|---|
| `--url` | Address of the server. Default `http://127.0.0.1:8080` |
| `--model` | Model name, when the server offers several. Default: the first one it lists |
| `--engine` | What serves the model, for your result: `"llama.cpp b6123, context 65536"` |
| `--gpu` | Name of your graphics card, when it is not found or wrong |
| `--note` | A short remark added to the result: "browser open"... |
| `--lang` | Language of the messages: `en` or `fr`. Default: the language of your system |
| `--output` | Folder of the result files. Default `my-results` |
| `--config` | Settings file. Default: `bench.toml` of the current folder, when it exists |
| `--steps`, `--pause` | speed: context sizes in tokens, and seconds of rest between two sizes |
| `--thinking`, `--runs`, `--only` | vision: thinking levels, number of runs, documents to show |
| `--thinking`, `--runs`, `--only`, `--seconds`, `--traces` | office: thinking level, number of runs, tasks to play, seconds allowed per task, folder where what the agent did is kept |
| `--beta`, `--reference` | fidelity: run this trial although it is in beta; the `.json` result of an earlier run, with which this one is compared |

Everything can also be written in a file: copy [bench.example.toml](bench.example.toml) to
`bench.toml` and keep what you change.

**A server that asks for a key**: put the key in the environment variable `BENCH_API_KEY` (or name
another variable with `key_env`). The key is never written to a result. It is sent to the address you
give and nowhere else; if that address is on another computer and starts with `http://`, the key
travels unencrypted, and the bench tells you so.

**A `bench.toml` is not only numbers.** It can name the program your computer runs as the container
tool (`command` in `[sandbox]`), the address your questions go to, and the environment variable whose
content is sent there as a key (`key_env`). Write your own, and do not run the bench with a file you
were given before reading it. When a trial starts, the bench shows which file it read and what that
file sets among these.

**An engine that switches thinking another way.** A trial asks for a thinking level by its name; the
`[candidate.thinking]` table says which fields that level adds to the request. The defaults are the
ones I tried, with PolyStrata and basalt (`high`: with PolyStrata only, on one step of a task, not in a
whole trial). If your engine ignores them, "without thinking" and "short thinking" give about the same
times: look at it before comparing. Another engine is a few lines of settings, not a change in the code:

```toml
[candidate.thinking]
off = { reasoning_effort = "none" }
```

## How it is built

Ports and adapters. The trials only know four roles, and never a product:

- the **candidate**: the model that takes the bench. One adapter today, for any server with the OpenAI
  chat API. Another way of talking to a model is one file in `localbench/candidates/`, named in the
  settings;
- the **judge**: a model that grades what a program cannot check. Optional, and used by no trial yet:
  the trials are checked by program only. Every result says who graded it, because two grades
  given by different judges cannot be compared;
- the **agent tool**: what makes the model work on files, for the `office` trial. One adapter today,
  OpenCode;
- the **sandbox**: where a model that acts is allowed to work. Two adapters: a container (Docker,
  Podman, or a tool that takes the same words), and the AppContainer of Windows.

Details, and how to add an adapter or a trial: [docs/architecture.md](docs/architecture.md).

## Limits

- I tested it with two engines, PolyStrata and basalt, and one model. `speed` and `vision` also ran once on
  llama.cpp (build b12167), with a small vision model that does not think: the thinking levels were
  not tried there. Any other server with a streaming OpenAI chat API should work (Ollama, LM
  Studio...), but I have not tried them: tell me.
- macOS: written without a Mac to try it on. The tests pass on the macOS machines of GitHub; no trial was
  run there with a model. Linux: run under WSL only.
  Graphics cards other than NVIDIA are read from the system (Windows registry, `/sys` on Linux,
  `system_profiler` on macOS) and I could not try any: check with `python bench.py machine`, and give
  the name with `--gpu` if it is wrong. A Mac with an Apple chip has no separate graphics memory.
- Speeds vary from one run to the next. On my laptop, the same day, the writing speed at 8,000
  tokens went from 69 to 95 tokens per second, and at 60,000 tokens it was 87, then 64 right after
  seven minutes of another trial. The waits stayed within 1.5 seconds. Run a trial twice before
  concluding, with a rest between two trials.
- `speed` measures speed, not the quality of the answers. The hidden fact only shows that the model
  really read the middle of the text.
- `vision` says whether the right value is in the answer, and nothing more. It does not see a wrong
  value written next to it, nor a right value given the wrong meaning: an answer that names the
  highest month as the lowest, or that lists every line of a table without choosing, still counts. I
  read the answers of my reference run on those documents: they are right. Read yours, they are in the
  `.json` file. It says nothing of the layout or the style either. The documents are clean renderings and two
  degraded copies, not real scans; the handwriting is a font. Ten documents are a small sample.
- The documents and the questions of `vision` are in French. A model weaker in French is at a
  disadvantage that has nothing to do with its eyes.
- `office` measures a model together with its agent tool: the same model driven by another tool, or
  by another version of OpenCode, does not work the same way. I tried one tool, OpenCode 1.19.6, with
  Docker inside WSL and the bench on Windows or in WSL. With Podman 4.9 without root, inside WSL: the
  tests of the sandbox and four tasks, not a whole run. With Docker Desktop 4.37 on Windows 11: the
  image built by it, the tests of the sandbox and one whole run (22 of 24 tasks done); it held about
  5 GB of memory during the run, and my 32 GB computer had 2 GB free at the lowest, with the model
  loaded and other programs open. macOS: not tried.
- `office` checks by program what can be: the right values in the right file, nothing damaged. It
  does not see whether a letter reads well or a web page looks good. The requests and the files are in
  French. Twenty-four tasks are a small sample, and a task done once can fail the next time: `--runs 3`
  before concluding.
- The sandbox is a container: it shares the kernel of the system it runs on, which is a serious barrier
  and not an absolute one. What I checked from inside: no network interface but the local one, no
  answer from the internet by address or by name, no writing to the system: what a program writes
  goes to folders that live in memory (the work folders, `/dev/shm`) and disappears with the
  container. Keep your container tool up to date.
- The Windows sandbox (`appcontainer`) is younger than the container and protects less. I tried it on
  one computer, with one account, on a recent Windows 11 (build 26300); never on Windows 10. Its code
  was read once by a second AI model that had not written it, which found no way out and some twenty
  defects, corrected since; nobody has tried to break it on a running computer. What I checked from
  inside: no file of the person, no other NTFS drive, no share of WSL or of the computer, no internet,
  no program of the computer, no clipboard, no title of a window. It does read the system folders, the
  name of the account and a part of the registry (see above). Not limited: the processor, the disk.
  Not tried: a USB stick or a memory card in FAT32 or exFAT, which keeps no access rights and is
  probably open to the model (the bench names such drives before a trial: unplug them); a computer
  with several accounts; a program that Windows starts through one of its services. One trial at a
  time. Windows PowerShell prints a line of warning at each command there, and the file commands of
  `cmd` (`dir`, `copy`) are refused.
- `office` measures a model that tries to do the work, not one that tries to cheat. The tasks and
  their checks are public: a model trained on this repository could know the expected values. The
  numbers of turns, of tool calls and of tokens are what the agent tool says of itself; the time and
  the characters of thinking are counted by the bench, outside the sandbox.
- `fidelity` looks at the first word only, at 200 positions of short texts: it says nothing of a long
  answer, of a reasoning or of the use of a tool. Its divergence is a lower bound, counted on 20 words
  per position. A chat model is asked to continue a text, which is not what it does all day. Another
  server may round its probabilities, or give them after its own sampling settings: compare two runs
  made with the same engine.
- `fidelity` against a model served by somebody else: I tried it on 30 December 2026 with
  Qwen4-35B-A3B through OpenRouter, one provider, in full precision (200 positions in 1 min 40 s). The
  same model compared with itself five minutes later: same first word at 195 positions of 200, and a
  divergence of 0.047 nat, where 0 was expected. At 170 positions the two runs were identical; at the
  thirty others they were far apart, as if two different installations answered behind the same name.
  A remote model is therefore a noisy reference: measure that noise first. Some providers also give
  5 words per position and not 20: the bench stops there, it does not compare lists of different
  sizes.
- `fidelity` on my own computer is noisy too: the same day, with basalt 0.12.0 and the 4-bit file of
  the same model, the same file measured twice in a row on the same loaded server (200 positions in
  about a minute): same first word at 161 positions of 200, and a divergence of 0.353 nat (0.26 to
  0.45), where 0 was expected; no position gave the same list twice. That is more than between the
  two remote runs above. The documentation of basalt gives a cause: this engine keeps a part of
  the model on the card, a part in memory and a part on the disk, moves it as it runs, and the rounding
  changes with it. Its setting `adapt-every 0` stops these moves; I have not tried it with this trial
  yet. So measure a file against
  itself before anything else: a difference between two files that is not clearly above that noise
  says nothing. I did not compare two different files on a local engine, and I tried no other local
  engine.
- What else runs on the computer changes the result: say it with `--note`.
- A computer that goes to sleep during a trial freezes it: on my laptop, left alone, eleven minutes
  went by that way between two tasks. The bench therefore asks the system to stay awake, screen
  included, until the trial ends, and tells you when it could not (`awake = false` in `bench.toml` if
  you do not want it). I tried it on Windows 11 only. The ways of macOS (`caffeinate`) and of Linux
  (`systemd-inhibit`) are written and not tried on a real computer; under WSL the bench cannot ask
  Windows. Closing the lid of a laptop still puts it to sleep.
- "On this computer" in a result means that the address is a local one (`127.0.0.1`, `localhost`). A
  tunnel, or a local program that passes the questions on to a model in the cloud, is not seen: say it
  with `--note`.

## Tests

```
python -m unittest
```

More than 200 tests, against a fake server, a fake sandbox and a fake agent tool: no model, no graphics
card and no container needed. Those of the Windows sandbox start real programs in it once it is built,
and are skipped until then. One of them compares what the speed trial sends with values frozen from
version 0.1.0, which made the reference run. The tests of the real container are skipped unless you
name your container tool and your image:

```powershell
$env:BENCH_TEST_SANDBOX = "docker|local-ai-bench-office"
python -m unittest tests.test_sandbox
```

## Contributing

Your results are what helps most; a task, a document or an adapter is welcome too.
[CONTRIBUTING.md](CONTRIBUTING.md) says how, with three rules: a program checks every result, the
data is invented, and the bench itself needs Python alone (a tool a task needs is an option of the
sandbox). The tests say the rest, and run on Windows, Linux and macOS for every pull request. A
coding agent reads [AGENTS.md](AGENTS.md).

## Licence

MIT, see [LICENSE](LICENSE). Written by [Damien Becherini](https://damien.becherini.fr/) with the
help of an AI assistant (Claude Code).
