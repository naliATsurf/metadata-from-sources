"""OLS, the Ontology Lookup Service: a value, to the ontology terms it could name.

Asked through EMBL-EBI's public API (``www.ebi.ac.uk/ols4``), which needs no account.
Two searches are made for each value, since each finds what the other misses:

- **lexical** (``/api/search``), over the terms' labels and synonyms: fast and exact on
  names, but it fails on symbols such as ``°C``;
- **dense** (``/api/v2/ontologies/{id}/classes/llm_search``), by the meaning of the
  wording, with the one embedding model OLS runs on a query: it finds "freshwater river
  biome" for "freshwater river", and ranks wrong terms close behind right ones, so its
  score is a rank, not a decision.

Both keep to the terms the ontology defines — not those it imports — and to the branch a
field's values must fall under; obsolete terms are left out. A search that fails is
said, and the other's terms are still the answer; both failing, OLS could not be asked.

Each ontology's release is recorded as the edition a term was found in: checking a
link again means searching that release again.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from metasource.registries.base import Edition, Fetch, RegistryUnavailable, fetch_text, parse_json
from metasource.vocabularies.base import Term, TermSearch, iri_of

#: How long one search may take before it is given up: the dense search is slow at times.
TIMEOUT_SECONDS = 60


class Ols:
    """OLS's lexical and dense searches, in one ontology at a time."""

    title = "OLS"
    API = "https://www.ebi.ac.uk/ols4/api"
    #: The embedding model OLS embeds a query with: the only one listed that can.
    MODEL = "llama-embed-nemotron-8b_pca512"
    #: How many terms each search returns; the dense one more, to fill a narrow branch.
    LEXICAL_ROWS, DENSE_SIZE = 10, 20
    #: How many candidates a value keeps.
    KEPT = 10

    def __init__(self, fetch: Optional[Fetch] = None):
        self._fetch = fetch or (lambda url, params: fetch_text(url, params,
                                                               timeout=TIMEOUT_SECONDS))
        self._editions: Dict[str, Edition] = {}

    def edition(self, ontology: str) -> Edition:
        """The release of ``ontology`` OLS serves: its version, and its release's IRI."""
        if ontology not in self._editions:
            url = f"{self.API}/ontologies/{ontology}"
            data = parse_json(self._fetch(url, {}), url)
            config = data.get("config") if isinstance(data, dict) else None
            if not isinstance(config, dict) or not config.get("version"):
                raise RegistryUnavailable(f"{self.title} did not say which release of "
                                          f"{ontology} it serves")
            self._editions[ontology] = Edition(
                label=f"{config.get('preferredPrefix') or ontology.upper()} {config['version']}",
                key=str(config.get("versionIri") or config["version"]),
                issued=str(data.get("loaded") or "")[:10],
            )
        return self._editions[ontology]

    def search(self, ontology: str, query: str, under: str = "") -> TermSearch:
        """The terms of ``ontology`` that ``query`` could name, under ``under`` when
        given, best first.

        :raises ~metasource.registries.RegistryUnavailable: if neither search could be
            made.
        """
        self.edition(ontology)
        found: Dict[str, Dict[str, Any]] = {}
        problems: List[str] = []
        for name, search in (("lexical", self._lexical), ("dense", self._dense)):
            try:
                for rank, term in enumerate(search(ontology, query, under)):
                    entry = found.setdefault(term.iri, {"term": term, "by": [], "rank": rank})
                    entry["by"].append(name)
                    if term.score is not None:
                        entry["term"] = term
            except RegistryUnavailable as error:
                problems.append(f"{name} search: {error}")
        if len(problems) == 2:
            raise RegistryUnavailable("; ".join(problems))
        # The dense search's order first, by score; a term only the lexical search found
        # after, in its order.
        ordered = sorted(found.values(), key=lambda e: (e["term"].score is None,
                                                       -(e["term"].score or 0), e["rank"]))
        terms = tuple(
            Term(**{**entry["term"].to_dict(), "synonyms": entry["term"].synonyms,
                    "found_by": tuple(entry["by"])})
            for entry in ordered[: self.KEPT]
        )
        return TermSearch(query, ontology, under, terms, tuple(problems))

    def _lexical(self, ontology: str, query: str, under: str) -> List[Term]:
        url = f"{self.API}/search"
        params: Dict[str, Any] = {
            "q": query, "ontology": ontology, "type": "class", "local": "true",
            "rows": str(self.LEXICAL_ROWS), "queryFields": "label,synonym",
            "fieldList": "iri,label,obo_id,synonym,description",
        }
        if under:
            params["allChildrenOf"] = iri_of(under)
        data = parse_json(self._fetch(url, params), url)
        try:
            docs = data["response"]["docs"]
        except (KeyError, TypeError) as error:
            raise RegistryUnavailable(f"{url} replied with no results") from error
        return [
            Term(iri=str(doc["iri"]), curie=str(doc.get("obo_id") or doc["iri"]),
                 label=str(doc.get("label") or ""), synonyms=_texts(doc.get("synonym")),
                 definition=" ".join(_texts(doc.get("description"))))
            for doc in docs if doc.get("iri")
        ]

    def _dense(self, ontology: str, query: str, under: str) -> List[Term]:
        url = f"{self.API}/v2/ontologies/{ontology}/classes/llm_search"
        data = parse_json(self._fetch(url, {
            "q": query, "model": self.MODEL, "size": str(self.DENSE_SIZE),
            "isDefiningOntology": "true",
        }), url)
        if not isinstance(data, dict) or not isinstance(data.get("elements"), list):
            raise RegistryUnavailable(f"{url} replied with no results")
        root = iri_of(under) if under else ""
        return [
            Term(iri=str(element["iri"]), curie=str(element.get("curie") or element["iri"]),
                 label=_first(element.get("label")), synonyms=_texts(element.get("synonym")),
                 definition=" ".join(_texts(element.get("definition"))),
                 score=float(element["score"]) if element.get("score") is not None else None)
            for element in data["elements"]
            if element.get("iri") and not element.get("isObsolete")
            and (not root or element["iri"] == root
                 or root in (element.get("hierarchicalAncestor") or []))
        ]


def _texts(value: Any) -> tuple:
    """A reply's text, or list of texts, as a tuple of texts; a definition given as an
    object, by its value."""
    items = value if isinstance(value, list) else [value] if value else []
    return tuple(str(item.get("value") if isinstance(item, dict) else item)
                 for item in items if item)


def _first(value: Any) -> str:
    texts = _texts(value)
    return texts[0] if texts else ""

