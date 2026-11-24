"""OLS's replies, saved, for tests that must not reach the network.

``tests/fixtures/ols`` holds what OLS replied in October 2026 to the client's own
requests (:class:`metasource.vocabularies.Ols`), trimmed to the fields it reads: each
ontology's release, and the lexical and dense searches for a few habitats in ENVO —
within its biomes and not — and a few units in UO. ``replies.json`` maps each request,
as its address and parameters, to the file holding the reply.
"""

import json
from pathlib import Path
from typing import List, Mapping, Optional, Tuple

from metasource.registries import RegistryUnavailable

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "ols"


def _key(url: str, params: Mapping[str, str]) -> str:
    return url + "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))


def saved_ols(asked: Optional[List[Tuple[str, dict]]] = None):
    """A ``fetch`` answering from the saved replies, noting each request in ``asked``."""
    replies = json.loads((FIXTURES / "replies.json").read_text())

    def fetch(url: str, params: Mapping[str, str]) -> str:
        if asked is not None:
            asked.append((url, dict(params)))
        saved = replies.get(_key(url, params))
        if saved is None:
            raise AssertionError(f"no saved reply for {url} {dict(params)}")
        return (FIXTURES / saved["file"]).read_text()

    return fetch


def unreachable_ols(asked: Optional[List[Tuple[str, dict]]] = None):
    """A ``fetch`` for a run with no network."""

    def fetch(url: str, params: Mapping[str, str]) -> str:
        if asked is not None:
            asked.append((url, dict(params)))
        raise RegistryUnavailable(f"{url} could not be reached: no network")

    return fetch
