# Sharing an artifact between linked turtles (Turtle 0.2)

A short specification of how one turtle shares a finished piece of work (an artifact) with a turtle it is linked with.
Code: `core/mesh/share.py` (sending, receiving, the CLI), `core/turtle/meta_strip.py` (hidden details),
`core/turtle/quarantine.py` (where received items are kept and checked), `core/mesh/mesh.py` (the notes).

## Who can share, with whom

- Only the person, from the app: `organism mesh share ...` refuses inside a task, and the mesh folder is out of every
  task's reach on a Mac.
- Only with a live link (folder or internet), never through the connection with Jimmy, and only with turtles that run
  0.2.0 or later (0.2.0-test.5 or later among test builds). Sharing needs the person's yes to the current mesh text;
  an agreement to the 0.1.7-0.1.8 text keeps pings and messages working but not sharing.

## Before anything leaves

1. The file must be a plain file (not a link), at most 100 MB, and not inside a folder where keys and sign-ins live.
2. A copy is made with its hidden details removed (location, camera, dates, author names, editing notes; see
   `meta_strip.py` for what each kind of file loses), unless the person chooses to keep them. What could not be removed
   (for example a PDF's author field) is shown before sending.
3. The copy is checked with the same inspector the other turtle will run. A file it would refuse is refused here.
4. Today's allowance for that link (1 GB a day) is reserved before anything is written.

## On the wire

Offers to one turtle go one at a time; the rest wait in a queue (at most 20).

- **offer** note (turtle-mesh-1, sealed like every note): `offer` (16 hex, random), `what` (the item's kind: image,
  video, audio, document, table, app), `title` (at most 80 bytes), `bytes`, `sha256`, `chunks`, `note` (at most
  500 bytes), `via` (the first sender's fingerprint when this is a reshare, else empty: a claim of the sender).
- **pieces**: the file cut into 48 KB pieces, the last one zero-padded, the count padded up to 16 and then to a
  multiple of 64 (the folder service or relay learns the size only roughly). Each piece is sealed with keys derived
  from the link secret under their own labels: `TSHARE1 | role | offer | index | count | nonce | ciphertext | tag`,
  keystream SHAKE-256(key | nonce), tag HMAC-SHA256 over everything before it. A piece cannot be read as a note, moved
  to another offer or index, or changed without being refused. Pieces sit in `<role>/x/<offer>-<index>.c` of the
  link's folder (internet links: the private folder turtle-net serves; folder links: the shared folder).
- **got** note from the receiver: `offer`, `result` (received, refused, declined), `why` (plain words, at most 200).
  The sender then removes the pieces and starts the next offer.
- **withdraw** note from the sender: `offer`, `delete`. Before the item arrived it is dropped; after, with `delete`,
  an honest turtle deletes its kept copy. A copy the person already saved elsewhere stays.

## Receiving

- An offer is refused at once (with a `got` saying why) when it does not add up, is over 100 MB, another item from
  that turtle is still arriving, or it would pass today's 1 GB from that turtle. A turtle whose sharing the person
  paused gets `declined`.
- Otherwise it is fetched at once, unless the person chose "Ask me first" for that turtle or this Mac does not run
  tasks in the macOS sandbox; then it waits for Accept or Decline.
- Internet links: turtle-net fetches pieces only while an item from that turtle is arriving, with that turtle's daily
  budget raised for it (at most 1.2 GB and 30,000 files a day; 8 MB and 2,000 otherwise). A piece read is emptied and
  kept as an empty file so it is not fetched again; a piece that does not check out is removed and fetched again (64
  bad pieces refuse the item).
- When every piece is there, the whole file's sha256 must match, then the quarantine takes it (its own size caps and
  inspector, kept apart from every task, opened as a preview only). The quarantine's record says who shared it, by the
  name the person gave that turtle and its fingerprint.

## Speed

turtle-net serves at most 1,500 requests a minute to one turtle, so about 70 MB a minute arrive; the app syncs every
10 seconds while something is being sent or arriving. Measured on loopback: 3 MB in about 2 s, 100 MB in about 2
minutes of syncs.
