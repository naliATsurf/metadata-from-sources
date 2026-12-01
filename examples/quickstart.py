"""Example: the quickstart's Python, from the sample deposit to its record.

The same four stages as the quickstart's four commands, as library calls, then the
artifacts read and saved. Shown in docs/get-started/quickstart.md, "The same from
Python". Run it from the repository's root::

    python examples/quickstart.py

Needs a model: an endpoint in .env (LLM_ENDPOINT_<NAME>_URL), named with a model in
settings/default.yaml. The lookup asks public registries and OLS, over the network. Each
stage's output is saved in data/output.
"""

# docs-start stages
from pathlib import Path
from metasource.pipelines import (
    build_arbiter, build_judges, build_readers, build_term_chooser,
    extract, look_up, resolve_directory, route,
)

resolved = resolve_directory(Path("data/quickstart/dataset"), readers=build_readers())
field_plan = route(resolved, "quickstart", judges=build_judges(workers=8))
extracted = extract(field_plan, resolved, "quickstart", arbiter=build_arbiter().arbiter)
lookups = look_up(extracted, "quickstart", chooser=build_term_chooser().chooser)
# docs-end

# docs-start read
column = resolved.catalog.get("ctmax")
print(column.description, column.link_method, column.link_evidence)
# Critical thermal maximum structured_dictionary codebook row 'ctmax'

print(field_plan.coverage())     # how many fields are routed, and which are unanswered
routing = field_plan.routings["license"]
print(routing.passage_values)    # a document field: each passage's value, the sentences
                                 # it was read in, where, and why

value = extracted.values["record_count"]
print(value.value, value.citation)      # 180 get_item_count(measurements)
print(value.support, value.assurance)   # how it follows from its evidence, how well backed
print(extracted.gaps)                   # what the record cannot say, and why

print(lookups.fields["families"].outcome)  # added: the registries give what no file states
# docs-end

# docs-start final
from metasource.external_lookup import final_record

record = final_record(extracted, lookups)
print(record.metadata())         # the plain mapping a catalogue takes
# docs-end

# docs-start save
from metasource.router import FieldPlan

resolved.save(Path("data/output/catalog.json"))         # resolve --out
field_plan.save(Path("data/output/plan.yaml"))          # route --out
extracted.save(Path("data/output/extracted.json"))      # extract --out
lookups.save(Path("data/output/external_lookups.json")) # external-lookup --out
record.save(Path("data/output/record.json"))            # external-lookup --record

field_plan = FieldPlan.load(Path("data/output/plan.yaml"))   # what extract --plan reads
# docs-end
