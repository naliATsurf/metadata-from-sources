"""What a registry lookup is: the declaration, the client, and what comes back.

A standard declares a looked-up field with a :class:`Lookup`: the registries, in the
order they are preferred, the field whose value is the query, and the part of a record
the field takes. A :class:`RegistryClient` asks its registry that query — a fixed
request, no model — and answers from one :class:`Edition` of the registry, which it
names, since a registry changes: checking a lookup again means asking that edition
again, or, for a registry that keeps no editions, knowing when it was asked.

What a query found is an :class:`Answer`: no record, one, or several. A name that
matches several records is never resolved to one of them, here or downstream. A value
linked to an entry keeps a :class:`LinkedEntry`: enough to find the entry again when the
registry moves its pages, and to tell which entry was meant when it later splits it.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, ClassVar, Dict, Mapping, Optional, Tuple

from metasource.old_saved_files import upgrade_linked_entry

#: How long one request to a registry may take before the lookup is given up.
TIMEOUT_SECONDS = 20

#: The taxonomic ranks a lookup in a taxonomic registry can take, highest first.
RANKS = ("kingdom", "phylum", "class", "order", "family", "genus")


@dataclass(frozen=True)
class Lookup:
    """A field looked up in registries, as a standard declares it. Either the field's own
    value is looked up — linked to the entry it names::

        species:
          lookup: true                     # in the registries its group or the standard names
        species:
          lookup:
            registry: [[catalogue_of_life, ncbi_taxonomy], another]

    or the field takes a part of the entry another field's value was linked to, asked in
    that field's registries::

        genus:
          lookup: {from: species, take: genus}

    ``registry`` is the tiers the registries are asked in, in order; a tier is one
    registry, or several that share the same order. Each value is asked of every
    registry of the first tier, and of the next tier's only when none of the first
    holds a record giving what is wanted, or could be asked. ``catalogue_of_life``
    alone is one tier of one, and ``[catalogue_of_life, ncbi_taxonomy]`` two tiers of one.
    """

    #: The tiers the registries are asked in, each the clients' names
    #: (:data:`~metasource.registries.REGISTRIES`) that share its order.
    tiers: Tuple[Tuple[str, ...], ...]
    #: The field whose value is linked, for a field taking a part of its entry; ``from``
    #: in the file. Empty for a field whose own value is linked.
    source: str = ""
    #: The part of the entry the field takes; empty for a field whose own value is linked.
    take: str = ""

    @property
    def links(self) -> bool:
        """Whether the field's own value is looked up, rather than a part of another's."""
        return not self.source

    @property
    def registries(self) -> Tuple[str, ...]:
        """Every registry, tier by tier."""
        return tuple(name for tier in self.tiers for name in tier)

    @property
    def registry(self) -> str:
        """The first registry of the first tier."""
        return self.tiers[0][0]


def tiers_of(named: Any) -> Tuple[Tuple[str, ...], ...]:
    """``registry`` as written — a name, a list of tiers, a tier a name or a list of
    names — as tiers."""
    tiers = [named] if isinstance(named, str) else list(named or [])
    return tuple(
        (str(tier),) if isinstance(tier, str) else tuple(str(name) for name in tier)
        for tier in tiers
    )


@dataclass(frozen=True)
class Edition:
    """The edition of a registry a lookup was answered from."""

    label: str          # what people call it: ``COL26.10``
    key: str            # what the registry's API calls it, to ask it again
    issued: str = ""    # its date
    doi: str = ""

    def to_dict(self) -> Dict[str, str]:
        return {"label": self.label, "key": self.key, "issued": self.issued, "doi": self.doi}


@dataclass(frozen=True)
class RegistryRecord:
    """One record a registry holds for a query, and the parts a lookup can take of it."""

    id: str
    name: str
    status: str = ""                                   # the registry's: accepted, synonym
    parts: Dict[str, str] = field(default_factory=dict)
    #: The registry's id of each part that is an entry of its own: a genus's taxon, not
    #: the species'. The record's own id for its name.
    ids: Dict[str, str] = field(default_factory=dict)
    #: The name the registry accepts, for a record that is a synonym of it.
    accepted: str = ""
    #: Who named each part that is an entry of its own, and when, where the registry
    #: says: ``Lilljeborg, 1852``. Two names spelled alike are told apart by it.
    authorship: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "status": self.status,
                "accepted": self.accepted, "parts": dict(self.parts), "ids": dict(self.ids),
                "authorship": dict(self.authorship)}


@dataclass(frozen=True)
class LinkedEntry:
    """The registry entry a value is linked to, as a record keeps it.

    A registry moves its pages, and splits, merges and renames its entries. So beside the
    id the entry is kept by its persistent URI and its CURIE, which outlive a page; and by
    what it was when it was linked — its name with who named it, its status, and the
    release it was found in with the entry as that release holds it — so the entry meant
    can still be told after the registry has changed it.
    """

    registry: str                # as people write it: Catalogue of Life
    id: str                      # the registry's own: 3WS6G
    curie: str                   # the id with the registry's prefix: col:3WS6G
    uri: str                     # where the entry is, persistently
    name: str                    # as the registry writes it
    authorship: str = ""         # who named it, and when: Lilljeborg, 1852
    status: str = ""             # the registry's: accepted, synonym
    #: The release it was found in, and the release's DOI; empty for a registry that
    #: keeps no releases, whose entry is as it stood on ``looked_up``.
    release: str = ""
    release_doi: str = ""
    #: The entry as that release holds it, for a registry that keeps each release.
    frozen: str = ""
    looked_up: str = ""          # the day it was looked up: 2026-10-28

    def __str__(self) -> str:
        """Its CURIE, ``col:3WS6G``, else its link."""
        return self.curie or self.uri

    def to_dict(self) -> Dict[str, str]:
        return {"registry": self.registry, "id": self.id, "curie": self.curie,
                "uri": self.uri, "name": self.name, "authorship": self.authorship,
                "status": self.status, "release": self.release,
                "release_doi": self.release_doi, "frozen": self.frozen,
                "looked_up": self.looked_up}

    @classmethod
    def from_dict(cls, data: Any) -> "LinkedEntry":
        """An entry read back; one an older version saved, in the current shape
        (:func:`~metasource.old_saved_files.upgrade_linked_entry`)."""
        data = upgrade_linked_entry(data)
        return cls(**{key: str(data.get(key) or "") for key in (
            "registry", "id", "curie", "uri", "name", "authorship", "status", "release",
            "release_doi", "frozen", "looked_up")})


@dataclass(frozen=True)
class Answer:
    """What a registry holds for one query."""

    query: str
    records: Tuple[RegistryRecord, ...] = ()
    #: The registry's own word for how the query matched, as it gave it.
    match: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"query": self.query, "match": self.match,
                "records": [record.to_dict() for record in self.records]}


class RegistryUnavailable(Exception):
    """The registry could not be asked: no network, a timeout, or a reply that is not
    an answer."""


#: How a client reaches its registry: a URL and its query parameters, to the reply's
#: text, which the client parses — JSON from one registry, XML from another.
Fetch = Callable[[str, Mapping[str, str]], str]


def fetch_text(url: str, params: Mapping[str, str], *, timeout: float = TIMEOUT_SECONDS) -> str:
    """GET ``url`` with ``params`` and return the reply's text, or raise
    :class:`RegistryUnavailable` saying why not."""
    address = f"{url}?{urllib.parse.urlencode(params, doseq=True)}" if params else url
    request = urllib.request.Request(address, headers={"User-Agent": "metasource"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return reply.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        raise RegistryUnavailable(f"{url} replied {error.code} {error.reason}") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise RegistryUnavailable(f"{url} could not be reached: {reason}") from error
    except UnicodeDecodeError as error:
        raise RegistryUnavailable(f"{url} replied with something that is not text") from error


def parse_json(text: str, url: str) -> Any:
    """A reply's JSON, or :class:`RegistryUnavailable` when it is not JSON."""
    try:
        return json.loads(text)
    except ValueError as error:
        raise RegistryUnavailable(f"{url} replied with something that is not JSON") from error


class RegistryClient(ABC):
    """One registry, asked one fixed query.

    ``fetch`` is the only way out to the registry, so a test hands the client saved
    replies instead of the network.
    """

    #: The name a standard's ``lookup`` names the registry by.
    name: ClassVar[str]
    #: The registry's name as people write it.
    title: ClassVar[str]
    #: What it answers, in a sentence: from what a query is, to what a record gives.
    answers: ClassVar[str]
    #: Where it is asked: the address its queries go to.
    address: ClassVar[str]
    #: The parts of a record a lookup can take.
    parts: ClassVar[Tuple[str, ...]]
    #: An entry's persistent URI, given its id: ``…/taxon/{id}``.
    uri: ClassVar[str]
    #: The prefix an entry's id takes in a CURIE, as identifier resolvers write it.
    prefix: ClassVar[str]
    #: Whether the registry publishes releases, each kept as it was.
    releases: ClassVar[bool] = False
    #: An entry as one release holds it, given the release's key and the id; empty for
    #: a registry that keeps no releases.
    frozen: ClassVar[str] = ""

    def __init__(self, fetch: Optional[Fetch] = None):
        self._fetch = fetch or fetch_text

    @abstractmethod
    def edition(self) -> Edition:
        """The edition every query of this client is answered from."""

    @abstractmethod
    def look_up(self, query: str) -> Answer:
        """The records the registry holds for ``query``, from :meth:`edition`."""

    @classmethod
    def link(cls, identifier: str) -> str:
        """The entry with this id, as its persistent URI."""
        return cls.uri.format(id=identifier)

    @classmethod
    def linked(cls, identifier: str, name: str, edition: Edition, *, authorship: str = "",
               status: str = "", looked_up: str = "") -> LinkedEntry:
        """The entry with this id, found in ``edition`` on the day ``looked_up``, as a
        record keeps it."""
        released = cls.releases
        return LinkedEntry(
            registry=cls.title, id=identifier, curie=f"{cls.prefix}:{identifier}",
            uri=cls.link(identifier), name=name, authorship=authorship, status=status,
            release=edition.label if released else "",
            release_doi=edition.doi if released else "",
            frozen=cls.frozen.format(release=edition.key, id=identifier)
            if released and cls.frozen else "",
            looked_up=looked_up,
        )
