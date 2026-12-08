# Console API material

- `openapi.json`: the gateway's OpenAPI 3.1 document, generated from the command registry
  (`organism serve openapi > docs/console/openapi.json`; a test fails when it is stale).
- `fixtures/`: real responses from `organism serve` for a sample organism (a bakery: root, two stewards, three
  sub-roots, three pending decisions of different input types, one FYI report, a failed wall, an elevated surprise,
  a live session, one proposed agent action, one decision answered through the API). Regenerate with
  `python3 docs/console/make_fixtures.py`.

| File | Route |
|---|---|
| snapshot.json | GET /api/v1/snapshot |
| members.json | GET /api/v1/members/{id}, keyed by member id |
| walls.json | GET /api/v1/walls |
| decisions.json | GET /api/v1/decisions (owner inbox: decision and fyi lanes) |
| adjudication_request.json, adjudication_request_single_select.json | GET /api/v1/wall?path=... on a request |
| decide_request_body.json, decide_result.json | POST /api/v1/decisions/decide |
| adjudication_response.json | the response wall the decision wrote |
| events.json, sse_sample.txt | GET /api/v1/events, GET /api/v1/events/stream |
| action_proposed.json, actions.json | an agent's ACT call, GET /api/v1/actions |
| log_summary.json, artifacts.json, artifact.json, surprises.json, usage.json, commands.json | the routes of the same names |

How it all fits: [../CONSOLE.md](../CONSOLE.md).
