"""Stage: a field plan and its bundle → a metadata record.

Extraction reads only what routing named, so this stage takes both halves of what
routing produced: the plan, and the resolution the plan was routed over. It decides
nothing of its own — which is the rule this package lives by. A value stated in prose
was read by the router's passage reader; the one model extraction may run settles the
values code could not (:func:`~metasource.pipelines.models.build_arbiter`).
"""

from __future__ import annotations

from typing import Optional

from metasource.extract import Arbiter, MetadataRecord, extract_fields
from metasource.pipelines.routing import DEFAULT_STANDARD
from metasource.router import FieldPlan, ResolvedBundle


def extract(
    field_plan: FieldPlan,
    resolved: ResolvedBundle,
    standard: str = DEFAULT_STANDARD,
    *,
    arbiter: Optional[Arbiter] = None,
) -> MetadataRecord:
    """Extract ``standard``'s fields from ``resolved``, as ``field_plan`` routed them.

    ``arbiter`` settles sources that disagree; without it, by assurance in code, which
    leaves equally backed values in conflict.

    :raises ~metasource.extract.FilesChanged: if a file ``resolved`` was made from has
        changed since.
    :raises ~metasource.extract.UnjudgedRouting: if the plan was routed without judges.
    :raises ~metasource.extract.PlanWithoutValues: if the plan was routed before the
        passage reader read values.
    """
    return extract_fields(field_plan, resolved, standard, arbiter=arbiter)
