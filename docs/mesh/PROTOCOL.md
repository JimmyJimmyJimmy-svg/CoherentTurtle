# turtle-mesh-1

A short specification of the protocol Turtle 0.1.4 uses to let two turtles ping each other. It is written for anyone
who wants to build another implementation that can talk to Turtle. The reference implementation is
`core/mesh/mesh.py` (with `core/mesh/ed25519.py`); where this text and that code disagree, the code is what Turtle
does, and the difference is a bug in this text.

turtle-mesh-1 does one thing: two turtles that share a one-use invite code say hello (name, version, public key) and
then ask "are you there?" (ping) and answer "yes, I'm here" (pong). Nothing else is defined. No files, prompts,
results or commands travel over it.

## 1. Carrier: a shared folder

There is no server, listener or network code. Two turtles exchange messages as files in a folder both of them can
read and write: a shared iCloud Drive, Dropbox or Syncthing folder, a USB stick, or one folder on one machine.
Delivery, delay and ordering are whatever the folder service provides.

Layout inside the shared folder:

```
<shared folder>/turtle-mesh/<tag>/a/0000000001.msg     messages written by the inviter (role "a")
<shared folder>/turtle-mesh/<tag>/b/0000000001.msg     messages written by the joiner  (role "b")
```

- `<tag>` = first 24 hex characters of `HMAC-SHA256(secret, "tag")` (lower case).
- A file name is the message's sequence number as exactly 10 decimal digits plus `.msg` (regex
  `^[0-9]{10}\.msg$`). Each side numbers its own messages 1, 2, 3, ... per link.
- Write a message to a temporary file in the same directory (Turtle uses `.<seq>.<random>.tmp`) and rename it into
  place, so a reader never sees half a file.
- Each side writes only its own role directory and keeps at most its 20 newest `.msg` files there (it deletes its own
  older ones). It never deletes the other side's files.
- `turtle-mesh`, `<tag>` and the role directory must be real directories, never symbolic links; a message must be a
  regular file (open it without following links).

## 2. Invite codes and keys

The inviter makes a 32-byte random `secret`. The invite code is

```
"turtle-mesh1-" + lowercase(base32(secret)) with the "=" padding removed
```

Readers remove whitespace, lower-case the code, check the prefix, restore padding and require exactly 32 bytes.
The code is the only shared secret. It should be sent once, person to person, over a channel the two people trust.

Keys derived from the secret (`role` is `"a"` or `"b"`, the role of the writer):

| Purpose | Key |
|---|---|
| encryption | `HMAC-SHA256(secret, "enc" + role)` |
| authentication | `HMAC-SHA256(secret, "mac" + role)` |
| folder tag | `HMAC-SHA256(secret, "tag")`, first 24 hex characters |

Each turtle also has a long-term Ed25519 key pair (RFC 8032). Its **fingerprint** is the first 16 hex characters of
`SHA-256(public key bytes)`, upper case, in four groups of four joined by `-` (for example `944D-DAA6-46CC-4E8B`).

## 3. Sealed message format

```
header = "TMESH1" (6 bytes ASCII) + role (1 byte ASCII "a"/"b") + seq (8 bytes, big-endian unsigned)   = 15 bytes
nonce  = 16 random bytes
ct     = plaintext XOR keystream
mac    = HMAC-SHA256(mac_key, header + nonce + ct)                                                       = 32 bytes
file   = header + nonce + ct + mac
```

- `plaintext` = the message body as JSON, UTF-8, keys sorted, no spaces (separators `,` and `:`).
- `keystream` = `HMAC-SHA256(enc_key, nonce + counter)` for counter = 0, 1, 2, ... (4 bytes, big-endian),
  concatenated and cut to the plaintext length (encrypt-then-MAC).
- The `seq` in the header must equal the number in the file name, and the role must be the writer's role.
- A reader checks size, then header, then the MAC (constant-time compare), and only then decrypts and parses.

## 4. Message types

Every body has exactly the fields listed: `kind`, `at`, and the kind's own fields. `at` is the writer's clock as an
integer of Unix seconds (not a boolean). Any missing or extra field refuses the message.

| kind | fields | rules |
|---|---|---|
| `hello` | `name`, `version`, `pub`, `sig` | `name`: string, 1-40 characters after cleaning (below). `version`: `^[0-9A-Za-z.\-]{1,20}$`. `pub`: 64 lower-case hex (Ed25519 public key). `sig`: 128 lower-case hex. |
| `ping` | `nonce` | 32 lower-case hex (16 random bytes) |
| `pong` | `reply_to` | 32 lower-case hex: the `nonce` of a ping this side sent |
| `msg` (0.1.7) | `text` | at most 500 bytes UTF-8, shown as plain text; needs the current consent text |
| `invite` (0.1.7) | `project`, `part`, `code`, `expires` | a one-time project code, opened only through `project look` |
| `card` (0.1.7) | `model`, `ctx`, `tools`, `avail`, `until`, `sig` | the opt-in ability card. `model`: `small`, `medium`, `large` or `unknown`. `ctx`: one of 0, 4096, 8192, 16384, 32768, 65536, 131072, 262144 (0 = not known). `tools`: a list without repeats drawn from `browser`, `image`, `video`. `avail`: `""`, `free` or `busy` (only when the sender agreed to show it, separately). `until`: Unix seconds, in the future and at most 3 days + 1 hour ahead. `sig`: 128 lower-case hex. |
| `uncard` (0.1.7) | (none) | withdraws the card; the receiver drops it |

**Card signature.** `sig` is the Ed25519 signature by the sender's hello key over
`"turtle-mesh-1|ability|" + tag + canonical-JSON({model, ctx, tools, avail, until})` (sorted keys, no spaces), so a
card is bound to one link and cannot be replayed on another. A receiver checks it against the key it already holds
for the link; a card is a claim about the other turtle, used only to suggest who could take a project part. It never
raises trust: a receiver whose owner rejected, or whose turtle refused, parts given to that turtle stops suggesting it
(on its own side). A sender sends the card only after the owner agreed to its own consent text, only to live links
whose turtle is 0.1.7 or later (not the 0.1.7 test builds 1 to 3, which do not read cards), again when it changes and once a day, and sends `uncard` to every link that had it when sharing is
turned off. A card past `until` is not shown.

**Hello signature.** `sig` is the Ed25519 signature by `pub` over the ASCII bytes
`"turtle-mesh-1|hello|" + tag + "|" + role + "|" + pub`, where `role` is the sender's role. This binds the key to
this link and this side.

**Name cleaning.** Drop non-printable characters and the bidirectional controls U+202A-U+202E and U+2066-U+2069,
collapse runs of whitespace to one space, trim, cut to 40 characters. A name that is empty after cleaning is refused.

## 5. Conversation

1. The inviter makes the code, creates the link in state *waiting* and writes its `hello` (seq 1).
2. The joiner enters the code and the folder, creates the link in state *waiting* and writes its `hello`.
3. Each side reads the other's role directory. The first message accepted on a waiting link must be a `hello` with a
   valid signature; the link then becomes *live* and the sender's key is pinned.
4. On a live link either side may write a `ping`. The other side records it and answers with a `pong` whose
   `reply_to` is that nonce. A `pong` that answers no outstanding ping of ours is refused. Turtle keeps at most the 20
   newest outstanding pings per link.
5. A later `hello` with the same key updates the name and version. A `hello` with a different key never replaces the
   pinned key: the link pauses for good (it can be removed, not resumed) and the owner is told.

Reading: only names matching `^[0-9]{10}\.msg$` with a sequence number above the last accepted one are considered,
in ascending order. Gaps are allowed (the folder service may lose or delay files); a gap is recorded, not refused.
Other files in the folder (sync-tool placeholders, conflict copies) are ignored.

## 6. Limits (per link)

| Limit | Value |
|---|---|
| sealed message size | at most 2048 bytes |
| directory entries looked at per pass | 4096 |
| message files read per pass | 64 |
| messages accepted per day | 200 (the rest wait for the next day) |
| messages written per day | 100 messages, counted and saved before each file is written |
| refused files per day before the link pauses itself | 20 |
| own files kept in the shared folder | 20 newest |

Days are UTC calendar days.

## 7. What an implementation must refuse

- Anything larger than 2048 bytes or shorter than header + nonce + MAC + 2 bytes.
- A header with the wrong magic, the wrong role, or a sequence number that differs from the file name.
- A message whose MAC does not check out; never decrypt or parse it.
- A body that is not UTF-8 JSON, has an unknown `kind`, or any field missing, extra, of the wrong type or size.
- A `hello` whose signature does not check out, and any non-hello message before the first accepted `hello`.
- A `pong` that answers no ping this side sent.
- Files that are not regular files, directories on the path that are symbolic links, and file names outside the
  pattern.
- A changed public key on a link (pause the link; never accept the new key on it).
- Any attempt to treat a message as more than data. An incoming message is parsed and recorded. It must never run
  anything, open or write files outside the mesh's own folders, change a setting, or reach the turtle's model.

Refused files are recorded and not read again.

## 8. The record

Each turtle keeps its own append-only record (`ledger.jsonl`) of every hello, ping and pong it sent and received
and every local action (on, invite, join, block, remove, pause, refused files). It is never sent anywhere. Turtle's
format, for implementers who want a compatible record:

```
row = {"at": ISO-8601 UTC, "link": id or null, "dir": "in" | "out" | "local", "kind": ..., "result": ...,
       ...fields, "prev": previous row's h (64 zeros for the first row)}
row["h"] = SHA-256 hex of (prev + JSON of row without "h", keys sorted, default separators)
```

Sent and received message rows carry `seq`, `bytes` and the SHA-256 of the sealed file, never its contents. A reader
recomputes the chain; a break is shown, not hidden. No implementation keeps a score of other turtles: the record
says what happened on this side only.

## 9. Consent and control (expected of any implementation)

The mesh is off until its owner has read an explanation of what is shared and agreed to it; if the explanation
changes, nothing is read or sent until they agree again. The owner can always block, remove or pause a link, pause
the mesh, or leave it and delete keys, links and record, without the other side being reachable. Blocking or
leaving removes this side's own files from the shared folder.

## 10. Contact cards

A contact card is `{"protocol": "turtle-mesh-1", "name", "public_key", "fingerprint"}` (from
`organism mesh card --json`). A card is not a link: it lets a person recognise a turtle's key, nothing is sent to
it and it cannot be pinged. Turtle lists Jimmy, the Originator turtle run by Turtle's creator, as a card when the
mesh is turned on (`core/mesh/jimmy.json`); it has no special powers and can be removed.

Since 0.1.8 Jimmy's card may also carry `net`, Jimmy's transport binding signed by Jimmy's key (NET.md section 9).
With it, and only after the person's own separate yes ("Connect to Jimmy"), the card becomes an ordinary internet
link: the link secret travels in a knock to Jimmy's door, and the link then carries hello, ping, pong, card and uncard
notes exactly as in section 4. `msg` and `invite` notes are not kept on this link, either side.

## 11. Known limits

- **The invite code is the whole secret.** Anyone who sees the code before the intended person uses it can join in
  their place (the first turtle to answer is pinned). Send codes privately; if someone else answered, remove the link.
- **No forward secrecy.** Message keys come from the one invite secret for the life of the link. Someone who later
  learns the code can read old messages still in the folder.
- **Metadata is visible to the folder service**: that a `turtle-mesh` folder exists, how many messages, their sizes
  and times.
- **Pings are not signed.** Only `hello` carries a signature; pings and pongs are authenticated by the link's shared
  key, so either holder of the code could have written them.
- **The keystream is HMAC-SHA256 in counter mode**, chosen so the reference implementation needs only a language's
  standard library. It is not a standard AEAD construction.
- **The reference Ed25519 is not constant-time.** It is only used to sign and check hellos that travel as files, where
  no one can time it remotely.
- **Delivery is best effort**: messages can arrive late, out of order or not at all, depending on the folder service.
- **Clock values (`at`) are the writer's claim** and are not checked.

## 12. License

This specification is part of Turtle and is released under the same license as the repository (Apache License 2.0,
see `LICENSE`). You may implement turtle-mesh-1 in any software, open or closed. An implementation that talks to
Turtle should say it implements turtle-mesh-1 and should follow sections 7 and 9.
