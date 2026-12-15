"""Check the recorded replies against the source images and the worker."""
import json
import unittest

import relay
import worker


class Playback(unittest.TestCase):
    def setUp(self):
        js = (relay.HERE / "events.js").read_text(encoding="utf8")
        self.steps = json.loads(js.split("const recorded = ", 1)[1].strip()[:-1])
        self.source = relay.fixtures()
        self.rows = [worker.read_page(doc) for doc in self.source]

    def test_rebuild_receipt(self):
        scan = self.steps["1"]
        checkpoint = {"v": 1, "session": scan["session"], "captured_at": scan["utc"],
                      "job": scan["job"], "captures": self.source,
                      "first_check": worker.check(self.rows)}
        raw = worker.encoded(checkpoint)
        self.assertEqual(scan["bytes"], len(raw))
        self.assertEqual(scan["proof"], worker.sha(raw))
        self.assertTrue(scan["scratch_visible"])

    def test_recalculate_all_five_jobs(self):
        jobs = [self.steps[str(n)] for n in range(1, 6)]
        self.assertEqual(5, len({e["job"] for e in jobs}))
        self.assertEqual(1, len({relay.ticket(e) for e in jobs}))
        self.assertEqual(["scan", "resume", "resume", "correct", "resume"],
                         [e["action"] for e in jobs])
        initial = worker.check(self.rows)
        digest = self.source[2]["sha256"]
        with self.assertRaises(worker.Hold) as err:
            worker.make_decision(initial, jobs[0]["proof"], 3, "431.75", digest)
        self.assertIn(str(err.exception), self.steps["denied"])
        fixed = worker.make_decision(initial, jobs[0]["proof"], 3, "131.75", digest)
        for i, job in enumerate(jobs):
            with self.subTest(job=job["job"]):
                correction = fixed if i >= 3 else None
                self.assertIs(job["scratch_visible"], i == 0)
                self.assertEqual(job["first_job"], jobs[0]["job"])
                self.assertEqual(job["decision"], correction)
                self.assertEqual(job["result"], worker.check(self.rows, correction))
                self.assertEqual(job["result"]["total_cents"], 54976 if i >= 3 else None)


if __name__ == "__main__":
    unittest.main()
