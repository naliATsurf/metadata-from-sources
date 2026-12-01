# Extending

Things people usually add: a schema, a public registry, a tool, a judge, a model. Each
has one place to add it, and the rest of the pipeline picks it up.

## A metadata schema

A schema is a YAML file, kept with the data rather than in the code: the library holds
none, and so is tied to no domain. [Writing a schema](schema.md) has its format — every
key a file, a property and a field can hold — with examples from `quickstart.yaml`.

## A public registry

The registries are in `metasource/registries/`. A new one is a `RegistryClient` subclass
— its `name`, the `parts` a lookup can take, the `edition` it answers from, and
`look_up(query)` — added to `REGISTRIES`. Its replies come through the `fetch` it is
given, which returns the reply's text, so its tests run on saved replies, as
`tests/test_registries.py` does. This one, a lab's register of its sites, answers from
a list; `examples/add_a_registry.py` adds it and looks a record up in it. A schema's
field then names it in `link_to`
([Writing a schema](schema.md#fields-looked-up-in-public-registries)).

```{literalinclude} ../../examples/add_a_registry.py
:language: python
:pyobject: LabSites
```

## A tool that answers a field

A tool whose result *is* a metadata value can be routed to. Declare it once, with
`context_tool` and `ColumnArg` from `metasource.tools.base`, and the router does the
rest. This one is `examples/add_a_tool.py`, which routes a field to it and runs it:

```{literalinclude} ../../examples/add_a_tool.py
:language: python
:pyobject: get_value_range
```

What happens then, without any further wiring:

1. the **tool matcher** is shown the tool and decides which fields it computes — it sees
   the description and the `column_args`, never the data;
2. the **column matcher** is asked which column fills `time_column`, as one more line in
   its field list;
3. **code** binds them: every argument answered, and the argument's column checked against
   `values="temporal"`. A tool missing an argument does not run, and the field falls back.

`answers_field=True` with an undeclared argument fails at import, so a tool cannot quietly
become unroutable.

**Return the value, and only the value.** Extraction writes the result into the record
as it is: a count, a list of names, a `{"start", "end"}` period, a bounding box. A report
around it — the table it ran on, the columns, counts beside the answer — is not a value
any field takes, and leaves every field the tool answers invalid. Extraction writes the
value the way its field takes it (a count as `"36"` for a text field, a dict as its keys
and values), so one tool serves fields typed differently in different schemas. A tool
that finds nothing returns `None` or raises; neither fills the field.

## A judge that is not a model

Every judge is an interface. Implement the method and hand it in. This column matcher,
from `metasource.router`, is `examples/route_with_a_judge_in_code.py`, which runs it
with a stubbed passage reader beside it:

```{literalinclude} ../../examples/route_with_a_judge_in_code.py
:language: python
:pyobject: NameMatcher
```

```python
field_plan = route(resolved, "quickstart", judges=Judges(columns=NameMatcher()))
```

The same applies to `ToolMatcher.match` and `PassageReader.read` / `read_many`.

**Or replace the model call, not the judge.** Every LLM-backed role takes a plain
`prompt -> text` callable, so logging, caching, recording fixtures and testing all hang
there:

```python
from metasource.router.column_matcher import LLMColumnMatcher

def cached(invoke, store: dict):
    def call(prompt: str) -> str:
        if prompt not in store:
            store[prompt] = invoke(prompt)
        return store[prompt]
    return call

matcher = LLMColumnMatcher(cached(my_model, {}))
```

## An arbiter: settling what the evidence does not

Extraction has exactly one decision in it. Everything else is a reading or a rule — run
the tool the router bound, read the column it matched, re-read the sentence it located,
check the value against the field's type. The decision is which value to take when two
sources give a field two different values, and that is a seam, because "the best-backed
value wins" is a policy rather than a law. This arbiter, an `Arbiter` returning a
`Settlement` (both from `metasource.extract`), is `examples/extract_with_a_reviewer.py`:

```{literalinclude} ../../examples/extract_with_a_reviewer.py
:language: python
:pyobject: AskTheReviewer
```

```python
record = extract(field_plan, resolved, schema, arbiter=AskTheReviewer())
```

An arbiter is handed every candidate with its `value`, `citation`, `evidence`, `support`
and `assurance` — which is what a debate between models would need as much as a person
would. Whatever it returns, it returns a `Settlement`: a choice, a status and a reason,
never a value of its own.

What ships is `ByAssurance`. It corroborates identical values, leaves the data and the
documents disagreeing as `conflict` (a grade does not say which source is right about
the field), treats one source's several values as variation rather than disagreement,
ranks the rest by assurance, and **declines a tie**: when the strongest grade is shared, the field comes back `conflict`
with every candidate kept, because a tie-break invented from source order would dress a
coin flip as a decision. Those are exactly the fields a debate or a reviewer would work
through. `examples/extract_with_a_reviewer.py` runs both policies over one record.

Catalog resolution has an arbiter of its own, for a column's meaning rather than a
field's value: `ClaimArbiter`, passed as `resolve_catalog(..., claim_arbiter=...)`. It
is handed the columns left **contested** — sources describing a column differently,
equally backed — and returns a `Ruling` for each: the number of the claim to take, or
`None` and why not. Only a claim still in contention may be taken: one the column's
values refute, or of a lower tier, may not. The default declines every column, so each
stays contested with its claims kept; `LLMClaimArbiter` asks a model about all of them
in one call.

## A model, or another endpoint

Any OpenAI-compatible endpoint works, self-hosted or hosted. `.env` defines each one
under a name of your own (`LLM_ENDPOINT_<NAME>_URL`, and `LLM_ENDPOINT_<NAME>_KEY` if it
asks for one), and a settings profile decides which endpoint and model each role uses —
`settings/default.yaml`, or another chosen with `--settings`:

```yaml
llm:
  endpoint: local           # every role that names no endpoint of its own
  model: my-model           # every role that names no model of its own
  column_matcher:           # the router's hardest call
    model: my-stronger-model
  claim_comparer:           # compares short descriptions
    model: my-small-model
```

Every role in `metasource/llm_roles.py` is a setting under its own key. Or per run, for
the roles one builder makes:

```python
from metasource.config import llm_settings
from metasource.pipelines import build_judges

judges = build_judges(models={
    "column_matcher": llm_settings("column_matcher", model="my-stronger-model"),
})   # the tool matcher and passage reader keep their configured models
```

A model behind some other API is a callable away — build the client yourself and pass its
`invoke` to the roles, as in the caching example above. Nothing in the pipeline depends on
a particular client.

New roles belong in `metasource/llm_roles.py`: the registry is the one source for a role's
model setting (`llm.<role>`, `LLM_MODEL_<ROLE>`, its `--<role>-*` flags and its row in the
app's settings panel) and for the generated [Prompt reference](../reference/prompts.md),
and a test fails when an LLM-backed class in the pipeline is missing from it. Build the
role in `metasource/pipelines/models.py` with `invoker("<role>")`.

## A threshold

Add a field to `Thresholds` in `metasource/thresholds.py` with its stage, label, help and
default. It is then settable under `thresholds:` in a settings profile or by
`THRESHOLD_<NAME>` in `.env`, appears in the app's settings panel, and is readable with
`thresholds.current()` — no other wiring. Then run `python -m metasource.settings`, which
rewrites `settings/template.yaml` from the code: a test fails until it has.

## Testing what you added

The deterministic path needs no model, and every judge takes a stub, so tests stay fast
and offline:

```python
import json
from metasource.router.column_matcher import LLMColumnMatcher

def scripted(reply):
    def invoke(prompt: str) -> str:
        return reply
    return invoke

matcher = LLMColumnMatcher(scripted(json.dumps({"title": {"choice": None}})))
```

Useful fixtures: `metasource.tools.base.clear_registry()` between tests that register tools, and
`thresholds.use(...)` to scope a threshold to a block.
