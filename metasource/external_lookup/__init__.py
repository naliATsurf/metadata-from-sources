"""External lookup: a record's values, asked of public registries.

The stage after extraction::

    resolve  →  route  →  extract  →  external lookup

Routing and extraction say what a deposit's files say. A registry says what the world
says about it: the entry a species name is, with its identifier, and the ranks above
it. So the registries are asked about the record once it is made, and what they said
is kept apart from it:

=================================================  ==========================================
:mod:`~metasource.external_lookup.lookups`         ask the registries, each query once, in
                                                   tiers, and record each answer as evidence
:mod:`~metasource.external_lookup.stage`           link each value looked up to its entry;
                                                   fill, or check, the fields taking a part
:mod:`~metasource.external_lookup.result`          the artifact: what the registries said,
                                                   field by field
:mod:`~metasource.external_lookup.final`           the final record: the extracted record with
                                                   what the registries added
=================================================  ==========================================

It is the one stage that contacts a service outside the deposit, so it runs only when
asked to. It reads no file, and calls no model but the term chooser, when it is on, so
it reruns on its own — a registry's new release, or one that was out of reach — without
reading the deposit again.
"""

from metasource.external_lookup.final import final_record
from metasource.external_lookup.lookups import LOOK_UP, Lookups
from metasource.external_lookup.result import (
    ADDED,
    DIFFERS,
    LINKED,
    NOT_FOUND,
    NOT_MADE,
    OUTCOMES,
    CONFIRMED,
    SEVERAL,
    ExternalLookups,
    LookedUpField,
)
from metasource.external_lookup.stage import look_up_record

__all__ = [
    "ADDED",
    "DIFFERS",
    "ExternalLookups",
    "LINKED",
    "LOOK_UP",
    "LookedUpField",
    "Lookups",
    "NOT_FOUND",
    "NOT_MADE",
    "OUTCOMES",
    "CONFIRMED",
    "SEVERAL",
    "final_record",
    "look_up_record",
]
