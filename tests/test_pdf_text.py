"""Tests for reading a PDF as a document (metasource/context/pdf_text.py).

A PDF is read as the text it converts to, and a quote is checked against that text, so
what is worth testing is what the conversion does to the text: the order it reads a
page in, what it leaves out, how it joins lines, and the page it says an offset is on.
And that a PDF it cannot read is said to be unread, rather than read as empty.

The PDFs are written by the test (``minimal_pdf``): a few lines placed on a page, drawn
in the order given, which is the order a PDF is read in.
"""

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from minimal_pdf import Line, write_pdf

from metasource.context import TextContext, create_context
from metasource.context.pdf_text import NAMED, page_label, read_pdf_text
from metasource.router import discover_bundle

HEADER = "Journal of Tests 12 (2024) 1-3"


def _article() -> list:
    """Two pages: a running header, page numbers, two columns, a reference list."""
    first = [
        Line(72, 30, HEADER, 8),
        Line(72, 80, "A Study of Test Beetles", 16, True),
        Line(72, 120, "Methods", 11, True),
        # The left column, then the right one beside it: the order they are drawn in.
        Line(72, 140, "Beetles were reared at the"),
        Line(72, 152, "higher-latitude site, where the"),
        Line(72, 164, "mean tempera-"),
        Line(72, 176, "ture was 12 C for six weeks."),
        Line(320, 140, "Body mass was measured on a"),
        Line(320, 152, "balance at the higher-"),
        Line(320, 164, "latitude site."),
        Line(320, 194, "A second paragraph follows a"),
        Line(320, 206, "wider gap."),
        Line(300, 760, "1", 8),
    ]
    second = [
        Line(72, 30, HEADER, 8),
        Line(72, 80, "Results", 11, True),
        Line(72, 100, "Mass rose with temperature."),
        Line(72, 130, "References", 11, True),
        Line(72, 150, "Smith J (2020) A cited work on beetles. J Tests 1:1-9."),
        Line(72, 162, "Jones K (2021) Another cited work. J Tests 2:3-4."),
        Line(72, 190, "Appendix", 11, True),
        Line(72, 210, "The appendix lists the sites."),
        Line(300, 760, "2", 8),
    ]
    return [first, second]


class PdfTextTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.article = write_pdf(self.dir / "article.pdf", _article())
        self.converted = read_pdf_text(str(self.article))
        self.text = self.converted.text

    def tearDown(self):
        self._tmp.cleanup()


class ConversionTest(PdfTextTestBase):
    def test_columns_are_read_one_after_the_other(self):
        """Sorting by position would run each line of the left column into the right."""
        self.assertLess(self.text.index("six weeks."), self.text.index("Body mass"))
        self.assertIn("Beetles were reared at the higher-latitude site", self.text)

    def test_running_headers_and_page_numbers_are_left_out(self):
        self.assertNotIn("Journal of Tests", self.text)
        self.assertFalse(any(line.strip() in ("1", "2") for line in self.text.splitlines()))

    def test_a_word_broken_at_a_line_end_is_joined(self):
        self.assertIn("mean temperature was 12 C", self.text)

    def test_a_hyphen_the_document_writes_elsewhere_is_kept(self):
        """``higher-latitude`` is written whole on another line, so its hyphen is the
        word's, not the line break's."""
        self.assertIn("balance at the higher-latitude site.", self.text)

    def test_paragraphs_are_separated_by_a_blank_line(self):
        self.assertIn("latitude site.\n\nA second paragraph follows a wider gap.", self.text)

    def test_a_heading_runs_into_the_paragraph_it_introduces(self):
        """One chunk, so the heading's words count toward what its paragraph says."""
        self.assertIn("Methods\nBeetles were reared", self.text)

    def test_the_reference_list_is_left_out_and_said_to_be(self):
        self.assertNotIn("A cited work", self.text)
        self.assertNotIn("References", self.text)
        self.assertIn("Appendix\nThe appendix lists the sites.", self.text)
        self.assertEqual(self.converted.left_out, ("the references (page 2)",))

    def test_line_numbers_are_left_out(self):
        numbered = write_pdf(self.dir / "numbered.pdf", [[
            line
            for number, top in enumerate((100, 112, 124), start=1)
            for line in (Line(40, top, str(number)), Line(72, top, f"Line {number} of the text."))
        ]])
        text = read_pdf_text(str(numbered)).text
        self.assertEqual(text, "Line 1 of the text. Line 2 of the text. Line 3 of the text.")


def _manuscript() -> list:
    """Two pages of a manuscript, with every section journals print but references."""
    first = [
        Line(72, 60, "A Study of Test Beetles", 16, True),
        Line(72, 84, "Ann Author, Ben Author", 9),
        Line(72, 110, "Abstract", 11, True),
        Line(72, 128, "Beetles were reared at three temperatures for six weeks."),
        Line(72, 160, "Introduction", 11, True),
        Line(72, 178, "Other beetles grow faster at 30 C, as earlier work found."),
        Line(72, 190, "Many studies measured mass at other sites in other years."),
        Line(72, 214, "Table 1 Earlier studies and the temperatures they used."),
        Line(72, 240, "Ann Author, Department of Tests, ann@example.org", 8),
        Line(72, 270, "Methods", 11, True),
        Line(72, 288, "Body mass (g) was measured on a balance after six weeks."),
        Line(72, 300, "Each beetle was weighed once at the end of the trial."),
    ]
    second = [
        Line(72, 60, "Results", 11, True),
        Line(72, 78, "Mass rose with temperature in every treatment of the trial."),
        Line(72, 110, "Discussion", 11, True),
        Line(72, 128, "Our results agree with work on other beetles at 25 C."),
        Line(72, 152, "Figure 1 Body mass (g) of beetles at each temperature."),
        Line(72, 176, "Growth and temperature", 10, True),
        Line(72, 194, "Faster growth at warmer sites is common in insects."),
        Line(72, 218, "Funding: This work was funded by grant 123 of the test fund."),
        Line(72, 250, "Conclusions", 11, True),
        Line(72, 268, "Warming may make these beetles larger in the future."),
        Line(72, 300, "Data availability", 11, True),
        Line(72, 318, "The data are deposited in a public repository."),
    ]
    return [first, second]


class SectionsTest(unittest.TestCase):
    """A manuscript's text is all of it but the reference list: its introduction,
    discussion and conclusions too."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_every_section_is_kept(self):
        converted = read_pdf_text(str(write_pdf(self.dir / "paper.pdf", _manuscript())))
        for page in _manuscript():
            for line in page:
                self.assertIn(line.text, converted.text)
        self.assertEqual(converted.left_out, ())


def _paper(rows: list) -> list:
    """One page from ``rows``: ``(text, size, bold)``, a heading or a one-line paragraph
    each, drawn top to bottom with a paragraph's gap between them."""
    return [[Line(72, 60 + 22 * index, text, size, bold)
             for index, (text, size, bold) in enumerate(rows)]]


_SAID = "Beetles were weighed on a balance in every trial of the study."


class HeadingsTest(unittest.TestCase):
    """A heading is found however a PDF sets it apart — or by its name alone."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _read(self, rows):
        return read_pdf_text(str(write_pdf(self.dir / "paper.pdf", _paper(rows))))

    def test_bold_is_read_from_a_font_s_name_however_it_is_written(self):
        from metasource.context.pdf_text import _is_bold

        for name in ("ABCDEF+Times-Bold", "Arial,Bold", "SabonLTStd-B", "HelveticaNeue-BdIt",
                     "LFBLMA+AdvOT1efcda3b.B", "AdvOT0d2c5eb5.B+01", "AdvOT4c85d0b7.BI",
                     "SDFKYJ+AdvPTimesB"):
            self.assertTrue(_is_bold(name), name)
        # A code ending in the digit B, a variant after the name, a book weight.
        for name in ("IKCBBL+AdvP40319B", "LFBLKL+AdvOT596495f2+fb", "AdvOT7fb33346.I",
                     "Minion-Book", "AdvPTimesI"):
            self.assertFalse(_is_bold(name), name)

    def test_a_line_that_is_a_section_s_name_is_its_heading_however_it_is_set(self):
        """Set in the body's size and weight, as some journals set theirs."""
        converted = self._read([
            ("1. Introduction", 10, False), ("Earlier work found other beetles larger.", 10, False),
            ("2. Material and methods", 10, False), (_SAID, 10, False),
        ])
        self.assertEqual([(h.text, h.found_by) for h in converted.headings],
                         [("1. Introduction", NAMED), ("2. Material and methods", NAMED)])
        self.assertIn("1. Introduction\nEarlier work found", converted.text)

    def test_a_section_s_name_is_not_run_into_the_heading_under_it(self):
        text = self._read([
            ("MATERIALS AND METHODS", 10, True), ("Animals", 10, True), (_SAID, 10, False),
        ]).text
        self.assertIn("MATERIALS AND METHODS\nAnimals\n", text)


class PagesTest(PdfTextTestBase):
    def test_an_offset_is_on_the_page_its_text_is_on(self):
        start = self.text.index("Mass rose")
        self.assertEqual(self.converted.pages_of(start, start + 9), (2, 2))
        start = self.text.index("Beetles")
        self.assertEqual(self.converted.pages_of(start, start + 7), (1, 1))

    def test_a_span_across_a_page_names_both(self):
        start = self.text.index("wider gap.")
        end = self.text.index("Mass rose") + 9
        self.assertEqual(self.converted.pages_of(start, end), (1, 2))
        self.assertEqual(page_label((1, 2)), "pages 1-2")
        self.assertEqual(page_label((2, 2)), "page 2")

    def test_a_page_s_text_is_the_text_between_its_start_and_the_next(self):
        first, second = (self.text[slice(*self.converted.page_span(p))] for p in (1, 2))
        self.assertTrue(first.startswith("A Study of Test Beetles"))
        self.assertTrue(first.rstrip().endswith("wider gap."))
        self.assertEqual(second.strip(), (
            "Results\nMass rose with temperature.\n\nAppendix\nThe appendix lists the sites."
        ))

    def test_a_paragraph_running_onto_the_next_page_starts_that_page_inside_it(self):
        running = write_pdf(self.dir / "running.pdf", [
            [Line(72, 100, "The first page ends in the middle of a")],
            [Line(72, 100, "sentence that the second page ends.")],
        ])
        converted = read_pdf_text(str(running))
        self.assertEqual(
            converted.text,
            "The first page ends in the middle of a sentence that the second page ends.",
        )
        start = converted.text.index("sentence")
        self.assertEqual(converted.page_starts, (0, start))
        self.assertEqual(converted.pages_of(start, start + 8), (2, 2))


class BoxesTest(PdfTextTestBase):
    """Where on its page a span of the text is drawn, to mark a quote there."""

    def _boxes(self, quote: str) -> list:
        start = self.text.index(quote)
        return [(page, round(x0), round(top), round(x1))
                for page, x0, top, x1, _ in self.converted.boxes_of(start, start + len(quote))]

    def test_a_quote_on_one_line_is_one_box_around_its_words(self):
        """In the right column, starting where the line starts."""
        [(page, x0, top, x1)] = self._boxes("Body mass was measured")
        self.assertEqual((page, x0), (1, 320))
        self.assertAlmostEqual(top, 140, delta=4)
        self.assertLess(x1, 450)                     # not the whole line: "on a" is not in it

    def test_a_quote_over_a_line_break_is_a_box_on_each_line(self):
        """``mean tempera-`` then ``ture was 12 C``: the word joined across the break."""
        boxes = self._boxes("mean temperature was 12 C")
        self.assertEqual([(page, x0) for page, x0, _, _ in boxes], [(1, 72), (1, 72)])
        self.assertAlmostEqual(boxes[0][2], 164, delta=4)
        self.assertAlmostEqual(boxes[1][2], 176, delta=4)

    def test_a_quote_on_the_second_page_is_on_it(self):
        [(page, x0, top, _)] = self._boxes("Mass rose")
        self.assertEqual((page, x0), (2, 72))
        self.assertAlmostEqual(top, 100, delta=4)

    def test_each_box_s_offsets_are_its_word_in_the_text(self):
        """A word broken over two lines is drawn in two pieces, a box each."""
        words = [self.text[first:last] for first, last, *_ in self.converted.word_boxes]
        self.assertEqual(words[:5], ["A", "Study", "of", "Test", "Beetles"])
        self.assertIn("tempera", words)
        self.assertIn("ture", words)
        self.assertTrue(all(word and " " not in word for word in words))

    def test_what_is_left_out_of_the_text_has_no_box(self):
        """The running header, the page numbers and the reference list."""
        words = {self.text[first:last] for first, last, *_ in self.converted.word_boxes}
        self.assertFalse(words & {"Journal", "Smith", "1", "2"})

    def test_every_word_of_the_text_has_a_box(self):
        for word in re.finditer(r"\S+", self.text):
            self.assertTrue(self.converted.boxes_of(word.start(), word.end()), word.group())


class UnreadableTest(PdfTextTestBase):
    def test_a_pdf_with_no_text_says_so(self):
        scan = write_pdf(self.dir / "scan.pdf", [[], []])
        converted = read_pdf_text(str(scan))
        self.assertEqual(converted.text, "")
        self.assertIn("no text layer", converted.unreadable)

    def test_a_file_that_is_not_a_pdf_says_so(self):
        broken = self.dir / "broken.pdf"
        broken.write_text("not a PDF")
        self.assertIn("could not be opened", read_pdf_text(str(broken)).unreadable)


class TextContextTest(PdfTextTestBase):
    def test_a_pdf_is_a_document_read_as_its_text(self):
        context = create_context(str(self.article), name="article")
        self.assertIsInstance(context, TextContext)
        self.assertEqual(context.read_text("article"), self.text)
        self.assertTrue(context.search("beetles body mass"))

    def test_the_page_of_a_span_is_known_for_a_pdf_only(self):
        notes = self.dir / "notes.md"
        notes.write_text("Notes on the beetles.")
        context = TextContext({"article": str(self.article), "notes": str(notes)})
        start = self.text.index("Mass rose")
        self.assertEqual(context.pages_of("article", start, start + 9), (2, 2))
        self.assertIsNone(context.pages_of("notes", 0, 5))

    def test_its_description_says_it_is_a_pdf_and_what_it_leaves_out(self):
        info = TextContext(str(self.article)).get_resource_info("article")
        self.assertIn("PDF document, 2 pages", info.description)
        self.assertIn("leaves out the references (page 2)", info.description)
        self.assertIsNone(info.encoding)

    def test_a_pdf_with_no_text_is_not_read_as_empty(self):
        scan = write_pdf(self.dir / "scan.pdf", [[]])
        with self.assertRaises(ValueError) as caught:
            TextContext(str(scan)).read_text("scan")
        self.assertIn("no text layer", str(caught.exception))


class BundleTest(PdfTextTestBase):
    def setUp(self):
        super().setUp()
        pd.DataFrame({"mass": [1.0, 2.0]}).to_csv(self.dir / "obs.csv", index=False)

    def test_a_pdf_in_a_bundle_is_a_document(self):
        bundle = discover_bundle(self.dir)
        self.assertEqual([p.name for p in bundle.documents], ["article.pdf"])
        self.assertEqual(bundle.unread, {})

    def test_a_pdf_with_no_text_is_listed_as_not_read(self):
        write_pdf(self.dir / "scan.pdf", [[]])
        bundle = discover_bundle(self.dir)
        self.assertEqual([p.name for p in bundle.documents], ["article.pdf"])
        self.assertIn("no text layer", bundle.unread["scan.pdf"])
        self.assertIn("1 not read", bundle.summary())

    def test_a_text_file_of_the_same_name_is_read_instead_of_the_pdf(self):
        """Both would be the resource ``article``; the text file is the one read."""
        (self.dir / "article.txt").write_text("The article, as text.")
        bundle = discover_bundle(self.dir)
        self.assertEqual([p.name for p in bundle.documents], ["article.txt"])
        self.assertIn("article.txt", bundle.unread["article.pdf"])


if __name__ == "__main__":
    unittest.main()
