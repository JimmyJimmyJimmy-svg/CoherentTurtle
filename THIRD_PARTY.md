# Third-party software

Bundled (shipped in this repository, for the web console in `core/serve/console/`; nothing is fetched from a CDN):

| Component | Files | Licence |
|---|---|---|
| Preact 10.29.2 | `core/serve/console/vendor/preact.min.js` | MIT, Copyright (c) 2015-present Jason Miller; text in `vendor/preact.LICENSE.txt` |
| Space Grotesk (latin, 300/400/500; via Fontsource 5.3.1) | `core/serve/console/fonts/space-grotesk-*.woff2` | SIL Open Font License 1.1, Copyright 2020 The Space Grotesk Project Authors; text in `fonts/OFL-SpaceGrotesk.txt` |
| IBM Plex Mono (latin, 400/500; via Fontsource 5.3.2) | `core/serve/console/fonts/ibm-plex-mono-*.woff2` | SIL Open Font License 1.1, Copyright 2017 IBM Corp.; text in `fonts/OFL-IBMPlexMono.txt` |

Everything else in the toolkit is bash and Python standard library only, plus Node.js scripts for the optional
browser module.

You install these yourself, under their own licences and terms, and only the ones you use:

| Tool | Used for | Licence and terms |
|---|---|---|
| Claude Code (`claude`) | claude pipe | Anthropic |
| Codex CLI (`codex`) | codex pipe | OpenAI (Apache-2.0 CLI; service terms apply) |
| Gemini CLI (`gemini`) | gemini pipe | Google (Apache-2.0 CLI; service terms apply) |
| Antigravity CLI (`agy`) | antigravity pipe | Google |
| OpenCode (`opencode`) | open pipe | MIT |
| llama.cpp (`llama-server`) | optional local model for the open pipe | MIT |
| cloudflared | cloudflare-tunnel integration | Apache-2.0 |
| stripe-mock | optional offline Stripe smoke | MIT |
| Node.js + npm | browser module | MIT (Node.js); Artistic-2.0 (npm) |
| playwright-core (npm, pinned in `integrations/browser/package.json`) | browser module | Apache-2.0 (Microsoft) |
| Chromium (downloaded by Playwright's installer) | browser module | BSD-3-Clause and bundled third-party licences (The Chromium Authors) |
| Python, standalone build (python-build-standalone, downloaded by `install.sh` into `.tools/` on a Mac without Python 3.8+; pinned in `lib/install/tools.lock`) | runs the toolkit | PSF-2.0 (CPython) and bundled third-party licences (Astral) |
| llama.cpp `llama-server` release build b12815 (downloaded by `organism model` into `~/.local/share/seedling/engines/`; pinned by sha256 in `lib/install/engines.lock`) | the turtle's own model engine for GGUF models (Metal on Apple silicon) | MIT |
| mlx-lm 0.32.2 and mlx 0.32.5 with their Python packages (downloaded by `organism model` on Apple silicon only when a safetensors model is used; pinned by hash in `lib/install/mlx.lock`) | model engine for safetensors models | mlx, mlx-lm, mlx-metal: MIT; transformers, huggingface-hub, hf-xet, kernels, sentencepiece, packaging: Apache-2.0; numpy: BSD-3-Clause and others; tokenizers, safetensors: Apache-2.0; regex: Apache-2.0 and CNRI-Python; tqdm: MPL-2.0 and MIT; typing-extensions: PSF-2.0; the rest (click, fsspec, httpx2, httpcore2, idna, jinja2, markupsafe, protobuf, pygments, pyyaml, pydantic, pydantic-core, rich, typer, anyio, h11, markdown-it-py, mdurl, shellingham, tomlkit, truststore, annotated-types, annotated-doc, filelock, typing-inspection): MIT, BSD-2/3-Clause or ISC |
| Model files listed in `lib/install/models.json` (Qwen3.5 GGUF builds, downloaded by `organism model get` from Hugging Face; sha256-checked) | models the person chooses to download; not shipped | Apache-2.0 (Qwen3.5) |
| jq release binary (downloaded by `install.sh` into `.tools/` on a Mac without jq; pinned in `lib/install/tools.lock`) | runtime helper | MIT |
| Sparkle 2.10.1 (Swift package, `mac/Package.swift`; inside the Mac app as `Sparkle.framework`) | Mac app updates (off until a public update feed exists) | MIT (Sparkle Project; includes ed25519 by Orson Peters, zlib licence) |
| The Mac app (`mac/`, built by `.github/workflows/mac-app.yml`) ships copies of: the standalone Python, jq, llama.cpp `llama-server` b12815 and OpenCode 1.19.6 listed above, each fetched by `mac/build/fetch_pinned.py` against the same lock files | runs the toolkit, the engine and the open pipe without any download at first start | as listed above (PSF-2.0; MIT; MIT; MIT) |
| openssl, jq, curl, git, gpg | runtime helpers | Apache-2.0 / MIT / curl / GPL-2.0 / GPL-3.0 (run as separate programs, not linked) |
