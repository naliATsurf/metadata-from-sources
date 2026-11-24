"""Finding a quoted sentence in its text: exactly, or found but not exact, or not at all."""

import unittest

from metasource.router.quotes import Located, locate_quote

#: As a PDF's conversion gives it: the hyphen of "well-aerated" dropped at a line end, the
#: degree sign a glyph with no character, "fish" set with a ligature.
TEXT = ("Fish were reared in the lab. The wellaerated tank was held at 18 C under a "
        "14:10 h light:dark cycle. The ﬁsh were fed daily.")


class LocateQuoteTest(unittest.TestCase):
    def _found(self, quote):
        located = locate_quote(quote, TEXT)
        self.assertIsNotNone(located, quote)
        return TEXT[located.start:located.end], located.exact

    def test_a_quote_as_written_is_exact(self):
        self.assertEqual(self._found("The wellaerated tank was held at 18 C"),
                         ("The wellaerated tank was held at 18 C", True))

    def test_a_full_stop_added_where_a_sentence_was_cut_is_still_exact(self):
        self.assertEqual(self._found("Fish were reared in the lab."),
                         ("Fish were reared in the lab.", True))
        self.assertEqual(self._found("The wellaerated tank was held at 18 C."),
                         ("The wellaerated tank was held at 18 C", True))

    def test_another_case_or_spacing_is_found_but_not_exact(self):
        self.assertEqual(self._found("the WELLAERATED tank"), ("The wellaerated tank", False))
        self.assertEqual(self._found("held at\n18 C"), ("held at 18 C", False))

    def test_what_is_not_a_letter_or_digit_is_set_aside_but_not_exact(self):
        quote = "The well-aerated tank was held at 18°C under a 14:10 h light:dark cycle."
        self.assertEqual(self._found(quote), (
            "The wellaerated tank was held at 18 C under a 14:10 h light:dark cycle", False))
        self.assertEqual(self._found("The fish were fed daily."),
                         ("The ﬁsh were fed daily", False))

    def test_a_quote_whose_words_differ_is_not_found(self):
        self.assertIsNone(locate_quote("The tank was kept at 18 C", TEXT))
        # "..." for words the text has between the two.
        self.assertIsNone(locate_quote("The wellaerated tank ... under a 14:10 h",
                                       TEXT))

    def test_a_fragment_of_a_word_is_not_a_word(self):
        self.assertIsNone(locate_quote("ell-aerated tank", TEXT))

    def test_nothing_to_find(self):
        self.assertIsNone(locate_quote("", TEXT))
        self.assertIsNone(locate_quote(None, TEXT))
        self.assertEqual(locate_quote("reared", TEXT), Located(10, 16, True))


if __name__ == "__main__":
    unittest.main()
