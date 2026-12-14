# Integrations

An integration connects the organism to an outside service with YOUR key. Each one lives in
`integrations/<name>/` and has the same parts:

| File | What it is |
|---|---|
| `README.md` | what it does, what the organism uses it for, commands |
| `SETUP.md` | where to get the key, the minimum permissions, test vs live, cost |
| `env.example` | the variable names it reads (no values) |
| `smoke` | proves your key works. Read-only by default; writes need `--write`, `--send` or `--deploy` |
| client scripts | the reusable code (python3 stdlib; `openssl` for google, `cloudflared` for tunnels) |
| `tests/` | hermetic tests against a fake API on 127.0.0.1 (`<NAME>_API_BASE`) |

## Available

| Name | Key(s) | Read-only smoke | Main tools |
|---|---|---|---|
| stripe | `STRIPE_SECRET_KEY` (test mode), `STRIPE_WEBHOOK_SECRET` | list 1 customer | `stripe_client.py` (poll-sessions, verify-webhook), `EventLedger` |
| supabase | `SUPABASE_ACCESS_TOKEN` (+ optional URL, anon key) | list projects | `rls-check`, `new-migration` |
| vercel | `VERCEL_TOKEN`, `VERCEL_TEAM_ID` | user + projects | `deploy-guard`, `env-audit` |
| telegram | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_APPROVER_IDS` | getMe | `notify`, `approve`, `chat-ids` |
| resend | `RESEND_API_KEY`, `RESEND_FROM` | list domains | `send` |
| namecheap | `NAMECHEAP_API_USER`, `NAMECHEAP_API_KEY`, `NAMECHEAP_CLIENT_IP` | list domains | `dns` (read-merge-write + verify + restore) |
| google | `GOOGLE_APPLICATION_CREDENTIALS` (service-account JSON path) | token + Search Console sites | `token` |
| cloudflare-tunnel | none (`cloudflared tunnel login`) | version + config validate | `tunnel-setup` |
| github | `GITHUB_TOKEN` (fine-grained) | GET /user | (checks the token agents use with git/gh) |
| browser | none (`organism browser setup` downloads pinned Node.js, playwright-core and Chromium when needed) | Chromium renders a local page | `organism browser` check, capture, runtime, flow, review, slot ([BROWSER.md](BROWSER.md)) |

What works on a Mac (the Coherent Turtle app included): [MAC_CAPABILITIES.md](MAC_CAPABILITIES.md).

## Day one

```bash
cp <kit>/env.example <organism>/.env && chmod 600 <organism>/.env   # `organism init` does this for you
# fill in only the keys you use, following integrations/<name>/SETUP.md
organism smoke all            # table of PASS / FAIL / SKIP; a missing key is SKIP with the variable name
organism smoke stripe --write # one integration, with its write flag
```

`organism smoke` exits 1 if any smoke FAILs, so it can run from cron or CI. Smokes never print key values.

## Used by the rest of the organism

- Sensors and cron jobs alert through `integrations/telegram/notify "<text>"`. It exits 0 with `SKIP` when Telegram
  is not configured, so callers never need to check.
- `integrations/supabase/rls-check --notify` is a daily sensor: a gate that runs beats a security email nobody reads.
- `integrations/vercel/deploy-guard --check <project>` before the first deploy of any new project.
- Scripts that need a human yes/no use `integrations/telegram/approve request|wait|status`.

## Rules every integration follows

1. Read-only by default. Anything that writes, sends, deploys or spends needs an explicit flag.
2. Payment keys: live keys are refused unless `--allow-live`.
3. Fail closed: a signature check with an empty secret is an error, never a skip.
4. Keys come from `<organism>/.env` (chmod 600, git-ignored); environment variables already set win.
5. Least privilege: each SETUP.md lists the minimum permissions; use restricted / fine-grained keys where offered.

## Adding an integration

Create `integrations/<name>/` with the parts above. Make `smoke` print exactly one final line
`SMOKE <name> PASS|FAIL|SKIP <why>` and exit 0 / 1 / 3. Use `integrations/_lib/integ.py` (env loading, HTTP,
smoke exit) and `integrations/_lib/fakeapi.py` (tests). Then run `organism env-example --write` so the kit's
`env.example` includes your keys (each key may be defined in one place only).

## Roadmap (not shipped yet)

- one-time secret links (destroyed after the first read): need a hosted reader app with its own hardened table
- a key proxy that keeps provider keys off the hosting platform
- image generation
- a hosted MCP server with OAuth (any OAuth piece must refuse to run when its signing secret is unset)
