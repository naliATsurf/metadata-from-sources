"""What linking a value to an ontology term is: the declaration, and what a search found.

A standard declares a field linked to a vocabulary with ``link_to: {vocabulary, under}``
(:class:`VocabularyLink`): the ontology, by the name the standard gives it and its id in
the service that searches it, and the term whose branch a value must fall under. A
search for a value finds candidate terms (:class:`Term`), each with how it was found;
which one, if any, the value means is decided after (:mod:`metasource.external_lookup`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

#: Where an OBO ontology's terms live: ``ENVO:00000428`` is ``…/obo/ENVO_00000428``.
OBO_PURL = "http://purl.obolibrary.org/obo/"


def iri_of(curie: str) -> str:
    """A term's IRI from its id: an IRI as it is, an OBO id as its PURL."""
    if "://" in curie:
        return curie
    prefix, _, local = curie.partition(":")
    return f"{OBO_PURL}{prefix}_{local}" if local else curie


@dataclass(frozen=True)
class VocabularyLink:
    """A field's values linked to an ontology's terms.

    A standard declares it as ``link_to: {vocabulary: ENVO, under: ENVO:00000428}``.
    """

    name: str            # the vocabulary, as the standard names it: ENVO
    ontology: str        # its id in the service that searches it: envo
    under: str = ""      # the id of the term every value's term must fall under


@dataclass(frozen=True)
class Term:
    """A term a search found for a value, and how it found it."""

    iri: str
    curie: str
    label: str
    synonyms: Tuple[str, ...] = ()
    definition: str = ""
    #: The dense search's similarity of the term to the value, when it found the term.
    score: Optional[float] = None
    #: The searches that found it: ``lexical``, ``dense``.
    found_by: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {"iri": self.iri, "curie": self.curie, "label": self.label,
                "synonyms": list(self.synonyms), "definition": self.definition,
                "score": self.score, "found_by": list(self.found_by)}


@dataclass(frozen=True)
class TermSearch:
    """The terms found for one value, best first, and any search that could not be made."""

    query: str
    ontology: str
    under: str = ""
    terms: Tuple[Term, ...] = ()
    #: A search that failed while another answered: ``lexical search: … replied 500``.
    problems: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {"query": self.query, "ontology": self.ontology, "under": self.under,
                "terms": [term.to_dict() for term in self.terms],
                "problems": list(self.problems)}
