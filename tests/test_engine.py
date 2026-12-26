import json
from threading import Barrier
from unittest import TestCase
from unittest.mock import Mock

from civ import Civilization


PLAN = [
    dict(id="a", agent="reader", task="Extract the count."),
    dict(id="b", agent="rival", task="Independently count."),
    dict(id="review", agent="judge", task="Compare.", after=["a", "b"]),
]


def check(key, answer, inputs, parents):
    return answer == {"count": inputs["n"]} or "wrong count"


def build(invoke, steps=PLAN, **options):
    return Civilization(
        "Verify a count",
        steps,
        invoke=invoke,
        check=options.get("check", check),
        max_calls=options.get("max_calls", len(PLAN)),
    )


class EngineTests(TestCase):
    def test_parallel_private_inputs_and_separate_public_events(self):
        barrier = Barrier(2, timeout=5)
        seen = {}
        events = []

        def invoke(agent, prompt):
            data = json.loads(prompt)
            seen[agent] = data["parents"]
            if agent != "judge":
                barrier.wait()
            return {"count": data["inputs"]["n"]}

        run = build(invoke).run({"n": 7, "internal": "private"}, on_event=events.append)
        self.assertEqual(seen["reader"], {})
        self.assertEqual(seen["rival"], {})
        self.assertEqual(seen["judge"], {"a": {"count": 7}, "b": {"count": 7}})
        self.assertTrue(run["complete"])
        self.assertEqual(run["calls"], 3)
        self.assertEqual(len(events), 6)
        self.assertTrue(all(set(e) == {"id", "agent", "status"} for e in events))
        self.assertEqual(
            events[-1], dict(id="review", agent="judge", status="accepted")
        )

    def test_rejected_submissions_block_dependents_only(self):
        def invoke(agent, prompt):
            return {"count": 5 if agent == "reader" else 3}

        run = build(invoke).run({"n": 3})
        self.assertFalse(run["complete"])
        self.assertEqual(run["calls"], 2)
        self.assertEqual(run["records"]["a"]["reason"], "wrong count")
        self.assertEqual(run["records"]["b"]["status"], "accepted")
        self.assertEqual(run["records"]["review"]["by"], ["a"])

    def test_validate_before_calls(self):
        model = Mock()
        for plan in (
            [],
            PLAN * 2,
            [PLAN[-1]],
            [PLAN[0] | {"after": ["a"]}],
            [PLAN[0] | {"permissions": "write"}],
            [PLAN[0] | {"agent": ""}],
        ):
            with self.assertRaises(ValueError):
                build(model, plan, max_calls=8)
        for n in (2, True, 33):
            with self.assertRaises(ValueError):
                build(model, max_calls=n)
        model.assert_not_called()

    def test_no_checker_bypass(self):
        for reply, verdict, expected in (
            ([], True, "rejected"),
            ({}, 1, "rejected"),
            ({}, None, "rejected"),
            ({"n": float("nan")}, True, "failed"),
        ):
            result = build(lambda *a: reply, check=lambda *a: verdict).run({})
            self.assertEqual(result["records"]["a"]["status"], expected)
            self.assertEqual(result["records"]["review"]["status"], "blocked")

    def test_exceptions_do_not_disclose_provider_messages(self):
        def fail(*args):
            raise RuntimeError("sensitive")

        for engine in (build(fail), build(lambda *a: {}, check=fail)):
            result = engine.run({})
            self.assertNotIn("sensitive", json.dumps(result))
            self.assertEqual(result["records"]["a"]["error"], "RuntimeError")
            self.assertEqual(result["calls"], 2)

    def test_isolated_runs_with_declared_inputs_only(self):
        steps = PLAN[:2] + [PLAN[2] | {"after": ["a"]}]
        seen = []

        def verify(key, answer, inputs, parents):
            if key == "review":
                seen.append(list(parents))
            inputs.clear()
            answer.clear()
            return True

        engine = build(lambda a, p: json.loads(p)["inputs"], steps, check=verify)
        steps.clear()
        for i in (1, 2):
            record = engine.run({"n": i})
            self.assertEqual(record["records"]["review"]["answer"], {"n": i})
            self.assertEqual(record["inputs"], {"n": i})
        self.assertEqual(seen, [["a"], ["a"]])
