# Settings

Two places configure a run, and they hold different things:

| `.env` | A settings profile, `settings/<name>.yaml` |
|---|---|
| what is secret or belongs to one machine: where the models are served, the deployment's variables | what a run *does*: which model each LLM role runs, and the thresholds it decides by |
| never committed | kept side by side, compared and named |

`.env.template` lists what `.env` holds. `settings/template.yaml` lists every setting a
profile can hold, commented out at its default, and the
[Settings reference](../reference/settings.md) says what each one does.

## Where the models are served

Any OpenAI-compatible endpoint: a self-hosted server such as vLLM, TGI, Ollama or
llama.cpp, or a hosted service. `.env` defines each one under a name of your own — its
base URL, and its key if it asks for one:

```bash
LLM_ENDPOINT_LOCAL_URL=http://localhost:8000/v1       # the endpoint named `local`
LLM_ENDPOINT_CLUSTER_URL=https://llm.example.org/v1   # the endpoint named `cluster`
LLM_ENDPOINT_CLUSTER_KEY=...
```

and a profile picks one by name, `llm.endpoint` for every role, usually in
`settings/default.yaml`. There is no endpoint a role falls back to: like a model, an
endpoint is named, not assumed, and a run that needs one and has none says so, listing
the endpoints `.env` defines.

```yaml
llm:
  endpoint: local                # every role, unless it names its own
  model: my-model
  column_matcher:
    endpoint: cluster            # the column matcher on a stronger model elsewhere
    model: my-stronger-model
```

A vLLM server usually serves one model, so a role on a model of its own is often on an
endpoint of its own. An endpoint uses only its own key, so a key is never sent to
another host. The same choice is a role's `--<role>-endpoint` flag on
the command that runs it, and the **Endpoint** menu beside each role's model in the
app's settings panel, which lists the endpoints `.env` defines.

## A profile

```yaml
# settings/my_profile.yaml
llm:
  model: my-model
  column_matcher:               # one role on a model of its own
    model: my-stronger-model
  claim_comparer:
    model: my-small-model
thresholds:
  router_max_fields_per_call: 10
```

Each model is named as its endpoint names it. `llm.model` applies to every role that
does not name its own, and there is no built-in default: a model is named, not assumed.
Every LLM role is a model setting of its own, under its name in
`metasource/llm_roles.py`, grouped by the command whose `--llm` runs it:

| Command | Its roles |
|---|---|
| `resolve --llm` | `prose_reader`, `claim_comparer`, `claim_arbiter` |
| `route --llm` | `tool_matcher`, `column_matcher`, `passage_reader` |
| `extract --llm` | `arbiter` |
| `external-lookup --llm` | `term_chooser` |

The [Settings reference](../reference/settings.md) says what each decides and what model
it wants. A threshold left out keeps its default.

A key the profile does not know is refused, with the keys it does know, so a typo cannot
quietly change nothing and an API key cannot end up in a file meant to be committed.

## A command's switches and budgets

Beside models and thresholds, a profile can set how each command runs, under the
command's name: whether its LLM roles run, how many candidates the router keeps, and
how many LLM calls go at once.

```yaml
resolve:
  llm: true
route:
  llm: true
  llm_workers: 16
extract:
  llm: true
external_lookup:
  run: true       # a pipeline asks the public registries after extraction
  llm: true       # with the term chooser on
```

`external_lookup.run` decides whether a pipeline, the app's Pipeline page or `metasource
batch`, runs the external lookup after extraction. It contacts the registries and OLS,
so it is off unless a profile turns it on. The `external-lookup` command always runs it.

Each is the default of a flag, so `--help` shows it, and a flag given on the command line
still wins for that run: `--no-llm` turns off what the profile turned on.
A run's inputs and outputs — the bundle, the catalog, where to write, which documents,
`--debug` — stay flags only. The app's settings panel starts from the same values.

## Choosing one

```bash
metasource route --catalog data/output/catalog.json --settings thorough
METASOURCE_SETTINGS=economical metasource resolve
```

The profile in force is the one `--settings` names, else `METASOURCE_SETTINGS`, else
`settings/default.yaml` when it exists. Each takes a name in `settings/` or the path to a
`.yaml` file. `--settings` is read before the command builds its options, so `--help`
shows the model the profile gives:

```bash
metasource route --settings economical --help
```

## The profiles that ship

| Profile | For |
|---|---|
| `default` | used when no other is chosen |
| `thorough` | more reading and smaller batches: more model calls, fewer answers missed or blurred together. A final run, or grading the router |
| `economical` | fewer, larger calls: iterating on a large bundle |
| `llm_all_stages` | the LLM roles on at every stage, on `default`'s models |
| `batch` | `llm_all_stages` with the external lookup and its term chooser on, and five model calls at once: `metasource batch` |

## Defaults, and what a profile builds on

Every setting has a built-in default, declared in the code beside what the setting is, so
the library runs with no profile at all; `settings/template.yaml` lists them. On top of
those, `settings/default.yaml` holds the choices every run shares, such as which endpoint
and model the roles use, and every other profile builds on it, holding only what it
changes:

```yaml
# settings/thorough.yaml
thresholds:
  router_max_fields_per_call: 5
```

`thorough` keeps every model `default.yaml` names and changes one number. Profiles are
merged key by key, so a role whose model the base names keeps it unless the profile names
it again. A profile can build on another instead, `extends: <name>`, which itself builds on
`default.yaml`.

## When `.env` sets it too

Every setting has an environment variable, and the variable wins. That keeps a deployment
configured through its environment working, and makes a one-off change a prefix rather
than an edit:

```bash
LLM_MODEL_COLUMN_MATCHER=my-stronger-model metasource route --catalog data/output/catalog.json --llm
```

A variable that overrides the profile is reported, since a profile that seems to change
nothing is otherwise a puzzle:

```text
UserWarning: LLM_MODEL_COLUMN_MATCHER in the environment overrides llm.column_matcher.model in …/settings/default.yaml.
```

## Moving settings out of `.env`

Each key is named after its variable:

| In `.env` | In a profile |
|---|---|
| `LLM_ENDPOINT`, `LLM_MODEL` | `llm.endpoint`, `llm.model` |
| `LLM_<FIELD>_<ROLE>`, e.g. `LLM_MODEL_PASSAGE_READER` | `llm.<role>.<field>`, e.g. `llm.passage_reader.model` |
| `THRESHOLD_<NAME>`, e.g. `THRESHOLD_ROUTER_MAX_FIELDS_PER_CALL` | `thresholds.<name>`, e.g. `thresholds.router_max_fields_per_call` |
| `<COMMAND>_<NAME>`, e.g. `ROUTE_LLM_WORKERS` | `<command>.<name>`, e.g. `route.llm_workers` |

Then delete the lines from `.env`: while they are there, they win.

## In the app

The app's settings panel starts from the profile in force and the environment, and its
**Reset** button returns to them. To open it on another profile, start it with one:

```bash
METASOURCE_SETTINGS=thorough make demo
```
