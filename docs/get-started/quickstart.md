# Quickstart

From a folder of files to a metadata record in which every value cites its source. Runs on
the sample deposit in this repository, `data/quickstart/dataset`: a table of
measurements, a workbook of the sampling sites, a data dictionary, a README and the
accompanying article as a PDF. Its schema, `quickstart`, asks for every kind of field
the tool handles, so one run shows every stage at work.

Describing the columns and routing the fields need no model. The record does: a model
decides which source answers each field, or that none does.

## Install

```bash
make setup                    # the package and its dependencies, in .venv
source .venv/bin/activate     # puts the `metasource` command on your PATH
metasource                    # the commands, and what each does
```

Without activating, prefix the commands with `uv run`, as in `uv run metasource`.

## Without a model: the columns and the routing

```{literalinclude} ../../examples/cli/quickstart_without_a_model.sh
:language: bash
:start-after: set -x
```

Run from the repository's root, these are `examples/cli/quickstart_without_a_model.sh`.

**`resolve`** prints one row per column: the meaning it found, where it found it (a
codebook row, the workbook's legend, a glossary in the README, the values themselves), a
confidence and a citation. The workbook is split into what its sheets hold: a table, a
legend read as a codebook, and notes read as a document.

**`route`** prints one row per field of the schema, naming its **source types**: a
`column`, a `description` (what a data dictionary says a column is), a `tool` that
computes the value, a `document` passage, or `none` when nothing answers it. It ends with
the **coverage**: how many fields are routed, and which ones nothing can answer. The
[Overview](overview.md) explains each.

Without a model, routing is lexical: BM25 ranks and rank 1 wins. Every field is routed,
some wrongly, and none can be *unanswered*. So `extract` refuses this plan rather than
give every wrong value a citation. Left out, `--bundle` and `--schema` default to this
sample deposit and its schema.

## Add a model

Define an OpenAI-compatible endpoint in `.env` under a name of your own
(`LLM_ENDPOINT_LOCAL_URL` for `local`, and `LLM_ENDPOINT_LOCAL_KEY` if it asks for one),
and name it and the model in a settings profile, `settings/default.yaml` (`llm.endpoint`
and `llm.model` for every role, and per role such as `llm.column_matcher.model`;
`settings/template.yaml` lists them all). Every role a model plays is listed in
`metasource/llm_roles.py`, and its prompt is published in the
[Prompt reference](../reference/prompts.md).

## The record: four commands

```{literalinclude} ../../examples/cli/quickstart_with_a_model.sh
:language: bash
:start-after: set -x
```

Each command reads what the one before it saved, and `--llm` runs its model roles. They
are `examples/cli/quickstart_with_a_model.sh`.

- **`resolve --llm`**: the prose reader reads column meanings out of the README and the
  article, for the columns nothing else describes.
- **`route --llm`**: judges decide what answers each field, or that nothing does. The
  passage reader also reads each value stated in prose, such as a date or a rate.
- **`extract`** reads every routed field from the sources its routing names, and prints
  one row per field: the value, how far it is backed, and the citation it came from.
  Then the **gaps**: the fields it could not fill, and why. `--llm` runs the arbiter,
  which settles the values code left in conflict. It writes what the files say, with the
  evidence (`--out`), and the record (`--record`).
- **`external-lookup`** asks public registries about the record: it links the species
  to Catalogue of Life, else NCBI Taxonomy, and adds their families; links the country
  to GeoNames and adds its continent; and links the habitats to ENVO and the units to UO,
  found in OLS. `--llm` runs the term chooser, which names the ontology term a value
  means when none is written as it is. It contacts those services, and writes the record
  again with what they added.

`record.json` is the product: each field's outcome. What else to look for in it:

- `doi` is required and stated nowhere: a gap, not a guess.
- `thermal_limit_units`: the data dictionary says kelvin, the values and the README say
  degrees Celsius.
- `traits_measured` takes listed terms: the README says "body mass" and "abundance" as
  written, and means `thermal_tolerance` by "critical thermal maximum".
- `acclimation_temperature` applies only to acclimated animals, and the article says
  they were not: it is *not applicable*.
- `condition` repeats: a record for the assay in each phase the data holds, and one for
  the holding before it, which only the documents describe.

## The same from Python

The code below is `examples/quickstart.py`, run from the repository's root.

```{literalinclude} ../../examples/quickstart.py
:language: python
:start-after: docs-start stages
:end-before: docs-end
```

Each stage stands alone, so stop where you like: after `resolve_directory` for described
columns, after `route` for coverage, after `extract` for what the files say. The first
two need no model; leave `readers` out and route without `judges` for the lexical path.

Read the artifacts:

```{literalinclude} ../../examples/quickstart.py
:language: python
:start-after: docs-start read
:end-before: docs-end
```

The final record joins what the files say and what the registries added:

```{literalinclude} ../../examples/quickstart.py
:language: python
:start-after: docs-start final
:end-before: docs-end
```

Save each stage's output and pick it up later, the way the commands do with `--out`:

```{literalinclude} ../../examples/quickstart.py
:language: python
:start-after: docs-start save
:end-before: docs-end
```

## Next

- [Guides](../guides/index.md) — the command line, the demo app, Python, extending
- [CLI reference](../reference/cli.md) — every command, option and default
- [Run many deposits](../guides/batch.md) — `metasource batch`: every deposit in a folder
- [Examples](../guides/examples.md) — every example, beside the page and section it runs
- `make demo` — the whole thing in a browser
