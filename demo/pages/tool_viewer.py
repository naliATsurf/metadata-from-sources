"""See the calculations a run can answer a field with: what each computes, what it is
given, and its code.

A field can be answered by a calculation on the data rather than read from a column or
a document — the number of rows, the period a date column covers. A model decides which
fields a calculation answers from what the calculation says it computes, never from the
data (:mod:`metasource.router.tool_matcher`), and the Routing tab then names it:
``calculated by get_item_count from measurements``. This page shows each registered
tool as that model is shown it (:func:`~metasource.router.tool_matcher.tool_card`), what
it must be given and how it makes one value of several tables, its registration and code
as written, and — after a run on the Pipeline page — the fields it answered there.

The tools that answer no field are listed after those that do: they inspect the data for
the pipeline, and no routing names them.
"""

from __future__ import annotations

import inspect
import typing
from pathlib import Path
from typing import Any

import streamlit as st

from demo import navigation
from demo.components.bundle_controls import in_repo
from demo.components.kept_values import choose, keep, starting_index
from demo.components.marks import STATUS_MARK
from metasource.extract.rules import as_text
from metasource.router.judge import TOOL_PREFIX
from metasource.router.route import NO_REASON
from metasource.router.tool_matcher import tool_card
from metasource.tools import all_tools

KEY = "tool_viewer"
TITLE = "Tool viewer"

#: Where the tool picked is kept — also what :func:`open_on` sets.
TOOL_KEY = f"{KEY}.tool"

#: What a tool runs on, in words, by the context capability it requires.
_RUNS_ON = {
    "ExecutionContext": "table or document", "TabularContext": "table",
    "TextContext": "document",
}

#: What a column a calculation is given must hold, in words.
_HOLDING = {"temporal": "dates or times", "numeric": "numbers", "any": "any values"}

#: What an argument that is not a column takes, in words, by its type.
_TAKES = {int: "a whole number", float: "a number", str: "text", bool: "yes or no"}


def open_on(tool: str) -> None:
    """Show ``tool``, by its name or its ref (``tool::get_item_count``), switching to
    this page — another page's way in."""
    choose(TOOL_KEY, tool.removeprefix(TOOL_PREFIX))
    navigation.go_to("tools")


def tools_in_order() -> list[Any]:
    """Every registered tool: those that answer a field first, then the rest, each in
    the order they were registered."""
    tools = all_tools()
    return ([tool for tool in tools if tool.answers_field]
            + [tool for tool in tools if not tool.answers_field])


def main() -> None:
    """Render the page: a tool, its description, and its source code."""
    tools = {tool.name: tool for tool in tools_in_order()}
    names = list(tools)
    picker, _ = st.columns([2, 4])
    name = keep(TOOL_KEY, picker.selectbox(
        "Tool", names, key=TOOL_KEY,
        index=starting_index(TOOL_KEY, names, names[0]) or 0,
        format_func=lambda n: f"{n} · answers a field" if tools[n].answers_field else n,
        help="The calculations that answer a field first; the rest inspect the data for "
             "the pipeline, and answer none.",
    ))
    tool = tools[name]
    st.caption(_summary(tool))
    description_tab, code_tab = st.tabs(["Description", "Source code"])
    with description_tab:
        _render_description(tool)
    with code_tab:
        _render_source_code(tool)


def _summary(tool: Any) -> str:
    return " · ".join([
        "answers a field" if tool.answers_field else "inspects the data; answers no field",
        f"runs on one {_runs_on(tool)} at a time" if tool.resource_scoped
        else "runs on the whole dataset",
    ])


def _runs_on(tool: Any) -> str:
    return _RUNS_ON.get(tool.requires.__name__, "resource")


def _render_description(tool: Any) -> None:
    """What the tool computes, what it is given, and — for one that answers a field —
    how it makes one value of several tables, what the model is shown, and what it
    answered in the last run."""
    st.markdown("**Computes**")
    st.markdown(_markdown(tool.description or tool.name))
    given = _given(tool)
    if given:
        st.markdown("**Given**\n" + "\n".join(f"- {line}" for line in given))
    if not tool.answers_field:
        return
    if tool.resource_scoped:
        combine = tool.combine
        st.markdown("**Over several tables** · " + (
            _markdown(inspect.getdoc(combine).split("\n\n")[0]) if combine else
            "each table's own result. Results that differ are reported as varying, not "
            "added up: the row counts of two tables are not parts of one count."
        ))
    with st.expander("As the model is shown it"):
        st.json(tool_card(tool))
    _render_last_run(tool)


def _given(tool: Any) -> list[str]:
    """Each argument the tool is given, in words; the data it runs on is the runner's to
    give, not the tool's."""
    columns = tool.column_args
    lines = []
    for name, parameter in tool.parameters.items():
        if name == "resource":
            lines.append(f"`resource`: the {_runs_on(tool)} it runs on")
        elif name in columns:
            arg = columns[name]
            lines.append(f"`{name}`: a column holding {arg.holds} — "
                         f"{_HOLDING.get(arg.values, arg.values)}")
        else:
            default = parameter.default
            given = default not in (inspect.Parameter.empty, None, "")
            lines.append(f"`{name}`: {_takes(parameter.annotation)}"
                         + (f", {default} unless given" if given else ""))
    return lines


def _takes(annotation: Any) -> str:
    """What an argument of type ``annotation`` takes, in words."""
    if typing.get_origin(annotation) in (list, tuple):
        return "a list"
    return _TAKES.get(annotation, "a value")


def _render_last_run(tool: Any) -> None:
    """The fields the tool answered in the Pipeline page's last run, the tables it ran
    on, and the values it gave."""
    # Imported here: the Pipeline page imports the pages it sends you to.
    from demo.pages import pipeline

    run = pipeline.last_run()
    st.markdown("**In the last run**")
    if run is None:
        st.caption("No run yet.")
        return
    dataset = Path(run.resolved.root).name
    ref = f"{TOOL_PREFIX}{tool.name}"
    chosen = {path: routing for path, routing in run.field_plan.routings.items()
              if routing.tool_choice == ref}
    if not chosen:
        st.caption(f"It answered no field of `{dataset}`.")
        return
    rows = []
    for path, routing in chosen.items():
        tables = [c.resource for c in routing.candidates
                  if c.kind == "tool" and c.locator == tool.name]
        value = run.record.values.get(path) if run.record is not None else None
        rows.append({
            "Field": path,
            "Table": ", ".join(tables) or "not run",
            "Value": as_text(value.value) if value is not None and value.value is not None else "",
            "Status": STATUS_MARK.get(value.status, value.status) if value is not None else "",
            "Reason": routing.tool_note or NO_REASON,
        })
    st.caption(f"On `{dataset}`:")
    st.dataframe(rows, hide_index=True, key=f"{KEY}.last_run")


def _render_source_code(tool: Any) -> None:
    """The tool's registration and code, as its file holds them."""
    lines, start = inspect.getsourcelines(tool.func)
    st.caption(f"`{in_repo(Path(inspect.getsourcefile(tool.func)))}`, line {start}")
    st.code("".join(lines), language="python")


def _markdown(docstring: str) -> str:
    """A docstring as Markdown: its indentation removed, its ``code`` in backticks."""
    return inspect.cleandoc(docstring).replace("``", "`")



if __name__ == "__main__":
    main()
