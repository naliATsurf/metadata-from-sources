"""Licence files: read for the fields that ask about the licence, and for nothing else.

A deposit often carries its licence as a file of its own: ``LICENSE``, ``License.txt``,
``COPYING``. It is long — a Creative Commons licence runs to 18 000 characters, a
passage of its own — and it says how the data may be reused, not what the data is: it
describes no column, and states no field but the licence. Read like any other document,
it cost routing a call for every group of fields, and catalog resolution's prose reader
calls for columns it never describes.

So a licence file is known by its name and read only where it can answer: routing reads
it for the fields that ask about the licence (:func:`asks_for_licence`), and catalog
resolution not at all. It stays one of the bundle's documents, listed and chosen like
any other, since for a licence field it is the source that states it.
"""

from __future__ import annotations

import re
from pathlib import PurePath
from typing import Any

#: The words a licence file's name is made of, one of them at least: ``LICENSE``,
#: ``Licence.md``, ``data-license.txt``, ``COPYING``.
_NAME_WORDS = frozenset({"license", "licence", "licenses", "licences", "copying"})

#: How a field asking about the licence says so, in its path or its description.
_ASKS = re.compile(r"licen[cs]", re.IGNORECASE)


def is_licence_file(name: str) -> bool:
    """Is ``name`` — a file's name or path, or the name a document's resource goes by —
    a licence file's? Any of its words, split on what is not a letter or a digit, is
    one of :data:`_NAME_WORDS`: ``data-license.txt`` is, ``licensing_study.pdf`` is not."""
    words = re.split(r"[^a-z0-9]+", PurePath(name).name.casefold())
    return any(word in _NAME_WORDS for word in words)


def asks_for_licence(field: Any) -> bool:
    """Does the field ask about the licence, by its path or its description?"""
    return bool(_ASKS.search(f"{field.path} {getattr(field, 'description', '') or ''}"))
