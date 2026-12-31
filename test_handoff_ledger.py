import concurrent.futures
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from handoff_ledger import Ledger, LedgerError, main


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "test.db"
        self.ledger = Ledger(self.path)

    def test_duplicates(self):
        self.assertTrue(self.ledger.reserve("task-1", "direct"))
        self.assertFalse(self.ledger.reserve("task-1", "backup"))
        self.assertEqual(self.ledger.get("task-1")["route"], "direct")
        self.assertEqual(len(self.ledger.history()), 1)

    def test_concurrent_claims(self):
        self.ledger.reserve("initialize", "test")
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            result = list(pool.map(lambda _: Ledger(self.path).reserve("same", "direct"),
                                   range(16)))
        self.assertEqual(sum(result), 1)

    def test_completion_and_history(self):
        self.ledger.reserve("a", "direct")
        self.ledger.transition("a", "reserved", "sending")
        self.ledger.transition("a", "sending", "complete")
        self.assertEqual([e["state"] for e in self.ledger.history("a")],
                         ["reserved", "sending", "complete"])
        with self.assertRaises(LedgerError):
            self.ledger.transition("a", "complete", "reserved")

    def test_timeout_cannot_retry_automatically(self):
        self.ledger.reserve("a", "direct")
        self.ledger.transition("a", "reserved", "sending")
        self.ledger.transition("a", "sending", "uncertain")
        with self.assertRaises(LedgerError):
            self.ledger.transition("a", "uncertain", "reserved", "backup")
        self.ledger.transition("a", "uncertain", "complete")
        self.assertEqual(self.ledger.get("a")["state"], "complete")

    def test_confirmed_non_delivery_allows_fallback(self):
        self.ledger.reserve("a", "direct")
        self.ledger.transition("a", "reserved", "not_sent")
        self.ledger.transition("a", "not_sent", "reserved", "backup")
        self.assertEqual(self.ledger.get("a")["route"], "backup")

    def test_compare_and_swap(self):
        self.ledger.reserve("a", "direct")
        self.ledger.transition("a", "reserved", "sending")
        with self.assertRaises(LedgerError):
            self.ledger.transition("a", "reserved", "not_sent")
        self.assertEqual(len(self.ledger.history()), 2)

    def test_cli_confirmed_not_sent_guard(self):
        self.ledger.reserve("a", "direct")
        with contextlib.redirect_stderr(io.StringIO()):
            status = main(["--db", str(self.path), "transition", "a",
                           "reserved", "not_sent"])
        self.assertEqual(status, 2)
        self.assertEqual(self.ledger.get("a")["state"], "reserved")

    def test_unknown_task(self):
        with self.assertRaises(LedgerError):
            self.ledger.get("missing")

    def test_invalid_label(self):
        with self.assertRaises(LedgerError):
            self.ledger.reserve("a\n", "direct")


if __name__ == "__main__":
    unittest.main()
