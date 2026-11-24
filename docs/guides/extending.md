# Extending

Four things people usually add: a standard, a tool, a judge, a model. Each has one place
to add it, and the rest of the pipeline picks it up.

## A metadata standard

A standard is a YAML file, kept with the data rather than in the code. Put it in
`data/standards/` and pass it by name (`--standard my_standard`), or pass its path from
anywhere else:

```yaml
# my_standard.yaml
name: my_standard            # optional; defaults to the file name
fields:
  title:
    type: str                # str, int, float, bool, list[str] or dict[str, float]
    required: true           # optional; defaults to false
    description: title of the dataset, as the authors wrote it
  population_size:
    type: int
    description: number of individuals counted
```

**A note tells the models what you know.** A field's `note` is your guidance to every
model that reads the data and the documents — what the field means, which values to look
for, how they are written, what to leave out — and each is told to follow it. It is how
you teach the models something without anyone changing a prompt. The Standard viewer and
`metasource standard` show it beside the description, which stays short: without a
model, the description is what a field is matched on.

```yaml
  population_label:
    type: str
    description: unit of observation
    note: >-
      Whether each record is one individual (ind_measure) or a population aggregate
      (pop_measure); a mean of several animals is pop_measure.
```

**A field can take only listed values.** `values` is a controlled vocabulary: each
term the field takes, with its definition, or a plain list of terms. Every model is
shown the terms and asked for the one the source *means*, so "eggs laid per female"
gives `fecundity`; a value written differently from a term (`Metabolic rate`) is written
as the term, and one outside the list is invalid, its raw value kept. A term a sentence
states as written is graded *quoted*; one it means without stating it, *classified*
(medium). Only a text field, or a list of text, takes values.

```yaml
  trait_name:
    type: str
    description: the trait measured
    values:
      development: time or rate of development, e.g. egg-to-adult time
      fecundity: reproductive output, e.g. eggs laid per female
      metabolic_rate: rate of energy use, e.g. oxygen consumption
```

**A note someone else wrote stays apart.** `generated_note` holds what a tool or an
assistant wrote about a field or a property — a unit it assumed, a definition, a term it
suggests — so the description stays the standard's own. The Standard viewer and
`metasource standard` show it in a column of its own, and no model is shown it: move it
into `note` once you stand behind it.

```yaml
  test_temperature:
    type: float
    description: temperature value of the condition
    generated_note: In degrees Celsius; the data model gives no unit.
```

**Vocabularies** — ontologies a field's values can be linked to — are declared on the
standard, a property or a field, each with its link and a note. A declaration says a
vocabulary is *available*; a field uses one only by linking to it, `link_to:
{vocabulary: …}` ([below](#a-field-looked-up-in-a-public-registry)). A vocabulary is
searched in [OLS](https://www.ebi.ac.uk/ols4), by its name in lower case, or by the id
`ols:` gives:

```yaml
groups:
  measurement:
    description: provenance around the trait value
    vocabularies:
      UO: {url: https://ontobee.org/ontology/UO, note: units of measure; proposed}
fields:
  oxygen_units:
    type: str
    description: units used to express the oxygen during the condition
    link_to: {vocabulary: UO}
```

**Fields can be grouped into properties**, and properties into properties of their
own. A group organises the fields — the Standard viewer, the Record tab and its coverage
show them under it — and changes nothing about how they are answered. A standard needs
no groups at all.

```yaml
groups:
  identifier: Persistent identifier of the dataset
  condition:
    description: The conditions the animals were kept and tested in
    groups:
      test: The conditions during the measurement
fields:
  doi:
    type: str
    description: the dataset's persistent identifier, as a DOI
    group: identifier
  temperature:
    type: float
    description: water temperature during the test
    group: condition/test       # a property's own, by its path
```

**A field can apply only to some datasets.** `applies_when` says when: each field that
decides it, and the value — or one of the values — it must hold. On a property, it
covers every field in it; a field's own rule adds to its properties'. Only a field whose
values are listed, or a yes-or-no field, can decide, so a value either is the rule's or
is not. Once every field is read, a field whose rule fails and that nothing states is
*not applicable*: it has nothing to find, and is no gap, even when required. A value a
source states anyway is kept, and its reason says the standard did not expect it; a rule
whose deciding field is empty decides nothing. A source can say so too: a passage that
says the field does not apply ("the animals were not acclimated") makes it *not
applicable*, cited to that sentence, unless another source states a value.

```yaml
groups:
  respiratory_chamber:
    description: The respirometry chamber oxygen use was measured in
    applies_when: {trait_type: metabolic_rate}         # every field in it
fields:
  salinity:
    type: float
    description: salinity of the water during the test
    applies_when: {aquatic: true}                      # a yes-or-no field
```

**A property can repeat.** A study has several conditions, each a temperature, a
photoperiod and a food that belong together; read one field at a time, each would vary
over its values and which went with which would be lost. `repeats: true` fills its
fields per record instead. `identified_by` names the fields that tell one record from
another: a record found in the data is a combination of their columns, in the table
holding most of them, and every other field that table holds is read within its
record's rows. `records_from_data` gives what such a record takes until a source says
otherwise — a condition measurements were taken under is a test — marked *assumed*, and
graded low. A field the table does not hold keeps what the sources state, as a value of
the property rather than of one record. The record file holds the records under
`records`, and the metadata lists them.

```yaml
groups:
  condition:
    description: The conditions the animals were kept and tested in
    repeats: true
    identified_by: [condition_label, temperature, photoperiod]
    records_from_data: {condition_label: test}
```

The documents describe records too. A passage that states a field of the property is
read once more, for the records it describes, each value with its quote. A record the
documents describe is one found in the data when every identifying field both give
holds the same value — what the standard assumes included — and its values join that
record's: a phase stated replaces the one assumed, a food stated for it is its own. One
that matches none is a record of its own: an acclimation no measurement was taken in.
Documents that describe tests as well tell the phases apart, so a record found in the
data that none of those matches takes the phase of one agreeing with it on all else.
The group's `description` is what the model is told a record is. A field of a record is
not looked up, nor decides another's rule, yet.

**The description is the routing query.** It is what the column matcher and the passage
reader are shown, so write it as the question you want answered — "number of individuals
counted" routes; "population size" does not.

Then check that it reads, and route it:

```bash
metasource standard my_standard
metasource route --catalog data/output/catalog.json --standard my_standard   # in data/standards/
metasource route --catalog data/output/catalog.json --standard path/to/my_standard.yaml
```

The app offers every standard in `data/standards/`, and every standard uploaded or
fetched through its **Data storage** page. Git ignores that folder except for
`quickstart.yaml`, the standard written for the sample deposit, so a project's own
standards stay private. `quickstart.yaml` uses every kind of field on this page: a full
example. The library itself holds no standard, and so is tied to no
domain.

### A field looked up in a public registry

Two different things can be looked up for a field, after extraction (`metasource
external-lookup`, or **Look up in public registries** on the Pipeline page). Either way
the field is first read from the files like any other.

| | `link_to`: entity linking | `fill_from`: missing information |
|---|---|---|
| Asks | *which* entry is this value? | *what* is this field's value? |
| Declared on | the field whose value is linked | the field to fill |
| From | the field's own value, as the files state it | another field's linked entry |
| Gives | the entry's identifier — its id, persistent URI, name with authorship, status and the release it was found in — and the value is kept | a value, with its own identifier: where the files are silent it fills the field; where they state it, it checks it — the same, or flagged and never overwritten |

```yaml
  species:
    type: list[str]
    description: scientific name of every species recorded
    link_to: [catalogue_of_life, ncbi_taxonomy]   # or one, or `true` for its group's
  genera:
    type: list[str]
    description: genus of every species recorded
    fill_from: {field: species, take: genus}      # or taxon_id, kingdom, phylum, class, order, family
  habitat:
    type: str
    description: the habitat sampled
    link_to: {vocabulary: ENVO, under: ENVO:00000428}   # a term under biome
```

A value linked to a registry keeps the value as the files state it, and adds the
entry's identifier; a synonym says which name the registry accepts; a name matching
several entries is linked to none. A value a registry adds takes the part's own identifier — the
genus's entry, not the species'. A field filled from another needs that field linked: it
is, with or without a `link_to` of its own, in the registries its group or the standard
names.

A value linked to a vocabulary is searched for in OLS, by name and by meaning, among the
terms under `under` — biomes, say — since the right term depends on the field as much as
on the value. A term whose label or synonym is written as the value is linked, graded
high. For the rest a model, the *term chooser* (`external-lookup --llm`), is shown the
field's description and note and each candidate's label, synonyms and definition, and
names the term the value means, or none: a choice is graded medium, and every candidate
is kept beside it, with its score, so you can check it. Without the term chooser only
exact matches are linked. Unit symbols are a known weakness: OLS finds `°C` and `ppm`,
but not `kPa`, which UO does not hold.

Three registries ship: Catalogue of Life (`catalogue_of_life`) and NCBI Taxonomy
(`ncbi_taxonomy`) for taxa, and GeoNames (`geonames`) for countries — read from its
public country list, so it needs no account: a country's entry and its continent's,
by name or ISO code. `link_to` names the tiers they are asked in, in order; a tier is one
registry, or a list of those sharing its order:
`[[catalogue_of_life, ncbi_taxonomy], another]` asks both of the first tier about each
name, and the third only when neither holds a record for it, or can be reached.
Registries of one tier are equals: where they agree they corroborate, and where they
differ nothing is taken.

A group's or the standard's `registry` says which registries are available there; a
field uses them only through its own `link_to: true`, which takes the nearest:

```yaml
registry: ncbi_taxonomy                 # for a link that names none nearer
groups:
  taxonomy:
    description: taxonomic hierarchy of the species
    registry: [catalogue_of_life, ncbi_taxonomy]
fields:
  species:
    type: str
    description: the species
    group: taxonomy
    link_to: true                                   # taxonomy's registries
  genus:
    type: str
    description: genus of the species
    group: taxonomy
    fill_from: {field: species, take: genus}        # where species is linked
```

What the registries said is a file of its own, `external_lookups.json`, beside the
extracted record; the final record, `record.json`, joins the two. The lookup calls no
model unless the term chooser is on, but it contacts the registries, so it runs only
when asked for. A standard written
with the earlier `lookup` key reads as the one it stands for: `lookup: {from, take}` as
`fill_from`, any other as `link_to`.

The registries are in `metasource/registries/`. A new one is a `RegistryClient` subclass
— its `name`, the `parts` a lookup can take, the `edition` it answers from, and
`look_up(query)` — added to `REGISTRIES`. Its replies come through the `fetch` it is
given, which returns the reply's text, so its tests run on saved replies, as
`tests/test_registries.py` does.

## A tool that answers a field

A tool whose result *is* a metadata value can be routed to. Declare it once and the
router does the rest:

```python
from metasource.context.base_context import TabularContext
from metasource.tools.base import ColumnArg, context_tool

@context_tool(
    requires=TabularContext,             # capability gating: what it can run on
    answers_field=True,                  # its result is a metadata value
    column_args={                        # the columns it must be given
        "time_column": ColumnArg("the date each record was taken", "temporal"),
    },
)
def get_season_span(ctx: TabularContext, resource: str, time_column: str) -> dict:
    """The seasons a timestamp column covers."""
    ...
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
and values), so one tool serves fields typed differently in different standards. A tool
that finds nothing returns `None` or raises; neither fills the field.

## A judge that is not a model

Every judge is an interface. Implement the method and hand it in:

```python
from metasource.pipelines import Judges, route
from metasource.router.column_matcher import ColumnMatcher
from metasource.router.judge import Verdict

class NameMatcher(ColumnMatcher):
    """A field is answered by a column its path names."""

    def match(self, *, fields, cards):
        verdicts = {}
        for field in fields:
            words = set(field.path.lower().split("_"))
            hit = next((c for c in cards
                        if words & set(str(c.get("meaning") or "").lower().split())), None)
            verdicts[field.path] = (
                Verdict(choice=hit["ref"], because="the field path names this column's meaning",
                        confidence="medium")
                if hit else Verdict(choice=None, because="no column means that")
            )
        return verdicts

field_plan = route(resolved, "quickstart", judges=Judges(columns=NameMatcher()))
```

The same applies to `ToolMatcher.match` and `PassageReader.read` / `read_many`. A runnable
version of the above, with a stubbed passage reader beside it, is
`examples/route_with_your_own_judge.py`.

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
value wins" is a policy rather than a law.

```python
from metasource.extract import Arbiter, Settlement
from metasource.pipelines import extract

class AskTheReviewer(Arbiter):
    """The ultimate arbiter: a person, shown the candidates and their citations."""

    def settle(self, *, spec, candidates):
        if len(candidates) < 2:
            return Settlement(status="filled" if candidates else "not_stated",
                              chosen=candidates[0] if candidates else None,
                              considered=tuple(candidates))
        chosen = show_them(spec, candidates)        # a prompt, a form, a queue
        return Settlement(status="filled", chosen=chosen, considered=tuple(candidates),
                          reason=f"a reviewer chose {chosen.citation}")

record = extract(field_plan, resolved, standard, arbiter=AskTheReviewer())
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
through. `examples/extract_with_your_own_arbiter.py` runs both policies over one record.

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

## Measuring whether it helped

Label a bundle once, then grade any configuration against it:

```bash
python -m eval sheet                        # writes labels.csv to fill in by hand
python -m eval score --llm                  # grades the current router
```

The metrics are in `eval/readme.md`. Watch over-answering: a change that answers more
fields is not an improvement unless the answers are right, and that is the number that
moves when a prompt gets looser.
