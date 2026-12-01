# Demo app

A Streamlit app with six pages, in a bar across the top: **Pipeline**, the tool;
**Modules**, the view for looking inside; **Data viewer**, for checking a dataset's
files are read as they should be; **Schema viewer**, for reading the fields a schema
asks for and the public registries they are looked up in; **Tool viewer**, for reading
the calculations a field can be answered with; and **Result viewer**, for reading a
run's results saved earlier. Apart from them is **Data storage**, where you connect the
storage your data is in and set where the workspace's datasets, schemas and results
are: it opens after you log in, and from **Data storage** in the top right corner.

```bash
make demo
```

or, without make, `uv run --group demo streamlit run demo_app.py`.

## Pipeline — the tool

It opens here, and this is the whole tool: a folder of data in, a metadata record out.
Three questions, one button.

1. **Your dataset** — a folder of tables (CSV files, or text files of delimited
   columns) with the documents that describe them.
   Which file is which is worked out from its contents, not from its name. **Open in
   Data viewer**, under it, shows each of its files as the run will read it.
2. **Your metadata schema** — what the run fills. Its fields are what the run goes looking
   for. Your own schema is a YAML file in `data/schemas`, or one uploaded or
   fetched through **Data storage**: [Writing a schema](schema.md) has its format. **Open in Schema
   viewer**, under it, shows its fields.
3. **LLM and external lookups** — the one technical choice the page cannot hide,
   ticked as **Use LLM**. With it, a model picks the source that answers each field, or
   says none does, and reads the value from it; every answer is checked against its
   source before it is used. Without one, you get the columns described and the sources
   that might answer each field, but no values: picking the right source takes a model.
   **Concurrent calls**, beside **Use LLM**, sets how many model calls the field router —
   which makes most of them — issues at once: its LLM workers, the same setting as under
   Field router in the settings panel. It is greyed out without a model.
   **Show model calls**, under them, shows the run's terminal while it runs: each stage
   as it starts, and every model call as it is made — the prompt, under the role that
   sent it, then the answer or the error. After the run it stays under the results as
   **Terminal**, closed, and open under a run that failed.
   **Look up in public registries**, last, adds a fourth step after extraction: the
   registries the schema names are asked about the record, linking a species name to its
   entry in Catalogue of Life, say, and filling its genus where the files are silent, or
   checking it where they are not, a country to its GeoNames entry, and a habitat or a
   unit to its ontology term through OLS. It contacts the registries and OLS, so it is
   off unless ticked, and greyed out for a schema that looks nothing up. It is the same
   setting as under External lookup in the settings panel, where **Run the term
   chooser** has a model name the ontology term a value means when none is written as it
   is — on with **Use LLM**, as every stage's model is.

Under them, collapsed, is **⚙️ Detailed settings**: the same answers in full — whether
each stage runs its LLM roles, the model each role calls, and every threshold it decides
by. It is here rather than on Modules
because this is the page that runs the pipeline, and nothing a run depends on should be
set somewhere the run is not. The third question is one view of three settings in that
panel, so turning it off turns all three off and the two can never disagree.

Press **Extract metadata** and the run reports its progress through the stages —
describing the columns, finding what answers each field, reading the values, and, with
lookups on, asking the registries. The last
run's results are cleared when it starts. While it runs, **Extract metadata** is
**Stop**, and **Inspect in Modules** and **Download results** are greyed out: the run
is on a thread of its own, so the page stays answerable. Stopping takes effect at the next checkpoint — before the next model call,
or the next field — and keeps nothing, so a stopped run is a stopped run rather than
half a record.

When it finishes the page sums the run up in bars, each part numbered: how long it
**Took** and its **model calls**, each split by stage; **Metadata fields**, where every
field ended (filled, varies over several values, each recorded; conflict; invalid; not
stated); and **Assurance**, how well the answered ones are backed. Under them, the
stages as linked cards, each marked with its colour in the bars and saying what it came
to (columns described, fields with a source, fields filled, fields looked up). It then
shows the results as the **Result viewer** shows them once downloaded (below): the final
record and its metadata first, then a tab for each stage's file — the catalog, the
routing, what extraction read, and what the registries said. The routing it was read
from is the **Routing** tab, not copied into the record. A field left empty is reported as missing rather than filled
with something plausible, and its status says why.

**Inspect in Modules**, beside **Extract metadata**, opens the finished run on the
Modules page (below), to see how it got there: every column's meaning and its evidence,
what was considered for each field and rejected, and every setting.

**Download results**, beside it, is the page's one download: a zip
with every stage's file — the catalog, the field plan, the record and the metadata —
each named after the dataset and ready for the next command (`metasource route
--catalog`, `metasource extract --plan`) — and `<dataset>_run.json`, how the run went:
its model calls in all, and each stage's time, model calls and what it came to, as the
page shows them. The files are in a folder named after the dataset and the time the run
finished, `<dataset>_results_2026-10-19_143205`, as the zip is, so each run unzips into
a folder of its own, which the **Result viewer** opens. A run that stopped before
reading values still offers the zip, with the catalog and the plan it made. It is greyed out until a run has finished, and while the
next one runs.

**Download as**, beside it, picks the format of the files in the zip, and a page opened
later starts on the same pick. **JSON** and **YAML** hold a file whole; JSON is what the
commands and the Result viewer read back, and `extract --plan` reads a YAML plan too. A
**CSV** holds the file's main table — a row per field of the metadata, the record or the
plan, a row per column of the catalog — with a list or an object in a cell written as
JSON.

### Without a model

The run stops after finding the sources and says so. This is a refusal, not a failure:
without a judge the sources are only the best word-for-word matches with nothing
rejecting the rest, and filling a record from those would give every wrong value a
citation. Tick the box and run again, or **Inspect in Modules** to see what was found.

## Data storage — your own data

**Data storage** is a page of its own, apart from the bar: behind the login it opens
first after you log in, and **Data storage**, in the top right corner, opens it again.
**Continue** takes you back to the page you were on, as you left it.

Every page reads from the **workspace**. Run on your own computer, the workspace is
`data/`. On a server that gives each researcher a folder of their own, the workspace is
that folder, shown as *your workspace*: only you see what is in it, every tab and reload
finds it, and it is deleted when you log out, or once it has not been used for a while
(two hours unless the server says otherwise). The sample deposit, `data/quickstart`, is
offered in every workspace.

### Workspace folders

Three folders say where the workspace's files are: **Datasets** and **Schemas**, what
goes in, and **Results**, what comes out. Each can be on any remote storage you
connected — not all on the same one — or in the workspace itself. **Change…** walks the
workspace and your remote storages, under `remote/<storage>`, without fetching
anything; **✕** unsets a folder. A Results folder on a remote storage is set only once
the app has written a file there and deleted it again: on Nextcloud the folder must be
shared with *Allow upload and editing*.

The folders follow one layout:

```text
Datasets/   <dataset>/  or  <group>/<dataset>/        one folder per dataset
Schemas/  <schema>.yaml
Results/    <dataset>/<dataset>_<date>_<time>/        one folder per run
```

Every folder in Datasets is a dataset, but a group: a folder with no table directly in
it and folders in it, each of them a dataset — `raw/` and `no_manuscript/`, say. Only
the files directly in a dataset's folder are read, not those in folders in it: a
dataset with no table directly in it says so when you pick it, and where its tables
are.

What they hold is offered where you pick it, marked ☁ when it is on a remote storage:
the datasets in the dataset pickers on the Pipeline page and in the Data viewer, the
schemas in every schema picker, the results under **Results folder** in the Result
viewer. What you pick is fetched then, and only it, into `remote/<storage>` in the
workspace. That copy is checked against your storage each time you pick it and before
each run: only what changed is fetched, and a file gone from the storage is gone from
the copy. One no longer in the storage, moved or deleted, is not used: the page says
so. When the storage cannot be reached, the copy fetched before is used, and the page
says it could not be checked. A schema that turns out not to be one says so once it
is fetched. What a remote folder holds is
listed by its files' names, again every five minutes, or at once with **Refresh**,
beside the folders.

**Results are saved as a run finishes**, into the Results folder, in a folder of the
run's own: `<dataset>/<dataset>_<date>_<time>/`, never over another run's. The run's
`<dataset>_run.json` names the dataset and the schema by where they are — the
storage and the folder in it — and the run's catalog records a fingerprint of each file
it read: its size and a hash of its bytes. The Result viewer looks for the dataset
where the run names it, then in `Datasets/<dataset>/`, then anywhere in the Datasets
folder for files of the same names and sizes; a folder is the dataset when its files
have the fingerprints. So a dataset moved or renamed within the Datasets folder is
found again, and the Result viewer says where it is now. It also says when the files
changed since the run, and when the dataset was found nowhere: then **Show in source**
shows the words the result saved — a quote, a codebook row — without the file. Under
**Extract metadata**, the Pipeline page says where the last run's results were saved;
without a Results folder, when saving failed, or when they were saved in your
workspace on the server, which is deleted when you log out, it warns that they are
not saved. **Download results** gives the same files, zipped.

### Storage

Two tabs: **Remote storage** and **Uploads**.

**Remote storage** lists your storages, with **+ Add storage** and a search above them.
**+ Add storage** opens a form for one of two platforms:

- **Nextcloud.** In Nextcloud, share a folder by link, with a password and an expiry
  date, and *Allow upload and editing* for results to be saved there: under *Share
  link*, **+**, then copy the link, which ends in `/s/` and a code. Only that folder
  and the folders in it are reached, never the rest of your drive. Give it a **Name**,
  paste the **Share link** and the **Share password**, and **Connect**.
- **S3 object store.** The store's **Endpoint** (`https://` and its host), the
  **Bucket**, and an access key: **Access key ID** and **Secret access key**, best one
  that reaches this bucket alone. **Region** when the store asks for one.

The app reaches the storage before it keeps it. Each storage in the list says which
workspace folders are on it, **In use** when any is. **Use** points the three workspace
folders at it: its folders named `datasets`, `schemas` and `results`; without them,
its top folder for datasets and schemas, and a `results` folder it makes there,
once it can write to the storage. The first storage you add is used at once.
**Remove** forgets the storage, unsets the folders on it, and deletes what was fetched
from it; nothing in the storage is touched. Behind the login, your storage and
folders are saved with your account and are there at your next log-in; what was
fetched is not.

**Uploads** are for the session: choose files, a zip, or both, give the **Folder
name**, and **Upload**. They go in `uploads/<name>`. A zip is unpacked, and refused
whole when a path in it leaves its folder, it holds a link, or it unpacks to more than
the limit (500 MB unless the server says otherwise). **Use in Pipeline** runs the
pipeline on the folder; **Remove** deletes it.

With **Use LLM** on, the files a run reads are sent to the model provider the app uses.

### On your own computer

The form to add a storage shows once `.env` names the hosts the app may reach, and the
app is started again:

```bash
METASOURCE_STORAGE_HOSTS=cloud.example.org,s3.example.org
```

Your storage and folders are then saved on your computer, in
`~/.metasource/connections`, and are there when you start the app again. Passwords and
keys are not saved as plain text: the app encrypts them with a key it makes the first
time, kept in `~/.metasource/connections.key`, which only you can read.

Leave `METASOURCE_WORKSPACE_PER_SESSION` out of `.env`: it is the server's switch, set
in `docker-compose.yml`. Without the login there is nobody to keep a workspace for, so
it would make the workspace, and your storage, last only as long as the tab.

## Data viewer — a dataset's files, as read

A file read wrongly fails quietly, and every stage after works on what was read. This
page shows each file of a dataset as the pipeline reads it, so you can see that it reads
it right.

Pick a **Folder**, as on the Pipeline page; **Use in Pipeline**, under it, takes you back
there with it picked. A source's **Open in Data viewer**, on the result tabs, opens
this page on the source's folder and file. Its files are listed on the left as the
pipeline sorts them by their contents: 📊 data tables, 📖 codebooks, 📄 documents, then
🚫 files it does not read and why (a scanned PDF, a PDF beside a text file of the same
name, a workbook that cannot be opened), and ▫️ files of a kind it does not read (an R
data file). Click one to
see it:

- **A table**: **Rows**, the table as read; **Columns**, each column with what it was
  read as (number, whole number, text, date), its missing and distinct values and a few
  examples; and **As written**, the file's first lines. A table read as one column has
  the wrong delimiter, and a column of numbers read as text holds something that is not
  a number: a unit, a decimal comma, a note.
- **A document**: **Text**, as read, and **Passages**, the pieces search ranks and a
  model reads, each with the citation a quote from it would carry. A file that is not
  UTF-8 says what it was read in.
- **A workbook** (📗): a **Sheet** at a time. **How it was read** lists the sheet's
  regions — cells with empty rows or columns around them — and what each was read as: a
  data table, a codebook, or notes; pick a **Piece** to see it as the pipeline reads
  it. **As written** shows the sheet's first rows with each region coloured: green a
  table, blue a codebook, orange notes.
- **A PDF**: **Page by page**, each page beside the text it was converted to, to check
  the reading order, the columns and what was left out — running headers and footers,
  page and line numbers, the reference list. **Previous** and **Next**, or the left and
  right arrow keys, turn the page; **Full screen** shows it alone, across the window and
  sharper. Then its **Text** and **Passages**, with the page of each.

## Schema viewer — the fields a schema asks for

Pick a **Schema** — one in `data/schemas`, or one uploaded or fetched through
**Data storage** — to see its fields: a row each with its
property, for a schema that groups its fields, its type, whether it is required, and
its description, which is what a field is matched on and what a model is shown. For a
schema that ties fields to external resources, **links to** says what a field's own
value is linked to — registries, or a vocabulary and its branch — and **fills from**
which part of which field's entry fills it. Its **note**, for the models, and its
**generated note** — what a tool or an assistant wrote about it, which no model is
shown — each have a column of their own. **External resources** shows the public
registries a field can be looked up in, outside the dataset
([Fields looked up in public registries](schema.md#fields-looked-up-in-public-registries)):
whether the external lookup is on for the runs the app starts, each registry with what it
answers, where it is asked, what a field can take of its records and how many of this
schema's fields it is asked for; those fields, each linking its value or filling from
another's; and the vocabularies the schema declares, each with the fields linking to
it. **Source file** shows the YAML file, which is where a schema of your own is
changed; a file that cannot be read shows under the error saying why. **Use in
Pipeline** takes you to the Pipeline page with it picked.

## Tool viewer — the calculations a field can be answered with

Some fields are answered by a calculation on the data rather than read from a column or
a document: the number of rows, the column names, how many different values a column
holds, the area or the period the records cover. A model decides which fields a
calculation answers from what the calculation says it computes, never from the data,
and the **Routing** tab then names it: *calculated by get_item_count from measurements*.

Pick a **Tool** to see it. Those that answer a field are listed first; the rest inspect
the data for the pipeline and answer none. **Description** shows what it computes; what
it is given — the table it runs on, and each column a model picks for it, with what that
column must hold; how it makes one value of several tables, or reports their results as
varying; and, collapsed, **As the model is shown it**. Under them, **In the last run**
lists the fields it answered in the Pipeline page's last run: the table it ran on, the
value and the reason for choosing it. **Source code** shows its registration,
`@context_tool(...)`, and its code, with the file and line they are in.

## Result viewer — a run's results, read

A run's results are JSON files, which keep everything and are hard to read. This page
shows them as the Pipeline page shows a run's, a tab each: **Record** and **Metadata**,
the product, then **Catalog**, **Routing**, **Extracted** and **External lookups**, each
stage's file, each showing what a reader of the run needs, in plain words.
**View file**, at the top of each tab, opens the file as saved, every part under the
names it uses. Above the tabs is the summary the Pipeline page gave the run: the
record's two bars, and the run's time, model calls and stage cards from the
`<dataset>_run.json` beside it. A record saved without one — by `metasource extract`,
or downloaded before the file was added — says so.

- **Record**, from `<dataset>_record.json`, the final record: each field's outcome, its
  working read from the stage files beside it. A row per value a source gave a field:
  the **Property** the schema groups it under, when it groups its fields, and the
  **Field**; **Chosen**, what the value is to the record (★ chosen, the source the record
  cites; = same, another source giving that value, written alike or judged the same by
  the arbiter; ☆ not taken, greyed; empty for a field in conflict, which takes none);
  the **Value**; the **Source**, its type first, then `source#location`, read from the
  evidence the record keeps (▦ a column, ƒ a calculation, ¶ a document, ▤ a codebook
  row, ◎ a registry: `▦ column · growth#temp`); and the field's **Reason**. Then
  **Required**, **Status** (✓ filled, ≈ varies, ≠ conflict, ∅ not stated, ✗ invalid,
  ⊘ not applicable: the schema's rule says the field does not apply), the **Quote** and
  the **Confidence**: how
  far the value is backed, the weaker of the match confidence and how directly the
  source gives it. A value two sources gave is a row for each. The field's own cells —
  Field, Reason, Required, Status — are on its first row. With lookups, two more
  columns: **External lookup** (🔗 linked, the value is an entry in a registry; ＋ added,
  the files are silent and a registry gives the value; ✓ confirmed, a registry gives the
  value the files state; ≠ differs, a registry gives another value and the files' value
  is kept; ≈ several entries, none chosen; ∅ not found; – not made) and **Identifier**,
  the link to the entry the value is, a row each, to click and check. Select the row for
  the entry's id, its name with who named it, and the release it was found in, with the
  entry as that release holds it. A property that repeats — a study's conditions — has a
  table of its own below: a row per record, its fields side by side, with where the
  records were found (*growth: temp × light*) and, per record, **Found in**: the data,
  the documents, or both; *(assumed)* marks what the schema says a record found in the
  data is. A value the sources state for the property, not one record, is a row of the
  table above. Select a row for the field in full: each value with its match confidence
  and how its source gives it. Collapsed below: **Corroboration, conflicts and
  alternatives**, each field more than one source gave a value for, each source's value
  on a line (✓ chosen, = same, ≠ not taken) and the arbiter's verdict where it settled
  the field; and **Coverage**: how many fields the record answers, by status, by
  confidence and by the type of source their value is from, then its **Gaps** — every
  field it could not say, with why.
- **Catalog**, from `<dataset>_catalog.json`: a row per column — its table, its
  **Description** and **Unit**, the **Source** it is stated in, the **Quote** and the
  **Confidence**. The Source is its type first, then `source#location`: ▤ a codebook
  table and its row (`▤ codebook table · codebook#row 'mass'`); ≡ a list of definitions
  in a document, or ¶ a document's text, by its section and its line or page
  (`≡ definition list · readme › Variables · line 12`); – none, when nothing describes
  the column. The Unit is what that source gives: a codebook table's unit column, the
  brackets after a term or its definition in a list of definitions (`mass (g) – body
  mass`), or the unit the model read beside the description in a document's text; a
  note follows when the quote does not state it (*from the column name, not the quote*,
  or *not in the quote*). A column whose sources disagree, with nothing to settle which
  is right, takes no description: each one still claimed is a row of its own, marked ⚖,
  with its own unit, source, quote and confidence. Select a row for what each
  source says the column means, with the sentence quoted, and what its values look like.
- **Routing**, from `<dataset>_plan.json`: a row per mapped source, in the columns
  Field, Stated value, Mapped source, Reason, Quote, Match confidence and Applies.
  **Field** is on its first row only, so a field reads as one block. **Stated value**
  is the value a document or a column's description states; a column's or a
  calculation's value is read at extraction, so it is empty here. **Mapped source** is
  where extraction reads the field's value, its type first, then `source#location`:
  ▦ a column (`▦ column · growth#temp`); ▤ a column's description, read in a data
  dictionary's row or a sentence (`▤ column description · codebook#row 'dev_time'`),
  for a field asking about a column rather than for its values, such as the trait's
  unit; ƒ a calculation, the table and the calculation run on it
  (`ƒ calculation · growth#get_temporal_extent(time_column=date)`); ¶ a document's
  quote, by its section and its line or page
  (`¶ document · manuscript › 2 MATERIALS AND METHODS › 2.2 Experimental design · page 3`);
  – none, when nothing answers the field. **Reason** is why it was taken, as what
  chose it said — the model's reason for a column, a calculation or a passage, or the
  words the source shares with the field's description; *no reason given* where the
  model left its reason out. **Quote** is the sentence the value is read in; a
  document's quotes are a row each. **Match confidence** is how sure the router is that
  this source answers the field; the leading source, the field's first row, gives the
  field its grade. A passage that says a field does not apply — "the animals were not
  acclimated" — is a row too, its **Stated value** ⊘ does not apply. Last, for a
  schema with rules, **Applies** says whether each field with a rule applied, on the
  values the run read: ✓ applies, ⊘ not applicable, or ? undecided when the field it
  depends on is not stated. Select a row for its field in full.
- **Metadata**: a row per filled field, with its value.
- **Extracted**, from `<dataset>_extracted.json`: what the files say, shown as the
  record is, with every value considered and the evidence behind it.
- **External lookups**, from `<dataset>_external_lookups.json`: a row per field looked
  up — its **Outcome**, the **Extracted value**, the **Registry value**, the
  **Identifier**, and the **Reason** for the outcome; then the **Lookup**, its own value
  or a part of another field's entry, and the **Registries** asked. Select a row for the
  entries each registry gave — name, status, the name a synonym stands for, a link — or,
  for a value linked to an ontology, every candidate term the search found, with its
  **Score**, the searches that **Found** it and its definition, the one taken marked chosen; and the values they offered, each
  source a click away. Not there for a run that did not look fields up.

Under the Catalog's table, collapsed: **Corroboration, conflicts and alternatives** —
each column more than one source described, every source's claim on a line with its
`source#location` (✓ taken, = agrees, ≠ differs, ⚠ a conflict its values raise, ? its
quote not found as written — unconfirmed, not a conflict). A claim that agrees but is
not corroboration says why: it quotes the same text as the claim taken, so it states the
meaning once more rather than a second time, or its quote was not found. The Routing tab
has no such section: which of a field's sources agree is settled at extraction, and
shown in the Record tab. Under the Catalog's table too, **Coverage**: how many columns
a description was taken for, from which type of source and how sure, and which are
contested, described by nothing, or rest on a quote not found. Under the Routing's
table,
**Coverage**, how many fields have a source, how many have one of each type, and their
leading sources' match confidence;
and **Inputs**, what the file was made from —
the folder, its tables, codebooks and documents, and the reader; the schema, and what
the model was shown.

**Show in source.** Click a **Source** on the Record or the Catalog tab, or a **Mapped
source** on the Routing tab — each one that can be shown is marked 🔍 — and it is shown where it is, highlighted, in a dialog over the page, so you
keep your place in the results. Every source a selected row's detail and **Corroboration,
conflicts and alternatives** name is a button with its `source#location` on it, which
does the same. A quote is named by the section it is in — the headings above it, in a
PDF those numbered as sections or named as one (`Methods`, `Acknowledgements`) — and by
its page in a PDF or its line in any other text; one before the first heading, on a
manuscript's title page, by its page or line alone. The characters it is at stay in the
files a run writes.

- a quote: the quote itself, then the document's text, scrolled to it, the quoted
  characters marked. A quote marked **not exact** was found only once case, spacing,
  and characters other than letters and digits were set aside — such as a hyphen a PDF
  lost at a line end, or a symbol it has no character for: compare the quote with the
  marked text. The **Quote** column of the Record and the Catalog tab shows the same
  words. A
  quote in a PDF is marked on its page, beside the text read from that page. **Page**
  steps to any other page, the text beside it following; **Back to the quote** returns
  to its own; and **Full screen** shows the page alone, across the window and sharper;
- a column: its table, the column marked and pinned first, and what its values are;
- a codebook row: the codebook around it, the row marked;
- a calculation: what it computes, the table it ran on, and the columns it was given,
  marked in the table.

**Open in Data viewer** shows the whole file there — a PDF on the quote's page, a
workbook on the sheet and the piece — and **Open in Tool viewer** a calculation's code.
A source is looked for in the folder the catalog was made from, as the folder is now. A
file that changed since the catalog was made is still shown, and said to have changed. A
source that cannot be found says why and shows nothing else: the catalog is not in the
result, its folder is not on this computer, no file of the run has its name, or the
place is not in the file.

**Result** lists every run's results in one list: those in the Results folder set on
Data storage, marked ☁ on a remote storage and fetched when you pick one, with the
dataset it was made from — or, with no Results folder set, those under
`data/sample_output`, where `metasource extract` saves, run on your own computer, and in
your workspace on a server. **Open in Result viewer**, on another page, adds that run
to the list and picks it. **Open from your computer** opens a folder from your computer
in its own folder dialog — an unzipped download, say — and picks it in the list, marked
💻. Its files are read for the session only and never saved on the server, so this
works the same whether the app runs on your computer or on a server. A folder of
several results — your downloads folder, say — adds each folder holding one, by its
name. What you send stays while you move between pages, until the session ends;
**Clear uploaded results**, in the same dialog, forgets them all. A folder holds one
run's results, so its final record is shown: the `<dataset>_record.json` in **Download
results** from the Pipeline page, or what `metasource extract` and `metasource
external-lookup` write. A folder holding
more than one shows the newest and says so. The other tabs show the files saved beside
it under the same dataset's name — `<dataset>_plan.json`, `<dataset>_catalog.json`,
`<dataset>_metadata.json`, `<dataset>_extracted.json`, `<dataset>_external_lookups.json`
— so unzip a download and pick its folder. A tab whose file is
not there says so.

## Modules — the view for looking inside

For a different reader: someone asking *why* the pipeline answered the way it did, or
changing what it does. A stage is run on its own here, with every setting it has,
against what the stage before it produced in this session, or a file it saved earlier.

- **Catalog resolver**: resolve a bundle's columns, as `metasource resolve` does. Under
  the table, each column more than one source spoke to lists every source's claim on a
  line, the value it gives highlighted: ✓ the claim taken, in bold; = a source that
  agrees, in green; ≠ one that differs, in orange; and ⚠ a conflict the column's own
  values raise, such as units its values cannot be in. A column marked ⚖ is
  contested: its sources disagree, equally backed, so no claim is taken, and claims of
  one colour state one meaning. Units the quoted sentence does not state say where they
  are from: `[g — from the column name, not the quote]`. Each claim's `source#location`
  is a button that shows it where it is, as on the Result viewer.
- **Field router**: route that catalog over a schema, as `metasource route` does. A
  selected field's working shows each located quote, and each candidate, as a button
  that shows it where it is.
- **Extraction**: read the routed plan into a record, as `metasource extract` does.
- **External lookup**: ask the registries and OLS about an extracted record, as
  `metasource external-lookup` does — the final record, with its working, and what the
  registries said, a tab each, and **Run the term chooser** among its settings.

Each stage takes its input from one of three places, picked above its form: **This
session**, what the module before it produced, in memory; **Saved in the workspace**, a
file under `data/` — a catalog, a plan, an extracted record, as **Download results** or
the command line saved it — so one stage runs, and runs again, without the ones before
it; or **From your computer**, a file sent for the session only. A saved plan comes with
the catalog beside it, and the schema it was routed for. A catalog names the dataset's
files where they were when it was made, so a saved one routes only where those files
are; the page says when they are not. Each page shows the command line that reproduces
the run in a terminal, files and all. Above its form, each page has a button to each
viewer of what it reads: **Open in Data viewer** for the dataset, **Open in Schema
viewer** for the schema, and **Open in Result viewer** for the run a saved file came
from. Every page's **Run**
button is a **Stop** button while that stage is running, on the same terms as the
Pipeline page's. **Inspect in Modules**, on the Pipeline page, hands a finished run
over so these pages open on it —
their results, and forms set to what the run used: its folder with every source, its
schema, and the settings panel's values.

Two things on the extraction page are statements rather than choices — which routing is
extracted, and which schema it was routed for. A plan is extracted against the
schema it was routed for or not at all, so there is nothing there to pick.

Each stage renders its artifact as a filterable table with a row's detail below it,
offers it as a download — the resolution, the plan, the record, in the format
**Download as** picks — and keeps the terminal output in an expander underneath. The
Catalog resolver and the Field router show their tallies under the table; Extraction
shows the record's above it.

**Split view**, the switch beside the module picker, puts two stages' last results side
by side — the routing on the left and the record read from it on the right, to start
with. Each pane has its own picker, filters and selection, fits the window and scrolls
on its own, and **Pane widths** shares the window between them. A pane shows a result only; to run a stage, turn the split
view off. A record read from an earlier routing than the one beside it says so.

## Settings

One panel, on the **Pipeline** page, with a tab per stage and an **Overview** tab
holding all of them. Each tab reads top to bottom the same way: a switch for the stage's
LLM roles; a **Models** table with a row per role — endpoint, model, temperature — so
each role can run on a model of its own (hover a role for what it decides); the stage's
own settings, such as the router's **Calls** and **Ranking**; and a **Thresholds**
button holding the numbers it decides by. Both views are of the same values, so a
change made in either is what the other shows. The models of a stage whose roles are
switched off are greyed out.

The panel keeps its label, so it stays open while you change settings in it.

The Modules pages read the same settings and start their forms from them, so a control
changed on a module page is visibly an override for that one run.

The panel starts from the configuration: the settings profile in force — its models,
thresholds, and each command's switches and budgets — and any variable in `.env`, which
wins over it, set the defaults every session opens with, and the panel's **Reset** button returns to them. Each stage's
switch starts where the profile sets it (`resolve.llm`, `route.llm`, `extract.llm`), and
off whenever a role has no endpoint or model configured — so a configured app does what
its profile says, and an unconfigured one does not try.

To run the app on a server, see [Deploying the demo](../deployment/index.md).
