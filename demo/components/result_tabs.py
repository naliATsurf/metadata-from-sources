"""A run's results, a tab each: the final record and its metadata, then each stage's file.

The files a run's **Download results** zip holds, each in its own tab, so the Pipeline
page's answer and the Result viewer's reading of the downloaded files look the same.
The product first: the final record, a row per value its sources gave
(:mod:`demo.components.record_tables`) — its working read from the stage files beside
it, for showing — and the metadata a row per filled field. Then the stages', in the
order they ran: the catalog a row per column (:mod:`demo.components.catalog_tables`),
the routing a row per field (:mod:`demo.components.routing_tables`), what extraction read
as the record is, and what the registries said a row per field looked up
(:mod:`demo.components.lookup_tables`). What a
file was made from, and how much of the schema it covers, are collapsed. **View file**
opens the file as saved, every part under the names it uses. Each source the catalog and
the routing name shows where it is, in the files the catalog lists
(:mod:`demo.components.source_view`).
"""

from __future__ import annotations

import json
from typing import Any, Callable, Mapping, Optional

import streamlit as st

from demo.components.catalog_tables import render_catalog_tables
from demo.components.json_tables import render_json_tables
from demo.components.lookup_tables import render_lookup_tables
from demo.components.record_tables import render_record_tables, with_working
from demo.components.routing_tables import applicability_of, render_routing_tables
from demo.components.sources import NO_FILES, SourceFiles, files_of
from metasource.old_saved_files import upgrade_lookups, upgrade_record
from metasource.router.bundle import ResolvedBundle
from metasource.router.route import FieldPlan

#: Each tab's label, by the name its file is saved under (``<dataset>_record.json``…),
#: in the order shown: the product, then the stages' in the order they ran. The field
#: plan is labelled by what it holds, the routing of each field; its file keeps the name
#: ``metasource route`` writes and ``metasource extract --plan`` reads.
TABS = {
    "record": "Record", "metadata": "Metadata", "catalog": "Catalog", "plan": "Routing",
    "extracted": "Extracted", "external_lookups": "External lookups",
}

#: How each file is read back, where it is shown from what it is read as rather than
#: from its JSON, by its name in :data:`TABS`.
_READ: dict[str, Callable[[dict[str, Any]], Any]] = {
    "catalog": ResolvedBundle.from_dict,
    "plan": FieldPlan.from_dict,
}

#: How each file shown from its JSON is brought to the current shape, should an older
#: version have saved it (:mod:`metasource.old_saved_files`), by its name in :data:`TABS`.
#: The other files are read as what they are, which does it.
_UPGRADE: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "record": upgrade_record,
    "extracted": upgrade_record,
    "external_lookups": upgrade_lookups,
}

#: How each file is shown, by its name in :data:`TABS`.
_SHOW: dict[str, Callable[..., None]] = {
    "record": render_record_tables,
    "catalog": render_catalog_tables,
    "plan": render_routing_tables,
    "metadata": render_json_tables,
    "extracted": render_record_tables,
    "external_lookups": render_lookup_tables,
}

#: The files shown with the files their sources are in, which only the catalog lists.
_WITH_FILES = {"record", "plan", "extracted", "external_lookups"}


def render_result_tabs(
    results: Mapping[str, Optional[Any]], *, key: str, missing: Callable[[str], str],
    file_names: Optional[Mapping[str, str]] = None,
) -> None:
    """A tab for each file in :data:`TABS`, showing it from ``results``.

    Args:
        results: Each file's data, by its name in :data:`TABS`; ``None``, or no entry,
            for a file there is not.
        key: Prefix for the tables' widget keys.
        missing: Says why a file is not there, given its name.
        file_names: Each file's name, by its name in :data:`TABS`: the title of the
            file when it is viewed.
    """
    files = _files_of(results.get("catalog"))
    # Whether each field applied, as the run's record came to it, for the Routing tab.
    record = _plain(results.get("record") or results.get("extracted"))
    applies = applicability_of(upgrade_record(record) if isinstance(record, dict) else None)
    for (name, label), tab in zip(TABS.items(), st.tabs(list(TABS.values()))):
        with tab:
            data = results.get(name)
            if data is None:
                st.info(missing(name))
                continue
            # As its file holds it: a path or a tuple written as a string or a list.
            plain = json.loads(json.dumps(data, default=str))
            title = (file_names or {}).get(name) or f"The {label.lower()}"
            if st.button("View file", key=f"{key}.{name}.file", icon=":material/data_object:",
                         help="The file as saved: every part, under the names it uses."):
                _show_file(plain, title)
            if not plain:
                st.info(f"The {label.lower()} is empty.")
                continue
            try:
                plain = _upgraded(name, plain)
                if name == "record":
                    # Shown with the working the stage files keep beside it.
                    plain = with_working(
                        plain, _upgraded("extracted", _plain(results.get("extracted"))),
                        _upgraded("external_lookups", _plain(results.get("external_lookups"))))
                read = _READ[name](plain) if name in _READ else plain
            except (KeyError, TypeError, ValueError, AttributeError):
                # A file saved by an older version, or edited by hand, is still a file.
                st.warning(f"This file cannot be read as a {label.lower()}. "
                           "**View file** shows it as saved.")
                continue
            _SHOW[name](read, key=f"{key}.{name}",
                        **({"files": files} if name in _WITH_FILES else {}),
                        **({"applies": applies} if name == "plan" and applies else {}))


def _plain(data: Optional[Any]) -> Optional[Any]:
    """``data`` as its file holds it, or ``None``."""
    return json.loads(json.dumps(data, default=str)) if data is not None else None


def _upgraded(name: str, plain: Optional[Any]) -> Optional[Any]:
    """A file's data in the current shape, by the file's name in :data:`TABS`."""
    return _UPGRADE[name](plain) if name in _UPGRADE and isinstance(plain, dict) else plain


def _files_of(catalog: Optional[Any]) -> SourceFiles:
    """The files the run's sources are in, as its catalog lists them."""
    if not catalog:
        return NO_FILES
    try:
        plain = json.loads(json.dumps(catalog, default=str))
        return files_of(ResolvedBundle.from_dict(plain))
    except (KeyError, TypeError, ValueError, AttributeError):
        return NO_FILES


def _show_file(data: Any, title: str) -> None:
    """``data`` as its file holds it, in a dialog over the page."""
    @st.dialog(title, width="large")
    def show() -> None:
        st.json(data, expanded=2)

    show()
