"""Text files: whether one is a table of delimited columns, and the encoding it is in.

A table is not always a ``.csv`` file. Deposits keep tables in ``.txt`` and ``.tsv``
files too, separated by tabs, commas, semicolons, or — as R's ``write.table`` writes
them — single spaces with quoted text. And a text file is not always UTF-8: one saved
on Windows has its ``°`` as one byte. The table reader and the document reader both
need these answers, so they are here, and need nothing but the standard library.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Optional, Tuple, Union

#: Tried in this order; the first that splits every line alike is the file's.
DELIMITERS = ("\t", ",", ";", "|", " ")

#: How much of a file is read to tell a table from prose.
SAMPLE_BYTES = 64 * 1024

#: How many of its first lines a table must split alike: a header and enough rows that
#: prose does not split alike by chance.
_LINES = 20
_FEWEST_LINES = 3


def decode(raw: bytes, encoding: str = "utf-8") -> Tuple[str, str]:
    """``raw`` as text, and the encoding it was read in.

    ``encoding`` first, then Windows' Western encoding, which most text files that are not
    UTF-8 are in (a ``°`` saved as one byte), then Latin-1, which reads any byte: a file
    is never refused for its encoding, at worst a character in it is wrong. Line ends are
    read as text mode reads them: ``\\r\\n`` and ``\\r`` become ``\\n``.
    """
    for candidate in (encoding, "cp1252"):
        try:
            return re.sub(r"\r\n?", "\n", raw.decode(candidate)), candidate
        except UnicodeDecodeError:
            pass
    return re.sub(r"\r\n?", "\n", raw.decode("latin-1")), "latin-1"


def file_encoding(path: Union[str, Path], encoding: str = "utf-8") -> str:
    """The encoding the file at ``path`` is read in, as :func:`decode` decides it."""
    return decode(Path(path).read_bytes(), encoding)[1]


def delimiter_of(text: str, fewest_lines: int = _FEWEST_LINES) -> Optional[str]:
    """The delimiter ``text`` is a table of, or ``None`` for text that is not one.

    Its first lines are split as a CSV reader splits them, quotes and all, on each of
    :data:`DELIMITERS` in turn. A delimiter that splits every row into the same number
    of fields, two or more, is the table's; the header may be one field short, as R
    writes its row names without a heading. A single space counts only with quoted text
    and no empty field: text aligned with runs of spaces is not delimited, and neither is
    prose whose lines happen to have as many words.

    Text known to be a table may have fewer lines than it takes to tell one from prose:
    ``fewest_lines=1`` reads even a header alone.
    """
    lines = [line for line in text.splitlines() if line.strip()][:_LINES]
    if len(lines) < max(fewest_lines, 1):
        return None
    header_short: Optional[str] = None
    for delimiter in DELIMITERS:
        rows = list(csv.reader(lines, delimiter=delimiter))
        widths = {len(row) for row in rows[1:] or rows}
        if len(widths) != 1:
            continue
        width = widths.pop()
        if width < 2 or len(rows[0]) not in (width, width - 1):
            continue
        if delimiter == " " and (
            '"' not in lines[0] or any(field == "" for row in rows for field in row)
        ):
            continue
        if len(rows[0]) == width:
            return delimiter
        # A header one short fits a decimal comma too ("a;b" over "1;2,5"): it is taken
        # only when no delimiter fits the header as well as the rows.
        header_short = header_short or delimiter
    return header_short


def looks_like_table(path: Union[str, Path]) -> bool:
    """Is the text file at ``path`` a table of delimited columns (:func:`delimiter_of`)?

    Only its first :data:`SAMPLE_BYTES` are read, the last line dropped when the sample
    cuts it short.
    """
    with open(path, "rb") as file:
        raw = file.read(SAMPLE_BYTES + 1)
    text, _ = decode(raw[:SAMPLE_BYTES])
    if len(raw) > SAMPLE_BYTES:
        text = text.rsplit("\n", 1)[0]
    return delimiter_of(text) is not None
