"""Catalogue of Life: a species' name, to its taxon and the ranks above it.

Asked through its public API, ChecklistBank (``api.checklistbank.org``), which needs no
account. The client answers from one release, the latest when it is first asked, by
the release's own key, so every query of a run is answered from the same edition and a
lookup can be checked against that release again later.

A name is matched with the API's name matcher. When it says the name matched, the
record it matched is the answer — a synonym too, whose ranks are its accepted name's.
When it says the name is ambiguous, every record it names is: which one the name means
is not this client's to say.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

from metasource.registries.base import (
    RANKS,
    Answer,
    Edition,
    RegistryClient,
    RegistryRecord,
    RegistryUnavailable,
    parse_json,
)


class CatalogueOfLife(RegistryClient):
    """Catalogue of Life, through ChecklistBank's name matcher."""

    name = "catalogue_of_life"
    title = "Catalogue of Life"
    answers = "Species name → taxon id and the ranks above it, from the latest release."
    parts = ("taxon_id", "name", *RANKS)
    # A taxon's id outlives a release, so its page is its persistent URI: it shows the
    # taxon as the latest release holds it. ChecklistBank keeps each release as it was.
    uri = "https://www.catalogueoflife.org/data/taxon/{id}"
    prefix = "col"
    releases = True
    frozen = "https://www.checklistbank.org/dataset/{release}/taxon/{id}"

    API = "https://api.checklistbank.org"
    address = API
    #: ChecklistBank's name for the latest Catalogue of Life release.
    LATEST = "3LR"

    def __init__(self, fetch=None, release: str = LATEST):
        super().__init__(fetch)
        self._release = release
        self._edition: Edition | None = None

    def edition(self) -> Edition:
        if self._edition is None:
            url = f"{self.API}/dataset/{self._release}"
            data = parse_json(self._fetch(url, {}), url)
            if not isinstance(data, dict) or "key" not in data:
                raise RegistryUnavailable(
                    f"{self.title} did not say which release {self._release} is"
                )
            self._edition = Edition(
                label=str(data.get("alias") or data.get("version") or data["key"]),
                key=str(data["key"]),
                issued=str(data.get("issued") or ""),
                doi=str(data.get("doi") or ""),
            )
        return self._edition

    def look_up(self, query: str) -> Answer:
        url = f"{self.API}/dataset/{self.edition().key}/match/nameusage"
        data = parse_json(self._fetch(url, {"q": query, "verbose": "true"}), url)
        if not isinstance(data, dict):
            raise RegistryUnavailable(f"{self.title} replied to {query!r} with no match")
        match = str(data.get("type") or "")
        if data.get("match") and data.get("usage"):
            usages: List[Mapping[str, Any]] = [data["usage"]]
        elif match == "ambiguous":
            usages = list(data.get("alternatives") or [])
        else:
            usages = []
        return Answer(query, tuple(_record(usage) for usage in usages), match)


def _record(usage: Mapping[str, Any]) -> RegistryRecord:
    """A name usage as a record: its id and name, the name, id and authorship at each
    rank above it, and, for a synonym, the name it is a synonym of — its parent in the
    classification."""
    usage_id, name = str(usage["id"]), str(usage.get("name") or "")
    ranks: Dict[str, Mapping[str, Any]] = {}
    classification = list(usage.get("classification") or [])
    for taxon in classification:
        if taxon.get("rank") in RANKS:
            ranks.setdefault(taxon["rank"], taxon)
    if usage.get("rank") in RANKS:
        ranks.setdefault(usage["rank"], usage)
    status = str(usage.get("status") or "")
    accepted = next((str(taxon.get("name") or "") for taxon in classification
                     if taxon.get("id") == usage.get("parentId")), "")
    return RegistryRecord(
        id=usage_id,
        name=name,
        status=status,
        parts={"taxon_id": usage_id, "name": name,
               **{rank: str(ranks[rank]["name"]) for rank in RANKS if rank in ranks}},
        ids={"taxon_id": usage_id, "name": usage_id,
             **{rank: str(ranks[rank]["id"]) for rank in RANKS
                if rank in ranks and ranks[rank].get("id")}},
        accepted=accepted if status != "accepted" else "",
        authorship={part: str(taxon["authorship"]) for part, taxon in (
            ("taxon_id", usage), ("name", usage), *((rank, ranks[rank]) for rank in ranks)
        ) if taxon.get("authorship")},
    )
