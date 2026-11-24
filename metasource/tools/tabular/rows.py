"""Reading one row of a table by its key: the other end of a data dictionary's citation.

Catalog resolution cites what a data dictionary says of a column by the dictionary's row
for it — ``codebook row 'dev_time'``, the row whose key is the column's name. A value
read in that description (a trait's unit, from the trait column's) is evidence only if
the row can be read again, so :func:`read_row` reads it back through the tool boundary,
which records the table, the key and the row: the counterpart of
:func:`~metasource.tools.text.read_span` for a quote cited by its offsets.
"""

from typing import Any, Dict

from metasource.context.base_context import TabularContext
from metasource.tools.base import context_tool
from metasource.tools.tabular.profiling import _plain


@context_tool(requires=TabularContext)
def read_row(ctx: TabularContext, resource: str, key: str) -> Dict[str, Any]:
    """Read the row of ``resource`` whose key is ``key``: each of its cells by column,
    an empty cell left out.

    The key is in the first column holding it, as catalog resolution found the
    dictionary's key column — the column whose values are the names it describes — and
    the first row holding it there; the space around a cell is not part of it.
    """
    frame = ctx.read_resource(resource)
    wanted = key.strip()
    for column in frame.columns:
        cells = frame[column].astype(str).str.strip()
        hits = cells.index[cells == wanted]
        if len(hits):
            row = frame.loc[hits[0]]
            return {str(name): _plain(value) for name, value in row.items()
                    if _plain(value) is not None and str(value).strip()}
    raise ValueError(f"{resource} has no row whose key is {key!r}.")
