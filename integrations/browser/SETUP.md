# Browser setup

1. `organism browser setup` — one time. On the pinned path (below) you can skip it: the first browser command
   (check, capture, ...) runs it for you and says so (`BROWSER_AUTO_SETUP=0` turns that off). Two ways, chosen
   for you:
   - **Mac** (also Linux without Node.js, or `--pinned`): downloads Node.js 24 (the `node` binary only, ~55 MB),
     `playwright-core` (~2.5 MB) and Chrome Headless Shell (~100 MB) into `~/.local/share/seedling/browser`
     (`SEEDLING_DATA_HOME` moves it). Every file is refused unless its sha256 matches `lib/install/browser.lock`;
     the browser is unpacked where Playwright looks for it (`PLAYWRIGHT_BROWSERS_PATH`), so Playwright's own
     downloader never runs. No Node.js, npm, Homebrew or Apple developer tools needed, and nothing is written into the
     toolkit or the Coherent Turtle app. Afterwards `organism browser` uses that Node.js even if `node` is not on PATH.
     Pinned builds: macOS on Apple silicon and Intel, Linux x64.
   - **Linux with Node.js 18+ and npm** (or `--npm`): `npm ci` installs `playwright-core` exactly as
     `package-lock.json` pins it (sha512 integrity checked) into `integrations/browser/node_modules/`, then
     Playwright's installer downloads Chromium into `~/.cache/ms-playwright` (~150 MB). Playwright's installer also
     removes browser builds in that cache that no installed Playwright version uses any more; if other projects share
     the cache, set `PLAYWRIGHT_BROWSERS_PATH` to a separate one.
     - Linux servers may lack libraries Chromium needs: `organism browser setup --npm --with-deps` (sudo and apt).
   - Already have Playwright? `BROWSER_PLAYWRIGHT=/path/to/node_modules/playwright-core` uses it instead.
   - Prefer a system browser? `BROWSER_CHROMIUM_PATH=/usr/bin/chromium` (it must be a version Playwright supports).
   - Another Node.js: `BROWSER_NODE=/path/to/node`.
   - Running as root or in a container without user namespaces: `BROWSER_NO_SANDBOX=1`.
2. `organism browser doctor` (or `organism smoke browser`) — Chromium starts and renders a page.
3. Optional: `bash integrations/browser/tests/test_cli.sh` and, with Chromium, `BROWSER_TESTS_REQUIRED=1 bash
   tests/run_all.sh`. `SEEDLING_NET_TESTS=1 bash integrations/browser/tests/test_pinned.sh` downloads the real pinned
   files and checks them (~330 MB).

Licences: Node.js is MIT (OpenJS Foundation and contributors; its LICENSE file is kept next to the binary); Playwright
is Apache-2.0 (Microsoft); Chrome Headless Shell is BSD-3-Clause with bundled third-party licences (Google and the
Chromium authors; `LICENSE.headless_shell` in its folder). All are downloaded by you from their publishers and are
not part of this repository. Cost: none.

Box sizing: each browser uses roughly 200-500 MB. `BROWSER_SLOTS` (default 2) caps how many run at once across all
members; `BROWSER_MIN_FREE_MB` (default 700) makes them wait while memory is short (Linux only: on a Mac the memory
wait is skipped, only the slot cap applies).
