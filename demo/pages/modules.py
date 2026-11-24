"""Streamlit page hosting the individual module demos — the view for looking inside.

The **Pipeline** page is the tool: a folder in, a metadata record out. This page is the
other half of that, and it is for a different reader — someone asking *why* the
pipeline answered the way it did, or changing what it does. So a stage is run on its
own here, with every setting it has, against what the stage before it produced in this
session, or a file it saved earlier.

The modules the field-driven path is built from, each one a front end for the command
that runs it. They live behind a single navigation entry so the top bar stays short as
more of them arrive — adding one is a line in :data:`MODULES`.

The settings panel is **not** here: it belongs with the page that runs the pipeline, so
that nothing a run depends on is set somewhere the run is not. These pages read the
same settings (:func:`demo.settings.current`) and start their forms from them, and a
control changed on a page is visibly an override for that run.

**Split view** puts two modules' last results side by side — a routing next to the
record read from it, say — each pane with a picker of its own. A pane shows a result
only: running a module, and its form, are the single view's.
"""

from __future__ import annotations

from typing import Protocol

import streamlit as st

from demo import navigation
from demo.components.kept_values import keep, starting
from demo.pages import catalog_resolver, external_lookup, extraction, field_router


class ModulePage(Protocol):
    """What a module page offers: the whole page, and its last result alone."""

    def main(self) -> None: ...

    def render_last_result(self, key: str) -> None: ...


# Module label -> the page that renders it. Order is the order shown.
MODULES: dict[str, ModulePage] = {
    "Catalog resolver": catalog_resolver,
    "Field router": field_router,
    "Extraction": extraction,
    "External lookup": external_lookup,
}

#: Where the chosen module is kept — also what :func:`open_module` sets.
SELECTION_KEY = "modules.selected"

#: Whether the split view is on.
SPLIT_KEY = "modules.split"

#: Each pane of the split view, left to right, and the module it shows at first: the
#: routing and the record read from it, the pair most often read against each other.
PANES = {"left": "Field router", "right": "Extraction"}

#: The panes' widths, left to right. The routing's table has more columns than the
#: record's, so an even split is not always the right one.
PANE_WIDTHS = {"1:2": [1, 2], "2:3": [2, 3], "1:1": [1, 1], "3:2": [3, 2], "2:1": [2, 1]}

#: Each pane scrolls on its own, which Streamlit does for a container of a fixed height
#: in pixels — so a pane is given one.
PANE_HEIGHT = 700

# And sized to the window here instead, so the panes fill the screen whatever its size:
# the window less what sits above the panes, and never so little that a pane is a slit.
# The rule targets the class Streamlit gives a keyed container, which is also the
# element that scrolls. A rule that misses is silent, and leaves the pixel height.
_PANE_STYLE = """
<style>
  [class*="st-key-split_pane_"] {
      height: max(24rem, calc(100vh - 18rem)) !important;
  }
</style>
"""


def open_module(label: str) -> None:
    """Show ``label``'s module, switching to this page if another one is showing.

    The landing page's way in: it names a stage, and the picker is already on it when
    the page arrives. A split view left on stays on — it is the reader's choice of
    view — and the stage is what the single view opens on.
    """
    if label in MODULES:
        st.session_state[SELECTION_KEY] = label
    navigation.go_to("modules")


def main() -> None:
    """Render the module picker and the chosen module, or the split view."""
    labels = list(MODULES)
    if not labels:
        st.info("No module demos are registered yet.")
        return

    # The picker's value lives in session state: it is also what `open_module` sets,
    # and a widget given both a `default` and a state to restore ignores the default
    # and warns about it. So the state is seeded here instead, and the widget reads it.
    # It is kept as well, because Streamlit drops the state of a widget it does not
    # draw — and the split view does not draw this one.
    if st.session_state.get(SELECTION_KEY) not in labels:
        kept = starting(SELECTION_KEY, labels[0])
        st.session_state[SELECTION_KEY] = kept if kept in labels else labels[0]
    selected = st.session_state[SELECTION_KEY]

    picker, switch = st.columns([4, 1], vertical_alignment="bottom")
    with switch:
        split = keep(SPLIT_KEY, st.toggle(
            "Split view", value=starting(SPLIT_KEY, False), key=SPLIT_KEY,
            help="Two modules' last results side by side, each pane with a picker of "
                 "its own. To run a module, turn it off.",
        ))
    if split and len(labels) > 1:
        with picker:
            widths = _pane_widths()
        _render_split(labels, widths)
        return

    if len(labels) > 1:
        with picker:
            selected = st.segmented_control(
                "Module",
                labels,
                key=SELECTION_KEY,
                label_visibility="collapsed",
            ) or selected
    keep(SELECTION_KEY, selected)

    # A container keyed by module: Streamlit matches elements by position, so without
    # a distinct subtree the next module's widgets inherit the previous one's frontend
    # state — a table keeping the old column layout, most visibly.
    with st.container(key=f"module_{_slug(selected)}"):
        MODULES[selected].main()


def _pane_widths() -> list[int]:
    """How the window is shared between the two panes."""
    key = f"{SPLIT_KEY}.widths"
    choice = keep(key, st.select_slider(
        "Pane widths", list(PANE_WIDTHS), value=starting(key, "1:1"), key=key,
        width=320, help="Left to right.",
    ))
    return PANE_WIDTHS[choice]


def _render_split(labels: list[str], widths: list[int]) -> None:
    """Two modules' last results side by side, each pane choosing its own module.

    Each pane scrolls on its own, under its picker, which stays in view. A pane's
    widgets are keyed by the pane and the module, so two panes never share a filter or
    a selection — not even when both show the same module.
    """
    st.html(_PANE_STYLE)
    for side, column in zip(PANES, st.columns(widths, gap="large")):
        with column:
            key = f"{SPLIT_KEY}.{side}"
            first = starting(key, PANES[side])
            label = keep(key, st.segmented_control(
                f"{side.title()} pane", labels, required=True, key=key,
                default=first if first in labels else labels[0],
                label_visibility="collapsed",
            ))
            with st.container(height=PANE_HEIGHT, key=f"split_pane_{side}_{_slug(label)}"):
                MODULES[label].render_last_result(key=f"{key}.{_slug(label)}")


def _slug(label: str) -> str:
    """A module label as a key: ``Field router`` -> ``field_router``."""
    return label.lower().replace(" ", "_")


if __name__ == "__main__":
    main()
