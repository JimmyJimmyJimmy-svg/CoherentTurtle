# Third-party software

Bundled (shipped in this repository, for the web console in `core/serve/console/`, the design kit for apps Turtle builds in `core/runtime/ui/` and the video renderer in `core/video/`; nothing is fetched from a CDN):

| Component | Files | Licence |
|---|---|---|
| Preact 10.29.2 | `core/serve/console/vendor/preact.min.js` | MIT, Copyright (c) 2015-present Jason Miller; text in `vendor/preact.LICENSE.txt` |
| Space Grotesk (latin, 300/400/500; via Fontsource 5.3.1) | `core/serve/console/fonts/space-grotesk-*.woff2` | SIL Open Font License 1.1, Copyright 2020 The Space Grotesk Project Authors; text in `fonts/OFL-SpaceGrotesk.txt` |
| IBM Plex Mono (latin, 400/500; via Fontsource 5.3.2) | `core/serve/console/fonts/ibm-plex-mono-*.woff2` | SIL Open Font License 1.1, Copyright 2017 IBM Corp.; text in `fonts/OFL-IBMPlexMono.txt` |
| Pico CSS 2.1.1 (npm `@picocss/pico`, `css/pico.min.css`, unmodified; sha256 fbc9a63f...) | `core/runtime/ui/pico.min.css` (served to apps at `/_turtle/ui/pico.min.css`) | MIT, Copyright (c) 2019-2024 Pico; text in `core/runtime/ui/LICENSE-pico.md` |
| three.js r184 (npm `three` 0.184.0: `build/three.module.min.js`, `build/three.core.min.js`, `examples/jsm/environments/RoomEnvironment.js`, unmodified) | `core/video/vendor/` (served to video scenes at `/_vendor/`) | MIT, Copyright (c) 2010-2026 three.js authors; text in `core/video/vendor/LICENSE-three.txt` |
| mp4-muxer 5.2.2 (npm, `build/mp4-muxer.mjs`, unmodified) | `core/video/vendor/mp4-muxer.mjs` (writes the MP4 of `organism video render`) | MIT, Copyright (c) 2023 Vanilagy; text in `core/video/vendor/LICENSE-mp4-muxer.txt` |
| webm-muxer 5.1.4 (npm, `build/webm-muxer.mjs`, unmodified) | `core/video/vendor/webm-muxer.mjs` (WebM when no H.264 encoder is available) | MIT, Copyright (c) 2022 Vanilagy; text in `core/video/vendor/LICENSE-webm-muxer.txt` |
| Cinetic Studio method (github.com/Leonxlnx/cinetic, v3; method adapted, no code copied: script rehearsal, storyboard, contact-sheet and join review, taste rubric paraphrased in `core/video/video.py` and `docs/VIDEO.md`) | `core/video/`, `docs/VIDEO.md` | MIT, Copyright (c) 2026 Leonxlnx. Its Remotion kit (Cinetic 2) and its sound catalogue are not used |
| NVIDIA NOCA assessor design (github.com/NVIDIA/NOCA; design only, no code copied: requirements checked against evidence by a separate pass before "done") | `core/runtime/assess.py`, `integrations/browser/lib/assess.mjs` | Apache-2.0 (NVIDIA code); nothing of it is included |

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
| Node.js 24.24.0 (`node` binary + LICENSE only; downloaded by `organism browser setup` into `~/.local/share/seedling/browser/` on a Mac or a box without Node.js; pinned by sha256 in `lib/install/browser.lock`) — or your own Node.js 18+ with npm | browser module | MIT (OpenJS Foundation and Node.js contributors; bundled third-party licences in its LICENSE); npm: Artistic-2.0 (only on the npm path) |
| playwright-core 1.59.1 (npm registry tarball; pinned in `integrations/browser/package.json`, `package-lock.json` (sha512) and `lib/install/browser.lock` (sha256)) | browser module | Apache-2.0 (Microsoft) |
| Chrome Headless Shell 147.0.7727.15 (Chrome for Testing build, Playwright revision 1217; downloaded by `organism browser setup` and checked against `lib/install/browser.lock`, or by Playwright's installer on the npm path) | browser module | BSD-3-Clause and bundled third-party licences (The Chromium Authors; `LICENSE.headless_shell` next to the binary) |
| Python, standalone build (python-build-standalone, downloaded by `install.sh` into `.tools/` on a Mac without Python 3.8+; pinned in `lib/install/tools.lock`) | runs the toolkit | PSF-2.0 (CPython) and bundled third-party licences (Astral) |
| llama.cpp `llama-server` release build b13171 (downloaded by `organism model` into `~/.local/share/seedling/engines/`; pinned by sha256 in `lib/install/engines.lock`) | the turtle's own model engine for GGUF models (Metal on Apple silicon) | MIT |
| mlx-lm 0.32.2 and mlx 0.32.5 with their Python packages (downloaded by `organism model` on Apple silicon only when a safetensors model is used; pinned by hash in `lib/install/mlx.lock`) | model engine for safetensors models | mlx, mlx-lm, mlx-metal: MIT; transformers, huggingface-hub, hf-xet, kernels, sentencepiece, packaging: Apache-2.0; numpy: BSD-3-Clause and others; tokenizers, safetensors: Apache-2.0; regex: Apache-2.0 and CNRI-Python; tqdm: MPL-2.0 and MIT; typing-extensions: PSF-2.0; the rest (click, fsspec, httpx2, httpcore2, idna, jinja2, markupsafe, protobuf, pygments, pyyaml, pydantic, pydantic-core, rich, typer, anyio, h11, markdown-it-py, mdurl, shellingham, tomlkit, truststore, annotated-types, annotated-doc, filelock, typing-inspection): MIT, BSD-2/3-Clause or ISC |
| lookatmyquant 0.8.7 at commit 1b114ad (`lamq serve`; its source archive downloaded by `organism model` on Apple silicon only when a LookAtMyQuant model is used; pinned by sha256 in `lib/install/engines.lock`; run by the same pinned Python and packages as mlx-lm plus pillow 13.0.0 from `lib/install/lamq.lock`) | model engine for LookAtMyQuant packed models (large models in little memory, part read from disk) | lookatmyquant: MIT (Shin Megami Boson); pillow: MIT-CMU |
| LookAtMyQuant model builds listed in `lib/install/models.json` (format lamq; downloaded by the person who chooses one, never shipped; every file pinned in `lib/install/lamq_models.lock.json`) | models for small Macs (test) | the builds' pages state no licence; their base models are Apache-2.0 (Qwen/Qwen4-35B-A3B, Qwen/Qwen3.5-4B) and Apache-2.0 with an Acceptable Use Policy (thinkingmachines/Inkling-2-Mini) |
| Model files listed in `lib/install/models.json` (Qwen3.5 GGUF builds, downloaded by `organism model get` from Hugging Face; sha256-checked) | models the person chooses to download; not shipped | Apache-2.0 (Qwen3.5) |
| jq release binary (downloaded by `install.sh` into `.tools/` on a Mac without jq; pinned in `lib/install/tools.lock`) | runtime helper | MIT |
| stable-diffusion.cpp `sd-cli` release build master-1243-999f489 (downloaded by `organism image` into `~/.local/share/seedling/engines/` the first time a picture is made; pinned by sha256 in `lib/install/engines.lock`; the macOS build bundles ggml, libwebp, libwebm and BoringSSL, whose licence texts are in the release zip) | the turtle's picture engine for image models such as Qwen-Image GGUF (Metal on Apple silicon) | MIT (leejet); bundled: ggml MIT, libwebp and libwebm BSD-3-Clause, BoringSSL Apache-2.0 |
| Image model files (e.g. Qwen-Image 2.1 Turbo GGUF, its Qwen3-VL text encoder and VAE; listed in `lib/install/models.json` "image_models", downloaded by the person running `organism image get`, never shipped) | picture models | the model makers' terms (Qwen-Image 2.1: Qwen Research License; Qwen3-VL-8B-Instruct: Apache-2.0) |
| Sparkle 2.10.1 (Swift package, `mac/Package.swift`; inside the Mac app as `Sparkle.framework`) | Mac app updates (off until a public update feed exists) | MIT (Sparkle Project; includes ed25519 by Orson Peters, zlib licence) |
| The Mac app (`mac/`, built by `.github/workflows/mac-app.yml`) ships copies of: the standalone Python, jq, llama.cpp `llama-server` b13171 and OpenCode 1.19.6 listed above, each fetched by `mac/build/fetch_pinned.py` against the same lock files | runs the toolkit, the engine and the open pipe without any download at first start | as listed above (PSF-2.0; MIT; MIT; MIT) |
| OpenCode's plugin packages, pinned in `lib/install/opencode_config/package-lock.json` (sha512 each; fetched by `lib/install/opencode_deps.py` into the Mac app and by `install.sh`, copied into OpenCode's config folder before a session): @opencode-ai/plugin and @opencode-ai/sdk 1.19.6, effect 4.0.0-beta.83, zod 4.1.8, msgpackr 2.1.4, msgpackr-extract 3.0.7 (+ its prebuilt native module for the platform), fast-check, pure-rand, find-my-way-ts, multipasta, toml, uuid, yaml, ini, cross-spawn, which, isexe, path-key, shebang-command, shebang-regex, node-gyp-build-optional-packages, detect-libc, @standard-schema/spec, @ai-sdk/provider, kubernetes-types, json-schema | what OpenCode would otherwise download from npm on its first start; Turtle's own plugins do not use them | MIT; ISC (ini, isexe, which, yaml); Apache-2.0 (@ai-sdk/provider, detect-libc, kubernetes-types); AFL-2.1 OR BSD-3-Clause (json-schema) |
| openssl, jq, curl, git, gpg | runtime helpers | Apache-2.0 / MIT / curl / GPL-2.0 / GPL-3.0 (run as separate programs, not linked) |
