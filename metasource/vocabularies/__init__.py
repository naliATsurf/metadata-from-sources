"""Vocabularies: a field's values, linked to the ontology terms they name.

A standard declares the ontologies its values can be linked to (``vocabularies``), and
a field links to one with ``link_to: {vocabulary, under}`` (:class:`VocabularyLink`).
A value is searched for in OLS (:class:`Ols`): lexical and dense search, within the
branch the field's values fall under. Which candidate the value means — a label or
synonym written alike, or the one a model chooses — is decided by the external lookup
(:mod:`metasource.external_lookup`), which asks OLS only when it is run.
"""

from metasource.vocabularies.base import OBO_PURL, Term, TermSearch, VocabularyLink, iri_of
from metasource.vocabularies.ols import Ols

__all__ = ["OBO_PURL", "Ols", "Term", "TermSearch", "VocabularyLink", "iri_of"]
