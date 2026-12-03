"""What is happening in the video right now, so her narration can follow it.

MultiFunPlayer (Buttplug output target, "media status to port") sends the current media path, position and
play/pause state over UDP once a second. Next to each video there may be <video>.timeline.json: the film cut into
intervals (oral / rear / both / none, which machine works), each with an intensity, cum moments and per-minute tags.
SceneTracker reads both and answers two questions:

  now()      -> the act on screen at this moment ({"act", "intensity", "tempo", "group", "summary", ...}) or None
  pending()  -> a key moment that should be commented at once (a new act, the seconds before a cum, the cum itself,
                the machine clearly speeding up or slowing down)

Acts are what she can talk about, seen from her side (the front machine is her mouth, the rear one her hole):
oral, fucked, both_ends, played, tease, and around a cum: cum_soon, cum_mouth, cum_on, cum_inside.
The tempo comes from the film's stroke scripts (<video>.suck.funscript for the front, .rear.funscript for the rear):
strokes per minute of the machine that works now -> still / slow / medium / fast / max.
No file, a paused video or no news from the player for a while -> no scene: narration goes on as before."""
import bisect
import json
import os
import re
import socket
import threading
import time
import urllib.parse

ACTS = ("oral", "fucked", "both_ends", "played", "tease")
CUM_ACTS = {"mouth": "cum_mouth", "face": "cum_on", "body": "cum_on", "ass": "cum_on",
            "inside_vagina": "cum_inside", "inside_anus": "cum_inside"}
KIND_ACTS = {"oral": "oral", "rear": "fucked", "both": "both_ends"}
PLAY_TAGS = ("toy", "fingering", "handjob", "masturbation", "cunnilingus", "titjob", "footjob")
TEMPOS = ("still", "slow", "medium", "fast", "max")
STROKE_SCRIPTS = {"front": (".suck.funscript", ".funscript"), "rear": (".rear.funscript",)}
DEFAULTS = {
    "stale_seconds": 5.0,        # no packet for this long -> the player is gone, no scene
    "act_min_seconds": 6.0,      # a new act is announced once it has lasted this long
    "act_event_window": 20.0,    # ... and no later than this after it began
    "cum_soon_window": [12.0, 4.0],  # seconds before a cum when "he is about to" may be said
    "cum_window": 6.0,           # seconds after a cum when "now" may be said
    "cum_act_seconds": 25.0,     # how long after a cum the scene counts as that cum
    "tempo_levels": [10, 50, 85, 115],   # strokes per minute where slow / medium / fast / max begin
    "tempo_window": 6.0,         # seconds of the script the tempo is counted over
    "tempo_hold": 4.0,           # a new tempo is a key moment once it has lasted this long
    "tempo_event_gap": 40.0,     # ... and not sooner than this after the last one
}


def scene_theme(act, labels=None):
    """the pool "theme" of an act's scene bank: "scena: <act> - <what is happening to her>" (the part after " - "
    is what the model reads when it writes more lines for it)"""
    label = (labels or {}).get(act)
    return f"scena: {act} - {label}" if label else f"scena: {act}"


def media_stem(path):
    """the video's name without folder and extension, from a Windows path, a POSIX path or a URL"""
    if not path:
        return ""
    text = str(path)
    if "://" in text:
        text = urllib.parse.unquote(urllib.parse.urlparse(text).path)
    name = re.split(r"[\\/]", text.rstrip("\\/"))[-1]
    stem, ext = os.path.splitext(name)
    return stem if ext and len(ext) <= 5 else name


# the scripts scene-map writes next to a film: <film>.<part>.funscript (and <film>.funscript)
SCRIPT_PARTS = ("rear", "rear_width", "rear_depth", "rear_speed", "suck", "suck_speed", "valve", "pump", "lube")


def film_from_scripts(names):
    """the film's name from the scripts MultiFunPlayer loaded ("Film.rear.funscript", "Film.suck_speed.funscript", ...):
    the stem most of them share, or None - for a player that gives no file path (a Stash stream ".../scene/414/stream")"""
    stems = []
    for name in names or []:
        base = re.split(r"[\\/]", str(name))[-1]
        if not base.lower().endswith(".funscript"):
            continue
        base = base[: -len(".funscript")]
        head, _, part = base.rpartition(".")
        stems.append(head if head and part.lower() in SCRIPT_PARTS else base)
    if not stems:
        return None
    return max(set(stems), key=lambda x: (stems.count(x), len(x)))


def find_sidecar(path, dirs, suffix):
    """-> the path of <stem><suffix> next to the video or in one of dirs, or None"""
    stem = media_stem(path)
    if not stem:
        return None
    folders = list(dirs or [])
    if path and "://" not in str(path):
        folders.insert(0, os.path.dirname(str(path)))
    for folder in folders:
        if not folder:
            continue
        candidate = os.path.join(folder, stem + suffix)
        try:
            if os.path.isfile(candidate):
                return candidate
        except OSError:
            continue
    return None


def find_timeline(path, dirs):
    """-> the path of <stem>.timeline.json next to the video or in one of dirs, or None"""
    return find_sidecar(path, dirs, ".timeline.json")


STORY_KEYS = ("story", "any", "none", "oral", "both", "rear", "lick", "cum_soon", "cum")   # story: the plot, told in order
# what the tracker calls an act -> the line list of a film story (<film>.story.json) that fits it
STORY_ACT = {"oral": "oral", "fucked": "rear", "both_ends": "both", "played": "lick", "tease": "none",
             "cum_soon": "cum_soon", "cum_mouth": "cum", "cum_on": "cum", "cum_inside": "cum", "cum": "cum"}


def find_story(path, dirs):
    """-> the path of <stem>.story.json (the film's own story, written for this film) next to the video or in dirs"""
    return find_sidecar(path, dirs, ".story.json")


def load_story(path):
    """<film>.story.json -> {"film", "premise", "cast", "scenarios": [{"name", "about", "lines": {key: [str]}}], "bank": [names]}
    or None. A scenario keeps only the line lists it has (keys of STORY_KEYS) and needs a name and at least one line."""
    if not path:
        return None
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    scenarios = []
    for sc in data.get("scenarios") or []:
        if not isinstance(sc, dict) or not str(sc.get("name") or "").strip():
            continue
        lines = {k: [" ".join(str(x).split()) for x in (sc.get("lines") or {}).get(k) or [] if str(x).strip()] for k in STORY_KEYS}
        lines = {k: v for k, v in lines.items() if v}
        if lines:
            scenarios.append({"name": str(sc["name"]).strip(), "about": str(sc.get("about") or "").strip(), "lines": lines})
    if not scenarios:
        return None
    return {"film": data.get("film"), "premise": str(data.get("premise") or ""), "cast": data.get("cast") or {},
            "scenarios": scenarios, "bank": [str(x).strip() for x in data.get("bank") or [] if str(x).strip()]}


SCRIPT_KINDS = ("line", "plot", "act", "cum_soon", "cum")


def find_script(path, dirs):
    """-> the path of <stem>.script.json (the film's minute-by-minute script, user 2026-11-28) next to the video or in dirs"""
    return find_sidecar(path, dirs, ".script.json")


def load_script(path):
    """<film>.script.json -> {"film", "premise", "arc", "variants": {"A": [slot, ...], ...}} or None.
    A slot is {"t": seconds, "kind", "act", "theme", "line"}; slots without a line are left out, each variant is sorted."""
    if not path:
        return None
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    variants = {}
    for name, slots in (data.get("variants") or {}).items():
        clean = []
        for s in slots or []:
            try:
                line = " ".join(str(s.get("line") or "").split())
                if line:
                    clean.append({"t": float(s["t"]), "kind": str(s.get("kind") or "line"), "act": s.get("act"),
                                  "theme": s.get("theme"), "line": line})
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        if clean:
            variants[str(name)] = sorted(clean, key=lambda x: x["t"])
    if not variants:
        return None
    stories = {}
    for name, st in (data.get("stories") or {}).items():       # 2026-11-28: each variant tells its own fantasy
        if isinstance(st, dict) and str(name) in variants:
            stories[str(name)] = {"family": str(st.get("family") or ""), "premise": str(st.get("premise") or ""),
                                  "arc": list(st.get("arc") or [])}
    orders = {}
    for name, items in (data.get("orders") or {}).items():    # the film's own orders, told in its story (in story order)
        clean = [{"line": " ".join(str(o.get("line") or "").split()), "done": [str(w) for w in o.get("done") or []]}
                 for o in items or [] if isinstance(o, dict) and str(o.get("line") or "").strip()]
        if clean and str(name) in variants:
            orders[str(name)] = clean
    confessions = {}
    for name, items in (data.get("confessions") or {}).items():   # "say who you are in this scene", in story order
        clean = [" ".join(str(x).split()) for x in items or [] if str(x).strip()]
        if clean and str(name) in variants:
            confessions[str(name)] = clean
    suggestions = {}
    for name, items in (data.get("suggestions") or {}).items():   # "lubisz to", "chcesz tego": to her deeper wishes
        clean = [" ".join(str(x).split()) for x in items or [] if str(x).strip()]
        if clean and str(name) in variants:
            suggestions[str(name)] = clean
    return {"film": data.get("film"), "premise": str(data.get("premise") or ""), "arc": list(data.get("arc") or []),
            "variants": variants, "stories": stories, "orders": orders, "confessions": confessions,
            "suggestions": suggestions}


# the variant that plays at every viewing of a film that has it (user 2026-11-29: "z defaultu scenariusz G ... chyba, że
# wyraźnie powiem podczas kontroli głosowej, że chcę inny"); a voice switch holds for that viewing only. None = rotate all.
PREFERRED_VARIANT = "G"


class ScriptRotation:
    """which variant of a film's script plays this time: A, B, C, A, ... per film, kept in a small JSON file"""

    def __init__(self, path=None):
        self.path, self._state = path, None

    def _load(self):
        if self._state is None:
            self._state = {}
            if self.path:
                try:
                    with open(self.path, encoding="utf-8") as f:
                        self._state = dict(json.load(f))
                except (OSError, ValueError, TypeError):
                    self._state = {}
        return self._state

    def next(self, film, names):
        names = sorted(names)
        if PREFERRED_VARIANT in names:   # user 2026-11-29: G, where a film has it, plays every time; others only by voice
            return PREFERRED_VARIANT
        state = self._load()
        i = int(state.get(film, 0)) if str(state.get(film, 0)).isdigit() else 0
        state[film] = i + 1
        if self.path:
            try:
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(state, f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.path)
            except OSError:
                pass
        return names[i % len(names)]

    def played(self, film, name, names):
        """a variant chosen by voice mid-film: the next viewing goes on with the one after it"""
        names = sorted(names)
        if name not in names:
            return
        state = self._load()
        state[film] = names.index(name) + 1
        if self.path:
            try:
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(state, f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.path)
            except OSError:
                pass


# orders only in the films listed in narration.script.order_films; None (the default since 2026-11-28, when every film
# got its own story-fitted orders, confessions and suggestions) = every film
ORDER_FILMS = None
NOT_IN_SCRIPTS = re.compile(r"dziewczynk", re.I)   # words the scripts never use (the bank's orders still had some)
ORDER_ACTS = {"oral": "front", "rear": "rear", "both": None, "lick": None}   # which orders fit the act (None: any)
MOUTH_WORDS = ("usta", "ust", "ssij", "ssać", "połyk", "łyk", "język", "twarz", "gardł", "buzi", "warg")


def order_side(line):
    """an order for the mouth / the face is the front's, any other (pupa, nogi, dziurka) the rear's"""
    low = (line or "").lower()
    return "front" if any(w in low for w in MOUTH_WORDS) else "rear"


def script_orders(slots, persona, key, share=0.7, min_gap=2, own=None, arc=None, confess=None, tail_share=0.35, suggest=None):
    """-> {slot index: {"line", "order", "done", "side", "stage"}}: the plain line slots of a script variant that are her
    orders instead (user 2026-11-28: the orders and their rewards mixed into the scripted story, as before the scripts).
    Picked the same way every time (seeded by film + variant), so the preview lists them at their minutes: about `share`
    (of every second slot at most) of the line slots while something happens (oral / rear / both / lick; never a break or a cum), at least `min_gap`
    slots apart, an order that fits the act (oral -> the mouth, rear -> the body), gentle early and harder late (the
    stage grows with the film), never twice in one variant. Orders come from the refusal bank (with their done words)
    and narration.tasks.by_stage; the reward wording (rewards.tails / head_repeats) is part of the line.
    own: the film variant's own orders (script "orders"), told in its story - then only those, in their order.
    arc: the variant's story themes - its slots are kept for the story, orders go mostly in the asides.
    confess: lines that make her say who she is in this scene ("Wyznaj na głos: jestem ..."), in story order: every
    other order is one of them, without a reward (user 2026-11-28: "za dużo obietnic nagrody"). Of the other orders only
    tail_share say that they pay (the reward still comes for the done word).
    suggest: lines that speak to her wishes ("Lubisz to.", "Chcesz tego.", user 2026-11-28), in story order: with them
    the turns go order, confession, suggestion, order, ..."""
    import random
    n = persona.get("narration") or {}
    tasks = n.get("tasks") or {}
    rewards = tasks.get("rewards") or {}
    demands = ((persona.get("manners") or {}).get("task_demands") or {}).get("tasks") or {}
    if not slots or share <= 0 or not tasks.get("enabled", True):
        return {}
    films = (n.get("script") or {}).get("order_films", ORDER_FILMS)
    if films is not None and str(key).split("|")[0] not in films:
        return {}
    rng = random.Random(str(key))
    end = max(float(s["t"]) for s in slots) or 1.0
    bank = [dict(t, stage=int(t.get("min_stage", 0))) for k in ("machine", "lube", "any") for t in demands.get(k) or []]
    for st, lines in (tasks.get("by_stage") or {}).items():
        bank += [{"line": x, "done": [], "stage": int(st)} for x in lines]
    bank = [t for t in bank if not NOT_IN_SCRIPTS.search(t["line"])]
    if own:
        bank = [dict(o, stage=0) for o in own]
    story = {str(a).lower() for a in arc or []}
    used, out, last = set(), {}, -min_gap
    tails = [x for x in (rewards.get("tails") or [rewards.get("tail", "")]) if x] if rewards.get("enabled") else []
    heads = [x for x in (rewards.get("head_repeats") or [rewards.get("head_repeat", "")]) if x] if rewards.get("enabled") else []
    for i, s in enumerate(slots):
        if s.get("kind") not in ("line", "plot", "act") or s.get("act") not in ORDER_ACTS:
            continue
        roll = rng.random()
        if i - last < min_gap or roll >= (share * 0.35 if str(s.get("theme") or "").lower() in story else share):
            continue
        stage = min(4, int(5 * float(s["t"]) / end))
        want = ORDER_ACTS[s["act"]]
        pool = [t for t in bank if t["line"] not in used and t["stage"] <= stage and (want is None or order_side(t["line"]) == want)]
        near = [t for t in pool if t["stage"] >= stage - 1] or pool          # the stage's own orders first
        if not near:
            continue
        turn = len(out) % (3 if suggest else 2)
        n_conf = len([o for o in out.values() if o.get("confess")])
        n_sugg = len([o for o in out.values() if o.get("suggest")])
        if confess and turn == 1 and n_conf < len(confess):
            out[i] = {"line": confess[n_conf], "order": confess[n_conf], "done": [], "side": "any", "stage": stage, "confess": True}
            last = i
            continue
        if suggest and turn == 2 and n_sugg < len(suggest):
            out[i] = {"line": suggest[n_sugg], "order": suggest[n_sugg], "done": [], "side": "any", "stage": stage, "suggest": True}
            last = i
            continue
        if own and want is None and out:                                      # both ends: the side the last order did not have
            prev = [o for o in out.values() if not o.get("confess") and not o.get("suggest")]
            other = [t for t in near if not prev or order_side(t["line"]) != prev[-1]["side"]]
            near = other or near
        task = near[0] if own else rng.choice(near)                           # the film's own: in story order
        used.add(task["line"])
        line = task["line"]
        pays = rng.random() < tail_share
        if line.lower().startswith("powtórz") and heads and pays:
            line = rng.choice(heads) + " " + line
        elif tails and pays:
            line = line + " " + rng.choice(tails)
        out[i] = {"line": line, "order": task["line"], "done": list(task.get("done") or []), "side": order_side(task["line"]),
                  "stage": stage}
        last = i
    return out


def load_reversals(path):
    """-> the sorted times (s) where a stroke script turns (one stroke = two turns), or None"""
    try:
        with open(path, encoding="utf-8-sig") as f:
            actions = sorted(json.load(f).get("actions") or [], key=lambda a: a["at"])
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return None
    out = []
    for a, b, c in zip(actions, actions[1:], actions[2:]):
        d1, d2 = b["pos"] - a["pos"], c["pos"] - b["pos"]
        if d1 * d2 < 0 and abs(d1) >= 10:
            out.append(b["at"] / 1000.0)
    return out


def load_strokes(path, dirs):
    """-> {"front": [turn times], "rear": [...]} from the stroke scripts next to the video (sides without one left out)"""
    out = {}
    for side, suffixes in STROKE_SCRIPTS.items():
        for suffix in suffixes:
            found = find_sidecar(path, dirs, suffix)
            turns = load_reversals(found) if found else None
            if turns is not None:
                out[side] = turns
                break
    return out


def stroke_rate(turns, position, window=6.0):
    """strokes per minute around a position"""
    if not turns:
        return 0.0
    n = bisect.bisect(turns, position + window / 2) - bisect.bisect(turns, position - window / 2)
    return n / 2 / window * 60


def tempo_of(strokes, act, position, levels=(10, 50, 85, 115), window=6.0):
    """-> (tempo name, strokes per minute) of the machine the act uses (both at once: the faster one), or (None, None)"""
    sides = {"oral": ["front"], "fucked": ["rear"]}.get(act, ["front", "rear"])
    rates = [stroke_rate(strokes[s], position, window) for s in sides if s in (strokes or {})]
    if not rates:
        return None, None
    spm = max(rates)
    return TEMPOS[bisect.bisect(list(levels), spm)], round(spm)


def load_timeline(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("intervals"), list) else None


def cum_moments(timeline):
    """-> sorted [(t, where)] of every cum in the film"""
    out = set()
    for iv in (timeline or {}).get("intervals") or []:
        for c in iv.get("cum") or []:
            try:
                out.add((float(c["t"]), str(c.get("where") or "body")))
            except (KeyError, TypeError, ValueError):
                continue
    return sorted(out)


def act_at(timeline, position):
    """-> the ongoing act (without cum) at a position: {"act", "intensity", "group", "summary", "start", "end"} or None.
    The interval's kind decides (it is what the machines do: front = her mouth, rear = her hole); an interval with
    neither is "played" (hands, toys, a tongue) or "tease" (a pause, talk, undressing) by its minute's tags."""
    for iv in (timeline or {}).get("intervals") or []:
        try:
            start, end = float(iv["start"]), float(iv["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if not start <= position < end:
            continue
        minute = next((m for m in iv.get("minutes") or [] if float(m.get("start", 0)) <= position < float(m.get("end", 0))), None) or {}
        tags = set(minute.get("tags") or [])
        overall = iv.get("overall") or {}
        act = KIND_ACTS.get(str(iv.get("kind")))
        if "spitroast" in tags and act in ("oral", "fucked"):
            act = "both_ends"
        if act is None:
            act = "played" if tags & set(PLAY_TAGS) or minute.get("penetration") == "handjob" else "tease"
        summaries = iv.get("summaries") or []
        return {"act": act, "intensity": str(minute.get("intensity") or overall.get("intensity") or "building"),
                "group": "group" in tags or int(minute.get("people") or overall.get("people") or 0) >= 3,
                "summary": str(summaries[0]) if summaries else "", "start": start, "end": end}
    return None


class SceneTracker:
    """the player's state (fed by the UDP listener, or by feed() in tests) and the timeline of the video it plays"""

    def __init__(self, dirs=None, clock=time.monotonic, options=None, loader=None, strokes_loader=None, story_loader=None,
                 script_loader=None, rotation=None):
        self.dirs = [str(d) for d in (dirs or [])]
        self.clock = clock
        self.opt = dict(DEFAULTS, **(options or {}))
        self.loader = loader or (lambda path: (lambda f: load_timeline(f) if f else None)(find_timeline(path, self.dirs)))
        self.strokes_loader = strokes_loader or (lambda path: load_strokes(path, self.dirs))
        self.story_loader = story_loader or (lambda path: load_story(find_story(path, self.dirs)))
        self.story = None                # the film's own story (<film>.story.json), None when it has none
        self.script_loader = script_loader or (lambda path: load_script(find_script(path, self.dirs)))
        self.rotation = rotation or ScriptRotation()
        self.script, self.variant, self.script_slots = None, None, []   # the minute script and the variant playing
        self._script_done = set()         # indexes of the variant's slots said (or let pass) in this viewing
        self._script_pending = set()      # slots whose second came while the film played: kept until said (user 2026-12-01)
        self.strokes = {}
        self._lock = threading.Lock()
        self.path, self.position, self.playing, self.duration = None, 0.0, False, 0.0
        self._fed_at = None
        self.timeline, self._cums = None, []
        self._done = set()               # key moments already said (or let pass) in this film
        self._act, self._act_since, self._act_announced = None, None, None
        self._tempo, self._tempo_since, self._tempo_from, self._tempo_said = None, None, None, -1e9
        self._sock = None
        self.last_error = None
        self.machine_side = None         # "front" / "rear" from MFP, None until it says

    # ---- input -----------------------------------------------------------------------------------
    def feed(self, path, position, playing, duration=None):
        now = self.clock()
        with self._lock:
            if path != self.path:
                self.path = path
                self.timeline = self.loader(path) if path else None
                self.strokes = (self.strokes_loader(path) or {}) if self.timeline is not None else {}
                try:
                    self.story = self.story_loader(path) if path else None
                except Exception:          # a broken story file must never break the scene
                    self.story = None
                try:
                    self.script = self.script_loader(path) if path else None
                except Exception:          # a broken script file must never break the scene
                    self.script = None
                self.variant, self.script_slots = None, []
                if self.script:
                    self.variant = self.rotation.next(media_stem(path), list(self.script["variants"]))
                    self.script_slots = self.script["variants"][self.variant]
                self._script_done = set()
                self._script_pending = set()
                self._cums = cum_moments(self.timeline)
                self._done.clear()
                self._act = self._act_since = self._act_announced = None
                self._tempo = self._tempo_since = self._tempo_from = None
            elif self._fed_at is not None and abs(float(position) - self._pos(now)) > 5.0:
                self._script_pending = set()   # a seek: the lines jumped over pass, the ones waiting go with them
                if float(position) < self._pos(now):
                    # seeking back: what lies ahead can be said again
                    self._done = {k for k in self._done if k[1] < float(position)}
                    self._script_done = {i for i in self._script_done if self.script_slots[i]["t"] < float(position)}
                    self._act_announced = None
                self._tempo = self._tempo_since = self._tempo_from = None   # a jump is not the machine changing pace
            jumped = self._fed_at is None or abs(float(position) - self._pos(now)) > 5.0
            self.position, self.playing = float(position), bool(playing)
            if duration:
                self.duration = float(duration)
            self._fed_at = now
            if self.playing and not jumped:
                # user 2026-12-01: a line whose second the film reached while playing is never lost - it waits until she
                # can say it (after her own line, in his pause), however long that takes
                for i, slot in enumerate(self.script_slots or []):
                    if slot["t"] <= self.position and i not in self._script_done and self.position - slot["t"] <= 5.0:
                        self._script_pending.add(i)

    def handle_packet(self, data):
        try:
            msg = json.loads(data.decode("utf-8") if isinstance(data, bytes) else data)
        except (ValueError, UnicodeDecodeError):
            return False
        if not isinstance(msg, dict) or msg.get("event") != "media":
            return False
        if msg.get("machine_side") in ("front", "rear"):
            self.machine_side = msg["machine_side"]     # where MFP says the S2 is (its MACHINE switch)
        path = msg.get("path") or None
        film = film_from_scripts(msg.get("scripts"))
        if film and (not path or "://" in str(path)):
            path = film + ".mp4"               # a stream URL says nothing: the scripts name the film (found in dirs)
        self.feed(path, float(msg.get("position") or 0.0), bool(msg.get("playing")), msg.get("duration"))
        return True

    def paused(self):
        """True when the player is there (fresh news) and says the film is paused - she keeps quiet then"""
        now = self.clock()
        with self._lock:
            return (self.path is not None and self._fed_at is not None and not self.playing
                    and now - self._fed_at <= float(self.opt["stale_seconds"]))

    def progress(self):
        """-> (position s, duration s) of the film playing now, or None (nothing playing, the player went quiet)"""
        now = self.clock()
        with self._lock:
            if not (self.playing and self._fed_at is not None and now - self._fed_at <= float(self.opt["stale_seconds"])):
                return None
            return self._pos(now), self.duration

    def start(self, port=23556, host="127.0.0.1"):
        """listens for the player's status in a background thread; -> True when the port could be bound"""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind((host, int(port)))
        except OSError as e:
            self.last_error = str(e)
            return False
        self._sock = sock

        def run():
            while True:
                try:
                    data, _ = sock.recvfrom(65535)
                except OSError:
                    return
                try:
                    self.handle_packet(data)
                except Exception as e:          # a bad packet or a broken timeline must never stop the listener
                    self.last_error = str(e)
        threading.Thread(target=run, daemon=True).start()
        return True

    def stop(self):
        if self._sock is not None:
            self._sock.close()
            self._sock = None

    # ---- state -----------------------------------------------------------------------------------
    def _pos(self, now):
        return self.position + (now - self._fed_at if self.playing and self._fed_at is not None else 0.0)

    def _live(self, now):
        return (self.timeline is not None and self.playing and self._fed_at is not None
                and now - self._fed_at <= float(self.opt["stale_seconds"]))

    def now(self):
        """-> the scene at this moment, or None (no timeline, paused, the player went quiet)"""
        now = self.clock()
        with self._lock:
            if not self._live(now):
                return None
            pos = self._pos(now)
            scene = act_at(self.timeline, pos)
            for t, where in self._cums:
                if t <= pos <= t + float(self.opt["cum_act_seconds"]):
                    scene = dict(scene or {"intensity": "climax", "group": False, "summary": ""},
                                 act=CUM_ACTS.get(where, "cum_on"), where=where, moment="cum")
                    break
            if scene is None:
                return None
            scene["position"] = round(pos, 1)
            scene["tempo"], scene["spm"] = tempo_of(self.strokes, scene["act"], pos, self.opt["tempo_levels"],
                                                    float(self.opt["tempo_window"]))
            self._track_act(scene["act"], now)
            self._track_tempo(scene["tempo"], now)
            return scene

    def _track_act(self, act, now):
        if act != self._act:
            self._act, self._act_since = act, now
            self._tempo = self._tempo_since = self._tempo_from = None   # a new act's pace is part of it, not a change of pace

    def _track_tempo(self, tempo, now):
        if tempo != self._tempo:
            if self._tempo is not None:
                self._tempo_from = self._tempo if self._tempo_from is None or self._tempo_since is None \
                    or now - self._tempo_since >= float(self.opt["tempo_hold"]) else self._tempo_from
            self._tempo, self._tempo_since = tempo, now

    def scripted_due(self, late=8.0):
        """the slot of the minute script whose time has just come (from its time to `late` seconds after), or None.
        Slots left behind by more than `late` (a seek forward, she was busy) are dropped without a word. Playing only."""
        now = self.clock()
        with self._lock:
            if not self.script_slots or not self.playing or self._fed_at is None or now - self._fed_at > float(self.opt["stale_seconds"]):
                return None
            pos = self._pos(now)
            for i, slot in enumerate(self.script_slots):
                if i in self._script_done:
                    continue
                if slot["t"] > pos:
                    return None
                if i in self._script_pending:
                    return dict(slot, index=i)      # reached while playing: said however late (user 2026-12-01)
                if pos - slot["t"] > float(late):
                    self._script_done.add(i)        # too late: it passes
                    continue
                return dict(slot, index=i)
        return None

    def switch_script(self, name=None):
        """"zmień scenariusz" (user 2026-11-28): the film goes on with another variant of its script, from where it is now
        (its earlier slots count as past). name: that variant ("scenariusz B"), else the next one. -> the variant or None"""
        with self._lock:
            if not self.script or not self.script.get("variants"):
                return None
            names = sorted(self.script["variants"])
            if name not in names:
                i = names.index(self.variant) if self.variant in names else -1
                name = names[(i + 1) % len(names)]
            self.variant, self.script_slots = name, self.script["variants"][name]
            pos = self._pos(self.clock()) if self._fed_at is not None else float(self.position or 0)
            self._script_done = {i for i, s in enumerate(self.script_slots) if s["t"] < pos}
            self._script_pending = set()
            self.rotation.played(media_stem(self.path or ""), name, names)
            return name

    def script_said(self, slot):
        with self._lock:
            self._script_done.add(int(slot["index"]))
            self._script_pending.discard(int(slot["index"]))

    def pending(self):
        """-> the key moment to comment now, or None: {"event": "cum" | "cum_soon" | "act_change", "act", "key"}.
        The most urgent first; a moment stays pending only inside its window and is said once (consume())."""
        now = self.clock()
        scene = self.now()
        with self._lock:
            if scene is None:
                return None
            pos = scene["position"]
            lo, hi = (float(x) for x in self.opt["cum_soon_window"])
            for t, where in self._cums:
                if t <= pos <= t + float(self.opt["cum_window"]) and ("cum", t) not in self._done:
                    return {"event": "cum", "act": CUM_ACTS.get(where, "cum_on"), "where": where, "key": ("cum", t)}
            for t, where in self._cums:
                if t - lo <= pos <= t - hi and ("cum_soon", t) not in self._done:
                    return {"event": "cum_soon", "act": "cum_soon", "where": where, "key": ("cum_soon", t)}
            act = scene["act"]
            if (act in ACTS and act != self._act_announced and self._act_since is not None
                    and float(self.opt["act_min_seconds"]) <= now - self._act_since <= float(self.opt["act_event_window"])):
                return {"event": "act_change", "act": act, "key": ("act", pos)}
            change = self._tempo_change(now)
            if change and act in ACTS:
                return {"event": "tempo", "act": change, "tempo": self._tempo, "key": ("tempo", pos)}
            return None

    def _tempo_change(self, now):
        """"faster" when the machine went from at most medium to fast / max, "slower" from fast / max down to slow /
        still - once the new pace has lasted tempo_hold, and not within tempo_event_gap of the last one"""
        if self._tempo is None or self._tempo_from is None or self._tempo_since is None:
            return None
        if now - self._tempo_since < float(self.opt["tempo_hold"]) or now - self._tempo_said < float(self.opt["tempo_event_gap"]):
            return None
        new, old = TEMPOS.index(self._tempo), TEMPOS.index(self._tempo_from)
        if new >= 3 and old <= 2:
            return "faster"
        if new <= 1 and old >= 3:
            return "slower"
        return None

    def consume(self, event):
        """the moment was said (or skipped for good): it does not come back in this film"""
        with self._lock:
            if event["event"] == "act_change":
                self._act_announced = event["act"]
            elif event["event"] == "tempo":
                self._tempo_said, self._tempo_from = self.clock(), self._tempo
            else:
                self._done.add(event["key"])


# ---- preview: what her narration would do in a film, without MultiFunPlayer, a voice or an API key ---------------
def _clock(seconds):
    seconds = int(seconds)
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _seconds(text):
    parts = [float(p) for p in str(text).split(":")]
    return sum(p * 60 ** i for i, p in enumerate(reversed(parts)))


def segments(timeline, step=1.0):
    """-> [(start, end, act-dict)]: the film cut where the act, the intensity or the group changes"""
    out, duration, pos = [], float(timeline.get("duration") or 0), 0.0
    if not duration:
        duration = max((float(iv.get("end", 0)) for iv in timeline.get("intervals") or []), default=0.0)
    while pos < duration:
        a = act_at(timeline, pos)
        sig = (a["act"], a["intensity"], a["group"]) if a else None
        if out and out[-1][3] == sig:
            out[-1][1] = pos + step
        else:
            out.append([pos, pos + step, a, sig])
        pos += step
    return [(s, min(e, duration), a) for s, e, a, _ in out]


def simulate(timeline, strokes, options=None, event_gap=15.0, cum_gap=8.0, line_seconds=4.0, chance=None,
             scene_min_gap=0.0, rng=None):
    """-> [(position, event, said)]: the key moments of the film as in a session where you stay quiet, played second
    by second. A moment waits while she is still speaking (line_seconds) or within event_gap (a cum: cum_gap) of her
    last line and is lost when its window passes; then it is said with its chance, unless the last line about the
    video was less than scene_min_gap ago. Bank lines are not simulated."""
    import random
    rng = rng or random.Random()
    clock = [0.0]
    t = SceneTracker(clock=lambda: clock[0], options=options, loader=lambda p: timeline, strokes_loader=lambda p: strokes)
    out, last, last_scene = [], -1e9, -1e9
    for pos in range(int(float(timeline.get("duration") or 0))):
        clock[0] = float(pos)
        t.feed("film", pos, True)
        ev = t.pending()
        if not ev:
            continue
        gap = cum_gap if ev["event"] in ("cum", "cum_soon") else event_gap
        if pos - last < max(gap, line_seconds):
            continue
        t.consume(ev)
        said = pos - last_scene >= scene_min_gap and rng.random() < float((chance or {}).get(ev["event"], 1.0))
        out.append((pos, ev, said))
        if said:
            last = last_scene = pos
    return out


def preview(target, config="commands.json", stage=2, lang="pl", at=None, samples=2, out=print, seed=None, variant=None):
    """prints the film act by act: the tempo, what she says at once (the key moments), and what she does between them"""
    from controller import deep_merge
    with open(config, encoding="utf-8") as f:
        pc = json.load(f).get("persona", {})
    if lang != "pl":
        pc = deep_merge(pc, (pc.get("languages") or {}).get(lang, {}))
    n = pc.get("narration", {})
    sc = n.get("scene") or {}
    path = target if str(target).endswith(".timeline.json") else find_timeline(target, sc.get("dirs") or [])
    timeline = load_timeline(path) if path else None
    if timeline is None:
        out(f"No timeline for {media_stem(target) or target} (looked next to the video and in {sc.get('dirs')})")
        return 1
    video = path[: -len(".timeline.json")] + ".mp4"
    strokes = load_strokes(video, [])
    opt = dict(DEFAULTS, **(sc.get("tracker") or {}))
    levels = sc.get("levels_by_stage") or [0, 0, 1, 1, 2]
    level = int(levels[max(0, min(stage, len(levels) - 1))])
    lines_seed, labels = sc.get("seed") or {}, sc.get("labels") or {}
    import random
    pick = random.Random(seed)

    script = load_script(find_script(video, sc.get("dirs") or []) or (path[: -len(".timeline.json")] + ".script.json"))
    if script:
        name = variant if variant in script["variants"] else sorted(script["variants"])[0]
        out(f"{media_stem(path[: -len('.timeline.json')])}  ({_clock(timeline.get('duration') or 0)})  - minute script, variant {name} "
            f"of {', '.join(sorted(script['variants']))} (the variants take turns, one per viewing)")
        st = script.get("stories", {}).get(name) or {"premise": script["premise"], "arc": script["arc"]}
        if st.get("family"):
            out(f"fantasy: {st['family']}")
        if st["premise"]:
            out(f"premise: {st['premise']}")
        if st["arc"]:
            out("arc: " + " -> ".join(st["arc"]))
        out("")
        sccfg = n.get("script") or {}
        orders = script_orders(script["variants"][name], pc, f"{media_stem(video)}|{name}", float(sccfg.get("order_share", 0.7)),
                               int(sccfg.get("order_min_gap", 2)), own=script.get("orders", {}).get(name),
                               arc=(script.get("stories", {}).get(name) or {}).get("arc"),
                               confess=script.get("confessions", {}).get(name),
                               tail_share=float(sccfg.get("reward_tail_share", ((n.get("tasks") or {}).get("rewards") or {}).get("tail_share", 0.35))),
                               suggest=script.get("suggestions", {}).get(name)) if sccfg.get("orders", True) else {}
        n_conf = sum(1 for o in orders.values() if o.get("confess"))
        n_sugg = sum(1 for o in orders.values() if o.get("suggest"))
        if orders:
            out(f"orders: {len(orders) - n_conf - n_sugg} of {len(script['variants'][name])} slots (marked >>, done word within "
                f"{(n.get('tasks') or {}).get('rewards', {}).get('window_seconds', 60)} s = reward), confessions: {n_conf} (!!), "
                f"suggestions: {n_sugg} (~~)")
        for i, slot in enumerate(script["variants"][name]):
            if i in orders:
                tag, th = ("!! wyznaj", "wyznanie") if orders[i].get("confess") else \
                    ("~~ sugest", "sugestia") if orders[i].get("suggest") else (">> order", "polecenie")
                out(f"{_clock(slot['t'])}  {str(slot.get('act') or '-'):5} {tag:8} [{th}]  {orders[i]['line']}")
                continue
            out(f"{_clock(slot['t'])}  {str(slot.get('act') or '-'):5} {slot['kind']:8} [{slot.get('theme') or '-'}]  {slot['line']}")
        return 0
    story = load_story(find_story(video, sc.get("dirs") or []) or (path[: -len(".timeline.json")] + ".story.json"))
    film_share = float(sc.get("film_share", 0.5)) if story else 0.0

    def line(act):
        part = STORY_ACT.get(act)
        film = [x for s in (story or {}).get("scenarios", []) for x in s["lines"].get(part, [])] if part else []
        if film and pick.random() < film_share:
            return pick.choice(film) + "  (z historii filmu)"
        for lv in range(level, -1, -1):
            got = (lines_seed.get(act) or {}).get(str(lv)) or []
            if got:
                return pick.choice(got)
        return "-"

    gaps = n.get("gap_seconds") or [[60, 120]]
    lo, hi = gaps[max(0, min(stage, len(gaps) - 1))]
    factors = sc.get("tempo_gap_factor") or {}
    voice = {"cum_soon": "urgent", "cum": "triumph", "faster": "urgent", "slower": "whisper"}
    import random
    events = simulate(timeline, strokes, sc.get("tracker"), float(sc.get("event_gap", 15)), float(sc.get("cum_gap", 8)),
                      chance=sc.get("event_chance"), scene_min_gap=float(sc.get("scene_min_gap", 0)), rng=random.Random(seed))
    out(f"{media_stem(path[: -len('.timeline.json')])}  ({_clock(timeline.get('duration') or 0)})")
    out(f"stage {stage}, language {lang}: bank lines every {lo}-{hi} s (x tempo); a key moment is said now and then "
        f"(one random run - every run differs); stroke scripts: {', '.join(sorted(strokes)) or 'none (no tempo)'}")
    if story:
        out(f"film story: {story['premise']}")
        out("  scenarios (every other one she tells, in this order): " + " -> ".join(x["name"] for x in story["scenarios"]))
        if story.get("bank"):
            out("  + bank scenarios that fit: " + ", ".join(story["bank"]))
    else:
        out("film story: none (<film>.story.json not found) - the film's turns use the bank scenarios the model matches")
    for start, end, a in segments(timeline):
        if at is not None and not start <= at < end:
            continue
        out("")
        if a is None:
            out(f"{_clock(start)}-{_clock(end)}  (nothing in the timeline: bank lines as without a video)")
            continue
        tempos = [tempo_of(strokes, a["act"], p, opt["tempo_levels"], float(opt["tempo_window"])) for p in range(int(start), int(end))]
        names = [x for x, _ in tempos if x]
        spm = [x for _, x in tempos if x is not None]
        tempo = (f"tempo {min(spm)}-{max(spm)}/min, mostly {max(set(names), key=names.count)}" if names else "no tempo")
        out(f"{_clock(start)}-{_clock(end)}  {a['act'].upper()}  [{tempo}{', group' if a['group'] else ''}]  {labels.get(a['act'], '')}")
        if a["summary"]:
            out(f"   on screen: {a['summary']}")
        for pos, ev, said in events:
            if not start <= pos < end:
                continue
            what = {"act_change": "new act", "cum_soon": "about to cum", "cum": f"CUM ({ev.get('where')})",
                    "tempo": "speeds up" if ev["act"] == "faster" else "slows down"}[ev["event"]]
            if not said:
                out(f"   {_clock(pos)}  {what}: passes without a word this time")
                continue
            v = voice.get(ev["act"] if ev["event"] == "tempo" else ev["event"], "by tone")
            out(f"   {_clock(pos)}  {what} -> \"{line(ev['act'])}\"  [voice: {v}]")
        if names:
            main = max(set(names), key=names.count)
            f = float(factors.get(main, 1.0))
            mood = "sharp" if main == "max" else ("tender / whispered" if main in ("still", "slow") else "by stage")
            out(f"   between them: bank lines every {round(lo * f)}-{round(hi * f)} s, tone {mood}")
        else:
            out(f"   between them: bank lines every {lo}-{hi} s")
    return 0


if __name__ == "__main__":
    import argparse
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="What her narration would do in a film: act by act, the tempo, what she "
                                             "says at the key moments and what she does between them. Needs only the "
                                             "timeline (and the stroke scripts for the tempo).")
    ap.add_argument("film", help="the video (path, URL or just its name) or its .timeline.json")
    ap.add_argument("--stage", type=int, default=2, help="escalation stage 0-4 (default 2)")
    ap.add_argument("--lang", default="pl", help="pl / en")
    ap.add_argument("--at", help="only the act at this time, e.g. 2:20")
    ap.add_argument("--seed", type=int, help="the same random run again")
    ap.add_argument("--variant", help="which variant of the film's minute script to print (A, B, C)")
    ap.add_argument("--config", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "commands.json"))
    a = ap.parse_args()
    sys.exit(preview(a.film, a.config, a.stage, a.lang, _seconds(a.at) if a.at else None, seed=a.seed,
                     variant=(a.variant or "").upper() or None))
