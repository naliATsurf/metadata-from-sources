# Run many deposits

`metasource batch` runs the whole path — resolve, route, extract, external lookup — on
every deposit in a folder, one after another, and keeps every result. Use it when you
want results for many deposits at once, to deliver.

## Before you start

- **The command.** `make setup` once, then `source .venv/bin/activate`.
- **A model.** An endpoint in `.env` (`LLM_ENDPOINT_<NAME>_URL`), named with a model in
  `settings/default.yaml`. See [Settings](settings.md).
- **The deposits.** A folder holding one folder per deposit. Each deposit's folder holds
  its files, as for any other run ([Dataset files](dataset-files.md)). Files directly in
  the folder of deposits, such as a manifest, are ignored.
- **The schema.** A name in `data/schemas`, or the path to a `.yaml` file.

The run contacts the model's endpoint and, for the external lookup, the public
registries and OLS. One deposit takes about a minute and some 8 model calls, or two to
three minutes and some 16 calls when it holds a manuscript, so 40 deposits take between
40 minutes and an hour and a half.

## Run it

`data/quickstart` is a folder of deposits holding one, the sample. This is
`examples/cli/run_every_deposit.sh`; give `--deposits` your folder and `--schema` your
schema:

```{literalinclude} ../../examples/cli/run_every_deposit.sh
:language: bash
:start-after: set -x
```

The `batch` profile turns on a model at every stage and the external lookup, with five
model calls at once. To change that, see
[Set what it runs with](#set-what-it-runs-with).

What the command prints, it writes to a log too, beside the batch's folder and named
as it is, for the deposits and the time the run started:
`data/batch_results/my_deposits_batch_2026-11-11_103000.log`. Each run has a log of its
own, a resumed batch's too.

A long batch outlives a closed terminal when started in the background. Follow its log,
the newest one, as it runs:

```bash
nohup metasource batch --deposits data/my_deposits --schema my_schema \
      --settings batch > /dev/null 2>&1 &
sleep 5; tail -f "$(ls -t data/batch_results/*.log | head -1)"
```

When no new log appears, the command stopped before it began, at a folder of deposits or
a schema it could not find: run it without `nohup` to see why.

## Set what it runs with

`batch` has no `--llm` or `--llm-workers` flags. Everything a stage runs with comes from
the settings profile `--settings` names, so a batch runs the same way each time it is
resumed. Without `--settings`, the default profile turns no model on, and every deposit
fails at extraction, which needs a routing a model judged.

### The switches

`settings/batch.yaml` holds them:

```yaml
extends: llm_all_stages      # a model at resolve, route and extract
route:
  llm_workers: 5             # model calls sent at once
external_lookup:
  run: true                  # ask the public registries after extraction
  llm: true                  # the term chooser
```

| Setting | Does | `batch` |
|---|---|---|
| `resolve.llm` | models describe the columns from the documents: the prose reader, the claim comparer and the claim arbiter | on |
| `route.llm` | models decide which column, tool or passage answers each field, or that none does. Extraction needs it | on |
| `route.llm_workers` | how many model calls routing sends at once. The other stages send theirs one at a time | 5 |
| `route.llm_batch` | many fields per model call, rather than one | on |
| `extract.llm` | the arbiter settles the values sources disagree on | on |
| `external_lookup.run` | ask the public registries and OLS about the record after extraction | on |
| `external_lookup.llm` | the term chooser picks the ontology term a value means, when none is written as it is | on |

The first line the batch prints shows what is on, so check it before leaving a batch to
run.

### The models

Which model each stage calls is set as for any other command
([Settings](settings.md#where-the-models-are-served)):

- `.env` defines each endpoint under a name of your own:
  `LLM_ENDPOINT_<NAME>_URL`, and `LLM_ENDPOINT_<NAME>_KEY` if it asks for a key.
- `settings/default.yaml`, which every profile builds on, picks the endpoint and the
  model by name: `llm.endpoint` and `llm.model`.
- A role can run on a model of its own, under `llm.<role>`: `prose_reader`,
  `claim_comparer`, `claim_arbiter`, `tool_matcher`, `column_matcher`,
  `passage_reader`, `arbiter`, `term_chooser`. `settings/template.yaml` lists them all.

### Changing them

Make a profile of your own that builds on `batch` and holds only what it changes:

```yaml
# settings/my_batch.yaml
extends: batch
route:
  llm_workers: 2             # an endpoint that takes fewer calls at once
external_lookup:
  run: false                 # no registries
llm:
  column_matcher:
    model: my-stronger-model # one role on another model
```

```bash
metasource batch --deposits data/my_deposits --schema my_schema --settings my_batch
```

For one run, an environment variable does the same: the command and the setting in
capitals, such as `ROUTE_LLM_WORKERS`, `EXTERNAL_LOOKUP_RUN` or `LLM_MODEL_ARBITER`.
It wins over the profile:

```bash
ROUTE_LLM_WORKERS=2 metasource batch --deposits data/my_deposits --schema my_schema --settings batch
```

A batch resumes only with the same schema, the same profile and the same switches.
Change a switch — the number of calls at once too — and the next run starts a new batch.
A change of model alone is not noticed, and the batch resumes on the new model: after
changing a model, add `--new`.

## What it prints

```text
Starting data/batch_results/my_deposits_results_2026-11-11_103000
schema: my_schema · settings: batch · models at: resolve, route, extract, external lookup · external lookup: on · model calls at once: 5
45 deposits: 0 done, 4 empty, 2 with no table, 39 to run.
No table, so not run: deposit_x, deposit_y
[1/39] deposit_a   10:30
  resolve …
  resolve: 10 of 16 columns described (17 s, 3 model calls)
  route …
  route: 21 of 61 fields have a source; 40 nothing can answer (74 s, 24 model calls)
  extract …
  extract: 16 of 61 fields filled (3 s, 1 model call)
  external-lookup …
  external-lookup: 15 fields looked up: linked 2, added 3 (2 s, 0 model calls)
  done in 1 min
  1 of 39 deposits run, 1 min so far, about 1 h 1 min left
[2/39] deposit_b   10:32
…
```

## Stop it, and go on later

Stop it any time with Ctrl-C, or let it be stopped by a crash or a lost connection.
**Run the same command again, and it goes on where it stopped:**

- a deposit with its final record is not run again;
- in a deposit without one, each stage whose file is saved is read back, not run;
- a deposit that failed is tried again.

Only the stage that was running when it stopped is lost. A new batch, in a new folder,
starts instead when the last one finished, when the schema or the settings are not
the same, or with `--new`.

## What it saves

Everything goes in a folder of its own, named after the folder of deposits and the time
the batch started, under `data/batch_results` (`--out` to put it elsewhere):

```text
data/batch_results/my_deposits_results_2026-11-11_103000/
  batch.json
  summary.csv
  deposit_a/
    deposit_a_catalog.json
    deposit_a_plan.json
    deposit_a_extracted.json
    deposit_a_external_lookups.json
    deposit_a_run.json
    deposit_a_metadata.json
    deposit_a_record.json
  deposit_b/
  …
data/batch_results/my_deposits_results_2026-11-11_103000.zip     (with --zip)
data/batch_results/my_deposits_batch_2026-11-11_103000.log
```

| File | Holds |
|---|---|
| `<deposit>_record.json` | **the final record**: each field's value, or why it has none. Written last, so a deposit with it is done |
| `<deposit>_metadata.json` | the filled fields and their values, nothing else |
| `<deposit>_catalog.json`, `_plan.json`, `_extracted.json`, `_external_lookups.json` | each stage's own file, with its working and evidence: the same files the app's **Download results** holds |
| `<deposit>_run.json` | each stage's time, model calls and outcome |
| `summary.csv` | a row per deposit, rewritten after each one |
| `batch.json` | what the batch ran with: the deposits, the schema, the settings profile and its run settings, the code's commit, and when it started and finished |
| the `.zip` | with `--zip`: the whole folder, made each time the command finishes, the file to deliver |
| the `.log` | what the command printed, one log per run. Beside the folder, so not in the zip |

Each file is written as soon as its stage is done, whole or not at all.

To deliver the results, add `--zip`: once the command has run, the batch's folder is
zipped beside it, made again whole each time. A finished batch is not run again — the
same command starts a new one — so to zip a batch that finished without `--zip`, zip its
folder yourself:

```bash
cd data/batch_results
zip -r my_deposits_results_2026-11-11_103000.zip my_deposits_results_2026-11-11_103000
```

`summary.csv` has these columns:

| Column | Means |
|---|---|
| `status` | `done`, `failed`, `empty` (no files: skipped), `no table` (skipped, see [Deposits that are skipped](#deposits-that-are-skipped)), or `to do` |
| `fields` | the fields the schema asks for |
| `filled` | the fields with a value, from the files or the registries |
| `not_applicable` | the fields that do not apply to the deposit |
| `conflict` | the fields whose sources disagree, left unsettled |
| `gaps` | what the record lacks: a required field without a value, or a field whose value is left unsettled |
| `linked` | the values linked to a registry entry |
| `seconds`, `llm_calls` | the time and model calls the deposit took |
| `error` | why a failed deposit stopped |

To read one deposit's results as a person would, open its folder in the app's
**Result viewer**.

## Deposits that are skipped

Two kinds of deposit are not run, and listed in `summary.csv` with the others:

- **`empty`**: the deposit's folder holds no files, hidden ones aside.
- **`no table`**: it holds no table, so there is nothing to describe the columns of.
  A table is a `.csv` or `.tsv` file, a `.txt` file of delimited columns, or a sheet of
  a workbook. A deposit of a manuscript, a README, or data saved as `.RData` alone has
  none. The batch names these deposits in one line before it starts.

Neither is tried again, and neither keeps the batch from finishing. Both are checked
again each time the command runs, so a deposit given a table before an unfinished batch
resumes is run.

## When a deposit fails

The batch records the error in `summary.csv`, prints it, and goes on to the next
deposit. After the batch, the last lines say how many failed. Fix the cause — a model
that could not be reached, a file that cannot be read — and run the same command again:
only the failed deposits run, from their last saved stage.
