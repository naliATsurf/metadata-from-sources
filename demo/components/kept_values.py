"""Control values that outlive the page they were set on.

Streamlit forgets a widget's value at the end of any run that does not draw the widget.
A module page that is not showing draws nothing, so switching to another module and
back put every one of its controls back to its default — the bundle, the standard, the
switches — and the form no longer said what the result below it was run with.

So each control's value is also kept here, under the widget's own key, in a part of the
session Streamlit does not clean up. A widget starts from its kept value
(:func:`starting`), and Streamlit reads a starting value only when it creates the
widget: while the widget lives this changes nothing, and when it is created again it
comes back as it was left. Code that reads a control before the control is drawn reads
it through :func:`current`.
"""

from __future__ import annotations

from typing import Any, Sequence, TypeVar

import streamlit as st

_STORE = "kept_values"

T = TypeVar("T")


def _kept() -> dict[str, Any]:
    return st.session_state.setdefault(_STORE, {})


def starting(key: str, default: Any) -> Any:
    """What the widget under ``key`` starts at: its kept value, else ``default``."""
    return _kept().get(key, default)


def starting_index(key: str, options: Sequence[Any], default: Any) -> int | None:
    """A choice widget's starting position: its kept choice, else ``default``'s, else
    ``None`` when neither is one of ``options`` any more."""
    for choice in (starting(key, default), default):
        if choice in options:
            return list(options).index(choice)
    return None


def keep(key: str, value: T) -> T:
    """Remember ``value`` as the value of the widget under ``key``, and return it."""
    _kept()[key] = value
    return value


def choose(key: str, value: Any) -> None:
    """Set the control under ``key`` to ``value`` from outside it — another page handing
    over what it ran. The control takes it up the next time it is drawn."""
    st.session_state.pop(key, None)
    keep(key, value)


def forget(prefix: str) -> None:
    """Drop every kept value whose key starts with ``prefix``, so those controls start
    from their defaults the next time they are drawn."""
    kept = _kept()
    for key in [key for key in kept if key.startswith(prefix)]:
        del kept[key]
        st.session_state.pop(key, None)


def current(key: str, default: Any = None) -> Any:
    """The value of the widget under ``key``: its own if it is drawn, else the kept one."""
    if key in st.session_state:
        return st.session_state[key]
    return _kept().get(key, default)
