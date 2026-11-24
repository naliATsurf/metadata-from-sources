# Working with the modules

Under every pipeline is a layer that owns one algorithm. This page calls those layers
directly — which is what you do when you are building on one of them rather than running
the path.

| Layer | Module | Owns |
|---|---|---|
| Context | `metasource.context` | reading tables and documents, and searching them |
| Catalog | `metasource.router.catalog` | what each column means, on what evidence |
| Standards | `metasource.standards` | a metadata standard read as its fields |
| Routing | `metasource.router.route` | which source answers which field |
| Type fit | `metasource.router.type_fit` | whether a candidate's type and units fit |
| Judges | `metasource.router.tool_matcher`, `column_matcher`, `passage_reader` | a model's verdict, refereed |
| Tools | `metasource.tools` | deterministic computations over a context |
| Extraction | `metasource.extract` | reading each routed source into a value, its support, and the record |
| External lookup | `metasource.external_lookup` | asking registries and vocabularies about a record, and the final record |
| Registries | `metasource.registries` | one client per public registry: Catalogue of Life, NCBI Taxonomy, GeoNames |
| Vocabularies | `metasource.vocabularies` | searching an ontology in OLS for the terms a value could name |

## Contexts: reading a file

A context is one file or folder, read lazily, with a search over it.

```python
from metasource.context import create_context

table = create_context("data/quickstart/dataset/measurements.csv", name="measurements")
table.resources                                        # ['measurements']
table.get_resource_info("measurements").field_names    # ['obs_id', 'site_id', 'samp_dt', …]
table.read_resource("measurements", limit=5)           # a DataFrame

doc = create_context("data/quickstart/dataset/README.md", name="readme")
doc.read_text("readme")[:80]
[c.start_offset for c in doc.iter_chunks("readme")][:5]   # paragraphs or sections
doc.search("point-count protocol", k=2)                # EvidenceRefs with (start, end) spans
```

Everything above a context depends on this interface only, which is why a new modality is
a new context class rather than an edit everywhere.

## Catalog: resolving meanings yourself

```python
from metasource.router import resolve_bundle, resolve_catalog

catalog = resolve_catalog(table, sources=[codebook, readme])       # one table
catalog = resolve_bundle([measurements, sites], sources=[codebook])   # one catalog, many tables
```

`sources` are auto-classified: a table whose values are the data's column names is read as
a codebook, a text file is kept for the reader and scanned for a glossary. Nothing depends
on a filename.

Pass a reader to have a model read the narrative, a comparer to decide which
differently worded claims mean the same, and an arbiter to take one of a column's
claims when its sources disagree and nothing in the evidence settles which is right:

```python
from metasource.router import (
    CachedProseReader, LLMClaimArbiter, LLMClaimComparer, LLMProseReader,
)

invoke = lambda prompt: my_model(prompt)          # any prompt -> text callable
catalog = resolve_catalog(
    table, sources=[readme],
    prose_reader=CachedProseReader(LLMProseReader(invoke)),
    claim_comparer=LLMClaimComparer(invoke),
    claim_arbiter=LLMClaimArbiter(invoke),
)
```

Without an arbiter, such a column is left **contested** (`link_method="contested"`): no
description is taken, and every claim is kept in `alternatives`, numbered by the meaning
it states. Nothing is ever chosen by the order the sources come in.

All three are interfaces, not classes to inherit from: implement `read_many`,
`group_many` or `settle_many` and you have replaced the model with whatever you like.

## Standards: a standard as fields

```python
from metasource.standards import read_standard

standard = read_standard("quickstart")   # or a path to a .yaml standard
for field in standard.fields[:3]:
    field.path, field.type, field.required, field.description
# ('title', 'str', True, 'Title of the dataset')
```

A file is read again only once it has changed, so reading a standard is cheap.

The description is what the router routes on, so it is the part worth writing carefully.

## Routing: the layer itself

`route_fields` is the whole of routing, and takes its judges as arguments:

```python
from metasource.router import route_fields

field_plan = route_fields(
    standard,
    catalog=catalog,
    docs=[readme],          # Searchable contexts
    k=5,                    # candidates per field
    tool_matcher=None,      # the judges, all optional
    matcher=None,
    reader=None,
)
```

With none of them it is BM25 and rank 1 wins. With them, nothing is filtered lexically:
the column matcher sees the whole catalog and the passage reader reads every passage.

Grade a candidate yourself:

```python
from metasource.router import mismatch, mismatches, variations

mismatch(field, column)      # "field asks for a name; days holds numbers (int64)", or None
mismatches(field, routing.candidates, catalog)   # the same, per candidate, as ref — reason
variations(field, routing.candidates, catalog)   # columns that hold more than one value
```

These only ever lower confidence. A blunt rule that removed candidates would hide right
answers, so it grades instead.

## Judges: calling one on its own

Each judge is a seam with a small interface. The column matcher, with the cards it rules
on built from a catalog:

```python
from metasource.router.column_matcher import LLMColumnMatcher, group_card, merge_columns

cards = [group_card(group) for group in merge_columns(catalog.columns)]
verdicts = LLMColumnMatcher(invoke).match(fields=standard.fields[:5], cards=cards)
verdicts["thermal_limit_units"].choice    # 'measurements::ctmax', or None to abstain
verdicts["temperature_units"].because     # why
verdicts["temperature_units"].confidence  # high | medium | low
```

The passage reader, one passage at a time:

```python
from metasource.router.passage_reader import LLMPassageReader, passage_card

card = passage_card(candidate, doc.read_text("readme"))
verdict = LLMPassageReader(invoke).read(fields=[field], passage=card)[field.path]
verdict.quotes, verdict.grounded      # the sentences, and whether all were found
```

Every verdict is refereed by code before the router uses it: a ref that was not shown is
discarded, a quote that cannot be located caps confidence at `low`, a garbled reply
abstains. A call that fails — the endpoint cannot be reached, refuses the key, or does not
serve the model — stops the run with what failed, rather than reading as a judge that
found nothing. `metasource/llm_roles.py` lists each role with its prompt and what its referee checks.

## Tools

```python
from metasource.tools import all_tools, field_answering_tools, register_context
from metasource.tools.tabular.profiling import get_field_names
from metasource.tools.tabular.temporal import get_temporal_extent

[t.name for t in all_tools()]                     # every tool
[t.name for t in field_answering_tools()]         # tools whose result is a metadata value
get_temporal_extent.column_args                   # the columns such a tool must be given

key = register_context("my-run", table)           # a tool runs on a context by its key
get_field_names(key, resource="measurements")     # a call is cached and logged as evidence
```

A tool declares the capability it needs (`requires=TabularContext`), and refuses a
context without it, so which tool runs on what is a capability check rather than a
table someone maintains.

## Extraction: a plan read into a record

`extract_fields` is the whole of extraction. It reads each field from the sources its
routing names, and settles what they disagree on with the arbiter it is given:

```python
from metasource.extract import ByAssurance, extract_fields

extracted = extract_fields(field_plan, resolved, "quickstart", arbiter=ByAssurance())
value = extracted.values["record_count"]
value.value, value.citation     # (180, 'get_item_count(measurements)')
value.support, value.match      # how it follows from its evidence; is it the right source
value.assurance                 # the weaker of the two
```

It refuses a plan no judge decided (`UnjudgedRouting`), and one whose files changed since
the catalog was made (`FilesChanged`). The grades are functions of their own:

```python
from metasource.extract import assurance

assurance("high", "interpreted")    # 'low': a value is only as good as the weaker grade
```

## External lookup: registries and vocabularies

`look_up_record` asks the registries a record's standard names about the fields it looks
up, and OLS about the values it links to an ontology. What it found is kept apart from
the record; `final_record` joins the two:

```python
from metasource.external_lookup import final_record, look_up_record
from metasource.registries import open_registries
from metasource.vocabularies import Ols

lookups = look_up_record(extracted, open_registries(), "quickstart", ols=Ols())
looked = lookups.fields["families"]
looked.outcome, looked.found.value      # ('added', ['Gammaridae', 'Baetidae', …])
record = final_record(extracted, lookups)
```

This contacts the registries and OLS. Every client takes a `fetch`, a function from a
URL and its parameters to the reply's text, so a test or an offline run hands over saved
replies instead, as `tests/registry_replies.py` does.

A registry answers one query at a time:

```python
from metasource.registries import CatalogueOfLife

answer = CatalogueOfLife().look_up("Gammarus duebeni")
answer.match                                    # how the name matched: exact, variant, …
[(r.id, r.name, r.status, r.parts["family"]) for r in answer.records]
# [('6JWXK', 'Gammarus duebeni', 'accepted', 'Gammaridae')]
```

A vocabulary is searched for the terms a value could name, best first:

```python
found = Ols().search("envo", "lake")
[(term.curie, term.label, term.score) for term in found.terms[:3]]
```

A new registry is a `RegistryClient` subclass ([Extending](extending.md#a-field-looked-up-in-a-public-registry)).

## The rest

- `metasource.thresholds` — every tunable number, with its stage and help text
- `metasource.llm_roles` — every single-call LLM role: question, model setting, referee, prompt
- `metasource.llm_calls` — `count_llm_calls()`, which counts any model call inside a block

Next: [Extending](extending.md) — your own standard, tool, judge or model.
