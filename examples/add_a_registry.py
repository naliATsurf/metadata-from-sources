"""Example: add a registry, and look a record's values up in it.

After extraction, a record's values can be looked up in registries: the entry a species
name is in Catalogue of Life, a country's in GeoNames. A schema says which, with
``link_to`` on the field whose value is linked, and ``fill_from`` on a field taken from
that entry. This adds a registry of its own, a lab's register of the sites it samples,
and looks the sample deposit's site names up in it::

    python examples/add_a_registry.py

A registry is a :class:`~metasource.registries.RegistryClient`: its name, the parts of
an entry a lookup can take, the edition it answers from, and ``look_up(query)``. This
one answers from a list in this file, so the run needs no network and no model. One
that asks a service does it through the ``fetch`` it is given, as the shipped ones do.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from metasource.pipelines import (
    DEFAULT_BUNDLE, Judges, extract, look_up, resolve_directory, route,
)
from metasource.registries import REGISTRIES, Answer, Edition, RegistryClient, RegistryRecord
from metasource.router import ColumnMatcher, Verdict

#: A schema whose site names are linked to the register, and whose catchments are
#: taken from the entries they are linked to.
SCHEMA = """\
name: sites
fields:
  site_names:
    type: list[str]
    description: The name of every sampling site
    link_to: lab_sites
  catchments:
    type: list[str]
    description: The river catchment of every sampling site
    fill_from: {field: site_names, take: catchment}
"""


class LabSites(RegistryClient):
    """A lab's register of the sites it samples: each site's name, its id in the
    register, and the catchment it drains to."""

    name = "lab_sites"
    title = "Lab site register"
    answers = "A site's name → its entry in the register, and its catchment."
    address = "the register's list, in this file"
    parts = ("name", "catchment")
    uri = "https://example.org/sites/{id}"
    prefix = "labsite"

    #: Each site's name, to its id and its catchment.
    SITES = {
        "Lough Corrib, north shore": ("LS-001", "Corrib"),
        "Owenriff River, Oughterard": ("LS-002", "Corrib"),
        "Lough Mask, Cushlough": ("LS-003", "Corrib"),
        "Bunowen River, Louisburgh": ("LS-004", "Bunowen"),
        "Glenamong, Nephin Beg": ("LS-005", "Burrishoole"),
    }

    def edition(self) -> Edition:
        return Edition(label="November 2026", key="2026-11")

    def look_up(self, query: str) -> Answer:
        found = self.SITES.get(query.strip())
        if found is None:
            return Answer(query, (), "none")
        site_id, catchment = found
        return Answer(query, (RegistryRecord(
            id=site_id, name=query.strip(), status="accepted",
            parts={"name": query.strip(), "catchment": catchment},
            ids={"name": site_id}),), "exact")


class SiteNames(ColumnMatcher):
    """A column matcher in code: the site names are the column whose meaning is the
    site's name. ``catchments`` is in no column, and is left to the register."""

    def match(self, *, fields, cards):
        verdicts = {}
        for field in fields:
            card = next((card for card in cards if field.path == "site_names"
                         and "name of the sampling site" in str(card.get("meaning", "")).lower()),
                        None)
            verdicts[field.path] = (
                Verdict(choice=card["ref"], confidence="high", because="the sites' names")
                if card else Verdict(choice=None, because="no column holds it"))
        return verdicts


def main() -> None:
    REGISTRIES[LabSites.name] = LabSites       # what a schema's link_to can name
    try:
        resolved = resolve_directory(DEFAULT_BUNDLE)
        with tempfile.TemporaryDirectory() as folder:
            schema = Path(folder) / "sites.yaml"
            schema.write_text(SCHEMA)
            field_plan = route(resolved, str(schema), judges=Judges(columns=SiteNames()))
            record = extract(field_plan, resolved, str(schema))
            print(f"site_names, read from the data: {record.values['site_names'].value}")
            print(f"catchments, read from the data: {record.values['catchments'].status}\n")

            lookups = look_up(record, str(schema))
    finally:
        del REGISTRIES[LabSites.name]

    for path, looked in lookups.fields.items():
        print(f"{path:<11} {looked.outcome:<8} {looked.found.value}")
        for entry in looked.identifier:
            print(f"{'':<20} {entry.name:<28} {entry.curie:<16} {entry.uri}")


if __name__ == "__main__":
    main()
