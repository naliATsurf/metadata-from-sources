"""Stopping a run that is already going, without killing the thread it is on.

A pipeline run is a long sequence of slow calls, and someone watching it should be able
to change their mind. A thread cannot be killed from outside in Python, so stopping is
**cooperative**: the run is given a way to be asked, and it looks at the question at
points where stopping is safe and cheap.

Those points are the heads of the loops that cost the time — before each model call, and
before each field is read. Everywhere else the run carries on, which is why a stop takes
effect at the next checkpoint rather than instantly, and why a stopped run leaves no
half-written artifact: :class:`Cancelled` is raised *between* pieces of work, never
inside one.

The question travels in a context variable, like the call counter and the thresholds do,
so it reaches the threads a judge dispatches its calls onto — they run in a copy of the
caller's context — without any layer taking a parameter for it. Outside a
:func:`cancel_on` block :func:`check` does nothing at all, so the library is unchanged
for every caller that never asks to stop.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable, Iterator, Optional


class Cancelled(Exception):
    """Raised at a checkpoint because the run was asked to stop.

    It is not an error: nothing went wrong, and a caller that asked for the stop
    should report it as one rather than as a failure.
    """


#: How the run in force asks whether it should stop. ``None`` when nobody is asking.
_ASKED: ContextVar[Optional[Callable[[], bool]]] = ContextVar("cancel_asked", default=None)


@contextmanager
def cancel_on(asked: Callable[[], bool]) -> Iterator[None]:
    """Run a block that may be stopped, ``asked`` deciding whether it should be.

    ``asked`` is polled at every checkpoint, so it must be cheap and safe to call from
    any thread — a :class:`threading.Event`'s ``is_set`` is the intended shape.
    """
    token = _ASKED.set(asked)
    try:
        yield
    finally:
        _ASKED.reset(token)


def check() -> None:
    """A point where the run may stop. Does nothing outside a :func:`cancel_on` block.

    :raises Cancelled: if the run has been asked to stop.
    """
    asked = _ASKED.get()
    if asked is not None and asked():
        raise Cancelled("the run was asked to stop")


def asked_to_stop() -> bool:
    """Has the run been asked to stop? For a caller that would rather not raise."""
    asked = _ASKED.get()
    return asked is not None and asked()
