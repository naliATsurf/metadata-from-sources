"""Tools for document contexts.

One tool, and it exists so that a *quotation* is evidence of the same kind as a
computation. Every other value in a record is produced by a tool call and lands in
the evidence ledger (:mod:`metasource.provenance`) with the arguments that produced
it; a sentence quoted from a README would otherwise arrive as a string the router
happened to be carrying, citable but not re-readable.

:func:`read_span` closes that gap. The router's citation is ``resource#start-end``;
reading that span back through the tool boundary records the file, the offsets and
the text, so the quote can be re-read from the file exactly as a row count can be
recomputed from the table.
"""

from metasource.context.text_context import TextContext
from metasource.tools.base import context_tool


@context_tool(requires=TextContext)
def read_span(ctx: TextContext, resource: str, start: int, end: int) -> str:
    """Read the characters ``[start, end)`` of a document, exactly as they are stored.

    This is the other end of a ``resource#start-end`` citation: the offsets are
    character offsets into the document's full text (for a PDF, the text it converts
    to), which is what the router's citations are made of.
    """
    text = ctx.read_text(resource)
    if start < 0 or end > len(text) or start >= end:
        raise ValueError(
            f"{resource}#{start}-{end} is not a span of this document, which is "
            f"{len(text)} characters long."
        )
    return text[start:end]
