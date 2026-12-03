"""the session of 2026-11-26: the machine left the film's script on its own (47 "hard" read into moans and dirty talk,
each faster twice + deeper: full depth at a fixed pace), "dwa chuje z przodu" fired the launchers instead of moving them,
the bank's scenarios were hardly heard, and at 11:52 she stopped hearing him for the rest of the session."""
import copy
import os
import struct
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from conversation import LiveLoop  # noqa: E402
from realtime_stt import RealtimeStt  # noqa: E402
from test_manners import CFG, P, Server  # noqa: E402
from test_persona import NOMANNERS  # noqa: E402

try:
    import numpy  # noqa: F401
    NUMPY = True
except ImportError:
    NUMPY = False


def actions(runs):
    return [st["action"].split("::", 1)[-1] for steps in runs for st in steps]


class TheMachineFollowsTheFilm(Server):
    def setUp(self):
        super().setUp()
        self.c.persona_cfg = dict(CFG["persona"], manners=NOMANNERS, base_p=1.0, max_p=1.0, base_p_overrides={}, difficulty=1.0,
                                  last_second=dict(P["last_second"], enabled=False), machine_on_command_only=True)
        self.c.wake_cfg_optional_for_commands = True

    def test_what_the_model_reads_into_dirty_talk_moves_nothing(self):
        for text in ("kochanie, mam piękne ciało", "kochanie, czuję, jak mnie rucha w dupę", "kochanie, uwielbiam, jak mnie biorą od tyłu",
                     "kochanie, do jebania i do ruchania", "kochanie, tak jest"):
            for request in ("hard", "faster", "fill", "use_me", "lock"):
                self.clock.t += 60
                o = self.say(text, request=request, granted="Bierz.")
                # (a shot of her own is still hers to give: the dice of spontaneous.lube_surprise)
                self.assertTrue(all("LubeLauncher" in a for a in actions(self.runs)), (text, request, actions(self.runs)))
                self.assertEqual(o.extra.get("machine_request_dropped"), request, (text, request))

    def test_her_own_plan_is_shots_only(self):
        o = self.say("kochanie, uwielbiam, jak mnie jebią w dupę", request="improvise",
                     grant_actions=[{"step": "faster", "times": 2}, {"step": "deeper", "times": 1}, {"step": "lube_fire", "times": 1}])
        self.assertTrue(all("LubeLauncher" in a for a in actions(self.runs)), actions(self.runs))
        self.assertNotEqual(o.status, "denied")

    def test_his_command_still_runs(self):
        o = self.say("kochanie, ruchaj mnie mocniej", request="hard", granted="Masz.")          # a phrase of the list
        self.assertEqual(o.status, "executed")
        self.assertIn("Hismith::Speed::Faster", actions(self.runs))
        del self.runs[:]
        self.clock.t += 60
        o = self.say("kochanie, przyspiesz trochę, bo to za mało dla mnie dzisiaj", request="faster", granted="Masz.")
        self.assertEqual(o.status, "executed", o.detail)                                        # his words, in a sentence
        self.assertEqual(actions(self.runs), ["Hismith::Speed::Faster"])

    def test_back_to_the_film_and_a_shot_need_no_exact_phrase(self):
        o = self.say("kochanie, niech już będzie tak jak w tym filmie", request="script", granted="Wracamy.")
        self.assertEqual(o.status, "executed", o.detail)
        self.assertIn("Hismith::Mode::Script", actions(self.runs))
        del self.runs[:]
        self.clock.t += 60
        o = self.say("kochanie, chcę poczuć twoją spermę na twarzy", request="lube_fire", granted="Łap.")
        self.assertEqual(o.status, "executed", o.detail)
        self.assertTrue(any("LubeLauncher" in a for a in actions(self.runs)))

    def test_a_breath_written_as_a_letter_is_a_moan(self):
        for text in ("H.", "F.", "E.", "A.", "Mhm.", "Ach..."):
            self.assertTrue(self.c.is_moan(text), text)
        for text in ("Tak.", "Dobrze.", "Już."):
            self.assertFalse(self.c.is_moan(text), text)


class BothLaunchersBySide(Server):
    """user 2026-12-01: one vocabulary per device - fucking words + a side move the S2, cum words set the launchers"""

    def steps(self):
        return [(st["action"].split("::", 1)[-1], st["args"]) for st in self.runs[-1]]

    def test_cum_words_set_the_launchers(self):
        self.c.wake_cfg_optional_for_commands = True
        for text, side in (("Kochanie, sperma z przodu.", "front"), ("sperma z tyłu", "rear"), ("sperma normalnie", "default"),
                           ("Spuszczaj mi się do dupy.", "rear"), ("spuszczaj mi się oboma chujami w usta", "front"),
                           ("Kochanie, spuszczaj mi się oboma chujami na twarz.", "front"), ("spuszczajcie mi się od tyłu", "rear"),
                           ("spuszczaj mi się normalnie", "default"), ("Sperma default.", "default"),
                           ("sperma tak jak było", "default"), ("Kochanie, sperma tak jak bylo", "default")):
            del self.runs[:]
            self.clock.t += 30
            o = self.c.handle(text)
            self.assertEqual((o.status, o.intent), ("executed", "launchers_" + side), text)
            self.assertEqual(self.steps(), [("Hismith::LaunchersSide::Set", [side])], text)
        self.clock.t += 30
        self.assertEqual(self.c.handle("sperma na odwrót").intent, "launchers_swap")
        self.clock.t += 3
        self.assertNotEqual(self.c.handle("kochanie, zamień spermę").status, "executed")   # said twice: no swap back
        for text in ("Spuszczanie się odwrotnie.", "sperma odwrotnie"):
            self.clock.t += 30
            self.assertEqual(self.c.handle(text).intent, "launchers_swap", text)

    def test_both_launchers_said_loosely(self):
        # 2026-12-01 12:09: "Prochanie sperma naprzód z obu chujów" fired instead of moving both launchers
        self.c.wake_cfg_optional_for_commands = True
        for text, side in (("Prochanie sperma naprzód z obu chujów.", "front"), ("niech oba chuje strzelają mi do ust", "front"),
                           ("oba chuje niech się spuszczają do dupy", "rear"), ("obie spermy do tyłu", "rear"),
                           ("sperma z dwóch chujów do buzi", "front"), ("strzelajcie mi oboma do ust", "front")):
            del self.runs[:]
            self.clock.t += 30
            o = self.c.handle(text)
            self.assertEqual((o.status, o.intent), ("executed", "launchers_" + side), text)
        for text in ("zalej mnie od przodu", "spuść mi się do ust", "daj mi spermę do ust", "chcę spermę do ust"):
            self.clock.t += 30
            self.assertFalse(str(self.c.handle(text).intent or "").startswith("launchers_"), text)

    def test_fucking_words_move_the_machine_only(self):
        self.c.wake_cfg_optional_for_commands = True
        for text, side in (("ruchaj mnie od tyłu", "rear"), ("Ruchaj moje usta.", "front"), ("dymaj mnie oboma chujami z przodu", "front"),
                           ("Kochanie, dymaj mnie od tyłu oboma chujami.", "rear"), ("pieprz mnie w dupę", "rear"),
                           ("wyruchaj mi buzię", "front"), ("rżnij mnie od tyłu", "rear")):
            del self.runs[:]
            self.clock.t += 30
            o = self.c.handle(text)
            self.assertEqual((o.status, o.intent), ("executed", "machine_" + side), text)
            self.assertEqual(self.steps(), [("Hismith::MachineSide::Set", [side])], text)   # the pace stays

    def test_old_cock_phrases_do_not_touch_the_launchers(self):
        self.c.wake_cfg_optional_for_commands = True
        for text in ("dwa chuje do przodu", "oba chuje do tyłu", "zamień chuje", "kochanie, dwa chuje normalnie"):
            del self.runs[:]
            self.clock.t += 30
            o = self.c.handle(text)
            self.assertFalse(str(o.intent or "").startswith("launchers_"), (text, o.intent))

    def test_shots_are_still_shots(self):
        self.c.wake_cfg_optional_for_commands = True
        for text in ("spuść mi się do ust", "zalej mnie od tyłu", "ruchaj mnie i spuść się do ust"):
            self.clock.t += 30
            o = self.c.handle(text)
            self.assertFalse(str(o.intent or "").startswith(("launchers_", "machine_")), (text, o.intent))
        from matcher import match
        from test_manners import INTENTS
        for text, intent in (("spuść się na mnie dwa razy", "lube_two"), ("zalej mnie", "lube_many"), ("sperma odwrotnie", "launchers_swap"),
                             ("maszyna do przodu", "machine_front")):
            m, _ = match(text, INTENTS)
            self.assertEqual(m.intent.id if m else None, intent, text)


class TwoCommandsInOneSentence(Server):
    """2026-12-01 14:06: "Panie, zamień dupę z ustami i wróć do filmu" swapped the machine; the way back was lost"""

    def test_swap_and_back_to_the_film(self):
        self.c.wake_cfg_optional_for_commands = True
        del self.runs[:]
        o = self.c.handle("Panie, zamień dupę z ustami i wróć do filmu.")
        self.assertEqual(o.intent, "machine_toggle")
        actions = [st["action"] for run in self.runs for st in run]
        self.assertTrue(any("MachineSide::Toggle" in a for a in actions), actions)
        self.assertTrue(any("Mode::Script" in a for a in actions), actions)

    def test_the_partial_ran_the_swap_the_final_brings_the_film_back(self):
        del self.runs[:]
        self.c.handle_partial("i1", "Kochanie, zamień dupę z ustami")
        o = self.c.handle_final("i1", "Kochanie, zamień dupę z ustami i wróć do filmu.")
        actions = [st["action"] for run in self.runs for st in run]
        self.assertEqual(sum("MachineSide::Toggle" in a for a in actions), 1, actions)      # swapped once
        self.assertTrue(any("Mode::Script" in a for a in actions), actions)
        self.assertEqual(o.extra.get("and_back_to_film"), "executed")


class EasingOffNeedsHisWords(Server):
    """2026-12-01 12:49: "Ja." and "Student to Mietek." were read as calm (slower x2, shallower) and the machine ran under
    the film for an hour; easing off still needs no command phrase, but it needs words that ask for it"""

    def test_noise_read_as_calm_moves_nothing(self):
        self.c.persona_cfg.update(base_p=1.0, base_p_overrides={}, step_p_overrides={})
        for text in ("Ja.", "kochanie, student to Mietek.", "kochanie, chciała tego"):
            del self.runs[:]
            o = self.say(text, request="calm", line_if_granted="Spokojnie.")
            if text.startswith("kochanie"):
                self.assertEqual(o.extra.get("ease_request_dropped") or o.extra.get("guess_dropped"), "calm", text)
            self.assertFalse([st for run in self.runs for st in run if "Slower" in st["action"] or "Shallower" in st["action"]], text)

    def test_his_own_words_still_ease_off(self):
        self.c.persona_cfg.update(base_p=1.0, base_p_overrides={}, step_p_overrides={})
        for text in ("kochanie, to jest zbyt mocne dla mnie", "kochanie, za szybko, boli", "kochanie, daj mi chwilę przerwy"):
            del self.runs[:]
            o = self.say(text, request="calm", line_if_granted="Spokojnie.")
            self.assertNotIn("ease_request_dropped", o.extra, text)


class SheTellsTheScenarios(Server):
    def setUp(self):
        super().setUp()
        cfg = copy.deepcopy(P)
        cfg["narration"]["story"] = {"enabled": True, "lines_per_theme": [3, 3], "all_from_stage": 2, "skip": ["po sesji"]}
        self.c.persona_cfg = cfg
        self.n = cfg["narration"]

    def draw(self, count, stage=4):
        return [self.c._narration_themes(self.n, False, stage)[0] for _ in range(count)]

    def test_one_scenario_for_a_few_lines_then_the_next(self):
        picks = self.draw(30)
        for i in range(0, 30, 3):
            self.assertEqual(len(set(picks[i:i + 3])), 1, picks[i:i + 3])
        self.assertEqual(len(set(picks)), 10)

    def test_the_whole_bank_before_anything_comes_back(self):
        self.n["story"]["lines_per_theme"] = [1, 1]
        every = [t for t in self.n["themes"] if not t.lower().startswith("po sesji")]
        picks = self.draw(len(every))
        self.assertEqual(sorted(picks), sorted(every))            # every scenario once, whatever its stage
        self.assertIn(self.draw(1)[0], every)                     # and it starts over

    def test_the_warm_up_keeps_to_the_gentle_ones(self):
        self.n["story"]["lines_per_theme"] = [1, 1]
        self.assertTrue(all(self.c.theme_stage(t, self.n) <= 1 for t in self.draw(20, stage=0)))

    def test_what_he_says_out_loud_becomes_the_scenario(self):
        self.draw(1)
        self.c._follow_him("przychodzą po pracy mnie poruchać")
        picks = self.draw(3)
        self.assertEqual(len(set(picks)), 1)
        self.assertIn(picks[0].split(" - ")[0], ("bezrobotna z wyboru", "klucze u nich"))

    def test_the_live_config_tells_scenarios_and_speaks_more_often(self):
        from voice_control import load_config
        live, _ = load_config(os.path.join(os.path.dirname(__file__), "..", "commands.json"))
        n = live["persona"]["narration"]
        self.assertTrue(n["story"]["enabled"])
        self.assertLessEqual(n["min_gap_seconds"][1], 30)
        self.assertLessEqual(n["gap_seconds"][4][1], 30)
        self.assertTrue(live["persona"]["machine_on_command_only"])


class FakeRt:
    def __init__(self):
        self.last_event, self.restarts, self.up = 0.0, 0, True
        self.on_partial = self.on_final = self.on_speech_start = None

    def send_audio(self, pcm):
        return self.up

    def restart(self):
        self.restarts += 1

    def start(self):
        pass

    def stop(self):
        pass


LOUD = struct.pack("<" + "h" * 960, *([8000] * 960))
QUIET = b"\x00\x00" * 960


class SheNeverGoesDeaf(Server):
    def loop(self, mic=lambda rate, on_block, stop: None):
        self.rt, self.log = FakeRt(), []

        class V:
            _stop = False

            def say(me, *a, **k):
                pass

            def interrupt(me):
                pass
        loop = LiveLoop(self.c, self.rt, mic, V(), headphones=True, log=self.log.append)
        loop.deaf_seconds, loop.mic_retry = 0.0, 0.01
        return loop

    def utter(self, loop, heard=False):
        for _ in range(6):
            loop.on_block(LOUD)
        if heard:
            self.rt.last_event = time.monotonic()
        for _ in range(8):
            loop.on_block(QUIET)
        for t in [t for t in threading.enumerate() if t is not threading.current_thread() and t.daemon]:
            t.join(0.3)

    @unittest.skipUnless(NUMPY, "numpy (the local detector)")
    def test_an_utterance_the_realtime_session_gave_no_sign_of_is_transcribed_here(self):
        from audio import SegmentDetector
        loop = self.loop()
        loop.detector = SegmentDetector(sample_rate=24000, threshold_db=-30, end_silence=0.1, min_seconds=0.05, calibration_seconds=0)
        loop.fallback_transcribe = lambda pcm: "trąbka"
        self.utter(loop)
        self.assertTrue(any(r and "Halt" in r[0]["action"] for r in self.runs))
        self.assertEqual(self.rt.restarts, 0)                      # one miss: the server's detector may just differ
        self.utter(loop)
        self.assertEqual(self.rt.restarts, 1)                      # two in a row: the session is connected again

    @unittest.skipUnless(NUMPY, "numpy (the local detector)")
    def test_what_the_realtime_session_heard_is_not_done_twice(self):
        from audio import SegmentDetector
        loop = self.loop()
        loop.detector = SegmentDetector(sample_rate=24000, threshold_db=-30, end_silence=0.1, min_seconds=0.05, calibration_seconds=0)
        heard = []
        loop.fallback_transcribe = lambda pcm: heard.append(1) or "trąbka"
        self.utter(loop, heard=True)
        self.assertEqual((heard, self.runs, self.rt.restarts), ([], [], 0))

    def test_the_microphone_is_opened_again_when_it_fails(self):
        opened = []

        def mic(rate, on_block, stop):
            opened.append(rate)
            if len(opened) < 3:
                raise RuntimeError("no audio from the microphone for 5 s")
            while not stop():
                time.sleep(0.01)
        loop = self.loop(mic)
        loop.start()
        for _ in range(100):
            if len(opened) >= 3:
                break
            time.sleep(0.02)
        loop.stop()
        self.assertEqual(len(opened), 3)
        self.assertTrue(any("microphone failed" in line for line in self.log))

    def test_the_realtime_session_notes_what_it_hears_and_can_be_dropped(self):
        closed = []

        class Sock:
            def close(me):
                closed.append(1)
        rt = RealtimeStt("k", connect=lambda u, h: Sock(), log=lambda *a: None)
        self.assertEqual(rt.last_event, 0.0)
        rt.handle_event({"type": "input_audio_buffer.speech_started"})
        self.assertGreater(rt.last_event, 0.0)
        rt._ws, rt.connected = Sock(), True
        rt.restart()
        self.assertEqual((closed, rt.connected), ([1], False))


if __name__ == "__main__":
    unittest.main()


class HisWordsAndTheFilmChooseTheScenario(Server):
    """user, 2026-11-27: the model matches his dirty talk to a scenario of the bank; half of the scenarios fit the
    film, the rest come from the bank in a drawn order, none twice the same day"""

    def setUp(self):
        super().setUp()
        cfg = copy.deepcopy(P)
        cfg["narration"]["story"] = {"enabled": True, "lines_per_theme": [1, 1], "all_from_stage": 2, "skip": ["po sesji"],
                                     "film_share": 0.5, "film_scenarios": 6, "from_his_words": True}
        self.c.persona_cfg = dict(cfg, manners=NOMANNERS)
        self.n = cfg["narration"]

    def draw(self, count, stage=4):
        return [self.c._narration_themes(self.n, False, stage)[0] for _ in range(count)]

    def test_the_model_gets_the_catalogue_and_answers_with_a_scenario(self):
        from persona import build_schema
        from test_manners import INTENTS
        self.c._need_persona("kochanie, jestem dziwką wziętą do niewoli na własne życzenie")
        self.assertEqual(len(self.c.persona.scenarios), len([t for t in self.n["themes"] if not t.startswith("po sesji")]))
        body = self.c.persona._body("x", INTENTS, [], {}, [])
        self.assertIn("SCENARIUSZE", body["messages"][0]["content"])
        schema = body["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema["required"][0], "scenario")             # before the lines: the line follows the choice
        self.assertEqual(list(schema["properties"])[0], "scenario")
        self.assertIn("none", schema["properties"]["scenario"]["enum"])
        self.assertNotIn("scenario", build_schema(INTENTS, [])["schema"]["properties"])   # off: the answer as before

    def test_his_fantasy_becomes_her_story(self):
        name = "sama się zgłosiłaś"
        self.assertTrue(any(t.startswith(name) for t in self.n["themes"]))
        self.draw(1)
        extra = {}
        self.c._take_his_scenario(name, extra, self.clock())
        self.assertEqual(extra["scenario"], name)
        self.assertTrue(self.draw(1)[0].startswith(name))
        extra = {}
        self.c._take_his_scenario("none", extra, self.clock())
        self.c._take_his_scenario("czegoś takiego nie ma", extra, self.clock())
        self.assertEqual(extra, {})

    def test_half_of_the_scenarios_fit_the_film(self):
        film = [t for t in self.n["themes"] if not t.startswith("po sesji")][10:16]

        class Scene:
            path = "Film.mp4"
            timeline = {"film": "Film.mp4", "title": "Film", "details": "Opis filmu.", "intervals": [{"names": ["Wstęp"]}]}
        self.c.scene = Scene()
        self.c._film_cache = {"Film.mp4": [t.split(" - ")[0] for t in film]}
        picks = self.draw(12)
        self.assertEqual(len(set(picks)), 12)
        self.assertEqual([p in film for p in picks[:12:2]], [True] * 6)       # every other one, while the film has any
        self.assertEqual(sum(p in film for p in picks), 6)
        self.assertFalse(any(p in film for p in self.draw(6)))                # the film's are told: the bank goes on

    def test_the_film_is_described_to_the_model_once(self):
        asked = []

        class Scene:
            path = "Film.mp4"
            timeline = {"film": "Film.mp4", "title": "Adult Movies Come To Life", "details": "She talks him into a threesome.",
                        "intervals": [{"names": ["Wstęp w salonie"], "fungen": ["Blowjob"]}], "totals": {"oral": 811.8},
                        "cum": [{"t": 5, "where": "mouth"}]}
        self.c.scene = Scene()
        names = [t.split(" - ")[0] for t in self.n["themes"]][20:24]
        self.c.persona.match_scenarios = lambda text, catalogue, count: asked.append(text) or names
        self.assertEqual(self.c._film_themes(self.n, self.n["story"]), [])   # asked in the background
        for _ in range(50):
            if "Film.mp4" in self.c._film_cache:
                break
            time.sleep(0.02)
        got = self.c._film_themes(self.n, self.n["story"])
        self.assertEqual([t.split(" - ")[0] for t in got], names)
        self.c._film_themes(self.n, self.n["story"])
        self.assertEqual(len(asked), 1)
        for part in ("Adult Movies Come To Life", "threesome", "Wstęp w salonie", "Blowjob", "mouth"):
            self.assertIn(part, asked[0])

    def test_nothing_twice_the_same_day_over_a_restart(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self.c.story_file = os.path.join(d, "story_state.json")
            self.c.today = lambda: "2026-11-27"
            first = self.draw(20)
            again = type(self.c)(self.c.intents, self.runs.append, clock=self.clock, persona=self.c.persona, persona_cfg=self.c.persona_cfg)
            again.story_file, again.today = self.c.story_file, self.c.today
            second = [again._narration_themes(self.n, False, 4)[0] for _ in range(20)]
            self.assertFalse(set(first) & set(second))
            again.today = lambda: "2026-11-28"                               # a new day: everything may come again
            self.assertEqual(again._story_used_today(), set())


class SheSaysWhenTheAccountIsEmpty(SheNeverGoesDeaf):
    def test_no_credits_is_said_once_not_talked_over(self):
        said = []
        loop = self.loop()
        self.c.say_now = lambda line, always_voice=False, kind=None: said.append((line, always_voice, kind))
        self.assertTrue(loop.account_trouble("HTTP 429: b'{\"error\": {\"type\": \"insufficient_quota\", \"code\": \"credit_balance_exhausted\"}}'"))
        self.assertTrue(loop.account_trouble("insufficient_quota"))
        self.assertEqual(len(said), 1)
        self.assertEqual(said[0][1:], (True, "alarm"))
        self.assertIn("nie słyszę", said[0][0])
        self.assertFalse(loop.account_trouble("request failed: timed out"))
        self.rt.on_error({"type": "insufficient_quota", "message": "You have no credits remaining."})   # the realtime session
        self.assertEqual(len(said), 1)


class TheTranscript(unittest.TestCase):
    def test_a_day_as_plain_text(self):
        import transcript
        rows = [{"time": "2026-11-26 09:00:00", "transcript": "kochanie, jestem dziwką", "status": "talk", "intent": "", "detail": "persona",
                 "say": "Tak, sama przyszłaś.", "scenario": "sama się zgłosiłaś", "machine_request_dropped": "hard"},
                {"time": "2026-11-26 09:00:20", "transcript": "[narration]", "status": "talk", "intent": "", "detail": "narration",
                 "say": "Związali cię.", "theme": "sama się zgłosiłaś - nikt jej nie porwał", "story": "his words"},
                {"time": "2026-11-26 09:05:00", "transcript": "szybciej", "status": "executed", "intent": "faster", "detail": ""}]
        text = transcript.render(rows)
        self.assertIn("09:00:00  ON:  kochanie, jestem dziwką", text)
        self.assertIn("model chciał 'hard' - nie wykonano", text)
        self.assertIn("scenariusz z jego słów: sama się zgłosiłaś", text)
        self.assertIn("09:00:20  ONA: Związali cię.   (narracja, sama się zgłosiłaś, z jego słów)", text)
        self.assertIn("4 min ciszy", text)
        self.assertIn("09:05:00  ON:  szybciej   [executed faster]", text)


class WhatTheTranscriptShowed(Server):
    def test_letters_of_other_languages_are_not_his_words(self):
        for text in ("হ্যাঁ।", "dobrykaj, mam čipka, dobka", "Juž je stojiš ja, jež je kakobeta.", "paršiestumņi", "Hàm", "Cáin."):
            self.assertTrue(self.c.is_film_voice(text), text)
        for text in ("Kochanie, wróć do filmu.", "Jestem ich dziwką, żółć gęślą jaźń.", "Uwielbiam to… naprawdę – tak!"):
            self.assertFalse(self.c.is_film_voice(text), text)

    def test_she_does_not_demand_a_confession_every_turn(self):
        from test_manners import INTENTS
        self.assertFalse(self.c._persona_state()["bez_wyznan"])
        self.c._history.append(("assistant", "Powiedz to głośno. Jestem twoją dziwką."))
        state = self.c._persona_state()
        self.assertTrue(state["bez_wyznan"])
        self.assertIn("BEZ WYZNAŃ", self.c.persona._body("x", INTENTS, [], state, [])["messages"][0]["content"])
        self.c._history += [("user", "tak"), ("assistant", "Dobrze."), ("user", "a"), ("assistant", "Grzeczna."), ("user", "b"), ("assistant", "Tak.")]
        self.assertFalse(self.c._persona_state()["bez_wyznan"])


class TheOpenPoints(Server):
    def test_the_wake_word_inside_a_misheard_token(self):
        self.assertEqual(self.c.strip_wake_word("Luźkochanie do filmu."), "do filmu")
        self.assertEqual(self.c.strip_wake_word("Kochanie, wróć do filmu."), "wroc do filmu")
        self.assertIsNone(self.c.strip_wake_word("Chodź do filmu."))

    def test_a_complaint_takes_it_back_to_the_film(self):
        from matcher import match
        from test_manners import INTENTS
        for text in ("Nie tak miało być.", "kochanie, nie o to chodziło", "cofnij to"):
            m, _ = match(self.c.strip_wake_word(text) or text, INTENTS)
            self.assertEqual(m.intent.id if m else None, "script", text)

    def test_an_empty_answer_becomes_a_line_of_the_bank(self):
        class Pool:
            def take(me, key, rng):
                return "Związali cię i zaprowadzili do szefa."

            def left(me, key):
                return 5

            def is_repeat(me, line):
                return False

            def recycle_any(me, keys, rng=None):
                return None, None

            def remember(me, line):
                pass
        self.c.pool = Pool()
        self.c.persona_cfg = dict(P, manners=NOMANNERS)
        o = self.say("kochanie, opowiedz mi coś jeszcze", request="none", granted="", denied="")
        self.assertEqual(o.extra.get("say"), "Związali cię i zaprowadzili do szefa.")
