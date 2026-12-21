<div align="center">

# 🎙️ Sawtak — صوتك

**Egyptian-Arabic video → Arabic subtitles → English subtitles → English dub in *your own* voice.**
Local. Offline-first. Commercially-safe models only.

![status](https://img.shields.io/badge/status-heavy%20development-orange)
![licence](https://img.shields.io/badge/licence-AGPL--3.0--or--later-blue)
![models](https://img.shields.io/badge/models-commercial--safe%20only-green)
![python](https://img.shields.io/badge/python-3.11%2B-informational)

</div>

> **Heads-up:** this is a **personal project under heavy development**, made with the
> help of AI ([Claude](https://claude.ai)). It exists to dub one YouTube channel well.
> Things will change, break and be rewritten. Use it as it is, and expect rough edges.

---

## What it does

You give it a video (or audio) of a Linux / tech episode spoken in Egyptian Arabic. It gives you back:

1. **Arabic subtitles** (Whisper), with a built-in editor so you can fix them while watching the video.
2. **English subtitles** (a local LLM through llama.cpp), with a second editor.
3. **An English dub in your own voice** (Qwen3-TTS, cloned from a short sample of you speaking).
4. **One ZIP** with everything: Arabic and English subtitles, the original Arabic audio and the English dub.

Everything runs on your own machine and works offline. It was built and measured on an
**Orange Pi 6 (16 GB, CPU only)**, and should run on any Linux machine.
You can do the whole job from the web page, from a phone too, without the original file on your device.

### What it learns from you

Sawtak gets better with every video, because your corrections are kept for next time:

| What | Where | What it does |
|---|---|---|
| Listening care (beam size) | 5 | How many candidate sentences Whisper weighs. Measured on 2.5 min of a real video against YouTube's captions: 5 gave about 4–5 points fewer wrong words than 1 for about 5% more time (turbo). |
| Lines per subtitle block | 2 | A block holds up to this many lines of *Longest line* characters; the lines are balanced and cut at commas and pauses, and a longer text becomes more blocks. The downloaded SRT and the ZIP are laid out this way; what is stored stays one text per block, so editing is unchanged. |
| How to translate | Whole sentences | **Whole sentences**: the model translates connected passages (cut at real pauses) and Sawtak lays the English back onto the Arabic timing, so no English can slide out of its place. **Line by line** is the older way; a bigger model may move words between lines in it. |
| Slowest speed for a short line | 0.92 | An English line that comes out shorter than its slot is slowed down, at most to this speed (1 = never), so the silence after it shrinks. |
| Start a line early to close silence | 2 s | A silence longer than a natural breath is closed by starting the next line early, at most this many seconds before its original time (0 = every line at its exact time). |
| Keep pauses longer than this exactly | 1.5 s | A pause in the ORIGINAL longer than this (an intro, a jingle, a demo with no talking) is deliberate: the line after it starts on its original time, whatever *Start a line early* says. |
| Continue by itself | Off | Starts the next stage when one ends (1 to 2, or all the way to the dub). It skips your review of the text, and the dub takes hours. Cancel any stage with its Cancel button. |
| **Term dictionary** | `terms.txt` | Fixes words Whisper spells wrongly (`XT4 → EXT4`). When you edit a subtitle, the swaps you made are offered as rules (already-saved ones are not offered again). |
| **Vocabulary** | `vocabulary.txt` | Technical names (Btrfs, systemd, KeePassXC…). Whisper gets them as a starting text, so it spells them right. Names in your saved rules are added automatically. |
| **English glossary** | `glossary.txt` | `فيدورا = Fedora`. Sent to the translator for the terms that appear in the part it is translating. |
| **Spoken forms** | `pronunciation.txt` | How the voice says a written word (`Btrfs → Butter F S`, `EXT4 → E X T four`). Numbers and years are spoken as words. |

Built-in lists ship with the app and grow with updates; yours live in your data folder and win over the built-in ones.

---

## Contents

1. [What you need](#what-you-need)
2. [Set it up (step by step)](#set-it-up-step-by-step)
3. [Using it](#using-it)
4. [Updating](#updating)
5. [Settings worth knowing](#settings-worth-knowing)
6. [How fast is it?](#how-fast-is-it)
7. [Known problems](#known-problems)
8. [Troubleshooting](#troubleshooting)
9. [Models and licences](#models-and-licences)
10. [Other commands](#other-commands)
11. [Development and changelog](#development)

---

## What you need

| Thing | Needed for | Notes |
|---|---|---|
| Linux, Python **3.11+** | everything | The app itself uses only the Python standard library: nothing to `pip install`. |
| `ffmpeg` | everything | `sudo apt install ffmpeg` |
| `whisper-cli` ([whisper.cpp](https://github.com/ggml-org/whisper.cpp)) | stage 1 | A build that starts on your system. |
| A Whisper model | stage 1 | **`ggml-large-v3-turbo-q8_0.bin`** (about 870 MB) is recommended: 2.8× faster than the full-size file with the same text (measured). The full `ggml-large-v3-turbo.bin` also works. |
| A Silero VAD model | stage 1 | `ggml-silero-*.bin`. whisper.cpp ships it as `models/for-tests-silero-*-ggml.bin`; that is the real one. |
| `llama-server` ([llama.cpp](https://github.com/ggml-org/llama.cpp)) | stage 2 | A build that starts on your system. |
| A translation model (GGUF) | stage 2 | Tested with `gemma-4-E4B-it` Q6_K (5.9 GB). Any instruction-tuned GGUF can be chosen in Settings. |
| A voice environment | stage 3 | A Python venv with **PyTorch** and **qwen-tts** (separate from Sawtak, so the app stays light). |
| The Qwen3-TTS model | stage 3 | A folder named like `Qwen3-TTS-12Hz-0.6B-Base`. It must be a **Base** model (it clones your voice); *CustomVoice* models have fixed voices and do not work. Put the 1.7B Base next to it and choose it in the voice settings of Stage 3 (bigger: better sound, slower; every line is spoken again once). |
| A voice sample | stage 3 | A clean English recording of you, 10 to 20 seconds, and the words you say in it (Sawtak writes the words down for you, you only check them). |

## Set it up (step by step)

Sawtak lives in a **portable folder**: the program, copies of the engines that start on this machine,
your models and your data, plus one config file. Move the folder and nothing else needs fixing.

**1. Get the code**

```bash
git clone git@github.com:mmBesar/Sawtak.git
cd Sawtak
```

**2. Build the portable folder (once)**

Point `--search` at the folder tree where your engines and models are. Add each model you want
inside the folder with `--model` (on the same disk it is a hard link, so there is no second copy).

```bash
PYTHONPATH=src python3 -m sawtak setup /path/to/Sawtak-portable --search /path/to/ai \
  --model /path/to/ggml-large-v3-turbo-q8_0.bin \
  --model /path/to/ggml-silero-v6.2.0.bin \
  --model /path/to/gemma-4-E4B-it-Q6_K.gguf \
  --model /path/to/Qwen3-TTS-12Hz-0.6B-Base
```

What `setup` does: it copies the app into `app/`, tries every `whisper-cli` and `llama-server` it finds
and keeps only the ones that really start (it tells you why it skipped the others), puts your models
into `models/` (`speech`, `vad`, `llm`, `tts`), and writes `sawtak.toml`.
A wrong model path is a warning, not a failure. You can run `setup` again at any time to add more models.

**3. Start it**

```bash
cd /path/to/Sawtak-portable
./sawtak start          # also: stop, restart, status
./sawtak status         # shows the address and checks the engines and models
```

Open the address it prints (for example `http://192.168.1.50:8080`). **There is no password:** use it
only on a network you trust. To start at every boot: `./sawtak service install --enable`.

**4. Stage 3 only: the voice environment**

Create a venv with PyTorch and `qwen-tts` anywhere on the machine. Sawtak looks for it by itself
(next to your models and next to the Sawtak folder). If it cannot find it, the voice box in
stage 3 shows a text field for the path to that venv's `python`.

```
Sawtak-portable/
  sawtak         the launcher
  sawtak.toml    the config: paths to models and data, port
  app/           the program
  engines/       copies of whisper-cli and llama-server that start on THIS machine
  models/        your models (hard links, not copies)
  data/          your personal data: jobs, subtitles, settings, dictionaries, voice sample
```

Personal data never goes into git.

## Using it

Open the page. There are three stages, in the tabs at the top.

### Stage 1: Arabic subtitles

1. Drop in a video or audio file (or an `.srt` you already have, to go straight to stage 2).
2. Watch the steps: prepare audio, transcribe, **check for missing speech**, fix terms, write.
   A live timer shows how long it has been running and about how long is left.
3. Press **Open audit**: the video plays on the left, the subtitles are on the right. Click a line to jump to it, edit the
   text, save. The *Aa* button changes the subtitle look; **F** or double-click for fullscreen. Lines marked red look like
   Whisper dropped words: listen to them.
4. **Transcribe again** (on the card) runs stage 1 again from the saved file, so you do not need the original. Your Arabic
   edits are kept as `ar.reviewed.backup.srt`; the English and the dub are left as they are.

**Redo just one line.** Click **🎧** on a line (or on several), then press **Listen again (N)** at the top. Sawtak cuts
that stretch from the saved original and runs Whisper on it again two ways (without the silence filter, and with your
vocabulary as a hint). The results show under the line: click one to use it, or **Keep mine**. Nothing changes until you click.
The 🎧 needs the original file (it is not there if the job was made from an SRT). It waits while another stage is running.

**Subtitle tools** (both editors). Under each line: start and end times (type a number, or **⇤ ⇥** to take the playing
time), **＋** new line after it, **✂** split (at the cursor in the text, and at the playing time if it is inside the line,
otherwise in proportion), **⤵** merge with the next, **▲ ▼** swap the text with the line above or below (the times stay),
**🗑** delete. Under the video: **＋ Line at playhead**, **↶ Undo** (the last 40 changes), and **Shift times…** (every line, or from
the current line down; negative = earlier). A line you re-time moves to its place in time by itself. Empty lines are
dropped when you save.

**Missing speech.** Whisper sometimes skips a spoken line without a sign. The Arabic editor measures how loud the original
is (once, with ffmpeg) and shows an amber box wherever there is sound about as loud as your subtitled speech for 1.5 s or
more with no subtitle: **▶** plays it, **🎧** listens again and offers the text (click to add it as a line), **＋** adds an empty
line to type in, **✕** dismisses it (a jingle or music will often be marked; dismiss those). Lines Whisper itself was unsure of
(average word probability under 0.5, stored at stage 1) are red until you edit them; that limit is a first guess and will be tuned.

**Export and import.** **Download** gives the SRT of the language you are editing (unsaved edits are saved first).
**⬆ Import SRT** replaces that language's lines with a file you made in another subtitle editor (new times, lines, fixes).
UTF-8 and the older Arabic Windows encoding are read, styling tags such as `<i>` are removed (the dub would speak them), and
what was there is kept as `ar.reviewed.backup.srt` / `en.reviewed.backup.srt`. After importing English, press **Dub again**: only the
lines whose words changed are spoken again.

When you save, Sawtak offers the word swaps you made as dictionary rules. Take the ones you want: they apply to every video from then on.

**Timing.** By default each subtitle is timed from its words, not from Whisper's sentence times (Settings, *Subtitle timing*:
"From the words"). Whisper starts a sentence where the previous one ended, so after a jingle or a pause the words would
appear too early; the word times say where each word really is. For this Whisper runs with its silence filter off and
flash attention off (it was not slower on the board in a 40 s test). If your whisper-cli is too old to know `--dtw`, or the
model is not a standard Whisper size, Sawtak uses the classic way by itself. Choose *Classic* in Settings to go back.

**Stages on their own.** You do not need a video for every step. Drop an **Arabic `.srt`** (on any page) and it goes
to stage 2 for translation. Drop an **English `.srt`** and it goes to stage 3, where it is spoken in your voice (a result
is audio only when there is no video). Sawtak tells Arabic from English by the letters. The voice model (Qwen3-TTS) speaks
Chinese, English, Japanese, Korean, German, French, Russian, Portuguese, Spanish and Italian; **it does not speak Arabic**,
so an Arabic dub needs another model (not built yet).

### Stage 2: English subtitles

Press **Translate to English**. Add one line about the video if you like: it helps the translator.
Then press **Review and edit the English**: the same editor, left to right. Lines the model could not
translate cleanly, or that repeat the line before, are red; the **Next line to check** button jumps to the next one and the
card's "N line(s) need your review" opens the editor on the first. Press **↻** on a line, then **Translate again (N)**:
the Arabic under it is translated again with its neighbours as context, and you pick the result or keep yours. Your edits are saved as `en.reviewed.srt`, and the dub uses them first.
**Translate again** replaces the translation; your old English edits are kept as `en.reviewed.backup.srt`.

How the quality is built: your glossary, the video description, a few lines of context before and after each batch,
small numbered batches with a line-by-line retry, a retry that shows the neighbouring lines for fragments, a check that
numbers survive the translation, and automatic splitting of long lines.

### Stage 3: the dub

Upload your voice sample once. Sawtak writes down what you say in it (check the words, fix any mistake), and the
voice box turns "ready". Press **Dub**. Every English sentence is spoken in your voice and placed at its subtitle time
(a long one is sped up a little, 1.3× at most). You get `dub.en.wav` and, for a video, a copy of the video with the new audio (the picture is not
re-encoded). The original sound can stay quietly underneath (a setting).

**Only what changed is spoken again.** Every spoken sentence is remembered by its words and your voice settings.
After you edit the English, **Dub again: changed lines only (N)** speaks just those sentences and rebuilds the audio,
which takes minutes instead of hours. The same button with nothing to speak only rebuilds the audio (use it after
changing the speed limit or the background volume). In the English editor, lines the next dub will speak are marked on the
side, and the **🔊** button on a line speaks it again with the same words (a different take, or after you changed the
pronunciation list); then press **Dub now (N)** at the top. **Dub everything again** forgets all and speaks every line.
A new voice sample, model, precision or temperature changes the voice, so everything is spoken again by itself.

**Cancel a run.** While a stage is running or waiting, its card has a **Cancel this run** button. It stops the program
at once (Whisper, the translator or the voice) and marks the stage "Cancelled by you". A waiting stage is just skipped.
Dub sentences that were already spoken stay remembered, so the next dub does not repeat them. The page keeps your
scroll position while it updates, and the voice and dub settings are in a folded section (open by default only until the voice is ready).

### Run history and benchmark

Every finished stage adds a line to `runs.jsonl` in the data folder: how long it took for how much audio, the settings
and model names that matter, a few numbers about the result, and a short description of the computer. The page shows it in
**Settings → Run history**; in the terminal use `sawtak runs`. Each run is compared with the run before it for the same
stage and says what changed (for example `setting threads: 8 -> 12`) and the change in speed. To test on purpose, give
any short clip (one or two minutes is enough):

```bash
./sawtak bench clip.mp4          # all three stages, then the report; the test job is removed
./sawtak bench clip.mp4 --keep   # keep the test job, to look at the output in the page
```

Change one thing between two runs (a setting, a model) and the report shows what it did. Only numbers and model file
names are stored: never file names, texts or folders.

### Downloading everything

On stage 2 and stage 3 the **Download everything (ZIP)** button gives you, in one file:
`name.ar.srt`, `name.en.srt` (your edited versions if you made any), `name.ar.m4a` (the original Arabic audio) and
`name.en.wav` (the dub). The dubbed video is not in the ZIP because it can be large; it has its own button.

## Updating

After every `git pull` the portable copy must be refreshed, and the app **restarted** (not just started):

```bash
cd /path/to/Sawtak && git pull
PYTHONPATH=src python3 -m sawtak --config /path/to/Sawtak-portable/sawtak.toml setup /path/to/Sawtak-portable --search /path/to/ai
cd /path/to/Sawtak-portable && ./sawtak restart
```

`setup` without `--force` keeps your `sawtak.toml`. Add `--force` only if you want it rewritten.
Jobs and dictionaries are in `data/` and are not touched.

## Settings worth knowing

Everything is an option, with a default that was measured on the Orange Pi 6.

| Setting | Default | What it does |
|---|---|---|
| Speech / VAD / translation model | automatic | The best verified model found (the 8-bit Whisper file wins over the full-size one). Pick another in Settings → Models; unverified licences need one confirm. |
| Threads | 8 | CPU threads for Whisper. On the Orange Pi 6, 12 is about 5% faster than 8. |
| Teach Whisper the channel vocabulary | on | Gives Whisper the vocabulary as a starting text. Turn it off if a transcript ever repeats itself. |
| Longest subtitle | 42 characters | Long lines are split. |
| Voice precision / lines spoken together | float32 / 4 | `bfloat16` and a bigger batch may be faster (not measured yet). |
| Voice steadiness | 0.7 | Lower is a steadier voice and accent, but flatter. |
| One sentence at a time | on | The dub speaks whole sentences instead of one subtitle line at a time. |
| Keep original sound under the dub | 0% | |
| Themes | Catppuccin (4 flavours, any accent), AMOLED, Nile | In the page settings, also Arabic and English UI. |

The *Files* button shows where everything is saved and how much space each video uses, and can pin, trim or delete jobs.

## How fast is it?

One real episode, **15 minutes** of Arabic, on the Orange Pi 6 (CPU only), measured by the page's own timers:

| Stage | Time | Notes |
|---|---|---|
| 1 · Arabic subtitles | **17 min 41 s** | With the 8-bit Whisper file. The full-size file took 48 min 3 s. |
| 2 · English | **28 min 31 s** | Gemma 4 E4B Q6_K on the CPU. |
| 3 · Dub | **119 min 44 s** | About 8× real time (`float32`, batch 4). This is the slow part. |

It is built as an overnight batch job. Faster dubbing is the main open problem.

## Known problems

- **The dub is slow** (above), and the voice sometimes picks up an Indian accent on a word or two.
- **Whisper misspells technical names** and sometimes numbers (`26.10` as `26-21`). The dictionary, the vocabulary and your edits
  fix more with every video; check the red lines and the technical words.
- **Whisper sometimes skips a sentence.** Sawtak now looks for it (the *check for missing speech* step) and listens
  again to that stretch. *This step, Transcribe again, the ZIP download and the fullscreen subtitle fallback are new and are
  tested with fake engines only; they have not run on the board yet.*
- The translator can still make a mistake (it once wrote ZFS where the Arabic said Stratis). Always read the English before dubbing.
- Egyptian Arabic and Linux vocabulary are hard for any speech engine. Nothing here is a finished product.

## Troubleshooting

| Problem | What to do |
|---|---|
| Changes do not show after an update | Run `setup` again and `./sawtak restart` (`start` does nothing if it is already running). |
| `./sawtak: No such file` | The launcher is created by `setup` inside the portable folder, not in the repo. |
| Port 8080 busy | Another Sawtak is running (`fuser -k 8080/tcp`), or set another port in `sawtak.toml`. |
| An engine "does not start here" | It was built for a newer system. Use a build made for your system, or pass `--whisper PATH` / `--llama PATH` to `setup`. |
| The Dub button is grey | Stage 3 voice box: upload the sample, and check what it says is missing (the voice Python, the TTS model). |
| A video is not transcribed again | The original file is gone (trimmed to free space, or the job was made from an SRT). |
| Something fails | The *Log* button on the card, or `data/jobs/<id>/log.txt`. |

## Models and licences

The channel is monetized, so a model is allowed **only** if its licence is on a short allowlist:
Apache-2.0, MIT, BSD-2/3-Clause, ISC, MPL-2.0, CC0-1.0, CC-BY-4.0, Unlicense. Non-commercial, custom and unknown licences are
marked in the model picker and need one confirm click. This is a safety net, **not legal advice**. Also check YouTube's
current rules on synthetic or altered audio before publishing a dub.

Sawtak never downloads anything by itself while it runs. The optional model store (`sawtak models …`, with a
`models.toml` list, size shown and a question before every download, resumable downloads, hashes, and the licence checked
against the model page at download time) is still there for people who want it; the portable folder above is the simpler way.

## Other commands

| Command | What it does |
|---|---|
| `sawtak serve [--port 8080] [--search DIR]` | The web page, without the portable folder. |
| `sawtak bench CLIP` / `sawtak runs` | Run all stages on a short clip and compare with past runs / show the run history. |
| `sawtak transcribe FILE` | Stage 1 from the terminal: `FILE.ar.srt`. |
| `sawtak translate FILE.ar.srt [--description …]` | Stage 2 from the terminal. |
| `sawtak doctor` | CPU, RAM, disk, ffmpeg and plain-language findings (offline). |
| `sawtak asr-bench AUDIO…` | Compare speech engines on your own audio: speed, RAM, word differences. Give it the right answer (`--ref captions.srt`, or YouTube's `.sbv`), a part to test (`--clip 2:00,3:00`), several models (`--whisper-model` repeated) and beam sizes (`--beams 1,5`) and your own vocabulary hint (`--vocab-prompt`): it scores word errors and punctuation. `--rescore FOLDER --ref other.srt` scores an earlier run against a second answer key without running anything again. |
| `sawtak models scan / list / check / fetch / status / export / import` | Model store tools. |
| `sawtak setup / start / stop / restart / status / service` | The portable folder. |

## Development

```bash
pip install -e '.[dev]'
ruff check . && pytest
```

Tests never touch the internet; the engines are replaced by small fake programs. CI runs on native runners in GitHub Actions.
**This README is updated with every change** (the changelog below too).

### Changelog

- **2026-12-21 (new dub defaults)**: *Slowest speed* is now 0.92 (0.85 made some voices sound drunk) and *Start early* is 0.5 s (2 s moved lines too far from the speaker). The timing report also shows the silence left after a piece that was slowed as far as allowed: that piece needs a few more English words.
- **2026-12-21 (dub timing report)**: After every dub, the Dub card has a *Timing report*. It lists each piece that starts more than half a second late or early, that is too long for its slot even at the top speed (with how many English words would fit), or that was slowed so much it may sound drunk, and says where the dub ends compared with the video. It is also saved as `dub/sync.json` and in the job log. To fix a long piece, shorten it in *Review and edit the English* and dub again: only the changed pieces are spoken. If the voice sounds slurred, raise *Slowest speed* (0.92 is gentler than 0.85), and lower *Start early* if you want lines exactly on the speaker.
- **2026-12-21 (voice engine memory)**: The voice engine now writes `MEMORY now X MB, peak Y MB, board free Z MB` to the job log after loading and after every batch. If the system kills it (exit code -9, almost always out of memory on a 16 GB board with the 1.7B model in float32), the red message now says so and names the model, type and batch in use, with what to change: a batch of 1, `bfloat16`, or the smaller model.
- **2026-12-21 (cutting lines at the right spot)**: Stage 1 now uses Whisper's own word times when it cuts a long subtitle: it cuts at the real pauses in the speech, never leaves a line ending on a small word (في، من، على، لكن ...) or with a single word alone, and each piece starts when its first word is spoken. If Whisper's words do not match the text, it falls back to the old proportional cut (the job log says `word times for cutting lines: X of Y subtitles`). Stage 2 (*Whole sentences*) now asks the model to mark with `|` where each Arabic line ends inside its English, and Sawtak cuts the English at those marks (falls back to counting Arabic words when the marks are missing or wrong).
- **2026-12-20 (translation timing)**: New default way to translate, *Whole sentences* (setting *How to translate*; the old way is *Line by line*). A bigger model (Gemma 4 12B) was moving words from one subtitle into the next, so from the middle of a video the English sat several seconds late and the last Arabic line was never translated. Now the model gets whole passages, cut at pauses of 0.7 s or more and never longer than about 40 Arabic words, and never sees a line break. Sawtak then cuts the English into one piece per Arabic line by the number of Arabic words in it, at the nearest comma or full stop, and keeps every Latin name and number (OnlyOffice, 10) inside the line where the Arabic says it. A passage that loses a name or a number is asked again alone, then flagged in the editor. The same name-and-number check now also flags lines in line-by-line mode. The exact question and answer of every call are kept in the job folder as `en.raw.txt`.
- **2026-12-20 (voice model choice)**: The voice settings of Stage 3 now list every Qwen3-TTS Base model found (with its size) and let you choose one, for example the 0.6B or the 1.7B. *Automatic* takes the first by name, which is the 0.6B.
- **2026-12-20 (lost words)**: Fixed a real bug in Stage 2. When the translation model wrapped one subtitle over two lines, the second line had no number and was silently thrown away, so the end of a sentence could vanish (found in a Gemma 4 12B run: 703 characters answered, 582 kept). A line without a number is now joined to the item above it; a blank line ends the item, and a numbered line we did not ask for is still ignored.
- **2026-12-20 (names in the dub)**: Names written as joined words (OnlyOffice, LibreOffice, GitHub, YouTube) are now said as their parts ("Only Office"). Left joined, the voice could swallow the end of the word ("OnlyOf"). OnlyOffice, LibreOffice and iPhone are also in the built-in pronunciation list. Your own `pronunciation.txt` still wins.
- **2026-12-19 (intro fix)**: *Start a line early* wrongly pulled the speech after an intro 2 s early, while the intro was still playing. Pauses in the original longer than *Keep pauses longer than this exactly* (default 1.5 s) are now kept exactly, so speech after an intro, a jingle or a silent demo starts on time. Only silence made by a short English line is closed.
- **2026-12-19 (dub gaps)**: The English dub no longer leaves long silences when a line comes out shorter than the Arabic: short lines are slowed down a little to fill their slot (*Slowest speed for a short line*, default 0.85), and a silence longer than a natural breath is closed by starting the next line early (*Start a line early*, default up to 2 s, never earlier than the line before ends). Both settings can switch it off (1 and 0). To hear it on a finished job, press Dub again with *changed lines only*: every spoken line is remembered, so it only puts them together again, in seconds.
- **2026-12-19 (two lines)**: Subtitle blocks can hold two balanced lines (setting *Lines per subtitle block*, default 2; *Longest line* now means one line, default 42). Stage 1 and 2 split a text into more blocks only when it will not fit in two lines, which also gives the dub longer, more natural sentences. Downloaded SRTs and the ZIP are laid out on balanced lines; stored files and the editor stay one text per block. Already-finished jobs are not re-split.
- **2026-12-19 (beam)**: New setting *Listening care (beam size)*, default **5** (it was whisper's own default before, which I believe is 1). Measured with the bench on the same 2.5 minutes of a real video: wrong words 27.0% → 23.5% with your vocabulary hint, 27.5% → 22.8% without it, for about 5% more time. Not yet measured: whether the vocabulary hint helps or hurts overall (it gives punctuation and English words in English letters, but dropped one spoken English phrase and cut the last word in the test).
- **2026-12-19 (bench 3)**: first real result (2.5 min of a video, scored against YouTube's captions): beam size 5 cut word errors by about 4–5 points for both turbo and the full large-v3 at almost no cost for turbo; the full large-v3 (5-bit file) was not better than turbo and 2.4× slower. `asr-bench` got `--vocab-prompt` (run with your own hint, as Sawtak does) and `--rescore` (score saved transcripts against another answer key). The line-break columns were removed from the report (they compared different things); punctuation per 100 words stays.
- **2026-12-19 (bench 2)**: `asr-bench` reads YouTube's `.sbv` captions directly (the subtitle editor's import does too), prints its progress at once even when run with `nohup … > log`, and finds the whisper program in the portable folder of the `--config` in use.
- **2026-12-19 (bench)**: `sawtak asr-bench` can score against a right answer such as YouTube's captions (`--ref`), test only a part (`--clip`), compare several Whisper models and beam sizes in one run, and report line breaks, commas and stops next to the reference. First step of the transcription-quality work (see the plan: measure, then punctuation and polish with the local LLM, then line splitting).
- **2026-12-19**: **Continue by itself** (Settings, off by default): when stage 1 ends well, stage 2 starts; with the "all stages" choice, stage 3 starts after it too (only if your voice is set up). You can cancel any stage; a cancelled or failed stage never continues, and a stage that already ran is never started again. Measured: the voice model loads in 4–6 s per dub, so a "warm" voice server would save almost nothing and was not built.
- **2026-12-16 (editor)**: Subtitle tools (add, split, merge, delete, swap, re-time, shift, undo). SRT import for Arabic and English from other editors (encoding and tags handled, backup kept). Possible-missing-speech boxes from the loudness of the original, and red marks for lines Whisper was unsure of. Dropping an English SRT goes straight to the dub; an Arabic SRT straight to translation.
- **2026-12-16**: Fixed 🎧 Listen again failing with "bad request: 'hint'" (one of the two ways it listens had no entry in the list of options). A test now runs the whole chain with only the whisper program faked.
- **2026-12-12 (timing)**: Subtitles are timed from Whisper's per-word times (DTW) with the silence filter off. Found on a real video: with the filter on, every word after a jingle was about 4 s early (whisper.cpp reports word times of the audio with the silence cut out), and a sentence began where the one before it ended. New setting *Subtitle timing* (words / classic).
- **2026-12-12**: Cancel button on every running or waiting stage. The page no longer jumps while it updates (it keeps your scroll position and does not redraw when nothing changed). Voice and dub settings are folded.
- **2026-12-11 (later)**: Redo single lines in the editor: 🎧 listen again (Arabic), ↻ translate again (English), results shown under the line to accept. English lines that need a look are now marked, with a **Next line to check** button. New terms: Fedora heard as "في دورة برقم", plus Stratis, glibc, slirp4netns, BoltDB, cgroups, coreutils, uutils, KeePassXC.
- **2026-12-11**: Dub only what changed: every spoken sentence is remembered; "Dub again" speaks the changed lines, 🔊 speaks a line again with the same words, "Dub everything again" starts clean. Run history (Settings, `sawtak runs`) and `sawtak bench CLIP`. Built-in terms now reach an existing terms file (they were not applied before). New terms: SMB, APT, Immutable Mode, openSUSE, KDE, D-Bus, glibc, Stratis. A test keeps personal data out of the repo.
- **2026-12-10**: Transcribe again from the saved file (stage 1). One ZIP with Arabic and English subtitles and audio. Subtitles in the browser's own fullscreen. README rewritten.
- **2026-12-09**: Check for missing speech (Whisper is asked again where a long subtitle has very few words). Translation prompt: digits for numbers, never swap one product for another. More built-in terms and glossary names. Prefer the 8-bit Whisper file (2.8× faster encode, same text). Channel vocabulary for Whisper. Saved dictionary rules are no longer offered twice or duplicated.
- **2026-12-08 and before**: stage 2 (English subtitles, English editor), stage 3 (the dub in your voice, voice sample written down automatically), spoken forms and numbers as words for the voice, whole-sentence dubbing, voice steadiness setting, live timers, tech-aware translation, the portable folder with `sawtak setup`, and a restart that keeps its port.
- **2026-12-05**: first working version: stage 1 (Arabic subtitles), audit editor, term dictionary, model scan.

## Licence

[AGPL-3.0-or-later](LICENSE). Models you use keep their own licences.
