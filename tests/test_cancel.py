"""Tests for cooperative cancellation (metasource/cancel.py).

A thread cannot be killed, so stopping a run means the run agreeing to look at the
question. What is worth pinning down is therefore where it looks, and that a run nobody
is asking pays nothing: the library has to be unchanged for every caller that never
stops anything.
"""

import threading
import time
import unittest
from pathlib import Path

from metasource import cancel
from metasource.pipelines import resolve_directory, route
from metasource.pipelines.models import Judges
from metasource.router.column_matcher import LLMColumnMatcher
from metasource.router.judge import ask, dispatch
from metasource.router.passage_reader import LLMPassageReader
from metasource.tools.base import clear_registry

BUNDLE = Path(__file__).resolve().parents[1] / "data/quickstart/dataset"
STANDARD = "quickstart"


class ScopeTest(unittest.TestCase):
    def test_a_run_nobody_is_asking_never_stops(self):
        """The whole library calls this; outside a scope it must do nothing at all."""
        cancel.check()
        self.assertFalse(cancel.asked_to_stop())

    def test_a_run_asked_to_stop_raises_at_the_next_checkpoint(self):
        stop = threading.Event()
        with cancel.cancel_on(stop.is_set):
            cancel.check()                      # not yet
            stop.set()
            self.assertTrue(cancel.asked_to_stop())
            with self.assertRaises(cancel.Cancelled):
                cancel.check()

    def test_the_scope_does_not_outlive_its_block(self):
        stop = threading.Event()
        stop.set()
        with cancel.cancel_on(stop.is_set):
            pass
        cancel.check()

    def test_a_cancellation_is_not_an_error(self):
        """A caller that asked for the stop should not be told something went wrong."""
        self.assertIsInstance(cancel.Cancelled(), Exception)
        self.assertNotIsInstance(cancel.Cancelled(), (ValueError, RuntimeError))


class CheckpointTest(unittest.TestCase):
    """Where a run looks at the question: before a model call, and before each of many."""

    def test_a_judge_call_is_a_checkpoint(self):
        stop = threading.Event()
        stop.set()
        with cancel.cancel_on(stop.is_set):
            with self.assertRaises(cancel.Cancelled):
                ask(lambda prompt: "{}", "anything")

    def test_a_judge_that_was_not_asked_to_stop_still_calls(self):
        self.assertEqual(ask(lambda prompt: '{"a": 1}', "anything"), {"a": 1})

    def test_every_dispatched_call_is_a_checkpoint(self):
        """Including on the threads the judges fan out onto, which copy the context."""
        for workers in (1, 4):
            with self.subTest(workers=workers):
                made = []
                stop = threading.Event()

                def run(call):
                    made.append(call)
                    stop.set()               # one call, then stop
                    return call

                with cancel.cancel_on(stop.is_set):
                    with self.assertRaises(cancel.Cancelled):
                        dispatch(run, list(range(20)), workers)
                self.assertLess(len(made), 20)


class StopsAPipelineRunTest(unittest.TestCase):
    """A real routing pass, stopped part way, making no further model calls."""

    def tearDown(self):
        clear_registry()

    def test_routing_stops_between_model_calls(self):
        calls: list[str] = []
        stop = threading.Event()
        outcome: dict[str, str] = {}

        def slow(prompt: str) -> str:
            calls.append(prompt)
            time.sleep(0.15)
            return "{}"

        resolved = resolve_directory(BUNDLE)

        def work() -> None:
            with cancel.cancel_on(stop.is_set):
                try:
                    # One call per field, so there are checkpoints to stop at.
                    route(resolved, STANDARD, judges=Judges(
                        columns=LLMColumnMatcher(slow, batch=False),
                        passages=LLMPassageReader(slow, batch=False),
                        label="slow",
                    ))
                    outcome["end"] = "finished"
                except cancel.Cancelled:
                    outcome["end"] = "stopped"

        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        time.sleep(0.5)
        made_before = len(calls)
        stop.set()
        worker.join(timeout=10)

        self.assertEqual(outcome.get("end"), "stopped")
        self.assertGreater(made_before, 0, "the run should have got going")
        # At most the call already in flight when the stop was asked for.
        self.assertLessEqual(len(calls), made_before + 1)


if __name__ == "__main__":
    unittest.main()
