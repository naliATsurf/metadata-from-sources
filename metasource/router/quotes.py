"""Finding a sentence a model quoted in the text it was shown, and whether it is there exactly.

A model proposes a quote; finding it in the source disposes of it, turning a claim into
a span a reader can check. A model copies a sentence closely but not always character
for character, and a PDF's text is not always what its page shows: a hyphen at a line
end the conversion dropped (``wellaerated`` for ``well-aerated``), a degree sign whose
glyph has no character (``18 C``), a ligature. So a quote is found by its words, and a quote
found only once something other than its words is set aside is found, but not exact —
a reader should compare the two. Only a quote whose words differ, a paraphrase, is not
found.
"""

from __future__ import annotations

import re
import unicodedata
from typing import List, NamedTuple, Optional, Tuple


class Located(NamedTuple):
    """Where a quote is in a text, ``text[start:end]``, and whether those characters
    are the quote's own."""

    start: int
    end: int
    exact: bool


def locate_quote(quote: Optional[str], text: str) -> Optional[Located]:
    """Where ``quote`` is in ``text``, or ``None`` if its words are not there.

    Exact: the quote as written, or without the full stop a model ends a sentence it
    cut short with — the stop is the only part not in the text, and the span leaves it
    out. Found but not exact, tried in turn: in any case; with any spacing (a re-flowed
    newline, a double space); and by its letters and digits alone, from the start of a
    word to the end of one. Offsets are into ``text`` itself.
    """
    if not quote:
        return None
    trimmed = quote.rstrip().rstrip(".;,").rstrip()
    for form in dict.fromkeys((quote, trimmed)):
        start = text.find(form) if form else -1
        if start != -1:
            return Located(start, start + len(form), True)
    start = text.lower().find(quote.lower())
    if start != -1:
        return Located(start, start + len(quote), False)
    words = quote.split()
    if len(words) < 2:
        return None
    spaced = re.search(r"\s+".join(re.escape(w) for w in words), text, re.IGNORECASE)
    if spaced:
        return Located(spaced.start(), spaced.end(), False)
    return _by_letters_and_digits(quote, text)


def _by_letters_and_digits(quote: str, text: str) -> Optional[Located]:
    """The quote found by its letters and digits alone, starting and ending on a word's
    edge, so a fragment of a longer word is not taken for it."""
    wanted, _ = _letters_and_digits(quote)
    kept, at = _letters_and_digits(text)
    if not wanted:
        return None
    index = kept.find(wanted)
    while index != -1:
        start, end = at[index], at[index + len(wanted) - 1] + 1
        if _edge(text, start - 1) and _edge(text, end):
            return Located(start, end, False)
        index = kept.find(wanted, index + 1)
    return None


def _letters_and_digits(text: str) -> Tuple[str, List[int]]:
    """``text``'s letters and digits, in one case and in their plain forms — a ligature
    as its letters, a superscript as its digit — and the offset in ``text`` of each."""
    kept: List[str] = []
    at: List[int] = []
    for index, char in enumerate(text):
        plain = char.lower() if char.isascii() else unicodedata.normalize("NFKC", char).casefold()
        for part in plain:
            if part.isalnum():
                kept.append(part)
                at.append(index)
    return "".join(kept), at


def _edge(text: str, index: int) -> bool:
    """Is ``text[index]`` outside a word: past either end, or not a letter or digit?"""
    return not 0 <= index < len(text) or not text[index].isalnum()
