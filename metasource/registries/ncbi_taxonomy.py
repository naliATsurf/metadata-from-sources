"""NCBI Taxonomy: a species' name, to its taxon and the ranks above it.

Asked through NCBI's E-utilities (``eutils.ncbi.nlm.nih.gov``), which need no account: a
search for the name as a scientific name, then the record of each taxon it finds, with
its lineage. NCBI keeps no editions to ask again, so a lookup records the date the
database was last updated when it was asked.

A name that is the scientific name of one taxon is that taxon; one that is the
scientific name of several — a plant genus and a bird genus — is every one of them. A
synonym or a common name is not searched for: Catalogue of Life, asked first where a
standard prefers it, matches synonyms.

Without an API key NCBI takes at most three requests a second, so the client spaces its
requests.
"""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, Mapping, Tuple

from metasource.registries.base import (
    RANKS,
    Answer,
    Edition,
    RegistryClient,
    RegistryRecord,
    RegistryUnavailable,
    parse_json,
)


class NcbiTaxonomy(RegistryClient):
    """NCBI Taxonomy, through E-utilities' search and fetch."""

    name = "ncbi_taxonomy"
    title = "NCBI Taxonomy"
    answers = "Scientific name → taxon id and the ranks above it, as the database stands."
    parts = ("taxon_id", "name", *RANKS)
    # The OBO Foundry's PURL for a taxon, which resolves however NCBI moves its pages.
    uri = "http://purl.obolibrary.org/obo/NCBITaxon_{id}"
    prefix = "NCBITaxon"

    API = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
    address = API
    #: The least time between two requests, in seconds: three a second at most.
    SPACING = 0.34

    def __init__(self, fetch=None, *, spacing: float = SPACING):
        super().__init__(fetch)
        self._spacing = spacing
        self._last = 0.0
        self._edition: Edition | None = None

    def edition(self) -> Edition:
        if self._edition is None:
            data = self._json("einfo.fcgi", {"db": "taxonomy", "retmode": "json"})
            try:
                updated = str(data["einforesult"]["dbinfo"][0]["lastupdate"])
            except (KeyError, IndexError, TypeError) as error:
                raise RegistryUnavailable(
                    f"{self.title} did not say when it was last updated"
                ) from error
            day = updated.split(" ")[0].replace("/", "-")
            self._edition = Edition(label=f"updated {day}", key=updated, issued=day)
        return self._edition

    def look_up(self, query: str) -> Answer:
        self.edition()
        found = self._json("esearch.fcgi", {
            "db": "taxonomy", "term": f'"{query}"[Scientific Name]', "retmode": "json",
        })
        try:
            ids = [str(taxon) for taxon in found["esearchresult"]["idlist"]]
        except (KeyError, TypeError) as error:
            raise RegistryUnavailable(f"{self.title} replied to {query!r} with no search") from error
        if not ids:
            return Answer(query)
        text = self._get("efetch.fcgi", {"db": "taxonomy", "id": ",".join(ids), "retmode": "xml"})
        try:
            taxa = ET.fromstring(text).findall("Taxon")
        except ET.ParseError as error:
            raise RegistryUnavailable(f"{self.title} replied to {query!r} with no records") from error
        return Answer(query, tuple(_record(taxon) for taxon in taxa))

    def _json(self, endpoint: str, params: Mapping[str, str]) -> Any:
        return parse_json(self._get(endpoint, params), f"{self.API}/{endpoint}")

    def _get(self, endpoint: str, params: Mapping[str, str]) -> str:
        """One request, no sooner than :attr:`SPACING` after the last."""
        wait = self._last + self._spacing - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            return self._fetch(f"{self.API}/{endpoint}", {**params, "tool": "metasource"})
        finally:
            self._last = time.monotonic()


def _record(taxon: ET.Element) -> RegistryRecord:
    """A taxon as a record: its id, name and authorship, and the name and id at each
    rank above it — NCBI gives no authorship for those."""
    ranks: Dict[str, Tuple[str, str]] = {}
    for ancestor in [*taxon.findall("LineageEx/Taxon"), taxon]:
        rank, name = ancestor.findtext("Rank"), ancestor.findtext("ScientificName")
        if rank in RANKS and name:
            ranks.setdefault(rank, (name, ancestor.findtext("TaxId") or ""))
    taxon_id, name = taxon.findtext("TaxId") or "", taxon.findtext("ScientificName") or ""
    return RegistryRecord(
        id=taxon_id, name=name,
        parts={"taxon_id": taxon_id, "name": name,
               **{rank: ranks[rank][0] for rank in RANKS if rank in ranks}},
        ids={"taxon_id": taxon_id, "name": taxon_id,
             **{rank: ranks[rank][1] for rank in RANKS if rank in ranks and ranks[rank][1]}},
        authorship=dict.fromkeys(("taxon_id", "name"), authority) if (
            authority := _authority(taxon, name)) else {},
    )


def _authority(taxon: ET.Element, name: str) -> str:
    """Who named the taxon, and when, as NCBI's authority for its name gives it:
    ``Gammarus duebeni Lilljeborg, 1852`` without the name. Empty when it gives none."""
    for other in taxon.findall("OtherNames/Name"):
        written = (other.findtext("DispName") or "").strip()
        if other.findtext("ClassCDE") == "authority" and written.startswith(f"{name} "):
            return written[len(name):].strip()
    return ""
