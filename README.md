<p align="center"><img src="mac/Resources/AppIcon.png" width="128" alt="Coherent Turtle icon"></p>

<h1 align="center">Coherent Turtle</h1>

<p align="center">An AI assistant in your Mac's menu bar that runs on your Mac.<br>
Tell it what to do, watch it work, open what it made.</p>

<p align="center"><b><a href="https://github.com/JimmyJimmyJimmy-svg/CoherentTurtle/releases/latest/download/Coherent-Turtle.dmg">Download for Mac</a></b>
&nbsp;·&nbsp; free, Apple silicon, macOS 14 or newer &nbsp;·&nbsp;
<a href="https://turtle.metatron.to/docs">Documentation</a> &nbsp;·&nbsp; <a href="https://turtle.metatron.to">Website</a></p>

<p align="center">
<picture><source media="(prefers-color-scheme: dark)" srcset="https://turtle.metatron.to/shots/panel-feed-dark.png"><img src="https://turtle.metatron.to/shots/panel-feed-light.png" width="300" alt="The Turtle panel: a task box, the task it is working on, the tasks you asked for and recent results"></picture>
&nbsp;
<picture><source media="(prefers-color-scheme: dark)" srcset="https://turtle.metatron.to/shots/live-working-dark.png"><img src="https://turtle.metatron.to/shots/live-working-light.png" width="380" alt="Watch: each step of the task as Turtle does it"></picture>
</p>

## What it does

- **Type a task, press Return.** "Sort the receipts in Downloads into a spending table", "Draft a reply to the
  landlord". It starts now, or next if something is already running. Everything you asked for stays in the list
  with its state, and each result opens with one click.
- **The AI model runs on your Mac.** No account and no model server to install. Setup recommends a model that fits
  your Mac's memory, or uses one already on your Mac (downloaded by LM Studio, Ollama, Jan, GPT4All or from Hugging Face) or a model
  file you choose. If you already run a model in another app such as Unsloth Studio, Turtle can use that instead.
- **See what it is doing.** **Watch** shows every step: files read, what it decided, files written. **Stop Task**
  ends it at any time; **Pause** stops it from starting new tasks until you resume.
- **It stays in its lane.** Turtle works in its own folder and in folders you add in Settings, nothing else. On a
  Mac every task runs inside the system's sandbox, so its commands cannot write anywhere else either.
- **It asks when it needs you.** Questions appear in the panel with their choices, and Turtle tells you with a notification.
- **Pictures** (macOS 26 or later): ask for one in plain words; Turtle makes it with a picture model on your Mac.
- **Updates itself** from version 0.1.1: once a day, or from the **...** menu > Check for Updates.

<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="https://turtle.metatron.to/shots/setup-3-model-dark.png"><img src="https://turtle.metatron.to/shots/setup-3-model-light.png" width="480" alt="Setup: the recommended model for this Mac and the models already found on it"></picture></p>

## Requirements

- A Mac with Apple silicon (M1 or newer)
- macOS 14 (Sonoma) or newer; pictures need macOS 26 or later
- About 300 MB for the app (a 110 MB download), plus the model you choose: 3 to 20 GB depending on your Mac's memory

## Install

1. [Download the disk image](https://github.com/JimmyJimmyJimmy-svg/CoherentTurtle/releases/latest/download/Coherent-Turtle.dmg) and open it.
2. Drag **Coherent Turtle** onto **Applications**.
3. Open it from Applications. The app is not yet registered with Apple, so the first time macOS stops it: click
   **Done** (or **OK**), then **System Settings > Privacy & Security > Open Anyway**, then open the app again. Only once.
4. Choose a model, give your turtle a name if you like, allow notifications. The turtle appears in the menu bar.

The full guide (getting started, models, folders and permissions, troubleshooting) is at
[the Coherent Turtle website](https://turtle.metatron.to/docs).
Every version, with its notes and checksums: [Releases](https://github.com/JimmyJimmyJimmy-svg/CoherentTurtle/releases).

<details><summary>Updating from 0.1.0</summary>

0.1.0 cannot update itself: quit it (**...** in Turtle's panel > Quit), download the new version once and replace
the old copy in Applications. Your Turtle folder and models stay. Later versions arrive by themselves.

</details>

## Linux, WSL and Terminal

Turtle also runs without the app, from Terminal, on Linux, WSL and macOS, with a model server you already run
(llama.cpp, Ollama, vLLM, LM Studio, Unsloth or any server that speaks the OpenAI API):

```bash
curl -fsSL https://github.com/JimmyJimmyJimmy-svg/CoherentTurtle/raw/HEAD/install.sh | bash
```

The installer asks before every change. Details: [docs/TURTLE.md](docs/TURTLE.md).

## Build from source

On a Mac with Apple silicon and a recent Xcode (the release builds run on GitHub's macOS 15 machines, with Xcode 16.4
when it is there):

```bash
git clone https://github.com/JimmyJimmyJimmy-svg/CoherentTurtle.git CoherentTurtle
cd CoherentTurtle
swift test --package-path mac                                  # the app's tests
bash mac/build/build_app.sh                                    # builds "mac/.build/dist/Coherent Turtle.app" (ad-hoc signed)
bash mac/build/make_dmg.sh "mac/.build/dist/Coherent Turtle.app" mac/.build/dist/Coherent-Turtle.dmg   # optional
```

`build_app.sh` downloads the pinned versions of the programs inside the app (Python, the llama.cpp model engine,
OpenCode, jq) and checks each against its recorded checksum. `bash tests/run_all.sh` runs the toolkit's tests on Linux
(no network or keys needed; on a Mac it needs a newer bash and GNU `timeout`, for example from Homebrew). The app's sources are in `mac/`; how it is built, released and updated:
[docs/MAC_APP.md](docs/MAC_APP.md), section "For developers".

## Under the hood

The app is a thin layer over an open toolkit for running teams of AI agents on your own machine; Turtle runs it one
session at a time, and every button runs one of its commands. The toolkit also runs Claude Code, Codex, Gemini CLI,
Antigravity and OpenCode sessions, and the team that maintains Turtle works with it every day. Its guide is written
for developers and uses the toolkit's own terms: [docs/TOOLKIT.md](docs/TOOLKIT.md).

## Licence

Apache License 2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE), [THIRD_PARTY.md](THIRD_PARTY.md)). Models you download have
their own licences; read a model's licence before commercial use of what it makes. Security reports:
[SECURITY.md](SECURITY.md). Contributing: [CONTRIBUTING.md](CONTRIBUTING.md).
