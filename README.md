# local-ai-bench

*Français : [README.fr.md](README.fr.md)*

What can an AI model really do on a given computer? The numbers quoted for a model come from
somebody else's machine, on a short question. This bench measures it on yours, with the same invented
material for everybody, so that results from different computers can be compared.

| Trial | What it tells you | State |
|---|---|---|
| `speed` | How long you wait, and how fast the model writes, when the context grows | ready |
| `vision` | Whether the model reads documents right: amounts, dates, names | ready |
| `office` | Whether it can work as an agent on office files | not published yet |

- Python and its standard library only: nothing to install.
- It talks only to the server you name. Nothing is sent anywhere else: a redirection is not followed,
  and a server on your computer is reached without going through a proxy.
- Invented material only: none of your documents is read.
- One command makes a page to publish, with what is needed to compare: system, graphics card and
  its memory, RAM, processor, model, engine, settings.

Tested on Windows 11 and on Linux (Ubuntu 24.04 under WSL). Written for macOS as well, where I could
not try it: see [Limits](#limits).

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

Each trial takes a few minutes. The fans will run: this is normal. A trial prints a few lines to share
and saves them in the `my-results` folder, with a `.json` file that holds the same numbers.

## The trials

### speed

For each context size (2,000, 8,000, 30,000 and 60,000 tokens by default):

1. **The wait before the first word**: the time the model needs to read the context.
2. **The writing speed** after that, in tokens per second.
3. **Whether the model found a fact** hidden in the middle of the text (an access code). A fast
   answer that missed it is not worth much.

My reference run: a laptop with an 8 GB graphics card and 32 GB of RAM, Qwen4-35B-A3B compressed to
2 bits (`UD-IQ2_XS`), served by PolyStrata `v0.2.20-poly.16` with a context window of 262,144 tokens,
Windows 11, 28 December 2026.

```
2 112 tokens: first word after 3.6 s, then 92.5 tokens/s, hidden fact found
8 017 tokens: first word after 4.8 s, then 95.3 tokens/s, hidden fact found
29 995 tokens: first word after 16.0 s, then 89.2 tokens/s, hidden fact found
60 092 tokens: first word after 30.5 s, then 87.1 tokens/s, hidden fact found
100 305 tokens: first word after 52.3 s, then 73.4 tokens/s, hidden fact found
201 299 tokens: first word after 1 min 46 s, then 67.7 tokens/s, hidden fact found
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

## The report to publish

```powershell
python bench.py report
```

It gathers the most recent result of each trial found in `my-results` into one Markdown page,
`report-<date>.md`:

- the computer: system and its version, graphics card, its memory and its driver, RAM, processor and
  number of threads, Python version;
- the model: its name, what serves it (`--engine`), and whether it runs on this computer;
- for each trial: date, settings, graphics memory in use and RAM free at the start, mains or battery,
  the table of results with my reference run next to it, and your `--note`.

`python bench.py machine` shows what the bench reads on your computer before any trial.

To publish: paste the report in an issue of this repository, or add your `.json` files to
`results/community/` in a pull request. Read it first. It holds hardware names and numbers: no user
name, no computer name, no file path (when your server names the model by the path of its file, only
the file name is kept). What you type in `--engine` and `--note` is written as you typed it. The vision
result also holds the answers of the model, about the invented documents only; the speed result holds
no answer.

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

Everything can also be written in a file: copy [bench.example.toml](bench.example.toml) to
`bench.toml` and keep what you change.

**A server that asks for a key**: put the key in the environment variable `BENCH_API_KEY` (or name
another variable with `key_env`). The key is never written to a result. It is sent to the address you
give and nowhere else; if that address is on another computer and starts with `http://`, the key
travels unencrypted, and the bench tells you so. A `bench.toml` says where your key is sent: write your
own, do not run the bench with one you were given.

**An engine that switches thinking another way.** A trial asks for a thinking level by its name; the
`[candidate.thinking]` table says which fields that level adds to the request. The defaults are the
ones I tried, with PolyStrata only. If your engine ignores them, "without thinking" and "short
thinking" give about the same times: look at it before comparing. Another
engine is a few lines of settings, not a change in the code:

```toml
[candidate.thinking]
off = { reasoning_effort = "none" }
```

## How it is built

Ports and adapters. The trials only know three roles, and never a product:

- the **candidate**: the model that takes the bench. One adapter today, for any server with the OpenAI
  chat API. Another way of talking to a model is one file in `localbench/candidates/`, named in the
  settings;
- the **judge**: a model that grades what a program cannot check. Optional, and used by no trial yet:
  `speed` and `vision` are checked by program only. Every result says who graded it, because two grades
  given by different judges cannot be compared;
- the **agent tool**: what makes the model work on files, for the `office` trial to come.

Details, and how to add an adapter or a trial: [docs/architecture.md](docs/architecture.md).

## Limits

- I tested it with one engine, PolyStrata, and one model. Any server with a streaming OpenAI chat API
  should work (llama.cpp, Ollama, LM Studio...), but I have not tried them: tell me.
- macOS: written without a Mac to try it on. Linux: run under WSL only.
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
- What else runs on the computer changes the result: say it with `--note`.
- "On this computer" in a result means that the address is a local one (`127.0.0.1`, `localhost`). A
  tunnel, or a local program that passes the questions on to a model in the cloud, is not seen: say it
  with `--note`.

## Tests

```
python -m unittest
```

More than 50 tests, against a fake server: no model and no graphics card needed. One of them compares
what the speed trial sends with values frozen from version 0.1.0, which made the reference run.

## Licence

MIT, see [LICENSE](LICENSE). Written by [Damien Becherini](https://damien.becherini.fr/) with the
help of an AI assistant (Claude Code).
