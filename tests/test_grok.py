import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from civ import commons, fleet, market, meters, models
from civ.store import Ledger
from civ.worker import step
from tests.test_city import Mock, example
from tests.test_market import ExchangeMock

BETA = "grok-5-beta"
CATALOG = "Default model: default\nAvailable models:\n  - default\n  * grok-5-beta (default)\n  - grok-4.7"
AUTH = dict(
    status="authenticated",
    isAuthenticated=True,
    hasAccessToken=True,
    hasRefreshToken=True,
    userInfo=dict(userId=42),
)
USAGE = dict(
    status="ok",
    plan="Example",
    period="weekly",
    usedPercent=12.25,
    resetsAt="2030-01-01T00:00:00Z",
    partialFailure=None,
)
RESULT = dict(
    subtype="success",
    is_error=False,
    num_turns=1,
    stopReason="end_turn",
    modelUsage={BETA: dict(modelCalls=1)},
    result='{"answer":42}',
)


class GrokTests(unittest.TestCase):
    def test_cli_meter(self):
        profile = dict(provider="grok", alias="g1", directory="/test/grok")
        with (
            patch(
                "civ.meters.command",
                side_effect=[json.dumps(AUTH), CATALOG, json.dumps(USAGE)],
            ) as cmd,
            patch("civ.meters.time.time", return_value=1800000000),
        ):
            uid, data = meters.inspect(profile)
        self.assertEqual(uid, "42")
        self.assertEqual(data["model"], BETA)
        self.assertEqual(data["windows"], [meters.window("weekly", 87.75, 1893456000)])
        self.assertEqual(
            [c.args[1:] for c in cmd.call_args_list],
            [
                ("grok", "whoami", "--format", "json"),
                ("grok", "models"),
                ("grok", "usage", "--json"),
            ],
        )
        with patch.dict(
            "os.environ", {"XAI_API_KEY": "secret", "GROK_API_KEY": "secret"}
        ):
            env = meters.environment(profile)
        self.assertEqual(env["GROK_HOME"], "/test/grok")
        self.assertNotIn("secret", env.values())

    def test_missing_or_ambiguous_data(self):
        self.assertEqual(meters.grok_model(CATALOG + "\n  - grok-5"), "grok-5")
        with self.assertRaises(ValueError):
            meters.grok_model("Default model: grok-5\n  - grok-5-mini\n  - grok-4.7")
        profile = dict(provider="grok")
        with patch(
            "civ.meters.command",
            return_value=json.dumps(AUTH | dict(hasRefreshToken=False)),
        ):
            with self.assertRaises(ValueError):
                meters.who(profile)
        for update in [
            dict(status="error"),
            dict(partialFailure=True),
            dict(usedPercent=-1),
            dict(usedPercent=True),
            dict(period="daily"),
            dict(resetsAt="2000-01-01T00:00:00Z"),
        ]:
            with patch("civ.meters.command", return_value=json.dumps(USAGE | update)):
                with self.assertRaises(ValueError):
                    meters.grok_usage(profile)

    def test_one_call_and_no_substitutions(self):
        client = models.Subscription(models={"grok": BETA})
        with patch("civ.models.subprocess.Popen") as proc:
            proc.return_value.returncode = 0
            proc.return_value.communicate.return_value = json.dumps(RESULT), ""
            self.assertEqual(client("grok", "fictional packet"), {"answer": 42})
            args = proc.call_args.args[0]
            self.assertEqual(args[:3], ["grok", "--model", BETA])
            self.assertEqual(
                args[args.index("--tools") + 1],
                args[args.index("--disallowed-tools") + 1],
            )
            self.assertNotIn("fictional packet", args)
            proc.return_value.communicate.assert_called_once_with(
                "fictional packet", timeout=180
            )
            self.assertEqual(client.calls[0]["reported_models"], [BETA])
            for change in [
                dict(is_error=True),
                dict(num_turns=2),
                dict(stopReason="max_tokens"),
                dict(modelUsage={}),
                dict(modelUsage={"grok-4.7": {}}),
                dict(modelUsage={BETA: dict(modelCalls=2)}),
            ]:
                proc.return_value.communicate.return_value = (
                    json.dumps(RESULT | change),
                    "",
                )
                with self.assertRaises(RuntimeError):
                    client("grok", "test")
            self.assertEqual(len(client.calls), 1)

    def ledger(self, providers):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Ledger(Path(tmp.name) / "test.sqlite")
        db.set_policy(example("mandate") | dict(daily_calls=20, daily_per_seat=8))
        fleet.path(db).write_text(
            json.dumps([dict(provider=s, alias=s + "1") for s in providers])
        )
        self.now = 1797840000

        def probe(p):
            return "42", dict(
                plan="test",
                model=BETA if p["provider"] == "grok" else "fixture",
                stamp=self.now,
                windows=[meters.window("weekly", 90, self.now + 3600)],
                blocked=False,
            )

        with patch("civ.fleet.time.time", return_value=self.now):
            fleet.refresh(db, probe)
        return db

    def test_council_rotation_keeps_four_calls(self):
        db = self.ledger(models.PROVIDERS)
        for i, chair in enumerate(models.PROVIDERS):
            db.queue(example("discovery") | dict(id="round-" + str(i)))
            brain = Mock()
            result = step(db, brain, clock=lambda: self.now)
            self.assertEqual(result["chair"], chair)
            self.assertEqual(len(result["routes"]), 3)
            self.assertEqual(len(brain.prompts), 4)
        with db.db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM attempts WHERE alias='grok1'"
                ).fetchone()[0],
                4,
            )

    def test_market_and_reserve(self):
        db = self.ledger(["grok"])
        market.control(db, True)
        commons.pulse(db, self.now, 3600)
        record = step(db, ExchangeMock(), clock=lambda: self.now)
        self.assertEqual(record["routing"]["seats"], ["grok"] * 4)
        profile = fleet.selected(db, {"grok": "grok1"})["grok"]
        with (
            patch("civ.meters.who", return_value=("42", "Grok")),
            patch("civ.meters.grok_usage", return_value=("test", dict(left=50))),
        ):
            with self.assertRaisesRegex(RuntimeError, "Grok currently unavailable"):
                fleet.verify_identity(db, profile | dict(reserve=50))
