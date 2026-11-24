# Metadata from Sources

## Description
Metadata is essential for making published datasets findable and reusable. However, data producers may be reluctant to provide rich metadata, or may not know at the time of dataset creation which information will later be important for discovery and reuse. 

This repository implements a metadata extraction system that can automatically generate metadata from datasets and their accompanying materials according to a predefined target schema. This approach can reduce the need to enforce metadata standards at the time of dataset creation while extracting additional information from dataset contents to support richer indexing and discovery. 

Automated metadata generation, however, introduces several key challenges. First, column resolution is necessary because tabular column names are often ambiguous, abbreviated, or domain-specific, and their interpretation may depend on contextual information distributed across README files, manuscripts, related publications, or external knowledge bases. Column resolution requires discovering the scattered information to enrich column names. Second, source localization is necessary to identify the correct information source, such as columns, textual passages, or external APIs for individual metadata fields, particularly with semantic differences between schema terminology and source content. Third, hallucination control is critical when large language models (LLMs) are used, as unsupported generated information can compromise the accuracy and reliability of the resulting metadata.

Our work explores methods for addressing these challenges and developing schema-driven and evidence-grounded metadata generation from multi-modality research datasets. This system is a PoC study based on open-source LLM models. 

## How it works

The tool starts from the fields a metadata standard asks for, not from the files. For each
field it finds the source that answers it, keeps the evidence, and says so when nothing in
the dataset does. Each challenge above is one stage:

| Stage | Command | Challenge | What it produces |
|---|---|---|---|
| Resolve | `metasource resolve` | column resolution | a catalog: what each column means, and where that was found (a codebook row, a README glossary, the values themselves) |
| Route | `metasource route` | source localization | a field plan: for each field, the column, column description, tool or document passage that answers it, or `unanswered` |
| Extract | `metasource extract` | hallucination control | a record in which every value cites its evidence, and states what it cannot fill |
| External lookup | `metasource external-lookup` | source localization, outside the dataset | the record's values linked to public registries and ontologies (a species to its entry, a habitat to its term), and what they add: the family above a species, the continent of a country |

`metasource batch` runs every stage on each dataset in a folder, saving each result as it
is made, and resumes where it stopped.

### Hallucination control

Hallucination is reduced in the following heuristic ways:

- LLMs are only used for single LLM calls, in a non-agentic setup.
- Every answer keeps its evidence: the codebook row, the column, the quoted sentence, or external taxonomy. In this case, users can locate the original source and verify the answers.
- Abstention: LLMs are instructed with explicit escape hatch, i.e., if relevant information is absent, answers none.


## What goes in

**A dataset** is a folder of files. Nothing in it has to be named or declared: each file
is read by its content and given a role.

- **Data tables**: CSV and TSV files, text files of delimited columns, and Excel
  workbooks (`.xlsx`, `.xls`). A workbook's sheets are split into the tables, codebooks
  and notes they hold, so a legend beside a table, a row of units under its header or a
  README sheet is read as what it is.
- **Codebooks**: tables listing the dataset's column names with their meaning and units,
  recognised by that list rather than by their file name.
- **Documents**: READMEs and notes in Markdown or text, and PDFs such as the manuscript,
  read as their text without the reference list and cited with their page.

**A metadata standard**, the schema the record fills, is a YAML file of fields, each with
a type, whether it is required, and a description, which is what the field is matched
against the dataset on:

```yaml
name: my_standard
fields:
  title:
    type: str            # str, int, float, bool, list[str] or dict[str, float]
    required: true
    description: Title of the dataset
  record_count:
    type: int
    description: The number of measurement records in the data
```

How each kind of file is read, workbooks included, is in
[Dataset files](docs/guides/dataset-files.md); writing a standard, in
[Extending](docs/guides/extending.md).

## Status

Version 0.1.0, the first public release: a proof of concept. All four stages work on
the files above. What each release changed is in [CHANGELOG.md](CHANGELOG.md).

## Install

Python 3.11 or 3.12, and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/naliATsurf/metadata-from-sources.git
cd metadata-from-sources
uv sync                     # the package and its dependencies, in .venv
source .venv/bin/activate   # puts the `metasource` command on your PATH
```

Or skip the activation and prefix commands with `uv run`, as in `uv run metasource`.
`make setup` also installs the demo and documentation dependencies.

Describing the columns and routing the fields need nothing else. A record needs a model,
which decides what answers each field, or that nothing does. Define an OpenAI-compatible
endpoint in `.env` in the repository root, under a name of your own: a self-hosted
server such as vLLM, TGI, Ollama or llama.cpp, or a hosted service (`.env.template` lists
the variables):

```bash
LLM_ENDPOINT_LOCAL_URL=http://localhost:8000/v1    # the endpoint named `local`
LLM_ENDPOINT_LOCAL_KEY=...                         # if it asks for one
```

and name the endpoint and the model in a settings profile, `settings/default.yaml`:

```yaml
llm:
  endpoint: local
  model: my-model
  column_matcher:             # an LLM role can run on its own model
    model: my-stronger-model
```

Each LLM role (the prose reader, the column matcher, the passage reader and so on) is a
model setting of its own, under its own name. More endpoints can be defined in `.env`
under names of your own (`LLM_ENDPOINT_CLUSTER_URL` for `cluster`), and a profile, a
role's `--<role>-endpoint` flag or the app's settings panel picks one by name, for every
role or for one. Nothing is assumed: a role with no endpoint or model named says so.

Every setting has a built-in default, and `settings/template.yaml` lists them all,
thresholds included. `settings/default.yaml` holds the choices every run shares, and every
other profile builds on it, holding only what it changes. Keep several side by side and
run with one by `--settings <name>`: the repository ships `thorough` and `economical`,
which trade model calls against what gets read, and `llm_all_stages`, which turns the
LLM roles on at every stage. A profile can also turn a stage's LLM roles on and set its
budgets (`route.llm: true`), as the defaults of the command's flags. A variable set in
`.env` still wins over the profile, and a warning says so.

## Quickstart

On the sample deposit that ships with the repository, which is also the default bundle: a
table of measurements, a workbook of the sampling sites, a data dictionary, a README and
the accompanying article as a PDF. Its standard, `quickstart`, asks for every kind of
field the tool handles.

Without a model, describe the columns and route the fields:

```bash
metasource resolve --out data/output/catalog.json
metasource route --catalog data/output/catalog.json
```

`resolve` prints one row per column: its meaning, where it was found, and a confidence.
`route` prints one row per field of the standard and ends with the coverage: how many
fields the deposit can answer, and which it cannot. Without a model, routing is lexical,
and `extract` refuses its plan rather than give every wrong value a citation.

With a model, the whole path:

```bash
metasource resolve --llm --out data/output/catalog.json
metasource route --catalog data/output/catalog.json --llm --out data/output/plan.yaml
metasource extract --catalog data/output/catalog.json --plan data/output/plan.yaml --llm \
                   --out data/output/extracted.json --record data/output/record.json
metasource external-lookup --extracted data/output/extracted.json --llm \
                   --out data/output/external_lookups.json --record data/output/record.json
```

`--llm` runs a command's LLM roles: in `resolve`, a model reads the prose no codebook
covers; in `route`, models match each field to what answers it and read the values
stated in prose; in `extract`, a model settles values the sources disagree on; in
`external-lookup`, a model names the ontology term a value means. `extract` prints one
row per field: the value, how far it is backed, and the citation it came from, then the
gaps. `external-lookup` asks public registries about the record and writes it again,
with what they added. `metasource <command> --help` lists every option.

The same stages from Python:

```python
from pathlib import Path
from metasource.pipelines import (
    build_arbiter, build_judges, build_readers, build_term_chooser,
    extract, look_up, resolve_directory, route,
)

resolved = resolve_directory(Path("data/quickstart/dataset"), readers=build_readers())
field_plan = route(resolved, "quickstart", judges=build_judges())
extracted = extract(field_plan, resolved, "quickstart", arbiter=build_arbiter().arbiter)
lookups = look_up(extracted, "quickstart", chooser=build_term_chooser().chooser)
```

## Demo app

```bash
make demo
```

A Streamlit app. **Pipeline** is the tool itself — a folder of data in, a metadata
record out — and **Modules** runs a stage at a time with every setting, for looking at
why the pipeline answered the way it did. Other pages show a dataset's files as read, a
standard's fields, a calculation and a saved result. On **Data storage**, researchers
connect the storage their data is in — a Nextcloud folder shared by link, or an S3
object store — and set where datasets, standards and results are. To run it on a
server with HTTPS and a login, see [docs/deployment/](docs/deployment/index.md).

## Documentation

```bash
make docs     # builds the HTML documentation and opens it
```

It holds a quickstart, tutorials, the CLI reference, the prompt of every model call, and
the API reference. The deployed demo serves the same documentation at `/docs`, behind its
login.

## Evaluation

`eval/` grades the router against hand-made labels:

```bash
python -m eval sheet     # write a labeling sheet for a bundle, to fill in by hand
python -m eval score     # grade the current router against the filled-in sheet
```

See `eval/readme.md`.

## Your own data and standards

Point `--bundle` at your dataset's folder ([What goes in](#what-goes-in)). Put a standard
in `data/standards/` and pass it by name (`--standard my_standard`), or pass its path;
`metasource standard my_standard` shows its fields, and `data/standards/quickstart.yaml`,
written for the sample deposit, is a full example. Git ignores `data/` except for the
sample deposit and its standard, so a project's own data and standards stay out of the
repository.

## Repository layout

| Path | Holds |
|---|---|
| `metasource/` | the library: contexts, tools, the catalog resolver, the router, the pipelines and the `metasource` command |
| `demo/` | the Streamlit app |
| `eval/` | the router evaluation |
| `settings/` | settings profiles: which model each LLM role runs on, and the thresholds, one YAML file per setup |
| `examples/` | short scripts using the installed library: Python for a stage and its seams, `cli/` for the commands chained |
| `tests/` | unit tests: `make ci` runs them with the linter, as GitHub does |
| `data/quickstart/` | the sample deposit; its standard is `data/standards/quickstart.yaml` |
| `docs/` | the documentation: getting started, guides, reference, deployment and the change log |
| `Dockerfile`, `docker-compose.yml`, `Caddyfile`, `authentik/` | the deployed demo: the app, Caddy with HTTPS, and the login ([docs/deployment/](docs/deployment/index.md)) |
| `deploy.sh`, `backup.sh` | deploying the demo on a server, and backing up what it keeps |

## Origin and license

This project started as a fork of
[com3dian/metadata_agent](https://github.com/com3dian/metadata_agent) by Zehao Lu. It keeps
that project's foundations (data contexts, tools, standards, configuration). The public
repository starts at version 0.1.0, without the commits before it; `CITATION.cff` names
who wrote it. The project is developed in a private repository and published here at
each release, so the change log's links to issues and pull requests lead there.

The two projects take opposite approaches to the same problem:

| | metadata_agent | metadata-from-sources |
|---|---|---|
| Starts from | the data: a planner model writes an extraction plan, and agents carry it out | the standard: every field is routed to the source that answers it |
| Model use | agents with tools, planning and debating over several steps | each call is one narrow question whose answer code checks |
| Without a model | does not run | describes the columns and routes the fields, deterministically; a record needs one |
| A field nothing answers | is found out after generation, if at all | is flagged before extraction |
| Every value | comes from the agents' output | cites its evidence: a codebook row, a column, a located quote |

It became a separate project, not a branch, because the field-driven path replaces the
agentic one rather than extending it. The field-driven code never used the planner,
agents and executor, so this repository removes them. That removal is not a change the
original project would take as a pull request, and keeping both paths in one repository
meant maintaining a path this work does not use. A project of its own also gets its own
name, package (`metasource`) and releases.

MIT licensed, with copyright held by both authors; see `LICENSE`.

## Citing

If you use it, cite it as [`CITATION.cff`](CITATION.cff) says, or with **Cite this
repository** on its GitHub page:

> Li, N., & Lu, Z. (2026). *metadata-from-sources* (Version 0.1.0) [Computer software].
> https://github.com/naliATsurf/metadata-from-sources
