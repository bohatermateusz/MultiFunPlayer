# Film minute scripts for Pani

What Pani says in a film, minute by minute: `<film>.script.json` next to the video (the share in
`persona.narration.scene.dirs`). `scene.py` loads it, `controller.py` speaks it (see `tests/test_film_script.py`).

## The file
- `variants` A, B, C (and any further ones, D, E ... up to H, written by others): the slots of the film (`t` seconds, `kind` line / cum_soon / cum, `act`, `theme`, `line`). Pani says
  each slot word for word at its second; a slot she cannot say within `narration.script.late_seconds` (8) passes.
- `stories` A, B, C: `family` (one of `families.json`, a different one per variant), `premise`, `arc` (4-6 bank themes).
- `orders` (with the `done` words that earn the reward), `confessions` ("Wyznaj na głos: jestem ..."), `suggestions`
  ("Lubisz to. ..."), per variant, in story order. `scene.script_orders` places them in the plain slots of the
  variant - the same slots every time, so the preview shows them: order, confession, suggestion, order, ...

## Choosing the story
- Each viewing of a film plays the next variant (A, B, C, D, E ..., A); the counter is `script_state.json` (0 = A, 1 = B ...).
  A file with more variants needs nothing else: the player takes every variant it finds, its story, orders, confessions
  and suggestions; new ones join the rotation at once.
- By voice, no wake word needed: "zmień scenariusz", "inny scenariusz", "następna historia", "scenariusz B", "wariant C",
  "scenariusz de", "scenariusz piąty" / "numer 5" (A-H by letter, its Polish name or its number). A letter the film
  does not have: she says so and takes the next story.
  Pani says the new premise and the film goes on with that story from the current minute.
- Preview: `python scene.py "<film>.mp4" --variant B` (from tools/voice-control). `>>` order, `!!` confession, `~~` suggestion.

## Settings (`persona.narration.script` in commands.json, all optional)
`enabled` (true), `late_seconds` (8), `orders` (true), `order_films` (null = every film, or a list of stems),
`order_share` (0.7), `order_min_gap` (2 slots), `reward_tail_share` (0.35: how many orders say that they pay).

## Making scripts (the work folder: `FILM_SCRIPTS_WORK`, default `F:\sm-audit`)
1. `dossier.py` - one dossier per film (Stash data, frame audit, timeline) into `stories/dossier/` (needs the audit data).
2. `draft.py` - `scripts/bank_by_theme.json` (every bank theme with its lines, from commands.json + lines_pool.json) and
   `scripts/drafts/<stem>.json` (the slots: a line every 30 s, a slot 8 s before and 1 s after every cum, act and screen).
3. Write `scripts/out/<stem>.script.json` by the rules in `BRIEF.md` (feminine address, consent frame, cast size, no
   repeats, each variant its own fantasy family, orders / confessions / suggestions).
4. `python3 validate_script.py [out/<stem>.script.json ...]` - must say OK for every file (exit 1 otherwise).
5. `python publish.py [stem ...]` (Windows Python) - copies to the share and compares every copy byte for byte
   (`--check` only compares). It never overwrites a share file that has variants out/ lacks (stories added straight
   on the share by someone else): those are SKIPped - run `python publish.py --pull` first, which copies such files
   (and anything newer on the share) into out/, keeping the replaced local copy in out/.pulled/. `--force` overrides.
   Restart voice-control after code changes; new script files are read when a film starts.
6. The share is a git repository (no remote, videos ignored): after publishing, `git -C \\192.168.0.104\private-media\vrMyBook3
   add -A` and commit. The validator checks A-C by all rules and D+ by form and language (each needs its story entry).
