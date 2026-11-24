"""Presentation for a resolved :class:`~metasource.router.catalog.Catalog`.

Catalog resolution is evidence-bearing: each column carries not just a
meaning but *how* it was resolved, on what citation, and any conflicts, corroboration,
or losing alternatives surfaced along the way. This module renders that evidence for a
terminal — a per-column overview table, a conflicts/corroboration section, and a
one-line summary — kept separate from the frozen data types so the catalog stays free
of any presentation concern.

Builders return Rich renderables (`Table`, `Text`, lists of markup) a caller can place
anywhere; :func:`render_catalog` is the convenience that prints all three to a Console
(its own, or one you pass — inject a `Console(record=True)` to capture output).
"""

from __future__ import annotations

from collections import Counter
from typing import List, Optional

from rich import box
from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from metasource.router.catalog import Catalog

# How each confidence grade and resolution method reads in the overview.
_CONF_STYLE = {"high": "green", "medium": "yellow", "low": "red", "none": "dim"}

def catalog_overview(catalog: Catalog) -> Table:
    """The per-column table: resolved meaning, how sure, and its citation.

    Each column is headed by the catalog's own name for it, as the app's catalog view
    is. How it was resolved and the values' kind are left out to give the meaning room;
    the citation already says where it was found.
    """
    table = Table(
        title="Resolved catalog", box=box.SIMPLE_HEAVY, header_style="bold",
        title_justify="left", expand=True,
    )
    table.add_column("resource", style="dim", no_wrap=True)
    table.add_column("name", style="cyan bold", no_wrap=True)
    table.add_column("link_confidence", no_wrap=True)
    table.add_column("description", ratio=3)
    table.add_column("units", style="dim", ratio=1)
    table.add_column("link_evidence", style="dim", ratio=2)

    for c in catalog.columns:
        conf = f"[{_CONF_STYLE.get(c.link_confidence, 'white')}]{c.link_confidence}[/]"
        meaning = escape(c.description) if c.description else (
            "[yellow](contested)[/] " + escape(" or ".join(c.contested_claims))
            if c.contested_claims else "[dim](unresolved — abstained)[/]"
        )
        units = escape(c.units or "")
        if units and c.units_note:
            units += f" [dim]({c.units_note})[/]"
        # Escaped: a workbook's pieces are named by their sheet in brackets,
        # ``sites [legend]``, which Rich would read as markup and drop.
        table.add_row(escape(c.resource), escape(c.name), conf, meaning, units,
                      escape(c.link_evidence or "-"))
    return table


def catalog_conflicts(catalog: Catalog) -> Optional[List[str]]:
    """Rich-markup lines for every column with a conflict, corroboration, or an
    alternative — the multi-source picture. ``None`` when nothing is contested."""
    interesting = [
        c for c in catalog.columns if c.conflicts or c.corroborated_by or c.alternatives
    ]
    if not interesting:
        return None
    lines = ["[bold]Conflicts, corroboration, and alternatives[/]"]
    for c in interesting:
        lines.append(f"\n[cyan bold]{escape(f'{c.resource}.{c.name}')}[/] — "
                     f"{escape(c.description or '(unresolved)')}")
        for msg in c.conflicts:
            lines.append(f"  [red]✗ conflicts:[/] {escape(msg)}")
        if c.link_unconfirmed:
            lines.append(f"  [yellow]? unconfirmed:[/] {escape(c.link_unconfirmed)}")
        for cite in c.corroborated_by:
            lines.append(f"  [green]✓ corroborated_by:[/] {escape(cite)}")
        for alt in c.alternatives:
            desc = alt.get("description") or alt.get("units") or "?"
            claim = escape(f"{desc} — {alt.get('evidence')}")
            lines.append(
                f"  [dim]· alternatives (method={alt.get('method')}, "
                f"confidence={alt.get('confidence')}): {claim}[/]"
            )
    return lines


def catalog_summary(catalog: Catalog) -> Text:
    """The one-line tally: resolved count, methods used, confidence distribution."""
    methods = Counter(c.link_method for c in catalog.columns)
    confs = Counter(c.link_confidence for c in catalog.columns)
    resolved = sum(1 for c in catalog.columns if c.resolved)
    return Text.from_markup(
        f"[bold]{resolved}/{len(catalog.columns)}[/] columns resolved   "
        f"link_method={dict(methods)}   link_confidence={dict(confs)}"
    )


def render_catalog(catalog: Catalog, console: Optional[Console] = None) -> None:
    """Print the overview, the conflicts section (if any), and the summary.

    Uses ``console`` if given (pass a ``Console(record=True)`` to capture the output),
    otherwise creates one.
    """
    console = console or Console()
    console.print(catalog_overview(catalog))
    conflicts = catalog_conflicts(catalog)
    if conflicts:
        console.print("")
        for line in conflicts:
            console.print(line)
    console.print("")
    console.print(catalog_summary(catalog))
