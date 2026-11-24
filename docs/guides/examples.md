# Examples

Scripts that use `metasource` the way your own code would: the Python ones import the
installed package, and the shell ones call the installed `metasource` command. None of
them reach into the source tree, so what works here works in a project that only
installed the library.

## Environment setup
- python: 3.11+
- dependencies: `pyproject.toml`

```bash
make setup                   # installs the package, with the `metasource` command
source .venv/bin/activate    # or prefix every command below with `uv run`
```

Every example runs on the sample deposit in `data/quickstart/dataset` unless you pass another.
The ones marked *needs a model* call the configured model and need its key in `.env`;
the rest need no model and no key. For what each stage does, see the [command line guide](cli.md) and
[Quickstart](../get-started/quickstart.md).

## From Python

These show what a flag cannot: a stage's objects, and the seams where your own code
plugs in.

### Describe a bundle's columns
Runs catalog resolution on its own and prints what it produced: every column's resolved
meaning, units, tier and confidence; the citation and corroboration behind one; a search
of the enriched catalog reaching a column whose name says nothing (`ctmax`); and what is
left once the codebook is taken away.

```bash
python examples/describe_columns.py                   # the sample deposit
python examples/describe_columns.py path/to/bundle
```

### Route with your own judge
Routes a bundle with a column matcher written in code and a passage reader whose model
call is a stub — the two seams every LLM role in the pipeline hangs on.

```bash
python examples/route_with_your_own_judge.py
```

### Extract with your own arbiter
Runs the whole path on the sample deposit with a judge written in code, no model, then
extracts the same routing twice: once with the arbiter that ships (the best-backed value wins, and a tie is left
unsettled) and once with a reviewer as the arbiter. The one decision extraction makes,
and the seam a debate or a person plugs into.

```bash
python examples/extract_with_your_own_arbiter.py
```

## From the command line

These chain the `metasource` commands through files, with the flag combinations a real
run uses. Each prints every command before running it, so the output reads as a
transcript. Each takes a bundle and a folder to save into, and makes a temporary folder
when you give none. [Chain the stages](cli.md) explains the rules they follow.

### Resolve a bundle
Resolves a bundle, then again without its codebook (`--dictionary none`) and without its
documents (`--doc none`), which is how you find out what each source was carrying. It
ends by saving the resolution that `route` reads.

```bash
examples/cli/resolve_a_bundle.sh                       # the sample deposit
examples/cli/resolve_a_bundle.sh path/to/bundle out/
```

### Route a bundle
Resolves once, then routes the saved resolution three ways: the default standard with
each field's working (`--debug`), a standard of your own written to a `.yaml` file,
and a smaller recall budget with no documents searched (`--candidates 3 --search-doc
none`), where the fields only prose answers come back unanswered. Last, `extract`
refuses the plan, because no judge decided it.

```bash
examples/cli/route_a_bundle.sh
examples/cli/route_a_bundle.sh path/to/bundle out/
```

### Extract a record — *needs a model*
Routes with the LLM roles (`route --llm --llm-workers 8`), whose passage reader reads
each value stated in prose, then extracts that plan with `extract --llm --debug`: the
arbiter settles what code left in conflict, and each field's working shows why its
value was chosen. It writes what the files say, with the evidence (`extracted.json`),
and the record (`record.json`).

```bash
examples/cli/extract_a_record.sh
examples/cli/extract_a_record.sh path/to/bundle out/
```

### The whole path — *needs a model*
A folder in, a record out, with every LLM role on: `--llm` on `resolve`, `route`,
`extract` and `external-lookup`, the same `--standard` passed to `route` and `extract`.
`extract` writes what the files say (`extracted.json`) and the record; `external-lookup`
asks the public registries the standard names and writes the record again, with what
they added. It contacts those registries and OLS. Start here to run the pipeline on your
own data.

```bash
examples/cli/whole_path.sh
examples/cli/whole_path.sh path/to/bundle my_standard.yaml out/
```

## Held to running

`tests/test_examples.py` runs every example that needs no model. For the two that do, it
checks the syntax, and checks that every flag they pass is still one the command takes.
A renamed flag fails there, before a reader finds it.
