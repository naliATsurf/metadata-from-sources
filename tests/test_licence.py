"""Tests for telling licence files and the fields about the licence (metasource/router/licence.py)."""

import unittest

from metasource.router.licence import asks_for_licence, is_licence_file
from metasource.standards import FieldSpec


def _field(path, description=""):
    return FieldSpec(path=path, description=description, type="str", required=False)


class LicenceFileTest(unittest.TestCase):
    def test_a_licence_file_is_known_by_a_word_of_its_name(self):
        for name in ("LICENSE", "License.txt", "licence.md", "LICENSE-CC-BY-4.0.txt",
                     "data_license.txt", "COPYING", "Licenses", "bundle/LICENCE.pdf"):
            with self.subTest(name=name):
                self.assertTrue(is_licence_file(name))

    def test_a_name_with_licence_inside_a_word_is_not_one(self):
        for name in ("licensing_study.pdf", "README.md", "manuscript", "licenses/README.md"):
            with self.subTest(name=name):
                self.assertFalse(is_licence_file(name))


class AsksForLicenceTest(unittest.TestCase):
    def test_a_field_naming_the_licence_in_its_path_or_description_asks_for_it(self):
        self.assertTrue(asks_for_licence(_field("dataset_licence")))
        self.assertTrue(asks_for_licence(_field("license")))
        self.assertTrue(asks_for_licence(_field("reuse", "The licence the data is under")))

    def test_any_other_field_does_not(self):
        self.assertFalse(asks_for_licence(_field("title", "The title of the dataset")))


if __name__ == "__main__":
    unittest.main()
