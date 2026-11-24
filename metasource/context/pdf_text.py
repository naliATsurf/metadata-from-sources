"""Reading a PDF as text, so that a manuscript or a README in PDF is read like any document.

A deposit's manuscript, and sometimes its README, comes as a PDF. The pipeline reads
documents as text: it searches their chunks, hands passages to a reader, and cites a
quote by its character offsets. So a PDF is turned into text once, and from then on it
is a document like a README, with two things added: the page each offset is on, so
that a person can find a cited sentence in the PDF (:meth:`PdfText.pages_of`), and where
on the page each word is, so the sentence can be marked there (:meth:`PdfText.boxes_of`).

The text is the PDF's own text layer, never a model's reading of the page. A quote is
checked against this text, so the text must be what the PDF says. The conversion only
removes what stands between a sentence and its being quoted:

- Words come in the order the PDF draws them, which for a two-column article is
  column by column. Sorting by position instead runs across both columns.
- Running headers and footers, page numbers, line numbers, rotated margin text
  (a "Downloaded from" stamp) and glyphs with no character (a logo) are left out.
- A word hyphenated at a line end is joined, and lines are joined into paragraphs, one
  paragraph per block separated by a blank line. A heading stays on its own line,
  directly above the paragraph it introduces, so the two are one chunk.
- The reference list is left out: the titles of other works in it match a search for
  almost anything. Every other section is kept, and what was left out is listed
  (:attr:`PdfText.left_out`).

A PDF with no text layer, such as a scan, has no text to read. It says so
(:attr:`PdfText.unreadable`) rather than reading as an empty document.
"""

from __future__ import annotations

import re
import statistics
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

#: The share of a page's height, at its top and at its bottom, where running headers,
#: footers and page numbers sit.
_MARGIN_BAND = 0.08

#: A gap between two characters wider than this share of the font size separates two
#: words. Justified text often has no space character between words, only a gap. On
#: the sample manuscripts, 0.15 still ran words together ("Journalof"); below 0.1
#: splits nothing more.
_WORD_GAP = 0.1

#: A character whose top is more than this share of the font size above or below the
#: previous one starts a new word. Wide enough to keep a subscript in its word (``O2``),
#: narrow enough that the next line starts a new one.
_LINE_SHIFT = 0.5

#: A PDF with fewer characters than this per page, on average, has no text layer to read.
_MIN_CHARS_PER_PAGE = 20

_TERMINAL = re.compile(r"[.!?:]['\")\]]?$")
_PAGE_NUMBER = re.compile(r"^(page\s+)?\d{1,4}(\s*(/|of)\s*\d{1,4})?$", re.IGNORECASE)
_LINE_NUMBER = re.compile(r"^\d{1,4}$")
_NUMBERING = r"(?:[0-9IVX]+(?:\.[0-9]+)*\.?\s+)?"
_REFERENCES = re.compile(
    rf"^{_NUMBERING}(references( and notes)?|literature cited|bibliography|"
    r"cited literature|works cited)$",
    re.IGNORECASE,
)
#: Headings that end a reference list: what journals print after it.
_AFTER_REFERENCES = re.compile(
    rf"^{_NUMBERING}(appendix|appendices|supplementary|supporting information|"
    r"supplemental|tables?\b|figures?\b|figure legends|figure captions|acknowledge?ments?|"
    r"funding|data availability|author contributions|competing interests|"
    r"conflicts? of interest)",
    re.IGNORECASE,
)


#: A section heading's number, as journals write it: ``2.``, ``2.1``, ``IV.``, ``1 |``.
_SECTION_NUMBER = r"(?:(?:[0-9]+(?:\.[0-9]+)*\.?|[IVX]+\.)\s*\|?\s*)?"

#: A line that is nothing but the name of one of a manuscript's main sections is its
#: heading, however it is set: some journals set theirs in the body's size, or in a bold
#: a font's name does not show.
_MAIN_SECTION = re.compile(
    rf"{_SECTION_NUMBER}(abstract|summary|introduction|background|"
    r"(?:materials? (?:and|&) )?methods?|methodology|experimental procedures?|"
    r"results?(?: and discussion)?|(?:general )?discussion(?: and conclusions?)?|"
    r"conclusions?|concluding remarks)",
    re.IGNORECASE,
)

#: What a heading is found by when its words are a section's name, whatever its type.
NAMED = "a section's name"


@dataclass(frozen=True)
class PdfHeading:
    """A line the conversion read as a heading: where it is, what set it apart, and what
    it did to the text."""

    text: str
    page: int
    size: float
    #: What set it apart: ``a section's name``, ``bold``, ``larger``, ``capitals``.
    found_by: str
    #: What it did: ``starts the references (left out)``, ``ends the references``,
    #: ``in the references (left out)``; empty when nothing.
    does: str = ""
    #: Where it starts in the text; ``None`` for a heading left out with the references.
    start: Optional[int] = None


#: A word of the text and where it is drawn: its offsets ``[start, end)`` in the text,
#: its page from 1, and its box on the page, ``x0, top, x1, bottom`` in points from the
#: page's top left.
WordBox = Tuple[int, int, int, float, float, float, float]

#: Where a span of the text is drawn on one line: ``(page, x0, top, x1, bottom)``.
PageBox = Tuple[int, float, float, float, float]


@dataclass(frozen=True)
class PdfText:
    """A PDF's text, where each of its pages starts in that text, and where each of its
    words is drawn.

    ``page_starts[i]`` is the offset of page ``i + 1``'s first character. A page with
    no text (a full-page figure) starts where the next one does.
    """

    text: str
    page_starts: Tuple[int, ...] = ()
    #: What the text leaves out of the PDF, e.g. ``"the references (pages 9-11)"``.
    left_out: Tuple[str, ...] = ()
    #: Why the PDF has no text to read; ``None`` when it has.
    unreadable: Optional[str] = None
    #: Every line read as a heading, in reading order.
    headings: Tuple[PdfHeading, ...] = ()
    #: The size most of the text is set in, which a heading's is measured against.
    body_size: float = 0.0
    #: Each word of the text and where it is drawn, in the order of the text.
    word_boxes: Tuple[WordBox, ...] = ()

    @property
    def page_count(self) -> int:
        return len(self.page_starts)

    def pages_of(self, start: int, end: int) -> Tuple[int, int]:
        """The first and the last page the span ``[start, end)`` is on, from 1."""
        first = bisect_right(self.page_starts, start)
        last = bisect_right(self.page_starts, max(start, end - 1))
        return max(first, 1), max(last, 1)

    def page_span(self, page: int) -> Tuple[int, int]:
        """The offsets ``[start, end)`` of page ``page``'s text, from 1: empty for a page
        whose text is all left out."""
        start = self.page_starts[page - 1]
        end = self.page_starts[page] if page < self.page_count else len(self.text)
        return start, end

    def boxes_of(self, start: int, end: int) -> List[PageBox]:
        """Where the span ``[start, end)`` is drawn: a box per line it is on, around the
        words of the span on that line, in the order of the text.

        A word is marked whole when the span takes part of it. A line drawn with wide
        letter spacing was rejoined from its letters, and is one box.
        """
        boxes: List[PageBox] = []
        for first, last, page, x0, top, x1, bottom in self.word_boxes:
            if last <= start or first >= end:
                continue
            if boxes:
                on, left, high, right, low = boxes[-1]
                # The same line: on the same page, beside the word before, to its right.
                if on == page and top < low and bottom > high and x0 >= right - 1:
                    boxes[-1] = (page, left, min(high, top), x1, max(low, bottom))
                    continue
            boxes.append((page, x0, top, x1, bottom))
        return boxes


def page_label(pages: Tuple[int, int]) -> str:
    """``page 4``, or ``pages 4-5`` for a span that crosses a page."""
    first, last = pages
    return f"page {first}" if first == last else f"pages {first}-{last}"


def read_pdf_text(path: str) -> PdfText:
    """The text of the PDF at ``path``, converted once per version of the file.

    The conversion is cached on the file's path, size and modification time, so the
    stages of one run, and every re-read of a quote, see the same text.
    """
    file = Path(path).resolve()
    stat = file.stat()
    return _convert(str(file), stat.st_size, stat.st_mtime_ns)


@lru_cache(maxsize=32)
def _convert(path: str, size: int, mtime: int) -> PdfText:
    import pdfplumber

    try:
        with pdfplumber.open(path) as pdf:
            pages = [_page_lines(page) for page in pdf.pages]
    except Exception as error:                        # noqa: BLE001 — any failure is unreadable
        return PdfText("", unreadable=f"the PDF could not be opened: {error}")
    characters = sum(len(line.text) for lines in pages for line in lines)
    if characters < _MIN_CHARS_PER_PAGE * max(len(pages), 1):
        return PdfText(
            "", page_starts=(0,) * len(pages),
            unreadable="it has no text layer (a scanned PDF?), and is not read with OCR",
        )
    pages = _drop_page_furniture(pages)
    return _assemble(pages)


# ---------------------------------------------------------------------------
# Lines
# ---------------------------------------------------------------------------


@dataclass
class _Line:
    """One line of text on a page, with what is needed to place it."""

    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    bold: bool
    page_height: float
    #: Each word's offsets ``[start, end)`` in ``text``, and its box on the page.
    words: Tuple[Tuple[int, int, float, float, float, float], ...] = ()

    @property
    def in_margin_band(self) -> bool:
        band = _MARGIN_BAND * self.page_height
        return self.bottom < band or self.top > self.page_height - band


#: What a font's name says when the font is bold. A PDF does not mark text as bold; a
#: bold font is a font of its own, and its name is all that says so: ``Times-Bold``,
#: ``Arial,Bold``, ``SabonLTStd-B``, ``HelveticaNeueLTStd-Bd`` — or, in the fonts a
#: publisher's typesetting system renamed, a ``.B`` or ``.BI`` after a code
#: (``AdvOT596495f2.B``) or a ``B`` after the family (``AdvPTimesB``). A code that merely
#: ends in the hexadecimal digit B (``AdvP40319B``) says nothing.
_BOLD_NAME = re.compile(r"bold|black|heavy|[,-]b(?:d|i|$)|\.bi?$|^advp[a-z]+bi?$")


def _font_name(fontname: str) -> str:
    """A font's own name: without the six letters a subset is tagged with (``ABCDEF+``),
    or a variant after it (``+fb``, ``+20``)."""
    parts = [part for part in fontname.split("+") if part]
    if len(parts) > 1 and re.fullmatch(r"[A-Z]{6}", parts[0]):
        parts = parts[1:]
    return parts[0] if parts else ""


def _is_bold(fontname: str) -> bool:
    return bool(_BOLD_NAME.search(_font_name(fontname).lower()))


def _page_lines(page) -> List[_Line]:
    """The page's lines, in the order the PDF draws them.

    Rotated text is left out, and so is a glyph the PDF gives no character for, which
    pdfplumber writes as ``(cid:12)``: a logo drawn in a font, not text.
    """
    upright = page.filter(
        lambda obj: obj.get("object_type") != "char"
        or (obj.get("upright") and not obj.get("text", "").startswith("(cid:"))
    )
    words = _without_line_numbers(upright.extract_words(
        use_text_flow=True, x_tolerance_ratio=_WORD_GAP, y_tolerance_ratio=_LINE_SHIFT,
        return_chars=True,
    ))
    lines: List[List[dict]] = []
    for word in words:
        if lines:
            previous = lines[-1][-1]
            top = min(w["top"] for w in lines[-1])
            bottom = max(w["bottom"] for w in lines[-1])
            # Same line: it overlaps the line vertically (a superscript does) and it
            # continues to the right.
            if word["top"] < bottom and word["bottom"] > top and word["x0"] >= previous["x1"] - 1:
                lines[-1].append(word)
                continue
        lines.append([word])
    return [_line_of(words_, page.height) for words_ in lines]


def _without_line_numbers(words: List[dict]) -> List[dict]:
    """The words with line numbers left out: a bare number left or right of the text.

    The text's edges are those of its words, the numbers aside; a manuscript's line
    numbers sit outside them, whether the PDF draws each before its line or all of
    them apart.
    """
    text = [w for w in words if not _LINE_NUMBER.match(w["text"])]
    if not text:
        return words
    left = min(w["x0"] for w in text)
    right = max(w["x1"] for w in text)
    return [
        w for w in words
        if not (_LINE_NUMBER.match(w["text"]) and (w["x1"] < left - 1 or w["x0"] > right + 1))
    ]


_LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "ft", "ﬆ": "st"}


def _line_text(words: List[dict], chars: List[dict], size: float) -> str:
    """The line's words as text, with a letter-spaced line rejoined.

    A heading set with wide letter spacing (``R E F E R E N C E S``) has a gap after
    every letter, so it splits into one- and two-letter words. On such a line most
    gaps between characters are the letter spacing, and a word's gap is wider by a
    space.
    """
    letters = [w for w in words if len(w["text"]) <= 2 and w["text"].isalpha()]
    gaps = [b["x0"] - a["x1"] for a, b in zip(chars, chars[1:])]
    spaced = len(letters) >= 5 and len(letters) >= 0.7 * len(words)
    if not spaced or statistics.median(gaps) <= 0.08 * size:
        return " ".join(word["text"] for word in words)
    usual = statistics.median(gaps)
    text = chars[0]["text"]
    for char, gap in zip(chars[1:], gaps):
        text += (" " if gap > usual + 0.2 * size else "") + char["text"]
    return "".join(_LIGATURES.get(c, c) for c in text)


def _line_of(words: List[dict], page_height: float) -> _Line:
    chars = [c for w in words for c in w["chars"]]
    sizes = Counter(round(c["size"], 1) for c in chars)
    size = sizes.most_common(1)[0][0]
    bold = sum(1 for c in chars if _is_bold(c.get("fontname", "")))
    text = _line_text(words, chars, size)
    x0, x1 = min(w["x0"] for w in words), max(w["x1"] for w in words)
    top, bottom = min(w["top"] for w in words), max(w["bottom"] for w in words)
    return _Line(
        text=text, x0=x0, x1=x1, top=top, bottom=bottom, size=size,
        bold=bold > len(chars) / 2, page_height=page_height,
        words=_placed(words, text) or ((0, len(text), x0, top, x1, bottom),),
    )


def _placed(words: List[dict], text: str) -> Tuple[Tuple[int, int, float, float, float, float], ...]:
    """Each word's offsets in the line's ``text`` and its box, when the text is the
    words joined by a space; empty for a line rejoined from its letters, whose words
    are not the PDF's."""
    if text != " ".join(word["text"] for word in words):
        return ()
    placed, start = [], 0
    for word in words:
        end = start + len(word["text"])
        placed.append((start, end, word["x0"], word["top"], word["x1"], word["bottom"]))
        start = end + 1
    return tuple(placed)


def _furniture_key(text: str) -> str:
    """A margin line with its numbers blanked, so ``Page 3`` and ``Page 4`` compare equal."""
    return re.sub(r"\d+", "#", text.lower()).strip()


def _drop_page_furniture(pages: List[List[_Line]]) -> List[List[_Line]]:
    """Leave out running headers and footers, and page numbers.

    A running header is a line in a page's margin band that recurs, numbers aside, on
    other pages.
    """
    recurring = Counter(
        key for lines in pages
        for key in {_furniture_key(line.text) for line in lines if line.in_margin_band}
    )
    repeated = {key for key, count in recurring.items() if count >= 2}
    kept: List[List[_Line]] = []
    for lines in pages:
        page: List[_Line] = []
        for line in lines:
            text = line.text.strip()
            if line.in_margin_band and (
                _furniture_key(text) in repeated or _PAGE_NUMBER.match(text)
            ):
                continue
            page.append(line)
        kept.append(page)
    return kept


# ---------------------------------------------------------------------------
# Paragraphs, and the text
# ---------------------------------------------------------------------------


def _body_size(pages: List[List[_Line]]) -> float:
    """The font size most of the text is set in."""
    sizes: Counter = Counter()
    for lines in pages:
        for line in lines:
            sizes[line.size] += len(line.text)
    return sizes.most_common(1)[0][0] if sizes else 10.0


def _heading_cues(line: _Line, body: float) -> str:
    """What sets ``line`` apart as a heading — :data:`NAMED`, ``bold``, ``larger``,
    ``capitals``, as many as do — or ``""`` when it is not one. A heading is short, and
    does not end as a sentence or a clause does."""
    text = line.text.strip()
    words = text.split()
    if not words or len(words) > 12 or text.endswith((".", ",", ";")):
        return ""
    named = (
        _REFERENCES.match(text) or _AFTER_REFERENCES.match(text) and len(words) <= 4
        or _MAIN_SECTION.fullmatch(text.rstrip(" :"))
    )
    cues = [
        cue for cue, found in (
            (NAMED, named), ("bold", line.bold), ("larger", line.size >= body * 1.15),
            ("capitals", _in_capitals(text)),
        ) if found
    ]
    return ", ".join(cues)


def _in_capitals(text: str) -> bool:
    """Whether ``text`` is set in capitals: ``INTRODUCTION``, not ``A`` or ``Introduction``."""
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 4 and all(c.isupper() for c in letters)


def _continues_heading(first: str, line: str) -> bool:
    """Whether ``line`` is the second line of the heading ``first``, rather than a heading
    of its own set right under it: not after a section's whole name, nor in other
    capitals (``MATERIALS AND METHODS`` over ``Fish stock``)."""
    whole = first.strip(" .:")
    if _MAIN_SECTION.fullmatch(whole) or _REFERENCES.fullmatch(whole):
        return False
    return _in_capitals(first) == _in_capitals(line)


def _starts_paragraph(line: _Line, previous: _Line, gap: float) -> bool:
    """Does ``line`` start a paragraph, rather than continue ``previous``'s?"""
    size = line.size
    if line.top < previous.top - size:          # back up the page: a new column
        return bool(_TERMINAL.search(previous.text)) and not line.text[:1].islower()
    if abs(line.size - previous.size) > 0.5:
        return True
    if line.top - previous.bottom > gap + 0.5 * size:
        return True
    indented = size * 0.8 < line.x0 - previous.x0 < size * 4
    return indented and bool(_TERMINAL.search(previous.text))


_BROKEN_WORD = re.compile(r"(\w+)-$")
_FIRST_WORD = re.compile(r"\w+")


def _join(paragraph: str, line: str, compounds: Set[str]) -> Tuple[str, int]:
    """``line`` appended to ``paragraph``, and the offset ``line`` starts at in the result.

    A word broken at a hyphen is joined. Whether the hyphen was the line break's or the
    word's (``tempera-ture``, ``higher-latitude``) the PDF does not say, so the
    document does: the hyphen is kept when the hyphenated word is written elsewhere in
    it (``compounds``), or when what follows is not a lowercase letter.
    """
    if paragraph.endswith("\u00ad"):
        return paragraph[:-1] + line, len(paragraph) - 1
    broken = _BROKEN_WORD.search(paragraph)
    if broken:
        head = _FIRST_WORD.match(line)
        if line[:1].islower() and head and (
            f"{broken.group(1)}-{head.group(0)}".lower() not in compounds
        ):
            return paragraph[:-1] + line, len(paragraph) - 1
        return paragraph + line, len(paragraph)
    return f"{paragraph} {line}", len(paragraph) + 1


def _compounds(pages: List[List[_Line]]) -> Set[str]:
    """Every hyphenated word written whole on a line, lowercased."""
    return {
        word.lower()
        for lines in pages for line in lines
        for word in re.findall(r"\w+(?:-\w+)+", line.text)
    }


def _usual_gap(lines: List[_Line]) -> float:
    """The usual space between two lines of a paragraph on this page."""
    gaps = [
        b.top - a.bottom for a, b in zip(lines, lines[1:])
        if 0 <= b.top - a.bottom < 2 * a.size
    ]
    return statistics.median(gaps) if gaps else 2.0


@dataclass
class _Block:
    """A heading or a paragraph, the page it starts on, and where it runs onto the next."""

    text: str
    page: int
    heading: bool
    #: The font size its first line is set in: a heading's rank among the others.
    size: float = 0.0
    #: What set it apart, when it is a heading (:func:`_heading_cues`).
    found_by: str = ""
    #: ``(page, offset)``: where in ``text`` a later page's lines begin.
    page_breaks: List[Tuple[int, int]] = field(default_factory=list)
    #: Each word's offsets in ``text``, its page and its box.
    words: List[WordBox] = field(default_factory=list)

    def add(self, line: _Line, page: int, compounds: Set[str]) -> None:
        text, lead = _stripped(line)
        self.text, start = _join(self.text, text, compounds)
        if page != (self.page_breaks[-1][0] if self.page_breaks else self.page):
            self.page_breaks.append((page, start))
        if self.words and self.words[-1][1] > start:     # its hyphen was dropped
            first, _, *rest = self.words[-1]
            self.words[-1] = (first, start, *rest)
        self.words += _words_of(line, page, start - lead)


def _stripped(line: _Line) -> Tuple[str, int]:
    """The line's text without the space around it, and how much was before it."""
    text = line.text.strip()
    return text, len(line.text) - len(line.text.lstrip())


def _words_of(line: _Line, page: int, shift: int) -> List[WordBox]:
    """The line's words, their offsets moved by ``shift``, on ``page``."""
    return [(first + shift, last + shift, page, *box) for first, last, *box in line.words]


def _blocks(pages: List[List[_Line]], body: float) -> List[_Block]:
    compounds = _compounds(pages)
    blocks: List[_Block] = []
    previous: Optional[_Line] = None
    for number, lines in enumerate(pages, start=1):
        gap = _usual_gap(lines)
        for index, line in enumerate(lines):
            text = line.text.strip()
            if not text:
                continue
            found_by = _heading_cues(line, body)
            heading = bool(found_by)
            last = blocks[-1] if blocks else None
            if last is not None and previous is not None and not heading and not last.heading:
                new_page = index == 0
                continues = (
                    not _TERMINAL.search(last.text) and text[:1].islower()
                    if new_page else not _starts_paragraph(line, previous, gap)
                )
                if continues:
                    last.add(line, number, compounds)
                    previous = line
                    continue
            if last is not None and heading and last.heading and index > 0 and (
                previous is not None and line.top - previous.bottom <= gap + 0.5 * line.size
                and abs(line.size - previous.size) <= 0.5
                and _continues_heading(last.text, text)
            ):
                last.add(line, number, compounds)   # a heading set on two lines
                previous = line
                continue
            blocks.append(_Block(
                text, number, heading, line.size, found_by,
                words=_words_of(line, number, -_stripped(line)[1]),
            ))
            previous = line
    return blocks


def _without_references(
    blocks: List[_Block],
) -> Tuple[List[_Block], List[str], Dict[int, str]]:
    """The blocks with the reference list left out, a note of what was, and what each
    heading did, by the heading's ``id``."""
    kept: List[_Block] = []
    left_out: List[str] = []
    does: Dict[int, str] = {}
    skipping: Optional[_Block] = None
    last_page = 0
    for block in blocks:
        if block.heading and _REFERENCES.match(block.text):
            skipping, last_page = block, block.page
            does[id(block)] = "starts the references (left out)"
            continue
        if skipping is not None:
            if block.heading and _AFTER_REFERENCES.match(block.text):
                left_out.append(_pages_note("the references", skipping.page, last_page))
                does[id(block)] = "ends the references"
                skipping = None
            else:
                if block.heading:
                    does[id(block)] = "in the references (left out)"
                last_page = block.page
                continue
        kept.append(block)
    if skipping is not None:
        left_out.append(_pages_note("the references", skipping.page, last_page))
    return kept, left_out, does


def _pages_note(what: str, first: int, last: int) -> str:
    return f"{what} ({page_label((first, last))})"


def _assemble(pages: List[List[_Line]]) -> PdfText:
    """The text: headings and paragraphs, with where each page starts in it."""
    body = _body_size(pages)
    read = _blocks(pages, body)
    blocks, left_out, does = _without_references(read)
    parts: List[str] = []
    at: Dict[int, int] = {}             # where each block kept starts, by its ``id``
    starts: Dict[int, int] = {}
    words: List[WordBox] = []
    offset = 0
    for index, block in enumerate(blocks):
        if index:
            # A heading runs straight into what follows it, so the two are one chunk.
            separator = "\n" if blocks[index - 1].heading else "\n\n"
            parts.append(separator)
            offset += len(separator)
        starts.setdefault(block.page, offset)
        at[id(block)] = offset
        for page, start in block.page_breaks:
            starts.setdefault(page, offset + start)
        words += [(offset + first, offset + last, *rest) for first, last, *rest in block.words]
        parts.append(block.text)
        offset += len(block.text)
    # A page with no block of its own starts where the next page with one does.
    page_starts: List[int] = []
    following = offset
    for number in range(len(pages), 0, -1):
        following = starts.get(number, following)
        page_starts.append(following)
    page_starts.reverse()
    if page_starts:
        page_starts[0] = 0
    headings = tuple(
        PdfHeading(block.text, block.page, block.size, block.found_by, does.get(id(block), ""),
                   at.get(id(block)))
        for block in read if block.heading
    )
    return PdfText(
        "".join(parts), tuple(page_starts), tuple(left_out),
        headings=headings, body_size=body, word_boxes=tuple(words),
    )
