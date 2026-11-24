"""A document's sections: where each runs in its text, and the headings it is under.

A quote is cited by its characters (``manuscript#1009-1198``), which is exact but tells a
person nothing. A person finds a sentence by its section — ``2 MATERIALS AND METHODS ›
2.2 Experimental design`` — so a document's headings are read as the sections they
start, and :func:`section_at` names the section an offset is in.

Headings come from what the document is:

- **Markdown**: a line starting with ``#`` to ``######``, its level the number of ``#``.
  A line in a fenced code block is not a heading.
- **A PDF**: the lines its conversion read as headings (:attr:`~metasource.context.
  pdf_text.PdfText.headings`), only those that are a section's: numbered as journals
  number them (``2``, ``2.1``, ``IV.``), whose number gives the level, or nothing but a
  section's name (``Abstract``, ``Methods``, ``Acknowledgements``), a top-level section.
  The conversion also reads a figure's labels or a table's header as headings; they
  start no section.
- Any other text has no sections.

A section runs from its heading to the next heading at its level or above, so it holds
its subsections. Text before the first heading — a manuscript's title page — is in no
section.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from metasource.context.pdf_text import PdfText

#: A Markdown heading line: its ``#`` and its title, without closing ``#``.
_MARKDOWN = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t#]*$")
_FENCE = re.compile(r"^\s*(```|~~~)")

#: A section's number, as journals write it, and the title after it: ``2 | METHODS``,
#: ``2.1. Animals``, ``IV. Discussion``. Each part has one or two digits, and a space
#: follows, so a year starting a line (``2015 survey``) is not a number.
_NUMBERED = re.compile(r"^(\d{1,2}(?:\.\d{1,2})*|[IVX]{1,5}(?=\.))(?:\.|\s*\|)?\s+(\S.*)$")

#: The names a manuscript's top-level sections go by, front to back. A line that is
#: nothing but one of them is that section's heading. Keywords and highlights are not
#: sections but labels on a title page, which a two-column PDF can read into the middle
#: of the introduction.
_NAMED = re.compile(
    r"(abstract|summary|introduction|background|"
    r"(?:materials? (?:and|&) )?methods?|methodology|experimental procedures?|"
    r"results?(?: and discussion)?|(?:general )?discussion(?: and conclusions?)?|"
    r"conclusions?|concluding remarks|acknowledge?ments?|funding(?: information)?|"
    r"data (?:availability|accessibility)(?: statement)?|authors?'? contributions?|"
    r"competing interests|conflicts? of interests?|ethics(?: statement)?|"
    r"supporting information|supplementary (?:material|information)|appendix|appendices)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Heading:
    """A heading that starts a section: where it starts in the text, its level (1 for a
    top-level section), and its title as a person reads it."""

    start: int
    level: int
    title: str


@dataclass(frozen=True)
class Section:
    """A section of a document: its characters ``[start, end)``, from its heading to the
    next heading at its level or above, and the titles of its heading and of those of
    the sections it is in, outermost first."""

    start: int
    end: int
    path: Tuple[str, ...]


def sections_of(headings: Sequence[Heading], length: int) -> List[Section]:
    """The sections ``headings`` start, in a text of ``length`` characters, in order."""
    ordered = sorted(headings, key=lambda heading: heading.start)
    sections: List[Section] = []
    open_: List[Tuple[Heading, int]] = []        # the headings around, with their section
    for heading in ordered:
        while open_ and open_[-1][0].level >= heading.level:
            closed, index = open_.pop()
            sections[index] = Section(closed.start, heading.start, sections[index].path)
        path = tuple(h.title for h, _ in open_) + (heading.title,)
        sections.append(Section(heading.start, length, path))
        open_.append((heading, len(sections) - 1))
    return sections


def section_at(sections: Sequence[Section], offset: int) -> Optional[Section]:
    """The innermost section ``offset`` is in, or ``None`` before the first heading."""
    starts = [section.start for section in sections]
    index = bisect_right(starts, offset) - 1
    while index >= 0:
        if sections[index].start <= offset < sections[index].end:
            return sections[index]
        index -= 1
    return None


def markdown_sections(text: str) -> List[Section]:
    """The sections a Markdown text's headings start; none for a text with no heading."""
    headings: List[Heading] = []
    fenced = False
    offset = 0
    for line in text.splitlines(keepends=True):
        if _FENCE.match(line):
            fenced = not fenced
        elif not fenced and (found := _MARKDOWN.match(line.rstrip("\r\n"))):
            headings.append(Heading(offset, len(found.group(1)), found.group(2).strip()))
        offset += len(line)
    return sections_of(headings, len(text))


def pdf_sections(pdf: PdfText) -> List[Section]:
    """The sections a PDF's headings start: those that are nothing but a section's name,
    and those numbered as sections are.

    A table's row or a figure's caption can be read as a numbered heading (``18 SMR=0.60M``,
    ``25 Fig. 7. Resting rates``), so a number is believed only as far as it fits:

    - only in a paper that numbers its sections, one at least of its named sections
      numbered (``1 Introduction``);
    - a section's number one or two past the last — a heading the conversion missed
      skips one — and not one already used: a running header repeats its section's;
    - a subsection's in the section it is under: ``2.1`` in section 2.
    """
    read = [(heading.start, heading.text) for heading in pdf.headings if heading.start is not None]
    numbers_named = any(
        _number_of(text) is not None and _NAMED.fullmatch(_title_of(text)) for _, text in read
    )
    headings: List[Heading] = []
    section = 0                                  # the number of the section the text is in
    for start, text in read:
        found = section_heading(text)
        if found is None:
            continue
        number = _number_of(text)
        if number is not None:
            if not numbers_named:
                continue
            if len(number) == 1:
                named = bool(_NAMED.fullmatch(_title_of(text)))
                if not (section < number[0] <= section + 2 or named and number[0] > section):
                    continue
                section = number[0]
            elif number[0] != section:
                continue
        headings.append(Heading(start, *found))
    return sections_of(headings, len(pdf.text))


def section_heading(text: str) -> Optional[Tuple[int, str]]:
    """``(level, title)`` when ``text`` is a section's heading, else ``None``.

    ``2 | MATERIALS AND METHODS`` is ``(1, "2 MATERIALS AND METHODS")``, ``2.1 | Animals``
    ``(2, "2.1 Animals")``, ``Acknowledgements`` ``(1, "Acknowledgements")``. A number
    with no word after it (``10 20 30``, a figure's axis) is not a heading.
    """
    words = " ".join(text.split())
    number = _number_of(words)
    if number is not None:
        return len(number), f"{_NUMBERED.match(words).group(1)} {_title_of(words)}"
    if _NAMED.fullmatch(words.strip(" .:")):
        return 1, words.strip(" .:")
    return None


_ROMAN = {"I": 1, "V": 5, "X": 10}


def _number_of(text: str) -> Optional[Tuple[int, ...]]:
    """A numbered heading's number, its parts as integers (``IV`` is 4); ``None`` for a
    line that is not one, or whose title has no letter in it."""
    numbered = _NUMBERED.match(" ".join(text.split()))
    if numbered is None or not re.search(r"[^\W\d_]", numbered.group(2)):
        return None
    number = numbered.group(1)
    if number[0].isdigit():
        return tuple(int(part) for part in number.split("."))
    values = [_ROMAN[letter] for letter in number]
    return (sum(-v if v < after else v for v, after in zip(values, values[1:] + [0])),)


def _title_of(text: str) -> str:
    """A heading's title: what follows its number, if it has one."""
    words = " ".join(text.split())
    numbered = _NUMBERED.match(words)
    return (numbered.group(2) if numbered else words).strip(" .:")
