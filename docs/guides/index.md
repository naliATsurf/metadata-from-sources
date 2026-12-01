# Guides

```{toctree}
:maxdepth: 1

cli
batch
dataset-files
schema
settings
demo
pipelines
modules
extending
examples
```

| Guide | For |
|---|---|
| [Command line](cli.md) | running the stages from a terminal, and reading what they print |
| [Run many deposits](batch.md) | `metasource batch`: every deposit in a folder, results saved as they are made, resumed when stopped |
| [Dataset files](dataset-files.md) | which files a dataset's folder may hold, and how each is read: tables, workbooks, documents |
| [Writing a schema](schema.md) | the YAML file of fields a record fills: every key, and how to write each one |
| [Settings](settings.md) | which model each LLM role runs on, and the thresholds: profiles, and what stays in `.env` |
| [Demo app](demo.md) | the same stages in a browser, with every setting in one panel |
| [Pipelines from Python](pipelines.md) | the four stages as functions, and the artifacts they return |
| [Working with the modules](modules.md) | going under a stage: contexts, the catalog, the router, the judges, extraction, the registries and vocabularies |
| [Extending](extending.md) | your own registry, tool, judge or model |
| [Examples](examples.md) | short scripts, each showing one stage |

Every guide runs on the sample deposit in `data/quickstart/dataset`, and every snippet has
been run. New here? Start with the [Overview](../get-started/overview.md).
