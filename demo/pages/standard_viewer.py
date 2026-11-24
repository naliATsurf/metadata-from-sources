"""Read a metadata standard: the fields a run goes looking for.

A run fills a standard, and each field's description is the query it is routed on, so
what a record can say is settled here before any data is read. This page shows a
standard as the pipeline reads it (:func:`metasource.standards.read_standard`) — each
field, its property, type, whether it is required and its description; the public
registries its fields are looked up in, outside the dataset; and the file as written,
which is where a standard of your own is changed.
"""

from __future__ import annotations

from typing import Sequence

import pandas as pd
import streamlit as st

from demo import navigation, workspace
from demo import settings as pipeline_settings
from demo.components.kept_values import choose, keep, starting_index
from demo.components.marks import REQUIREMENT_COLOUR, REQUIREMENT_MARK
from metasource.pipelines import DEFAULT_STANDARD
from metasource.registries import REGISTRIES, tiers_named
from metasource.standards import (
    FieldSpec,
    Standard,
    base_type_name,
    group_label,
    read_standard,
    rule_text,
    standard_path,
    vocabulary_named,
)

KEY = "standard_viewer"
TITLE = "Standard viewer"

#: Where the standard picked is kept — also what :func:`open_on` sets.
STANDARD_KEY = f"{KEY}.standard"


def open_on(standard: str) -> None:
    """Show ``standard``, switching to this page — another page's way in."""
    choose(STANDARD_KEY, standard)
    navigation.go_to("standards")


def main() -> None:
    """Render the page: a standard, its fields, and its file as written."""
    options = workspace.standard_choices()
    if not options:
        st.info("No standard in the workspace. A standard is a YAML file.")
        return
    picker, use, _ = st.columns([2, 1, 3], vertical_alignment="bottom")
    name = keep(STANDARD_KEY, picker.selectbox(
        "Standard", options, key=STANDARD_KEY, format_func=workspace.standard_label,
        index=starting_index(STANDARD_KEY, options, DEFAULT_STANDARD) or 0,
        help="The standards in the workspace. Your own is a YAML file, uploaded or "
             "fetched through Data storage, top right.",
    ))
    workspace.standard_ready(name, picked_by=STANDARD_KEY)
    if use.button("Use in Pipeline", key=f"{KEY}.use",
                  help="Fill this standard: the Pipeline page, set to it."):
        # Imported here: the Pipeline page imports this one, for its own way in.
        from demo.pages import pipeline

        pipeline.open_on(standard=name)
    path = standard_path(name)
    try:
        standard = read_standard(name)
    except ValueError as problem:
        st.error(f"The standard cannot be read. {problem}")
        # Its source, to put it right.
        if path.is_file():
            st.code(path.read_text(), language="yaml")
        return
    required = sum(spec.required for spec in standard.fields)
    st.caption(f"`{workspace.shown(path)}` · {len(standard.fields)} fields · {required} required"
               + (f" · {len(standard.groups)} properties" if standard.groups else ""))
    for group in standard.repeating.values():
        st.markdown(f"↻ {group.described()}.")
    fields_tab, resources_tab, source_tab = st.tabs(
        ["Fields", "External resources", "Source file"])
    with fields_tab:
        st.dataframe(
            fields_of(standard.fields).style.map(_requirement_colour, subset=["required"]),
            hide_index=True,
        )
    with resources_tab:
        _render_resources(standard)
    with source_tab:
        st.code(path.read_text(), language="yaml")


def _render_resources(standard: Standard) -> None:
    """Whether the external lookup is on; the registries the standard declares for itself
    and its properties; each registry a run may ask, with the fields of this standard it
    is asked for, first or after another; the fields that link or fill; and the
    vocabularies the standard declares, each with the fields that link to it."""
    on = pipeline_settings.current().run("external_lookup", "run")
    st.markdown(f"External lookup: **{'on' if on else 'off'}** · switched on the Pipeline "
                "page, or run `metasource external-lookup` on an extracted record.")
    if standard.registries:
        st.markdown("**Declared for** · " + " · ".join(
            f"{'the standard' if scope == '' else group_label(scope)}: {tiers_named(tiers)}"
            for scope, tiers in standard.registries.items()))
    tied = tied_fields(standard.fields)
    for row in registries(standard.fields):
        count = len(row["First choice for"]) + len(row["Fallback for"])
        lines = [f"**{row['Registry']}** · `{row['Name in a standard']}` · "
                 f"{count} field{'' if count == 1 else 's'}"]
        for label in ("First choice for", "Fallback for"):
            if row[label]:
                lines.append(f"{label} · " + ", ".join(f"`{f}`" for f in row[label]))
        lines.append(f"{row['Answers']} {row['Asked at']} · takes {row['A field can take']}")
        with st.container(border=True):
            st.markdown("  \n".join(lines))
    if tied:
        st.dataframe(pd.DataFrame(tied), hide_index=True)
    else:
        st.info("This standard ties no field to an external resource.")
    if standard.vocabularies:
        st.markdown("**Vocabularies** · a value is linked to a term through OLS")
        st.markdown("  \n".join(vocabulary_lines(standard)))


def vocabulary_lines(standard: Standard) -> list[str]:
    """A line per scope that declares vocabularies — the standard, a property — each
    vocabulary a link, with its note and the fields that link to it."""
    def scope(where: str) -> str:
        return "the standard" if where == "" else group_label(where)

    def linked_by(name: str, where: str) -> str:
        fields = [spec.path for spec in standard.fields
                  if spec.vocabulary is not None and spec.vocabulary.name == name
                  and spec.vocabulary_scope == ("standard" if where == ""
                                                else f"group {group_label(where)}")]
        return f" · linked by {', '.join(f'`{f}`' for f in fields)}" if fields else ""

    return [
        f"{scope(where)} · " + " · ".join(
            f"[{name}]({entry['url']})" + (f" — {entry['note']}" if entry["note"] else "")
            + linked_by(name, where)
            for name, entry in declared.items())
        for where, declared in standard.vocabularies.items()
    ]


def registries(fields: Sequence[FieldSpec]) -> list[dict]:
    """A row per registry: what it answers, where it is asked, what a field can take of
    a record, and the standard's fields it is asked for — first, or when a registry
    preferred before it holds no record."""
    lookups = {spec.path: spec.lookup for spec in fields if spec.lookup}
    return [
        {
            "Registry": client.title,
            "Name in a standard": name,
            "Answers": client.answers,
            "Asked at": client.address,
            "A field can take": ", ".join(client.parts),
            "First choice for": [f for f, lookup in lookups.items()
                                 if name in lookup.tiers[0]],
            "Fallback for": [f for f, lookup in lookups.items()
                             if any(name in tier for tier in lookup.tiers[1:])],
        }
        for name, client in REGISTRIES.items()
    ]


def tied_fields(fields: Sequence[FieldSpec]) -> list[dict]:
    """A row per field tied to an external resource: whether it links its own value or
    fills from another field's entry, in what, declared where."""
    return [
        {
            "Field": spec.path,
            "Does": _does(spec),
            "In": linked_in(spec),
            "Declared on": spec.lookup_scope or spec.vocabulary_scope or "",
            "Required": REQUIREMENT_MARK[spec.required],
        }
        for spec in fields
        if spec.lookup is not None or spec.vocabulary
    ]


def _does(spec: FieldSpec) -> str:
    """``links its value``, or ``fills from species (genus)``."""
    lookup = spec.lookup
    if lookup is not None and not lookup.links:
        return f"fills from {lookup.source} ({lookup.take})"
    return "links its value"


def linked_in(spec: FieldSpec) -> str:
    """The registries a field is linked or filled in, tier by tier, or the vocabulary it
    links to: ``Catalogue of Life, else NCBI Taxonomy``; ``ENVO, under ENVO:00000428``."""
    if spec.lookup is not None:
        return tiers_named(spec.lookup.tiers)
    if spec.vocabulary:
        return vocabulary_named(spec.vocabulary)
    return ""


def fields_of(fields: Sequence[FieldSpec]) -> pd.DataFrame:
    """A row per field, in the standard's order; with the property it is in, for a
    standard that groups its fields; what its value links to, and what it fills from,
    for one that ties fields to external resources; when it applies, for one with rules;
    its note for the models, empty or not; and what a tool or an assistant wrote about
    it, for one that keeps such notes."""
    grouped = any(spec.group for spec in fields)
    links = any(_links(spec) for spec in fields)
    fills = any(_fills(spec) for spec in fields)
    generated = any(spec.generated_note for spec in fields)
    controlled = any(spec.values for spec in fields)
    ruled = any(spec.applies_when for spec in fields)
    return pd.DataFrame([
        {
            **({"property": group_label(spec.group)} if grouped else {}),
            "field": spec.path,
            "type": base_type_name(spec.annotation),
            "required": REQUIREMENT_MARK[spec.required],
            **({"links to": linked_in(spec) if _links(spec) else ""} if links else {}),
            **({"fills from": _filled_from(spec) if _fills(spec) else ""} if fills else {}),
            "description": spec.description,
            **({"allowed values": " · ".join(spec.terms)} if controlled else {}),
            **({"applies when": rule_text(spec.applies_when)} if ruled else {}),
            # Always, empty or not: where the standard's authors guide the models.
            "note": spec.note or "",
            **({"generated note": spec.generated_note or ""} if generated else {}),
        }
        for spec in fields
    ])


def _links(spec: FieldSpec) -> bool:
    """Is the field's own value linked to an entry — a registry's, or a vocabulary's?"""
    return bool(spec.vocabulary) or (spec.lookup is not None and spec.lookup.links)


def _fills(spec: FieldSpec) -> bool:
    """Is the field filled from a part of another field's entry?"""
    return spec.lookup is not None and not spec.lookup.links


def _filled_from(spec: FieldSpec) -> str:
    """``genus of species (Catalogue of Life, else NCBI Taxonomy)``."""
    lookup = spec.lookup
    return f"{lookup.take} of {lookup.source} ({tiers_named(lookup.tiers)})"


def _requirement_colour(mark: str) -> str:
    required = mark == REQUIREMENT_MARK[True]
    return f"color: {REQUIREMENT_COLOUR[required]}" + ("; font-weight: bold" if required else "")



if __name__ == "__main__":
    main()
