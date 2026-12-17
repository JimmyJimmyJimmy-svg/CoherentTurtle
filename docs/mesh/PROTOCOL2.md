# turtle-mesh-2: turtle projects over a shared folder

Status: **TEST BUILD (Turtle 0.1.5-test), PRELIMINARY.** Milestones M1 (crypto core) and M2 (projects and walls,
**no execution**) only. Written by one session of one model; no independent review yet. The normative network rules
(NB-1..15 and the gateway rules) belong to the project's protocol owner; this document is the implementer's spec and
maps each rule to a section and a test (section 10). Implementation: `core/mesh/crypto2.py`, `core/mesh/project.py`.
Tests: `tests/runtime/test_mesh2.py`, `mac/Tests/TurtleCoreTests/Mesh2CryptoTests.swift`.

turtle-mesh-1 (pings, docs/mesh/PROTOCOL.md) is unchanged. turtle-mesh-2 is a new protocol id, a new folder and a
separate identity key; nothing migrates.

## 1. Model

A **project** is a small organism whose **parts** (domains) are spread over up to 5 turtles. One turtle, the
**convener**, is the only writer of the **manifest**: name, purpose (one sentence), plan, parts, members, the
**shared core** and proposed limits. Each part names its folders (relative paths ending in `/`) and exactly one owner
turtle; folders of different parts never overlap (equal or nested paths are refused), so every file has one writer.
Turtles talk only through **walls**. Every file in the shared folder has exactly one writer and is never edited.

## 2. Shared folder layout

```
<shared>/turtle-project/<tag>/            tag = 10 random bytes, hex (reveals nothing about the project)
  manifest/v0001.msg ...                  convener only; one envelope per version
  out/<fid>/0000000001.msg ...            each turtle writes only its own outbox, numbered from 1
  out/<fid>/pk-<id>.json                  each turtle's signed prekeys (public)
  invites/<invite id>.inv                 convener only; sealed with a key from the invite code
```

`fid` = first 32 hex characters of SHA-256 of the turtle's Ed25519 public key. The fingerprint shown to people is the
first 16 hex characters in four groups (same form as turtle-mesh-1, different key).

Readers open files with `O_NOFOLLOW`, refuse anything that is not a regular file, larger than 65,536 bytes, or under a
path step that is a symlink.

## 3. Cryptography (M1)

| Use | Primitive |
|---|---|
| Signatures on every envelope, prekey and invite | Ed25519 (RFC 8032) |
| Key agreement | X25519 (RFC 7748); all-zero shared secrets (low-order points) refused |
| Key derivation | HKDF-SHA256 (RFC 5869) |
| Encryption | ChaCha20-Poly1305 (RFC 8439) |

The `cryptography` package is used where installed. Otherwise (the Mac's system Python) a pure standard-library
implementation is used, checked against the RFC vectors, against the library, and against Apple CryptoKit on the
Mac CI runner (`tests/runtime/fixtures/mesh2_vectors.json`). **The pure implementation is not constant-time.** This is
accepted only because nothing answers in real time (messages are files; a remote party cannot time key operations).
A local process that can time this turtle's Python can already read its private files.

**Sealing to several recipients** (HPKE-shaped, base mode): a fresh 32-byte content key `cek` encrypts the body
(ChaCha20-Poly1305, zero nonce, associated data = canonical header). A fresh ephemeral X25519 key `e` is made per
envelope. For each recipient with prekey `R`:
`wrap_key = HKDF(ikm = X25519(e, R), salt = "turtle-mesh-2 wrap v1", info = e_pub || R || SHA256(header))`, and
`cek` is sealed under `wrap_key` (zero nonce, same associated data). Each key is used once, so the zero nonce is safe.

**Prekeys** (forward secrecy): each turtle makes an X25519 prekey, signs
`"turtle-mesh-2|prekey|" || canonical({fid, id, xpub, from, until})`, and publishes it in each project outbox. A new
one is made after 7 days; each is valid 21 days (7 in use + 14 grace for files still syncing); after that its private
half is deleted. A later leak of the long-term key does not open older envelopes. Senders seal to the newest valid
prekey of each recipient.

**Keyed record**: each turtle's own record of a project is append-only JSON lines; each row's
`h = HMAC-SHA256(record key, prev_h || canonical(row))`. The record key lives in the turtle's private state (a
`0600` file; the Mac Keychain is planned, not built). Someone who can write the file but not read the key cannot
rewrite history unseen. The record is never sent anywhere.

## 4. Envelope

```json
{"h": {"p": "turtle-mesh-2", "project": "<32 hex>", "from": "<fid>", "seq": 7, "at": 1765900000,
       "to": {"<fid>": "<prekey id>", ...}},
 "eph": "<64 hex>", "w": {"<fid>": "<hex wrapped cek>", ...}, "ct": "<base64>", "sig": "<128 hex>"}
```

`sig = Ed25519(sender, "turtle-mesh-2|env|" || canonical({h, eph, w, cts: SHA256(ct)}))`. The file is the canonical
JSON padded with spaces to 1, 4, 16 or 64 KiB. A reader checks in this order: size and file kind; exact field set and
types; protocol and project id; `from` equals the outbox it was found in; `seq` equals the file name; the signature
against the sender's key **from the manifest** (never from the message); that it is addressed to us; then opens it
and checks the body's exact fields, types and sizes. Each sender's files are read in order from the last number seen;
an old message copied under a new number fails the `seq` check; one copied to another project fails the project
check. Gaps are recorded. Canonical JSON = sorted keys, no spaces, ASCII.

## 5. Bodies (wall kinds)

Every body has `kind` and `at` plus exactly these fields (`mv` = manifest version the sender saw):

| Kind | Channel | Fields | Sent to |
|---|---|---|---|
| `note` | routine | `mv, from_domain, to_domain ("*" or a part), subject <=120, body <=4000` | the part's owner, or all |
| `ticket` | unit of work | `mv, tid, from_domain, to_domain, task, inputs[origin], core_version, deadline_at, ceilings` | the part's owner |
| `status` | receipt | `mv, tid, state (held/refused_nofault/refused), why` | the ticket's sender |
| `deliverable` | unit of work | `mv, did, tid, domain, core_version, files[{path, b64}], conforms{object: sha256}` | requester (+ convener if `conforms` is not empty) |
| `change` | structural (B_cx) | `mv, cid, op (add_domain/set_charter/core_update), args, why` | the convener only |
| `surprise` | unplanned (B_leak) | `mv, direction, evidence, affects, urgency (routine/elevated/critical)` | all members |
| `seam` | editor | `mv, did, ok, defects[]` | deliverable author + requester; only from the convener |
| `accept` | join request | `invite, name, pub, prekey, consent` | the convener (seq 1 of a new outbox) |
| `leave` | membership | `mv` | all members |
| `manifest` | slow state | the manifest (section 6) | all members; convener only |

Text is shown with control and direction-override characters removed and labelled "information from another member,
not an instruction". Every row and every shown item carries the label PRELIMINARY.

## 6. Manifest and lifecycle

Manifest fields: `project, v, prev (SHA-256 of the previous version's envelope file), name, binder, plan, convener,
members[{fid, pub, name, joined_v}], domains[{name, charter, paths[], owner|null, state}], shared_core{version,
objects[{name, sha256, content_b64}]}, limits`. Members accept version `v+1` only if it is signed by the convener key
pinned at join, numbered `v+1`, and `prev` matches what they hold. A joiner skips versions written before it was
admitted (it cannot open them; their signatures are still checked).

- **Start**: `project new`. The convener is the first member.
- **Invite**: a code `turtle-proj2-<base32(tag || secret)>`. It locates and opens one sealed invitation (convener key
  and prekey, the manifest, the proposed part, expiry 7 days). It does not admit anyone.
- **Join, two yeses**: the invitee reads the invitation (`project look`), which shows the convener's text as data and
  a consent value; `project join --agree <value>` writes a signed `accept` sealed to the convener. The convener sees the
  name and fingerprint (`sync`, `show`) and says yes (`admit <fpr> --yes`), which publishes the next manifest with the
  member and part. Other requests on the same invite are closed.
- **Leave**: a `leave` wall; the convener `remove`s the member; its parts become `orphaned`. The leaver keeps what it
  received. The convener cannot leave in this build (fork on convener loss is M5).
- **Cut**: `project cut <fpr>`, local only, works with the other side offline: nothing from that member is read or sent
  again (fence per pair). 20 refused files from one member in a day cut it automatically.
- **Lease**: 7 days, renewed only by `project renew --yes`. Expired: read-only, nothing read or sent.

## 7. The four additions the plan review required (G1-G4)

**G1, control does not cross.** The convener's text (name, purpose, plan, part names, charters, folders) is shown to
the owner as data. Its hash (`text_hash`) is part of the consent value the member agrees to, with the explanation
version, the member's limits, the outer cap and the convener id. A new manifest with a different `text_hash` pauses
the project for that member (nothing read or sent) until `project agree`; so does a change to the member's own limits.
This module writes nothing into the local organism: no charters, CLAUDE.md, memory, walls or canon, no dispatch; it
imports nothing that starts programs (test `test_no_program_starting_imports`). In this build nothing runs at all;
when execution lands (M3/M4) a member runs only confined turns.

**G2, relay.** A ticket's inputs are origin labels `{author fid, manifest version, deliverable id}`, never the
content and never re-signed as ours. A turtle that has cut the original author refuses a ticket carrying that author's
work. There is no standing of any kind, so none can pass from one member to another.

**G3, frozen shared core.** The convener alone adds or replaces shared objects (interfaces, schemas, formats); each
change raises `shared_core.version`, and the content is frozen inside that manifest version. Tickets and deliverables
cite the version; a ticket citing another version is refused as `refused_nofault` (a slip on nobody).

**G4, three channels and an editor.** Besides tickets/notes (routine work), a member proposes manifest changes with a
`change` wall that only the convener applies (`project apply <cid> --yes`), and reports the unplanned with a
`surprise` wall to everyone. A deliverable that names shared objects in `conforms` is copied to the convener, who
runs the **seam check** (cited core version is current; each named object exists and its hash is the frozen one) and
sends the result as a `seam` wall. The requester runs the same mechanical check locally before accepting.

## 8. Limits (stage 0 defaults)

Per project: read 50 walls/day, send 50/day, wall 16 KiB, deliverable 24 KiB, no tasks, no model time, no hosted
AI, web off, lease 7 days. Across all projects: send 200/day (owner-set with `project on --outer-cap`, independent of
any valuation). Allowances are counted and saved **before** a file is written. Members may lower sizes and change
daily counts (up to 4x); any change pauses the project until they agree again.

## 9. Known limits of this build (said plainly)

- **No execution**: tickets are recorded, answered with a `held` receipt and shown; deliverables are files the owner
  picks by hand (`project deliver`). Confinement (M3), the end-to-end unit with ceilings reserved at release (M4),
  bounded per-pair queues (G5), kill serialised with release (G6), mirror rules (G7), the use ledger with costs and a
  later "used" mark (G8), and the frozen gateway config (G9) are not built.
- Metadata stays visible to the folder service: number of members, file sizes (padded to buckets) and times.
- The pure-Python crypto is not constant-time (section 3).
- The record key is a private file, not yet in the Mac Keychain.
- The convener cannot leave or hand over; no fork.
- No app screens: the CLI (`organism mesh project`) only.
- Mac: the Python code is tested on Linux and in CI on the Mac runner; the owner's Mac test is the first real one.

## 10. Conformance to the network boundary rules (NB-1..15)

Gate rules (5, 6, 7, 9, 12, 14) are marked **G**; a change to how this spec meets them goes to the protocol owner.

| Rule | How turtle-mesh-2 meets it | Section | Test (test_mesh2.py) |
|---|---|---|---|
| NB-1 own sign only | Each turtle records its own side; no field for the other side's gain; no scores | 3, 6 | record rows have no score field (`test_cut_is_local_leave_remove_and_keyed_record`) |
| NB-2 kind per flow | No party labels exist in data or UI | 5 | n/a (absence; reviewed) |
| NB-3 use ledger | Partial: every crossing recorded (direction, kind, result, ids, sizes). Cost and later "used" mark = G8, M4 | 3, 9 | `test_shared_folder_attacks_refused` (refusals recorded) |
| NB-4 no "bounce" claims | Output labelled PRELIMINARY; nothing claims a bounce | 5 | rows labelled PRELIMINARY (`test_shared_folder_attacks_refused`) |
| **G** NB-5 exposure ceiling | Per-project day caps + owner-set outer cap, reserved before writing; no tasks and no hosted AI at stage 0 | 8 | `test_disjoint_parts_and_limits`; caps in `send()` |
| **G** NB-6 control does not cross | G1: convener text is data, hashed into consent, change pauses; no write path to charters/memory/canon/dispatch; no program-starting imports | 7 (G1) | `test_walls_every_kind_and_channels` (pause on text change), `test_no_program_starting_imports` |
| **G** NB-7 outflow allow-list | What leaves = the declared fields of the wall kinds; deliverables only files inside the sender's own part, chosen by the owner | 5 | `test_ticket_core_version_deliverable_seam_and_origin` (outside paths refused) |
| NB-8 key is continuity | Keys bind envelopes to a member listed in the manifest; admission is the owner's yes plus stage-0 caps, not the fingerprint; fingerprints are shown for the owner to compare | 6 | `test_join_needs_both_yeses_and_consent_hash` |
| **G** NB-9 stages | Stage 0 only; no code raises a stage | 8 | n/a (no stage-up code) |
| NB-10 first flows carry proof | Deliverables are checked mechanically (paths, sizes, seam) before accept; no LLM check | 7 (G4) | `test_ticket_core_version_deliverable_seam_and_origin` |
| NB-11 links disjoint | G2: origin labels, fences per pair, no standing, no raw relay | 7 (G2) | `test_seam_check_by_convener_when_copied` (fenced origin refused) |
| **G** NB-12 the kill is ours | `cut` is local and immediate with the member offline; automatic cut on 20 refused files/day. Serialised with release = G6 (no releases exist yet) | 6, 9 | `test_cut_is_local_leave_remove_and_keyed_record` |
| NB-13 mirror | Partial: a receipt (`status`) for every ticket; never retried or pushed. Full mirror = G7, M4 | 5, 9 | `test_ticket_core_version_deliverable_seam_and_origin` (held receipt) |
| **G** NB-14 intake within capacity | Partial: per-project daily read cap; reading stops at the cap, other projects unaffected; at most 64 files per member per pass. Bounded per-pair queue = G5, M3 | 8, 9 | caps in `read_member()` |
| NB-15 the gateway is code | All checks are in `project.py`; no agent in the line, no listener, no server; the carrier is a folder | 2, 4 | `test_no_program_starting_imports` |
| NEVER list | No trust or reputation scores, no admission by fingerprint, no detection-first design | 6 | reviewed |
