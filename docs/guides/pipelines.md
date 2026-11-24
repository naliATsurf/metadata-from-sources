# Pipelines from Python

The commands are thin: they parse flags, call a pipeline, and print. This page calls the
same pipelines directly, which is what you want when the result goes somewhere other than
a terminal.

A pipeline module owns an *order*, never an algorithm. `metasource/pipelines/` holds seven:

| Module | Holds |
|---|---|
| `catalog` | `resolve`, `resolve_directory` — bundle files → a resolved catalog |
| `routing` | `route` — a resolved catalog → a field plan |
| `extraction` | `extract` — a field plan and its bundle → a metadata record |
| `external_lookup` | `look_up` — a metadata record → what public registries say about it |
| `field_driven` | `run` — the whole path, composed from the four above |
| `batch` | the whole path on every deposit in a folder, as `metasource batch` runs it ([Run many deposits](batch.md)) |
| `models` | `build_readers`, `build_judges`, `build_arbiter`, `build_term_chooser` — the model-backed roles a stage runs with |

## The whole path

```python
from pathlib import Path
from metasource.pipelines import build_judges, run

result = run(Path("data/quickstart/dataset"), "quickstart", judges=build_judges(),
             lookups=True)
result.resolved      # ResolvedBundle — the catalog and the files it came from
result.field_plan    # FieldPlan — where every field is answered
result.extracted     # MetadataRecord — what the files say, every value with its evidence
result.lookups       # ExternalLookups — what the registries said; None without lookups
result.record        # MetadataRecord — the final record: each field's outcome
```

Extraction refuses a routing no judge decided, so a run without `judges` has to say
which of the two it wants: `extracting=False` stops after the routing, and anything
else raises `UnjudgedRouting`. `lookups=True` asks the public registries the standard
names after extraction, which contacts them; `choosing=build_term_chooser()` adds the
model that names an ontology term. Without lookups, `record` is the extracted record's
outcomes.

## Stage by stage

Which is what you want as soon as one stage is slower or costlier than the others:
resolve once, route many times.

```python
from metasource.external_lookup import final_record
from metasource.pipelines import build_judges, extract, look_up, resolve_directory, route

resolved = resolve_directory(Path("data/quickstart/dataset"))
field_plan = route(resolved, "quickstart", judges=build_judges())
extracted = extract(field_plan, resolved, "quickstart")
lookups = look_up(extracted, "quickstart")
record = final_record(extracted, lookups)
```

Stop wherever the answer is. Described columns come from the first line, coverage from
the second, what the files say from the third, what the registries add from the fourth.

Narrow what each stage reads — they read different things for different reasons:

```python
# the resolver: which files may describe the columns
resolved = resolve_directory(bundle, dictionaries=["codebook.csv"], documents=["none"])

# the router: which of the resolution's documents are searched to answer fields
field_plan = route(resolved, "quickstart",
                   documents=[p for p in resolved.documents if p.name == "README.md"])
```

Save each stage's output and pick it up later — exactly what the commands do between
runs, with `--out` and then `--catalog` and `--plan`:

```python
from metasource.external_lookup import ExternalLookups
from metasource.extract import MetadataRecord
from metasource.router import FieldPlan, ResolvedBundle

resolved.save(Path("data/output/catalog.json"))
field_plan.save(Path("data/output/plan.yaml"))          # YAML; JSON for a .json path
extracted.save(Path("data/output/extracted.json"))      # extract --out
lookups.save(Path("data/output/external_lookups.json")) # external-lookup --out
record.save(Path("data/output/record.json"))            # the final record, --record

resolved = ResolvedBundle.load(Path("data/output/catalog.json"))
field_plan = FieldPlan.load(Path("data/output/plan.yaml"))
extracted = MetadataRecord.load(Path("data/output/extracted.json"))
lookups = ExternalLookups.load(Path("data/output/external_lookups.json"))
```

## Reading the artifacts

### The resolution

```python
catalog = resolved.catalog
len(catalog.columns)                      # 16

column = catalog.get("elev_m")
column.description                        # 'Elevation of the sampling site, from a digital elevation model'
column.units                              # 'metres'
column.link_method, column.link_confidence  # ('structured_dictionary', 'high')
column.link_evidence                      # "sites [legend] codebook row 'elev_m'"
column.corroborated_by                    # citations of sources that agreed
column.alternatives                       # every claim not taken: agrees, not_counted, …
column.distinct_count, column.distinct_values   # what the values look like

catalog.search("elevation above sea level", k=3)  # the router's own search, enriched
catalog.conflicts                                # claims the sources disagreed on
```

`catalog.find(name, resource)` disambiguates a column name that occurs in two tables.

### The field plan

```python
field_plan.coverage()
# {'total': 30, 'routed': …, 'unanswered': [the fields nothing answers],
#  'by_source_type': {'document': …, 'column': …, 'tool': …},
#  'by_match': {'low': …, 'medium': …, 'high': …}}

field_plan.unanswered()     # fields nothing answers — the finding, before extraction
field_plan.judged           # did judges decide this plan, or BM25?
field_plan.to_dict()        # the whole artifact, JSON-friendly
```

One field:

```python
routing = field_plan.routings["taxa_recorded"]
routing.source_types(), routing.match    # (['column'], 'high'): the leading source's first
[c.match for c in routing.candidates]    # each source's own grade
# The judge_* and tool_* fields are filled when judges ran; without them they are empty
# and the candidates are BM25's ranking.
routing.candidates                       # EvidenceRefs: where the value may be read
routing.judge_choice, routing.judge_note # what a judge picked, and why
routing.judge_values                     # each passage's value, its quotes and where
routing.description_values               # a value read in a column's description, and
                                         # the row or sentence the description is from
routing.judge_grounded                   # was every quote found in the source?
routing.tool_choice, routing.tool_arguments   # the tool, and the table/columns bound to it
routing.mismatches, routing.varies       # type or unit problems; a column that varies
```

### The record

What the files say, `extracted`; the final record has the same shape, each field's
outcome without the values considered and the evidence.

```python
record = extracted
record.coverage()
# {'total': 30, 'filled': …, 'gaps': …,
#  'by_status': {'filled': …, 'not_stated': …, 'not_applicable': …, …},
#  'by_assurance': {'high': …, 'medium': …, 'low': …}}

record.metadata()   # the plain mapping — what a catalogue takes: filled fields, and a
                    # varying field's values as a list
record.gaps         # required fields left empty, and fields whose evidence did not settle
record.evidence     # the evidence log's entries the values cite, with the calls that produced them
record.save(Path("data/output/record.json"))
```

One field:

```python
value = record.values["record_count"]
value.value, value.status      # (180, 'filled')
value.required                 # does the standard require it? empty, it is a gap
value.citation                 # 'get_item_count(measurements)'
value.evidence                 # the evidence log's ids the value was read from
value.support                  # computed | quoted | interpreted | classified | assumed
                               # | looked_up — how it follows
value.match                    # is this the right source? the routing's, or the reader's
value.assurance                # the weaker of the two
value.considered               # every value the evidence offered, chosen or not
value.reason                   # why it is not filled, or how one value was chosen
```

### The lookups

```python
looked = lookups.fields["species"]
looked.outcome           # linked | added | confirmed | differs | several | not_found | not_made
looked.note              # what the outcome rests on, in a sentence
looked.identifier        # the entries the value is: id, persistent URI, name, release
looked.entries           # every record the registries gave, the query and where
lookups.fields["families"].found.value   # what the registries give a field the files left empty
```

## Adding a model

Model-backed roles are built separately and handed in, so no stage reaches for a model on
its own and the deterministic path never needs a key.

```python
from metasource.pipelines import build_arbiter, build_judges, build_readers, build_term_chooser

resolved = resolve_directory(bundle, readers=build_readers())        # a model reads prose
field_plan = route(resolved, "quickstart",
                   judges=build_judges(workers=8))                   # models judge, and
                                                                     # read values in prose
extracted = extract(field_plan, resolved, "quickstart",
                    arbiter=build_arbiter().arbiter)                 # a model settles
lookups = look_up(extracted, "quickstart",
                  chooser=build_term_chooser().chooser)              # a model names terms
```

The router's passage reader reads a value stated in prose, with the passage in view, and
extraction checks it against the sentences it quoted. Extraction's one model is the
arbiter: without it, values code cannot settle stay in conflict. The external lookup's is
the term chooser: without it, only a term written as the value is linked.

They take the same shape of options:

```python
from metasource.config import llm_settings

build_judges(
    enabled=True,        # False gives you the deterministic path back
    batch=True,          # False asks about one field per call
    workers=8,           # concurrent calls
    refresh_tool_cache=False,
    models={"column_matcher": llm_settings("column_matcher", model="my-model")},
                         # a role's model; the others keep their configured ones
    log=lambda kind, text: print(kind, text[:200]),            # every prompt and reply
)
```

Count what a run cost:

```python
from metasource.llm_calls import count_llm_calls

with count_llm_calls() as calls:
    field_plan = route(resolved, "quickstart", judges=build_judges())
print(calls.calls, "model calls")
```

## Tuning the numbers

Passage sizes, batch sizes, sampling and the resolver's cut-offs live in
`metasource/thresholds.py`, and are read when a value is needed rather than at import. Set one
under `thresholds:` in a settings profile (`settings/template.yaml` lists them all), in `.env`
as `THRESHOLD_<NAME>`, or scope it to a block:

```python
from dataclasses import replace
from metasource import thresholds

with thresholds.use(replace(thresholds.current(), router_max_fields_per_call=10)):
    field_plan = route(resolved, "quickstart", judges=build_judges())
```

`thresholds.specs()` lists every threshold with its stage, label and help — it is what the
app's settings panel renders.

## Stopping a run

A run is a long sequence of slow calls, and a caller may change its mind. Stopping is
cooperative — a Python thread cannot be killed — so the run is given a way to be asked
and looks at the question where stopping is safe: before each model call, and before
each field is read.

```python
import threading
from metasource import cancel

stop = threading.Event()

with cancel.cancel_on(stop.is_set):
    try:
        field_plan = route(resolved, standard, judges=build_judges())
    except cancel.Cancelled:
        ...             # somebody asked; nothing half-written was kept
```

Set the event from another thread — a button, a signal handler, a deadline — and the run
ends at its next checkpoint. `Cancelled` is raised *between* pieces of work, so there is
no partial artifact to clean up. Outside a `cancel_on` block the checkpoints cost a
context-variable read and nothing else, so a caller that never stops anything is
unaffected.

## Settling what the evidence does not

Extraction has one decision in it: which value to take when two sources disagree. That
is a seam, not a rule — `ByAssurance` (the default) takes the best-backed value,
declines a tie and leaves the data disagreeing with the documents unsettled, and
anything with a `settle` method can replace it.

```python
from metasource.extract import Arbiter, Settlement

class AskTheReviewer(Arbiter):
    def settle(self, *, spec, candidates):
        chosen = show_them(spec, candidates)          # a prompt, a form, a queue
        return Settlement(status="filled", chosen=chosen,
                          considered=tuple(candidates),
                          reason="a reviewer chose it")

record = extract(field_plan, resolved, standard, arbiter=AskTheReviewer())
```

An arbiter is handed every candidate with its value, citation, evidence and grade —
which is what a debate between models would need as much as a person would.

## Worked examples

`examples/describe_columns.py` runs the catalog stage and prints everything above for the
sample bundle: the resolved table, the evidence behind a meaning, the enriched search, and
what changes when the codebook is taken away.
`examples/extract_with_your_own_arbiter.py` runs the whole path with a judge written in
code, no model, and
settles the same record two ways.

```bash
python examples/describe_columns.py
python examples/extract_with_your_own_arbiter.py
```

Next: [Working with the modules](modules.md), for what happens inside a stage.
