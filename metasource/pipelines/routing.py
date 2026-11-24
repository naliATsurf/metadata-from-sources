"""Stage: a resolved catalog → a field plan.

Routing decides *where* each schema field is answered: which tool, column or
document passage, or none. The plan also shows coverage — which fields this bundle
cannot answer.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from metasource.context import create_context
from metasource.pipelines.models import Judges
from metasource.router import FieldPlan, ResolvedBundle, route_fields
from metasource.standards import read_standard

#: The standard routed when none is named: the one written for the default bundle.
DEFAULT_STANDARD = "quickstart"


def route(
    resolved: ResolvedBundle,
    standard: str = DEFAULT_STANDARD,
    *,
    candidates: int = 5,
    judges: Optional[Judges] = None,
    documents: Optional[List[Path]] = None,
) -> FieldPlan:
    """Route every field of ``standard`` over a resolution.

    ``documents`` narrows which of the resolution's documents are *searched*, without
    resolving again. The two document choices answer different questions: the resolver's
    picks what described the columns, this picks what is read to answer the fields no
    column answers. A bundle carrying three variants of one README routes them as three
    rival sources unless one is named here.
    """
    read = read_standard(standard)
    judges = judges or Judges()
    searched = resolved.documents if documents is None else documents
    return route_fields(
        read,
        catalog=resolved.catalog,
        docs=[create_context(str(p), name=p.stem) for p in searched],
        k=candidates,
        tool_matcher=judges.tools,
        matcher=judges.columns,
        reader=judges.passages,
        repeating=read.repeating,
    )

