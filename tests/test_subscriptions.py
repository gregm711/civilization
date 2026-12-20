import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from civ import fleet, meters
from civ.store import Ledger
from civ.worker import step
from tests.test_city import example, Mock


class WindowTests(unittest.TestCase):
    def test_claude(self):
        source = """You are currently using your subscription to power your Claude Code usage

Current session: 31% used · resets 7:30pm (Europe/Zurich)
Current week (all models): 27% used · day 1 of 7 · resets Dec 27 at 3am (Europe/Zurich)
Current week (Fable): 100% used · resets Dec 27 at 3am (Europe/Zurich)
97%  unrelated workload"""
        windows, blocked = meters.claude_windows(source, 1797790026)
        self.assertEqual([x["left"] for x in windows], [69, 73, 0])
        self.assertFalse(windows[2]["applies"])
        self.assertEqual(windows[1]["reset"], 1798336800)
        self.assertFalse(blocked)
        with self.assertRaises(ValueError):
            meters.claude_windows("login only", 1797790026)

    def test_codex_duration_instead_of_position(self):
        windows, blocked = meters.codex_windows(
            dict(
                ordinaryUsageAllowed=False,
                rateLimits=dict(
                    primary=dict(usedPercent=44, windowDurationMins=10080),
                    secondary=None,
                ),
            )
        )
        self.assertTrue(blocked)
        self.assertEqual((windows[0]["name"], windows[0]["left"]), ("weekly", 56))
        with self.assertRaises(ValueError):
            meters.window("weekly", 110, None)

    def test_agy_group_isolation(self):
        data = dict(
            num_turns=0,
            command=dict(
                name="usage",
                data=dict(
                    groups=[
                        dict(
                            name="Gemini Models",
                            buckets=[
                                dict(window="weekly", remaining_fraction=0.45),
                                dict(window="5h", remaining_fraction=0.35),
                            ],
                        ),
                        dict(
                            name="Claude and GPT models",
                            buckets=[dict(window="5h", remaining_fraction=0)],
                        ),
                    ]
                ),
            ),
        )
        windows, _ = meters.agy_windows(data)
        self.assertEqual(min(w["left"] for w in windows if w["applies"]), 35)
        data["command"]["data"]["groups"][0]["buckets"].pop()
        with self.assertRaises(ValueError):
            meters.agy_windows(data)

    def test_scoped_environment(self):
        for provider, key in [
            ("codex", "CODEX_HOME"),
            ("claude", "CLAUDE_CONFIG_DIR"),
            ("gemini", "HOME"),
        ]:
            with patch.dict(
                "os.environ",
                {
                    "OPENAI_API_KEY": "secret",
                    "GEMINI_API_KEY": "secret",
                    "ANTHROPIC_API_KEY": "secret",
                },
            ):
                env = meters.environment(
                    dict(provider=provider, directory="/test/location")
                )
            self.assertEqual(env[key], "/test/location")
            self.assertNotIn("secret", env.values())


class ProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Ledger(Path(tmp.name) / "lab.sqlite")
        self.db.set_policy(example("mandate"))
        self.t = 1797790026
        self.db.queue(example("discovery"))
        self.profiles = [
            dict(provider=k, alias=k + str(i))
            for k in ["codex", "claude", "gemini"]
            for i in (1, 2, 3)
        ]
        self.left = {p["alias"]: int(p["alias"][-1]) * 20 for p in self.profiles}
        self.accounts = {}

    def probe(self, p):
        alias = p["alias"]
        if self.left[alias] is None:
            raise ValueError("should never leak that private message")
        return self.accounts.get(alias, alias + "@test.local"), dict(
            plan="test",
            stamp=self.t,
            blocked=False,
            windows=[meters.window("week", self.left[alias], self.t + 9000)],
        )

    def refresh(self):
        fleet.path(self.db).write_text(json.dumps(self.profiles))
        with patch("civ.fleet.time.time", return_value=self.t):
            return fleet.refresh(self.db, self.probe)

    def run_step(self):
        return step(self.db, Mock(), clock=lambda: self.t)

    def test_three_each_and_route_attribution(self):
        status = self.refresh()
        self.assertEqual(status["pools"], 9)
        d = self.run_step()
        self.assertEqual(
            d["routes"], dict(codex="codex3", claude="claude3", gemini="gemini3")
        )
        with self.db.db() as c:
            snap = fleet.status(c, self.t)
            self.assertEqual(
                dict(c.execute("SELECT alias,count(*) FROM attempts GROUP BY alias")),
                {"codex3": 2, "claude3": 1, "gemini3": 1},
            )
        self.assertEqual(snap["unassigned"], 0)
        self.assertNotIn("@test", json.dumps(snap))
        self.assertNotIn("@test", json.dumps(d))

    def test_duplicate_alias_and_identity_change(self):
        self.accounts["codex3"] = "codex1@test.local"
        snap = self.refresh()
        self.assertEqual(snap["pools"], 8)
        self.assertEqual(snap["profiles"][2]["issue"], "duplicate account")
        self.accounts["claude3"] = "different"
        snap = self.refresh()
        self.assertEqual(snap["profiles"][5]["issue"], "account or pool changed")
        self.assertEqual(self.run_step()["routes"]["claude"], "claude2")

    def test_pool_limits(self):
        self.profiles[2].update(pool="shared", daily_calls=1)
        self.profiles[1].update(pool="shared", daily_calls=4)
        snap = self.refresh()
        self.assertEqual(snap["pools"], 8)
        self.assertEqual(self.run_step()["routes"]["codex"], "codex1")

    def test_avoid_exhausted_and_unknown(self):
        self.left.update(gemini3=0, gemini2=None)
        snap = self.refresh()
        self.assertNotIn("private message", json.dumps(snap))
        self.assertEqual(self.run_step()["routes"]["gemini"], "gemini1")

    def test_no_quota_no_consumption(self):
        for p in self.profiles:
            if p["provider"] == "gemini":
                p.update(reserve=60)
        self.refresh()
        self.assertIsNone(self.run_step())
        self.assertEqual(self.db.snapshot()["calls"], [])
        self.assertEqual(self.db.snapshot()["events"][0]["status"], "queued")

    def test_charge_checks_expiry(self):
        self.refresh()
        job = self.db.claim(self.t + 60)
        with self.assertRaises(RuntimeError):
            self.db.charge(job, "codex", self.t + 900)
        self.assertEqual(self.db.snapshot()["calls"], [])

    def test_cannot_fall_back_on_removed_configuration(self):
        self.refresh()
        fleet.path(self.db).unlink()
        with self.assertRaises(ValueError):
            self.run_step()

    def test_pinning_at_invocation(self):
        self.refresh()
        with patch("civ.meters.who", return_value=("changed", "test")):
            with self.assertRaises(RuntimeError):
                fleet.verify_identity(self.db, self.profiles[3])

    def test_no_cross_pool_reassignment(self):
        self.refresh()
        self.profiles[0]["pool"] = "different"
        self.assertEqual(
            self.refresh()["profiles"][0]["issue"], "account or pool changed"
        )

    def test_real_dispatch_boundary(self):
        self.refresh()
        observed = []

        class Brain(Mock):
            def __init__(self, profiles):
                observed.extend(p["alias"] for p in profiles.values())
                super().__init__()

        with (
            patch("civ.worker.Subscription", Brain),
            patch("civ.fleet.verify_identity") as verify,
        ):
            step(self.db, clock=lambda: self.t)
        self.assertEqual(verify.call_count, 4)
        self.assertEqual(sorted(observed), ["claude3", "codex3", "gemini3"])

    def test_reject_extra_parameters(self):
        self.profiles[0]["token"] = "never"
        with self.assertRaises(ValueError):
            self.refresh()

    def test_providers_cannot_accidentally_share_pool(self):
        self.profiles[0]["pool"] = "claude1"
        with self.assertRaises(ValueError):
            self.refresh()

    def test_delta_requires_matching_reset(self):
        self.refresh()
        self.t += 4
        self.left["codex1"] = 10
        data = self.refresh()
        self.assertNotIn("delta_used", data["profiles"][0]["windows"][0])

    def test_failed_provider_call_is_recorded(self):
        self.refresh()

        def fail(seat, prompt):
            raise ValueError("invalid output")

        with self.assertRaises(ValueError):
            step(self.db, fail, clock=lambda: self.t)
        with self.db.db() as c:
            state = fleet.status(c, self.t)
        self.assertGreater(state["local_calls"], 0)
        self.assertEqual(state["unassigned"], 0)

    def test_empty_profile_does_not_reuse_default(self):
        self.profiles[2]["directory"] = str(self.db.path.parent / "missing")
        data = self.refresh()
        self.assertIn("unavailable", data["profiles"][2]["issue"])
        self.assertEqual(self.run_step()["routes"]["codex"], "codex2")
