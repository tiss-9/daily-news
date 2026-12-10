import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from daily_briefing import server, llm_service  # noqa: E402


class AutoRetryTests(unittest.TestCase):
    def setUp(self):
        server._auto_retries.clear()
        server._send_jobs[77] = {"origin": "scheduled"}

    def tearDown(self):
        server._send_jobs.pop(77, None)

    def test_scheduled_llm_failure_is_retried_three_times_then_alerts(self):
        exc = llm_service.LLMChainError("tout est saturé")
        with mock.patch.object(server.threading, "Timer") as timer, mock.patch.object(server, "_log_event"):
            self.assertTrue(all(server._schedule_auto_retry(77, exc) for _ in range(3)))
            self.assertFalse(server._schedule_auto_retry(77, exc))
        self.assertEqual([c.args[0] for c in timer.call_args_list], list(server.AUTO_RETRY_DELAYS))

    def test_manual_runs_and_other_errors_are_not_retried(self):
        with mock.patch.object(server.threading, "Timer") as timer, mock.patch.object(server, "_log_event"):
            self.assertFalse(server._schedule_auto_retry(77, ValueError("pas de destinataire")))
            server._send_jobs[77] = {"origin": "manual"}
            self.assertFalse(server._schedule_auto_retry(77, llm_service.LLMChainError("x")))
        timer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
