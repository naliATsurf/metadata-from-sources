"""Public registries: what the world says about a record's values.

A public registry knows what a deposit does not say, and can confirm what it does: the
entry a species name is, with its identifier, and the genus and family above it; the
entry a country is, and its continent. A standard declares a looked-up field with
``link_to`` or ``fill_from`` (:class:`Lookup`), naming one registry or several in the
order they are preferred, and a registry client answers it (:class:`RegistryClient`):
Catalogue of Life, NCBI Taxonomy, and GeoNames.

A lookup contacts a service outside the deposit, so the registries are asked only by
the stage after extraction, when it is run (:mod:`metasource.external_lookup`).
"""

from typing import Dict, Iterable, Optional, Type

from metasource.registries.base import (
    RANKS,
    Answer,
    Edition,
    Fetch,
    LinkedEntry,
    Lookup,
    RegistryClient,
    RegistryRecord,
    RegistryUnavailable,
    fetch_text,
    tiers_of,
)
from metasource.registries.catalogue_of_life import CatalogueOfLife
from metasource.registries.geonames import GeoNames
from metasource.registries.ncbi_taxonomy import NcbiTaxonomy

#: Every registry a standard's ``lookup`` can name, by that name.
REGISTRIES: Dict[str, Type[RegistryClient]] = {
    client.name: client for client in (CatalogueOfLife, NcbiTaxonomy, GeoNames)
}


def open_registries(fetch: Optional[Fetch] = None) -> Dict[str, RegistryClient]:
    """A client for every registry, for one run: each answers the run from one edition."""
    return {name: client(fetch) for name, client in REGISTRIES.items()}


def registry_title(name: str) -> str:
    """A registry's name as people write it; the name itself for one not registered."""
    client = REGISTRIES.get(name)
    return client.title if client is not None else name


def tiers_named(tiers: Iterable[Iterable[str]]) -> str:
    """Registries tier by tier, those sharing a tier joined by a plus, the tiers by
    ``else``: ``Catalogue of Life + NCBI Taxonomy, else …``."""
    return ", else ".join(" + ".join(registry_title(name) for name in tier) for tier in tiers)


def described(lookup: Lookup) -> str:
    """A lookup in words: ``looked up in Catalogue of Life``, or, for a field taking a
    part of another's entry, ``the genus of species, looked up in …``."""
    where = f"looked up in {tiers_named(lookup.tiers)}"
    return where if lookup.links else f"the {lookup.take} of {lookup.source}, {where}"


__all__ = [
    "Answer",
    "CatalogueOfLife",
    "Edition",
    "Fetch",
    "GeoNames",
    "LinkedEntry",
    "Lookup",
    "NcbiTaxonomy",
    "RANKS",
    "REGISTRIES",
    "RegistryClient",
    "RegistryRecord",
    "RegistryUnavailable",
    "described",
    "fetch_text",
    "open_registries",
    "tiers_named",
    "tiers_of",
    "registry_title",
]
