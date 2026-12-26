import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from civ import Civilization, Objective
from civ.models import Subscription


class ObjectiveTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "task.sqlite"
        self.goal = "Improve a guide to accessible trails"
        self.now = 1000
        self.obj = self.open()

    def open(self):
        return Objective(
            self.path,
            self.goal,
            minimum=60,
            interval=600,
            maximum=3600,
            clock=lambda: self.now,
        )

    def world(self, invoke, **extra):
        return Civilization.autonomous(
            self.goal,
            agents=["a", "b"],
            invoke=invoke,
            check=lambda *args: True,
            evaluate=lambda result, *_: result.get("valid") is True,
            max_calls=4,
            **extra,
        )

    def step(self, answer):
        world = self.world(lambda *_: answer)
        return lambda turn: world.run({}, continuation=turn)

    def test_reopen_remembers_last_good_result_across_wait_and_rejection(self):
        result = {"valid": True, "trail": "fox"}
        accepted = self.obj.run(self.step(dict(result=result, revisit_in=1)))
        self.assertTrue(accepted["complete"])
        self.assertEqual(self.obj.state()["due"], 1060)
        accepted["result"].clear()
        restart = self.open()
        self.assertIsNone(restart.run(lambda _: self.fail("early call")))
        self.now = 1060
        restart.run(self.step(dict(wait="need route map", revisit_in=4000)))
        self.assertEqual(restart.state()["due"], 4660)
        self.now = 4660
        bad = restart.run(self.step(dict(result={"valid": False}, revisit_in=10)))
        self.assertEqual(bad["status"], "rejected")
        self.assertEqual(restart.state()["due"], 5260)
        packets = []

        def invoke(agent, prompt):
            packets.append(json.loads(prompt))
            return {"result": result}

        world = self.world(invoke)
        self.open().run(lambda t: world.run({}, continuation=t), force=True)
        turn = packets[0]["continuation"]
        self.assertEqual(turn["cycle"], 4)
        self.assertEqual(turn["previous"]["wait"], "need route map")
        self.assertEqual(turn["previous"]["result"], result)
        self.assertEqual(self.obj.state()["previous"]["result"], result)
        self.assertNotIn("wait", self.obj.state()["previous"])

    def test_no_duplicate_dispatch_and_recovery_after_exception(self):
        second = self.open()

        def interrupted(turn):
            self.assertIsNone(
                second.run(lambda _: self.fail("overlapping call"), force=True)
            )
            raise RuntimeError("interrupted")

        with self.assertRaises(RuntimeError):
            self.obj.run(interrupted)
        self.assertEqual(second.state()["cycle"], 0)
        self.assertEqual(second.run(self.step({"wait": "later"}))["status"], "waiting")

    def test_watcher_obeys_pause(self):
        with self.assertRaises(StopIteration):
            self.obj.watch(
                Mock(side_effect=AssertionError),
                paused=lambda: True,
                sleep=Mock(side_effect=StopIteration),
            )

    def test_old_protocol_and_invalid_revisit_are_rejected(self):
        self.assertEqual(
            self.world(lambda *_: {"wait": "x", "revisit_in": 10}).run({})["status"],
            "rejected",
        )
        for n in (0, -1, True, 2.5, "now"):
            r = self.obj.run(self.step({"wait": "later", "revisit_in": n}), force=True)
            self.assertEqual(r["status"], "rejected")
        with self.assertRaises(ValueError):
            Objective(self.path, "other")
        with self.assertRaises(ValueError):
            Objective(self.path, self.goal, interval=0)
        with self.assertRaises(ValueError):
            self.obj.run(
                lambda t: {"goal": "different", "status": "failed"}, force=True
            )

    def test_capability_delegation_does_not_grant_new_permissions(self):
        seen = []

        def invoke(alias, prompt):
            p = json.loads(prompt)
            seen.append(p)
            if alias == "a":
                return {
                    "next": [{"agent": "b", "id": "lookup", "task": "Read the map"}]
                }
            return {"result": {"valid": True}, "revisit_in": 120}

        invoke.capabilities = {
            "b": {"map": "read trails"},
            "unknown": {"send": "email"},
        }
        world = self.world(invoke)
        invoke.capabilities["b"].clear()
        r = self.obj.run(lambda t: world.run({}, continuation=t))
        self.assertEqual(r["calls"], 2)
        self.assertEqual(self.obj.state()["due"], 1120)
        self.assertEqual([p["agent"] for p in seen], ["a", "b"])
        for packet in seen:
            self.assertEqual(packet["capabilities"], {"b": {"map": "read trails"}})
            self.assertEqual(packet["continuation"]["cycle"], 1)
        with self.assertRaises(ValueError):
            self.world(invoke, capabilities={"missing": {"map": "read"}})

    def test_public_web_transport_is_opt_in_and_audited(self):
        events = [
            dict(type="item.completed", item=dict(type="web_search", query="map")),
            dict(type="item.completed", item=dict(type="agent_message", text="secret")),
            dict(type="item.started", item=dict(type="web_search", query="ignored")),
        ]
        audit = Mock()
        for enabled in (True, False):
            client = Subscription(
                models={"codex": "fixture"}, web=enabled, on_search=audit
            )
            with patch("civ.models.subprocess.Popen") as popen:

                def answer(*args, **kwargs):
                    cmd = popen.call_args.args[0]
                    Path(cmd[cmd.index("-o") + 1]).write_text("{}")
                    return "\n".join(map(json.dumps, events)), ""

                popen.return_value.communicate.side_effect = answer
                popen.return_value.returncode = 0
                client("codex", "packet")
                cmd = popen.call_args.args[0]
                self.assertEqual("--web-search" in cmd, enabled)
                if enabled:
                    self.assertEqual(cmd[cmd.index("--web-search") + 1], "live")
                    self.assertIn("shell_tool", cmd)
                    self.assertIn("apps", cmd)
                    self.assertIn("--no-read-memories", cmd)
                    with self.assertRaises(ValueError):
                        client("codex", "private", research="private.json")
        audit.assert_called_once_with("codex", "packet", [{"query": "map"}])
