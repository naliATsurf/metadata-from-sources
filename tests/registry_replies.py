"""The registries' replies, saved, for tests that must not reach the network.

``tests/fixtures/catalogue_of_life`` holds what ChecklistBank's API replied in October
2026: the latest release (trimmed to the fields the client reads), and the name
matcher's reply, with ``verbose=true``, for the sample deposit's four species, a name
two records share (*Morus*, a plant genus and a bird genus) and a name no record has.

``tests/fixtures/ncbi_taxonomy`` holds what NCBI's E-utilities replied the same month,
for the same names: the database's information (trimmed to the fields the client
reads), each name's search, and the records each search found.

``tests/fixtures/geonames/countryInfo.txt`` is GeoNames' country list as it stood on 28
October 2026, unchanged. GeoNames' data is licensed under a Creative Commons
Attribution 4.0 License (https://creativecommons.org/licenses/by/4.0/), as
https://www.geonames.org/.
"""

import json
from pathlib import Path
from typing import List, Mapping, Optional, Tuple

from metasource.registries import CatalogueOfLife, GeoNames, NcbiTaxonomy, RegistryUnavailable

FIXTURES = Path(__file__).resolve().parent / "fixtures"

#: The Catalogue of Life release the saved replies are from.
RELEASE_KEY, RELEASE_LABEL = "316595", "COL26.10"

#: When NCBI Taxonomy was last updated, as its saved information says.
NCBI_UPDATED = "2026/10/23 03:04"


def _file_name(query: str) -> str:
    return query.lower().replace(" ", "_")


def saved_replies(asked: Optional[List[Tuple[str, dict]]] = None):
    """A ``fetch`` answering from the saved replies of both registries, noting each
    request in ``asked``."""

    def fetch(url: str, params: Mapping[str, str]) -> str:
        if asked is not None:
            asked.append((url, dict(params)))
        col, ncbi = FIXTURES / "catalogue_of_life", FIXTURES / "ncbi_taxonomy"
        if url == f"{CatalogueOfLife.API}/dataset/{CatalogueOfLife.LATEST}":
            return (col / "release.json").read_text()
        if url == f"{CatalogueOfLife.API}/dataset/{RELEASE_KEY}/match/nameusage":
            return (col / f"{_file_name(params['q'])}.json").read_text()
        if url == GeoNames.COUNTRIES:
            return (FIXTURES / "geonames" / "countryInfo.txt").read_text()
        if url == f"{NcbiTaxonomy.API}/einfo.fcgi":
            return (ncbi / "einfo.json").read_text()
        if url == f"{NcbiTaxonomy.API}/esearch.fcgi":
            name = params["term"].removesuffix("[Scientific Name]").strip('"')
            return (ncbi / f"esearch_{_file_name(name)}.json").read_text()
        if url == f"{NcbiTaxonomy.API}/efetch.fcgi":
            # The records a saved search found, by the ids it found.
            for search in ncbi.glob("esearch_*.json"):
                ids = json.loads(search.read_text())["esearchresult"]["idlist"]
                if ",".join(ids) == params["id"]:
                    name = search.stem.removeprefix("esearch_")
                    return (ncbi / f"efetch_{name}.xml").read_text()
        raise AssertionError(f"no saved reply for {url} {dict(params)}")

    return fetch


def unreachable(asked: Optional[List[Tuple[str, dict]]] = None, *, only: str = ""):
    """A ``fetch`` for a run with no network — or, given ``only``, for one where only the
    registry at that address cannot be reached, and the other answers from its saved
    replies."""
    saved = saved_replies(asked)

    def fetch(url: str, params: Mapping[str, str]) -> str:
        if not only or url.startswith(only):
            if asked is not None:
                asked.append((url, dict(params)))
            raise RegistryUnavailable(f"{url} could not be reached: no network")
        return saved(url, params)

    return fetch


def catalogue_of_life(fetch=None) -> dict:
    """The registries a run is given: Catalogue of Life, answering from ``fetch``."""
    return {CatalogueOfLife.name: CatalogueOfLife(fetch or saved_replies())}


def both_registries(fetch=None) -> dict:
    """Catalogue of Life and NCBI Taxonomy, answering from ``fetch``; NCBI's requests
    are not spaced, since nothing is sent."""
    fetch = fetch or saved_replies()
    return {CatalogueOfLife.name: CatalogueOfLife(fetch),
            NcbiTaxonomy.name: NcbiTaxonomy(fetch, spacing=0)}
