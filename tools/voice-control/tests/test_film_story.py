"""The film's own story (<film>.story.json next to the video, user 2026-11-28): every other scenario she tells is one of
the film's, in the story's order, with the lines written for what is on screen; key moments (a new act, the cum) take
half of their lines from it. Without a story file nothing changes."""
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
from scene import SceneTracker, find_story, load_story  # noqa: E402
from test_manners import P, Server  # noqa: E402
from test_scene import SC, N, TIMELINE  # noqa: E402

PLOT = ["Opowieść: przyjechałaś na studia z jedną walizką.", "Opowieść: pierwszy miesiąc minął szybko i pieniądze też.",
        "Opowieść: współlokatorzy zaproponowali prosty układ.", "Opowieść: zgodziłaś się, bo to miał być jeden raz.",
        "Opowieść: drugiego wieczoru nikt już nie pytał o zgodę.", "Opowieść: rachunek leży na stole, przypięty magnesem.",
        "Opowieść: mama dzwoni w niedziele, a ty kłamiesz o kawiarni.", "Opowieść: semestr skończy się w czerwcu, a dług nigdy."]
STORY = {
    "film": "Film.mp4", "premise": "Studentka bez pieniędzy na czynsz.",
    "cast": {"women": 1, "men": 2, "setting": "akademik"},
    "scenarios": [
        {"name": "czynsz w akademiku", "about": "nie stać jej było na czynsz",
         "lines": {"story": PLOT,
                   "any": [f"Czynsz ogólnie numer {i}, kochanie." for i in range(6)],
                   "rear": [f"Czynsz spłacasz dupą, raz numer {i}." for i in range(6)],
                   "oral": [f"Czynsz spłacasz buzią, raz numer {i}." for i in range(6)],
                   "cum": [f"Rata za czynsz zapłacona, numer {i}." for i in range(4)]}},
        {"name": "zabrany paszport", "about": "bez paszportu nie wyjedzie",
         "lines": {"any": [f"Paszport ogólnie numer {i}, mała." for i in range(6)],
                   "rear": [f"Bez paszportu dajesz dupy, numer {i}." for i in range(6)]}},
    ],
    "bank": [],
}
FILM_LINES = {x for sc in STORY["scenarios"] for v in sc["lines"].values() for x in v}


class StoryFile(unittest.TestCase):
    def test_the_story_is_found_and_cleaned(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "Film.story.json")
            bad = copy.deepcopy(STORY)
            bad["scenarios"].append({"name": "", "lines": {"any": ["x"]}})          # no name: left out
            bad["scenarios"].append({"name": "pusty", "lines": {"oral": []}})       # no lines: left out
            with open(path, "w", encoding="utf-8") as f:
                json.dump(bad, f)
            self.assertEqual(find_story("http://player/Film.mp4", [d]), path)
            story = load_story(path)
            self.assertEqual([s["name"] for s in story["scenarios"]], ["czynsz w akademiku", "zabrany paszport"])
            self.assertIsNone(load_story(os.path.join(d, "nothing.story.json")))

    def test_the_tracker_loads_the_story_with_the_film(self):
        t = SceneTracker(loader=lambda p: copy.deepcopy(TIMELINE), strokes_loader=lambda p: {},
                         story_loader=lambda p: copy.deepcopy(STORY) if p == "Film.mp4" else None)
        t.feed("Film.mp4", 10, True)
        self.assertEqual(t.story["premise"], STORY["premise"])
        t.feed("Other.mp4", 10, True)
        self.assertIsNone(t.story)


class FilmStoryNarration(Server):
    def setUp(self):
        super().setUp()                                        # as test_scene.FollowsTheScene, with narration.story on
        self.c.persona_cfg = copy.deepcopy(P)
        n = self.c.persona_cfg["narration"]
        n["tasks"]["enabled"] = False
        self.c.persona_cfg["initiative"]["session_seconds"] = 100_000
        n["min_gap_seconds"] = [0, 0]
        n["address"]["enabled"] = False
        n["story"] = dict(n.get("story") or {}, enabled=True, film_share=0.5, lines_per_theme=[3, 3], film_lines_per_theme=[6, 6], all_from_stage=0)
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
        self.c.story_file = os.path.join(self.dir.name, "story_state.json")
        self.c.scene = SceneTracker(clock=self.clock, loader=lambda p: copy.deepcopy(TIMELINE) if p else None,
                                    strokes_loader=lambda p: {}, story_loader=lambda p: copy.deepcopy(STORY) if p else None)
        self.c.rng = random.Random(5)
        self.say("kochanie, jestem twoja", request="none")
        self.said.clear()

    def tearDown(self):
        self.dir.cleanup()

    def heat(self, h):
        self.c._heat, self.c._heat_last = h, self.clock.t

    def play(self, pos):
        self.c.scene.feed("Film.mp4", pos, True)

    def narrate(self, pos, n):
        for _ in range(n):
            self.play(pos)
            self.c._narration_due = self.clock.t
            self.c._last_line = self.clock.t - 100
            self.c._last_heard = 0.0
            self.c.idle_narration()
            self.clock.t += 1
        return [line for line, _ in self.said]

    def test_every_other_scenario_is_the_films_in_order_with_lines_for_the_act(self):
        self.heat(15.0)                                          # stage 2
        lines = self.narrate(200, 40)                            # 200 s: she is being fucked (rear)
        film = [x for x in lines if x in FILM_LINES]
        self.assertTrue(film, lines)
        self.assertLess(len(film), len(lines))                   # the bank has its turns too
        self.assertTrue(film[0].startswith(("Czynsz spłacasz dupą", "Opowieść o czynszu")), film)   # the first scenario
        self.assertFalse([x for x in film if "buzią" in x])      # never the lines for another act
        self.assertTrue(any(x.startswith("Bez paszportu") for x in film), film)   # then the next scenario of the story
        self.assertEqual(len(lines), len(set(lines)))            # nothing twice

    def test_the_plot_is_told_in_order_and_the_films_scenario_lasts_longer(self):
        self.heat(15.0)
        self.play(200)
        n = self.c.persona_cfg["narration"]
        picks = [self.c._story_theme(n, 2, n["story"]) for _ in range(40)]
        film = set(self.c._film_story_themes())
        runs, run, prev = [], 0, None
        for t in picks + [None]:
            if t == prev and t in film:
                run += 1
            else:
                if prev in film:
                    runs.append(run)
                run = 1
            prev = t
        self.assertTrue(len(runs) > 1 and min(runs[:-1]) == 6, (runs, picks))   # film_lines_per_theme [6, 6] (the last run is cut off)
        theme = next(t for t in self.c._film_story_themes() if t.startswith("czynsz"))
        plot = []
        for _ in range(30):
            line, key = self.c._take_story_line(theme)
            if line and line.startswith("Opowieść"):
                plot.append(line)
        self.assertEqual(plot, PLOT)                                   # chapter after chapter, all of them

    def test_a_cum_takes_the_films_line(self):
        sc = self.c.persona_cfg["narration"]["scene"]
        sc["film_share"] = 1.0
        self.heat(15.0)
        self.c._narration_due = self.clock.t + 1000
        self.c._last_line = self.clock.t - 60
        self.c._last_heard = 0.0
        said = []
        for pos in range(136, 148):
            self.clock.t += 1
            self.play(pos)
            line = self.c.scene_moment()
            if line:
                said.append(line)
        self.assertTrue(any(x.startswith("Rata za czynsz") for x in said), said)

    def test_without_a_story_nothing_of_it(self):
        self.c.scene = SceneTracker(clock=self.clock, loader=lambda p: copy.deepcopy(TIMELINE) if p else None,
                                    strokes_loader=lambda p: {}, story_loader=lambda p: None)
        self.heat(15.0)
        lines = self.narrate(200, 20)
        self.assertEqual(len(lines), 20)
        self.assertFalse(FILM_LINES & set(lines))


if __name__ == "__main__":
    unittest.main()
