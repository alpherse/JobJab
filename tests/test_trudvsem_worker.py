import os
import unittest
from unittest.mock import patch

from app import trudvsem_worker as worker


class WorkerTest(unittest.TestCase):
    @patch.dict(os.environ, {"TRUDVSEM_QUERIES": " python |аналитик данных|python||"}, clear=True)
    @patch.object(worker.time, "sleep", side_effect=KeyboardInterrupt)
    @patch.object(worker.time, "monotonic", side_effect=[0, 21630])
    @patch.object(worker.subprocess, "run")
    def test_failed_query_and_missed_interval(self, run, clock, sleep):
        run.return_value.returncode = 2
        with self.assertLogs("trudvsem", "ERROR"), self.assertRaises(KeyboardInterrupt):
            worker.main()
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args_list[0].args[0][3], "--query=python")
        self.assertEqual(run.call_args.args[0][4:], [
            "--query=аналитик данных", "--page-size", "5", "--timeout", "90", "--lifecycle", "report"
        ])
        sleep.assert_called_once_with(21570)

    @patch.dict(os.environ, {"TRUDVSEM_INTERVAL_HOURS": "0"}, clear=True)
    def test_invalid_interval(self):
        with self.assertRaises(ValueError):
            worker.main()
