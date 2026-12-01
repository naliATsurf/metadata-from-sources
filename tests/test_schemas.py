"""Tests for schemas read from YAML files (see metasource/schemas.py).

Every schema is a file, kept with the data rather than in the code: one in
data/schemas is passed by its name, any other by its path. Either way it must read
as the same fields, and say clearly what is wrong with it when it cannot be read.
"""

import dataclasses
import os
import tempfile
import re
import unittest
from pathlib import Path
from typing import Dict, Optional

from metasource.pipelines.catalog import DEFAULT_BUNDLE, resolve_directory
from metasource.pipelines.routing import route
from metasource.schemas import is_schema_file, read_schema, schema_names
from metasource.tools.base import clear_registry

SCHEMA = """\
name: survey_basic
fields:
  title:
    type: str
    required: true
    description: Title of the dataset
  record_count:
    type: int
    description: The number of observation records
  spatial_coverage:
    type: dict[str, float]
    description: Geographic bounding box with keys min_lat, min_lon, max_lat, max_lon
"""


class SchemaFileTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        clear_registry()

    def write(self, text: str, name: str = "survey.yaml") -> str:
        path = self.dir / name
        path.write_text(text)
        return str(path)

    def test_a_file_reads_as_its_fields_with_their_types_and_optionality(self):
        fields = read_schema(self.write(SCHEMA)).fields
        self.assertEqual([spec.path for spec in fields],
                         ["title", "record_count", "spatial_coverage"])
        title, count, coverage = fields
        self.assertEqual((title.annotation, title.required, title.description),
                         (str, True, "Title of the dataset"))
        self.assertEqual((count.annotation, count.required), (Optional[int], False))
        self.assertEqual(coverage.annotation, Optional[Dict[str, float]])
        # The type as the models are shown it.
        self.assertEqual([spec.type for spec in fields], ["str", "Optional[int]", "Optional[dict]"])
        with self.assertRaises(dataclasses.FrozenInstanceError):
            title.path = "changed"

    def test_a_file_is_read_again_only_once_it_has_changed(self):
        path = self.write(SCHEMA)
        first = read_schema(path)
        self.assertIs(read_schema(path), first)
        Path(path).write_text(SCHEMA.replace("Title of the dataset", "The dataset's title"))
        os.utime(path, ns=(1, 1))     # a changed file need not change its size
        self.assertEqual(read_schema(path).fields[0].description, "The dataset's title")

    def test_the_name_comes_from_the_file_or_its_file_name(self):
        self.assertEqual(read_schema(self.write(SCHEMA)).name, "survey_basic")
        unnamed = self.write(SCHEMA.replace("name: survey_basic\n", ""), "plain.yml")
        self.assertEqual(read_schema(unnamed).name, "plain")
        self.assertEqual(read_schema("quickstart").name, "quickstart")

    def test_a_name_is_read_from_the_schemas_folder(self):
        self.assertFalse(is_schema_file("quickstart"))
        self.assertIn("quickstart", schema_names())
        # What a plan records it as, which a plan saved by an earlier version recorded too.
        self.assertEqual(read_schema("quickstart").schema_name, "QuickstartMetadata")

    def test_an_unknown_name_lists_the_schemas_there_are(self):
        with self.assertRaisesRegex(ValueError, "Unknown schema 'no_such_schema'.*quickstart"):
            read_schema("no_such_schema")

    def test_a_mistake_names_the_field_it_is_in(self):
        for text, expected in (
            (SCHEMA.replace("type: int", "type: integer"), "'record_count' has type"),
            (SCHEMA.replace("    description: Title of the dataset\n", ""),
             "'title' needs a description"),
            ("name: empty\n", "non-empty `fields`"),
        ):
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(ValueError, expected):
                    read_schema(self.write(text))

    def test_a_missing_file_says_so(self):
        with self.assertRaisesRegex(ValueError, "No schema file"):
            read_schema(str(self.dir / "missing.yaml"))

    def test_a_schema_passed_by_path_routes_like_one_passed_by_name(self):
        field_plan = route(resolve_directory(DEFAULT_BUNDLE), self.write(SCHEMA))
        self.assertEqual(
            set(field_plan.routings), {"title", "record_count", "spatial_coverage"}
        )


LOOKED_UP = """\
name: taxa
fields:
  species:
    type: list[str]
    description: The scientific name of every species recorded
    link_to:
      registry: catalogue_of_life
  genera:
    type: list[str]
    description: The genus of every species recorded
    fill_from: {field: species, take: genus}
"""


class LookupDeclarationTest(unittest.TestCase):
    """What a schema looks up for a field: its own value linked to an entry
    (``link_to``), or a part of another field's entry filling it (``fill_from``)."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def write(self, text: str) -> str:
        path = self.dir / "taxa.yaml"
        path.write_text(text)
        return str(path)

    def test_the_lookup_travels_on_the_field(self):
        from metasource.registries import Lookup

        specs = {s.path: s for s in read_schema(self.write(LOOKED_UP)).fields}
        self.assertEqual(specs["species"].lookup, Lookup((("catalogue_of_life",),)))
        self.assertTrue(specs["species"].lookup.links)
        # A field filled from another's entry is asked in that field's registries.
        self.assertEqual(specs["genera"].lookup,
                         Lookup((("catalogue_of_life",),), "species", "genus"))

    def test_a_schema_written_with_lookup_reads_as_the_two_keys(self):
        from metasource.registries import Lookup
        from metasource.schemas import read_schema

        legacy = LOOKED_UP.replace("link_to:", "lookup:").replace(
            "fill_from: {field: species, take: genus}", "lookup: {from: species, take: genus}")
        spec = {s.path: s for s in read_schema(self.write(legacy)).fields}
        self.assertEqual(spec["species"].lookup, Lookup((("catalogue_of_life",),)))
        self.assertEqual(spec["genera"].lookup,
                         Lookup((("catalogue_of_life",),), "species", "genus"))

    def test_registries_named_in_a_list_are_preferred_in_its_order(self):

        text = LOOKED_UP.replace("registry: catalogue_of_life",
                                 "registry: [catalogue_of_life, ncbi_taxonomy]")
        specs = {s.path: s for s in read_schema(self.write(text)).fields}
        self.assertEqual(specs["genera"].lookup.tiers,
                         (("catalogue_of_life",), ("ncbi_taxonomy",)))

    def test_registries_sharing_an_order_are_one_tier(self):

        text = LOOKED_UP.replace("    link_to:\n      registry: catalogue_of_life\n",
                                 "    link_to: [[catalogue_of_life, ncbi_taxonomy]]\n")
        specs = {s.path: s for s in read_schema(self.write(text)).fields}
        self.assertEqual(specs["species"].lookup.tiers, (("catalogue_of_life", "ncbi_taxonomy"),))

    def test_a_link_takes_its_group_s_registries_else_the_schema_s_unless_it_names_its_own(self):
        from metasource.schemas import read_schema

        text = """\
registry: ncbi_taxonomy
groups:
  taxonomy:
    description: The taxonomic hierarchy
    registry: [[catalogue_of_life, ncbi_taxonomy]]
    groups:
      ranks: The ranks above the species
fields:
  species: {type: str, description: The species, group: taxonomy/ranks, link_to: true}
  host: {type: str, description: The host species, link_to: true}
  parasite:
    type: str
    description: The parasite species
    group: taxonomy
    link_to: catalogue_of_life
  genus:
    type: str
    description: The genus
    fill_from: {field: species, take: genus}
"""
        path = self.write(text)
        spec = {s.path: s for s in read_schema(path).fields}
        self.assertEqual(
            {name: (spec[name].lookup.tiers, spec[name].lookup_scope)
             for name in ("species", "host", "parasite", "genus")},
            {"species": ((("catalogue_of_life", "ncbi_taxonomy"),), "group taxonomy"),
             "host": ((("ncbi_taxonomy",),), "schema"),
             "parasite": ((("catalogue_of_life",),), "field"),
             # The genus is asked where the species is.
             "genus": ((("catalogue_of_life", "ncbi_taxonomy"),), "group taxonomy")},
        )
        self.assertEqual(read_schema(path).registries, {
            "": (("ncbi_taxonomy",),), "taxonomy": (("catalogue_of_life", "ncbi_taxonomy"),)})

    def test_a_mistaken_lookup_names_the_field_and_what_is_wrong(self):
        for old, new, expected in (
            ("registry: catalogue_of_life", "registry: atlas",
             "field 'species' names 'atlas'; use one of catalogue_of_life"),
            ("take: genus", "take: colour", "'genera' takes 'colour' from Catalogue of Life"),
            ("field: species", "field: specimen",
             "the genus of 'specimen', which is not another field of this schema whose "
             "own value is linked"),
            ("field: species", "field: genera", "the genus of 'genera', which is not another"),
            ("{field: species, take: genus}", "{field: species}", "give it `field`"),
            ("{field: species, take: genus}",
             "{field: species, take: genus, registry: ncbi_taxonomy}",
             "so it is asked in that field's registries; name them there"),
            ("    link_to:\n      registry: catalogue_of_life\n", "",
             "the genus of 'species', which names no registry, nor do its group or the "
             "schema: give 'species' `link_to: {registry: …}`"),
            ("    link_to:\n      registry: catalogue_of_life\n", "    link_to: true\n",
             "'species' links to no registry: name one on `link_to`"),
            ("    link_to:\n      registry: catalogue_of_life\n",
             "    link_to: catalogue_of_life\n    fill_from: {field: x, take: genus}\n",
             "'species' has link_to and fill_from; give it one"),
            ("registry: catalogue_of_life", "registry: [catalogue_of_life, atlas]",
             "field 'species' names 'atlas'"),
            ("registry: catalogue_of_life", "registry: [catalogue_of_life, catalogue_of_life]",
             "each once"),
            ("registry: catalogue_of_life", "registry: []", "as one, or a list of tiers"),
        ):
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(ValueError, re.escape(expected)):
                    read_schema(self.write(LOOKED_UP.replace(old, new)))

    def test_the_schema_s_views_say_which_fields_link_and_which_fill(self):
        from rich.console import Console

        from demo.pages.schema_viewer import fields_of
        from metasource.cli.display import print_schema
        from metasource.schemas import read_schema

        console = Console(record=True, width=200)
        print_schema(self.write(LOOKED_UP), console)
        said = console.export_text()
        self.assertIn("(looked up in Catalogue of Life)", said)
        self.assertIn("(the genus of species, looked up in Catalogue of Life)", said)
        rows = fields_of(read_schema(self.write(LOOKED_UP)).fields)
        self.assertEqual(list(rows["links to"]), ["Catalogue of Life", ""])
        self.assertEqual(list(rows["fills from"]), ["", "genus of species (Catalogue of Life)"])
        self.assertEqual(list(rows["description"]), [
            "The scientific name of every species recorded",
            "The genus of every species recorded",
        ])

    def test_a_field_others_take_from_is_linked_where_its_group_says(self):
        from metasource.registries import Lookup
        from metasource.schemas import read_schema

        text = """\
groups:
  taxonomy: {description: The taxonomic hierarchy, registry: ncbi_taxonomy}
fields:
  species: {type: str, description: The species, group: taxonomy}
  genus: {type: str, description: The genus, fill_from: {field: species, take: genus}}
"""
        spec = {s.path: s for s in read_schema(self.write(text)).fields}
        self.assertEqual((spec["species"].lookup, spec["species"].lookup_scope),
                         (Lookup((("ncbi_taxonomy",),)), "group taxonomy"))
        self.assertEqual(spec["genus"].lookup.tiers, (("ncbi_taxonomy",),))

    def test_a_field_filled_from_a_field_that_is_filled_itself_is_refused(self):
        chained = LOOKED_UP + (
            "  family:\n"
            "    type: str\n"
            "    description: The family\n"
            "    fill_from: {field: genera, take: family}\n"
        )
        with self.assertRaisesRegex(ValueError, "the family of 'genera', which is not another"):
            read_schema(self.write(chained))


GROUPED = """\
name: grouped
groups:
  identifier: Persistent identifier of the dataset
  condition:
    description: The conditions the animals were kept and tested in
    groups:
      test: The conditions during the measurement
  creator: Who made the dataset
fields:
  doi:
    type: str
    description: The dataset's DOI
    group: identifier
  temperature:
    type: float
    description: The temperature during the test
    group: condition/test
  notes:
    type: str
    description: Anything else
"""


class NoteTest(unittest.TestCase):
    """A field's note tells the models what to look for, beside its description."""

    TEXT = """\
fields:
  population_label:
    type: str
    description: unit of observation
    note: >-
      Whether each record is one individual (ind_measure) or a population
      aggregate (pop_measure).
  title:
    type: str
    description: Title of the dataset
"""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def write(self, text: str) -> str:
        path = self.dir / "noted.yaml"
        path.write_text(text)
        return str(path)

    def test_a_note_travels_to_the_field_and_is_shown_to_the_models(self):
        from metasource.router.judge import field_lines

        specs = read_schema(self.write(self.TEXT)).fields
        note = ("Whether each record is one individual (ind_measure) or a population "
                "aggregate (pop_measure).")
        self.assertEqual([s.note for s in specs], [note, None])
        self.assertEqual(field_lines(specs).splitlines(), [
            "- population_label (Optional[str]) — unit of observation",
            f"    Note: {note}",
            "- title (Optional[str]) — Title of the dataset",
        ])

    def test_the_schema_viewer_shows_each_field_s_note(self):
        from demo.pages.schema_viewer import fields_of
        from metasource.schemas import read_schema

        rows = fields_of(read_schema(self.write(self.TEXT)).fields)
        self.assertEqual(list(rows["note"])[1], "")
        self.assertTrue(list(rows["note"])[0].startswith("Whether each record"))

    def test_every_model_role_is_told_to_follow_a_field_s_note(self):
        from metasource.extract.arbiter import PROMPT as arbiter
        from metasource.router.column_matcher import PROMPT as column_matcher
        from metasource.router.judge import FIELD_GUIDANCE
        from metasource.router.passage_reader import PROMPT as passage_reader
        from metasource.router.tool_matcher import PROMPT as tool_matcher

        for name, prompt in (("column matcher", column_matcher), ("tool matcher", tool_matcher),
                             ("passage reader", passage_reader), ("arbiter", arbiter)):
            with self.subTest(role=name):
                self.assertIn(FIELD_GUIDANCE + "FIELDS:", prompt)

    def test_a_note_that_is_not_text_says_so(self):
        with self.assertRaisesRegex(ValueError, "'title' has a note; make it a line of text"):
            read_schema(self.write(self.TEXT + "    note: ['a', 'b']\n"))


class GeneratedNoteTest(unittest.TestCase):
    """What a tool or an assistant wrote about a field: kept apart from what the
    schema's authors wrote, shown to them, and never to the models."""

    TEXT = """\
groups:
  condition:
    description: The conditions
    groups:
      test:
        description: The conditions during the test
        generated_note: Written by an assistant; the data model defines no phase.
fields:
  test_temperature:
    type: float
    group: condition/test
    description: temperature value of the condition
    generated_note: In degrees Celsius.
  title:
    type: str
    description: Title of the dataset
"""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def write(self, text: str) -> str:
        path = self.dir / "generated.yaml"
        path.write_text(text)
        return str(path)

    def test_it_is_kept_beside_the_description_and_never_shown_to_the_models(self):
        from metasource.router.judge import field_lines
        from metasource.schemas import read_schema

        path = self.write(self.TEXT)
        spec = {s.path: s for s in read_schema(path).fields}
        self.assertEqual(spec["test_temperature"].description,
                         "temperature value of the condition")
        self.assertEqual(spec["test_temperature"].generated_note, "In degrees Celsius.")
        lines = field_lines(read_schema(path).fields)
        self.assertNotIn("Celsius", lines)

    def test_the_schema_s_views_show_it_in_a_column_of_its_own(self):
        from rich.console import Console

        from demo.pages.schema_viewer import fields_of
        from metasource.cli.display import print_schema
        from metasource.schemas import read_schema

        rows = fields_of(read_schema(self.write(self.TEXT)).fields)
        self.assertEqual(list(rows["generated note"]), ["In degrees Celsius.", ""])
        # The authors' note has its column too, empty until they write one.
        self.assertEqual(list(rows["note"]), ["", ""])
        console = Console(record=True, width=200)
        print_schema(self.write(self.TEXT), console)
        self.assertIn("Generated note: In degrees Celsius.", console.export_text())

    def test_one_that_is_not_text_says_so(self):
        for text, expected in (
            (self.TEXT.replace("generated_note: In degrees Celsius.", "generated_note: []"),
             "field 'test_temperature' has a generated note; make it a line of text"),
            (self.TEXT.replace("generated_note: Written", "generated_note: ''\n        x: Written"),
             "group 'condition/test' takes a description, a generated note"),
        ):
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(ValueError, re.escape(expected)):
                    read_schema(self.write(text))


class VocabularyDeclarationTest(unittest.TestCase):
    """A field's controlled vocabulary: its terms, each with its definition or none."""

    TEXT = """\
fields:
  trait_name:
    type: str
    description: the trait measured
    values:
      development: time or rate of development
      fecundity: reproductive output
      metabolic_rate:
  labels:
    type: list[str]
    description: labels
    values: [a, b]
"""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def write(self, text: str) -> str:
        path = self.dir / "vocabulary.yaml"
        path.write_text(text)
        return str(path)

    def test_the_terms_travel_to_the_field_and_are_shown_to_the_models(self):
        from metasource.router.judge import field_line

        specs = {s.path: s for s in read_schema(self.write(self.TEXT)).fields}
        self.assertEqual(specs["trait_name"].terms, ["development", "fecundity", "metabolic_rate"])
        self.assertEqual(specs["labels"].values, (("a", None), ("b", None)))
        self.assertEqual(field_line(specs["trait_name"]).splitlines()[1],
                         "    Allowed values: development (time or rate of development); "
                         "fecundity (reproductive output); metabolic_rate")

    def test_the_schema_viewer_shows_the_values_a_field_takes(self):
        from demo.pages.schema_viewer import fields_of
        from metasource.schemas import read_schema

        rows = fields_of(read_schema(self.write(self.TEXT)).fields)
        self.assertEqual(list(rows["allowed values"]),
                         ["development · fecundity · metabolic_rate", "a · b"])

    def test_a_mistaken_vocabulary_names_the_field_and_what_is_wrong(self):
        for old, new, expected in (
            ("    type: str\n    description: the trait measured",
             "    type: int\n    description: the trait measured",
             "only a text field, or a list of text, takes values"),
            ("values: [a, b]", "values: [a, A]", "give each term once, however it is written"),
            ("values: [a, b]", "values: 3", "list its terms, or map each term to its definition"),
        ):
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(ValueError, expected):
                    read_schema(self.write(self.TEXT.replace(old, new)))


class VocabulariesTest(unittest.TestCase):
    """Ontologies proposed for the schema, a property or a field: declared, not yet
    used to check values."""

    TEXT = """\
vocabularies:
  UO: https://example.org/uo
groups:
  trait:
    description: The measured variable
    vocabularies:
      GO: {url: https://example.org/go, note: Biological Process terms; proposed}
fields:
  trait_name:
    type: str
    description: the trait measured
    group: trait
    vocabularies: {PATO: https://example.org/pato}
"""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def write(self, text: str) -> str:
        path = self.dir / "vocabularies.yaml"
        path.write_text(text)
        return str(path)

    def test_each_scope_s_vocabularies_are_read_with_their_url_and_note(self):
        from metasource.schemas import read_schema

        self.assertEqual(read_schema(self.write(self.TEXT)).vocabularies, {
            "": {"UO": {"url": "https://example.org/uo", "note": ""}},
            "trait": {"GO": {"url": "https://example.org/go",
                             "note": "Biological Process terms; proposed"}},
        })

    def test_a_field_uses_a_vocabulary_only_by_linking_to_it(self):
        from demo.pages.schema_viewer import fields_of
        from metasource.schemas import read_schema

        text = self.TEXT + (
            "  habitat:\n"
            "    type: str\n"
            "    description: the habitat\n"
            "    group: trait\n"
            "    link_to: {vocabulary: GO, under: GO:0008150}\n"
            "  unit:\n"
            "    type: str\n"
            "    description: the unit\n"
            "    link_to: UO\n"
        )
        spec = {s.path: s for s in read_schema(self.write(text)).fields}
        # Declared on its group, but not linked to: none.
        self.assertIsNone(spec["trait_name"].vocabulary)
        habitat = spec["habitat"]
        self.assertEqual((habitat.vocabulary.name, habitat.vocabulary_scope, habitat.vocabulary.under),
                         ("GO", "group trait", "GO:0008150"))
        self.assertEqual(spec["unit"].vocabulary_scope, "schema")
        self.assertEqual(list(fields_of(list(spec.values()))["links to"]),
                         ["", "GO, under GO:0008150", "UO"])

    def test_a_vocabulary_declared_on_another_property_can_be_linked_to(self):
        from metasource.schemas import read_schema

        text = self.TEXT + ("  unit:\n    type: str\n    description: the unit\n"
                            "    link_to: {vocabulary: GO}\n")
        [unit] = [s for s in read_schema(self.write(text)).fields if s.path == "unit"]
        self.assertEqual(unit.vocabulary_scope, "group trait")

    def test_a_link_to_a_vocabulary_the_schema_does_not_declare_says_so(self):
        text = self.TEXT + ("  unit:\n    type: str\n    description: the unit\n"
                            "    link_to: {vocabulary: ENVO}\n")
        with self.assertRaisesRegex(ValueError, "links to 'ENVO', which the schema declares"):
            read_schema(self.write(text))

    def test_the_schema_viewer_lists_them_by_scope_as_links(self):
        from demo.pages.schema_viewer import vocabulary_lines
        from metasource.schemas import read_schema

        path = self.write(self.TEXT)
        self.assertEqual(vocabulary_lines(read_schema(path)), [
            "the schema · [UO](https://example.org/uo)",
            "trait · [GO](https://example.org/go) — Biological Process terms; proposed",
        ])
        linked = path.replace(".yaml", "_linked.yaml")
        Path(linked).write_text(self.TEXT + ("  unit:\n    type: str\n    description: the "
                                             "unit\n    link_to: UO\n"))
        self.assertEqual(vocabulary_lines(read_schema(linked))[0],
                         "the schema · [UO](https://example.org/uo) · linked by `unit`")

    def test_a_vocabulary_without_a_url_says_so(self):
        with self.assertRaisesRegex(ValueError, "vocabulary 'GO' needs a url"):
            read_schema(self.write(self.TEXT.replace(
                "{url: https://example.org/go, note:", "{note:")))


class GroupTest(unittest.TestCase):
    """Fields grouped into properties, which may hold properties of their own."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def write(self, text: str) -> str:
        path = self.dir / "grouped.yaml"
        path.write_text(text)
        return str(path)

    def test_each_property_is_read_by_its_path_with_its_definition(self):
        from metasource.schemas import read_schema

        self.assertEqual(read_schema(self.write(GROUPED)).groups, {
            "identifier": "Persistent identifier of the dataset",
            "condition": "The conditions the animals were kept and tested in",
            "condition/test": "The conditions during the measurement",
            "creator": "Who made the dataset",
        })

    def test_a_field_s_group_travels_to_its_spec_and_a_field_may_have_none(self):

        specs = {s.path: s for s in read_schema(self.write(GROUPED)).fields}
        self.assertEqual((specs["doi"].group, specs["temperature"].group, specs["notes"].group),
                         ("identifier", "condition/test", None))

    def test_a_schema_needs_no_groups(self):
        from metasource.schemas import read_schema

        path = self.write(SCHEMA)
        self.assertEqual(read_schema(path).groups, {})
        self.assertTrue(all(spec.group is None for spec in read_schema(path).fields))

    def test_a_group_s_path_reads_as_its_properties(self):
        from metasource.schemas import group_label

        self.assertEqual(group_label("condition/test"), "condition › test")

    def test_a_mistaken_group_names_the_field_or_property_and_what_is_wrong(self):
        for old, new, expected in (
            ("group: condition/test", "group: condition/acclimation",
             "'temperature' is in group 'condition/acclimation', which `groups` does not"),
            ("group: condition/test", "group: test", "'temperature' is in group 'test'"),
            ("  creator: Who made the dataset", "  creator: ''", "'creator' needs a definition"),
            ("    groups:\n", "    notes: x\n    groups:\n",
             r"'condition' takes a description, a generated note, a registry, vocabularies, "
             r"when its fields apply \(applies_when\), whether it repeats"),
        ):
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(ValueError, expected):
                    read_schema(self.write(GROUPED.replace(old, new)))

    def test_the_schema_s_views_show_each_field_s_property_and_those_without_a_field(self):
        from rich.console import Console

        from demo.pages.schema_viewer import fields_of
        from metasource.cli.display import print_schema
        from metasource.schemas import read_schema

        console = Console(record=True, width=200)
        print_schema(self.write(GROUPED), console)
        printed = console.export_text()
        self.assertIn("condition › test", printed)
        rows = fields_of(read_schema(self.write(GROUPED)).fields)
        self.assertEqual(list(rows["property"]), ["identifier", "condition › test", ""])


class GuideTest(unittest.TestCase):
    """The schemas the guide to writing one shows whole read as it says they do."""

    def test_every_whole_schema_in_the_guide_reads(self):
        guide = (Path(__file__).resolve().parents[1] / "docs" / "guides" / "schema.md").read_text()
        whole = [block for block in re.findall(r"```yaml\n(.*?)```", guide, re.S)
                 if re.match(r"(name|fields):", block) and "..." not in block]
        self.assertGreaterEqual(len(whole), 2)
        with tempfile.TemporaryDirectory() as folder:
            for number, block in enumerate(whole):
                path = Path(folder) / f"shown_{number}.yaml"
                path.write_text(block)
                with self.subTest(block=block.splitlines()[0]):
                    self.assertTrue(read_schema(path).fields)

    def test_the_smallest_schema_is_one_text_field_named_by_its_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "smallest.yaml"
            path.write_text("fields:\n  title:\n    description: Title of the dataset\n")
            schema = read_schema(path)
        [field] = schema.fields
        # Text, and not required: it may be left without a value.
        self.assertEqual((schema.name, field.path, field.annotation, field.required),
                         ("smallest", "title", Optional[str], False))


if __name__ == "__main__":
    unittest.main()
