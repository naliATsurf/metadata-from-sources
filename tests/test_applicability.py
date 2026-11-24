"""Tests for when a field applies (metasource/standards.py's ``applies_when``, and
metasource/extract/applicability.py): a standard's rules, checked as it is read, and a
field that does not apply told apart from one nothing states."""

import tempfile
import textwrap
import unittest
from pathlib import Path

from metasource.extract.applicability import apply_rules
from metasource.extract.record import (
    FILLED, NOT_APPLICABLE, NOT_STATED, VARIES, FieldValue, gaps_of,
)
from metasource.standards import read_standard, rule_text

STANDARD = """\
groups:
  method:
    description: How the experiment was carried out.
    groups:
      chamber:
        description: The respirometry chamber.
        applies_when: {trait_type: metabolic_rate}
fields:
  trait_type:
    type: str
    required: true
    description: The kind of trait.
    values: [development, fecundity, metabolic_rate]
  breathing:
    type: str
    description: What the animals breathed.
    values: [aquatic, aerial]
  aquatic:
    type: bool
    description: Whether the species lives in water.
  chamber_volume:
    type: float
    required: true
    group: method/chamber
    description: The chamber's volume.
  chamber_material:
    type: str
    group: method/chamber
    description: What the chamber is made of.
    applies_when: {breathing: [aquatic, aerial]}
  salinity:
    type: float
    description: Salinity of the water.
    applies_when: {aquatic: true}
"""


class StandardRuleTest(unittest.TestCase):
    """A rule is read, combined with its groups', and refused when it cannot be decided."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def _file(self, text):
        path = self.dir / "s.yaml"
        path.write_text(textwrap.dedent(text))
        return path

    def _refused(self, text):
        with self.assertRaises(ValueError) as caught:
            read_standard(self._file(text))
        return str(caught.exception)

    def test_a_field_takes_its_groups_rules_and_its_own(self):
        spec = {s.path: s for s in read_standard(self._file(STANDARD)).fields}
        self.assertEqual(spec["chamber_volume"].applies_when,
                         (("trait_type", ("metabolic_rate",)),))
        self.assertEqual(spec["chamber_material"].applies_when, (
            ("trait_type", ("metabolic_rate",)), ("breathing", ("aquatic", "aerial"))))
        self.assertEqual(spec["salinity"].applies_when, (("aquatic", (True,)),))
        self.assertEqual(spec["trait_type"].applies_when, ())
        # It reaches the field the pipeline reads.
        walked = {s.path: s for s in read_standard(self._file(STANDARD)).fields}
        self.assertEqual(walked["chamber_material"].applies_when,
                         spec["chamber_material"].applies_when)
        self.assertEqual(rule_text(spec["chamber_material"].applies_when),
                         "trait_type is metabolic_rate and breathing is aquatic or aerial")

    def test_a_field_the_standard_does_not_have_cannot_decide(self):
        self.assertIn("no field 'realm'", self._refused(STANDARD.replace(
            "applies_when: {aquatic: true}", "applies_when: {realm: marine}")))

    def test_only_a_field_with_listed_values_or_yes_or_no_can_decide(self):
        refused = self._refused(STANDARD.replace(
            "applies_when: {aquatic: true}", "applies_when: {chamber_material: glass}"))
        self.assertIn("lists no values and is no yes-or-no field", refused)

    def test_a_value_the_deciding_field_does_not_list_is_refused(self):
        refused = self._refused(STANDARD.replace(
            "{breathing: [aquatic, aerial]}", "{breathing: [aquatic, bimodal]}"))
        self.assertIn("'bimodal'", refused)
        self.assertIn("aquatic or aerial", refused)
        self.assertIn("use True or False", self._refused(STANDARD.replace(
            "applies_when: {aquatic: true}", "applies_when: {aquatic: yes please}")))

    def test_a_field_deciding_its_own_rule_is_refused(self):
        looped = STANDARD.replace(
            "    values: [aquatic, aerial]\n",
            "    values: [aquatic, aerial]\n    applies_when: {trait_type: metabolic_rate}\n",
        ).replace(
            "    values: [development, fecundity, metabolic_rate]\n",
            "    values: [development, fecundity, metabolic_rate]\n"
            "    applies_when: {breathing: aquatic}\n",
        )
        self.assertIn("depends on itself", self._refused(looped))

    def test_a_group_rule_is_written_as_a_mapping(self):
        self.assertIn("applies_when", self._refused(STANDARD.replace(
            "applies_when: {trait_type: metabolic_rate}", "applies_when: metabolic_rate")))


class ApplyRulesTest(unittest.TestCase):
    """After extraction: an empty field a rule fails is not applicable, and no gap."""

    def setUp(self):
        path = Path(tempfile.mkdtemp()) / "s.yaml"
        path.write_text(STANDARD)
        self.specs = read_standard(path).fields

    def _values(self, **given):
        values = {spec.path: FieldValue(spec.path, required=spec.required)
                  for spec in self.specs}
        for path, value in given.items():
            values[path] = value
        return values

    def test_an_empty_field_a_rule_fails_does_not_apply_and_is_no_gap(self):
        values = self._values(trait_type=FieldValue(
            "trait_type", required=True, value="development", status=FILLED))
        apply_rules(self.specs, values)
        volume = values["chamber_volume"]
        self.assertEqual(volume.status, NOT_APPLICABLE)
        self.assertEqual(volume.reason, "not applicable: trait_type is development; the "
                                        "standard applies it when trait_type is metabolic_rate")
        self.assertTrue(volume.required)
        self.assertNotIn("chamber_volume", [gap.field for gap in gaps_of(values)])
        # One that applies, or is not decided, stays as it was.
        self.assertEqual(values["salinity"].status, NOT_STATED)

    def test_a_value_stated_anyway_is_kept_and_said_to_be_unexpected(self):
        values = self._values(
            trait_type=FieldValue("trait_type", value="fecundity", status=FILLED),
            chamber_volume=FieldValue("chamber_volume", value=1.96, status=FILLED),
        )
        apply_rules(self.specs, values)
        volume = values["chamber_volume"]
        self.assertEqual((volume.status, volume.value), (FILLED, 1.96))
        self.assertIn("applies it only when trait_type is metabolic_rate, but trait_type "
                      "is fecundity, and a source states it", volume.reason)

    def test_a_rule_nothing_decides_changes_nothing(self):
        values = self._values()
        apply_rules(self.specs, values)
        self.assertTrue(all(value.status == NOT_STATED for value in values.values()))
        # A required field it leaves empty is still a gap.
        self.assertIn("chamber_volume", [gap.field for gap in gaps_of(values)])

    def test_every_condition_must_hold_and_one_of_several_values_will_do(self):
        values = self._values(
            trait_type=FieldValue("trait_type", value="metabolic_rate", status=FILLED),
            breathing=FieldValue("breathing", value=["aerial", "aquatic"], status=VARIES),
            aquatic=FieldValue("aquatic", value=False, status=FILLED),
        )
        apply_rules(self.specs, values)
        self.assertEqual(values["chamber_material"].status, NOT_STATED)
        self.assertEqual(values["chamber_volume"].status, NOT_STATED)
        self.assertEqual(values["salinity"].status, NOT_APPLICABLE)
        self.assertIn("aquatic is false; the standard applies it when aquatic is true",
                      values["salinity"].reason)


if __name__ == "__main__":
    unittest.main()
