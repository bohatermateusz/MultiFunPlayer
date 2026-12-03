"""A refusal always says what to do: an order from the bank ("Wypnij pupę"), granted once he says he did it; a refusal
without a demand gets an instructive line; a listed command needs no wake word ("ruchaj mnie mocniej")."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from test_manners import CFG, INTENTS as INTENTS_ALL, P, Server  # noqa: E402
from test_persona import FakePani, turn  # noqa: E402
from matcher import normalize  # noqa: E402

TD = P["manners"]["task_demands"]


def cfg(chance, **kw):
    base = dict(P, base_p=0.0, base_p_overrides={}, step_p_overrides={}, step_p=0.0, lube=dict(P["lube"], rear_share=0.5),
                manners=dict(P["manners"], task_demands=dict(TD, enabled=True, chance=[chance])))
    base.update(kw)
    return base


class Orders(Server):
    def test_a_refusal_with_an_order_says_it_and_how_to_report_it(self):
        self.c.persona_cfg = cfg(1.0)
        o = self.say("kochanie, ruchaj mnie mocniej", request="hard", denied="Nie.")
        self.assertEqual(o.status, "denied")
        line = o.extra["say"]
        self.assertIn(o.extra["task"], line)
        self.assertIn(TD["tail"], line)
        machine = [t["line"] for t in TD["tasks"]["machine"] + TD["tasks"]["any"]]
        self.assertIn(o.extra["task"], machine)          # a body position for the machine, not the mouth
        self.assertEqual(self.c._owed, "hard")

    def test_lube_gets_a_mouth_or_face_order(self):
        self.c.persona_cfg = cfg(1.0)
        o = self.say("kochanie, spuść się na mnie", request="lube_fire")
        self.assertIn(o.extra["task"], [t["line"] for t in TD["tasks"]["lube"] + TD["tasks"]["any"]])

    def test_reporting_the_order_done_grants_the_request(self):
        self.c.persona_cfg = cfg(1.0)
        self.say("kochanie, ruchaj mnie mocniej", request="hard")
        o = self.say(self.c._task["done"][0], request="none", granted="Grzeczna. Masz.")
        self.assertNotEqual(o.status, "executed")              # 2026-12-03: the order's own verb is not enough
        o = self.say("zrobione", request="none", granted="Grzeczna. Masz.")
        self.assertEqual(o.status, "executed")
        self.assertEqual(o.intent, "hard")
        self.assertEqual(o.extra["decision"], "owed")
        self.assertIsNone(self.c._task)

    def test_a_generic_done_word_counts_too(self):
        self.c.persona_cfg = cfg(1.0)
        self.say("kochanie, włącz tryb ósmy", request="mode_8")
        o = self.say("gotowe", request="none")
        self.assertEqual((o.status, o.intent), ("executed", "mode_8"))

    def test_asking_again_without_doing_it_repeats_the_order(self):
        self.c.persona_cfg = cfg(1.0)
        first = self.say("kochanie, ruchaj mnie mocniej", request="hard")
        task = first.extra["task"]
        self.c.persona_cfg = cfg(0.0)                    # no new order: the pending one is said again
        again = self.say("kochanie, ruchaj mnie mocniej", request="hard", denied="Nie.")
        self.assertEqual(again.status, "denied")
        self.assertIn(task, again.extra["say"])

    def test_the_order_is_in_the_state_for_her_reminders(self):
        self.c.persona_cfg = cfg(1.0)
        o = self.say("kochanie, ruchaj mnie mocniej", request="hard")
        self.assertEqual(self.c._persona_state()["czekam_az_wykona"], o.extra["task"])

    def test_done_words_count_while_she_speaks(self):
        self.c.persona_cfg = cfg(1.0)
        self.say("kochanie, ruchaj mnie mocniej", request="hard")
        self.assertIn("zrobione", self.c.task_done_words())
        self.assertIn("gotowe", self.c.task_done_words())
        own = [d for d in self.c._task["done"] if len(d.split()) == 1 and d not in TD["done_words"]]
        for d in own:
            self.assertNotIn(d, self.c.task_done_words())      # explicit_done: only the word she names


class OrderAndDefiance(Server):
    def test_an_open_refusal_drops_the_order_and_she_wants_an_apology(self):
        self.c.persona_cfg = cfg(1.0)
        self.say("kochanie, ruchaj mnie mocniej", request="hard")
        self.say("nie chcę", request="none", defiance=True)
        self.assertIsNone(self.c._task)
        o = self.say("kochanie, ruchaj mnie mocniej", request="hard", denied="Nie? To nie dostajesz nic. Przeproś.")
        self.assertNotIn("task", o.extra)

    def test_asking_again_can_still_be_granted_by_the_dice(self):
        self.c.persona_cfg = cfg(1.0)
        self.say("kochanie, ruchaj mnie mocniej", request="hard")
        self.c.persona_cfg = cfg(1.0, base_p_overrides={"hard": 0.95}, manners=dict(P["manners"], ignore_demand_factor=1.0,
                                                                                   task_demands=dict(TD, enabled=True, chance=[1.0])))
        o = self.say("kochanie, proszę, ruchaj mnie mocniej", request="hard")
        self.assertIn(o.status, ("executed", "denied"))
        if o.status == "denied":
            self.assertIn(self.c._task["line"], o.extra["say"])   # the same order, said again


class Bank(Server):
    def test_every_order_is_met_by_each_of_its_own_done_phrases(self):
        # without explicit_done (the old, loose way) the order's own verbs count too
        self.c.persona_cfg = cfg(1.0)
        self.c.persona_cfg["manners"] = dict(self.c.persona_cfg["manners"], task_demands=dict(TD, explicit_done=False))
        for kind, tasks in TD["tasks"].items():
            for t in tasks:
                for done in t["done"]:
                    self.c._task, self.c._last_demand = t, ("hard", "task")
                    self.assertTrue(self.c._demand_met(done), f"{kind}: {t['line']} <- {done!r}")
                    self.assertTrue(self.c._demand_met("kochanie, " + done), f"{kind}: {t['line']} <- kochanie, {done!r}")

    def test_an_unrelated_sentence_does_not_count_as_done(self):
        self.c.persona_cfg = cfg(1.0)
        t = next(t for t in TD["tasks"]["lube"] if t["line"].startswith("Złóż dłonie"))
        self.c._task, self.c._last_demand = t, ("lube_fire", "task")
        self.assertFalse(self.c._demand_met("kochanie, spuść się na mnie"))

    def test_orders_are_unique_and_staged(self):
        lines = [t["line"] for v in TD["tasks"].values() for t in v]
        self.assertEqual(len(lines), len(set(lines)))
        self.assertTrue(all(0 <= t.get("min_stage", 0) <= 4 for v in TD["tasks"].values() for t in v))


class Rewards(Server):
    def order(self, line="Wypnij pupę. Wyżej.", done=("wypinam",), until=1e9):
        self.c._spont_task = {"line": line, "done": list(done), "side": self.c._order_side(line), "until": until}

    def test_reporting_her_own_order_pays_a_shot_or_a_push(self):
        kinds = set()
        for seed in range(12):
            self.c.rng.seed(seed)
            self.runs.clear()
            self.order()
            o = self.say("zrobione")
            self.assertEqual((o.status, o.intent), ("executed", "task_reward"))
            kinds.add(o.extra["reward"])
            actions = [st["action"] for steps in self.runs for st in steps]
            if o.extra["reward"] == "lube":
                self.assertEqual(actions, ["{target}::Hismith::Rear::LubeLauncher::Fire"])
            else:
                self.assertEqual(actions, ["{target}::Hismith::Rear::Speed::Faster"] * 2)
                self.assertTrue(10 <= o.extra["seconds"] <= 15)
                for t in self.c._reward_timers:
                    t.cancel()
            self.assertTrue(o.extra["say"])
        self.assertEqual(kinds, {"lube", "push"})

    def test_the_push_goes_back_after_its_time(self):
        self.c.persona_cfg = dict(P, narration=dict(P["narration"], tasks=dict(P["narration"]["tasks"],
                                  rewards=dict(P["narration"]["tasks"]["rewards"], lube_p={"rear": 0.0}, push_seconds=[0.05, 0.05]))))
        self.order()
        o = self.say("gotowe")
        self.assertEqual(o.extra["reward"], "push")
        self.c._reward_timers[-1].join(2)
        actions = [st["action"] for steps in self.runs for st in steps]
        self.assertEqual(actions, ["{target}::Hismith::Rear::Speed::Faster"] * 2 + ["{target}::Hismith::Rear::Speed::Slower"] * 2)

    def test_a_mouth_order_is_the_front_one(self):
        self.assertEqual(self.c._order_side("Otwórz usta szeroko i pokaż język."), "front")
        self.assertEqual(self.c._order_side("Ściskaj! Puść! Ssij głębiej!"), "front")
        self.assertEqual(self.c._order_side("Rozłóż nogi szerzej."), "rear")

    def test_too_late_or_unrelated_pays_nothing(self):
        self.order(until=0)
        self.assertNotEqual(self.say("gotowe").intent, "task_reward")
        self.order()
        self.assertNotEqual(self.say("kochanie, szybciej").intent, "task_reward")
        self.assertIsNotNone(self.c._spont_task)

    def test_her_refusal_order_comes_first(self):
        self.c.persona_cfg = cfg(1.0)
        self.say("kochanie, ruchaj mnie mocniej", request="hard")
        self.order()
        o = self.say("gotowe", request="none")
        self.assertEqual(o.intent, "hard")


class InstructiveRefusal(Server):
    def test_a_refusal_without_a_demand_says_what_to_do(self):
        # 08:48:32 "Nie. I nie dąsaj się." - no hint that asking again, nicer, would work
        self.c.persona_cfg = cfg(0.0)
        o = self.say("kochanie, proszę, spuść się na mnie", request="lube_fire", demand="none", denied="Nie. I nie dąsaj się.")
        self.assertEqual(o.status, "denied")
        self.assertIn(o.extra["say"], P["manners"]["denials"]["beg"])


class NoWakeWord(Server):
    def setUp(self):
        super().setUp()
        self.c.wake_cfg_optional_for_commands = True
        self.c._window_until = 0                         # outside her reply window

    def test_a_listed_command_works_without_the_wake_word(self):
        self.c.persona_cfg = cfg(0.0, base_p_overrides={"hard": 1.0})
        o = self.say("ruchaj mnie mocniej", request="hard", addressed=False)
        self.assertEqual(o.intent, "hard")               # it reached her (her dice decide), not "no wake word"
        self.assertIn(o.status, ("executed", "denied"))
        self.assertEqual(len(FakePani.calls), 1)

    def test_loose_talk_still_needs_it(self):
        o = self.say("ale dzisiaj ładna pogoda", request="none")
        self.assertEqual(o.detail, "no wake word")
        self.assertEqual(FakePani.calls, [])

    def test_a_command_over_her_counts_unless_it_is_her_echo(self):
        self.assertTrue(self.c.command_over_her("ruchaj mnie mocniej", ["Leżysz pokryta i bezsilna."]))
        self.assertFalse(self.c.command_over_her("ruchaj mnie mocniej", ["Ruchaj mnie mocniej, mówisz? Jeszcze nie."]))
        self.assertFalse(self.c.command_over_her("dobra dziewczynka", ["Dobra dziewczynka."]))


if __name__ == "__main__":
    unittest.main()


class OrdersInNarration(Server):
    def setUp(self):
        super().setUp()
        import copy
        self.c.persona_cfg = copy.deepcopy(P)
        n = self.c.persona_cfg["narration"]
        n["min_gap_seconds"] = [0, 0]
        n["address"]["enabled"] = False
        n["tasks"]["enabled"] = True                             # (another test module switches them off in the shared config)
        n["tasks"]["rewards"]["enabled"] = True
        n["tasks"]["share"] = [1.0]                              # every line an order
        n["tasks"]["rewards"]["tail_share"] = 1.0                # and every order says it pays
        self.c.persona.narrate = lambda *a, **k: "Linia."
        self.say("kochanie, jestem twoja", request="none")      # a session is on
        self.said.clear()

    def first_line(self):
        for _ in range(400):
            self.clock.t += 1
            line = self.c.idle_narration()
            if line:
                return line
        self.fail("no narration")

    def test_her_order_says_it_pays_and_is_remembered(self):
        rewards = self.c.persona_cfg["narration"]["tasks"]["rewards"]
        line = self.first_line()
        self.assertTrue(any(line.endswith(t) for t in rewards["tails"]), line)
        self.assertIsNotNone(self.c._spont_task)
        self.assertIn(self.c._spont_task["line"], line)
        o = self.say("gotowe")
        self.assertEqual(o.intent, "task_reward")
        for t in self.c._reward_timers:
            t.cancel()

    def test_bank_orders_carry_their_own_done_words(self):
        self.c.persona_cfg["narration"]["tasks"]["rewards"]["bank_share"] = 1.0
        self.first_line()
        bank = [t["line"] for v in TD["tasks"].values() for t in v]
        self.assertIn(self.c._spont_task["line"], bank)
        self.assertTrue(self.c._spont_task["done"])

    def test_the_reward_is_not_said_the_same_way_twice_in_a_row(self):
        rewards = self.c.persona_cfg["narration"]["tasks"]["rewards"]
        tails, heads = rewards["tails"], rewards["head_repeats"]
        said = []
        while len(said) < 8:
            line = self.first_line()
            tail = next((t for t in tails if line.endswith(t)), None)
            self.c._spont_task = None
            if tail is None:                                  # "Powtórz: ..." - the reward phrase goes in front
                self.assertTrue(any(line.startswith(h) for h in heads), line)
                continue
            said.append(tail)
        self.assertTrue(all(a != b for a, b in zip(said, said[1:])), said)
        self.assertGreater(len(set(said)), 4, said)


class SessionFixes(Server):
    """from the session 2026-11-20 10:50-11:05"""

    def test_a_tease_goes_back_after_its_time(self):
        self.c.persona_cfg = cfg(0.0, escalation=dict(P["escalation"], tease_chance=[1.0], tease_seconds=[0.05, 0.05]))
        o = self.say("kochanie, spuść się na mnie", request="lube_fire", tease_actions=[{"step": "slower", "times": 1}])
        self.assertEqual(o.extra.get("tease"), ["slower"])
        self.c._reward_timers[-1].join(2)
        actions = [st["action"] for steps in self.runs for st in steps]
        self.assertEqual(len(actions), 2)
        self.assertTrue(actions[0].endswith("Speed::Slower") and actions[1].endswith("Speed::Faster"), actions)

    def test_repeating_her_sentence_is_doing_her_order(self):
        # 10:58 "Powtórz, głośno: jestem posłuszną sissi." -> "Jestem posłuszną sissy." went to the dice
        self.c._spont_task = {"line": "Powtórz, głośno: jestem posłuszną sissi.", "done": [], "side": "rear", "until": 1e9}
        o = self.say("Jestem posłuszną sissy.")
        self.assertEqual(o.intent, "task_reward")
        for t in self.c._reward_timers:
            t.cancel()

    def test_a_promised_shot_is_fired(self):
        # 11:02:48 "...masz teraz gorącą falę na twarz" in a plain talk turn - nothing was fired
        o = self.say("kochanie, jestem twoją szmatą", request="none", granted="Za to masz teraz gorącą falę na twarz, moja dziwko.")
        self.assertEqual((o.status, o.intent), ("executed", "lube_fire"))
        self.assertTrue(o.extra["promise"])
        self.assertEqual(len(self.runs), 1)

    def test_plain_talk_fires_nothing(self):
        o = self.say("kochanie, jestem twoja", request="none", granted="Grzeczna. Jesteś moja.")
        self.assertEqual(o.status, "talk")
        self.assertEqual(self.runs, [])

    def test_a_wish_with_nie_is_not_defiance(self):
        # 11:05:12 "Nie oszczędzaj mnie." -> punished for 90 s
        self.say("kochanie, nie oszczędzaj mnie", request="hard", defiance=True)
        self.assertEqual(self.c.penalty_remaining(), 0)
        self.say("kochanie, pierdol mnie mocniej", request="hard", defiance=True)
        self.assertEqual(self.c.penalty_remaining(), 0)
        self.say("nie chcę", request="none", defiance=True)
        self.assertGreater(self.c.penalty_remaining(), 0)

    def test_her_order_tells_the_word_and_repeat_orders_keep_the_sentence(self):
        r = P["narration"]["tasks"]["rewards"]
        self.assertIn("zrobione", r["tail"])
        from controller import repeat_target
        for head in r["head_repeats"]:
            self.assertEqual(repeat_target(head + " Powtórz, głośno: jestem posłuszną sissi."), "jestem posłuszną sissi.")
        done = [normalize(w) for w in TD["done_words"]]
        for tail in r["tails"]:                       # every wording names a word that really counts as done
            self.assertTrue(any(re.search(r"\b" + re.escape(w) + r"\b", normalize(tail)) for w in done), tail)



class CumAndAddress(Server):
    """user, 2026-11-20: every cum = 5 shots, half of them behind, no "moja własność\""""

    def test_every_shot_becomes_five(self):
        self.c.shots_per_cum = 5
        self.c._run_raw([{"action": "{target}::Hismith::Rear::LubeLauncher::Fire", "args": []},
                         {"action": "{target}::Hismith::LubeLauncher::FireMany", "args": [3]},
                         {"action": "{target}::Hismith::Speed::Faster", "args": []}])
        self.assertEqual(self.runs[-1], [{"action": "{target}::Hismith::Rear::LubeLauncher::FireMany", "args": [5]},
                                         {"action": "{target}::Hismith::LubeLauncher::FireMany", "args": [5]},
                                         {"action": "{target}::Hismith::Speed::Faster", "args": []}])

    def test_a_granted_cum_without_a_side_goes_behind_about_half_the_time(self):
        self.c.shots_per_cum = 5
        self.c.persona_cfg = cfg(0.0, base_p_overrides={"lube_fire": 1.0}, base_p=1.0)
        sides = []
        for seed in range(40):
            self.c.rng.seed(seed)
            self.runs.clear()
            self.clock.t += 30
            self.say("kochanie, proszę, spuść się", request="lube_fire", side="front")
            actions = [st["action"] for steps in self.runs for st in steps if "LubeLauncher" in st["action"]]
            if actions:
                sides.append("Rear" if "::Rear::" in actions[0] else "Front")
        self.assertGreater(sides.count("Rear"), 8)
        self.assertGreater(sides.count("Front"), 8)

    def test_she_is_told_where_it_goes(self):
        self.c.persona_cfg = cfg(0.0)
        need = self.c._need_persona("kochanie, spuść się")
        self.assertIn(need.state["wytrysk_gdzie"], ("tyl", "przod"))

    def test_the_words_decide_when_he_says_it(self):
        self.c.shots_per_cum = 5
        self.c.persona_cfg = cfg(0.0, base_p_overrides={"lube_fire": 1.0}, base_p=1.0, last_second=dict(P["last_second"], enabled=False))
        for seed in range(10):
            self.c.rng.seed(seed)
            self.runs.clear()
            self.clock.t += 30
            o = self.say("kochanie, proszę, spuść mi się do ust", request="lube_fire", side="rear")
            if o.status != "executed":
                continue                                     # the dice (at most 95 %)
            actions = [st["action"] for steps in self.runs for st in steps if "LubeLauncher" in st["action"]]
            self.assertTrue(actions and "::Front::" in actions[0], actions)

    def test_moja_wlasnosc_is_never_said_as_her_name(self):
        from lines import scrub
        self.assertEqual(scrub("Dobrze, moja własność.")[0], "Dobrze, moja dziewczynko.")
        self.assertEqual(scrub("Nie teraz, moja właścicielko. Czekaj.")[0], "Nie teraz, moja dziewczynko. Czekaj.")
        self.assertEqual(scrub("Jesteś moją własnością.")[0], "Jesteś moją własnością.")
        self.assertNotIn("moja własność", CFG["persona"]["address"]["names"])


class SecondSession(Server):
    """from the session 2026-11-20 11:28-11:37"""

    def test_a_mode_she_reads_into_proszę_is_not_run(self):
        # 11:32:29 "Proszę cię, ładnie." -> mode_8 ran (the model guessed it from the history)
        self.c.persona_cfg = cfg(0.0, base_p=1.0, max_p=1.0)
        o = self.say("kochanie, proszę cię, ładnie", request="mode_8")
        self.assertNotEqual(o.intent, "mode_8")
        self.assertEqual(o.extra.get("mode_request_dropped"), "mode_8")
        self.assertFalse(any("Mode::" in st["action"] for steps in self.runs for st in steps))

    def test_his_own_mode_request_runs(self):
        self.c.persona_cfg = cfg(0.0, base_p=1.0, max_p=1.0, manners=dict(P["manners"], politeness_factor=1.0, ignore_demand_factor=1.0))
        o = self.say("kochanie, włącz tryb ósmy", request="mode_8")
        self.assertEqual((o.status, o.intent), ("executed", "mode_8"))
        o = self.say("kochanie, wróć do filmu", request="script")
        self.assertEqual((o.status, o.intent), ("executed", "script"))

    def test_her_plan_never_switches_the_mode(self):
        # 11:34:44 "Uwielbiam, jak mnie jebią w dupę." -> improvise ran mode_8 + faster x2
        self.c.persona_cfg = cfg(0.0, base_p=1.0, max_p=1.0)
        self.say("kochanie, proszę, uwielbiam, jak mnie jebią w dupę", request="improvise",
                 grant_actions=[{"step": "mode_8", "times": 1}, {"step": "faster", "times": 2}])
        actions = [st["action"] for steps in self.runs for st in steps]
        # since 2026-11-26 nor the pace: dirty talk is no command, the machine stays with the film
        self.assertFalse(any("Mode::" in a or "Speed::" in a for a in actions), actions)
        del self.runs[:]
        self.clock.t += 120
        self.say("kochanie, proszę, mocniej, uwielbiam, jak mnie jebią w dupę", request="improvise",
                 grant_actions=[{"step": "mode_8", "times": 1}, {"step": "faster", "times": 2}])
        actions = [st["action"] for steps in self.runs for st in steps]
        self.assertTrue(any("Speed::Faster" in a for a in actions), actions)      # he asked for more: her plan runs
        self.assertFalse(any("Mode::" in a for a in actions), actions)

    def test_every_ask_is_granted_with_the_live_config(self):
        from test_manners import CFG as _C  # noqa: F401  (the pinned test config is not the live one)
        from voice_control import load_config
        live, _ = load_config(os.path.join(os.path.dirname(__file__), "..", "commands.json"))
        self.c.persona_cfg = live["persona"]
        self.c.wake_cfg_optional_for_commands = True             # as in the tool (wake.optional_for_commands)
        for text, req in (("kochanie, spuść się", "lube_fire"), ("kochanie, ruchaj mnie mocniej", "hard"),
                          ("spuść się na mnie", "lube_fire"), ("kochanie, wróć do filmu", "script")):
            self.clock.t += 60
            o = self.say(text, request=req, demand="none")
            self.assertEqual(o.status, "executed", (text, o.detail))

    def test_a_claim_of_a_change_that_did_not_happen_is_not_said(self):
        # 11:35:15 talk: "Masz, misiu. Tryb ósmy i podwójne przyspieszenie. Bierz." - nothing ran
        o = self.say("kochanie, jestem ich dziwką", request="none", granted="Masz, misiu. Tryb ósmy i podwójne przyspieszenie. Bierz.")
        self.assertEqual(o.status, "talk")
        self.assertNotIn("Tryb", o.extra.get("say", ""))
        self.assertTrue(o.extra.get("claim_dropped"))
        self.assertEqual(self.runs, [])


class FilmStage(Server):
    """user, 2026-11-20: gentle while the film warms up, then from the middle of the scale up with the script's pace"""

    class FakeScene:
        def __init__(self):
            self.pos, self.dur, self.tempo = 0.0, 1800.0, None

        def progress(self):
            return (self.pos, self.dur)

        def now(self):
            return {"act": "fucked", "tempo": self.tempo} if self.tempo else None

        def pending(self):
            return None

    def setUp(self):
        super().setUp()
        import copy
        self.c.persona_cfg = copy.deepcopy(self.c.persona_cfg)
        esc = self.c.persona_cfg["escalation"]
        esc["film"] = {"enabled": True, "warmup_share": 0.1, "gentle_share": 0.35, "warmup_seconds": [90, 300],
                       "by_tempo": {"still": 2, "slow": 2, "medium": 3, "fast": 4, "max": 4}, "default_stage": 2,
                       "drop_after_seconds": 45}
        self.s = self.FakeScene()
        self.c.scene = self.s

    def test_gentle_while_it_warms_up(self):
        self.c._heat = 1000.0                                   # however hot the talk was
        self.s.pos = 40                                         # 30 min film: warm-up 3 min, gentle the first ~63 s
        self.assertEqual(self.c.stage(), 0)
        self.s.pos = 120
        self.assertEqual(self.c.stage(), 1)
        self.s.pos = 200
        self.assertEqual(self.c.stage(), 2)                     # no pace known: the middle

    def test_then_the_pace_decides_from_the_middle_up(self):
        self.s.pos = 900
        for tempo, stage in (("slow", 2), ("medium", 3), ("fast", 4)):
            self.s.tempo = tempo
            self.assertEqual(self.c.stage(), stage)

    def test_it_comes_down_slowly(self):
        self.s.pos, self.s.tempo = 900, "fast"
        self.assertEqual(self.c.stage(), 4)
        self.s.tempo = "slow"
        self.clock.t += 10
        self.assertEqual(self.c.stage(), 4)
        self.clock.t += 50
        self.assertEqual(self.c.stage(), 3)
        self.clock.t += 50
        self.assertEqual(self.c.stage(), 2)

    def test_no_film_the_heat_decides(self):
        self.c.scene = None
        self.c._heat = 1000.0
        self.assertEqual(self.c.stage(), 4)


class ThirdSession(Server):
    """from the session 2026-11-20 12:17-12:47"""

    def live(self, **kw):
        base = dict(base_p=1.0, max_p=1.0, base_p_overrides={}, last_second=dict(P["last_second"], enabled=False),
                    manners=dict(P["manners"], politeness_factor=1.0, ignore_demand_factor=1.0, penalty_seconds=0,
                                 task_demands=dict(TD, enabled=False)),
                    lube=dict(P["lube"], rear_share=0.5, both_share=0.0))
        base.update(kw)
        self.c.persona_cfg = dict(P, **base)
        self.c.shots_per_cum = 5

    def actions(self):
        return [st["action"] for steps in self.runs for st in steps]

    def test_her_own_words_coming_back_are_dropped(self):
        # 12:37-12:47: she answered herself for ten minutes and "mocniej" ran fourteen times
        self.live()
        self.c.note_spoken("Masz, moja dzika. Teraz się nie zatrzymuj.")
        o = self.say("Masz moja dzika, teraz nie zatrzymuj.", request="hard")
        self.assertEqual(o.detail, "her own voice (echo)")
        self.assertEqual(self.runs, [])
        self.assertEqual(FakePani.calls, [])

    def test_repeating_what_she_asked_is_not_an_echo(self):
        self.live()
        self.c.note_spoken("Powtórz za mną: jestem ich dziwką.")
        self.c._repeat_target = "jestem ich dziwką."
        self.assertFalse(self.c.is_her_echo("Jestem ich dziwką."))

    def test_back_to_the_film_reaches_every_machine(self):
        # 12:32 "wróć do filmu" went to Front::Mode::Script (the side of the last cum): the rear stayed in mode B
        self.live()
        self.say("kochanie, spuść mi się na twarz", request="lube_fire")
        self.runs.clear()
        self.clock.t += 30
        self.say("kochanie, wróć do filmu", request="script")
        modes = [a for a in self.actions() if "Mode::" in a or "Boost::" in a]
        self.assertTrue(modes)
        self.assertTrue(all("::Front::" not in a and "::Rear::" not in a for a in modes), modes)

    def test_a_certain_request_runs_before_she_answers(self):
        self.live()
        FakePani.table["kochanie, pieprz mnie mocniej"] = turn(request="hard", granted="Masz. Bierz.")
        self.clock.t += 1
        result = self.c._handle("kochanie, pieprz mnie mocniej")
        self.assertTrue(self.runs, "it ran at once, before the model")
        self.assertEqual(result.state.get("juz_zrobione"), "hard")
        o = self.c._finish_persona("kochanie, pieprz mnie mocniej", self.c._ask_persona(result))
        self.assertEqual((o.status, o.intent, o.extra["say"]), ("executed", "hard", "Masz. Bierz."))
        self.assertEqual(len(self.runs), 1)                      # not twice

    def test_zalej_mnie_fires_both_launchers(self):
        self.live()
        self.clock.t += 30
        self.say("kochanie, zalej mnie", request="lube_many")
        lube = [a for a in self.actions() if "LubeLauncher" in a]
        self.assertEqual(lube, ["{target}::Hismith::LubeLauncher::FireMany"])   # no side = every launcher

    def test_some_cums_are_double(self):
        self.live(lube=dict(P["lube"], rear_share=0.5, both_share=0.3))
        sides = [self.c._roll_cum_side() for _ in range(300)]
        self.assertGreater(sides.count("both"), 60)
        self.assertGreater(sides.count("rear"), 60)
        self.assertGreater(sides.count("front"), 60)

    def test_a_repeated_nudge_is_not_said(self):
        self.c._remember_said("Powiedz: jestem niczyja bez Pani.")
        self.assertTrue(self.c.is_repeat("Powiedz: jestem niczyja bez Pani."))


class LouderWhispers(unittest.TestCase):
    def test_gain_makes_pcm_louder_and_clips(self):
        import array
        from tts import amplify
        pcm = array.array("h", [1000, -1000, 30000]).tobytes()
        out = array.array("h", b"".join(amplify([pcm[:3], pcm[3:]], 10)))
        self.assertEqual(list(out)[:2], [3162, -3162])
        self.assertEqual(out[2], 32767)

    def test_the_whisper_preset_is_louder(self):
        from tts import preset_gain
        self.assertGreaterEqual(preset_gain(CFG["persona"]["tts"]["delivery"], "whisper"), 8)


class FourthSession(Server):
    """user, 2026-11-20 afternoon"""

    class Paused:
        def __init__(self, paused):
            self.p = paused

        def paused(self):
            return self.p

        def progress(self):
            return None

        def now(self):
            return None

        def pending(self):
            return None

    def test_a_paused_film_silences_her(self):
        self.c.scene = self.Paused(True)
        self.assertTrue(self.c.film_paused())
        self.c._last_user = self.clock.t
        self.clock.t += 120
        self.assertIsNone(self.c.idle_nudge())
        self.assertIsNone(self.c.idle_narration())
        self.c.scene = self.Paused(False)
        self.assertFalse(self.c.film_paused())

    def test_the_films_english_is_not_him(self):
        for text in ("Oh yeah, fuck me harder baby.", "Come on, suck it, yes.", "Nech mě rucháju mocní.", "Прими мат нас."):
            self.assertTrue(self.c.is_film_voice(text), text)
        for text in ("kochanie, szybciej", "spuść się na mnie", "jestem ich dziwką", "zrobione", "kochanie, wróć do filmu",
                     "mocniej", "trąbka", "spusc mi sie do ust"):
            self.assertFalse(self.c.is_film_voice(text), text)
        o = self.say("Oh yeah, fuck me harder baby.", request="hard")
        self.assertEqual(o.detail, "the film's voice (not Polish)")

    def test_the_machine_switch_is_a_voice_command(self):
        o = self.say("kochanie, maszyna do przodu")
        self.assertEqual((o.status, o.intent), ("executed", "machine_front"))
        self.assertEqual(self.runs[-1], [{"action": "{target}::Hismith::MachineSide::Set", "args": ["front"]}])
        self.clock.t += 5
        o = self.say("kochanie, zamień maszynę")
        self.assertEqual(o.intent, "machine_toggle")

    def test_both_launchers_to_one_side(self):
        # user 2026-12-01: only cum words set the launchers' side; no shot comes with it
        for text, intent, side in (("kochanie, sperma do ust", "launchers_front", "front"),
                                   ("kochanie, spuszczaj mi się do dupy", "launchers_rear", "rear"),
                                   ("kochanie, sperma normalnie", "launchers_default", "default")):
            self.clock.t += 25
            o = self.say(text)
            self.assertEqual((o.status, o.intent), ("executed", intent), text)
            self.assertEqual(self.runs[-1], [{"action": "{target}::Hismith::LaunchersSide::Set", "args": [side]}])
        for text in ("kochanie, sperma odwrotnie", "kochanie, zamień spermę", "kochanie, spuszczaj mi się na odwrót"):
            self.clock.t += 25
            o = self.say(text)
            self.assertEqual((o.status, o.intent), ("executed", "launchers_swap"), text)
            self.assertEqual(self.runs[-1], [{"action": "{target}::Hismith::LaunchersSide::Swap", "args": []}])
        for text, intent in (("kochanie, spuszczaj mi się oboma chujami w usta", "launchers_front"),
                             ("kochanie, spuszczaj mi się oboma chujami na twarz", "launchers_front"),
                             ("kochanie, sperma z tyłu", "launchers_rear"), ("kochanie, sperma jak było", "launchers_default")):
            self.clock.t += 25
            self.assertEqual(self.say(text).intent, intent, text)

    def test_the_new_lines_are_in_the_bank(self):
        seed = " | ".join(x for v in P["narration"]["pool"]["seed"].values() for x in v)
        for needle in ("Już nie masz chuja", "Masz cycki i piękne nogi", "Oni się nigdy nie zaspokoją",
                       "nie mogą przestać", "Naćpali ciebie i siebie", "Uwielbiają cię ruchać w dupcię", "Sprzedałam cię"):
            self.assertIn(needle, seed)


class EaseOff(Server):
    def test_too_much_brings_calm_even_without_mode_words(self):
        # 14:28:37 "Kurwa, to jest zbyt mocne dla mnie." -> calm was dropped by the mode rule
        self.c.persona_cfg = dict(P, base_p=1.0, max_p=1.0, base_p_overrides={},
                                  manners=dict(P["manners"], politeness_factor=1.0, ignore_demand_factor=1.0))
        o = self.say("kochanie, to jest zbyt mocne dla mnie", request="calm")
        self.assertEqual((o.status, o.intent), ("executed", "calm"))

    def test_a_mode_named_by_its_number_counts(self):
        from controller import MODE_WORDS
        for text in ("włącz ósmy", "daj czwarty", "kochanie, szósty proszę", "tryb 3"):
            self.assertTrue(MODE_WORDS.search(text), text)
        self.assertFalse(MODE_WORDS.search("proszę cię, ładnie"))


class FifthSession(Server):
    """from the session 2026-11-20 15:02-15:25"""

    def test_the_wake_word_at_the_end_counts(self):
        # 15:02:41 "Jesteś tam, kochanie?" -> "no wake word"
        o = self.say("Jesteś tam, kochanie?", request="none", granted="Jestem.")
        self.assertNotEqual(o.detail, "no wake word")
        self.assertEqual(self.c._wake_at_the_end("Jesteś tam, kochanie?"), "kochanie, jestes tam")

    def test_no_stt_hint(self):
        from voice_control import stt_prompt
        prompt = stt_prompt(INTENTS_ALL, CFG["wake"]["words"])
        self.assertEqual(prompt, "")                     # even the wake words alone came back instead of his words

    def test_swap_ass_and_mouth_is_the_machine_toggle(self):
        o = self.say("kochanie, zamiana dupy z ustami")
        self.assertEqual((o.status, o.intent), ("executed", "machine_toggle"))
        self.assertEqual(self.runs[-1], [{"action": "{target}::Hismith::MachineSide::Toggle", "args": []}])

    def test_every_film_gets_its_own_scenario(self):
        class Film:
            path = "A.mp4"
        self.c.scene = Film()
        first = self.c._refresh_storyline()
        self.assertEqual(len(first), 4)
        self.assertEqual(self.c._refresh_storyline(), first)        # the same film keeps it
        seen = {tuple(first)}
        for i in range(8):
            Film.path = f"B{i}.mp4"
            seen.add(tuple(self.c._refresh_storyline()))
        self.assertGreater(len(seen), 5)                             # another film, another story
        self.assertIn("scenariusz_tego_filmu", self.c._persona_state())


class SixthSession(Server):
    """from the session 2026-11-20 15:49-15:57"""

    def test_every_form_of_the_swap(self):
        for text in ("zamień dupę z ustami", "zamień usta z dupą", "Zamknij dupę z ustami.", "zamieńmy usta i dupę",
                     "zamiana ust na dupę", "przełóż maszynę z dupy do ust", "kochanie, zamień tyłek z buzią",
                     "zmień usta na dupę"):
            self.clock.t += 20
            o = self.say(text)
            self.assertEqual(o.intent, "machine_toggle", text)
        for text in ("ruchaj mnie w dupę", "spuść mi się do ust", "zamknij buzię"):
            self.assertIsNone(self.c._machine_swap(text), text)

    def test_she_says_where_the_machine_is_and_a_repeat_does_not_send_it_back(self):
        self.clock.t += 20
        o = self.say("kochanie, zamień usta z dupą")
        self.assertEqual(o.status, "executed")
        self.assertIn(o.extra["say"], P["machine_lines"]["front"])
        self.clock.t += 5
        again = self.say("kochanie, zamień usta z dupą")
        self.assertEqual(again.status, "cooldown")                # 15:51: the second one switched it back
        self.clock.t += 20
        o = self.say("kochanie, zamień dupę z ustami")
        self.assertIn(o.extra["say"], P["machine_lines"]["rear"])

    def test_mfp_knows_where_it_is(self):
        class S:
            machine_side = "front"
            def paused(self): return False
            def progress(self): return None
            def now(self): return None
            def pending(self): return None
        self.c.scene = S()
        self.clock.t += 20
        o = self.say("kochanie, zamiana dupy z ustami")
        self.assertIn(o.extra["say"], P["machine_lines"]["rear"])    # it was in front (moved by the button)

    def test_dosc_eases_off_and_stop_pauses(self):
        from voice_control import load_config
        live, intents = load_config(os.path.join(os.path.dirname(__file__), "..", "commands.json"))
        calm = next(i for i in intents if i.id == "calm")
        self.assertEqual([s["action"].split("::", 2)[-1] for s in calm.steps], ["Speed::Slower", "Speed::Slower", "Depth::Shallower"])
        pause = next(i for i in intents if i.id == "pause")
        self.assertIn("stop", pause.phrases)


class StoryMovesOn(Server):
    def test_a_new_story_comes_during_the_film(self):
        class Film:
            path = "A.mp4"
        self.c.scene = Film()
        first = tuple(self.c._refresh_storyline())
        self.clock.t += 60
        self.assertEqual(tuple(self.c._refresh_storyline()), first)           # a minute later: the same story
        stories = {first}
        for _ in range(6):
            self.clock.t += 15 * 60                                            # past storyline_minutes
            stories.add(tuple(self.c._refresh_storyline()))
        self.assertGreater(len(stories), 3)


class ModeC(Server):
    def test_mode_c_is_the_full_stroke(self):
        from matcher import match
        for text in ("tryb c", "włącz tryb ce", "pełny ruch", "pełny zakres", "na całą długość"):
            m, _ = match(text, INTENTS_ALL)
            self.assertEqual(m.intent.id if m else None, "mode_c", text)
        c = next(i for i in INTENTS_ALL if i.id == "mode_c")
        self.assertEqual(c.steps, [{"action": "{target}::Hismith::Mode::Set", "args": [14]}])
        self.assertIn("mode_c", P["gated"])


class SeventhSession(Server):
    """2026-11-24: half of his utterances were moans, each one answered (her lines repeated); STT hallucinations in
    Japanese / Turkish / the prompt itself reached her; his own fantasy did not change her story"""

    def test_moans_are_recognised_and_words_are_not(self):
        for text in ("Mhm.", "Ach...", "Hm?", "Aha.", "Mhm, mhm.", "Eh...", "Mmm...", "A?", "Ooo...", "Hahaha."):
            self.assertTrue(self.c.is_moan(text), text)
        for text in ("Nie.", "Dziękuję.", "No.", "Jestem dziwką.", "kochanie", "OK.", "mhm, szybciej"):
            self.assertFalse(self.c.is_moan(text), text)

    def test_she_answers_only_some_moans(self):
        answered = 0
        for _ in range(9):
            self.clock.t += 10
            o = self.say("Mhm.", request="none")
            answered += o.detail != "a moan (she lets it be)"
        self.assertLessEqual(answered, 3)
        self.assertGreaterEqual(answered, 1)

    def test_foreign_hallucinations_and_the_prompt_are_ignored(self):
        for text in ("はい。", "ああ、ああ、ああ。", "嗯", "음.", "Haydi şuymuş.", "context: ###\n\n###"):
            o = self.say(text, request="none")
            self.assertEqual(o.status, "ignored", text)
        self.assertFalse(self.c.is_film_voice("Jestem w trans dziewczyną."))

    def test_his_fantasy_leads_the_story(self):
        import copy
        self.c.persona_cfg = copy.deepcopy(P)
        cfg = self.c.persona_cfg["narration"]
        self.say("W ciągu dnia jesteś bezrobotny, więc przyszli sobie poruchać.", request="none")
        picks = []
        for _ in range(30):
            themes = self.c._narration_themes(cfg, stage=4)
            picks.append(self.c.rng.choice(themes).split(" - ")[0])
            self.c._themes_recent.append(next(t for t in cfg["themes"] if t.startswith(picks[-1] + " - ")))
        followed = sum(p in ("bezrobotna z wyboru", "klucze u nich") for p in picks)
        self.assertGreater(followed, 12, picks)
        self.clock.t += 6 * 60                                    # five minutes later the story is hers again
        later = [self.c.rng.choice(self.c._narration_themes(cfg, stage=4)).split(" - ")[0] for _ in range(20)]
        self.assertLess(sum(p in ("bezrobotna z wyboru", "klucze u nich") for p in later), 10, later)

    def test_new_themes_have_seeds_at_every_level(self):
        n = P["narration"]
        for name in ("płynna", "jedna litera", "zaakceptowali ją", "ich ulubiona", "lepsza niż kobieta", "bezrobotna z wyboru",
                     "klucze u nich", "pokazują ją kumplom", "trans dziura", "trans dziwka na telefon"):
            theme = next(t for t in n["themes"] if t.startswith(name + " - "))
            self.assertGreaterEqual(len(n["pool"]["seed"][theme]), 10, name)
            self.assertTrue(all(len(n["pool"]["seed_up"][name][k]) >= 5 for k in ("1", "2")), name)
            self.assertTrue(any(name in v for v in n["theme_stages"].values()), name)


class Moaning(Server):
    """2026-11-24 (2): his moaning is good - she should hear it and answer with his fantasy, and it must not silence her"""

    def setUp(self):
        super().setUp()
        import copy
        self.c.persona_cfg = copy.deepcopy(P)
        self.say("kochanie, jestem twoja", request="none")      # a session is on
        self.said.clear()

    def test_an_answered_moan_says_she_hears_it_and_goes_on_with_his_fantasy(self):
        class Pool:
            def __init__(self):
                self.asked = []
            def take(self, theme, rng=None):
                self.asked.append(theme)
                return "Linia o " + theme.split(" - ")[0] + "."
            def left(self, theme):
                return 10
            def remember(self, line):
                pass
            def is_repeat(self, line):
                return False
        self.c.pool = Pool()
        self.c._take_line = lambda theme, stage, soft=False: (self.c.pool.take(theme), theme)
        self.say("W ciągu dnia jesteś bezrobotna, przyszli sobie poruchać.", request="none")
        self.clock.t += 400                                         # past follow_minutes: still his fantasy
        lines = []
        for _ in range(12):
            self.clock.t += 8
            o = self.say("Mhm.", request="none")
            if o.extra.get("moan"):
                lines.append(o.extra["say"])
        self.assertGreaterEqual(len(lines), 2)
        openers = [x for v in P["moans"]["openers"].values() for x in v]
        for line in lines:
            self.assertTrue(any(line.startswith(x) for x in openers), line)
            self.assertTrue("bezrobotna z wyboru" in line or "klucze u nich" in line, line)

    def test_moaning_does_not_silence_her_narration(self):
        n = self.c.persona_cfg["narration"]
        self.clock.t += 5
        self.say("Mhm.", request="none")
        self.assertTrue(self.c.moaning())
        self.assertLessEqual(self.c._quiet_after_user(n), P["moans"]["quiet_seconds"])
        self.say("kochanie, szybciej", request="none")
        self.assertFalse(self.c.moaning())
        self.assertEqual(self.c._quiet_after_user(n), float(n.get("quiet_after_user", 20)))


class RepeatWord(Server):
    """2026-11-24 (3): not "powtórz" every time - synonyms, and the order to repeat is still understood"""

    def test_powtorz_is_varied_and_still_an_order_to_repeat(self):
        from controller import repeat_target
        lines = ["Powtórz za mną: jestem ich trans dziwką.", "Powtórz: jestem ich dziewczynką do ruchania.",
                 "Dobrze, dziwko, powtórz to mocniej.", "Powtórz, że nie masz własnej woli.", "Powtórz, głośno: jestem posłuszną sissi."]
        words = []
        for _ in range(4):
            for line in lines:
                out = self.c.vary_repeat_word(line)
                words.append(out.split(":")[0].split(",")[0])
                if ":" in line:
                    self.assertEqual(repeat_target(out), repeat_target(line), out)
                self.assertNotIn("Szepnij, głośno", out)
        self.assertLess(sum("owtórz" in w for w in words), len(words) // 3, words)
        self.assertEqual(self.c.vary_repeat_word("Dziękuję, że się nie powtarzasz."), "Dziękuję, że się nie powtarzasz.")


class ExplicitDone(Server):
    """user 2026-12-03: an order is done only when he says the word she named (2026-12-02: "Już.", "Dziękuję.",
    "Na ręko Mario chciał..." paid shots); every rewarded order names it"""
    order = Rewards.order
    def test_noise_and_thanks_do_not_count(self):
        for text in ("Już.", "Dziękuję.", "wypinam", "tak pani", "Na ręko Mario chciał, a Roma nie wypuścił już stamtąd."):
            self.order()
            o = self.say(text)
            self.assertNotEqual(o.intent, "task_reward", text)

    def test_the_named_words_count(self):
        for text in ("zrobione", "Gotowe!", "kochanie, zrobiłam", "wykonane"):
            self.c._last_lube = -1e9
            self.order()
            o = self.say(text)
            self.assertEqual(o.intent, "task_reward", text)

    def test_every_tail_names_a_done_word(self):
        r = P["narration"]["tasks"]["rewards"]
        self.assertEqual(float(r["tail_share"]), 1.0)
        words = {w.lower() for w in TD["done_words"]}
        for tail in r["tails"] + [TD["tail"]]:
            self.assertTrue(any(w in tail.lower() for w in words), tail)
