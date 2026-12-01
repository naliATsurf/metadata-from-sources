# Examples

Each example is the code of a section of the quickstart or a guide. The section shows
the example's own lines, so what you read is what runs. The Python ones import the
installed package, and the shell ones call the installed `metasource` command, so what
works here works in a project that only installed the library.

Run them from the repository's root, after `make setup` and `source .venv/bin/activate`
(or prefix each with `uv run`). They use the sample deposit in `data/quickstart/dataset`,
and save what they make in `data/output`. The ones that need a model call the one named
in `settings/default.yaml`, with its endpoint in `.env`; the ones that need the network
ask the public registries and OLS.

| Example | Shown in | Needs |
|---|---|---|
| `examples/cli/quickstart_without_a_model.sh` | [Quickstart: without a model](../get-started/quickstart.md#without-a-model-the-columns-and-the-routing) | nothing |
| `examples/cli/quickstart_with_a_model.sh` | [Quickstart: the record](../get-started/quickstart.md#the-record-four-commands); [Command line, steps 4 to 6](cli.md#4-extract-the-record) | a model, the network |
| `examples/quickstart.py` | [Quickstart: the same from Python](../get-started/quickstart.md#the-same-from-python) | a model, the network |
| `examples/cli/describe_the_columns.sh` | [Command line, step 1](cli.md#1-describe-the-columns) | nothing |
| `examples/cli/route_a_schema.sh` | [Command line, steps 2 and 3](cli.md#2-route-a-schema-over-it) | nothing |
| `examples/cli/run_every_deposit.sh` | [Command line, step 7](cli.md#7-run-every-deposit-in-a-folder); [Run many deposits](batch.md#run-it) | a model, the network |
| `examples/describe_columns.py` | [Python: the resolution](pipelines.md#the-resolution) | nothing |
| `examples/route_with_a_judge_in_code.py` | [Extending: a judge that is not a model](extending.md#a-judge-that-is-not-a-model) | nothing |
| `examples/extract_with_a_reviewer.py` | [Extending: an arbiter](extending.md#an-arbiter-settling-what-the-evidence-does-not); [Python: settling](pipelines.md#settling-what-the-evidence-does-not) | nothing |
| `examples/add_a_tool.py` | [Extending: a tool that answers a field](extending.md#a-tool-that-answers-a-field) | nothing |
| `examples/add_a_registry.py` | [Extending: a public registry](extending.md#a-public-registry) | nothing |

```bash
examples/cli/quickstart_without_a_model.sh
python examples/add_a_tool.py
```

## Held to running

`tests/test_examples.py` runs every example that needs nothing, in a copy of the sample
deposit. It runs `examples/quickstart.py` too, with every model call answered "nothing
stated" and the network shut, so its code runs even though its answers are empty. The
shell scripts that need a model are checked for their syntax, and for flags their
command no longer takes. Every place a page shows an example's lines is checked to find
them, so a page cannot show code that is no longer there.
