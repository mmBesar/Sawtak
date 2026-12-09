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
> Things will change, break and be rewritten. Nothing here is a finished product yet.

---

## What it is

A pipeline for turning a Linux YouTube video spoken in Egyptian Arabic into:

1. an accurate **Arabic subtitle** file, then a human **audit** step,
2. an accurate **English subtitle** file, then a human **audit** step,
3. an **English audio dub** in a voice cloned from the channel owner's own voice.

Every stage produces a real file you can open, and every stage can be stopped, checked
and resumed. It is built to run on a small ARM board (Orange Pi 6, 16 GB) as an
overnight batch job, and on any other Linux machine.

## Design promises

| Promise | How it is kept |
|---|---|
| **Your internet is precious** | Only `sawtak models fetch` may use the network, and it shows the exact size first and asks. Every other command runs with a network lock on. |
| **Download once, use everywhere** | One shared model store (a plain folder). Point every machine and container at it with `SAWTAK_MODELS`, or copy it with `export`/`import` (no internet). A pinned lock file lets a second machine recognise models it already has. |
| **Never download twice** | Interrupted downloads resume. Models already on disk cost zero network. Duplicate formats (old `.bin`, fp32, ONNX copies) are skipped by pattern. |
| **No licence surprises** | Every model must pass a strict licence gate (see below) *and* match the licence shown on its model page at download time. |
| **Nothing half-installed** | A model only appears in the store after every file was downloaded, size-checked and hashed. |

## Licence policy for models

The channel is monetized, so a model is allowed **only** if its licence is on a short
allowlist: Apache-2.0, MIT, BSD-2/3-Clause, ISC, MPL-2.0, CC0-1.0, CC-BY-4.0, Unlicense.
Non-commercial, custom, "other" and unknown licences are **blocked** until a human reads them.

`models.toml` is the only list of models Sawtak may download. For each entry:

- `license` is what we expect; at download time it is compared with the model page and any
  mismatch blocks the download;
- `verified` is the date a human read the licence (empty = not yet, so the live check decides);
- the licence text and model card are saved next to the weights as proof of what applied
  on the day of download.

This is a safety net, **not legal advice**. Also check YouTube's current rules on
synthetic or altered audio before publishing a dub.

## Status

| Stage | What you get | State |
|---|---|---|
| **0 · Foundation** | `doctor` hardware check, licence-gated model store | 🚧 step 0.1 (this) |
| 1 · Arabic subtitles | `video.ar.srt` via `sawtak transcribe` or the web page | ✅ working |
| 2 · Arabic audit | web editor with video player, term dictionary that learns | ✅ working |
| 3 · Translation | `video.en.srt` | planned |
| 4 · English audit | approved English SRT | planned |
| 5 · Your voice | cloned-voice listening test, chosen TTS | planned |
| 6 · Full dub | finished dubbed MP4 | planned |

Candidate models (all Apache-2.0 or MIT as far as we know; see `models.toml` for the
current verification state): **QwenCleo-ASR** for Egyptian-Arabic speech recognition,
**Qwen3-TTS** for voice cloning, with Whisper and Chatterbox as optional bake-off baselines.
The final choice is made by listening to and reading results on *real channel audio*,
not by leaderboards.

## Quick start

```bash
git clone git@github.com:mmBesar/sawtak.git
cd sawtak
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[hf]'        # the [hf] extra is only needed where models are downloaded

sawtak doctor                 # what can this machine do?  (offline)
sawtak models check           # is every model licence-safe? (offline)
sawtak models plan --stage 1 --files   # what WOULD be downloaded, file by file (no download)
sawtak models fetch --stage 1          # shows the size, asks, then downloads
sawtak models status          # disk use and how much data has been used so far
```

Put the model store on a big disk (an NVMe, or a NAS share) **before** the first fetch:

```bash
export SAWTAK_MODELS=/srv/models/sawtak
```

### Sharing models between machines (no internet)

```bash
sawtak models export /media/usb/sawtak-models   # copy to a USB disk
sawtak models import /media/usb/sawtak-models   # copy in on another machine (verified)
sawtak models verify                            # re-hash everything on disk
```

### Commands

| Command | Network | What it does |
|---|---|---|
| `sawtak doctor [--json]` | no | CPU, RAM, swap, disk, ffmpeg, GPU/compute devices, plain-language findings |
| `sawtak serve [--port 8080]` | no | the web page: upload, live progress, audit editor, dictionary, themes |
| `sawtak transcribe FILE` | no | stage 1 from the terminal: any audio/video in, `FILE.ar.srt` out |
| `sawtak asr-bench AUDIO...` | no | run whisper.cpp and QwenCleo (audio.cpp) on your audio; speed, RAM, word-level differences |
| `sawtak models check` | no | licence gate over the manifest |
| `sawtak models list` | no | manifest models and what is on disk |
| `sawtak models plan [--files]` | **small** | what would be downloaded and how big |
| `sawtak models fetch [--yes] [--max-gb N]` | **yes** | download, verify, pin |
| `sawtak models verify [--quick]` | no | re-check files against their hashes |
| `sawtak models path ID` | no | folder of an installed model |
| `sawtak models status` | no | store location, disk use, data used |
| `sawtak models export/import PATH` | no | copy models between stores |

## Using it (stage 1: Arabic subtitles)

```bash
sawtak serve --search /mnt/data/ai          # then open http://<board-ip>:8080
sawtak transcribe talk.mp4 --search /mnt/data/ai   # or from the terminal
```

Needs `whisper-cli` (whisper.cpp), `ggml-large-v3-turbo.bin` and ffmpeg. The Silero VAD model is
found automatically if it is under a `--search` folder. Settings come from real measurements
on channel audio: timestamps on, VAD on, 8 threads. **No password:** use it on a trusted network.

Your **term dictionary** (`terms.txt`, in `$SAWTAK_HOME`) fixes English words that the engine
spells wrongly. Every change it makes is highlighted in the audit editor and can be undone,
and words you fix by hand are offered as new dictionary rules.

### Choosing models, subtitle look, and your files

- **Models:** Settings → add the folders where your models live (one per line) and press *Scan*. Sawtak only looks, it never copies or downloads. Pick the transcription model, the voice-detection model and (for stage 2) the translation model from dropdowns, each with a licence badge. Unverified or custom licences need one confirm click. From the shell: `sawtak models scan`.
- **Subtitle look in the player:** the *Aa* button sets size, colour, weight, shadow, background and height; it works in fullscreen too (F or double-click). Saved on the server, so every browser agrees.
- **Files:** the *Files* button shows where everything is saved (`$SAWTAK_HOME`, default `~/.local/share/sawtak`), disk use per video, and lets you pin a video, remove its temporary audio, preview or original, or delete it. *Clean up* previews exactly what would go (failed jobs, older than N days, temporary files, originals) before you confirm. Pinned and running jobs are never touched. Optional: delete finished jobs automatically after N days, and copy every finished SRT to a folder of your choice.

## Stage 2: English subtitles

Works on **any Arabic SRT**: a finished stage-1 job, or drop your own `.srt` on the page. Press *Translate to English* on the job (add one line about the video: it helps), or from the shell:

```bash
sawtak translate talk.ar.srt --description "Fedora 44 Workstation review" --search /mnt/data/ai
```

How the quality is built: your **English terms glossary** (button *English terms*: `فيدورا = Fedora`; only entries present in a batch are sent), the video description, three lines of context before each batch (Arabic and our English), small numbered batches with a line-by-line retry, and automatic splitting of long English lines (same *longest subtitle* setting). Lines the model could not produce are flagged for you.

The model is the one you chose in Settings → Models (any GGUF: Gemma, Qwen...), run with `llama-server` that Sawtak starts and stops by itself, or an already-running OpenAI-compatible server (Settings → address). Output: `en.auto.srt` in the job, downloadable from the card. *Status: written and tested with a fake model; not yet measured against your reference translation.*

## The portable folder (recommended)

One folder holds everything the app needs, and one config file (`sawtak.toml`) says where your models and your personal data are. Move the folder, change two paths, reinstall the system: nothing else to fix.

```
Sawtak-portable/
  sawtak         the launcher
  sawtak.toml    the config (paths to models and data, port)
  app/           the program
  engines/       copies of whisper-cli and llama-server that start on THIS machine
  data/          your personal data: jobs, subtitles, settings, dictionary, voice samples
```

```bash
python3 -m sawtak setup /mnt/data/ai/Sawtak-portable --search /mnt/data/ai     # once
/mnt/data/ai/Sawtak-portable/sawtak start       # also: stop, restart, status
/mnt/data/ai/Sawtak-portable/sawtak service install --enable   # start at every boot
```

`setup` tries every `whisper-cli` and `llama-server` it finds and copies only the ones that really start (a build made for a newer system is skipped and the reason is shown). Models are never copied, only their folders are recorded. `--import-data DIR` brings an older data folder along. Personal data never goes into git.

## Comparing speech engines on your own audio

Leaderboards do not know your voice, your accent or your Linux vocabulary. `asr-bench`
runs the engines you already have on the **same** recordings and writes `report.md`:

```bash
sawtak asr-bench sample-21s.wav sample-99s.wav --search /mnt/data/ai --out bench-out
```

- It converts each file to 16 kHz mono first (what the engines expect).
- It measures wall time, CPU time and peak RAM for every run, and estimates the speed
  **without** model loading when you give it a short and a long sample.
- It shows the transcripts side by side and marks each disagreement as `[[ first <> second ]]`.
- Put your corrected text next to the audio as `<audio name>.ref.txt` and it also reports
  word and character error rates. Diacritics, punctuation and alef/ya/ta-marbuta spellings
  are ignored, so the numbers measure real errors.
- Useful switches: `--threads 4,8,12`, `--glossary` (a Linux-terms prompt for Whisper),
  `--audiocpp-backends cpu,vulkan`, `--extra-whisper` and `--extra-audiocpp` for any other flags.

The engines are called as they are; the tool never touches the network.

## Development

```bash
pip install -e '.[dev]'
ruff check . && pytest
```

Tests never touch the internet (a fake download backend is used).

## Licence

[AGPL-3.0-or-later](LICENSE). Models downloaded by Sawtak keep their own licences.


### Putting the models inside the folder

`sawtak setup` can keep your own copy of every model inside `models/` (hard-linked on the same
disk, so no second 6 GB copy):

```bash
./sawtak setup /mnt/data/ai/Sawtak-portable --search /mnt/data/ai \
  --model /mnt/data/ai/whisper/models/ggml-large-v3-turbo.bin \
  --model /mnt/data/ai/llama/models/gemma-4-E4B-it-Q6_K.gguf \
  --model /mnt/data/ai/models/tts/Qwen3-TTS-12Hz-0.6B-Base
```

## Stage 3: the dub in your voice

Open the third stage, upload a clean English recording of your voice (10 to 20 seconds) and type
exactly what you say in it. Point Sawtak to the voice environment (a Python with PyTorch and
`qwen-tts`; Sawtak itself needs none) and the Qwen3-TTS Base model folder, then press **Dub**.
Every English line is spoken in your voice, sped up a little only if it is too long for its slot,
and placed at its subtitle time. You get `dub.en.wav` and, for a video, a copy with the new audio.
Review and edit the English first with **Review and edit the English** in stage 2.

## Learning from your corrections

- When you save an edited subtitle, Sawtak offers the word swaps you made as dictionary rules. Rules already saved are not offered again, and saving one twice does nothing.
- A saved rule that contains Latin names (for example `Btrfs`) also teaches them to Whisper: they go into `vocabulary.txt` in your data folder, and every new transcription starts with the channel vocabulary so it spells those names right. Turn this off in Settings ("Teach Whisper the channel vocabulary") if a transcript ever repeats itself.
