import json
import shutil
import tempfile
import unittest
from pathlib import Path

from civ.report import ROOT, report, verify_proof, verify_workshop
from civ.replay import replay, select


class ProofTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cases = ROOT / "examples/cases.csv"
        self.obs = ROOT / "examples/observations.csv"

    def test_proof_and_tampering(self):
        folder = self.root / "proof"
        shutil.copytree(ROOT / "proof", folder)
        self.assertEqual(len(verify_proof(folder)), 6)
        dest = folder / "1-civilization.json"
        data = json.loads(dest.read_text())
        data["net"] += 1
        dest.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            verify_proof(folder)

    def test_workshop(self):
        workshop = json.loads((ROOT / "proof/workshop.json").read_text())
        verify_workshop(workshop)
        workshop["decisions"][2]["inherited"] = []
        with self.assertRaises(ValueError):
            verify_workshop(workshop)

    def test_report_escapes(self):
        target = self.root / "local.html"
        report(dict(note="</script><script>bad()</script>"), target)
        self.assertNotIn("<script>bad()", target.read_text())
        self.assertNotIn("/*SNAPSHOT*/", target.read_text())

    def test_replay_stops_despite_rate_improvement(self):
        r = replay(self.cases, self.obs)
        self.assertEqual(r["ranked"]["selected"], ["C04", "C06"])
        self.assertGreater(
            r["ranked"]["commission_net_per_hour"], r["fifo"]["commission_net_per_hour"]
        )
        self.assertEqual(r["stop"], ["more than one missed settlement"])

    def test_replay_positive_control(self):
        alt = self.root / "alt.csv"
        alt.write_text(
            self.obs.read_text()
            .replace("2000,120", "0,120")
            .replace("C04,1,0", "C04,1,3200")
        )
        r = replay(self.cases, alt)
        self.assertEqual(r["ranked"]["selected"], ["C04", "C06"])
        self.assertEqual(r["stop"], [])

    def test_replay_no_leakage_or_duplicates(self):
        bad = self.root / "bad.csv"
        bad.write_text(self.cases.read_text().replace("C01", "C02"))
        with self.assertRaises(ValueError):
            select(bad)
        bad.write_text(self.cases.read_text().replace("urgency", "settled"))
        with self.assertRaises(ValueError):
            select(bad)
        bad.write_text(self.obs.read_text().replace("C01", "C11"))
        with self.assertRaises(ValueError):
            replay(self.cases, bad)
