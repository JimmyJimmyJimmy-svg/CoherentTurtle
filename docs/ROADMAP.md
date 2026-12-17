# Roadmap

Ideas the turtle is meant to grow into. Nothing here is built yet; the single-device app comes first ("let's make sure
we have the best possible local model agent app").

## Networked turtles (one turtle per device, swarming across devices)

First step shipped in 0.1.4: opt-in pings between turtles over a shared folder (`organism mesh`, docs/TURTLE.md
"Turtle mesh"). Sharing walls or tasks is not in it yet.

The idea, in the owner's words: *"Turtles can be networked incredibly easily by just using our wall framework -- have a
shared subdir for walls that each networked device keeps a copy of, and then turtles can be swarmed across multiple
devices."*

What it would mean: each device keeps running its own turtle, one task at a time, on its own models and folders. The
turtles talk only through a shared walls folder that every device keeps a copy of. A turtle on one device writes a
request into that folder, a turtle on another device picks it up, and the answer comes back the same way. No device
reaches into another device's files. Devices are separate (disjoint) parts joined only through walls, so a slow or
offline device does not stop the others.

Open questions, to answer before building (recorded, not answered):

- **How the shared folder is kept in sync**: any folder-sync tool the owner already uses (iCloud Drive, Syncthing,
  Dropbox, a network share), or sync built into the turtle.
- **Conflicts**: walls must stay append-only and conflict-free when two devices write at the same moment and a sync
  tool merges their copies (one file per message, unique names, never edited in place).
- **Device identity and signing**: which device wrote a wall, and proof that it did. The urgent-message HMAC
  (`.organism/urgent_hmac.key`) already exists for one organism; devices would need their own keys and a way to
  trust each other's.
- **Which turtle takes which wall**: addressing a device by name, letting any free turtle claim a request, and making
  sure a claim is seen by the others before two turtles do the same work.
- **One task at a time per device**: networking must keep each turtle's own one-at-a-time queue; a request from
  another device waits its turn like any other.
