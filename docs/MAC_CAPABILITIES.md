# What works on a Mac

For a Mac with Apple silicon, macOS 15 or 26, no Homebrew, no Node.js and no Apple developer tools, with the
toolkit from the Coherent Turtle app (which brings Python 3.12, jq, llama.cpp and OpenCode) or from `install.sh`.
Status as of 2026-12-14. "Checked here" means checked on Linux with the Mac files (hashes, archive layout, Mach-O
architecture, the paths Playwright resolves for `mac15-arm64`); nothing in this table has yet been run on a real Mac
unless it says so.

| Integration / tool | On the Mac | What it needs | Notes |
|---|---|---|---|
| **browser** (`organism browser` check, capture, runtime, flow, review, slot, fixture; `organism smoke browser`) | works after a first-use download | Downloaded by the first browser command (check, capture, ...), or ahead of time with `organism browser setup` (`BROWSER_AUTO_SETUP=0` turns the automatic download off): Node.js 24.24.0 (node binary only, 53 MB download), playwright-core 1.59.1 (2.5 MB), Chrome Headless Shell 147.0.7727.15 (96 MB). About 152 MB to download, 320 MB on disk (about 420 MB at most while unpacking; each archive is removed once its part is in place, older pinned versions are removed after an update), in `~/.local/share/seedling/browser`. Needs macOS 13.5 or later (Node.js 24); setup says so on an older Mac. Each file sha256-checked against `lib/install/browser.lock` | No key. Checked here: hashes, layout, arm64 binaries, and that real playwright-core looks exactly where the browser is put; the same pinned path ran end to end on Linux (real Chromium, all browser tests pass). Not yet run on a real Mac: starting the browser. Chrome Headless Shell is only ad-hoc signed (Node.js carries the Node.js Foundation's Developer ID); files fetched by the toolkit carry no quarantine mark, so macOS should not block them. On a Mac the memory wait (`BROWSER_MIN_FREE_MB`) is skipped; only the slot cap (`BROWSER_SLOTS`) applies. `--with-deps` is Linux only. Font checks (`font-system-only`) report differently from Linux because macOS has Georgia, Arial and others installed |
| stripe | needs your key | `STRIPE_SECRET_KEY` (test mode), `STRIPE_WEBHOOK_SECRET` | Python stdlib over HTTPS. The bundled Python reads macOS's own CA list (`/private/etc/ssl/cert.pem`); certificates added only to the Keychain (company proxies) are not seen |
| supabase (`rls-check`, `new-migration`) | needs your key | `SUPABASE_ACCESS_TOKEN` | Python stdlib |
| vercel (`deploy-guard`, `env-audit`) | needs your key | `VERCEL_TOKEN`, `VERCEL_TEAM_ID` | Python stdlib |
| telegram (`notify`, `approve`, `chat-ids`) | needs your key | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_APPROVER_IDS` | Python stdlib |
| resend (`send`) | needs your key | `RESEND_API_KEY`, `RESEND_FROM` | Python stdlib |
| namecheap (`dns`) | needs your key | `NAMECHEAP_API_USER`, `NAMECHEAP_API_KEY`, `NAMECHEAP_CLIENT_IP` | Namecheap only answers the IP you allow-listed: a laptop's public IP changes between networks |
| google (`token`) | needs your key | `GOOGLE_APPLICATION_CREDENTIALS` (service-account JSON) | Signs with the `openssl` command; macOS has one in /usr/bin (LibreSSL). Not yet checked that LibreSSL signs the key the same way |
| github | needs your key | `GITHUB_TOKEN` | The smoke is Python stdlib. `git` and `gh` themselves are not in the app: macOS's `/usr/bin/git` asks to install the developer tools first |
| cloudflare-tunnel (`tunnel-setup`) | partly | `cloudflared` (not in the app; Cloudflare's macOS download) and `cloudflared tunnel login` | The config is written, but the always-on part is a Linux systemd unit; on a Mac start it with `cloudflared tunnel --config <file> run` yourself |
| `organism model` (llama.cpp) | works | nothing to download for the engine (inside the app); the model you choose, 3-20 GB | `install.sh` users: llama.cpp is a first-use download (engines.lock) |
| `organism model` (mlx-lm, safetensors models) | works after a first-use download | Python + mlx-lm packages, pinned by hash (tools.lock, mlx.lock) | Apple silicon only |
| `organism image` | works after a first-use download | stable-diffusion.cpp `sd-cli` (engines.lock) plus the image model's parts | macOS 26 or later (the pinned build) |
| `organism water` on the `open` pipe | works | the local engine or any OpenAI-compatible endpoint | OpenCode is inside the app |
| web search (turtle turns, open pipe) | works | nothing (no key) | OpenCode's own `websearch` tool on Exa's hosted search (`OPENCODE_ENABLE_EXA=1`, set when the owner leaves it on); `EXA_API_KEY` in .env raises the limits. Checked here: a real OpenCode 1.19.6 turn searched and got live results without a key. Unsloth Studio uses the `ddgs` library for the same job; not needed here |
| web pages (turtle turns, open pipe) | works | nothing | OpenCode's `webfetch`; checked here in a real turn |
| folders (turtle turns) | works, not checked on a Mac | the owner adds folders (Settings, or `organism turtle folders add`) | OpenCode refuses other folders (checked here in a real turn); on a Mac each turn also runs under `sandbox-exec` with a generated profile (`.organism/.../sandbox.sb`). Not yet run on a real Mac: the sandbox profile, and whether macOS's privacy prompt for Documents/Desktop/Downloads, once answered for the app, also covers the background agent |
| your own browser (0.2) | works in Chrome for Testing on CI; owner Mac check pending | the person switches it on and loads the Turtle extension once | Turtle extension + Native Messaging host + the turtle's broker (core/browser_own): its own tab group only, per-site yes, risky steps need a one-use yes, activity log, safe mode after reading pages. Branded Chrome ignores --load-extension, so CI uses Chrome for Testing |
| reading notifications | not possible | - | macOS has no way for an app to read other apps' notifications |
| `organism water` on claude / codex / gemini / antigravity | needs your account | that company's CLI, installed and signed in by you | The gemini CLI is a Node.js program; the browser's pinned Node.js is not put on PATH for it |
| `organism patch apply` | does not work until git is installed | `git` (`xcode-select --install`) | It runs `git apply --check`; walls, surprises, archive, refresh, prune, urgent and decide need nothing |
| `organism serve`, `mcp`, `call`, `status`, `snapshot`, `doctor`, `backup`/`restore`, `wake`, `sensors drift` | works | nothing | Python stdlib |
| `organism sensors host` | works | nothing | Uses macOS memory pressure instead of /proc |
| `organism cron` | works, not checked on a Mac | `crontab` (in macOS) | The turtle itself runs from a login item / LaunchAgent, not cron |

## The browser on a Mac, step by step

```bash
organism browser setup        # Node.js, playwright-core, Chrome Headless Shell: pinned, sha256-checked
organism browser doctor       # ok node / playwright-core (pinned) / Chromium starts
organism browser fixture 8123 &
organism browser check --base http://127.0.0.1:8123 / /broken.html
```

Run setup again to resume an interrupted download or to repair a missing part; parts already in place are kept.
To remove: delete `~/.local/share/seedling/browser`.
