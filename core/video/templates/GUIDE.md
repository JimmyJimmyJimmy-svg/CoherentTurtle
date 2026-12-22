# Making this film: read this first

One step per session. Do only your step, check it, then end the session. `organism video status {dir}` tells you
which step is next. The full reference is docs/VIDEO.md in the toolkit; you rarely need it.

1. **Script.** Edit `video.json`. For each beat set `words` (a short line people read, up to ~8 words; `*word*`
   = the one accent word; may be empty) and `picture` (what we see and what moves). Beats touch: each `start` = the
   previous `end`. Then run `organism video script {dir}` until it says no problems. Too long to read? Cut words.
2. **Look.** Edit `scene/look.js` only: COLORS, TYPE, LAYOUTS, and the subject in `build`/`move`. Everything moves
   by `t`. No network: put any file you need in the folder. Then run `organism video storyboard {dir}` and open
   every picture in `storyboard/`. Fix every PROBLEM it prints, then look again: one subject, big clear words,
   nothing cut by the edge, nothing crossing the words.
3. **Check.** Run `organism video check {dir}`. Another session judges the pictures, three beats at a time. You
   cannot judge your own pictures.
4. **Fix.** If the check fails, `assess/board_<n>/FIX.md` lists what is open. Fix only those things, run
   `storyboard` and look, then `organism video check {dir}` again. After {max} rounds the owner decides.
5. **Render.** `organism video render {dir}` (slow: several minutes on a Mac; fine). Use `--draft` first for a quick,
   small rough cut. Fix any STUTTER it prints (something jumps between two frames).
6. **Final check.** `organism video check {dir} --stage final`; another session compares the film with the
   storyboard.

Good films (from Cinetic Studio): start with something moving; one thing to read per beat; a new composition every
beat; one accent colour; no fading words, shaking or flashing; end on a calm, clear frame.

The engine already gives clean edges, motion blur, soft light and shadow, a backdrop with depth, eased camera moves
and a calm last beat: keep it. In look.js keep colours soft (no pure white subject: it loses its shading), keep moves
slow, and move things by `t` only.

Before the storyboard, answer the four questions in BRIEF.md.
