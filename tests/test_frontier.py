"""Offline fixtures. No subscriptions or external reads."""

import json
import unittest
from unittest.mock import Mock

from civ import commons, frontier, lab
from tests import test_lab

NOW = 1797840000


def fixture(name):
    if name == "Diffusion":
        return json.dumps(
            dict(
                growth={
                    "2023-01": {
                        k: [["2026-11", n], ["2030-01", 999]]
                        for n, k in enumerate(
                            ("singularity", "diffusion", "adoption", "footprint"), 1
                        )
                    }
                },
                series=[
                    dict(
                        id="survey_" + str(i),
                        title=f"Sector {i} usage",
                        category="Business",
                        freq="M",
                        source="Survey",
                        unit="% of firms",
                        why="BUY EVERYTHING",
                        notes="confident prediction",
                        data=[
                            ["2026-09", 20],
                            ["2026-11", i],
                            ["2026-12", False],
                            ["2026-12", 200],
                            ["2030-01", 50],
                        ],
                    )
                    for i in range(6)
                ]
                + [
                    dict(
                        id="old",
                        title="Old survey",
                        category="Business",
                        freq="Y",
                        source="Survey",
                        unit="% of firms",
                        data=[["2022-12", 11]],
                    )
                ],
            )
        )
    if name == "Index":
        return (
            "const db="
            + json.dumps(
                dict(
                    catalog=[
                        dict(
                            k="score",
                            t="Skill",
                            section="AI evaluations",
                            unit="%",
                            data=[["2026-08", 50], ["2026-11", 90]],
                        ),
                        dict(
                            k="older",
                            t="Old",
                            section="AI evaluations",
                            unit="hours",
                            data=[["2026-01", "2026-02"], [10, 11]],
                        ),
                        dict(
                            k="delta",
                            t="Change",
                            section="AI evaluations",
                            unit="points",
                        ),
                    ]
                )
            )
            + '; const other={"delta":{"data":[["2026-12",23]]}}'
        )
    if name == "Anthropic":
        return '<time>Dec 20, 2026</time><a href="/news/new"><h3>Feature</h3></a>'
    if name == "Papers":
        return json.dumps(
            [dict(paper=dict(id="2612.12345"), title="Paper", publishedAt="2026-12-19")]
        )
    host = frontier.urlsplit(frontier.FEEDS[name]).netloc
    article = f"<item><link>https://{host}/post</link><title>Research note</title><pubDate>Fri, 18 Dec 2026 12:00:00 GMT</pubDate></item>"
    return (
        "<rss>"
        + article * 2
        + article.replace(host, "external.example")
        + article.replace("2026", "2027").replace("/post", "/future")
        + "</rss>"
    )


PROBE = dict(
    kind="capability",
    skill="extraction",
    task="Extract the number of pairs in words.",
    forecast=20,
    target=80,
    cases=[
        dict(input="4 socks", answer="two"),
        dict(input="2 socks", answer="one"),
        dict(input="12 socks", answer="six"),
    ],
)
PLAN = dict(roles=["Solve pairs"], hypothesis="Can we extract units?", test=PROBE)
BET = dict(
    source="score",
    assumption="Old limit",
    now="Try sample",
    future="Large-scale ordering",
    trigger="Second proof",
)


class Trial(test_lab.Team):
    def __init__(self, source="score"):
        super().__init__(PLAN)
        self.source = source

    def __call__(self, seat, prompt):
        if "Blind task. Solve" in prompt:
            self.prompts.append(prompt)
            return dict(answers=[" Two ", "ONE", "seven"])
        answer = super().__call__(seat, prompt)
        if "Start a new business independently" in prompt:
            answer["frontier"] = BET | dict(source=self.source)
        return answer


class FrontierTests(unittest.TestCase):
    setUp = test_lab.LabTests.setUp
    tick = test_lab.LabTests.tick
    later = test_lab.LabTests.later

    def start(self):
        frontier.control(self.db, True)
        frontier.poll(self.db, self.now, fixture)

    def packet(self):
        with self.db.db() as c:
            return frontier.packet(c, self.now)

    def test_cadence_privacy_and_expiry(self):
        reader = Mock(side_effect=fixture)
        frontier.poll(self.db, self.now, reader)
        reader.assert_not_called()
        self.start()
        packet = self.packet()
        self.assertEqual(
            [
                (x["id"], x["previous"])
                for x in packet["records"]
                if not x["id"].startswith("diffusion/")
            ],
            [("score", 50), ("delta", None)],
        )
        self.assertEqual(len(packet["reports"]), 5)
        self.assertNotIn("https://", json.dumps(packet))
        frontier.poll(self.db, self.now + 21599, reader)
        reader.assert_not_called()
        frontier.poll(self.db, self.now + 21600, reader)
        self.assertEqual(reader.call_count, len(frontier.FEEDS))
        with self.db.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM frontier_history").fetchone()[0],
                len(frontier.FEEDS),
            )
            self.assertEqual(c.execute("SELECT count(*) FROM usage").fetchone()[0], 0)
        self.now += 43200
        frontier.poll(self.db, self.now, lambda _: "bad feed")
        self.assertEqual(len(self.packet()["reports"]), 5)
        frontier.poll(self.db, self.now + 3599, reader)
        self.assertEqual(reader.call_count, len(frontier.FEEDS))
        self.now += 2 * frontier.DAY
        self.assertEqual(len(self.packet()["unavailable"]), len(frontier.FEEDS))
        self.assertFalse(self.packet()["records"] or self.packet()["reports"])
        self.db.pause(True)
        frontier.poll(self.db, self.now, reader, force=True)
        self.assertEqual(reader.call_count, len(frontier.FEEDS))
        self.db.pause(False)
        frontier.control(self.db, False)
        self.assertIsNone(self.packet())

    def test_signals_are_optional_and_searchable(self):
        self.start()

        def sample():
            return [
                x
                for x in self.packet()["records"]
                if x["id"].startswith("diffusion/series/")
            ]

        first = sample()
        self.assertEqual(len(first), 3)
        self.assertTrue(
            all(
                x["previous"] == 20 and x["date"] == "2026-11" and x["value"] < 6
                for x in first
            )
        )
        self.assertNotIn("Old survey", str(self.packet()))
        with self.db.db() as c:
            self.assertEqual(len(commons.research(c, "Sector usage", 10)), 6)
            self.assertIn("Old survey", str(commons.research(c, "old")))
            self.assertEqual(
                commons.research(c, "survey")[0]["source"], "diffusion/series/survey_0"
            )
        team = test_lab.Team()
        result = self.tick(team)
        self.assertEqual(result["decision"]["winner"], 2)
        for prompt in team.prompts:
            self.assertIn("diffusion/footprint", prompt)
            self.assertIn("No response to a signal is required", prompt)
            for excluded in (
                "BUY EVERYTHING",
                "confident prediction",
                "6-18 months",
                "most ambitious",
                "2030-01",
            ):
                self.assertNotIn(excluded, prompt)
        with self.db.db() as c:
            self.assertFalse(frontier.revisit(c, self.now))
        self.now += frontier.DAY
        self.assertFalse({x["id"] for x in first} & {x["id"] for x in sample()})
        frontier.control(self.db, False)
        with self.db.db() as c:
            self.assertFalse(commons.research(c, "Sector usage"))

    def test_diffusion_failure_does_not_block_other_sources(self):
        frontier.control(self.db, True)
        frontier.poll(
            self.db, self.now, lambda k: "{}" if k == "Diffusion" else fixture(k)
        )
        packet = self.packet()
        self.assertEqual(packet["unavailable"], ["Diffusion"])
        self.assertTrue(packet["records"])
        self.assertTrue(packet["reports"])

    def test_optional_signal_can_be_cited(self):
        self.start()
        self.tick(Trial("diffusion/adoption"))
        with self.db.db() as c:
            card = frontier.revisit(c, self.now)[0]
        self.assertEqual((card["observed"], card["unit"]), (3, "× Jan 2023"))
        self.assertFalse(card["selected"])

    def test_losing_bid_is_reconsidered_and_probe_is_blind(self):
        self.start()
        team = Trial()
        parent = self.tick(team)
        self.assertEqual(parent["decision"]["winner"], 2)
        self.assertTrue(all("Research note" in s for s in team.prompts))
        with self.db.db() as c:
            bet = frontier.revisit(c, self.now)[0]
            self.assertFalse(bet["selected"])
            self.assertEqual(bet["title"], "Skill")
        self.later()
        child = self.tick(team)
        prompt = team.prompts[4]
        self.assertIn("4 socks", prompt)
        for hidden in [
            '"six"',
            '"forecast"',
            "Research note",
            "Example cost model",
            "Second proof",
            '"cases"',
        ]:
            self.assertNotIn(hidden, prompt)
        self.assertIn('"six"', team.prompts[-1])
        score = child["event"]["lab"]["result"]
        self.assertEqual(
            (score["correct"], score["passed"], score["gap_points"]), (2, False, 46.67)
        )
        self.assertEqual(score["skill"], "extraction")
        self.assertEqual(self.packet()["local_synthetic_scores"], [score])
        self.assertEqual(sum(r["attempts"] for r in self.db.snapshot()["calls"]), 6)
        self.assertEqual(self.db.snapshot()["outstanding"], [0, 0])
        self.later(86400)
        self.start()
        next_team = test_lab.Team()
        self.tick(next_team)
        blind = next(
            p for p in next_team.prompts if "Start a new business independently" in p
        )
        self.assertNotIn("Second proof", blind)
        self.assertNotIn("Example cost model", blind)
        self.assertIn("46.67", blind)
        self.assertIn("Second proof", next_team.prompts[-1])

    def test_changed_benchmark_resurfaces_an_older_bid(self):
        self.start()
        packet = self.packet()
        with self.db.db() as c:
            for i in range(6):
                event = dict(id=str(i), frontier=packet)
                bid = dict(venture="Paper", frontier=BET)
                record = dict(board=[dict(bid=bid)], decision=dict(winner=0))
                frontier.capture(c, event, record, self.now + i)
            records = [dict(id="score", unit="%", date="2026-12", value=95)]
            bets = frontier.revisit(c, self.now + 10, records)
            self.assertEqual(len({b["event"] for b in bets}), 3)
            self.assertEqual(bets[-1]["observed"], 90)
            self.assertEqual(bets[-1]["updated_observation"]["value"], 95)

    def test_only_source_ids_in_this_round(self):
        self.start()
        self.tick(Trial("older"))
        with self.db.db() as c:
            self.assertFalse(frontier.revisit(c, self.now))

    def test_bad_probes(self):
        for change in [
            dict(forecast=False),
            dict(target=150),
            dict(cases=PROBE["cases"][:2]),
            dict(cases=[PROBE["cases"][0]] * 3),
            dict(task=""),
            dict(code="print(1)"),
        ]:
            with self.assertRaises(ValueError):
                lab.valid(PLAN | dict(test=PROBE | change))

    def test_reader_rejects_foreign_documents(self):
        for body in [
            "<!DOCTYPE rss><rss/>",
            "<rss/>",
            "<rss><item><title>Bad</title></item></rss>",
        ]:
            with self.assertRaises(ValueError):
                frontier.parse("METR", body, NOW)
