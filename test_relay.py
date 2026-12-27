"""Offline tests. No credentials, internet, or Archil usage required."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import relay
import worker


class PageChecks(unittest.TestCase):
    def setUp(self):
        self.rows = [worker.read_page(doc) for doc in relay.fixtures()]

    def test_observed_error(self):
        before = worker.check(self.rows)
        self.assertEqual([3], before["held"])
        self.assertEqual(41801, before["checked_cents"])
        self.assertIsNone(before["total_cents"])
        page = before["pages"][2]
        self.assertEqual("431.75", page["read"])
        self.assertEqual("89.781120", page["score"])
        self.assertEqual(13175, page["due_cents"])
        self.assertEqual(30000, page["delta_cents"])

    def test_exacts(self):
        self.assertEqual(0, worker.cents("0.00"))
        for value in [True, 18.0, None, 3, "131", "131.7", "131.750", "0131.75", "131,75",
                      "+131.75", "131.75\n", "1e2", " 131.75", "１３１.７５", "-1.00"]:
            with self.subTest(value=value), self.assertRaises(worker.Hold):
                worker.cents(value)

    def test_no_false_total(self):
        self.rows[2]["read"] = "131.75"
        self.assertEqual(54976, worker.check(self.rows)["total_cents"])
        for key, value in [("unit", None), ("qty", None), ("qty", "0"), ("qty", "01"),
                           ("item", None), ("line", "0.01"), ("qty", "9")]:
            with self.subTest(field=key, value=value):
                rows = deepcopy(self.rows)
                rows[0]["lines"][0][key] = value
                self.assertIsNone(worker.check(rows)["total_cents"])
        for key, value in [("supplier", None), ("discount", "999.00"), ("read", "bad")]:
            rows = deepcopy(self.rows)
            rows[3][key] = value
            self.assertIsNone(worker.check(rows)["total_cents"])

    def test_duplicate_or_missing_page(self):
        self.rows[2]["read"] = "131.75"
        self.rows[4] = deepcopy(self.rows[1])
        r = worker.check(self.rows)
        self.assertEqual([2, 5], r["held"])
        self.assertIsNone(r["total_cents"])
        for bad in [self.rows + self.rows[:1], self.rows[:-1]]:
            with self.assertRaises(worker.Hold):
                worker.check(bad)

    def test_ambiguous_cell(self):
        doc = relay.fixtures()[0]
        doc["tsv"].append(next(line for line in doc["tsv"] if line.endswith("\t136.50")))
        self.assertIsNone(worker.read_page(doc)["read"])

    def test_reject_bad_disk_or_receipt(self):
        for name in ["--help", "a;echo", "/tmp", "two words", ""]:
            with self.assertRaises(relay.ReviewError):
                relay.send({}, disk=name)
        with self.assertRaises(relay.ReviewError):
            relay.make_request("resume", "../bad.state")

    def test_wire_fields_preserve_leading_zeroes_and_exact_cents(self):
        receipt = "0000000000000001." + "0" * 62 + "0a"
        for amount in ("0.00", "2.01", "9999999.90"):
            req = relay.make_request("correct", receipt, 3, amount)
            self.assertEqual(relay.ticket(req), receipt)
            self.assertEqual(req["amount"], amount)
            self.assertEqual(req["action"], "correct")
        self.assertEqual(relay.ticket(relay.make_request("resume", receipt)), receipt)
        with self.assertRaises(relay.ReviewError):
            relay.make_request("resume", 3)

    def test_correction_selects_only_bundled_images(self):
        receipt = "a" * 16 + "." + "b" * 64
        for page, doc in enumerate(relay.fixtures(), 1):
            req = relay.make_request("correct", receipt, page, "131.75")
            self.assertEqual(doc["sha256"], req["image_sha256"])
        for page in (0, 6, True, "3", 3.0, None):
            with self.subTest(page=page), self.assertRaises(relay.ReviewError):
                relay.make_request("correct", receipt, page, "131.75")

    @patch("relay.invoke")
    def test_disk_job_passes_one_json_argument(self, invoke):
        req = relay.make_request("scan")
        relay.send(req, disk="demo-1")
        invoke.assert_called_once()
        executable, noun, verb, disk, command = invoke.call_args.args[0]
        self.assertEqual(("archil", "disk", "exec", "demo-1"), (executable, noun, verb, disk))
        worker = (relay.HERE / "worker.py").read_text(encoding="utf8")
        pipeline = shlex.split(command.split("\n", 2)[2])
        self.assertEqual(["printf", "%s\\n"], pipeline[:2])
        self.assertEqual(req, json.loads(pipeline[2]))
        self.assertEqual(["|", "python3", "-I", "-B", "-c", worker, "/tmp"], pipeline[3:])


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.local = Path(tmp.name)
        self.scan = relay.send(relay.make_request("scan"), local=self.local)
        self.ticket = relay.ticket(self.scan)
        self.folder = self.local / ("one-bad-digit-" + self.scan["session"])

    def run_step(self, action, page=None, amount=None):
        return relay.send(relay.make_request(action, self.ticket, page, amount), local=self.local)

    def test_only_receipt_survives(self):
        req = relay.make_request("resume", self.ticket)
        self.assertEqual({"action", "session", "proof"}, set(req))
        again = self.run_step("resume")
        self.assertTrue(self.scan["scratch_visible"])
        self.assertFalse(again["scratch_visible"])
        self.assertNotEqual(self.scan["job"], again["job"])
        self.assertEqual(self.scan["result"], again["result"])

    def test_bad_entry_cannot_release_or_write(self):
        for page, amount in [(3, "431.75"), (2, "80.00"), (3, "131.74"), (3, "131.76")]:
            with self.assertRaises(relay.ReviewError):
                self.run_step("correct", page, amount)
        req = relay.make_request("correct", self.ticket, 3, "131.75")
        req["image_sha256"] = "0" * 64
        with self.assertRaises(relay.ReviewError):
            relay.send(req, local=self.local)
        self.assertIsNone(self.run_step("resume")["result"]["total_cents"])
        self.assertFalse((self.folder / "correction.json").exists())

    def test_repeat_is_idempotent(self):
        original = (self.folder / "scan.json").read_bytes()
        fixed = self.run_step("correct", 3, "131.75")
        note = (self.folder / "correction.json").read_bytes()
        self.assertEqual(54976, fixed["result"]["total_cents"])
        self.assertEqual("431.75", fixed["decision"]["before"])
        for e in [self.run_step("correct", 3, "131.75"), self.run_step("resume")]:
            self.assertEqual(fixed["decision"], e["decision"])
            self.assertEqual(fixed["result"], e["result"])
        self.assertEqual(original, (self.folder / "scan.json").read_bytes())
        self.assertEqual(note, (self.folder / "correction.json").read_bytes())

    def test_two_writers_leave_one_record(self):
        def attempt(_):
            try:
                return self.run_step("correct", 3, "131.75")["result"]["total_cents"]
            except relay.ReviewError:
                return None  # Other worker may not yet have finished writing.
        with ThreadPoolExecutor(max_workers=2) as pool:
            answers = list(pool.map(attempt, [1, 2]))
        self.assertIn(54976, answers)
        self.assertEqual(54976, self.run_step("resume")["result"]["total_cents"])

    def test_changed_checkpoint(self):
        file = self.folder / "scan.json"
        old = file.read_bytes()
        file.write_bytes(old.replace(b"431.75", b"131.75"))
        with self.assertRaisesRegex(relay.ReviewError, "disagree"):
            self.run_step("resume")

    def test_corrupt_correction(self):
        self.run_step("correct", 3, "131.75")
        file = self.folder / "correction.json"
        for damaged in [file.read_bytes().replace(b"131.75", b"131.74"), b"{"]:
            file.write_bytes(damaged)
            with self.assertRaises(relay.ReviewError):
                self.run_step("resume")

    def test_swapped_ticket(self):
        second = relay.send(relay.make_request("scan"), local=self.local)
        req = relay.make_request("resume", self.ticket)
        req["session"] = second["session"]
        with self.assertRaisesRegex(relay.ReviewError, "disagree"):
            relay.send(req, local=self.local)


if __name__ == "__main__":
    unittest.main()
