"""GeoNames: a country's name, to its GeoNames entry and its continent.

Read from GeoNames' country list (``countryInfo.txt``, in its public download area),
which needs no account: every country's name, its ISO codes, its continent and its
GeoNames id. A name is matched as written — case, spacing and a leading "the" aside —
or as the country's two- or three-letter ISO code, or as one of a few long forms
GeoNames writes shorter ("United States of America"). A name that is no country, or a
place within one, matches nothing: this list knows countries only.

GeoNames keeps no editions of the list, so a lookup records when it was read and a
digest of what was read, which says whether the list has changed since.

GeoNames' data is licensed under a Creative Commons Attribution 4.0 License
(https://creativecommons.org/licenses/by/4.0/), as https://www.geonames.org/.
"""

from __future__ import annotations

import datetime
import hashlib
from typing import Callable, Dict, List, Optional, Tuple

from metasource.registries.base import (
    Answer,
    Edition,
    RegistryClient,
    RegistryRecord,
    RegistryUnavailable,
)

#: Each continent's code in the list, its name, and its own GeoNames id, as GeoNames'
#: readme gives them.
CONTINENTS: Dict[str, Tuple[str, str]] = {
    "AF": ("Africa", "6255146"),
    "AS": ("Asia", "6255147"),
    "EU": ("Europe", "6255148"),
    "NA": ("North America", "6255149"),
    "OC": ("Oceania", "6255151"),
    "SA": ("South America", "6255150"),
    "AN": ("Antarctica", "6255152"),
}

#: Long forms of a country's name the list writes otherwise, by the code it gives them.
ALSO_CALLED: Dict[str, str] = {
    "united states of america": "US",
    "uk": "GB",
    "czech republic": "CZ",
    "russian federation": "RU",
}


class GeoNames(RegistryClient):
    """GeoNames' country list."""

    name = "geonames"
    title = "GeoNames"
    answers = "Country name or ISO code → the country's GeoNames entry and its continent."
    parts = ("geonames_id", "name", "country_code", "continent", "continent_code")
    # GeoNames' URI for a place, as its linked data names it; its page is a link away.
    uri = "https://sws.geonames.org/{id}/"
    prefix = "geonames"

    COUNTRIES = "https://download.geonames.org/export/dump/countryInfo.txt"
    address = COUNTRIES

    def __init__(self, fetch=None, *, today: Optional[Callable[[], datetime.date]] = None):
        super().__init__(fetch)
        self._today = today or datetime.date.today
        self._read: Optional[Tuple[Edition, List[RegistryRecord], Dict[str, List[int]]]] = None

    def edition(self) -> Edition:
        return self._countries()[0]

    def look_up(self, query: str) -> Answer:
        _, records, index = self._countries()
        found = index.get(_spelled(query), [])
        return Answer(query, tuple(records[i] for i in found), "exact" if found else "none")

    def _countries(self) -> Tuple[Edition, List[RegistryRecord], Dict[str, List[int]]]:
        """The list, read once: its edition, a record per country, and each way a
        country can be named, to the countries it names."""
        if self._read is None:
            text = self._fetch(self.COUNTRIES, {})
            records = [record for line in text.splitlines()
                       if line and not line.startswith("#") and (record := _record(line))]
            if not records:
                raise RegistryUnavailable(f"{self.COUNTRIES} held no country")
            index: Dict[str, List[int]] = {}
            by_code = {record.parts["country_code"]: n for n, record in enumerate(records)}
            for n, record in enumerate(records):
                for name in (record.name, record.parts["country_code"], record.parts["iso3"]):
                    index.setdefault(_spelled(name), []).append(n)
            for name, code in ALSO_CALLED.items():
                if code in by_code:
                    index.setdefault(_spelled(name), []).append(by_code[code])
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
            asked = self._today().isoformat()
            self._read = (Edition(label=f"country list read {asked}", key=f"sha256:{digest}",
                                  issued=asked), records, index)
        return self._read


def _record(line: str) -> Optional[RegistryRecord]:
    """A line of the list as a record: the country, its codes, its continent."""
    cells = line.split("\t")
    if len(cells) < 17 or not cells[16].strip():
        return None
    code, iso3, country, continent, geonames_id = (
        cells[0], cells[1], cells[4], cells[8], cells[16].strip())
    continent_name, continent_id = CONTINENTS.get(continent, ("", ""))
    return RegistryRecord(
        id=geonames_id, name=country,
        parts={"geonames_id": geonames_id, "name": country, "country_code": code,
               "iso3": iso3, "continent": continent_name, "continent_code": continent},
        ids={"geonames_id": geonames_id, "name": geonames_id, "country_code": geonames_id,
             **({"continent": continent_id, "continent_code": continent_id}
                if continent_id else {})},
    )


def _spelled(name: str) -> str:
    """A name as two writings of it must share to match: case, spacing, hyphens and
    underscores aside, and a leading "the"."""
    words = " ".join(name.casefold().replace("_", " ").replace("-", " ").split())
    return words.removeprefix("the ")
