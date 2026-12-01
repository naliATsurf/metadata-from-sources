# Writing a schema

A schema lists the fields a record fills: what a run looks for in a dataset's files. It
is one YAML file. You write it once, and use it for every dataset it fits.

This page gives the format: where the file goes, every key it can hold, and how to write
each one. Its examples are from `data/schemas/quickstart.yaml`, the schema written for
the sample deposit, which uses every key.

## Where the file goes

- **On the command line**, put it in `data/schemas/` and pass it by its name
  (`--schema my_schema`), or pass its path from anywhere else
  (`--schema path/to/my_schema.yaml`). `metasource schema` lists the schemas in
  `data/schemas/`.
- **In the app**, put it in `data/schemas/`, or in the **Schemas** folder of your own
  storage ([Data storage](demo.md)). The Pipeline page offers it under **Your metadata
  schema**.

Git ignores `data/schemas/`, except `quickstart.yaml`, so your schemas stay private.

## The smallest schema

```yaml
fields:
  title:
    description: Title of the dataset
```

This is a complete schema: one field, holding text, not required, and found by its
description. The schema's name is the file's name.

A schema of a few fields, each with a type and whether it is required:

```yaml
name: my_schema
fields:
  title:
    type: str
    required: true
    description: Title of the dataset
  record_count:
    type: int
    description: The number of measurement records in the data
  acclimated:
    type: bool
    description: Whether the animals were acclimated to set conditions before the assay
```

## Every key at a glance

```yaml
name: my_schema                   # optional; defaults to the file name
registry: [...]                   # optional: registries a field's link_to: true asks
vocabularies:                     # optional: ontologies a field can link to
  UO: {url: ..., note: ...}
groups:                           # optional: properties the fields are grouped in
  geography: Where the samples were taken     # a description alone, or:
  condition:
    description: ...
    groups: {...}                 # properties of its own
    applies_when: {field: value}  # every field in it applies only when ...
    repeats: true                 # a dataset can have several
    identified_by: [field, ...]   # the fields that tell one from another
    records_from_data: {field: value}
fields:
  my_field:
    description: ...              # the only key a field must have
    type: str                     # str, int, float, bool, list[str], dict[str, float]
    required: false
    note: ...                     # your guidance to the models
    generated_note: ...           # what a tool or an assistant wrote; no model sees it
    values: {term: definition}    # the only values it takes
    group: condition              # the property it belongs to, by its path
    applies_when: {field: value}  # it applies only when ...
    link_to: catalogue_of_life    # the registry entry, or ontology term, its value is
    fill_from: {field: species, take: genus}  # filled from another field's entry
```

### The file

| Key | Required | What it holds |
|---|---|---|
| `fields` | yes | The fields, by name. |
| `name` | no | The schema's name. Defaults to the file's name. |
| `groups` | no | The properties the fields are grouped in ([Properties](#properties-fields-that-belong-together)). |
| `registry` | no | The public registries a field's `link_to: true` asks ([Fields looked up in public registries](#fields-looked-up-in-public-registries)). |
| `vocabularies` | no | The ontologies a field can link to, each with its `url` and a `note`. |

### A field

| Key | Default | What it does |
|---|---|---|
| `description` | — | What the field asks for. A field must have one: it is what the field is matched on, and what every model is shown ([The description](#the-description-the-question-you-want-answered)). |
| `type` | `str` | What the value is ([Types](#types)). |
| `required` | `false` | A required field nothing answers is reported as a gap in the record. |
| `note` | none | Your guidance to the models: what the field means, which values to look for, how they are written ([A note](#a-note-what-you-know)). |
| `generated_note` | none | What a tool or an assistant wrote about the field. No model is shown it ([A note someone else wrote](#a-note-someone-else-wrote)). |
| `values` | none | The only values the field takes, each with its definition ([Listed values](#listed-values)). Only for `str` and `list[str]`. |
| `group` | none | The property the field belongs to, by its path: `condition`, or `condition/test` for a property inside another. |
| `applies_when` | none | When the field applies: a field and the value, or one of the values, it must hold ([A field that applies only to some datasets](#a-field-that-applies-only-to-some-datasets)). |
| `link_to` | none | The registries, or the ontology, the field's own value is looked up in. |
| `fill_from` | none | Another field's registry entry, and the part of it that fills this field. |
| `vocabularies` | none | Ontologies declared on this field alone, as on the file. |

### A property

A property, under `groups`, can be written as its description alone
(`geography: Where the samples were taken`), or with any of these keys:

| Key | What it does |
|---|---|
| `description` | What the property is. For one that repeats, it is what a model is told one record is. |
| `groups` | Properties of its own. |
| `applies_when` | When every field in it applies. A field's own rule adds to it. |
| `repeats` | `true` when a dataset can have several: several conditions, several sites. |
| `identified_by` | For one that repeats: the fields that tell one record from another. |
| `records_from_data` | For one that repeats: what a record found in the data holds until a source says otherwise. |
| `registry` | The public registries the `link_to: true` of a field in it asks. |
| `vocabularies` | Ontologies declared on the property. |
| `generated_note` | What a tool or an assistant wrote about it. |

### Types

| Type | Holds | A value |
|---|---|---|
| `str` | text | `Gammarus duebeni` |
| `int` | a whole number | `42` |
| `float` | a number | `0.5` |
| `bool` | yes or no | `true` |
| `list[str]` | several texts | `[Gammarus duebeni, Gammarus zaddachi]` |
| `dict[str, float]` | named numbers | `{min_lat: 53.1, max_lat: 53.4}` |

## Writing each part

### The description: the question you want answered

The description is what a field is matched on: the router compares it with the columns
and the documents, and every model is shown it. Write it as the question you want
answered, in the words a dataset's documentation would use. "The number of individuals
counted" finds its column; "population size" may not. Say what the value is about, and
its unit when that matters.

```{literalinclude} ../../data/schemas/quickstart.yaml
:language: yaml
:start-at: doi:
:end-before: "# Structural"
:prepend: "fields:"
```

### A note: what you know

A `note` is your guidance to every model that reads the files: what the field means,
which values to look for, how they are written, what to leave out. Each model is told to
follow it. It is how you teach the models something about your field without changing
the code. Keep the description short, and put the detail here: without a model, the
description alone is matched.

```{literalinclude} ../../data/schemas/quickstart.yaml
:language: yaml
:start-at: species:
:end-before: body_mass_units:
:prepend: "fields:"
```

### Listed values

`values` is the list of values a field takes, each with its definition, or a plain list
of terms. Every model is shown the list, and asked for the term a source *means*: "the
critical thermal maximum" gives `thermal_tolerance`. A value written differently from a term is written
as the term; a value outside the list is invalid, and kept as the source gave it. Only a
`str` field, or a `list[str]` field, takes listed values.

```{literalinclude} ../../data/schemas/quickstart.yaml
:language: yaml
:start-at: traits_measured:
:end-before: "# Applies only when"
:prepend: "fields:"
```

### A note someone else wrote

`generated_note` holds what a tool or an assistant wrote about a field or a property: a
unit it assumed, a definition, a term it suggests. It keeps the description and the note
yours. No model is shown it. Move it into `note` once you stand behind it.

```{literalinclude} ../../data/schemas/quickstart.yaml
:language: yaml
:start-at: ramp_rate:
:end-before: "# Nothing answers this"
:prepend: "fields:"
```

### Properties: fields that belong together

`groups` names the properties a schema's fields are grouped in, each with its
description, and a field's `group` puts it in one. A property can hold properties of its
own: a field's `group` is then a path, `condition/test`. Groups organise the fields — the
Schema viewer and the Record tab show them under their property — and change nothing
about how a field is answered. A schema needs no groups at all.

```{literalinclude} ../../data/schemas/quickstart.yaml
:language: yaml
:start-at: groups:
:end-before: acclimation:
```

### A field that applies only to some datasets

`applies_when` says when a field applies: a field that decides it, and the value, or a
list of the values, it must hold. On a property, it covers every field in it. Only a
field with listed values, or a `bool` field, can decide, so its value either is the
rule's or is not.

When a field's rule fails and no source states it, the field is *not applicable*: it has
nothing to find, and is no gap, even when required. A value a source states anyway is
kept, and its reason says the schema did not expect it. A rule whose deciding field is
empty decides nothing. A source can say so too: a passage saying "the animals were not
acclimated" makes the acclimation fields not applicable, cited to that sentence.

```{literalinclude} ../../data/schemas/quickstart.yaml
:language: yaml
:start-at: acclimation:
:end-before: condition:
:prepend: "groups:"
```

```{literalinclude} ../../data/schemas/quickstart.yaml
:language: yaml
:start-after: "# Applies only when"
:end-before: acclimation_temperature:
:prepend: "fields:"
```

### A property that repeats

Some properties come several times in one dataset: a study has several conditions, each
a temperature, a duration and a phase that belong together. Read one field at a time,
each would hold several values, and which went with which would be lost. `repeats: true`
fills the property's fields per record instead.

- `identified_by` names the fields that tell one record from another. A record found in
  the data is a combination of their columns.
- `records_from_data` gives what a record found in the data holds until a source says
  otherwise, marked *assumed*.
- The `description` is what a model is told one record is.

The documents describe records too, and those are matched with the records the data
holds. The record file lists them under `records`.

```{literalinclude} ../../data/schemas/quickstart.yaml
:language: yaml
:start-at: condition:
:end-before: "fields:"
:prepend: "groups:"
```

### Fields looked up in public registries

After extraction, a field can be looked up outside the dataset (`metasource
external-lookup`, or **Look up in public registries** on the Pipeline page). Either way
the field is first read from the files, like any other. Two different things can be
looked up:

| | `link_to` | `fill_from` |
|---|---|---|
| Asks | *which* entry is this value? | *what* is this field's value? |
| Declared on | the field whose value is linked | the field to fill |
| From | the field's own value, as the files state it | another field's linked entry |
| Gives | the entry's identifier, and the value is kept | a value: where the files are silent it fills the field; where they state it, it checks it, and never overwrites it |

```{literalinclude} ../../data/schemas/quickstart.yaml
:language: yaml
:start-at: families:
:end-before: "# A controlled vocabulary"
:prepend: "fields:"
```

`link_to` takes:

- a registry, `geonames`, or a list of them, `[catalogue_of_life, ncbi_taxonomy]`;
- `true`, for the registries the field's property, or the file, names under `registry`
  (as `species` does, in the `taxonomy` property above);
- an ontology, `{vocabulary: ENVO}`, optionally narrowed to the terms under one,
  `{vocabulary: ENVO, under: ENVO:00000428}`.

Three registries ship: Catalogue of Life (`catalogue_of_life`) and NCBI Taxonomy
(`ncbi_taxonomy`) for taxa, and GeoNames (`geonames`) for countries and their
continents. A list of registries is asked in order; a list inside it is a tier of
equals, asked together: `[[catalogue_of_life, ncbi_taxonomy], another]` asks the third
only when neither of the first holds the name. Where equals agree they corroborate;
where they differ, nothing is taken.

`fill_from` takes `{field: <a linked field>, take: <a part of its entry>}`. A taxon's
entry has `taxon_id`, `name` and its ranks, `kingdom`, `phylum`, `class`, `order`,
`family` and `genus`; a country's has `geonames_id`, `name`, `country_code`, `continent`
and `continent_code`. The field it names must be linked. Only a value the files
write counts against the registry's: a value read from a sentence that does not write
it — a family named from the species alone — is left out, and the registry fills the
field. The guess stays in the record as a value not taken, with why.

An ontology is declared under `vocabularies`, on the file, a property or a field, with
its link and a note; a field uses it by `link_to: {vocabulary: …}`. Its terms are
searched in [OLS](https://www.ebi.ac.uk/ols4), by the ontology's name in lower case, or
by the id its `ols:` gives.

```{literalinclude} ../../data/schemas/quickstart.yaml
:language: yaml
:start-at: vocabularies:
:end-before: groups:
```

```{literalinclude} ../../data/schemas/quickstart.yaml
:language: yaml
:start-at: habitats_sampled:
:end-before: thermal_limit_units:
:prepend: "fields:"
```

A term whose label or synonym is written as the value is linked. For the rest, a model,
the *term chooser* (`external-lookup --llm`), names the term the value means, or none,
and every candidate is kept beside it so you can check it. Without it, only exact
matches are linked.

What the registries said is saved in a file of its own, `<dataset>_external_lookups.json`;
the final record joins it with the extracted one. A registry of your own is added in
Python: [Extending: a public registry](extending.md#a-public-registry).

## Check it

```bash
metasource schema my_schema                      # in data/schemas/
metasource schema path/to/my_schema.yaml         # anywhere else
```

This shows the fields the schema asks for. A mistake in the file stops it with a message
naming the file and the field: a field with no description, a type that is not one of
the six, a property a field names that the file does not declare. In the app, the
**Schema viewer** shows the same, and **Source file** shows the file, with the error
above it when it cannot be read.

Then route it over a dataset, and see which fields find a source:

```bash
metasource route --catalog data/output/catalog.json --schema my_schema
```

A schema written with the earlier `lookup` key still reads, as the key it stands for:
`lookup: {from, take}` as `fill_from`, any other as `link_to`.
