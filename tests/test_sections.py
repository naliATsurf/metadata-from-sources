"""Tests for a document's sections (metasource/context/sections.py)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from minimal_pdf import Line, write_pdf

from metasource.context.pdf_text import PdfHeading, PdfText, read_pdf_text
from metasource.context.sections import (
    markdown_sections, pdf_sections, section_at, section_heading,
)


class SectionHeadingTest(unittest.TestCase):
    def test_a_numbered_heading_takes_its_level_from_its_number(self):
        self.assertEqual(section_heading("2 | MATERIALS AND METHODS"),
                         (1, "2 MATERIALS AND METHODS"))
        self.assertEqual(section_heading("2.1 | Study system and sampling"),
                         (2, "2.1 Study system and sampling"))
        self.assertEqual(section_heading("2.1. Animals"), (2, "2.1 Animals"))
        self.assertEqual(section_heading("IV. Discussion"), (1, "IV Discussion"))

    def test_a_line_that_is_a_section_s_name_is_a_top_level_section(self):
        for name in ("Abstract", "Materials and methods", "ACKNOWLEDGEMENTS",
                     "Data availability statement", "AUTHORS' CONTRIBUTIONS"):
            with self.subTest(name=name):
                self.assertEqual(section_heading(name), (1, name))

    def test_what_a_pdf_reads_as_a_heading_but_starts_no_section(self):
        for text in ("(c) (d)", "Larval period (days)", "Catch-up point", "10 20 30",
                     "2015 survey of the lake", "KEYWORDS", "RESEARCH ARTICLE"):
            with self.subTest(text=text):
                self.assertIsNone(section_heading(text))


class MarkdownSectionsTest(unittest.TestCase):
    TEXT = ("# Study\n\nIntro.\n\n## Methods\n\nKept at 12 °C.\n\n### Animals\n\nFish.\n\n"
            "```\n# not a heading\n```\n\n## Results\n\nThey grew.\n")

    def test_a_section_holds_its_subsections_and_ends_at_the_next_at_its_level(self):
        sections = {s.path: s for s in markdown_sections(self.TEXT)}
        self.assertEqual(list(sections), [("Study",), ("Study", "Methods"),
                                          ("Study", "Methods", "Animals"), ("Study", "Results")])
        methods = sections[("Study", "Methods")]
        self.assertEqual(self.TEXT[methods.start:methods.end].split("\n")[0], "## Methods")
        self.assertEqual(methods.end, self.TEXT.index("## Results"))
        self.assertEqual(sections[("Study",)].end, len(self.TEXT))

    def test_an_offset_is_in_its_innermost_section(self):
        sections = markdown_sections(self.TEXT)
        self.assertEqual(section_at(sections, self.TEXT.index("Fish.")).path,
                         ("Study", "Methods", "Animals"))
        self.assertEqual(section_at(sections, self.TEXT.index("# not")).path,
                         ("Study", "Methods", "Animals"))
        self.assertEqual(section_at(sections, self.TEXT.index("They")).path, ("Study", "Results"))

    def test_text_before_the_first_heading_is_in_no_section(self):
        self.assertIsNone(section_at(markdown_sections("Title page.\n\n# Methods\n"), 0))
        self.assertEqual(markdown_sections("No headings here.\n"), [])


class PdfSectionsTest(unittest.TestCase):
    def test_sections_come_from_the_headings_that_are_a_section_s(self):
        text = "Title\nAbstract\nShort.\n\n1 | INTRODUCTION\nWhy.\n(a)\n\n2 | METHODS\n2.1 | Fish\nKept."
        at = text.index
        pdf = PdfText(text, headings=(
            PdfHeading("Abstract", 1, 10, "a section's name", start=at("Abstract")),
            PdfHeading("1 | INTRODUCTION", 1, 10, "bold", start=at("1 |")),
            PdfHeading("(a)", 1, 8, "bold", start=at("(a)")),
            PdfHeading("2 | METHODS", 1, 10, "bold", start=at("2 |")),
            PdfHeading("2.1 | Fish", 1, 10, "bold", start=at("2.1")),
            PdfHeading("REFERENCES", 2, 8, "bold", "starts the references (left out)"),
        ))
        sections = pdf_sections(pdf)
        self.assertEqual([s.path for s in sections], [
            ("Abstract",), ("1 INTRODUCTION",), ("2 METHODS",), ("2 METHODS", "2.1 Fish"),
        ])
        self.assertEqual(section_at(sections, at("(a)")).path, ("1 INTRODUCTION",))
        self.assertEqual(section_at(sections, at("Kept")).path, ("2 METHODS", "2.1 Fish"))
        self.assertIsNone(section_at(sections, 0))

    @staticmethod
    def _paths(*lines):
        """The sections of a text that is ``lines``, each read as a heading."""
        text = "\n".join(lines)
        starts = [text.index(line) for line in lines]
        pdf = PdfText(text, headings=tuple(PdfHeading(line, 1, 10, "bold", start=start)
                                           for line, start in zip(lines, starts)))
        return [s.path[-1] for s in pdf_sections(pdf)]

    def test_a_number_counts_only_in_a_paper_that_numbers_its_sections(self):
        self.assertEqual(self._paths("INTRODUCTION", "6 A B", "18 SMR=0.60M 25", "RESULTS"),
                         ["INTRODUCTION", "RESULTS"])

    def test_a_number_out_of_sequence_or_repeated_starts_no_section(self):
        self.assertEqual(
            self._paths("1 Introduction", "2 Methods", "2.1 Fish", "25 Fig. 7. Rates",
                        "3 Results", "3 Results", "4.1 Stray", "4 Discussion"),
            ["1 Introduction", "2 Methods", "2.1 Fish", "3 Results", "4 Discussion"])

    def test_a_section_the_conversion_missed_skips_a_number(self):
        self.assertEqual(self._paths("1 Introduction", "3 Results", "IV. Discussion"),
                         ["1 Introduction", "3 Results", "IV Discussion"])

    def test_a_converted_heading_says_where_it_starts_in_the_text(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_pdf(Path(folder) / "paper.pdf", [[
                Line(72, 60, "Methods", 11, True),
                Line(72, 80, "Fish were kept at 12 C."),
                Line(72, 110, "References", 11, True),
                Line(72, 130, "Smith J (2020) A cited work. J Tests 1:1-9."),
            ]])
            pdf = read_pdf_text(str(path))
        methods, references = pdf.headings
        self.assertEqual(pdf.text[methods.start:methods.start + 7], "Methods")
        self.assertIsNone(references.start)                       # left out of the text


if __name__ == "__main__":
    unittest.main()
