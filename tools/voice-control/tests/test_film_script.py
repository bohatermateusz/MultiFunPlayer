"""A film's minute script (<film>.script.json, user 2026-11-28: "I want to know which line comes at which minute"):
she says the slots of one variant exactly at their time and word for word, nothing at random while the film plays;
the variants take turns from one viewing to the next; a slot she could not say in time passes."""
import copy
import json
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from lines import LinePool, scene_seed  # noqa: E402
from scene import SceneTracker, ScriptRotation, find_script, load_script, script_orders  # noqa: E402
from test_manners import P, Server  # noqa: E402
from test_scene import SC, N, TIMELINE  # noqa: E402


def variant(tag):
    return [{"t": 20.0, "kind": "line", "act": "none", "theme": "porwana na zamówienie", "line": f"{tag}: wciągnęli cię do vana."},
            {"t": 70.0, "kind": "line", "act": "oral", "theme": "przerobiona", "line": f"{tag}: ssiesz, bo z faceta nic nie zostało."},
            {"t": 132.0, "kind": "cum_soon", "act": "oral", "theme": "na twarz i do ust", "line": f"{tag}: otwórz buzię, już."},
            {"t": 141.0, "kind": "cum", "act": "oral", "theme": "na twarz i do ust", "line": f"{tag}: połknij i podziękuj."},
            {"t": 200.0, "kind": "line", "act": "rear", "theme": "bydło", "line": f"{tag}: od tyłu, jak sztuka bydła."}]


SCRIPT = {"film": "Film.mp4", "premise": "Porwana na zamówienie.", "arc": ["porwana na zamówienie", "przerobiona", "bydło"],
          "variants": {"A": variant("A"), "B": variant("B"), "C": variant("C")}}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class ScriptFile(unittest.TestCase):
    def test_found_cleaned_and_sorted(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "Film.script.json")
            data = copy.deepcopy(SCRIPT)
            data["variants"]["A"] = list(reversed(data["variants"]["A"])) + [{"t": 5, "line": ""}, {"line": "bez czasu"}]
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
            self.assertEqual(find_script("http://x/Film.mp4", [d]), path)
            s = load_script(path)
            self.assertEqual([x["t"] for x in s["variants"]["A"]], [20.0, 70.0, 132.0, 141.0, 200.0])

    def test_variants_take_turns_and_remember(self):
        with tempfile.TemporaryDirectory() as d:
            state = os.path.join(d, "s.json")
            r = ScriptRotation(state)
            self.assertEqual([r.next("Film", ["B", "A", "C"]) for _ in range(4)], ["A", "B", "C", "A"])
            self.assertEqual(ScriptRotation(state).next("Film", ["A", "B", "C"]), "B")   # after a restart it goes on
            self.assertEqual(ScriptRotation(state).next("Other", ["A", "B", "C"]), "A")

    def test_g_plays_every_time_where_the_film_has_it(self):
        with tempfile.TemporaryDirectory() as d:
            r = ScriptRotation(os.path.join(d, "s.json"))
            self.assertEqual([r.next("Film", ["A", "B", "C", "G"]) for _ in range(3)], ["G", "G", "G"])
            r.played("Film", "B", ["A", "B", "C", "G"])          # "scenariusz B" by voice holds for that viewing only
            self.assertEqual(r.next("Film", ["A", "B", "C", "G"]), "G")
            self.assertEqual(r.next("Other", ["A", "B", "C"]), "A")   # films without G still rotate


class Tracker(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.t = SceneTracker(clock=self.clock, loader=lambda p: copy.deepcopy(TIMELINE) if p else None, strokes_loader=lambda p: {},
                              story_loader=lambda p: None, script_loader=lambda p: copy.deepcopy(SCRIPT) if p else None)

    def test_slot_due_once_then_late_ones_pass(self):
        self.t.feed("Film.mp4", 15, True)
        self.assertIsNone(self.t.scripted_due())
        self.t.feed("Film.mp4", 22, True)
        slot = self.t.scripted_due()
        self.assertEqual(slot["t"], 20.0)
        self.t.script_said(slot)
        self.assertIsNone(self.t.scripted_due())
        self.t.feed("Film.mp4", 90, True)                      # jumped past 70 s: that slot passes without a word
        self.assertIsNone(self.t.scripted_due())
        self.t.feed("Film.mp4", 10, True)                      # seeking back: what lies ahead can be said again
        self.t.feed("Film.mp4", 21, True)
        self.assertEqual(self.t.scripted_due()["t"], 20.0)

    def test_new_film_new_variant(self):
        self.t.feed("Film.mp4", 21, True)
        first = self.t.variant
        self.t.feed("Other.mp4", 21, True)
        self.t.feed("Film.mp4", 21, True)
        self.assertNotEqual(self.t.variant, first)


class ScriptedNarration(Server):
    def setUp(self):
        super().setUp()
        self.c.persona_cfg = copy.deepcopy(P)
        n = self.c.persona_cfg["narration"]
        n["tasks"]["enabled"] = False
        self.c.persona_cfg["initiative"]["session_seconds"] = 100_000
        n["min_gap_seconds"] = [0, 0]
        n["scene"].update(event_chance={}, scene_min_gap=0, theme_share=0.0, milder_share=0.0)
        self.dir = tempfile.TemporaryDirectory()
        seed = scene_seed(SC, N["levels"])
        rnd = random.Random(0)

        def gibberish():
            return " ".join("".join(rnd.choice("abcdefghijklmnoprstuwyz") for _ in range(5)) for _ in range(5))
        seed.update({t: [f"{t.split(' - ')[0]} | {gibberish()}." for _ in range(30)] for t in N["themes"]})
        self.c.pool = LinePool(lambda *a: [], os.path.join(self.dir.name, "p.json"), os.path.join(self.dir.name, "s.jsonl"),
                               background=False, seed=seed, min_pool=0)
        self.c.persona.narrate = lambda *a, **k: None
        self.c.rng = random.Random(5)
        self.say("kochanie, jestem twoja", request="none")
        self.said.clear()

    def tearDown(self):
        self.dir.cleanup()

    def tracker(self, script):
        return SceneTracker(clock=self.clock, loader=lambda p: copy.deepcopy(TIMELINE) if p else None, strokes_loader=lambda p: {},
                            story_loader=lambda p: None, script_loader=lambda p: copy.deepcopy(script) if p and script else None,
                            rotation=ScriptRotation(os.path.join(self.dir.name, "rot.json")))

    def watch(self, start=0, end=260):
        self.c._heat, self.c._heat_last = 15.0, self.clock.t
        self.c._last_heard = 0.0
        out = []
        for pos in range(start, end):
            self.clock.t += 1
            self.c.scene.feed("Film.mp4", pos, True)
            self.c._narration_due = self.clock.t           # a random line would be due every second
            self.c._last_line = self.clock.t - 100
            line = self.c.scene_moment() or self.c.idle_narration()
            if line:
                out.append((pos, line))
        return out

    def test_she_says_variant_a_word_for_word_at_its_minutes_then_b(self):
        self.c.scene = self.tracker(SCRIPT)
        said = self.watch()
        self.assertEqual([x for _, x in said], [s["line"] for s in SCRIPT["variants"]["A"]])   # nothing else, nothing added
        for (pos, _), slot in zip(said, SCRIPT["variants"]["A"]):
            self.assertTrue(slot["t"] <= pos <= slot["t"] + 2, (pos, slot["t"]))
        cum = [v for line, v in self.said if line.startswith(("A: otwórz", "A: połknij"))]
        self.assertTrue(cum and all(v >= 5 for v in cum), self.said)   # the cum and the moment before it: read sharp
        self.c.scene.feed("Other.mp4", 0, True)
        said_b = self.watch()
        self.assertEqual([x for _, x in said_b], [s["line"] for s in SCRIPT["variants"]["B"]])

    def test_orders_are_mixed_in_at_fixed_slots_and_rewarded(self):
        n = self.c.persona_cfg["narration"]
        n["tasks"]["enabled"] = True
        n["tasks"]["by_stage"] = {"0": ["Wypnij się wyżej i trzymaj.", "Ssij powoli, aż pozwolę."]}
        n["tasks"].setdefault("rewards", {}).update(enabled=True, tails=["Powiedz: zrobione."], window_seconds=60)
        n["script"] = {"order_share": 1.0, "order_min_gap": 1, "order_films": ["Film"], "reward_tail_share": 1.0}
        self.assertEqual(script_orders(SCRIPT["variants"]["A"], self.c.persona_cfg, "Other|A", 1.0, 1), {})   # not listed: none
        slots = SCRIPT["variants"]["A"]
        plan = script_orders(slots, self.c.persona_cfg, "Film|A", 1.0, 1, tail_share=1.0)
        self.assertEqual(plan, script_orders(slots, self.c.persona_cfg, "Film|A", 1.0, 1, tail_share=1.0))     # the same every time
        self.assertEqual(sorted(plan), [1, 4])                     # the oral and the rear line; never the break or a cum
        self.assertEqual((plan[1]["side"], plan[4]["side"]), ("front", "rear"))   # an order that fits the act
        self.assertTrue(all(p["line"].endswith("Powiedz: zrobione.") or p["line"].startswith(("Chcesz", "Powtórz")) for p in plan.values()))
        self.c.scene = self.tracker(SCRIPT)
        said = [x for _, x in self.watch()]
        self.assertEqual(said, [plan[i]["line"] if i in plan else s["line"] for i, s in enumerate(slots)])
        self.assertIsNotNone(self.c._spont_task)                   # the last order waits for "zrobione"
        self.assertEqual(self.c._spont_task["line"], plan[4]["order"])

    def test_confessions_take_every_other_order_without_a_reward(self):
        n = self.c.persona_cfg["narration"]
        n["script"] = {"order_films": ["Film"]}
        n["tasks"]["enabled"] = True
        slots = [dict(s, kind="line", act="both", t=10.0 * i + 10) for i, s in enumerate(SCRIPT["variants"]["A"] * 2)]
        conf = ["Wyznaj na głos: jestem ich prezentem.", "Wyznaj na głos: sama tego chciałam."]
        plan = script_orders(slots, self.c.persona_cfg, "Film|A", 1.0, 1, confess=conf, tail_share=0.0)
        kinds = [bool(plan[i].get("confess")) for i in sorted(plan)]
        self.assertEqual(kinds[:4], [False, True, False, True])
        self.assertEqual([plan[i]["line"] for i in sorted(plan) if plan[i].get("confess")], conf)
        self.assertFalse([p for p in plan.values() if "zrobione" in p["line"].lower()])   # tail_share 0: no promise

    def test_change_the_script_by_voice(self):
        script = copy.deepcopy(SCRIPT)
        script["stories"] = {v: {"premise": f"Historia {v}.", "arc": []} for v in "ABC"}
        self.c.scene = self.tracker(script)
        said = self.watch(0, 60)                                    # variant A, its first slot at 20 s
        self.assertEqual([x for _, x in said], ["A: wciągnęli cię do vana."])
        out = self.c.handle("zmień scenariusz")
        self.assertEqual(out.intent, "script_switch")
        self.assertEqual(self.c.scene.variant, "B")
        self.assertIn("Historia B.", out.extra["say"])
        said = self.watch(60, 260)
        self.assertEqual([x for _, x in said], [s["line"] for s in SCRIPT["variants"]["B"] if s["t"] >= 60])   # B from here on
        self.assertEqual(self.c.handle("kochanie, scenariusz a").extra.get("variant"), "A")
        self.assertEqual(self.c.handle("inna historia").extra.get("variant"), "B")
        self.assertNotEqual(self.c.handle("opowiedz mi inną historię o tym, jak cię porwali").intent, "script_switch")
        self.assertIsNone(self.c.handle_partial("x1", "kochanie zmień"))   # live: "zmień" waits, it may become "zmień scenariusz"
        self.c.scene.feed("Other.mp4", 0, True)
        self.c.scene.feed("Film.mp4", 0, True)
        self.assertEqual(self.c.scene.variant, "C")                 # the next viewing goes on after the one chosen

    def test_more_stories_d_and_e_take_turns_and_answer_by_voice(self):
        script = copy.deepcopy(SCRIPT)
        for v in "DE":
            script["variants"][v] = variant(v)
        script["stories"] = {v: {"premise": f"Historia {v}.", "arc": []} for v in "ABCDE"}
        with tempfile.TemporaryDirectory() as d:
            r = ScriptRotation(os.path.join(d, "s.json"))
            self.assertEqual([r.next("Film", list(script["variants"])) for _ in range(6)], ["A", "B", "C", "D", "E", "A"])
        self.c.scene = self.tracker(script)
        self.watch(0, 30)
        self.assertEqual(self.c.handle("scenariusz D").extra.get("variant"), "D")
        self.assertIn("Historia D.", self.c.scene and self.c.handle("wariant de").extra["say"])
        self.assertEqual(self.c.handle("scenariusz piąty").extra.get("variant"), "E")
        self.assertEqual(self.c.handle("zmień scenariusz").extra.get("variant"), "A")      # after E: back to A
        out = self.c.handle("scenariusz F")                                                  # this film has no F
        self.assertEqual(out.extra.get("variant"), "B")
        self.assertIn("Scenariusza F tu nie ma", out.extra["say"])
        said = self.watch(30, 260)
        self.assertEqual([x for _, x in said], [s["line"] for s in script["variants"]["B"] if s["t"] >= 30])

    def step(self, pos, busy=False, speaking=False):
        """one second of the film; -> her script line said in it, or None"""
        self.clock.t += 1
        self.c.scene.feed("Film.mp4", pos, True)
        self.c.busy = lambda: busy
        if speaking:
            self.c.heard_voice()
        return self.c.scene_moment()

    def test_a_line_waits_while_she_speaks_and_is_never_lost(self):
        # user 2026-12-01: her answer ran over the slot at 20 s for 30 s - the line comes after it, not dropped
        self.c.scene = self.tracker(SCRIPT)
        self.c._heat, self.c._heat_last = 15.0, self.clock.t
        said = [(pos, self.step(pos, busy=18 <= pos < 50)) for pos in range(0, 60)]
        said = [(p, x) for p, x in said if x]
        self.assertEqual(said, [(50, "A: wciągnęli cię do vana.")])

    def test_it_goes_in_his_pause_never_over_him(self):
        self.c.scene = self.tracker(SCRIPT)
        self.c._heat, self.c._heat_last = 15.0, self.clock.t
        said = []
        for pos in range(0, 40):
            line = self.step(pos, speaking=15 <= pos < 35)   # he talks to himself from 15 s to 35 s
            if pos == 35:
                self.c.voice_stopped()
            if line:
                said.append(pos)
        self.assertEqual(len(said), 1)
        self.assertTrue(36 <= said[0] <= 38, said)          # 1.5 s after he stopped, the line from 20 s

    def test_a_seek_forward_lets_the_jumped_lines_pass(self):
        self.c.scene = self.tracker(SCRIPT)
        self.c._heat, self.c._heat_last = 15.0, self.clock.t
        self.step(0)
        said = [x for x in (self.step(pos) for pos in range(100, 110)) if x]
        self.assertEqual(said, [])                           # 20 s and 70 s were jumped over: no flood

    def test_his_talk_gets_no_answer_but_commands_run(self):
        # user 2026-12-01: he says affirmations to himself; during a scripted film she only listens, his commands run
        self.c.scene = self.tracker(SCRIPT)
        self.step(0)
        self.assertTrue(self.c._script_on())
        o = self.say("kochanie, jestem ich własnością", request="none", line_if_granted="Tak, jesteś.")
        self.assertEqual(o.status, "ignored")
        self.assertFalse(o.extra.get("say"))
        self.c.persona_cfg.update(base_p=1.0, base_p_overrides={}, step_p_overrides={})   # as in commands.json: granted
        o = self.say("kochanie, szybciej", request="faster")
        self.assertEqual((o.intent, o.status), ("faster", "confirm"))           # in the film: asked first (2026-12-01)
        self.assertEqual(o.extra["say"], "Czy na pewno chcesz wyjść z trybu filmu?")
        o = self.say("tak")
        self.assertEqual((o.intent, o.status), ("faster", "executed"))
        self.c.scene = self.tracker(None)                     # a film without a script: she answers as before
        self.c.scene.feed("Film.mp4", 0, True)
        self.assertEqual(self.say("kochanie, jestem ich własnością", request="none", line_if_granted="Tak, jesteś.").status, "talk")

    def test_leaving_the_film_asks_first(self):
        # user 2026-12-01: in the film nothing leaves it without "Czy na pewno chcesz wyjść z trybu filmu?" - "tak"
        self.c.persona_cfg.update(base_p=1.0, max_p=1.0, base_p_overrides={}, step_p_overrides={})
        self.c.persona_cfg["manners"] = dict(self.c.persona_cfg["manners"], politeness_factor=1.0)
        self.c.scene = self.tracker(SCRIPT)
        self.step(0)
        moves = lambda: [st["action"] for run in self.runs for st in run if "Speed" in st["action"] or "Depth" in st["action"]]
        del self.runs[:]
        o = self.say("kochanie, szybciej", request="faster")
        self.assertEqual(o.status, "confirm")
        self.assertEqual(self.say("nie").status, "cancelled")              # no: the film goes on
        self.assertEqual(moves(), [])
        del self.runs[:]
        self.assertEqual(self.say("kochanie, głębiej", request="deeper").status, "confirm")
        self.assertEqual(self.say("tak").status, "executed")
        self.assertTrue(moves())
        del self.runs[:]
        self.assertEqual(self.say("kochanie, szybciej", request="faster").status, "executed")   # left: no more asking
        self.say("kochanie, wróć do filmu", request="script")              # back on the film: asked again from here
        self.c.scene.feed("Film.mp4", 30, True)                             # (MFP reports the film every second)
        self.assertTrue(self.c.in_film())
        o = self.say("trąbka")                                              # the safe word never waits
        self.assertEqual((o.intent, o.status), ("halt", "executed"))

    def test_noise_does_not_answer_the_film_question(self):
        # 2026-12-02: "Bistockalefastu", "Atención" (the film) and "A mnie nic nie możesz zrobić" cancelled the question
        # 1-5 s after she asked; only tak / nie answer it, her own echo never, another command drops it and runs
        self.c.persona_cfg.update(base_p=1.0, max_p=1.0, base_p_overrides={}, step_p_overrides={})
        self.c.persona_cfg["manners"] = dict(self.c.persona_cfg["manners"], politeness_factor=1.0)
        self.c.scene = self.tracker(SCRIPT)
        self.step(0)
        moves = lambda: [st["action"] for run in self.runs for st in run if "Speed" in st["action"]]
        del self.runs[:]
        self.assertEqual(self.say("kochanie, szybciej", request="faster").status, "confirm")
        for noise in ("Bistockalefastu.", "Atención.", "A mnie nic nie możesz zrobić.", "Czy na pewno chcesz wyjść z trybu filmu?"):
            self.assertEqual(self.say(noise, request="none").status, "ignored", noise)
        self.assertEqual(moves(), [])
        self.assertEqual(self.say("tak").status, "executed")
        self.assertTrue(moves())
        self.say("kochanie, wróć do filmu", request="script")              # back on the film: asked again
        self.c.scene.feed("Film.mp4", 30, True)
        self.assertEqual(self.say("kochanie, wolniej", request="slower").status, "confirm")
        o = self.say("trąbka")                                              # a command of its own: the question goes
        self.assertEqual((o.intent, o.status), ("halt", "executed"))
        self.assertIsNone(self.c._pending)

    def test_the_film_question_runs_out_quietly(self):
        self.c.persona_cfg.update(base_p=1.0, max_p=1.0, base_p_overrides={}, step_p_overrides={})
        self.c.persona_cfg["manners"] = dict(self.c.persona_cfg["manners"], politeness_factor=1.0)
        self.c.scene = self.tracker(SCRIPT)
        self.step(0)
        del self.runs[:]
        self.assertEqual(self.say("kochanie, szybciej", request="faster").status, "confirm")
        self.clock.t += 16
        self.c.scene.feed("Film.mp4", 16, True)
        self.assertNotEqual(self.say("tak").status, "executed")            # too late: nothing leaves the film
        self.assertFalse([st for run in self.runs for st in run if "Speed" in st["action"]])

    def paused_watch(self, at, seconds):
        """the film plays to `at`, then stays paused there for `seconds` (MFP reports it every second)"""
        self.watch(0, at)
        out = []
        for _ in range(seconds):
            self.clock.t += 1
            self.c.scene.feed("Film.mp4", at, False)
            self.c._narration_due = self.clock.t
            self.c._last_line = self.clock.t - 100
            line = self.c.scene_moment() or self.c.idle_narration()
            if line:
                out.append(line)
        return out

    def test_paused_she_reads_the_bank(self):
        # user 2026-12-03: the film stopped - she goes on from the bank of fantasies, not the script
        self.c.scene = self.tracker(SCRIPT)
        said = self.paused_watch(90, 30)
        self.assertTrue(said)
        slots = {x["line"] for v in SCRIPT["variants"].values() for x in v}
        self.assertFalse(set(said) & slots)                       # the minute lines wait for their time
        self.assertTrue(all(" | " in x for x in said), said)      # bank lines ("<theme> | ...")
        self.c.scene.feed("Film.mp4", 91, True)                    # playing again: only the script
        rest = self.watch(91, 260)
        self.assertEqual([x for _, x in rest], [s["line"] for s in SCRIPT["variants"]["A"][2:]])

    def test_switch_to_the_bank_and_back_by_voice(self):
        self.c.scene = self.tracker(SCRIPT)
        self.watch(0, 30)
        o = self.say("przełącz na bank fantazji")
        self.assertEqual((o.intent, o.extra["say"]), ("source_switch", "Dobrze. Teraz bank fantazji."))
        said = [x for _, x in self.watch(30, 130)]
        self.assertTrue(said)
        self.assertFalse(set(said) & {x["line"] for x in SCRIPT["variants"]["A"]})   # the film plays, the bank speaks
        o = self.say("kochanie, przełącz na scenariusz")
        self.assertEqual((o.intent, o.extra["say"]), ("source_switch", "Dobrze. Wracam do scenariusza."))
        rest = [x for _, x in self.watch(130, 260)]
        self.assertEqual(rest, [s["line"] for s in SCRIPT["variants"]["A"][2:]])   # from this minute, nothing caught up
        self.c.scene.feed("Film.mp4", 131, False)
        self.assertEqual(self.say("przełącz na bank").intent, "source_switch")       # while paused too

    def test_a_seek_back_brings_new_lines(self):
        # user 2026-12-03: seeking back (or the film again) - something new each time, not the same lines
        self.c.scene = self.tracker(SCRIPT)
        first = [x for _, x in self.watch(0, 100)]
        self.assertEqual(first, ["A: wciągnęli cię do vana.", "A: ssiesz, bo z faceta nic nie zostało."])
        self.c.scene.feed("Film.mp4", 0, True)                     # back to the start
        again = [x for _, x in self.watch(0, 100)]
        self.assertEqual(len(again), 2)
        self.assertFalse(set(again) & set(first), again)
        self.assertTrue(all(x[1] == ":" and x[0] in "BC" for x in again), again)   # the other variants' lines there
        self.c.scene.feed("Film.mp4", 0, True)
        third = [x for _, x in self.watch(0, 100)]
        self.assertFalse(set(third) & (set(first) | set(again)), third)

    def test_paused_silence_when_switched_off(self):
        self.c.persona_cfg["narration"]["while_paused"] = {"enabled": False}
        self.c.scene = self.tracker(SCRIPT)
        self.assertEqual(self.paused_watch(90, 30), [])

    def test_in_a_scripted_film_moans_are_answered_once_per_4_minutes_and_no_nudges(self):
        self.c.scene = self.tracker(SCRIPT)
        self.watch(0, 30)
        answered = 0
        for _ in range(60):                                       # 5 minutes of "Mhm." every 5 s
            self.clock.t += 5
            self.c.scene.feed("Film.mp4", 30, True)
            o = self.say("Mhm.")
            answered += o is not None and getattr(o, "status", "") == "talk"
        self.assertEqual(answered, 2)                            # at 0 and after 240 s
        self.c._last_user = self.clock.t - 60
        self.assertIsNone(self.c.idle_nudge())

    def test_her_own_plans_do_not_leave_the_film(self):
        self.c.scene = self.tracker(SCRIPT)
        self.step(0)
        del self.runs[:]
        self.c._run_raw([{"action": "{target}::Hismith::Speed::Faster", "args": []},
                         {"action": "{target}::Hismith::LubeLauncher::Fire", "args": []}])
        actions = [st["action"] for run in self.runs for st in run]
        self.assertFalse([a for a in actions if "Speed" in a])               # her "mocniej" reward: dropped in the film
        self.assertTrue([a for a in actions if "LubeLauncher" in a])         # her shot stays

    def test_without_a_script_she_narrates_as_before(self):
        self.c.scene = self.tracker(None)
        said = self.watch(150, 260)
        self.assertTrue(said)
        self.assertFalse({x for _, x in said} & {s["line"] for v in SCRIPT["variants"].values() for s in v})


if __name__ == "__main__":
    unittest.main()
