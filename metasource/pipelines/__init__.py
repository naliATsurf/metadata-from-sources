"""Pipelines: how the layers are put together, and nothing else.

A layer (:mod:`metasource.router`, :mod:`metasource.tools`) owns an
algorithm. A pipeline module here owns an *order*: which stage runs, on what, with which
model-backed roles, producing which artifact. That split is the rule this package lives
by — anything here that starts deciding rather than composing belongs in a layer.

Each stage is importable on its own, so a caller can run part of a path:

============================================  ===========================================
:mod:`~metasource.pipelines.catalog`          bundle files → a resolved catalog
:mod:`~metasource.pipelines.routing`          catalog → field plan
:mod:`~metasource.pipelines.extraction`       field plan → metadata record
:mod:`~metasource.pipelines.external_lookup`  metadata record → what registries say of it
:mod:`~metasource.pipelines.field_driven`     the whole field-driven path, composed
:mod:`~metasource.pipelines.batch`            the whole path on every deposit in a folder
:mod:`~metasource.pipelines.models`           the model-backed roles a stage runs with
============================================  ===========================================

The command-line surface over these lives in :mod:`metasource.cli`, and ships with the library:
the scripts in ``examples/`` are thin wrappers around it, not the place the pipeline is
assembled.
"""

from metasource.pipelines.catalog import DEFAULT_BUNDLE, resolve, resolve_directory
from metasource.pipelines.external_lookup import look_up
from metasource.pipelines.extraction import extract
from metasource.pipelines.field_driven import FieldDrivenRun, run
from metasource.pipelines.models import (
    Arbitration,
    Judges,
    Readers,
    TermChoosing,
    build_arbiter,
    build_judges,
    build_readers,
    build_term_chooser,
    invoker,
)
from metasource.pipelines.routing import DEFAULT_STANDARD, route

__all__ = [
    "DEFAULT_BUNDLE",
    "DEFAULT_STANDARD",
    "FieldDrivenRun",
    "Arbitration",
    "Judges",
    "Readers",
    "TermChoosing",
    "build_arbiter",
    "build_judges",
    "build_readers",
    "build_term_chooser",
    "extract",
    "invoker",
    "look_up",
    "resolve",
    "resolve_directory",
    "route",
    "run",
]
