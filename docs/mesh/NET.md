# turtle-mesh-2 over the internet: turtle-net and pairing codes

Status: **Turtle 0.1.6 milestones N1 + N2 + N3, PRELIMINARY.** Built and tested on one Linux machine on loopback
only; N3 adds pings over turtle-net, one consent, code-first connect and the app screens (section 8). No public
hives yet (N5). The turtle relay (N4) is section 4. Written by one session of one model; the
independent check is the 0.1.6 release gate (N6). Implementation: `core/mesh/turtle-net/` (Rust), `core/mesh/net.py`,
the internet-carrier section of `core/mesh/project.py`. Tests: `tests/runtime/test_mesh3.py`. Connect to Jimmy
(0.1.8) is section 9 (`tests/runtime/test_mesh_jimmy.py`).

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
  `pair_open`, `pair_join`, `pair_result`, `stop`; since 0.1.8 also `knock`, `knocks`, `seen` (section 9).
- **Lifetime.** `net.py` starts turtle-net only while projects are on, internet connections are agreed to (section
  5), and an internet project, a turtle linked by code or a waiting code needs it; otherwise it stops it. With the
  mesh off nothing listens. turtle-net writes `turtle-net.pid` and exits by itself when its control socket is removed
  or replaced or its program file is gone (app deleted); `net.py` stops a stale copy (program name checked) before
  starting a new one, and the app stops it on quit (0.1.6.1).
- **Relay only (hide my address).** Setting `relay_only` (or `TURTLE_NET_RELAY_ONLY=1`): turtle-net opens no UDP
  socket at all and every connection goes through **our own relay setting**, never through a relay a peer names in its
  binding, so peers never learn this Mac's address (0.1.6.1; in 0.1.6 the peer's relay was dialed, which a linked
  peer could point at its own server).
- **Which relay a peer is dialed through (0.1.6.1).** A binding names the peer's relay, but turtle-net uses it only
  if it is on the allow-list `--peer-relay` (`net.allowed_relays`: the bundled turtle relay and the owner's own
  setting); otherwise it dials through our own relay. A relay the owner sets must be `https://` with a public DNS
  name: no IP address, no `localhost`, no local-network name (`project.relay_ok`); a setting saved by 0.1.6 that
  fails this is ignored (shown as `relay_ignored`). The check is on the name only: a public name that resolves to a
  private address (for example a wildcard DNS service) is not refused; only the owner can set it. Environment overrides (`TURTLE_NET_RELAY`) are for tests on one
  machine and are not checked.
- **Pull limits (0.1.6.1).** Peers are pulled in parallel; one pull stops after 40 s (connect, list, files) or after 3
  timed-out or failed answers and reports `partial`; a timed-out or failed request counts against the peer's daily file
  cap like a received file (empty files and files gone since the listing are skipped). `project sync` and `mesh sync`
  read what is already here even when the pull fails; the ping pull runs without holding the project lock.

## 3. Pairing by code

A code looks like `4721-amber-falcon`: a **nameplate** (handed out by the rendezvous, single use; 1-9999 for turtles
that ask with `{"op":"open","v":2}` (0.1.7 and later), 1-999 for a plain `open`, which 0.1.6 turtles send) and two words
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
(2 MiB burst), plus the rendezvous as an iroh endpoint: at most 900 open slots, at most 3 waiting codes per endpoint,
10 opens per endpoint per minute, and a claim budget of 30 per endpoint per hour where a hit costs 1 and a guess at an
empty nameplate costs 10 (0.1.7, review F3: one id gets 3 wrong guesses an hour; an honest joiner can mistype twice).
The request line must arrive within 10 s (F12). 256 KiB per direction per pairing. Nothing on disk except its own key;
no addresses logged. The rendezvous sees endpoint ids only, so the per-address limit lives at nginx on the relay
WebSocket (`location /relay`: 10 new connections a minute per address, burst 10); each endpoint id needs its own
WebSocket. Many addresses together can still use up codes; nothing at this layer stops that.

**A turtle's own listener (0.1.7, F9/C9).** At most 16 incoming handshakes run at once (more are refused at once and
counted as `refused_busy` in `status`), each bounded by 10 s. iroh 1.7 starts QUIC NAT traversal before the allow-list
check (iroh `endpoint/hooks.rs`), so a stranger who dials this Mac may learn its direct addresses and make it send
probes to an address the stranger names before it is refused; iroh 1.7 has no switch to turn that off for incoming
connections. **Hide my internet address** (relay only) opens no UDP socket, so nothing is probed. Only one pull per
peer runs at a time (the background pull and the app's sync wait for each other).

**The turtle relay (N4)** is the bundled default: its address and rendezvous id are in
`core/mesh/relay_default.json`. It runs on a machine of its own that holds nothing else, built from
`core/mesh/relay-host/` (the same files anyone can use to run their own, below):

- `turtle-net relay` on loopback only (`127.0.0.1:3340`), as a systemd service with a throwaway user and a sandbox;
  its only file is the rendezvous key, so the id survives restarts.
- nginx in front: TLS from Let's Encrypt (certbot), at most 16 connections and 30 requests a minute per address
  (`429` above that), no access log, errors to the journal only. Any other host name, or the bare address, gets nothing.
- Open ports: 443/tcp (the relay), 80/tcp (ACME challenge and a redirect only), SSH. No UDP: this relay offers no
  QUIC address discovery, so turtles learn their public address from the peers they reach directly.
- Logs: the journal is kept in memory only (2 days at most), no syslog files, fail2ban keeps its state in memory.
  The relay itself logs nothing about connections; nginx passes it no client addresses.
- Monthly byte budget (`budget.sh`, every 5 minutes): interface totals only. Above the cap (default 1,000 GB) the
  relay stops until the next month; direct connections between turtles keep working.

**Run your own.** On Debian 12 with a DNS name pointing at the machine: build turtle-net with
`cargo build --release --locked --features relay`, copy `core/mesh/relay-host/` and the binary over, and run
`install.sh <host name> <binary>` as root. It prints the setting for turtles: `https://<host>/#<rendezvous id>`
(Settings > Turtle mesh > Advanced > Relay). Everyone in a project should use the same relay.

**Cross-network test.** `TURTLE_NET_TEST_RELAY=https://<host>/#<id> python3 tests/runtime/test_mesh3.py` runs the
suite through that relay with every turtle relay-only (the two tests that need a local relay process are skipped).
Mac CI runs it against the bundled default once its name resolves.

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
- **Rendezvous limits are per endpoint id**, which costs nothing to make. On the turtle relay the host caps each
  address at 16 connections and a waiting code ends when its opener disconnects (so about 48 waiting codes per address out of 900); someone with many addresses can
  still use up waiting codes (denial of pairing), not guess them.
- **Bindings are not yet rotated** by members themselves; the convener's next manifest carries what it has. Expiry
  is a year. Rotation by a member is N3/N5 work.
- **Changing the relay** (Advanced) changes the relay named in new bindings only; turtles already linked keep the
  relay they were given until bindings are renewed (member rotation is N5 work). Direct connections are unaffected.
  A peer whose relay is not on our allow-list (for example one that runs its own relay) is dialed through our relay:
  if neither a direct path nor our relay reaches it, the link waits.
- **Mac build.** turtle-net is built from the lock (`--locked`) in Mac CI by `mac/build/build_app.sh`, placed in
  `toolkit/bin/turtle-net` and signed with the rest of the toolkit (ad-hoc until Developer ID). The first compile and
  the first macOS run of it are the first Mac CI run after a push (no Swift or macOS on the box).
- `cargo deny` (`core/mesh/turtle-net/deny.toml`) and `cargo audit` run in Mac CI (informational steps); not on
  this box. Dependency licences were listed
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

## 8. N3: pings over turtle-net, one consent, code-first connect

**One consent.** `organism mesh consent --json` returns three short lines (what a person reads before agreeing; the
two disclosures the protocol review required up front: peers see the Mac's internet address, and the Mac accepts connections
only from them while needed) and, behind them, the full texts of pings (EXPLAIN), projects (project.py EXPLAIN) and
internet connections (NET_EXPLAIN). `organism mesh on --agree-all V --name N` (V = hash of the lines and the three
versions) agrees to all three: each part records its own version, so project consent values do not change. A turtle
that agreed to the 0.1.4-0.1.5 ping text keeps its folder links (`EXPLAIN_PRIOR`); internet links need the current
text, asked once as one line + Agree (`status.consent.new_line`). `mesh off` / `mesh on` is the switch (pings paused,
projects off, turtle-net stopped; keys and records stay).

**Code-first connect.** `organism mesh connect invite` opens a code (same rendezvous and SPAKE2 as projects) whose card
is a **ping card**: name, mesh-1 key, a transport binding signed by that key, and the link secret. `connect join
--code C` sends one **join card** holding both the joiner's ping card and its project card (it cannot know which kind
of code it typed); the inviter keeps the part it asked for (`net.unwrap`). A ping code makes a link at once; a
project code returns the invitation to read (then `project join --code C --agree H`). The other turtle's key came
inside the code-locked channel, and its first hello must carry the same key (else the link pauses): that is the
fingerprint check that the code allows, done automatically, shown as **Paired by code** (it proves the other side had
the code, not who they are: compare fingerprints with the person to be sure; called Verified in 0.1.6). Project join requests from a code-paired turtle are
marked `verified` the same way; the convener's yes is still needed.

**Pings over turtle-net.** An internet link keeps its mailboxes in the private net folder
(`net/turtle-project/<tag[:20]>/<a|b>/`, the layout turtle-net serves) and is listed in turtle-net's allow-list
(`mesh.net_links`, merged with the projects' list in `net.config`). Messages, sealing, caps and checks are those of
turtle-mesh-1, unchanged. A blocked, paused or removed link, or an expired binding, leaves the list at once
(`net.settle` after every such command); when nothing needs turtle-net it stops.

**Settings (optional).** `organism mesh settings [--relay URL#RENDEZVOUS] [--relay-only on|off]`. Default: direct with
relay fallback, relay from `core/mesh/relay_default.json` (the turtle relay, section 4). The app shows these under Advanced.

**App.** Settings > Turtle mesh: a switch, connections with a status dot and a Paired by code badge, New Connection; Details
(ID, record, full text, leave) and Advanced (relay, Relay only, limits, shared-folder links). The Wi-Fi-style menu:
switch, connections, New Connection, Start a Project, Details. Projects start over the internet by default (shared
folder under More options). Tests: `tests/runtime/test_mesh3.py` (N3 section).

## 9. Connect to Jimmy (0.1.8, PRELIMINARY)

Owner ask (2026-12-23): turtles whose owners turn the mesh on AND say yes to Jimmy appear in Jimmy's mesh view. A turtle
that only turned the mesh on never reaches Jimmy. Tests: `tests/runtime/test_mesh_jimmy.py` (end to end on loopback with
a test Jimmy, plus Jimmy-side checks without the network).

**No relay change.** The relay and rendezvous are untouched (old relays work, nothing new is stored there). The user's
turtle dials Jimmy's turtle-net directly by its endpoint id, through the relay like any peer.

**Jimmy's card.** `core/mesh/jimmy.json` gains `net`: Jimmy's transport binding (`endpoint`, `relay`, `not_after`, `sig`;
the same object as in pairing cards, signed by Jimmy's mesh key with `turtle-mesh-2|transport|`). It is made on Jimmy's
own turtle with `organism mesh jimmy export` (good for a year; it names that turtle's `net/transport.key`, which must
be kept). Without a `net` that checks out against `public_key`, Connect to Jimmy is unavailable ("This copy of Turtle
doesn't have Jimmy's internet address yet").

**Who can answer as Jimmy.** Only the holder of Jimmy's transport key: the QUIC handshake to that endpoint id proves it,
and the binding proves Jimmy's mesh key vouched for that endpoint. The relay forwards encrypted QUIC only. Jimmy's first
hello must then be signed by the key in the card, or the link pauses (as on every link). A card whose binding is signed
by another key, or whose endpoint was swapped under Jimmy's signature, is refused before anything is sent.

**The user's yes.** Its own lines and version (`organism mesh jimmy show`; `JIMMY_LINES` in mesh.py), separate from the
one consent and recorded as `consent.jimmy_link` (the one consent's version and the ping text are unchanged, so nobody
is asked again). What Jimmy sees: the turtle's name, its Turtle version and ID (key fingerprint), whether it is online,
its ability card if the person shares it; never files, prompts, chats or work; Jimmy sees the Mac's internet address
unless Hide my internet address is on. If Jimmy's owner shares Jimmy's ability card, it goes to every joined turtle
(the ordinary card rules: it is sent to every live link).
`organism mesh jimmy connect --agree V` (the app: Settings > Turtle mesh > Connect to Jimmy...) needs the mesh on and
the one consent current.

**The knock.** turtle-net ALPN `turtle-net/knock/1`: one bi stream, one length-prefixed JSON card (at most 16 KiB),
one JSON line back (`{"ok":true}` or `{"error":...}`), then the connection closes. The knock card is
`{"kind":"turtle-jimmy-knock","v":1,"card":<ping card with the new link secret>,"seq":<how far we read Jimmy's notes>}`.
The user's turtle opens the link at once (role a, state waiting, its hello in its outbox, Jimmy's endpoint on its
allow-list) and knocks. Knocks and goodbyes are sent after the mesh lock is released (`net.run_after`), so a slow Jimmy
never holds up other mesh commands. Until Jimmy's hello arrives (or while knocks fail) the turtle knocks again on a sync
after 5, 15, then every 60 minutes (a knock lost when Jimmy's turtle-net restarted is redone this way); once connected,
once a day (Jimmy refreshes it, or re-adds it numbering after `seq`). Status: **Connected to Jimmy** (Jimmy's hello
arrived), **Waiting for Jimmy** with a plain reason (Jimmy could not be reached; Jimmy is not taking new turtles right
now; or, after two knocks with no hello, "Jimmy hasn't answered yet"), **Not connected**.

**Jimmy's door.** Open only on the turtle whose mesh key equals the card's `public_key`, while its mesh is on, agreed,
not paused, and internet connections are agreed (`config` carries `"door": true`; any other turtle refuses the knock
ALPN right after the handshake, like any unknown connection). turtle-net only queues knocks in memory: at most 256
waiting, 10 per knocking endpoint id per hour, 16 KiB each, the request within 10 s. The toolkit drains them on every
sync (`knocks`) and checks each: exact fields, the ping card's signature and binding, the knock came from the endpoint
the binding names, not Jimmy's own key, not a key Jimmy's owner paused. A good knock makes an ordinary internet link,
**live at once** (the key is proven by the knock), marked **Joined via Jimmy**; Jimmy says hello. Refused knocks are
counted (`jimmy.refused_today` in status), not written to the record one by one, and the list is saved once per pass.

Caps, because identities cost nothing:
- **300 new joiners a day, 1,000 held.** When 1,000 are held, a new joiner takes the place of the oldest one that
  never once reached Jimmy, else of one offline for over a week; if there is none, Jimmy is full. A joiner that never
  reached Jimmy is removed after 2 days, one that did after 30 days of silence; knocks do not count as being heard
  from (anyone can knock), so daily re-knocks cannot keep a fake joiner alive. When the day's joins are used up or
  Jimmy is full, `config` carries `"door_full": true` and turtle-net answers knocks from new turtles at once with
  "Jimmy is not taking new turtles right now" (joined turtles' own knocks still pass), which the user sees.
- **Small budgets per joiner** (turtle-net per-peer `day_bytes` 64 KiB, `day_files` 64, `max_file` 4 KiB, set by the
  toolkit for joined links only; other links keep 8 MiB, 2,000 files, 64 KiB). Jimmy keeps a joiner's newest 8 notes,
  no `msg` or `invite` notes, and deletes any other file in its mailbox.
- **Load.** turtle-net pulls at most 32 peers at once; a joiner quiet for an hour is pulled every 15 minutes
  (`pull_every`) until it reaches Jimmy again; at most 8 knock connections are served at once after the handshake (on
  top of the 16 handshakes); the `seen` and pull-time maps keep only listed peers.

Nothing a joiner sends can run anything or change a setting (section 4 of PROTOCOL.md).

**Online, offline, gone.** turtle-net records when each listed peer last asked it for anything (`seen`); a joined
turtle's turtle-net pulls Jimmy every 30 s while the user's Turtle runs. Jimmy shows it **online** (green) if it reached
Jimmy, or a note arrived, in the last 5 minutes, else **grey: Offline, last seen ...**. A turtle not heard from for 30
days is **removed** (it re-joins on its next daily knock).

**Ways out (user side).** Disconnect (`jimmy disconnect`), turning the mesh off or pausing it, pausing the Jimmy
contact (block), Remove Jimmy, and Leave each send a **goodbye** through the door: `{"kind":"turtle-jimmy-bye","v":1,"pub","tag","at","sig"}`, signed by the
user's mesh key with `turtle-mesh-1|jimmy-bye|`; Jimmy removes that link only if the signature matches the link's key.
The goodbye is not a mesh-1 note kind, so no older turtle ever receives an unknown kind. It is sent only if turtle-net is
already running (it is not started just to say goodbye). Whether or not Jimmy is reachable, the link is then cut on the
user's Mac (its notes removed, Jimmy dropped from the allow-list, the contact card kept). Off and pause keep the yes:
turning the mesh back on reconnects; a paused Jimmy contact stays paused here and Resume joins again; Disconnect,
Remove Jimmy and Leave withdraw the yes.
If Jimmy never heard the goodbye, the turtle shows grey on Jimmy's side and is removed after 30 days, or replaced at
once if the same turtle joins again.

**Known limits.**
- Jimmy's endpoint id is in every copy of the card, so anyone can start a handshake with Jimmy's Mac; the 16-handshake
  cap and the knock caps above bound the cost, and the section 4 note about iroh NAT traversal applies to Jimmy's
  Mac in full. Jimmy should run with Hide my internet address on.
- Knock caps are per endpoint id, which costs nothing to make; many ids can fill the 256-knock queue between syncs
  or use up the 300 joins a day (denial of joining for that day; real users are told "not taking new turtles" and
  retry hourly). Fake joiners cannot hold the 1,000 places: ones that never reach Jimmy make room. A fake that runs a
  real turtle-net and keeps pulling is, to Jimmy, an online turtle. Nothing a joiner does reaches past its own link.
- Jimmy still pulls every active joiner every 30 s (32 at a time); with hundreds of active joiners that is a lot of
  connections from one Mac. Not measured.
- `organism mesh jimmy export` must be re-run and the card shipped again when the binding nears its year, or if
  Jimmy's `net/transport.key` is lost; old copies of Turtle then show Waiting for Jimmy until updated.
- The ping explanation's "Jimmy" section ("Nothing is sent to Jimmy and Jimmy is not told") is unchanged: it is hashed
  into the ping version, and changing a word would ask every turtle to agree again (messages and the one consent need
  the current version). It stays true until the separate yes, whose own text says what Jimmy sees. Adding the
  "unless you choose Connect to Jimmy" clause needs that version bump (owner's call).

| Rule | Change | Test (test_mesh_jimmy.py) |
|---|---|---|
| NB-15 the gateway is code | Jimmy's turtle accepts one more ALPN, only on Jimmy, only knocks, queued as data for the toolkit's checks | `test_a_fake_jimmy_is_refused` (door closed elsewhere, knock from a wrong address refused) |
| NB-12 the kill is ours | Disconnect / off / remove / leave cut the link locally even if Jimmy is unreachable | `test_cut_here_even_when_jimmy_is_unreachable_and_offline_jimmy_shows_waiting` |
| NB-8 key is continuity | Jimmy is recognised by the bundled key only; a different key or a moved binding is refused | `test_a_fake_jimmy_is_refused` |
| NB-14 intake within capacity | Knock queue, per-id and daily join caps, 1,000 held with room made from never-online joiners, small per-joiner budgets, pull back-off, no messages kept | `JimmyChecks.test_daily_and_total_caps`, `test_full_jimmy_makes_room_from_never_online_joiners_first`, `test_paused_joiner_is_never_replaced_and_joiners_get_a_small_budget`, `test_a_refused_join_is_explained_on_the_users_side` |
