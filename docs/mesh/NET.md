# turtle-mesh-2 over the internet: turtle-net and pairing codes

Status: **Turtle 0.1.6 milestones N1 + N2, PRELIMINARY.** Built and tested on one Linux machine on loopback only.
Not in the app yet (N3), no public relay yet (N4), no hives yet (N5). Written by one session of one model; the
independent check is the 0.1.6 release gate (N6). Implementation: `core/mesh/turtle-net/` (Rust), `core/mesh/net.py`,
the internet-carrier section of `core/mesh/project.py`. Tests: `tests/runtime/test_mesh3.py`.

## 1. What changes and what does not

The turtle-mesh-2 protocol (PROTOCOL2.md) is unchanged: envelopes, manifest, walls, checks. Only the **carrier**
changes. A project has `carrier: internet` (new) or `folder` (as in 0.1.5). With `internet`, each turtle keeps the
same folder layout **privately** (`<mesh>/net/turtle-project/<tag>/`), and **turtle-net** copies new files between
the members' private folders. `project.py` reads them exactly as it reads a shared folder. Folder projects are
untouched and never start turtle-net.

## 2. turtle-net

A small Rust program on **iroh 1.7** (QUIC, dial by public key, hole punching, relay fallback). Default features
off: no UPnP/NAT-PMP port mapping on the router and no public address lookup; it knows only the relay it is given.

- **Its own key.** turtle-net makes an Ed25519 transport key (`<mesh>/net/transport.key`, 0600). It never sees the
  mesh-2 identity key, prekeys or record key, so it can neither read nor forge project messages; it moves sealed
  files. The identity key signs a **binding** `"turtle-mesh-2|transport|" || canonical({endpoint, relay, not_after})`
  (1 year). Bindings sit in the manifest's member entries (`net`, optional field) and in pairing cards. A binding
  that expires, or a member who is cut, removed or leaves, is dropped from the allow-list and its connection is
  closed at once (NB-12).
- **Allow-list.** `project.py` computes the config (`net_config`): per project tag, the folders this turtle serves
  (`out/<own fid>/`, plus `manifest/` for the convener) and, per peer endpoint, the folders that peer may fill
  (`out/<their fid>/`, plus `manifest/` if they are the convener). Incoming connections from any other endpoint are
  refused right after the TLS handshake (iroh `after_handshake` hook), before any request is read.
- **Sync.** Pull only: every 30 s and on `project sync`, turtle-net asks each peer for its list and fetches files it
  lacks. Received files must be `<allowed folder><plain name>` (no `..`, no leading dot, at most 64 chars), at most
  64 KiB, are written once (never replaced, `O_NOFOLLOW`, no symlinked folders), and count against per-peer caps of
  8 MiB and 2,000 files per day; a peer may make 600 requests per minute.
- **Control.** JSON lines on `<mesh>/net/ctl.sock` (0600 in a 0700 folder): `status`, `config`, `sync`,
  `pair_open`, `pair_join`, `pair_result`, `stop`.
- **Lifetime.** `net.py` starts turtle-net only while projects are on, internet connections are agreed to (section
  5), and an internet project or a waiting code needs it; otherwise it stops it. With the mesh off nothing listens.
- **Relay only (hide my address).** Setting `relay_only` (or `TURTLE_NET_RELAY_ONLY=1`): turtle-net opens no UDP
  socket at all and every connection goes through the relay, so peers never learn this Mac's address.

## 3. Pairing by code

A code looks like `472-amber-falcon`: a **nameplate** (1-999, handed out by the rendezvous, single use) and two words
from the BIP-39 English list (2,048 words; made on the inviter's machine; 22 bits). The full code is the **SPAKE2**
password (RustCrypto `spake2`, symmetric, Ed25519 group). After SPAKE2 each side sends its card encrypted with
ChaCha20-Poly1305 under a key derived (HKDF-SHA256) from the SPAKE2 result, one key per direction. A wrong code fails
to decrypt on both sides. The rendezvous removes the slot at the first claim, so a guesser gets **one try per code**
and cannot test guesses offline. Slots live 10 minutes. The rendezvous sees only SPAKE2 messages and ciphertext
(tested with a byte tap).

- **Invite (convener).** `project invite ID --domain D` on an internet project opens a code whose card is the signed
  invitation (same body as a folder invitation, including the manifest with the convener's binding).
- **Look / join.** `project look --code C` pairs, sends the joiner's card (name, identity key, binding, signed) and
  keeps the invitation for a day; `look` shows it exactly like a folder invitation; `join --code C --agree H` writes
  the signed `accept` into the joiner's private outbox.
- **Convener's side.** On `sync`, finished pairings are collected; a valid card makes that turtle a **pending peer**
  that may fill only its own outbox for 7 days. Its join request then arrives as before, and `admit` (the second yes,
  after comparing fingerprints) puts its binding into the next manifest.

Card check (`check_card`): exact fields, signature by the identity key in the card, valid binding. A card from a
turtle that is already a member, cut, or the convener is ignored.

## 4. The relay and rendezvous (`turtle-net relay`, feature `relay`)

An unmodified iroh-relay server (HTTP here; TLS on the real host) with a per-client receive limit of 256 KiB/s
(2 MiB burst), plus the rendezvous as an iroh endpoint: at most 900 open slots, 10 opens and 30 claims per endpoint
per minute, 256 KiB per direction per pairing. Nothing on disk except its own key; no addresses logged. Used here
for tests on loopback only; the real relay host and its limits are milestone N4 (owner go).

## 5. Consent

Internet connections have their **own** yes (`project net explain`, `project net on --agree V`), separate from the
projects explanation, whose version is part of every project's consent value and is unchanged. So 0.1.5 folder
projects keep running without a new yes (protocol review of 0.1.6, Q8). The text says: peers see the Mac's internet address;
the Mac accepts incoming connections from linked turtles only, while needed; the relay sees who talks to whom, when
and how much, not what; "relay only" hides the address; codes work once for 10 minutes; compare fingerprints.

## 6. Known limits (said plainly)

- **The handshake is parsed before the allow-list check.** A stranger's QUIC/TLS handshake is processed by quinn
  (noq) and rustls before it is refused; and iroh may tell a refused stranger our direct addresses during NAT
  traversal before the hook runs (iroh's own note). Relay-only mode avoids the second.
- **Timing and sizes** are visible to the relay and to peers; file sizes are padded to buckets by the protocol.
- **Rendezvous limits are per endpoint id**, which costs nothing to make; per-IP limits belong on the relay host
  (N4). Someone can use up waiting codes (denial of pairing), not guess them.
- **Bindings are not yet rotated** by members themselves; the convener's next manifest carries what it has. Expiry
  is a year. Rotation by a member is N3/N5 work.
- **Pings (turtle-mesh-1) do not use turtle-net yet**; they stay on folders (N3).
- **Not in the app.** turtle-net is built and signed in Mac CI from N3; no Swift compiles it yet.
- `cargo deny`/`cargo audit` are not run on this box; they run in Mac CI from N3. Dependency licences were listed
  by hand for N1/N2 (`cargo metadata`): MIT, Apache-2.0, BSD-2/3, ISC, Zlib, CC0, Unlicense, Unicode-3.0,
  CDLA-Permissive-2.0; copyleft appears only as one choice inside an OR.

## 7. Network boundary rules touched

| Rule | Change | Test (test_mesh3.py) |
|---|---|---|
| NB-15 the gateway is code | Still code only, no agent in the line. Now there IS a listener: only while needed, allow-listed, holding no keys | `test_internet_needs_its_own_yes`, `test_cut_closes_the_peer_and_mesh_off_leaves_no_socket`, `test_project_over_internet_both_ways_loopback_only` (no secrets in net folder) |
| NB-12 the kill is ours | Cut/remove/expiry drops the peer from the allow-list; turtle-net closes it at once | `test_cut_closes_the_peer_and_mesh_off_leaves_no_socket` |
| NB-8 key is continuity | Binding gives continuity only; admission is still the owner's yes after a fingerprint compare | `test_cards_and_bindings_are_checked`, `test_replayed_card_after_admission_is_ignored` |
| NB-7 outflow allow-list | turtle-net serves only this turtle's own outbox (and the convener's manifest) to listed peers | `test_transport_refuses_forged_paths_and_unknown_peers` |
| NB-14 intake within capacity | Per-peer daily byte/file caps and request rate in turtle-net, on top of the project read caps | caps in `turtle-net/src/main.rs` |
