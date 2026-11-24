"""Tests for the background runner (demo/components/runner.py).

A run goes on a thread so the page stays answerable and can offer **Stop**. What is
worth testing is the three ways a run ends — finished, stopped, failed — and that they
are told apart, because a stop is not a failure and a failure is not an empty result.
"""

import threading
import time
import unittest

from streamlit.testing.v1 import AppTest

from demo.components import runner
from demo.components.console_view import recording_console
from metasource import cancel
from local_demo import setUpModule  # noqa: E402,F401 — data/, connections kept aside


def _finish(work, job: runner.Job, timeout: float = 5.0) -> runner.Job:
    """Run ``work`` on a thread the way :func:`runner.start` does, and wait for it."""
    thread = threading.Thread(target=runner._work, args=(work, job, None), daemon=True)
    thread.start()
    thread.join(timeout=timeout)
    return job


class EndingTest(unittest.TestCase):
    def test_a_finished_run_carries_its_result(self):
        job = _finish(lambda report: report("counted") or 42, runner.Job("counting"))
        self.assertTrue(job.done)
        self.assertEqual(job.result, 42)
        self.assertFalse(job.stopped)
        self.assertIsNone(job.error)
        self.assertEqual(job.progress, ["counted"])

    def test_a_failed_run_carries_the_reason_and_does_not_raise(self):
        def broken(report):
            raise ValueError("no such column")

        job = _finish(broken, runner.Job("breaking"))
        self.assertTrue(job.done)
        self.assertIsNone(job.result)
        self.assertFalse(job.stopped)
        self.assertIn("no such column", job.error)

    def test_a_command_reporting_bad_input_is_not_a_crash(self):
        def exits(report):
            raise SystemExit("No resolution at catalog.json.")

        job = _finish(exits, runner.Job("exiting"))
        self.assertIn("No resolution", job.error)

    def test_a_stopped_run_is_a_stop_and_keeps_nothing(self):
        job = runner.Job("slow")

        def slow(report):
            for step in range(1000):
                cancel.check()
                report(f"step {step}")
                time.sleep(0.01)
            return "finished"

        thread = threading.Thread(target=runner._work, args=(slow, job, None), daemon=True)
        thread.start()
        time.sleep(0.15)
        self.assertFalse(job.done, "should still be going")
        reached = len(job.progress)
        job.ask_to_stop()
        thread.join(timeout=5)

        self.assertTrue(job.stopped)
        self.assertIsNone(job.error, "a stop somebody asked for is not a failure")
        self.assertIsNone(job.result, "nothing half-written is kept")
        # It stopped where it was, rather than running to the end.
        self.assertLess(len(job.progress), 1000)
        self.assertLessEqual(len(job.progress), reached + 2)

    def test_the_run_is_stoppable_because_the_scope_is_on_its_own_thread(self):
        """A fresh thread starts with none of the caller's context variables."""
        seen = {}

        def look(report):
            seen["asked"] = cancel.asked_to_stop()
            seen["scoped"] = cancel._ASKED.get() is not None
            return None

        _finish(look, runner.Job("looking"))
        self.assertTrue(seen["scoped"])
        self.assertFalse(seen["asked"])


class DurationTest(unittest.TestCase):
    def test_a_duration_reads_as_a_person_says_it(self):
        self.assertEqual(runner.duration(2.14), "2.1 s")
        self.assertEqual(runner.duration(72.4), "1 min 12 s")

    def test_a_finished_run_keeps_the_time_it_took(self):
        job = runner.Job("x", started=10.0)
        job.finished = 12.5
        self.assertEqual(job.elapsed, 2.5)


class DrawTest(unittest.TestCase):
    """What a run in flight looks like, and that Stop asks it to stop."""

    def _drawn(self, job: runner.Job) -> AppTest:
        def page(live):
            from demo.components import runner as component

            # `draw`, not `watch`: a script that asked for a rerun could not be read.
            component.draw(live, key="t")

        at = AppTest.from_function(page, args=(job,), default_timeout=30).run()
        self.assertFalse(at.exception, at.exception and str(at.exception[0]))
        return at

    def test_a_run_in_flight_stays_running_between_polls(self):
        """A status left by its ``with`` block turns complete: a tick, then a spinner
        again at the next poll."""
        [status] = self._drawn(runner.Job("Reading your dataset")).status
        self.assertEqual(status.state, "running")

    def test_the_only_button_is_stop(self):
        at = self._drawn(runner.Job("Reading your dataset"))
        self.assertEqual([b.label for b in at.button], ["Stop"])

    def test_the_progress_so_far_is_shown(self):
        job = runner.Job("Reading your dataset")
        job.report("**Describing the columns**")
        job.report("… 8 of 8 columns described.")
        shown = [m.value for m in self._drawn(job).markdown]
        self.assertIn("**Describing the columns**", shown)
        self.assertIn("… 8 of 8 columns described.", shown)

    def test_what_the_run_prints_is_shown_while_it_runs(self):
        """Not after it: the terminal follows the run."""
        console = recording_console()
        console.print("LLM prompt · passage reader")
        at = self._drawn(runner.Job("Reading your dataset", console=console))
        [terminal] = at.get("html")
        self.assertIn("LLM prompt · passage reader", terminal.proto.body)

    def test_pressing_stop_asks_the_run_to_stop(self):
        job = runner.Job("Reading your dataset")
        at = self._drawn(job)
        self.assertFalse(job.stop.is_set())
        at.button[0].click().run()
        self.assertTrue(job.stop.is_set())

    def test_a_run_already_asked_to_stop_says_it_is_stopping(self):
        job = runner.Job("Reading your dataset")
        job.ask_to_stop()
        at = self._drawn(job)
        self.assertTrue(any("Stopping" in s.label for s in at.status))
        self.assertTrue(any("Stopping…" in c.value for c in at.caption))


if __name__ == "__main__":
    unittest.main()
