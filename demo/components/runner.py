"""Running a stage on a thread of its own, so the page stays answerable.

Streamlit runs a page's script straight through: while the script is inside a pipeline
call, nothing on the page can be clicked, because there is no script left over to
notice the click. A run that takes a minute therefore has no cancel button — only the
browser's own.

So a run goes on a thread, and the script's job becomes watching it: it draws the
progress the run has reported so far, offers **Stop**, and draws it again a moment later.
Only the progress is drawn again, in a fragment of its own: the page's script runs to
its end, and Streamlit removes what a script no longer draws only when it ends — not
when it stops early to run again. So the last run's results go as soon as a run starts,
rather than staying on the page, greyed, until it ends.
The run itself is asked to stop through :mod:`metasource.cancel`, which the worker
scopes around its work — cooperative, because a Python thread cannot be killed, so a
stop takes effect at the next checkpoint and never half way through writing something.

What a page has to do with a :class:`Job` is all in :func:`watch`: it returns the
finished run once, and ``None`` while there is nothing to hand over yet.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import streamlit as st
from rich.console import Console

from demo import settings as pipeline_settings
from demo import workspace
from demo.components.console_view import render_live_console
from metasource import cancel, thresholds
from metasource.llm_calls import count_llm_calls

#: How often the progress of a run in flight is drawn again. Short enough that **Stop**
#: feels immediate, long enough that a slow run is not a thousand redraws.
POLL_SECONDS = 0.3

#: What the worker is given to report progress with: one line at a time.
Report = Callable[[str], None]


@dataclass
class Job:
    """One run in flight, and everything the page needs to know about it.

    The worker thread touches this object and nothing else — never
    ``st.session_state``, which belongs to the script's thread. The page holds the same
    object, so reading these attributes is how it follows the run.
    """

    label: str
    stop: threading.Event = field(default_factory=threading.Event)
    progress: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)
    finished: Optional[float] = None
    done: bool = False
    stopped: bool = False
    result: Any = None
    error: Optional[str] = None
    llm_calls: int = 0
    #: What the run prints, when it prints anything: shown as it is printed.
    console: Optional[Console] = None

    def report(self, line: str) -> None:
        """Note a step the run has reached. Called from the worker thread."""
        self.progress.append(line)

    @property
    def elapsed(self) -> float:
        """How long the run has taken: so far, or in all once it has finished."""
        return (self.finished or time.monotonic()) - self.started

    def ask_to_stop(self) -> None:
        self.stop.set()


def start(
    work: Callable[[Report], Any], *, key: str, label: str, console: Optional[Console] = None
) -> Job:
    """Begin ``work`` on a thread, and remember it under ``key``.

    ``work`` is handed a :data:`Report` to call as it goes, and runs inside the
    thresholds the settings panel has in force, a model-call counter, and a
    cancellation scope — all three set up **on the worker's thread**, because a fresh
    thread starts with none of the caller's context variables. ``console`` is where
    ``work`` prints, if it does: its output is shown while the run is in flight.
    """
    job = Job(label=label, console=console)
    limits = pipeline_settings.current().thresholds
    thread = threading.Thread(
        target=_work, args=(work, job, limits), name=f"run-{key}", daemon=True
    )
    st.session_state[_job_key(key)] = job
    thread.start()
    return job


def _work(work: Callable[[Report], Any], job: Job, limits: Any) -> None:
    """The worker: the run, with its scopes, and whatever it came to."""
    with cancel.cancel_on(job.stop.is_set), thresholds.use(limits):
        with count_llm_calls() as counted:
            try:
                job.result = work(job.report)
            except cancel.Cancelled:
                # Not a failure: somebody asked.
                job.stopped = True
            except SystemExit as exit_:
                # The commands report bad input this way.
                job.error = str(exit_) or "The run exited."
            except Exception as problem:      # noqa: BLE001 — surfaced on the page
                job.error = f"{type(problem).__name__}: {problem}"
            finally:
                job.llm_calls = counted.calls
                job.finished = time.monotonic()
                job.done = True


def running(key: str) -> Optional[Job]:
    """The job in flight under ``key``, if there is one."""
    return st.session_state.get(_job_key(key))


def clear(key: str) -> None:
    """Forget the job under ``key``."""
    st.session_state.pop(_job_key(key), None)


def watch(key: str, *, stop: bool = True) -> Optional[Job]:
    """Draw the state of the run under ``key``, and return it once it has finished.

    Called on every script run. While a job is in flight this draws it, again every
    :data:`POLL_SECONDS` (:func:`_follow`), and returns ``None``: the caller draws the
    rest of its page, without the last run's results. When the job is done it is cleared
    and returned, so the caller stores its result exactly once. With ``stop=False`` the
    caller draws **Stop** itself (:func:`stop_button`) — in place of the button that
    started the run, say.
    """
    job = running(key)
    if job is None:
        return None
    if job.done:
        clear(key)
        return job
    _follow(key, stop)
    return None


@st.fragment(run_every=POLL_SECONDS)
def _follow(key: str, stop: bool) -> None:
    """The run in flight, drawn again on its own every :data:`POLL_SECONDS`; once it
    is done, the whole page, which stores its result and shows it."""
    job = running(key)
    if job is None or job.done:
        st.rerun()
    # Only this fragment runs while a run is in flight, not the page: the session's
    # folder is marked as used here, so a long run's files are not deleted as idle.
    workspace.still_here()
    draw(job, key=key, stop=stop)


def draw(job: Job, *, key: str, stop: bool = True) -> None:
    """A run in flight: what it has reached, and — unless ``stop`` is off — the way to
    stop it.

    Separate from :func:`watch` so that drawing can be exercised on its own.
    """
    _render_progress(job)
    if job.console is not None:
        render_live_console(job.console)
    if stop:
        stop_button(job, key=key, width="stretch")


#: Every Stop button is in a container keyed with this, the class the app's style makes
#: it red by (``demo/app.py``): the accent colour is green, and Stop is not a go.
STOP_CONTAINER = "stop_button_"


def stop_button(job: Job, *, key: str, where: Any = st, **button: Any) -> None:
    """**Stop**, in red, drawn in ``where``: asks ``job`` to stop at its next checkpoint."""
    with where.container(key=STOP_CONTAINER + re.sub(r"\W+", "_", key)):
        if st.button(
            "Stop", key=f"{key}.stop",
            help="Stop at the next checkpoint — before the next model call, or the next "
                 "field. Nothing half-written is kept.",
            **button,
        ):
            job.ask_to_stop()


def _render_progress(job: Job) -> None:
    """What the run has reached so far, and how long it has been going."""
    asked = job.stop.is_set()
    label = (
        f"Stopping at the next checkpoint… ({job.elapsed:.0f}s)"
        if asked else f"{job.label} ({job.elapsed:.0f}s)"
    )
    # Written into, not entered with ``with``: leaving a status's block marks it complete,
    # and this one is drawn again every poll, so it would flick between a spinner and a
    # tick for as long as the run lasts.
    status = st.status(label, expanded=True, state="running")
    for line in job.progress:
        status.write(line)
    if asked:
        status.caption("Stopping…")


def duration(seconds: float) -> str:
    """How long something took, as a reader says it: ``2.1 s``, ``1 min 12 s``."""
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} min {rest} s"


def _job_key(key: str) -> str:
    return f"{key}.job"
