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

    @patch.dict(os.environ, {}, clear=True)
    @patch.object(worker.time, "sleep", side_effect=[None, None, KeyboardInterrupt])
    @patch.object(worker.time, "monotonic", side_effect=[0, 60, 21600, 21720, 43200, 43230])
    @patch.object(worker.subprocess, "run")
    def test_runs_every_six_hours(self, run, clock, sleep):
        run.return_value.returncode = 0
        with self.assertRaises(KeyboardInterrupt):
            worker.main()
        self.assertEqual(run.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [21540, 21480, 21570])

    @patch.dict(os.environ, {}, clear=True)
    @patch.object(worker.time, "sleep")
    @patch.object(worker.subprocess, "run")
    def test_once_returns_child_status_without_rescheduling(self, run, sleep):
        run.return_value.returncode = 2
        with self.assertLogs("trudvsem", "ERROR"):
            self.assertEqual(worker.main(once=True), 2)
        run.assert_called_once()
        sleep.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    @patch.object(worker.subprocess, "run")
    def test_once_while_scheduled_import_is_running(self, run):
        def during_import(*args, **kwargs):
            self.assertEqual(worker.main(once=True), 1)
            return type("Result", (), {"returncode": 0})()

        run.side_effect = during_import
        with self.assertLogs("trudvsem", "WARNING"):
            self.assertEqual(worker.main(once=True), 0)
        run.assert_called_once()
