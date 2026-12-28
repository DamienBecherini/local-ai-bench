# context-ramp

*Français : [README.fr.md](README.fr.md)*

How fast is a local AI model when you give it a long document? The speed usually quoted for a
model is measured on a short question. With a long context, two things change: you wait before the
first word, and the model then writes more slowly.

`ramp.py` measures both on your own computer, with the same invented text for everybody, so that
results from different machines can be compared.

- One Python file, standard library only: nothing to install.
- It talks only to the local server you name. Nothing is sent anywhere else.
- The result is a few lines of text to share, with the names of your hardware and the numbers.

## What it measures

For each context size (2,000, 8,000, 30,000 and 60,000 tokens by default):

1. **The wait before the first word**: the time the model needs to read the context.
2. **The writing speed** after that, in tokens per second.
3. **Whether the model found a fact** hidden in the middle of the text (an access code). A fast
   answer that missed it is not worth much.

## Example

```
context-ramp 0.1.0, 2026-12-28
GPU: NVIDIA GeForce RTX 5070 Laptop GPU 8 GB | RAM: 32 GB | CPU: Intel(R) Core(TM) Ultra 9 285H
Model: qwen4-35b-a3b-ud-iq2_xs
2 112 tokens: first word after 3.6 s, then 92.5 tokens/s, hidden fact found
8 017 tokens: first word after 4.8 s, then 95.3 tokens/s, hidden fact found
29 995 tokens: first word after 16.0 s, then 89.2 tokens/s, hidden fact found
60 092 tokens: first word after 30.5 s, then 87.1 tokens/s, hidden fact found
100 305 tokens: first word after 52.3 s, then 73.4 tokens/s, hidden fact found
201 299 tokens: first word after 1 min 46 s, then 67.7 tokens/s, hidden fact found
```

This is my reference run: a laptop with an 8 GB graphics card and 32 GB of RAM, Qwen4-35B-A3B
compressed to 2 bits (`UD-IQ2_XS`), served by PolyStrata `v0.2.20-poly.16` with a context window of
262,144 tokens, Windows 11, 28 December 2026. Raw file: [results/](results/).

On this machine the wait grows steadily, about 50 seconds per 100,000 tokens, and the writing speed
drops by about a quarter between a short question and 200,000 tokens. What happens with 12, 16 or
24 GB of graphics memory is the question this tool was written to answer: I only have 8.

## Use it

You need Python 3.9 or later (I tested with 3.12) and a local model that is already running behind
an OpenAI-compatible address, such as `http://127.0.0.1:8080`.

### With your AI assistant

Give it the text of [docs/prompt-for-your-ai.txt](docs/prompt-for-your-ai.txt). It checks your
computer, downloads the script, runs it and shows you the lines to share, asking before each
download.

### By hand

Windows, in PowerShell:

```powershell
mkdir $HOME\Documents\context-ramp
cd $HOME\Documents\context-ramp
Invoke-WebRequest https://raw.githubusercontent.com/DamienBecherini/context-ramp/main/ramp.py -OutFile ramp.py
python ramp.py --url http://127.0.0.1:8080
```

Linux or macOS:

```bash
mkdir -p ~/context-ramp && cd ~/context-ramp
curl -O https://raw.githubusercontent.com/DamienBecherini/context-ramp/main/ramp.py
python3 ramp.py --url http://127.0.0.1:8080
```

The default run takes between one and two minutes on my laptop. The fans will run: this is normal.
The lines to share are printed at the end and saved in a `ramp-<date>.txt` file, with a `.json` file
that holds the same numbers.

### The long test

```powershell
python ramp.py --url http://127.0.0.1:8080 --steps 100000,200000 --pause 20
```

It needs a model started with a context window above 200,000 tokens (with PolyStrata I use
`--max-context 262144`), takes several minutes and heats the computer: `--pause 20` rests 20 seconds
between two sizes. If a size is larger than the context window of the server, the run stops there
and keeps what was measured.

### Options

| Option | Meaning |
|---|---|
| `--url` | Address of the local server. Default `http://127.0.0.1:8080` |
| `--model` | Model name, when the server offers several. Default: the first one it lists |
| `--steps` | Context sizes to try, in tokens, comma-separated. Default `2000,8000,30000,60000` |
| `--pause` | Seconds of rest between two sizes |
| `--gpu` | Name of your graphics card, when it is not found (the script only knows `nvidia-smi`) |
| `--note` | A short remark added to the result: "on battery", "browser open"... |
| `--lang` | Language of the messages: `en` or `fr`. Default: the language of your system |
| `--output` | Folder for the result files. Default: the current folder |

A server that asks for a key: put it in the environment variable `RAMP_API_KEY`. It is never
written to the result.

## How it measures

- **The same text for everybody.** Invented meeting notes, built by the script from a fixed seed:
  no download, and none of your documents is read. The text and the questions are in English
  whatever the language of the messages.
- **The size is adjusted to your model.** A short first question counts how many characters make a
  token for this model, and warms it up. The sizes then land within about 5% of the target.
  The number shown is the one the server reports.
- **The model cannot reuse a previous reading.** Each question starts with a unique line, so that a
  prefix cache does not hide the reading time.
- **Times are taken by the script**, the same way for every engine: the wait is the delay before the
  first piece of answer, the speed is the number of tokens written after it divided by the time
  they took. The answer is limited to 300 tokens.
- **Thinking is switched off** where the engine knows the `enable_thinking` switch, so that the wait
  is the reading of the context and not a reflection of variable length. Other engines ignore it.

## Limits

- I tested it with one engine, PolyStrata. Any server with a streaming OpenAI chat API should work
  (llama.cpp, Ollama, LM Studio...), but I have not tried them: tell me.
- One question per size. Speeds vary from one run to the next, mostly on the smallest size: I saw
  76 then 92 tokens per second at 2,000 tokens. Run it twice before concluding.
- It measures speed, not the quality of the answers. The hidden fact only shows that the model
  really read the middle of the text.
- Graphics cards are detected through `nvidia-smi` only. For another brand, use `--gpu`.
- What else runs on the computer changes the result: say it with `--note`.

## Share your result

Paste the lines in an issue of this repository, or add the `.json` file to `results/` in a pull
request. The result holds the names of your graphics card and processor, the amount of RAM, the
model name and the numbers: no user name, no file path, no answer of the model.

## Tests

```
python -m unittest discover -s tests
```

They run against a fake server: no model and no graphics card needed.

## Licence

MIT, see [LICENSE](LICENSE). Written by [Damien Becherini](https://damien.becherini.fr/) with the
help of an AI assistant (Claude Code).
