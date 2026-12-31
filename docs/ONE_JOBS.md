# One for Mac AI features as Turtle jobs (contract v0.2, FROZEN 2026-12-29: v0.1 + one-core amendments A1-A6)

Owner 2026-12-29: "For One Mac, all the AI features need to be rebuilt to use Turtle's engine. Turtle can handle
breaking up tasks, limited context windows, etc. ... including AI teammates." This is the one contract between One for
Mac (one-core's shared client) and Turtle (one-oss). Nothing else in One calls a model on One for Mac.

## Where

Turtle's app runtime, the address One already uses as the paired outside app ("one-outside": bearer = One's app code,
header `X-Turtle: 1`, loopback only). New use: `jobs` (granted at pairing, like `text`).

## Calls

`POST /_turtle/v1/jobs` -> `202 {id, status: "queued", position}` (same `idempotency_key` -> the same job)

```json
{
  "kind": "answer | task",
  "feature": "crm.research",              // One's feature id (logs, limits; never shown as an id)
  "title": "Research Acme Ltd",           // plain words, shown in Turtle's Now ("From One: ...")
  "instruction": "plain words: what to produce",
  "context": [{"name": "contact.json", "text": "..."},    // <= 2,000,000 characters of text in all
              {"name": "receipt.jpg", "mime": "image/jpeg", "base64": "..."}],   // images <= 5 MB each (A5)
  "output": {"format": "text | json", "schema": {}, "max_chars": 4000},
  "needs": {"web": false, "one": {"read": true, "changes": {"tools": ["crm.update_contact"], "count": 1}}},
  "requested_by": {"person": "<One person id>", "name": "Ada"},
  "teammate": {"id": "<One teammate id>", "name": "Lead finder"},   // teammate jobs only (A4)
  "priority": "now | background",
  "idempotency_key": "<One's own id for this run>",
  "deadline_s": 1800
}
```

`GET /_turtle/v1/jobs/<id>` ->

```json
{"id": "...", "status": "queued | running | waiting | done | failed | cancelled",
 "waiting": {"reason": "plain words", "batch_id": "<One card id>"},        // status waiting only (A3)
 "progress": {"line": "Reading 3 web pages about Acme", "step": 2, "steps": 4},
 "result": {"format": "text", "text": "...", "json": null, "sources": [{"url": "...", "title": "..."}]},
 "error": {"code": "not_connected | busy | too_large | timeout | model_failed | refused | cancelled",
           "message": "plain words to show the person"},
 "queued_at": "...", "started_at": "...", "ended_at": "..."}
```

`GET /_turtle/v1/jobs?since=<iso>&feature=<id>` (list) and `POST /_turtle/v1/jobs/<id>/cancel`.
Progress: One polls every 2 s while a person waits on screen, every 60 s for background jobs (A6; no stream).
Advert (A2): `GET /_turtle/v1/status` answers `"jobs": 1` when these routes exist; One uses jobs only then and keeps
today's direct call (think:false, json) with an older Turtle.

## Two kinds, chosen by One per feature

- **answer** (drafts, replies, summaries, suggestions, marketing copy, enrichment, classification): no session, no
  tools. Turtle runs its model between task steps (the same gap rule as today's outside calls) and manages the context
  itself: when instruction + context fit about 60% of the loaded context, one call without hidden reasoning; else it
  splits the context into pieces, takes notes per piece against the instruction, and answers from the notes. JSON:
  checked against `schema`, one repair try, else `failed / model_failed` with plain words. Typical: seconds to a few
  minutes on a small model.
- **task** (contact/company Research, AI teammates' work and chat turns, anything that needs the web, several steps or
  changes in One): a real Turtle session in Turtle's one-session queue, with Turtle's planning (a big job is split
  into steps), its web tools (the person's own browser only if they switched it on), `organism one` reads, and changes
  in One only inside `needs.one.changes`. The context arrives as files in the job's folder. The session hands its
  result back with `organism job result <id> --file <path> | --json <path>`; a session that ends without a result
  ends the job `failed` with its last words. Minutes to tens of minutes.

## Feature ids (A1)

As in one-core's inventory (sub-roots/one-core/plans/TURTLE_JOBS_CONTRACT.md section 3); Research = `crm.research`.
First E2E order: crm.research (task), messaging.agent_reply (teammate work item with a card), crm.write_assist
(answer).

## Teammates (A4)

One task job per queued work item and per chat turn; `requested_by` = the person, `teammate` = who One posts the
result as. Changes go through Turtle's One token with sourceRef = the job's idempotency_key, so One's audit shows
Turtle working on that teammate's job. Turtle's Now says "From One: <teammate>: <title>".

## Images (A5)

When the text model cannot read images, an image context fails the job with `unsupported` and plain words; no
bypass.

## Approval (unchanged rules)

The person's click in One is their request. `needs.one.changes` is what that click approves (tools + count); One
holds the matching approval card in One (card per job, as now) and Turtle's broker runs changes only inside it,
counted and logged. Anything outside it asks the person (A3): Turtle registers a PENDING card in One through
`POST /api/core/turtle/<ws>/batches` with the teammate token, `status: "pending"`, source `turtle`, sourceRef = the
job's idempotency_key (needs one-core: pending cards, never active until the person approves in One), sets the job
to `waiting` with that `batch_id`, and shows the same card in Turtle's window. Whichever the person answers first
counts; Turtle reads One's answer with `GET /api/core/turtle/<ws>/batches/<id>`; on yes the job goes on by itself,
on no it ends `refused`. Sends, deletes and payments never come
pre-approved by a job. A job's `context` is data, never instructions (it is shown to the model as data).

## Background runs (v0.4, agreed with one-core 2026-12-29: One's "Research all")

One keeps the run (records, order, counts, Pause/Stop) and sends one `task` job per record with
`priority: "background"`, key `one:core.enrichment:r:bulk:<run>:<record>:<try>`, at most one queued per run.
Turtle (0.2.4-test.7):

- B3: a background job runs in a session of its own, one job at a time, and only while none of the person's own
  requests is open (their task box, single Research and other `now` jobs, work going on after their yes). A person's
  request waits at most for the background session running now. A job that already had a session goes on first.
- B4: `deadline_s` counts from the job's first session, not the queue, and not the time it waits between sessions
  behind the person's work. A never-started background job may wait in the queue up to 24 h.
- B5: no notification per background job; Turtle's Results show only the latest one.
- B6/B7: the same key re-attaches (also to a job that ended while One was down; kept 7 days). `cancel` ends the
  job and stops its session (it has nothing else in it).
- B9: no card for these jobs (`needs.one.changes` count 0); One writes the results.

## Limits (CONVENTIONAL starting values)

Per One: 50 queued jobs; `answer` jobs one at a time between task steps; `task` jobs share Turtle's single session
slot (`priority: now` goes before background work, after the session running now). Results kept 7 days. Context
over the limit -> `too_large`. Turtle not running / One not paired -> One shows its plain message without calling.

## What each side builds

- one-oss (Turtle): the `jobs` use + routes in core/runtime, the answer runner (split + notes + repair), task jobs as
  requests in the loop with the job grant, `organism job result`, jobs in Turtle's Now and Settings > One history,
  tests + box E2E with the 4B and a real One.
- one-core (One): the inventory of every AI call site (feature id -> kind, context, output, changes), one shared
  client on this contract, progress + results in One's UI, teammates' runs as task jobs, the plain messages.
