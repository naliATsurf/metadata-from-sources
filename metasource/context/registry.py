"""
Shared context type registry and helper utilities.

A file's context type comes from its extension, except a ``.txt`` file's, which comes
from its content too: delimited columns are a table, anything else a document
(:func:`metasource.context.delimited_text.looks_like_table`).
"""

from pathlib import Path

from metasource.context.base_context import ContextType
from metasource.context.delimited_text import looks_like_table


EXTENSION_MAP = {
    ".csv": ContextType.SINGLE_CSV,
    ".tsv": ContextType.SINGLE_CSV,
    ".txt": ContextType.TEXT,
    ".md": ContextType.TEXT,
    ".markdown": ContextType.TEXT,
    ".rst": ContextType.TEXT,
    ".pdf": ContextType.TEXT,
    ".sqlite": ContextType.SQLITE,
    ".sqlite3": ContextType.SQLITE,
    ".db": ContextType.SQLITE,
}


def detect_type_from_extension(path: str) -> ContextType:
    """Detect context type from file extension."""
    ext = Path(path).suffix.lower()
    return EXTENSION_MAP.get(ext, ContextType.UNKNOWN)


#: Extensions whose files may be a table or a document, told apart by their content.
_TABLE_OR_DOCUMENT = (".txt",)


def detect_type(path: str) -> ContextType:
    """The context type of the file at ``path``: from its extension, and for a ``.txt``
    file from its content too — a table of delimited columns reads as one."""
    context_type = detect_type_from_extension(path)
    if (
        Path(path).suffix.lower() in _TABLE_OR_DOCUMENT
        and Path(path).is_file()
        and looks_like_table(path)
    ):
        return ContextType.SINGLE_CSV
    return context_type


def is_table(path: str) -> bool:
    """Is the file at ``path`` read as a table: a ``.csv`` or ``.tsv`` file, or a ``.txt``
    file of delimited columns?"""
    return is_csv_type(detect_type(path))


def is_csv_type(context_type: ContextType) -> bool:
    """Return True if a context type is a CSV variant."""
    return context_type in {ContextType.SINGLE_CSV, ContextType.MULTI_CSV}


def is_text_type(context_type: ContextType) -> bool:
    """Return True if a context type is text-based."""
    return context_type == ContextType.TEXT
