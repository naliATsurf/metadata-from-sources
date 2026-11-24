# Quickstart

From a folder of files to a metadata record in which every value cites its source. Runs on
the sample deposit in this repository, `data/quickstart/dataset`: a table of
measurements, a workbook of the sampling sites, a data dictionary, a README and the
accompanying article as a PDF. Its standard, `quickstart`, asks for every kind of field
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

```bash
# What does each column mean?
metasource resolve --bundle data/quickstart/dataset --out data/output/catalog.json
# What answers each field of the standard?
metasource route --catalog data/output/catalog.json --standard quickstart \
                 --out data/output/plan.yaml
```

**`resolve`** prints one row per column: the meaning it found, where it found it (a
codebook row, the workbook's legend, a glossary in the README, the values themselves), a
confidence and a citation. The workbook is split into what its sheets hold: a table, a
legend read as a codebook, and notes read as a document.

**`route`** prints one row per field of the standard, naming its **source types**: a
`column`, a `description` (what a data dictionary says a column is), a `tool` that
computes the value, a `document` passage, or `none` when nothing answers it. It ends with
the **coverage**: how many fields are routed, and which ones nothing can answer. The
[Overview](overview.md) explains each.

Without a model, routing is lexical: BM25 ranks and rank 1 wins. Every field is routed,
some wrongly, and none can be *unanswered*. So `extract` refuses this plan rather than
give every wrong value a citation. Left out, `--bundle` and `--standard` default to this
sample deposit and its standard.

## Add a model

Define an OpenAI-compatible endpoint in `.env` under a name of your own
(`LLM_ENDPOINT_LOCAL_URL` for `local`, and `LLM_ENDPOINT_LOCAL_KEY` if it asks for one),
and name it and the model in a settings profile, `settings/default.yaml` (`llm.endpoint`
and `llm.model` for every role, and per role such as `llm.column_matcher.model`;
`settings/template.yaml` lists them all). Every role a model plays is listed in
`metasource/llm_roles.py`, and its prompt is published in the
[Prompt reference](../reference/prompts.md).

## The record: four commands

```bash
metasource resolve --bundle data/quickstart/dataset --llm \
                   --out data/output/catalog.json
metasource route --catalog data/output/catalog.json --standard quickstart \
                 --llm --llm-workers 8 --out data/output/plan.yaml
metasource extract --catalog data/output/catalog.json --plan data/output/plan.yaml \
                   --standard quickstart --llm \
                   --out data/output/extracted.json --record data/output/record.json
metasource external-lookup --extracted data/output/extracted.json --llm \
                   --out data/output/external_lookups.json --record data/output/record.json
```

Each command reads what the one before it saved, and `--llm` runs its model roles:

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

```python
from pathlib import Path
from metasource.pipelines import (
    build_arbiter, build_judges, build_readers, build_term_chooser,
    extract, look_up, resolve_directory, route,
)

resolved = resolve_directory(Path("data/quickstart/dataset"), readers=build_readers())
field_plan = route(resolved, "quickstart", judges=build_judges(workers=8))
extracted = extract(field_plan, resolved, "quickstart", arbiter=build_arbiter().arbiter)
lookups = look_up(extracted, "quickstart", chooser=build_term_chooser().chooser)
```

Each stage stands alone, so stop where you like: after `resolve_directory` for described
columns, after `route` for coverage, after `extract` for what the files say. The first
two need no model; leave `readers` out and route without `judges` for the lexical path.

Read the artifacts:

```python
column = resolved.catalog.get("ctmax")
column.description, column.link_method, column.link_evidence
# ('Critical thermal maximum', 'structured_dictionary', "codebook row 'ctmax'")

field_plan.coverage()            # how many fields are routed, and which are unanswered
routing = field_plan.routings["license"]
routing.judge_values             # a document field: each passage's value, the sentences
                                 # it was read in, and where

value = extracted.values["record_count"]
value.value, value.citation      # (180, 'get_item_count(measurements)')
value.support, value.assurance   # how it follows from its evidence, and how well backed
extracted.gaps                   # what the record cannot say, and why

lookups.fields["families"].outcome   # 'added': the registries give what no file states
```

The final record joins what the files say and what the registries added:

```python
from metasource.external_lookup import final_record

record = final_record(extracted, lookups)
record.metadata()                # the plain mapping a catalogue takes
```

Save each stage's output and pick it up later, the way the commands do with `--out`:

```python
from metasource.router import FieldPlan

resolved.save(Path("data/output/catalog.json"))         # resolve --out
field_plan.save(Path("data/output/plan.yaml"))          # route --out
extracted.save(Path("data/output/extracted.json"))      # extract --out
lookups.save(Path("data/output/external_lookups.json")) # external-lookup --out
record.save(Path("data/output/record.json"))            # external-lookup --record

field_plan = FieldPlan.load(Path("data/output/plan.yaml"))   # what extract --plan reads
```

## Next

- [Guides](../guides/index.md) — the command line, the demo app, Python, extending
- [CLI reference](../reference/cli.md) — every command, option and default
- [Run many deposits](../guides/batch.md) — `metasource batch`: every deposit in a folder
- `examples/describe_columns.py` — one stage, and what its artifact carries
- `examples/route_with_your_own_judge.py` — routing with a judge that is code, not a model
- `examples/extract_with_your_own_arbiter.py` — settling a record's disagreements your own way
- `examples/cli/whole_path.sh` — a folder in, a record out, the four commands chained
- `python -m eval score` — grade a router configuration against hand labels (`eval/readme.md`)
- `make demo` — the whole thing in a browser
