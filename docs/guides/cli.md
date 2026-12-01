# Command line

`metasource` ships with the library: one command per stage, because the stages are
run and inspected separately — resolve a bundle once, route it as many times as you like.

```bash
source .venv/bin/activate     # after `make setup`; puts the command on your PATH
metasource                    # the commands, and what each does
```

Without activating, write `uv run metasource …` everywhere below.

## 1. Describe the columns

The commands in this step are `examples/cli/describe_the_columns.sh`, run from the
repository's root.

```{literalinclude} ../../examples/cli/describe_the_columns.sh
:language: bash
:start-at: metasource resolve
:end-at: metasource resolve
```

With no `--bundle` it resolves the sample deposit in `data/quickstart/dataset`: a table of
measurements from a stream-invertebrate survey with opaque column names (`ctmax`,
`lat_dd`, `do_mgl`), a workbook of the sampling sites, a data dictionary, a README and the
accompanying article as a PDF. It reports what it was given, then the resolved catalog,
each column headed by the catalog's own name for it:

```text
bundle: …/data/quickstart/dataset
tables: ['measurements.csv', 'sites [sites].csv']   dictionaries: ['codebook.csv', 'sites [legend] codebook.csv']
docs: ['README.md', 'article.pdf', 'sites [notes] notes.txt']   reader: off

  resource        name      link_confidence   description                          units        link_evidence
  sites [sites]   lat_dd    high              Latitude of the sampling site;       decimal      sites [legend]
                                              north is positive                    degrees,     codebook row 'lat_dd'
                                                                                   WGS84
  measurements    ctmax     low               Critical thermal maximum             kelvin       codebook row 'ctmax'
  measurements    phase     medium            whether the sample was taken                      README#1163-1235
                                              before or after the mid-month
                                              spate
  measurements    do_mgl    none              (unresolved — abstained)                          -
…
measurements.ctmax — Critical thermal maximum
  ✗ conflicts: claimed units Kelvin, but values 26.9–34.4 lie in the Celsius range
…
15/16 columns resolved   link_method={'structured_dictionary': 13, 'text_codebook': 2, 'none': 1}
link_confidence={'high': 12, 'medium': 2, 'low': 1, 'none': 1}
```

The workbook is split into what its sheets hold: the sites table, its `legend` sheet read
as a codebook, the units in a row under the table's header, and a `notes` sheet read as
a document. Each piece is named after the workbook and its sheet, `sites [legend]`
([Dataset files](dataset-files.md#workbooks)).

Each row is a column's **description**, its **link_evidence** (the citation it came
from), and how sure the resolver is (**link_confidence**). The citation also says which tier resolved it — a codebook row beats a
README glossary beats the values themselves, and a claim the column's own values
contradict is demoted, not kept. `ctmax` is the example: the codebook says Kelvin, the
values run from 26.9 to 34.4, so the meaning is kept at `low` and the conflict is
recorded beside the README's rival claim of degrees Celsius.

`do_mgl` is the other thing to look for. Nothing describes it, so it has no meaning and
no citation. The catalog does not pretend otherwise.

Try taking a source away, which is how you find out what it was carrying:

```{literalinclude} ../../examples/cli/describe_the_columns.sh
:language: bash
:start-at: --dictionary none
:end-at: --doc none
```

`--bundle mydir` resolves a folder of your own.

Save it, so routing does not resolve again:

```{literalinclude} ../../examples/cli/describe_the_columns.sh
:language: bash
:start-at: --out data/output/catalog.json
:end-at: --out data/output/catalog.json
```

**Everything a run writes goes under `data/`**, which `.gitignore` covers wholesale — so
nothing a command produces lands in the repository root or has to be ignored by hand.
`route` and `extract` save to `data/sample_output/` when given no `--out`.

## 2. Route a schema over it

The commands in this step and the next are `examples/cli/route_a_schema.sh`, which
ends with `extract` refusing the plan.

```{literalinclude} ../../examples/cli/route_a_schema.sh
:language: bash
:start-at: --out data/output/plan.yaml
:end-at: --out data/output/plan.yaml
```

```text
field_path                  source types        match      candidates
title                       document            low        article:(1044, 1297) (+2 more)
methods                     document            low        article:(365, 664) (+4 more)
license                     document            low        README:(1282, 1443) (+4 more)
doi                         column              high       measurements:obs_id (+2 more)
record_count                column              medium     measurements:rep (+2 more)
variables                   tool                high       get_field_names
spatial_coverage            column              high       sites [sites]:lat_dd (+1 more)
taxa_recorded               column              high       measurements:taxon
habitats_sampled            column              high       sites [sites]:hab (+4 more)
species                     column              high       sites [sites]:site_nm
…
coverage: 30/30 routed, unanswered=[], by_source_type={'document': 12, 'column': 17, 'tool': 1}
```

It routes `quickstart`, the schema written for this bundle, unless `--schema`
names another. `metasource schema quickstart` shows the fields it asks for, and the
description each one is routed on. **candidates** is the leading source, and the
**source types** say where a field's value comes from — with a model, the type of
every source it is mapped to, the leading one's first:

| Source type | Means |
|---|---|
| `column` | read from a column of a table: its values |
| `description` | read in what a column is: its name, definition or unit, as a data dictionary or a document describes it — a trait's unit, from the trait column's |
| `tool` | computed from the data, such as a row count or a date range |
| `document` | quoted from a passage of a document, located by character offsets |
| `none` | nothing in this bundle answers it |

**match** is the leading source's grade: is it the right source for the field? Each
source has its own, which `--debug` lists beside each candidate.

**The coverage line is the point of the whole stage.** A field listed as `unanswered` is a
finding, not an error: it says this bundle cannot answer that field, before anything
tries to extract it.

The 30/30 above is not such a finding. Without a model, routing is lexical — BM25 ranks
and rank 1 wins — so a field goes to whatever shares the most words with it, and it can
never answer *none*. Coverage is full by construction, and several fields are routed
wrongly: `doi` goes to `obs_id` — the deposit has no DOI at all, and an identifier column
is the nearest word match — `record_count` goes to `rep` rather than to the
row-counting tool, `methods` goes to the article's introduction rather than its methods,
and `species` goes to the column of site names. Only a judge can answer *none*. That is
what the judges are for (step 5), and why `extract` refuses a routing they did not
decide.

To see a coverage line with gaps without a model, take the documents out of the search:

```{literalinclude} ../../examples/cli/route_a_schema.sh
:language: bash
:start-at: --search-doc none
:end-at: no_docs_plan.yaml
```

```text
field_path                  source types        match      candidates
title                       none                none       —
abstract                    none                none       —
methods                     none                none       —
creator                     none                none       —
funding                     none                none       —
license                     none                none       —
doi                         column              high       measurements:obs_id (+2 more)
…
coverage: 18/30 routed, unanswered=['title', 'abstract', 'methods', 'creator', 'funding', 'license',
'families', 'traits_measured', 'acclimation_temperature', 'acclimation_duration',
'condition_duration', 'ramp_rate'], by_source_type={'column': 17, 'tool': 1}
```

Only the documents answer the narrative fields, the traits measured, and how the
animals were acclimated and assayed. Without them, the coverage line lists them before
anything tries to extract them. `families` is in no file at all: the registries give it,
after extraction (step 5).

Vary the routing; it costs nothing:

```{literalinclude} ../../examples/cli/route_a_schema.sh
:language: bash
:start-at: --schema data/schemas/quickstart.yaml
:end-at: readme_plan.yaml
```

A schema is a YAML file: one in `data/schemas/` is passed by its name, as
`quickstart` is, any other by its path; `metasource schema` lists them, and
[Writing a schema](schema.md) has the format.
`--search-doc` is not the resolver's `--doc`. That one chose what *described the
columns*; this chooses what is *searched to answer the fields no column answers*. A
bundle carrying several variants of one README routes them as rival sources unless you
name one.

## 3. See each field's working

```{literalinclude} ../../examples/cli/route_a_schema.sh
:language: bash
:start-at: --debug
:end-at: --debug
```

Per field, under the names the field plan uses: the column matcher's `column_choice`
and `column_note`, `tool_choice`, `tool_arguments` and the reason for each argument,
the `candidates`, each with the reason it was taken on, the `mismatches` (what does not
fit on type or units), the `description_values` of a field read in a column's
description — the value, and the data dictionary row or sentence the description is
read from — and each passage's `passage_values` — the value read, its reason, and every
quote with its citation or a red *quote not found*. A field nothing answers says why. It reads the artifact rather than instrumenting the router — an intermediate
you can only see with a debug flag is an intermediate the artifact should have carried.

## 4. Extract the record

The commands in this step and the next two are `examples/cli/quickstart_with_a_model.sh`,
the quickstart's four commands.

```{literalinclude} ../../examples/cli/quickstart_with_a_model.sh
:language: bash
:start-at: metasource extract
:end-at: --record data/output/record.json
```

It reads the field plan named with `--plan` (without it, the one `route` saved for this
schema in `data/sample_output`) and reads every routed field from the sources that routing names, and no others. One row per
field, under the names the record uses: `field`, `status`, `assurance`, `value` and
`citation`.

| Status | Means |
|---|---|
| `filled` | a value the evidence gives |
| `not_stated` | nothing the routing named states it |
| `varies` | one source offered several values, and the field takes one |
| `conflict` | sources gave different values, equally backed |
| `invalid` | a value was read, and cannot be the field's type |
| `not_applicable` | the schema's `applies_when` rule fails, or a source says the field does not apply: `acclimation_temperature`, for animals the article says were not acclimated |

A property that repeats is read a record at a time: the sample's `condition` gives a
record for the assay in each phase the data holds, and one for the holding before it,
which only the documents describe. They are printed under the table.

**The gaps under the table are the point of this stage**, as the coverage line is of the
one before. A required field with no value is listed there rather than raising: the
record is deliberately not validated against the schema, because a validator would
reject it and push toward filling the gap with something plausible.

Every value also carries two grades, and is only as good as the weaker. `match` is the
router's — is this the right source? `support` is this stage's: `computed` (a tool result
or a column's one value), `quoted` (in the sentence as written), `interpreted` (the
reader converted it), `classified` (a term of the field's `values` its sentences mean,
not state as written) or `assumed` (what the schema gives a record found in the data,
until a source states one); a value the registries add is `looked_up`. So a converted
value from a document is never `high`, however sure the reader was.

**It refuses a routing no judge decided.** Without judges each field's source is the top
lexical match and nothing rejected the rest, so extracting would give every wrong value a
citation. Route with `--llm` first.

`--debug` shows each field's working: its `reason`, who settled it (`settled_by`), the value
with its `support`, `match` and `assurance`, and every other value `considered`.

`extract` writes two files: what the files say, every value considered and its
evidence (`--out`, `<schema>_extracted.json`), and the final record, each field's
outcome (`--record`, `<schema>_record.json`). `route` and `extract` save to
`data/sample_output` unless told otherwise; step 6 keeps a run's files together
instead.

## 5. Bring in a model

```{literalinclude} ../../examples/cli/quickstart_with_a_model.sh
:language: bash
:start-after: set -x
:end-before: metasource external-lookup
```

`--llm` runs a command's LLM roles, each a single call with a fixed prompt:

- **`resolve --llm`**: the *prose reader* reads the narrative no codebook covers — and
  *only* for the columns nothing else resolved — the *claim comparer* decides which
  of a column's differently worded descriptions mean the same, and the *claim arbiter*
  takes one of a column's disagreeing descriptions when nothing in the evidence settles
  which is right. Without it, such a column is left contested, with no description.
- **`route --llm`**: the *tool matcher*, the *column matcher* over the whole catalog, and
  the *passage reader* over each passage match each field to what answers it. They see
  no shortlist: BM25 narrows only the passages of a bundle too large to read whole.
  Their most valuable answer is *none*, which is what stops the lexical over-answering
  above.
- **`--llm-workers 8`** issues their calls concurrently, usually the largest win on a
  slow endpoint.
- **`--debug`** additionally logs every prompt and raw reply — each call printed whole
  once it is done, its prompt then its reply, numbered by when it was sent, so calls
  made at once never mix — and surfaces an error that would otherwise look like a judge
  refusing.
- **`--refresh-tool-cache`** re-asks the tool matcher, whose answers are cached in
  `.cache/tool_matcher` because they depend on the schema and the tools, not the bundle.
- **`extract --llm`**: the *arbiter* settles the values code left in conflict. Code
  settles what it can first — the same value written differently, a column read across
  tables, one source better backed — and the arbiter is shown the rest, all in one call,
  with the sentences, column or tool each value came from. It answers which value is the
  field's, that they are the same, or that the field holds several. Without it they stay
  in conflict. A value stated in prose was read by the passage reader while routing;
  extraction re-reads its sentences from the file, and grades a value not found in them
  as written *interpreted*, the lowest support.

Each role runs on a model of its own, set in a settings profile under the role's name:
`llm.model` for every role, and `llm.column_matcher.model` and so on for one, all listed
in `settings/template.yaml`. The matching variable in `.env`, such as
`LLM_MODEL_COLUMN_MATCHER`, wins over the profile, and a role's flags on the command that
runs it — `--column-matcher-model`, `--column-matcher-endpoint`,
`--column-matcher-temperature` — win for that run. Every role is registered in
`metasource/llm_roles.py`, and its prompt is published in the
[Prompt reference](../reference/prompts.md).

The switches themselves can live in a profile too — `resolve.llm`, `route.llm`,
`extract.llm`, and the router's budgets — as the defaults of these flags. Each switch
then has a `--no-` form, `--no-llm`, to turn it off for one run.

**`external-lookup`** asks the public registries a schema names about an extracted
record, such as a species name in Catalogue of Life or NCBI Taxonomy
([Fields looked up in public registries](schema.md#fields-looked-up-in-public-registries)):
it links a value to the entry it names, fills a field taken from that entry where the
files are silent, and checks it where they are not. A value linked to an ontology —
a habitat in ENVO, a unit in UO — is searched for in OLS; `--llm` runs the term chooser,
a model that names the candidate term a value means when none is written as it is. It
contacts the registries and OLS, so it is its own command, run when you want it. In a pipeline — the
app's Pipeline page — it runs after extraction when `external_lookup.run` is on in a
profile.

```{literalinclude} ../../examples/cli/quickstart_with_a_model.sh
:language: bash
:start-at: metasource external-lookup
```

On the sample deposit it links the species to Catalogue of Life, else NCBI Taxonomy, and
adds their families, which no file states; links the country to GeoNames and adds its
continent; and links the habitats to ENVO terms and the units to UO.

## 6. Chain the stages

Each stage reads the file the one before it saved, so a run is three commands and a
folder — four with the external lookup. Name every file with `--out` and pass it on:

```{literalinclude} ../../examples/cli/quickstart_with_a_model.sh
:language: bash
:start-after: set -x
```

A folder of its own per run, in place of `data/output`, keeps runs apart.

`record.json` is the final record, the product: each field's outcome. `extract` writes
it from what the files say, and `external-lookup` writes it again with what the
registries added. The working behind it stays in the stage files: every value
considered and its evidence in `extracted.json`, what the registries said in
`external_lookups.json`.

`route --out` writes YAML, or JSON when the name ends in `.json`; `extract --plan` reads
either. The rules the chain has to keep:

- **`extract` takes both files.** The plan says where each field is answered, the
  resolution holds the files it is answered from.
- **The `--schema` must match.** A plan routed for one schema is refused by an
  `extract` given another, so pass the same one to both.
- **The plan must be judged.** Only a plan routed with `--llm` gets
  past `extract`.

The combinations worth knowing:

```bash
# One resolution, several schemas: route is cheap, resolve once
metasource route --catalog data/output/catalog.json --schema my_schema.yaml    --out data/output/mine.yaml
metasource route --catalog data/output/catalog.json --schema their_schema.yaml --out data/output/theirs.yaml

# What a source carries: resolve without it, route both, compare the coverage lines
metasource resolve --bundle mydir --dictionary none --out data/output/no_codebook.json
metasource route   --catalog data/output/no_codebook.json --out data/output/no_codebook_plan.yaml

# What only prose answers: search no documents, and those fields come back unanswered
metasource route --catalog data/output/catalog.json --search-doc none --out data/output/no_docs.yaml

# A model per role: a strong one for matching columns, another for reading passages
metasource route   --catalog data/output/catalog.json --llm \
                   --column-matcher-model <model> --column-matcher-temperature 0 \
                   --passage-reader-model <model> \
                   --llm-workers 8 --out data/output/plan.yaml
metasource extract --catalog data/output/catalog.json --plan data/output/plan.yaml \
                   --llm --arbiter-model <model>

# Why a field came out wrong: one field per call, every prompt and reply logged
metasource route   --catalog data/output/catalog.json --llm \
                   --no-llm-batch --debug --out data/output/plan.yaml
metasource extract --catalog data/output/catalog.json --plan data/output/plan.yaml --debug
```

For many bundles, one folder of results each, see [7](#7-run-every-deposit-in-a-folder).

A role's `--<role>-model` and `--<role>-temperature` override its configured model for
that command only, and `--settings <profile>` runs a command with another profile. For
choices that last, set each role's model in a profile.

The scripts in `examples/cli/` run these chains: see [Examples](examples.md).

## 7. Run every deposit in a folder

`batch` runs the whole path on each folder in `--deposits`, one deposit after another,
saves each stage's file as soon as it is made, and resumes where it stopped when run
again. `data/quickstart` is such a folder, holding one deposit, the sample; this is
`examples/cli/run_every_deposit.sh`:

```{literalinclude} ../../examples/cli/run_every_deposit.sh
:language: bash
:start-after: set -x
```

[Run many deposits](batch.md) says what it prints, what it saves, and how to stop it and
go on.

## Every flag

The [CLI reference](../reference/cli.md) lists every command, option, default and choice,
generated from the parsers themselves. From a terminal:

```bash
metasource resolve --help
metasource route --help
metasource extract --help
metasource external-lookup --help
```

The commands are `metasource/cli/`, and each is a module with its own `build_parser` and `run` —
which is how the app renders a form from a command's flags and calls the same code the
terminal does. What they call is [Pipelines from Python](pipelines.md).
