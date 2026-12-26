import json
from threading import Barrier
from unittest import TestCase
from unittest.mock import Mock

from civ import Civilization


def step(key, agent="a", *after):
    return dict(id=key, agent=agent, task="Investigate " + key, after=list(after))


def build(invoke, *, calls=6, evaluate=None, check=None):
    return Civilization.autonomous(
        "Identify repeated entries in a survey",
        agents=["a", "b", "c"],
        invoke=invoke,
        check=check or (lambda k, answer, inputs, parents: answer.get("count") == 2),
        evaluate=evaluate
        or (lambda result, inputs, history: result == {"repeated": ["elm"]}),
        max_calls=calls,
    )


class AutonomyTests(TestCase):
    def test_one_call_or_temporary_team_and_new_decider(self):
        simultaneous = Barrier(2, timeout=5)
        events = []
        packets = {}

        def invoke(agent, prompt):
            p = json.loads(prompt)
            packets[p["id"]] = (agent, p)
            if p["id"] == "start" and len(p["inputs"]) > 2:
                return {
                    "next": [
                        step("left", "b"),
                        step("right", "c"),
                        step("join", "b", "left", "right"),
                    ]
                }
            if not p["decision"]:
                simultaneous.wait()
                return {"count": p["inputs"].count("elm")}
            if p["id"] == "join":
                return {
                    "next": [step("resolve", "c")],
                    "context": {"counts": p["parents"]},
                }
            return {"result": {"repeated": ["elm"]}}

        world = build(invoke, calls=5)
        run = world.run(["oak", "elm", "elm"], on_event=events.append)
        self.assertTrue(run["complete"])
        self.assertEqual(run["calls"], 5)
        self.assertEqual([len(r["steps"]) for r in run["rounds"]], [1, 3, 1])
        self.assertEqual(packets["left"][1]["parents"], {})
        self.assertEqual(packets["right"][1]["parents"], {})
        self.assertEqual(packets["resolve"][0], "c")
        self.assertEqual(
            packets["resolve"][1]["context"],
            {"counts": {"left": {"count": 2}, "right": {"count": 2}}},
        )
        self.assertEqual(packets["resolve"][1]["remaining_after_plan"], 0)
        self.assertEqual(events[-1]["round"], 3)
        self.assertEqual(events[-1]["status"], "submitted")
        self.assertNotIn("elm", json.dumps(events))
        self.assertNotIn("resolve", json.dumps(events))
        self.assertEqual(world.run(["elm", "elm"])["calls"], 1)
        self.assertEqual(packets["start"][1]["context"], {})

    def test_bad_plans_cannot_dispatch(self):
        for plan in (
            None,
            [],
            "run",
            [step("x", "outside")],
            [step("x", "a", "z")],
            [step("x"), step("x")],
            [step("x"), step("y")],
            [step("x") | {"tool": "send"}],
            [step("x") | {"task": "x" * 4001}],
        ):
            with self.subTest(plan=plan):
                model = Mock(return_value={"next": plan})
                run = build(model).run({})
                self.assertEqual(run["status"], "invalid_plan")
                self.assertEqual(model.call_count, 1)
                self.assertNotIn("result", run)

    def test_budget_checked_before_each_whole_plan(self):
        for plan, expected in [
            ([step("x")], 3),
            ([step("x"), step("y", "a", "x"), step("z", "b", "y")], 1),
        ]:
            model = Mock(return_value={"next": plan})
            run = build(model, calls=3).run({})
            self.assertEqual(
                (model.call_count, run["calls"], run["status"]),
                (expected, expected, "budget"),
            )
            self.assertFalse(run["complete"])

    def test_failed_evidence_blocks_descendants(self):
        model = Mock(
            side_effect=[{"next": [step("x"), step("y", "b", "x")]}, {"count": 4}]
        )
        evaluate = Mock()
        run = build(model, evaluate=evaluate).run({})
        self.assertEqual(run["calls"], 2)
        self.assertEqual(run["status"], "rejected")
        self.assertEqual(run["rounds"][1]["records"]["y"]["status"], "blocked")
        evaluate.assert_not_called()

    def test_wait_is_not_a_result(self):
        evaluate = Mock()
        run = build(lambda *_: {"wait": "need a second sample"}, evaluate=evaluate).run(
            {}
        )
        self.assertEqual(run["status"], "waiting")
        self.assertFalse(run["complete"])
        self.assertNotIn("result", run)
        evaluate.assert_not_called()

    def test_malformed_decisions_and_ambiguous_verdicts_fail_closed(self):
        for answer in (
            {},
            {"result": []},
            {"wait": ""},
            {"result": {}, "next": []},
            {"result": {}, "approved": True},
            {"next": [], "context": "not an object"},
        ):
            run = build(lambda *_: answer, evaluate=lambda *_: True).run({})
            self.assertEqual(run["status"], "rejected")
        for verdict in (False, 1, None, "unsupported", {"revise": ""}):
            run = build(lambda *_: {"result": {}}, evaluate=lambda *_: verdict).run({})
            self.assertFalse(run["complete"])
            self.assertNotIn("result", run)

    def test_evaluation_feedback_can_change_the_organization(self):
        def invoke(agent, prompt):
            p = json.loads(prompt)
            if p["id"] == "start":
                return {"result": {"repeated": []}}
            if p["id"] == "revise":
                return {"next": [step("recount", "b")], "context": p["context"]}
            return {"result": {"repeated": ["elm"]}}

        def evaluate(result, facts, history):
            self.assertEqual(facts, ["elm", "elm"])
            ok = result["repeated"] == ["elm"]
            result.clear()
            facts.clear()
            history.clear()
            return True if ok else {"revise": "verify the source"}

        run = build(invoke, evaluate=evaluate).run(["elm", "elm"])
        self.assertEqual(run["calls"], 3)
        self.assertEqual(run["result"], {"repeated": ["elm"]})
        self.assertEqual(run["rounds"][2]["context"]["feedback"], "verify the source")
        self.assertEqual(run["rounds"][1]["context"]["previous"], {"repeated": []})
        self.assertEqual(
            build(invoke, calls=1, evaluate=evaluate).run(["elm", "elm"])["status"],
            "budget",
        )

    def test_failure_is_charged_and_message_private(self):
        def fail(*args):
            raise RuntimeError("sensitive details")

        for world in (build(fail), build(lambda *_: {"result": {}}, evaluate=fail)):
            run = world.run({})
            self.assertEqual((run["calls"], run["status"]), (1, "failed"))
            self.assertNotIn("sensitive", json.dumps(run))

    def test_invalid_host_configuration(self):
        for key, val in (
            ("agents", []),
            ("agents", ["a", "a"]),
            ("agents", "a"),
            ("invoke", None),
            ("check", None),
            ("evaluate", None),
            ("workers", 0),
            ("max_calls", 33),
            ("max_calls", False),
        ):
            options = dict(
                agents=["a"], invoke=Mock(), check=Mock(), evaluate=Mock(), max_calls=1
            )
            options[key] = val
            with self.assertRaises((ValueError, TypeError)):
                Civilization.autonomous("test", **options)
