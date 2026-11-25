"""his countdown by voice (2026-11-25): "odlicz 45 minut" ... "Już możesz wąchać, skarbie." """
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import time  # noqa: E402

import countdown  # noqa: E402
from speech import Voice  # noqa: E402
from test_manners import Server  # noqa: E402

START = "Dobrze, skarbie. Odliczanie ruszyło: 45 minut."
END1 = "Skarbie, odliczanie się skończyło. Już możesz wąchać, skarbie."
END2 = "Przypominam, skarbie: czas minął. Już możesz wąchać, skarbie."


class Words(unittest.TestCase):
    def test_durations(self):
        for text, seconds in (("odlicz 45 minut", 2700), ("Odlicz 45 minut.", 2700), ("odliczaj 45 min", 2700),
                              ("kochanie, odlicz czterdzieści pięć minut", 2700), ("odlicz 45-minutowe", 2700),
                              ("ustaw minutnik na godzinę i kwadrans", 4500), ("odlicz godzinę i 15 minut", 4500),
                              ("odlicz pół godziny", 1800), ("odlicz półtorej godziny", 5400), ("odlicz 1,5 godziny", 5400),
                              ("odlicz minutę", 60), ("odlicz 90 sekund", 90), ("nastaw timer na 20 minut", 1200),
                              ("odlicz dwadzieścia dwie minuty", 1320), ("odlicz 2 godziny", 7200), ("minutnik 10 minut", 600)):
            self.assertEqual(countdown.parse(text), ("start", seconds), text)

    def test_other_orders(self):
        for text in ("ile zostało", "ile zostało?", "kochanie, ile jeszcze", "ile minut zostało"):
            self.assertEqual(countdown.parse(text), ("query", None), text)
        for text in ("anuluj odliczanie", "Anuluj odliczanie.", "zatrzymaj licznik", "wyłącz minutnik"):
            self.assertEqual(countdown.parse(text), ("stop", None), text)

    def test_not_a_countdown(self):
        for text in ("45 minut", "ruchaj mnie 10 minut", "odlicz do trzech", "odlicz", "maszyna do przodu", "szybciej"):
            self.assertIsNone(countdown.parse(text), text)

    def test_the_reminder_is_five_minutes_later(self):
        self.assertEqual(countdown.REMINDER_GAP, 300)

    def test_how_she_says_it(self):
        self.assertEqual(countdown.spoken(2700), "45 minut")
        self.assertEqual(countdown.spoken(4500), "godzinę i 15 minut")
        self.assertEqual(countdown.spoken(120), "2 minuty")
        self.assertEqual(countdown.spoken(60), "minutę")
        self.assertEqual(countdown.spoken(90), "90 sekund")
        self.assertEqual(countdown.spoken(22 * 60), "22 minuty")


class Flow(Server):
    def test_count_down_and_she_tells_him(self):
        o = self.say("odlicz 45 minut")                     # no wake word needed
        self.assertEqual((o.status, o.intent), ("executed", "countdown"))
        self.assertEqual(self.said[-1][0], START)
        self.assertEqual(self.runs, [])                     # nothing is sent to the toys

        self.clock.t += 30 * 60
        o = self.say("kochanie, ile zostało?")
        self.assertEqual(self.said[-1][0], "Jeszcze 15 minut, skarbie.")

        self.assertFalse(self.c.countdown_tick())
        self.clock.t += 15 * 60
        self.assertTrue(self.c.countdown_tick())
        self.assertEqual(self.said[-1][0], END1)
        self.assertIsNone(self.c.countdown_left())
        self.assertFalse(self.c.countdown_tick())           # the reminder comes a few seconds later
        self.clock.t += countdown.REMINDER_GAP
        self.assertTrue(self.c.countdown_tick())
        self.assertEqual(self.said[-1][0], END2)
        self.clock.t += 600
        self.assertFalse(self.c.countdown_tick())           # twice, not more
        self.assertEqual([x[0] for x in self.said].count(END1) + [x[0] for x in self.said].count(END2), 2)

    def test_her_lines_are_alarms_and_the_tool_beeps(self):
        events, metas = [], []
        self.c.on_countdown = events.append
        self.c.speak_ex = lambda line, voice, meta: metas.append((line, meta["kind"]))
        self.say("odlicz minutę")
        self.clock.t += 60
        self.c.countdown_tick()
        self.clock.t += countdown.REMINDER_GAP
        self.c.countdown_tick()
        self.assertEqual(events, ["start", "end", "end"])
        self.assertEqual([k for _, k in metas], ["alarm", "alarm", "alarm"])

    def test_nothing_else_is_said_meanwhile(self):
        self.say("odlicz minutę")
        self.assertTrue(self.c.countdown_speaking())        # right after the confirmation
        self.assertIsNone(self.c.idle_narration())
        self.assertIsNone(self.c.idle_nudge())
        self.assertIsNone(self.c.scene_moment())
        self.clock.t += 30
        self.assertFalse(self.c.countdown_speaking())       # the film's narration goes on while it counts
        self.clock.t += 30
        self.c.countdown_tick()
        self.assertTrue(self.c.countdown_speaking())        # around the end
        self.clock.t += countdown.QUIET_SECONDS
        self.assertFalse(self.c.countdown_speaking())       # the 5 minutes until the reminder are not silent
        self.clock.t += countdown.REMINDER_GAP
        self.c.countdown_tick()
        self.assertTrue(self.c.countdown_speaking())        # around the reminder
        self.clock.t += countdown.QUIET_SECONDS
        self.assertFalse(self.c.countdown_speaking())

    def test_the_end_is_said_in_agents_mode_too(self):
        self.c.external_voice = True                        # the agent speaks her lines; the end must not be lost
        self.say("odlicz minutę")
        self.clock.t += 60
        self.assertTrue(self.c.countdown_tick())
        self.assertEqual(self.said[-1][0], END1)

    def test_cancel_and_restart(self):
        self.say("odlicz 10 minut")
        self.say("anuluj odliczanie")
        self.assertEqual(self.said[-1][0], "Odliczanie zatrzymane, skarbie.")
        self.clock.t += 3600
        self.assertFalse(self.c.countdown_tick())
        self.say("odlicz 5 minut")
        self.say("odlicz 2 minuty")                          # a new one replaces the old one
        self.clock.t += 2 * 60
        self.assertTrue(self.c.countdown_tick())

    def test_her_own_words_from_the_speaker_are_an_echo(self):
        self.say("odlicz 45 minut")
        self.clock.t += 40 * 60
        for heard in ("Odliczam 45 minut, skarbie.", START):  # the microphone hears her: the countdown is not restarted
            o = self.say(heard)
            self.assertNotEqual(o.intent, "countdown", heard)
        self.clock.t += 5 * 60
        self.assertTrue(self.c.countdown_tick())

    def test_how_long_without_a_countdown_is_talk_for_her(self):
        o = self.say("kochanie, ile jeszcze", request="none", granted="Tyle, ile zechcę.")
        self.assertNotEqual(o.intent, "countdown")


class Rec:
    def __init__(self, delay=0.01):
        self.played, self.delay = [], delay

    def play(self, stream, stop):
        got = []
        for chunk in stream:
            if stop():
                break
            got.append(chunk)
            time.sleep(self.delay)
        self.played.append((got[0].split(b":")[0].decode() if got else "", len(got)))


def slow(n=10):
    return lambda line, stage, meta=None: iter([line.encode() + b":x"] * n)


def settle(v):
    for _ in range(300):
        if not v.speaking():
            return
        time.sleep(0.02)


class NothingCoversIt(unittest.TestCase):
    def test_it_cuts_the_narration_and_goes_first(self):
        r = Rec()
        v = Voice({"e": slow(30)}, ["e"], r.play)
        v.say("komentarz", 0, {"kind": "narration"})
        time.sleep(0.05)
        v.say("czeka", 0, {"kind": "answer"})
        v.say("koniec", 0, {"kind": "alarm"})
        settle(v)
        self.assertEqual(r.played[0][0], "komentarz")
        self.assertLess(r.played[0][1], 30)                  # cut
        self.assertEqual(r.played[1], ("koniec", 30))        # whole, next
        self.assertNotIn("czeka", [p[0] for p in r.played])  # what waited is not said over it

    def test_a_new_line_waits_and_nothing_drops_it(self):
        r = Rec()
        v = Voice({"e": slow()}, ["e"], r.play, max_pending=1)
        v.say("koniec", 0, {"kind": "alarm"})
        v.say("przypomnienie", 0, {"kind": "alarm"})
        for i in range(4):
            v.say(f"komentarz{i}", 0, {"kind": "narration"})
        settle(v)
        self.assertEqual(r.played[:2], [("koniec", 10), ("przypomnienie", 10)])

    def test_interrupt_and_cut_previous_spare_it(self):
        r = Rec()
        v = Voice({"e": slow(20)}, ["e"], r.play)
        v.say("koniec", 0, {"kind": "alarm"})
        time.sleep(0.05)
        v.interrupt()                                         # the film paused, his voice, the safe word
        settle(v)
        self.assertEqual(r.played, [("koniec", 20)])

        r2 = Rec()
        v2 = Voice({"e": slow(20)}, ["e"], r2.play, cut_previous=True)
        v2.say("koniec", 0, {"kind": "alarm"})
        time.sleep(0.05)
        v2.say("komentarz", 0, {"kind": "narration"})        # waits instead of cutting it
        settle(v2)
        self.assertEqual(r2.played, [("koniec", 20), ("komentarz", 20)])


if __name__ == "__main__":
    unittest.main()
