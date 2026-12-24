# Browser (headless Chromium checks)

Gives every member a real browser and checks that fail with an exit code: broken layout and legibility at five widths
(`check`), every screen x state x width x theme (`capture`), script errors and error screens (`runtime`), real user
journeys including the request body the page sends (`flow`), an independent design review loop with a 5-pass limit
(`review`), requirement-by-requirement evidence where "done" needs another session's look (`assess`), and shared browser/dev-server slots with a memory guard (`slot`). Why each check exists:
[docs/BROWSER.md](../../docs/BROWSER.md).

```bash
organism browser setup && organism browser doctor
organism browser fixture 8123 &                               # bundled fixture site to try it on
organism browser check --base http://127.0.0.1:8123 / /broken.html
organism browser flow integrations/browser/templates/flow.example.json --base http://127.0.0.1:8123
```

Templates: `templates/routes.example.json` (capture), `templates/flow.example.json` and `templates/login.example.json`
(flow), `templates/assess.example.json` (assess), `templates/REVIEWER_BRIEF.md` (review). Every command takes `--help`. No keys; tuning in `env.example`.
