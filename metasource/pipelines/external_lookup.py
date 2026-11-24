"""Stage: a metadata record → what public registries say about it.

The one stage that contacts a service outside the deposit, so a pipeline runs it only
when asked to (``external_lookup.run`` in a profile). It reads no file and calls no
model but one: each registry is a client with a fixed query, answering from one edition
for the whole run, and the term chooser, when it is on, decides which ontology term a
value means (:mod:`metasource.external_lookup`).
"""

from __future__ import annotations

from typing import Optional

from metasource.extract import MetadataRecord
from metasource.external_lookup import ExternalLookups, look_up_record
from metasource.external_lookup.terms import TermChooser
from metasource.registries import Fetch, open_registries
from metasource.vocabularies import Ols


def look_up(
    record: MetadataRecord, standard: Optional[str] = None, *, fetch: Optional[Fetch] = None,
    chooser: Optional[TermChooser] = None,
) -> ExternalLookups:
    """Ask the registries ``record``'s standard names about the fields it looks up, and
    OLS about the values it links to vocabularies.

    ``standard`` is the record's own unless given. ``fetch`` reaches the registries and
    OLS — the network, unless a caller hands over saved replies. ``chooser`` decides which
    term a value means when none is written as it is
    (:func:`~metasource.pipelines.models.build_term_chooser`); without one, only exact
    matches are linked.
    """
    return look_up_record(record, open_registries(fetch), standard,
                          ols=Ols(fetch), chooser=chooser)
