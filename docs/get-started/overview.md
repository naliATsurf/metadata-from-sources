# Overview

`metasource` fills a metadata standard from a dataset's own files. It starts from the
fields the standard asks for, finds the source that answers each one, keeps the evidence,
and says so when nothing in the dataset answers a field. Describing the columns and
routing the fields need no model. A record does: a model decides which source answers
each field, or that none does.

## Concepts

**Bundle** — a folder holding a dataset: its data tables (CSV, delimited text, or Excel
workbooks, whose sheets are split into the tables, codebooks and notes they hold) and the
files that explain them, such as a codebook, a README and a manuscript (`.md`, `.txt`,
`.pdf`). A PDF is read as its text; one with no text to read, a scan, is listed as not
read. Files are classified by their content, not their names: [Dataset
files](../guides/dataset-files.md) says how each is read. `data/quickstart/dataset` is a
small one that ships with the repository.

**Standard** — the fields to fill, each with a type, whether it is required, and a
description. The description is what the router matches against the data. One ships
with the repository, `quickstart`, written for the sample deposit; any other is a YAML
file (see [Extending](../guides/extending.md)). A field can also be looked up in a public
registry, or linked to a term of an ontology.

**Catalog** — what each column of the bundle means: a description, units, how it was
found (a codebook row, a glossary in a README, the values themselves), how sure that is,
and a citation. Column names like `ctmax` or `lat_dd` mean nothing to a standard until the
catalog describes them.

**Field plan** — for each field of the standard, where its value comes from: its
**sources**, the leading one first. A field can have more than one — a column, and a
sentence stating the same value. Each source has a **type**:

| Source type | Means |
|---|---|
| `column` | read from a column of a table |
| `description` | read in what a column is: its name, definition or unit, as a data dictionary or a document describes it |
| `tool` | computed from the data, such as a row count or a date range |
| `document` | quoted from a passage of a document, located by character offsets |

and a **match**, `high`, `medium` or `low`: is this the right source? A column is only
as sure as the catalog's meaning for it, a document passage as sure as the passage reader
was that it states the field, and a judge's own confidence or a type mismatch can lower
it further. The field's own match is its leading source's. A field with no source is
**unanswered**: nothing in this bundle answers it. The field plan's **coverage** counts the fields routed and lists the unanswered
ones, before anything is extracted.

**The record** — what each field came to, from the sources its routing named and no
others. A value says how it follows from its evidence, its **support**:

| Support | The value is |
|---|---|
| `computed` | a tool's result, or a column's one value |
| `quoted` | in its located sentences, as written |
| `interpreted` | converted by the passage reader: "four weeks" to `28` |
| `classified` | a term of the field's vocabulary its sentences mean, not state as written |
| `assumed` | the value the standard gives a record found in the data, until a source states one |
| `looked_up` | the part of a registry's entry the field takes |

Its **assurance** is the weaker of the support and the match. Nothing is filled that the
evidence does not fill: a field nothing states, a column holding several values, sources
that disagree and a value that cannot be the field's type are all left null and listed
among the record's **gaps**. A field that does not apply, because the standard's rule for
it fails or a source says so, is *not applicable*, and no gap. A property that repeats,
such as a study's conditions, is read a record at a time, so the values of one record
stay together.

**External lookup** — after extraction, the public registries a standard names
(Catalogue of Life, NCBI Taxonomy, GeoNames) are asked about the record's values, and a
value linked to an ontology is searched for in OLS. Each field looked up comes to one
outcome:

| Outcome | Means |
|---|---|
| `linked` | the field's value is an entry, now linked to it |
| `added` | the files left the field empty, and the registries give it |
| `confirmed` | the files state what the registries give |
| `differs` | the files state something else, kept and flagged |
| `several` | several entries, or registries giving different values: none chosen |
| `not_found` | no registry holds an entry giving it |
| `not_made` | nothing to look up, or no registry could be reached |

What the registries said is kept apart from the extracted record. The **final record**
joins the two: each field's outcome, with the links to the entries its value is.

**Evidence** — every meaning in the catalog and every routing in the field plan says
where it came from. That is what lets a value be checked instead of trusted.

## The stages

Each stage runs on its own and saves what it produced, so it can be inspected and rerun
without the ones before it.

| Stage | Question | Command | Produces |
|---|---|---|---|
| Resolve | what does each column mean? | `metasource resolve` | a catalog (`ResolvedBundle`) |
| Route | what answers each field of the standard? | `metasource route` | a field plan (`FieldPlan`) |
| Extract | what is each field's value? | `metasource extract` | a record (`MetadataRecord`) in which every value cites its evidence |
| External lookup | what do public registries say about the values? | `metasource external-lookup` | what the registries said (`ExternalLookups`), and the final record |

The external lookup is the one stage that contacts services outside the dataset, so it
runs only when asked for. `metasource batch` runs every stage on each dataset in a folder.

## Where a model is used

Without a model, resolving and routing are deterministic: the catalog comes from
codebooks, glossaries and the values, and routing ranks candidates lexically (BM25) and
takes the best. That over-answers, because a standard and a dataset are written by
different people, and it can never answer *none*. So extraction refuses a routing no
model judged: a record needs a model.

A model can be added in four places:

- a **prose reader**, in `resolve`, that reads column meanings out of narrative;
- **judges**, in `route`, that decide which candidate answers a field, or that none does.
  One of them, the passage reader, also reads the value a passage states. A record needs
  them;
- an **arbiter**, in `extract`, that settles the values code could not, when a field's
  sources disagree;
- a **term chooser**, in the external lookup, that names the ontology term a value means
  when none is written as it is.

Extraction reads tool and column values from the data, checks each value read in prose
against the sentences it was read from, and settles what it can in code before the
arbiter is asked. Each model call is one narrow question with a fixed prompt, and code checks the answer
before it is used: a quoted sentence must be found in the document, a chosen column must
exist in the catalog. Every prompt is published in the
[Prompt reference](../reference/prompts.md).

## Where next

- To try it: [Quickstart](quickstart.md), on the sample deposit: the columns and the
  routing without a model, the record with one.
- To use it: the [Guides](../guides/index.md), from the command line to your own
  standards and judges.
- To look something up: the [Reference](../reference/index.md).
