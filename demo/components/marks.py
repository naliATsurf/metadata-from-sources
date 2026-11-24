"""The marks the app's tables put on a grade and on a status, and the escape that keeps
the text beside them literal.

A grade is marked by colour and a status by shape, so the two read apart in one table.
Kept in one place so a catalog, a routing and a record mark the same word the same way.
"""

#: A grade — a column's link confidence, a routing's match, a value's assurance.
GRADE_MARK = {"high": "🟢 high", "medium": "🟡 medium", "low": "🟠 low"}

#: Whether a standard's field is required, marked and coloured as `metasource standard`
#: prints it: a green dot, or a grey ring. Each colour reads on a light and a dark theme.
REQUIREMENT_MARK = {True: "● required", False: "○ optional"}
REQUIREMENT_COLOUR = {True: "#37b24d", False: "#868e96"}

#: What a record's field came to. ∅ nothing states it, ≈ one source gave several
#: values, ≠ sources disagree, ⊘ the standard's rule says it does not apply. In the
#: order the run summary's bar lists them: the answered first, then the rest.
STATUS_MARK = {
    "filled": "✓ filled", "varies": "≈ varies", "conflict": "≠ conflict",
    "invalid": "✗ invalid", "not_stated": "∅ not stated",
    "not_applicable": "⊘ not applicable",
}

#: What an external lookup came to for a field, in the order a summary lists them: the
#: value linked, added or confirmed; then flagged; then nothing found or asked.
LOOKUP_MARK = {
    "linked": "🔗 linked", "added": "＋ added", "confirmed": "✓ confirmed",
    "differs": "≠ differs",
    "several": "≈ several", "not_found": "∅ not found", "not_made": "– not made",
}


#: A table cell a click on which shows its source where it is: only these open anything.
CLICK_MARK = "🔍"

#: Beside a quote found in its document only once case, spacing or what is not a letter
#: or digit was set aside: a hyphen a PDF dropped at a line end, a symbol with no
#: character. The quote and the text differ, and a reader should compare them.
NOT_EXACT_MARK = "not exact"


def escape_markdown(text: str) -> str:
    """Keep a result's text literal in Markdown: descriptions carry ``*``, ``_``, ``[``,
    and a source ``#``."""
    return "".join(f"\\{ch}" if ch in "\\`*_[]<>#|~$:" else ch for ch in text)
