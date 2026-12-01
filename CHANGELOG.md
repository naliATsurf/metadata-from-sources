# Change log

What each pull request into `main` changed, newest first. A pull request adds its own
section, and that section is its description.

## Ready to publish 0.2.0: a reason for every source, "schema" for "standard", prompts that fit any schema, and a guide to writing one

*Pull request from `routing-reasons`. Published as 0.2.0.*

### Changed

- **Each source in the Routing tab has its own reason.** It was on a field's first
  row only, and it was the reason of whichever source led. Now a passage's quotes show
  that passage's reason. A column or a calculation shows its matcher's reason, with
  its own type or unit mismatch. A word match shows the words it shares with the
  field's description. The same column in several tables shares one reason, because
  the column matcher chose it once for all of them. Where a model left its reason out,
  the row says *no reason given*. The module page's view and `--debug` show the reason
  on every candidate too.
- **The files cannot overrule a registry with a guess.** For a field filled from a
  registry (`fill_from`), a value read from a sentence that does not write it is not
  taken: a family named from the species alone. The field is left for the registry,
  which fills it, instead of the guess being kept and flagged as differing. The guess
  stays in the record as a value not taken, with why, to study what models make up.
- **The passage reader is told that what it knows is not in the passage.** What it
  knows of a thing a sentence names is not stated by that sentence; the value must be
  in the sentence it quotes. Its reason now says what in that sentence states the
  value.
- **A field of names is not answered by a column of numbers.** The column matcher is
  told that a field whose values are names — which kind of quantity, method or
  setting was used — is answered by what a column measures, from its description,
  not by its measurements. In a real deposit, a field asking which kind of rate was
  measured had been mapped to the cells of a column of those rates: its hundred numbers
  were read as values, and the field was left in conflict with the documents' word.
- **A guide to writing a schema.** `docs/guides/schema.md` gives the format for whoever
  writes one: where the file goes, the smallest schema, every key of the file, a
  property and a field in a table each, the six types, and how to write each part. Its
  examples are shown from `quickstart.yaml` itself, so they cannot drift from it, and a
  test reads every whole schema it shows. Extending kept the format until now; it links
  to the guide, and keeps adding a public registry, in a section of its own.
- **Every prompt is schema agnostic.** The prompts' examples came from the schema
  the tool is measured on — a temperature, a trait's unit and name, taxonomic ranks,
  acclimation, a duration in days — which tells the model what to do for that schema
  alone and makes its measured performance say nothing of any other. Each rule is now
  stated in general words, with its example from a subject no schema here has
  (prices, parcels, cars). A test fails when a prompt uses a field's name, or a word
  of one, from any schema in `data/schemas/`, beyond words every schema's fields use
  (name, date, type, unit, value, source…). Results measured before this were made
  with the old prompts.
- **The arbiter's choice counts when it names the value rather than its id.** It is
  asked for the id of the value it chooses (`v3`); when it writes the value itself
  instead, and exactly one value it was shown is written so, that value is the one it
  chose. Before, a right choice was dropped as "a value it was not shown".
- **A standard is a schema, everywhere.** The YAML file of fields a record fills is a
  *schema*: most are a project's own, not a published standard. So the word changed in
  the app, the command line, the library, the docs and the folders:
  - Command line: `--standard` is `--schema`, and `metasource standard` is
    `metasource schema`.
  - Library: `metasource.standards` is `metasource.schemas`, `Standard` is `Schema`,
    `read_standard` is `read_schema`, and so on for every name.
  - Folders: `data/standards/` is `data/schemas/`, and a storage's workspace folder is
    Schemas, not Standards.
  - App: the Schema viewer, the schema pickers, and the Pipeline page's heading, Your metadata schema.
  - Saved files name their schema under `schema`.

  Older files still read: a record, the lookups or a `batch.json` naming its schema
  under `standard`, or by a path in `data/standards/`; a saved Data storage setup with a
  Standards folder; and a storage whose folder is still named Standards, used as its
  Schemas folder.
- **One word for the pages that show something: viewer.** The Data explorer is the
  Data viewer and the Tool explorer the Tool viewer, beside the Schema viewer and the
  Result viewer.
- **Debug is Show model calls**, on the Pipeline page, above Look up in public
  registries: it names what it shows, and why it is greyed out without a model.
- **The LLM and external lookups column is tidier**: Use LLM with Concurrent calls
  beside it, then Show model calls, then Look up in public registries, a row each and close
  together, so it is as tall as the dataset and the schema beside it. Concurrent calls
  is a one-line list of numbers rather than a slider, always there and greyed out
  without a model, so turning the model on moves nothing.
- **The folder pickers are wider, so a folder's whole path shows.** The dataset
  picker takes the whole width of its place on the Pipeline page, the Data viewer and
  the module pages, with **Browse…** and the page's own button in a row under it. The
  Result viewer's list is wider, with **Open from your computer** under it.
- **The result viewer's tables lead with what matters, under one set of words.**
  Routing reads Field, Stated value, Mapped source, Reason, Quote, Match confidence,
  then Applies. Catalog reads Table, Column, Description, Unit, Source, Quote,
  Confidence. Record and Extracted lead with Property, Field, Chosen, Value, Source and
  Reason. In all three a source starts with its type (▦ column · growth#temp), so there
  is no Source type column; the Unit column's help says where a unit is read from.
  External lookups lead with Field, Outcome, Extracted value, Registry value and
  Identifier. "Rationale" is now "Reason" everywhere. The External lookups
  columns are labelled as the other tabs' are: "Files say" is Extracted value,
  "Registries give" is Registry value, "Looks up" is Lookup, and "Note" is Reason.
- **Each judge's reason is kept where it was given.** The field plan kept one
  `judge_choice` and `judge_note`, copied from whichever judge led the field. Now the
  column matcher's verdict is `column_choice` and `column_note`, including its reason
  for picking none. The column matcher's reason for each tool argument is
  `tool_argument_notes`. `judge_values` is `passage_values`, each with its passage's
  reason, and `judge_grounded` is gone.
- **A field nothing answers says why.** The record's reason was a fixed sentence. Now
  it is the column matcher's reason, then how many passages were read without one
  stating the field (`unanswered_note`).
- **A passage whose quote is not found is kept.** It was dropped whenever another
  passage's quotes were all found. Now it is kept after them, with its value and reason,
  and its rows say *quote not found*; one that gave no quote at all says *no quote
  given*. Extraction takes no value from either, so they record what the model said,
  which is often a value it named from what it knows.
- Each word-search candidate keeps the words it shares with the field's description
  (`matched_terms`). A plan says whether a passage reader read its documents
  (`passages_read`).

Plans saved by older versions are read in the new shape.

### Added

- **Each example is the code of a doc section, and the section shows its lines.** The
  quickstart, the command line, Python, extending and batch guides include the code from
  `examples/` (`{literalinclude}`) in place of a copy of it, so what a page shows is
  what runs. The examples page lists each beside its section. New: the quickstart's
  commands and Python (`examples/cli/quickstart_without_a_model.sh`,
  `quickstart_with_a_model.sh`, `examples/quickstart.py`), the command line guide's
  steps (`describe_the_columns.sh`, `route_a_schema.sh`, `run_every_deposit.sh`), a
  tool (`examples/add_a_tool.py`) and a registry (`examples/add_a_registry.py`) of your
  own. They replace `resolve_a_bundle.sh`, `route_a_bundle.sh`, `extract_a_record.sh`
  and `whole_path.sh`, and run from the repository's root, saving in `data/output`, as
  the pages say. `route_with_your_own_judge.py` is `route_with_a_judge_in_code.py`, and
  `extract_with_your_own_arbiter.py` is `extract_with_a_reviewer.py`.
- **The tests run every example that needs no model**, and the quickstart's Python with
  every model call stubbed and no network, and check that each page's included lines
  are still in the example.

### Removed

- **The router evaluation, `eval/`**, with `python -m eval`, `make eval` and its tests.
  It scored routing against labels made by hand for one real deposit, which are not in
  the repository, so nobody else could run it.

## Deployment materials in one folder

*Pull request from `deployment-materials`.*

### Changed

- **What deploying built images needs and makes goes in `deployment_materials/`**:
  `.env.deployment`, the images and files packed for the server, and backups copied off
  it (`docs/deployment/images.md`). Git and the image build leave the whole folder out.

### Fixed

- **A packed image kept in a folder was built into the next image.** The image build
  left out `metasource-*.tar.gz` at the top of the repository only. The ignore entry
  `docker_image/` matched no folder, and is gone.

## Ready to go public: a citation, and the setup and readme for a public repository

*Pull request from `go-public`.*

The repository is published as a new public one, under this one's name, starting at
version 0.1.0 with today's files and none of the commits before them. Development goes
on here, renamed `metadata-from-sources-private`. The files said the repository was
private, and that its history showed who wrote what.

### Added

- **`CITATION.cff`**: how to cite the software, its authors, version 0.1.0 and licence;
  GitHub shows it as **Cite this repository**.
- **The sample deposit uses everything the tool does.** The sites are a workbook,
  `sites.xlsx`: a table with a row of units under its header, a legend sheet read as a
  codebook, and a sheet of notes. The article is a two-page PDF, `article.pdf`, with a
  reference list, which is left out. Its standard, `quickstart`, has 30 fields where it
  had 17: species read in the data dictionary's entry for the taxon codes and linked to
  Catalogue of Life, else NCBI Taxonomy, with their families filled from those entries;
  the country linked to GeoNames, and its continent filled; habitats and units linked
  to ENVO and UO terms; a controlled vocabulary; a field that applies only to
  acclimated animals; and a property that repeats, the conditions of the assay.
  `tests/test_external_lookup.py` looks its record up on saved replies.

### Fixed

- **Names in brackets reach the terminal.** A workbook's pieces are named by their
  sheet, `sites [legend]`, which the commands' output read as markup and dropped:
  `sites  codebook.csv`. File names, citations and values are now printed as written.
- **A workbook's pieces deleted while the app runs are written again.** The folder they
  are kept in, `.cache/workbooks`, is documented as safe to delete, but a process that
  had split the workbook went on reading the deleted files.

### Changed

- **Setup**: the clone asks for no login, the repository being public.
- **Readme**, for a public reader: the clone step in Install; the release, 0.1.0, under
  Status; the deployment files and the sample deposit in the layout; that the public
  repository starts at 0.1.0 and the project is developed in a private one, where the
  change log's links lead; and a Citing section, as `CITATION.cff` says.
- **Authors**: `LICENSE` holds the copyright for Na Li and Zehao Lu, and
  `pyproject.toml` names both, as the readme and `CITATION.cff` do.
- **`docs/development` is not published**: the notes and plans stay in the private
  repository. Without the folder, the docs' index leaves out its Development entry
  (`docs/conf.py`), and the readme links nowhere into it.
- **Links to issues and pull requests** point to `metadata-from-sources-private`, where
  they are: in the public repository they would name other issues of the same number.
  The clone URL, in Setup and `deploy.sh`, is the public repository's.
- **The docs say what the tool does now.** The readme, the overview, the quickstart and
  the guides covered three stages: the external lookup is the fourth, and batch runs
  them all. They also said models were optional; describing the columns and routing
  need none, but a record does, since extraction refuses a routing no model judged. The
  overview lists the four source types, the six kinds of support and the outcomes of a
  lookup, and names one shipped standard, not two. `extract --out` writes what the files
  say, not the record: the quickstart and the example scripts now write both files, and
  `examples/cli/whole_path.sh` runs the external lookup. The modules guide covers
  extraction, the lookup, the registries and the vocabularies; the pipelines guide its
  seven modules; the settings guide the term chooser and `external_lookup.run`.

## Deploy built images: build on your own computer, run on a server with no clone and no registry

*Pull request from `deploy-images`. Closes [#32](https://github.com/naliATsurf/metadata-from-sources-private/issues/32).*

Deploying meant cloning the private repository on the server and building there. And an
image built on one's own computer instead would have carried every dataset, standard
and result on it: the Dockerfile copies the whole folder, and `.dockerignore` kept out
`.env` but not the data.

### Added

- **Deploy built images** (`docs/deployment/images.md`): build the app and Caddy images
  for the server's platform on your own computer, `docker save` them to a file, copy it
  to the server with the four files the services read and your filled-in
  `.env.deployment`, then `docker load` and `docker compose up -d --no-build`. Updating
  is the same; the volumes are kept.
- **`backup.sh`**: what the server keeps, in one go, while the service runs, into
  `backups/<time>/` and `backups/<time>-key/`, readable by you only; each file read
  inside its own container, so nothing is downloaded. A crontab line runs it every
  night.
- The deploy bundles (`metasource-*.tar.gz`) and `backups/` are git-ignored and left out
  of the image build.

### Changed

- **`.dockerignore` leaves out everything git does not hold**: an image built on your
  own computer holds what one built from a fresh clone does, no `.env` or `.env.*`, no
  local data, only the example dataset and its standard. The build context went from
  about 600 MB to 13 MB.
- **The two built images are named** in `docker-compose.yml`,
  `metadata-from-sources-demo` and `metadata-from-sources-proxy`. Building on the server
  with `deploy.sh` is unchanged.
- **Setup** no longer says to copy `data/sample` to the server: each user's workspace
  offers only the example beside it. Setup and Maintenance point to the new guide.
- **Backing up** covers everything the server keeps, not the accounts alone: also the
  users' saved data storage, the key it is encrypted with, kept apart, and Authentik's
  own files; with how to restore them (`docs/deployment/maintenance.md`).

## Your own data: Data storage — a Nextcloud folder or an S3 bucket, the workspace's Datasets, Standards and Results folders, results saved as a run finishes

*Pull request from `own-data`. Part of [#16](https://github.com/naliATsurf/metadata-from-sources-private/issues/16).*

The deployed app read datasets and standards only from `data/` in the image, the same
for every user, and **Custom path…** opened any folder in the container. Researchers
could not bring their own data, nor keep their results.

### Added

- **A Data storage page**, apart from the bar: it opens after logging in, and from
  **Data storage** in the top right corner; **Continue** goes back to the page under
  it. It shows the workspace's three folders, and two tabs: **Remote storage**, a
  searchable list with **+ Add storage** on top, each storage with **Use**, which points
  the workspace's folders at it, and **Remove**; and **Uploads**. No instructions on the
  page.
- **No running indicator.** Streamlit's Stop icon, top right, is hidden on every page;
  a run is stopped with the page's own Stop button.
- **`akadmin` lands on Authentik's admin interface** after logging in: a redirect
  stage the blueprint binds to Authentik's login flow, for that user only. Opening the
  site again goes to the app.
- **Remote storage on two platforms**, through one interface (`demo/storage.py`): a
  Nextcloud folder shared by link, with its password, over public WebDAV; and a bucket
  of an S3 object store, with an access key, its requests signed with AWS Signature
  Version 4 over `httpx` (`demo/s3.py`), no SDK. Only the hosts in
  `METASOURCE_STORAGE_HOSTS` are reached (the older `METASOURCE_NEXTCLOUD_HOSTS` is
  still read), and redirects are not followed.
- **The workspace's three folders**, Datasets, Standards and Results, each on any
  remote storage or in the workspace, set with **Change…**, which walks them without
  fetching. The first storage added is used at once. A remote Results folder is set
  only once a file can be written there. What the folders
  hold is listed by its files' names and offered marked ☁: the datasets in the dataset
  pickers, the standards in every standard picker, the results in the Result
  viewer's list. The one picked is fetched, and only it. The copy is checked against
  the storage each time it is picked and before each run: only the files whose ETag
  changed are fetched, and one no longer in the storage is not used. When the storage
  cannot be reached, the copy is used with a warning.
- **One layout for files**: `Datasets/<dataset>/` or `Datasets/<group>/<dataset>/`,
  `Standards/<standard>.yaml`, `Results/<dataset>/<dataset>_<time>/`. Every folder in
  Datasets is offered as a dataset, but a group (a folder with folders and no table
  directly in it), whose folders are; nothing in a dataset is. Only the files directly
  in a dataset's folder are read; one with no table there says so when picked.
- **Results saved as a run finishes**, into the Results folder under the layout, on its
  remote storage or in the workspace; under **Extract metadata**, in a box of its own,
  where they were saved, or a warning that they were not. Each run's `<dataset>_run.json` names its dataset and
  standard by their place. The Result viewer finds the dataset by its files'
  fingerprints, which every catalog records: where the run names it, by the layout, or
  anywhere in the Datasets folder it was moved to; it says where the dataset is now,
  that its files changed, or that it was found nowhere. **Show in source** then shows
  the quote the result saved.
- **Saved with the account**: a user's storage and folders, encrypted, in a file named
  after a hash of the username; run on your own computer, the same way, there when the
  app starts again. The app makes the key the first time, and keeps it apart: in
  `~/.metasource/connections.key`, or deployed in the `metasource_key` volume.
  `METASOURCE_CONNECTIONS_KEY` sets one instead.
- **Browse… walks the remote storages** under `remote/<storage>`, their folders listed
  as each is opened, and **Use this folder** fetches that folder alone.
- **Uploads for the session**: files or a zip into a folder of the workspace. A zip is
  refused whole when a path in it leaves its folder, it holds a link, or it unpacks to
  more than `METASOURCE_UPLOAD_LIMIT_MB` (500 MB unless set).
- **A folder per user**, with `METASOURCE_WORKSPACE_PER_SESSION=true`, which
  `docker-compose.yml` sets for the server, named after a hash of the username, so every
  tab and reload finds it, and shown as *your workspace*. **Log out** deletes it, then
  signs out. A folder unused for `METASOURCE_SESSION_IDLE_HOURS` (2 unless set) is
  deleted when a page loads. Only the sample deposit is offered beside it. Without the
  login, a folder per session, under a random id.

### Changed

- **Every page reads the workspace** (`demo/workspace.py`): `data/` run locally, the
  session's folder on a server set up for it. The dataset pickers, the Modules page's
  saved files and the Result viewer list what is in it; the standard pickers add every
  standard file uploaded or fetched.
- **Custom path… is replaced by Browse…** beside each dataset picker, which walks the
  workspace and never goes above it. A folder another page hands over from outside the
  workspace is not offered.
- **The Result viewer has one list** of every run's results — the Results folder's, a
  run another page opened, and folders opened from your computer with **Open from your
  computer** — in place of the choice of where to look and the folder picker.
- **The log-out link goes through the app**, `/?log_out=1`, which deletes the user's
  folder and sends the browser on to the login's sign-out.
- `cryptography` and `httpx`, already installed through other packages, are named in
  the `demo` group.
- The demo's tests run with one workspace, `data/`, whatever a developer's `.env` says.

### Not yet

The workbook and tool-matcher caches in the session folder, a standard checked on
arrival, and the ETag in a catalog's fingerprints for a remote file. Not yet tried
against a real Nextcloud or S3 store.

## A field read in a column's description, not only its cells; a value a registry gives an empty field is `added`

*Pull request from `column-description`. Closes [#28](https://github.com/naliATsurf/metadata-from-sources-private/issues/28).*

Some fields ask about a column rather than for its values: the name of the trait a
column measures, its definition, the unit it is measured in. The column matcher rightly
picked the trait column for them, and extraction then filled them with every
measurement in it, because a matched column always meant "copy its cells".

### Changed

- **The column matcher says where in a column a field's value is**: its cells, or its
  description — what the catalog says the column is, read from a data dictionary or a
  document. For a description it gives the value, and the words of the column's card it
  read it in; a pick whose words are not on the card is graded `low`. Which it is
  depends on the deposit, not the field — a long table can hold the trait's name in its
  cells — so a standard says nothing about it.
- **A value read in a description is a source of its own**, of the type
  `description`. The field plan keeps it on the field's routing
  (`description_values`), with the source the description was read from: a data
  dictionary's row (`codebook row 'dev_time'`) or a document's sentence
  (`readme#120-180`). It is graded as the catalog was sure of the description, and no
  higher than the matcher was of reading it. A plan saved before reads as it did.
- **Extraction reads it back from that source**, as recorded evidence: the sentence by
  its offsets, as a quote is, and the row by its key. The record cites the row or the
  sentence, not the catalog. A description the catalog cites no source for, such as a
  unit taken from a column's name, has nothing to read, and the field says so.
- **The app shows it**: in the Routing tab, a row of type ▤ column description, with
  the value, what the data dictionary or document says of the column, and a click that
  shows the row or the sentence; in the Candidates view and `metasource route --debug`,
  the same.
- **A value a registry gives a field the files left empty is `added`, not `filled`**:
  the external lookup's outcome had the name of a field's status, and the Record table
  showed both, side by side, as filled. The status keeps the name; the outcome is now
  `added` (＋ added in the app) in the lookups file, the final record, the CLI and the
  run summary. Files saved before read `filled` as `added`.

### Added

- **`read_row`** (`metasource.tools.tabular.rows`), a tool that reads a table's row by
  its key: the other end of a data dictionary's row citation. Extraction opens the
  bundle's data dictionaries for it, apart from its data tables, so no tool computing a
  field runs on them.
- `metasource.router.catalog.row_citation` and `row_cited`, which write and read a data
  dictionary's row citation.

## Run every deposit in a folder: `metasource batch`, each result saved as it is made, resuming where it stopped

*Pull request from `batch-results`.*

### Added

- **`metasource batch`** runs the whole path on each folder in `--deposits`, one deposit
  after another: resolve, route, extract, and the external lookup when the profile turns
  it on. The batch has a folder of its own, `<deposits>_results_<started>`, with a folder
  per deposit.
  - **Each result is saved as it is made.** A stage's file is written as soon as the
    stage is done, whole or not at all, with `<deposit>_run.json` saying how the stages
    so far went. The final record is written last.
  - **It resumes.** Run the same command again, and the last batch goes on where it
    stopped: a deposit with its final record is not run again, and a stage whose file is
    saved is read back rather than run. A deposit that failed is tried again. A new batch
    starts when the last one finished, ran with another standard or other settings, or
    with `--new`.
  - **It shows its progress**: each deposit as it starts, with the time, each stage as
    it ends, with what it came to, its time and model calls, and after each deposit how
    many are run, the time so far and about how long is left.
  - A deposit that fails is recorded with its error, and the batch goes on. A deposit
    with no files is listed as empty, and one with no table — only a manuscript, say —
    as having none: neither is run, and neither keeps the batch from finishing.
  - **`summary.csv`**, a row per deposit, rewritten after each one: done, failed,
    empty or no table; the fields, how many are filled, not applicable, in conflict, and the gaps;
    the values the registries linked; the time and model calls; the error.
  - **`batch.json`**: the deposits, the standard, the settings profile and the run
    settings it gives, the commit the code ran at — each one, when a resumed batch runs
    at a later commit — and when the batch started and finished.
  - With `--zip`, the batch's folder is zipped beside it once the command has run, to
    deliver.
  - **A log per run**, beside the batch's folder and named as it is:
    `<deposits>_batch_<started>.log`, holding what the command printed, and the traceback
    of a crash.
- **The `batch` settings profile**: a model at every stage, the external lookup with its
  term chooser, and five model calls at once.
- **A guide, Run many deposits**: how to run a batch, what it prints and saves, and how
  to stop it and go on.

### Changed

- **The files a run's results are saved as are the library's**, in
  `metasource.result_files`: what each stage's file holds and how JSON, YAML and CSV
  write it, the `<dataset>_<file>` name, each stage's outcome in a line, and `run.json`.
  The app's downloads and `metasource batch` both write through it, so a file saved
  either way is the same file. The app's downloads are unchanged.

### Upgrading

- `catalog_artifact`, `plan_artifact`, `extracted_artifact`, `lookups_artifact`,
  `record_artifact`, `metadata_artifact`, `run_artifact` and `Artifact` are imported from
  `metasource.result_files`, where they were in `demo.components.downloads`;
  `run_metrics` too, where it was in `demo.pages.pipeline`. `download_name` is
  `metasource.result_files.dataset_file_name`, and `FINISHED_FORMAT` is `TIME_FORMAT`.

## Fewer and shorter model calls in routing, and a quote named by its section: answers list only what a passage states, 40 fields a call, a licence file read for the licence only

*Pull request from `pipeline-optimization`. Closes [#26](https://github.com/naliATsurf/metadata-from-sources-private/issues/26).*

On a real deposit of 61 fields and four document passages, routing made 24 model calls
and sent 310 000 characters of prompt. It now makes 10 and sends 126 000. Counted with a
stub model; the time saved is not measured yet.

### Changed

- **The passage reader's answer lists only the fields the passage states**, or says do
  not apply. It listed every field it was asked about, each not stated with a reason why,
  and that text was most of every answer while nothing used it. A field left out is not
  stated. An answer in the older shape, every field with `"stated"`, still reads.
- **A call asks about up to 40 fields, not 20** (`router_max_fields_per_call`), in the
  tool matcher, the column matcher and the passage reader. A standard of 61 fields takes
  two calls per passage instead of four. The economical profile goes from 40 to 80; the
  thorough profile stays at 5.
- **A licence file is read only for the fields about the licence.** A file whose name
  holds the word license, licence or copying (`LICENSE`, `License.txt`, `COPYING`) is
  read by routing only for fields whose path or description names the licence, and not
  at all by catalog resolution's prose reader, since it describes no column. It stays
  one of the bundle's documents. Its passages do not count toward
  `router_read_all_max_passages`. The rule is in `metasource.router.licence`.
- **The app names a quote by its section and its page or line**, where it wrote the
  characters it is at: `manuscript › 2 MATERIALS AND METHODS › 2.2 Experimental design ·
  page 3` for `manuscript#11300-11420`, `README › Licence · line 12` in a text that is
  not a PDF. So do the Routing, Record and Catalog tables, the source buttons and Show in
  source. A quote before the first heading, on a manuscript's title page, is named by its
  page or line alone, and one whose document is not here by its characters. The files a
  run writes keep the characters.

### Added

- **A document's sections**, `metasource.context.sections`: `markdown_sections` from a
  Markdown text's `#` headings, outside code blocks; `pdf_sections` from the headings a
  PDF's conversion read, those numbered as sections or named as one (`Abstract`,
  `Acknowledgements`); and `section_at`, the innermost section an offset is in. In a PDF
  a number counts only where it fits: in a paper that numbers its named sections, one or
  two past the section before, and a subsection's under its section. On the sample's
  manuscripts this leaves out the table rows and captions read as numbered headings
  (`18 SMR=0.60M`, `25 Fig. 7`) and a running header repeating its section's heading.
- **Where a PDF heading starts in the text**, `PdfHeading.start`; `None` for one left
  out with the references.

## Remove dead code and simplify: tools as plain functions, the catalog resolver as a package, a standard read once as its fields, old files read in one place

*Pull request from `remove-dead-code-and-simplify`. Closes [#23](https://github.com/naliATsurf/metadata-from-sources-private/issues/23).*

### Removed

- **What the dataset readers offered and nothing called**: relationship discovery between
  tables, `preview`, `grep`, `validate`, `get_schema`, `iter_resource`, the file-path
  getters, `execute_query`, `get_resource_ddl`, `fixed_size_chunker`, `RelationshipInfo`,
  and the `to_dict` and `summary` of a context and of its resources' information.
- **Attribution of a record's values to tool results** (`attribute_metadata`,
  `attribute_field`, `FieldProvenance`) and `serialize_evidence`, left from when agents
  wrote the record; and `create_llm_for` and `endpoint_for` from the config.
- **Dependencies nothing imports**: `langchain` and an unused model-client package, with
  the 10 packages only they needed. `langchain-core`, which the code imports, is listed
  instead.
- **The Pydantic model built for each standard**: `get_schema_for_standard`, and
  `walk_schema` and `metasource.router.schema`, which unpacked it back into fields; and
  the `to_dict` and `from_dict` of `Lookup` and `VocabularyLink`, which only packed them
  into it.

### Changed

- **A tool is a plain function.** `@context_tool` makes a `ContextTool`, called with the
  key its context is registered under: `get_field_names(key, resource="obs")`. Its
  `name`, `description`, `parameters`, `requires`, `answers_field`, `column_args`,
  `combine` and `resource_scoped` are attributes, and `tool_named` finds one by name.
  Tools no longer go through LangChain; the model is shown each one exactly as before.
- **The catalog resolver is a package**, `metasource.router.catalog`, with a module per
  step: `columns`, `evidence`, `dictionaries`, `prose`, `value_profile`, `claims`,
  `decide` and `resolve`. It exports what the module did.
- **An evidence entry says which stage and field used it**: each use in `used_by` holds
  `stage`, `field` and `cached`, where it held an agent, a role, a step and a phase.
- **`pytest`, `ruff` and `myst-parser` are no longer installed with the app.** The first
  two are in a `dev` group, which CI installs; `myst-parser` is in `docs`.
- **A standard is read once, as its fields.** `read_standard(standard)` gives a
  `Standard`: its `name`, its `fields`, each a `FieldSpec`, its `groups`, `registries`,
  `vocabularies` and `repeating`, and the `schema_name` a plan records. A file is read
  again only once it has changed, where the Standard viewer read it five times a render.
  Every field reads exactly as before, and a plan saved before still matches its standard.
- **Files saved by older versions are read in one place**, `metasource.old_saved_files`:
  a function for each kind of data rewrites an old file's in the current shape, and the
  readers — of a standard, a catalog, a plan, a record, the lookups, and the app's result
  tabs — know only the current shape. Every old file reads as before; an old record's
  values considered now carry their roles wherever it is read, not only in the app.
- **The app keeps each command's settings in one place**, `runs`, as
  `metasource.run_settings` declares them: `settings.run("route", "llm_workers")`. A
  command setting is declared there once, and drawn on the settings panel.
- The four module pages draw their last result with one helper, the app shows a path in
  the repository with one, and extraction and the arbiter group values with one.
- The tests no longer add the repository to `sys.path`; pytest is given it in
  `pyproject.toml`.

### Upgrading

- `uv sync` removes the dependencies no longer needed.
- A tool is called as `tool(context_key, **arguments)`, where it was
  `tool.invoke({"context_key": ..., ...})`. `requires_of(tool)`,
  `is_resource_scoped(tool)`, `column_args_of(tool)`, `combine_of(tool)` and
  `is_field_answering(tool)` are `tool.requires`, `tool.resource_scoped`,
  `tool.column_args`, `tool.combine` and `tool.answers_field`.
- An evidence entry saved before keeps the old keys in `used_by`; nothing reads them.
- A private name of the catalog resolver is imported from its module, such as
  `metasource.router.catalog.dictionaries._as_text_codebook`.
- `load_standard`, `standard_name`, `standard_groups`, `standard_registries`,
  `standard_vocabularies` and `standard_repeating`, and `walk_schema` on
  `get_schema_for_standard`, are `read_standard(standard)` and its `name`, `groups`,
  `registries`, `vocabularies`, `repeating` and `fields`. A field is a `FieldSpec` —
  `spec.required`, `spec.lookup` — where it was a dict: `field["default"] is ...`,
  `field["lookup"]`. `FieldSpec` is imported from `metasource.standards`.
- `route_fields` takes a `Standard` where it took a model class.
- `FieldValue._varying` is `FieldValue.varying`, and `metasource.external_lookup.result.RENAMED`
  is gone: an old outcome is renamed as the file is read.
- The app's `PipelineSettings.router_llm` and the other settings of a command are
  `settings.run(command, name)`; `settings.with_runs({"route": {"llm": True}})` changes
  them.

## Look values up in public registries: link a species name to its entry, and fill or check the ranks above it

*Pull request from `registry-lookup`. Closes [#4](https://github.com/naliATsurf/metadata-from-sources-private/issues/4). Part of [#20](https://github.com/naliATsurf/metadata-from-sources-private/issues/20) and [#22](https://github.com/naliATsurf/metadata-from-sources-private/issues/22).*

### Added

- **External lookup, a stage after extraction.** The public registries a standard
  names are asked about the record, and what they said is a file of its own,
  `external_lookups.json`: the record is never changed. For each field looked up:
  - **link** — `link_to` links the field's own value to the entry it names, keeping the value as the files state it and adding the entry's
    identifier, as a link; a synonym says which name the registry accepts, and a name
    matching several entries is linked to none;
  - **fill** — `fill_from` takes a part of the entry another field was linked
    to — the genus, family, order, class, phylum or kingdom — where the files are silent,
    with the part's own identifier: the genus's entry, not the species';
  - **check** — where the files state that part, the same, or flagged as differing and
    never overwritten.

  Three registries ship, each asked with no account and no model: Catalogue of Life, from
  its latest release, which every query of a run is answered from, and NCBI Taxonomy, as
  its database stands, recording when it was last updated, and GeoNames, from its
  public country list: a country's entry, and its continent's. A field another fills from
  is linked itself, with or without a `link_to` of its own. A mistaken lookup names the
  field and what is wrong: an unknown registry or part, a `from` that is not another
  field, or one that takes from another itself.
- **Two keys for the two things a lookup is.** `link_to` is entity linking: a field's
  own value, as the files state it, linked to the entry it names — in registries
  (`link_to: true` for its group's, or named), or to a vocabulary's term
  (`link_to: {vocabulary, under}`). `fill_from: {field, take}`
  is missing information: a part of another field's linked entry fills this one, or
  checks it. A standard written with the earlier `lookup` reads as the key it stands for.
- **Vocabularies are used only where a field links to them.** A group's or the
  standard's `registry` and `vocabularies` say what is available; a field uses one only
  through its own `link_to`. The Standard viewer shows **links to** and **fills from**
  per field, and each vocabulary with the fields linking to it.
- **A generated note on a field or a property:** what a tool or an assistant wrote, kept
  apart from the description and the note — shown in its own column, in the Standard
  viewer and `metasource standard`, and never to the models. The Standard viewer always
  shows each field's note column, empty or not, for the standard's authors to fill.
- **The Standard viewer's As written tab is now Source file**, and a standard that
  cannot be read shows its source under the error.
- **A value linked to an ontology term, through OLS** (part of
  [#20](https://github.com/naliATsurf/metadata-from-sources-private/issues/20)). A field with
  `link_to: {vocabulary, under}` has each value searched for in OLS — by name, and by
  meaning with OLS's embedding model — among the terms under `under`. A label or synonym
  written as the value is linked, graded high; for the rest a new model role, the **term
  chooser** (`external-lookup --llm`, and in the settings panel under External lookup),
  names the term the value means, or none, graded medium. Every candidate is kept beside
  the choice — its score, the searches that found it, its definition — and the External
  lookups tab lists them. Each search is evidence, with the ontology's release.
- **A module runs on its own, from a saved file.** On the Modules page, the Field router,
  Extraction and the new **External lookup** take their input from the module before
  them in this session, a file saved in the workspace — a catalog, a plan, an extracted
  record — or one sent from your computer, so one stage can be tried without the ones
  before it. A saved plan comes with the catalog beside it and the standard it was
  routed for. Each module page has buttons to the viewers of what it reads: the Data
  explorer for its dataset, the Standard viewer for its standard, and the Result viewer
  for the run a saved file came from.
- **A final record: the product of a run.** `record.json` is the extracted record with
  what the registries added — a field they filled takes their value, cited to them, and
  each field looked up says what it came to (`lookup`, `lookup_note`) with its
  `identifier`. It keeps each field's outcome only: every value considered, and the
  evidence, stay in the stage files. A run without lookups has one too.
- **`metasource external-lookup`**, an extracted record in, the lookups and the final
  record out. `metasource extract` writes two files: what the files say,
  `<standard>_extracted.json` (`--out`), and the final record, `<standard>_record.json`
  (`--record`). In the app, **Look up in public registries** on the Pipeline page,
  under the standard — greyed out for a standard that looks nothing up, and naming the
  fields of one that does — adds a fourth step to the run; it is the same setting as
  **External lookup** in the settings panel, and `external_lookup.run` in a profile. It
  contacts the registries, so it is off unless asked for.
- **The results, product first.** The Pipeline page and the Result viewer show a tab
  each for the **Record** — the final record, with two more columns when fields were
  looked up: **External lookup** (🔗 linked, ＋ filled, ✓ confirmed, ≠ differs, ≈ several,
  ∅ not found, – not made) and **Identifier** — and the **Metadata**, then for each stage's
  file: **Catalog**, **Routing**, **Extracted** and **External lookups**, a row per field
  looked up, a selected one showing the entries each registry gave. **Download results**
  holds every one of them, and the run summary times the new stage.
- **An External resources tab in the Standard viewer**: whether lookups are on, each
  registry a run may ask — what it answers, where it is asked, what a field can take of
  its records, how many of the standard's fields it is asked for — and those fields. The
  Standard viewer and `metasource standard` say which fields are looked up, and where.
- **Controlled vocabularies.** A field's `values` lists the only terms it takes, each
  with its definition. Every model is shown them and asked for the one the source means;
  a value written differently from a term is written as the term, and one outside the
  list is invalid, its raw value kept. A term a sentence means without stating it is
  graded *classified* (medium); one it states as written stays *quoted*. The Standard
  viewer and `metasource standard` show each field's allowed values.
- **Vocabularies, declared for later.** The standard, a property or a field can declare
  the ontologies its values could be linked to, each with its link and a note; the
  Standard viewer lists them, each with the fields linking to it.
- **A note on each field: your guidance to the models.** A field's `note` says what it
  means, which values to look for and how they are written; every model role is shown it
  under the field and told to follow it, so what you know reaches the models without a
  prompt changing. The Standard viewer and `metasource standard` show it; the
  description, which a field is matched on without a model, can stay short.
- **Registries in tiers, declared where they apply.** A lookup's `registry` is the
  tiers it is asked in, in order; a tier is one registry or several sharing its order,
  asked together, and a later tier only for what no earlier one gave. Registries of one
  tier corroborate where they agree, and give nothing where they differ. `registry` can be named on the lookup, on a group
  — for every field in it — or on the standard; the nearest is taken, and the Standard
  viewer says where each field's come from and lists what each scope declares.
- **Fields grouped into properties.** A standard may declare `groups` — each property
  with its definition, and properties of its own — and a field its `group`, by path
  (`condition/test`). Groups organise and change nothing about how a field is answered;
  a standard needs none. The Standard viewer and `metasource standard` show each field's
  property; a record keeps each field's `group`,
  and the Record tab shows it, with fields answered per property in its Coverage.
- **A lookup is evidence.** Each query is asked once a run and recorded in the lookups'
  evidence ledger like a tool call — the registry, the query, the release, the records it
  gave — and a value cites them: `Catalogue of Life COL26.10: Gammarus duebeni (6JWXK)`.
  On the Record tab its source is a *registry*, and showing it lists the records the
  registry gave, a row each.
- **A lookup gives nothing the registry does not.** A name it does not hold gives nothing
  and is named in the note. A name matching several records is never resolved to one:
  where they differ, a field taking one value varies over theirs, and a field taking
  several is given none. A value is graded no higher than the one it was looked up from,
  with the support `looked_up`.
- Tests on the registries' replies, saved in `tests/fixtures/catalogue_of_life` and
  `tests/fixtures/ncbi_taxonomy`: no test reaches the network.

### Changed

- **A quote not found is unconfirmed, not a conflict.** A column whose description a
  reader read, but whose quote is not in the document as written, keeps its `low` grade
  and a note of its own (`link_unconfirmed`; a claim's `unconfirmed`, which was
  `conflict`). It is no longer one of the column's conflicts, which are disagreements —
  with its values, or between its sources. The Catalog tab marks it "? quote not found
  as written" and does not count it as a conflict. A catalog saved before reads its old
  note as the new one.
- **Each value a record considered says what it is to the record:** `role` is
  `chosen` (the source the record cites; for a field that varies, one per value it
  holds), `same` (another source giving that value, written alike or judged the same by
  the arbiter) or `not_taken`. A field the arbiter settled keeps its `verdict`:
  `choose`, `same` or `several`. On the Record tab, only the cited source is ★ chosen,
  those agreeing with it "= same", and a field in conflict marks none; a record saved
  before reads its roles off its citation. A new **Corroboration, conflicts and
  alternatives** section, collapsed, lists each field more than one source gave a value
  for, a line per source, with the arbiter's verdict.
- **A Coverage section on the Record and the Catalog tabs**, collapsed, as the Routing
  tab has. The Record's: how many fields it answers, by status, by confidence and by the
  type of source their value is from, then its gaps, each with why — the record's own
  list, which takes in the separate Gaps section, and now lists a field in conflict or
  varying without its values too. The Catalog's: how many columns a description was
  taken for, from which type of source and how sure, and which are contested, described
  by nothing, or rest on a quote not found.
- **The Routing tab has no Corroboration, conflicts and alternatives section:** which of
  a field's sources agree is settled at extraction, and shown in the Record tab.
- **Less small print in the app.** The pages' introductions, instructions ("Click a source
  to see it where it is…") and explanations in small type are gone, and the legends are
  cut to their marks. Counts, sizes, positions and the notices that say something is
  missing stay; what a control does is in its tooltip.
- **A standard file that is not valid YAML** is reported as any other mistake in it, with
  the file, rather than raising the YAML parser's error.
- The run summary's note on a varying field it could not list no longer says it holds
  more distinct values than are read, which a name matching several records does not:
  it says the field's reason says why.
- **The Pipeline page's settings, fewer words.** **Look up in public registries** sits
  under **Use LLM**, with **Concurrent calls** beside it, and no longer lists the fields
  it looks up; the line naming the stages whose models are on is gone, and the panel
  under the three questions is **Detailed settings**.
- **A linked entry is kept so it can be found again.** The final record and the lookups
  keep each entry a value is linked to as more than a link: the registry and its id, the
  id with the registry's prefix (`col:6JWXK`, `NCBITaxon:45625`), a persistent URI, the
  name with its authorship and status, the release it was found in with its DOI and,
  for Catalogue of Life, the entry as that release holds it on ChecklistBank, and the day
  it was looked up. NCBI Taxonomy is linked by its OBO PURL and GeoNames by its
  `sws.geonames.org` URI instead of their web pages. The app shows each entry's link in
  the tables, a row each, to click and check, and the rest below a selected row. A record
  saved with bare links still reads.
- **A field that does not apply is told apart from one nothing states.** A standard says
  when a field applies, `applies_when`: each field deciding it — one whose values are
  listed, or a yes-or-no field — and the values it must hold, on a field or on a
  property, which covers every field in it. Once every field is read, an empty field
  whose rule fails is *not applicable*, its reason naming the rule: it is no gap, even
  when required, and counts apart in the coverage. A value a source states anyway is
  kept, and said to be unexpected; a rule whose deciding field is empty decides nothing.
  The Record tab marks it ⊘ not applicable, and the Standard viewer and `metasource
  standard` show each field's rule. A standard whose rule names a field it does not
  have, one with no listed values, a value not listed, or a field deciding itself is
  refused, saying which.
- **A property can repeat, and is filled per record.** A study's several conditions —
  each a temperature, a photoperiod, a food that belong together — no longer come out as
  each field varying on its own. A standard says a group `repeats`, which of its fields
  identify a record, and what a record found in the data takes until a source says
  otherwise (`records_from_data`). Once every field is read, the table holding most of
  the identifying fields' columns is read for their distinct combinations: a record per
  combination, so a pair not tested is no record, each other column of the table read
  within its record. The record file keeps them under `records`, with the values the
  sources state for the property rather than one record; the metadata lists them; a
  record's missing required field is a gap of its own. The Record tab shows each
  repeating property as a table, a row per record, and the standard views say what
  repeats.
- **Records the documents describe, matched with the data's.** Routing reads each
  passage stating a field of a repeating property once more, for the records it
  describes, every value with its quote; the plan keeps them (`described_records`), and
  the Routing tab shows them, a row each. Extraction matches them with the records found
  in the data on the identifying fields, the assumed phase included: a matched record
  takes the document's values — its phase stated rather than assumed — and a field the
  two give differently is settled as any field is. A record the documents alone describe,
  such as an acclimation, is a record of its own. Documents that describe tests as well
  can give a record found in the data another phase. Each record says where it was
  found: the data, the documents, or both.
- **A source can say a field does not apply.** The passage reader answers *not
  applicable* for a field a passage says does not apply to the study ("the animals were
  not acclimated"), quoting the sentence; the quote must be found, as a value's is. With
  no source stating a value, the field is not applicable, cited to that sentence; a value
  another source states wins, and its reason names the source that said otherwise. The
  Routing tab shows the passage as a row, ⊘ does not apply, and the Record tab its quote.
- **The Routing tab says whether each field applied.** For a standard with rules, an
  **Applies** column gives each ruled field's outcome on the values the run read: ✓
  applies, ⊘ not applicable, or ? undecided when the field it depends on is not stated.
- **Debug prints each model call whole.** Calls made at once used to print their prompts
  as they were sent and their replies as they came back, in any order, so a reply could
  not be told apart from another's. Each call is now printed once it is done — its
  prompt, then its reply or error — as one block, numbered by when it was sent, with a
  line when it is sent. The calls still run at once: only the printing waits its turn.
- **A lookup that agrees with the files is "confirmed"**, no longer "same", which the
  Record tab's **Chosen** column also says, of another source giving the chosen value. A
  run saved before reads as confirmed.
- **A quote found only loosely is kept, and marked not exact.** A model's quote differing
  from the text only in case, spacing, or characters other than letters and digits — a
  hyphen a PDF's conversion dropped at a line end (`wellaerated` for `well-aerated`), a
  degree sign with no character — was not found, so its value was dropped. It is now
  found by its letters and digits, cited, and marked: the citation says *not exact*, the
  plan keeps whether each quote is exact, and the extracted record and the catalog keep
  the model's own words beside the text found. A quote whose words differ is still not
  found. The app marks such a source *not exact* and shows the model's words, so a
  reader can compare them with the text.
- **The quote beside its source.** The Record and the Catalog tab have a **Quote**
  column, and **Show in source** shows the quote above the text it is marked in.
- **A table cell a click on which shows its source is marked 🔍**: a **Source** on the
  Record or the Catalog tab, a **Mapped source** on the Routing tab. A source that cannot
  be shown, such as a quote not located, is not marked.
- **The stage colours of the run summary** are four steps of one blue, each clearing
  both the light and the dark theme: Extraction is a step lighter, to make room for
  External lookup.

### Removed

- **Fourteen tools no stage called**, left from when agents chose tools themselves:
  `get_context_overview`, `list_resources`, `get_context_schema`, `get_resource_info`,
  `get_sample_items`, `get_relationships`, `detect_temporal_columns`,
  `analyze_temporal_column`, `detect_spatial_columns`, `analyze_spatial_column`,
  `get_spatial_extent_from_tuple_column`, `get_field_types`, `get_field_statistics` and
  `get_missing_values`. The Tool explorer lists the eight that remain.
- **`tools_for`, `resolve_toolsets` and `survey_tools`**, and what only they read: the
  `toolset` and `available_when` arguments of `@context_tool`, `toolset_of`,
  `registered_toolsets` and `is_auto_fireable`.

### Upgrading

- `@context_tool` takes no `toolset`: drop it from a tool of your own.
- `pipelines.field_driven.run(lookups=True)` runs the external lookup after extraction;
  `pipelines.look_up(record)` and `metasource.external_lookup.look_up_record` run it on
  their own. A `FieldDrivenRun` holds the extraction's record as `extracted`, the
  lookups as `lookups`, and the final record as `record`.
- `metasource extract --out` names the extracted record, and `--record` the final one.

## Show a source where it is, grade each source on its own, and read the record plainly

*Pull request from `show-in-source`. Closes [#18](https://github.com/naliATsurf/metadata-from-sources-private/issues/18).*

### Added

- **Show in source.** A click on a **Source** on the Record or the Catalog tab, or a
  **Mapped source** on the Routing tab, opens it where it is, in a dialog over the page,
  so the reader keeps their tab and row. Every source a selected row's detail and
  *Corroboration, conflicts and alternatives* name is a button that does the same:
  - a quote: the document's text, scrolled to the quote, the quoted characters marked;
    a PDF's quote marked on its page, beside the text read from that page; any other
    page a step away, the text following it; and **Full screen** showing the page
    alone, across the window and sharper;
  - a column: its table, the column marked and pinned first, and what its values are;
  - a codebook row: the codebook around it, the row marked;
  - a calculation: what it computes, the table it ran on and the columns it was given.

  **Open in Data explorer** opens the whole file there — a PDF on the quote's page, a
  workbook on the sheet and the piece — and **Open in Tool explorer** a calculation's
  code. The Modules pages' claims, quotes and candidates are buttons too.
- **A source that cannot be shown says why**, rather than showing another place: the
  catalog is not in the result, its folder is not on this computer, no file of the run
  has its name, or the place is not in the file (characters past its end, a column or a
  codebook row it does not have). A file changed since the catalog was made is shown,
  and said to have changed; a quote whose characters no longer hold it says so.
- **Every result under a folder.** On the Result viewer, the **Folder** is shown as the
  computer writes its path, and **Result** lists every folder under it that holds a
  run's results, however deep. **Browse…** chooses the folder by walking the workspace,
  `data/`: its path a click per part, each subfolder with how many results are under it.
  A folder outside the list was typed in as a path.
- **Turn a PDF's pages with the arrow keys, and read one in full screen in the Data
  explorer.** **Previous** and **Next** beside the page chooser, on the left and right
  arrow keys, in the Data explorer and in Show in source. The Data explorer's **Page by
  page** has Show in source's **Full screen**: the page alone, in a dialog across the
  window, sharper, the page chooser kept.
- **Where a PDF's words are drawn.** The conversion records each word's box on its page
  as it joins lines into text, and `PdfText.boxes_of(start, end)` gives a box per line a
  span is on.

### Changed

- **A PDF's text keeps every section but its reference list.** A manuscript's
  introduction, discussion and conclusions were left out; they are read like the rest.
- **PDF pages are sharp.** A page is drawn at 300 dots per inch, 400 in full screen, and
  reaches the browser as drawn: Streamlit shrank every image it served to 1,460 pixels
  wide. An image's own fullscreen button is hidden; a page has its own **Full screen**.
- **The Record tab, a row per value a source gave**: whether it was chosen — the
  values not taken greyed — its value, its source type, its source as `source#location` read from the record's
  evidence, and its confidence; the field's status, whether it is required, and the
  reason on its first row. A selected row shows the field in full, and the gaps are
  collapsed below. It showed the record's keys as the file names them, a value a source
  offered as a count of entries, and no source a reader could open.
- **Each source is graded on its own.** Every candidate in a field plan carries its own
  `match`: a column by the catalog and the column matcher, a tool run by the tool
  matcher and the columns it is given, a sentence by its reader. A field's `match` is
  its leading source's. The Routing tab shows a source type and a match confidence on
  every row, where it showed one of each per field: a field mapped to a column, a
  calculation and a sentence said only "column".
- **Extraction weighs each source by its own grade.** A column found in several tables,
  or a tool's runs, take the weakest grade of their candidates. A tool and a column
  that disagree, which always shared one grade and so always ended in a conflict, are
  settled by assurance when their grades differ.
- **The bucket is gone.** A field's `bucket` was its leading candidate's type, stored
  beside the candidates. `FieldRouting.lead` and `FieldRouting.source_types()` say what
  it said; coverage counts the fields with a source of each type, `by_source_type`, and
  `metasource route` prints each field's source types.

### Upgrading

- `PdfText.kept_whole`, why no section was left out, is gone with the sections it was
  about.
- A field plan no longer has `bucket`, and `coverage()` reports `by_source_type` where it
  reported `by_bucket`; code reading either reads `FieldRouting.lead`,
  `source_types()` or `by_source_type` instead. A plan saved before still reads: its
  `bucket` is ignored, each sentence takes its passage reader's confidence, and every
  other candidate the field's grade.
- The note on routing is now `docs/development/notes/routing-sources.md`, *A field's sources*.

## Results in plain words, a Tool explorer, and extraction that stops on changed files

*Pull request from `readable-results`. Part of [#15](https://github.com/naliATsurf/metadata-from-sources-private/issues/15).*

### Added

- **A Tool explorer page**, between the Standard viewer and the Result viewer: each
  registered tool, those that answer a field first. What it computes, what it is given —
  the table, and each column a model picks for it, with what that column must hold — how
  it makes one value of several tables, what the model is shown, and the fields it
  answered in the Pipeline page's last run. **Source code** shows its registration and
  code, with the file and line.

- **The Result viewer opens a folder from your computer**: **Results from › Your
  computer** opens the computer's own folder dialog, and the folder's results are shown
  as a saved one's. A folder of several results offers each in a **Result** list, by its
  folder's name. Its files are read for the session only, never saved on the server,
  and stay while you move between pages; **Clear uploaded results** forgets them.

### Changed

- **Extraction stops on a file changed since the catalog was made**, naming it and
  saying to resolve and route again. The catalog records each input file's size and
  SHA-256 hash, a workbook's pieces by the workbook. A changed document used to drop its
  quotes one by one and leave a field *not stated*, as if the routing had been wrong;
  a changed table was read without a word. Quotes are no longer compared one by one:
  the passage reader's quotes are checked at routing, against the passage it read. A
  catalog saved before this has no fingerprints, and nothing is checked.
- **A claim not taken says whether it agrees with the one taken**, and one that agrees
  without corroborating it says why: its quote was not found, or it quotes the same text
  (a column's name in each table's header, say), which states the meaning once. Both
  views showed every such claim as differing. A catalog saved before this reads as
  before.
- **Every claim's source is written in full**, as `source#location`, on the Catalog tab
  and the Modules page, where a source that was the column's own table was cut to `…`.
- **A calculation is described to the model without its code's indentation.** The
  tool matcher keeps its answers under a hash of what it is shown, so each standard
  costs one model call again on its next run.
- **The Routing tab, a row per mapped source**: where extraction reads the field's
  value, as `source#location` — `growth#temp`, `readme#0-150`,
  `growth#get_temporal_extent(time_column=date)` — and for a document, each quote with
  the value stated there. The field's source type, kept apart from the source (a column,
  a calculation on the data, a document, or none), its match confidence and the
  rationale are on its first row. It showed the field plan's keys as the file names
  them, and a list in a cell as a count, "1 entry".
- **The Catalog tab, a row per column**: its description, unit and confidence, the type
  of source the description is from, and the source as `source#location` — a
  codebook's row, or the characters the sentence is at. A contested column is a row per
  description still claimed, each with its own source.
- **Corroboration, conflicts and alternatives**, collapsed under both tables: each
  column more than one source described, with every claim; each field with more than
  one source or one that does not fit.
- **Coverage and inputs are collapsed** under the Catalog's and the Routing's table:
  how many fields have a source, and what the file was made from.
- **View file**, on every result tab, opens the file as saved, titled with its name. A
  file that cannot be read as its stage's says so, and still opens.
- The module pages keep every part, under the names the files use, for looking inside.

## Read tables that are not CSV, leave disagreeing sources contested, and trim manuscripts

*Pull request from `read-tables-beyond-csv`. Part of [#13](https://github.com/naliATsurf/metadata-from-sources-private/issues/13).*

### Added

- **A text file of delimited columns is a table**, told from prose by its content rather
  than its extension: tab, comma, semicolon or pipe, and R's `write.table` style of
  single spaces and quoted text, with no heading over the row names. A `.tsv` file is a
  table too. A README, a licence or JSON saved as `.txt` stays a document.
- **A bundle whose tables are all text files resolves**, where it stopped at *No CSV
  found*. On a sample of deposits, four that could not be run now resolve, and a
  codebook R wrote as text describes 56 of its bundle's 66 columns without a model.
- **A table that is not UTF-8 is read** in the encoding it is in, as a document is.
- **A spreadsheet workbook is read** (`.xlsx`, `.xls`): each sheet split into regions,
  cells with empty rows or columns around them, each read as a table, a codebook or
  notes. A title above a table, a legend beside it, group labels and a row of units in
  its header, two tables side by side, and a README sheet are each read as what they
  are; a region that is not clearly a table is read as notes, never guessed into one,
  so its text is still searched and quoted. Cells are written as the sheet shows them,
  without a stored time's seconds or a number's binary noise.
- On a sample of deposits, all 19 with a workbook resolve without a model, where 17 had
  nothing to read; three are described in full by the legends beside their tables.
- **The Data explorer shows how each sheet was split**: its regions and what each was
  read as, each piece as the pipeline reads it, and the sheet as written with its
  regions coloured.
- The app offers a folder whose tables are text files or workbooks.
- **A column's conflicts and corroboration read at a glance** on the Catalog resolver
  page: each source's claim on a line, the value it gives highlighted — ✓ the claim
  taken, = a source that agrees, ≠ one that differs, ⚠ a conflict the column's values
  raise — where each description stood up to four times over, in the label, a quote,
  the conflict message and a table. In the table above, a long table name is cut in the
  middle, a citation does not repeat its column's table, and a codebook row's quote
  shows only the notes the row adds.
- **Docs**: a *Dataset files* guide, on which files a dataset
  may hold and how each is read, workbook regions and headers included; and in the
  readme, *What goes in*: the dataset files and the metadata standard format.
- **A claim arbiter** (`claim_arbiter`, run by `resolve --llm`) settles a column whose
  sources describe it differently, equally backed: it takes one claim, judges them the
  same, or declines. Only a claim still in contention may be taken — not one the
  column's values refute — and an unsure answer is not acted on. One call covers every
  such column of a bundle.

### Changed

- **A column's meaning is never chosen by the order its sources come in.** When the
  tier, the column's values and the quotes leave claims that differ, the column is
  *contested*: no description is taken, and every claim is kept, numbered by the meaning
  it states, for the arbiter or a reviewer. Before, the first source listed won, and a
  claim shown as differing may have been the better one. A majority does not settle it
  either, since one source may be copied into another. A contested column is marked ⚖ on
  the Catalog resolver page, its claims coloured by meaning; the column matcher is shown
  every meaning claimed.
- **Units a quote does not state say where they are from**: a reader that gives `g` for
  a sentence that never mentions grams is shown as `[g — from the column name, not the
  quote]`, or `[g — not in the quote]`, and in neither case graded `high`.
- **A column only its name describes can be matched at `medium`.** A `pH` or
  `temperature` column no codebook or document describes was graded `low` whatever the
  column matcher made of it, so a field it answered never reached high assurance and
  lost to any better-graded value. Chosen by the matcher, which weighs its name, units
  and values, it is now graded by the matcher's confidence up to `medium`; matched by a
  word search alone, or contested by its sources, it stays `low`.
- **A model's non-answer is no answer**: a description of "not explicitly described",
  or units of "null", is read as the reader omitting the column, not as a claim.
- **A manuscript's introduction, discussion and conclusions are left out of its text**,
  as its reference list already was: they say what other studies found and what this
  one means, and their numbers are other studies', which a model could take for this
  study's. Its title, authors, abstract, methods, results, captions and back matter
  (funding, data availability) are kept, and so is anything a first page prints among
  them in smaller type, such as the corresponding author's address. A section is found
  by its heading — bold, larger, in capitals, or a line that is nothing but a section's
  name — and runs past its subheadings and the tables placed in it; nothing is left out
  of a PDF with no methods or results heading. On a sample of 28 manuscripts, every one
  loses 13–48% of its text, so fewer and smaller model calls; the Data explorer lists
  what each leaves out.
- **Bold is read from the font names publishers' typesetting gives** (`AdvOT….B`,
  `AdvPTimesB`), which hid the headings of 12 of the sample manuscripts.
- **Five model calls at once by default** (`route.llm_workers`, `--llm-workers`), where
  it was one. Only the field router issues calls at once, and with many fields per
  call it rarely makes more than about a dozen.
- **Concurrent calls is a slider** in the app, applied as soon as it is let go, rather
  than a number box that waited for Enter.
- **A run's summary is drawn, not tabled**, on the Pipeline page and the Result viewer
  alike, in numbered bars: the time the run took and its model calls, each split by
  stage; its metadata fields by where each ended (filled, varies, conflict, invalid,
  not stated); and their assurance. Under them, the stages as linked cards, each saying
  what it came to. The Catalog resolver and Field router pages show their result table
  first, their tallies under it, and the Catalog and Routing tabs of a run's results
  show their table before the folder, files and standard it was made from.
  No count is shown twice, and none is told by colour alone. The Record tab no longer
  lists the coverage, which the summary draws, and the Result viewer no longer shows
  gaps, which its values table already marks, nor a note when no run file is beside a
  record.
- **A field that varies records its values.** A field whose sources give several values
  — a column holding two treatment levels — holds each of them once, as a list, with
  every source cited and the least-backed one's grade; they are in the metadata too,
  and the field counts as answered rather than as a gap. Coverage adds `varies` and
  `answered` to `filled`. A column with more distinct values than are read still records
  none, and stays a gap.
- **The Data explorer lists a PDF's headings**: each line read as one, what set it apart
  (bold, larger, capitals, or a section's name), and the section left out it starts or
  ends, beside the PDF's own outline where it has one; and, when nothing was left out,
  why.
- **A download is a folder per run**: **Download results** puts the files in a folder
  named after the dataset and the time the run finished
  (`<dataset>_results_2026-10-19_143205`), as the zip is, so two runs on one dataset
  unzip into two folders. The Result viewer opens a folder and shows its record, with no
  record to pick; a folder holding more than one shows the newest, and says so.
- **A run's tabs read Record, Catalog, Routing, Metadata**, the stages in the order they
  ran. The plan's tab is named by what it holds; its file is still `<dataset>_plan.json`.

### Upgrading

`uv sync`: openpyxl and xlrd are new dependencies. A workbook's pieces are written to
`.cache/workbooks`, which is safe to delete.

A catalog's `link_method` may now be `contested`; code that treats every value other
than `none` as resolved should use `ResolvedColumn.resolved`. A saved catalog still
loads. `resolve --llm` makes one more call when a column is contested; its model is
`llm.claim_arbiter`, else `llm.model`.

The field router now issues five calls at once. To issue them one at a time, as
before, set `llm_workers: 1` under `route:` in a settings profile, or pass
`--llm-workers 1`; an endpoint with a low rate limit may need it.

## Read PDF documents, and see what the pipeline reads

*Pull request from `read-pdf-documents`. Closes [#3](https://github.com/naliATsurf/metadata-from-sources-private/issues/3).*

### Added

- **A PDF in a bundle is a document**, read like a README: a manuscript, or a README or
  file description that comes only as a PDF. Its text is its own text layer, never a
  model's reading of it, so a quote is still checked against what the PDF says.
- **The text reads as the article does**: column by column, without running headers and
  footers, page and line numbers, rotated margin text or logo glyphs; a word hyphenated
  at a line end joined (its hyphen kept when the document writes the word with one
  elsewhere); a letter-spaced heading rejoined; lines joined into paragraphs.
- **The reference list is left out**, up to the next section journals print after it.
  The titles of other works in it match a search for almost anything. A PDF's
  description says what it leaves out.
- **A value quoted from a PDF cites its page** in the record, after the offsets:
  `paper#1520-1610 (page 4)`.
- **A PDF that is not read says why.** One with no text layer, a scan, is not read with
  OCR, and one beside a text file of the same name is passed over for it. `metasource
  resolve` prints each as *not read*, and the app's Data explorer lists them.
- On a real deposit whose README is a PDF, the catalog now resolves 30 of its 39 columns
  from it without a model, where it resolved none.
- **The Data explorer**, a page of the app: a dataset's files listed as the pipeline
  sorts them, each shown as the pipeline reads it, to check it is read right. A table
  as its rows, each column's type, missing and distinct values, and its first lines as
  written; a document as its text and passages; a PDF page by page, each page beside the
  text it was converted to. A file the pipeline does not read is listed with why.
- **The Standard viewer**, a page of the app: a standard's fields, each with its type,
  whether it is required and its description, and its file as written.
- **On the Pipeline page**: **Open in Data explorer** and **Open in Standard viewer**,
  under the dataset and the standard, open those pages on what is picked, and **Use in
  Pipeline** on each comes back with what is picked there.
- **Debug, on the Pipeline page**, beside **Use LLM**: the run's terminal, shown while it
  runs — each stage, and every model call as it is made, the prompt under the role that
  sent it, then the answer or the error. It stays under the results, and opens under a
  run that failed. A module page's output is shown the same way, while its command
  runs, where it appeared only once the command had ended. `--debug` names the role of
  each prompt too.
- **The app's pages are in a bar across the top**, each with an icon, **Modules** beside
  **Pipeline**. A page no longer opens with a title that repeats the bar's, the space
  above the content and the headings are smaller, and no page has a side panel of
  files any more: the Data explorer shows them. **Inspect in
  Modules** moved up beside **Extract metadata**, greyed out until a run has finished.

### Fixed

- **Starting a run clears the last run's results from the page**: its time and model
  calls, and its record, plan, catalog and metadata. They stayed, greyed, until the new
  run ended: the page was redrawn whole while a run was in flight, and Streamlit removes
  what is no longer drawn only when a page is drawn to its end. Now only the progress
  is redrawn, and the page is drawn to its end without them.
- **A model call that fails stops the run, and says what failed**: the role, its model
  and the error, as `metasource <command>: stopped, …` in the terminal and as the run's
  error in the app. Every role took a failed call as an abstention, so an endpoint that
  could not be reached gave a run that finished with nothing a model decided in it,
  looking like one where the models found nothing; only `--debug` showed the error. A
  garbled reply still abstains.
- **A text file that is not UTF-8 is read**, where it stopped the run with a
  `UnicodeDecodeError`: a README saved on Windows, with `°` as one byte, is read in
  Windows' encoding.

### Removed

- **A field's `prompt_hint`**, and `metasource standard --hints`. No stage used it: what a
  model is shown of a field is its description. A standard file that still has one reads
  as before, and the hint is ignored.

### Upgrading

`uv sync`: pdfplumber is a new dependency.

## Extraction, reviewed

*Pull request from `refine-extraction`. Closes [#10](https://github.com/naliATsurf/metadata-from-sources-private/issues/10).*

### Added

- **Downloads as JSON, YAML or CSV.** **Download as**, above a page's downloads, picks
  the format for all of them, and a page opened later starts on the same pick. A CSV
  holds the file's main table: a row per field of the metadata, the record or the plan,
  a row per column of the catalog, with a list or an object in a cell written as JSON.
- **The Field router page offers its plan** as a download.
- **The Pipeline page shows its results as the Result viewer shows them once
  downloaded**: a tab each for the record, the plan, the catalog and the metadata. The
  record shows every part but the evidence, as tables under the names the file uses,
  statuses and grades marked, an unsettled field's values listed — so the answer and
  the files it downloads as read the same. Its plain-words view (*What was found*, *What
  was not*) is removed.
- **The Pipeline page says how long a run took and how many model calls it made**, in
  all and per stage, beside what each stage came to. A run handed to the module pages
  gives each its own stage's calls rather than the run's total.
- **Concurrent calls on the Pipeline page**, beside *Use LLM* (formerly *Use a language
  model*): how many model calls the field router issues at once (`--llm-workers`), the
  same setting as in the panel.
- **Download results**, beside **Extract metadata** on the Pipeline page, its one
  download: a zip with the catalog, the field plan, the record and the metadata, each
  named after the dataset, in the picked format. As JSON, each is ready for the next
  command. With them, `<dataset>_run.json`: the run's model calls in all, and each
  stage's time, model calls and what it came to. A run stopped before reading values
  offers the catalog and the plan. It is
  greyed out until a run has finished, and while the next one runs — when **Extract
  metadata** is its **Stop** button.
- **A Result viewer page** shows a run's results saved earlier — the files in
  **Download results**, or the record `metasource extract` writes — as tables rather
  than JSON, a tab each: the record, and the plan, catalog and metadata saved beside it
  under the same dataset's name, below the record's headline — fields filled, gaps, and
  values of high assurance — and how the run went, from `<dataset>_run.json`: its time
  and model calls, in all and by stage. The record shows its parts under the names the
  file uses, `values` and `coverage`, all but the evidence and the gaps. Pick a
  folder — `data/sample_output` or any folder in it holding a record, or a path typed
  in — and a record in it, newest first. Statuses and grades carry the module tables'
  marks, and a field that settled on no value (`varies`, `conflict`) lists every value
  it was offered.
- **The catalog page shows a numeric column's `value_range`**, as the column matcher is
  shown it (`0.97 to 1.11`), among the columns that can be hidden.
- **An arbiter for values that disagree**, `extract --llm`. Code settles what it can
  first; the arbiter, a model, is shown every field still in conflict in one call, each
  value with the sentences, column or tool it came from, and answers which value is the
  field's, that they are the same written differently, or that the field holds several.
  A field that varies because one source holds a few values is only asked whether they
  are one. A low-confidence or malformed answer is not acted on, and a field it does not
  settle says why. Its model is `llm.arbiter`; its budgets are
  `thresholds.extract_arbiter_call_max_chars` and `extract_arbiter_variants_max`.
- **How long each stage took.** The Pipeline page's answer says it per stage, a module
  page says it for its own run, and a run handed to the module pages carries each
  stage's time with it. `FieldDrivenRun.seconds` holds them, by command.
- **`FieldPlan.save` and `FieldPlan.load`**, like the resolution's and the record's: a
  plan is written as YAML, or JSON for a `.json` path, and read back in either.
- **A record says who settled a field**: `settled_by` is `arbiter` when a model decided
  its disagreement. The Pipeline page marks those values, shows the reason and the other
  values offered, and says how many the arbiter settled.
- **`count_distinct_values`**, a tool the router can choose for a field asking how many
  sites, species or individuals: the number of different values in the column that
  identifies them. Routed to that column alone, such a field read the identifiers.
- **The sample deposit states fields in more than one passage.**
  `data/quickstart/dataset/article.md`, a summary of the accompanying article, states the
  title as the README does and a different licence; the README states the funding across
  two sentences. So one run shows two passages corroborating, two in conflict, and one
  value cited to two sentences.
- **A split view on the Modules page.** A switch beside the module picker puts two
  stages' last results side by side, the routing and the record read from it to start
  with; each pane picks its own stage and scrolls on its own, and the pane widths are
  adjustable. A record read from an earlier routing than the one beside it says so.

### Changed

- **A record's gaps are read in its values table.** Each field's value says whether the
  standard requires it (`required`), and the Pipeline, Extraction and Result viewer pages
  show it in the values table, beside the status. Their separate list of gaps is gone:
  it repeated the table — a required field left empty, or a status that did not settle,
  with its reason. The record file keeps `gaps`; its `coverage.gaps` is now their count
  rather than a second list of the same field names.
- **The documents are read for every field, not only the ones the data left.** With the
  passage reader on, a field a tool or column answers keeps the sentences that state it
  after its data source. A column is matched on its name and the catalog's description,
  which can be thin or wrong; what the documentation states is the check on that match.
  A sentence the reader located is graded by the reader's confidence, as a match is by
  the matcher's, rather than always `low`. The reader is asked about every field per
  passage, so a standard of more than `router_max_fields_per_call` fields takes more
  calls per passage.
- **The data and the documents that disagree are a conflict.** Code no longer settles
  them by grade: a grade says how far a value is backed, not which source is right about
  the field. The arbiter is asked, however many values the data holds, and may choose
  the documents' value over a column that answers another question. It is shown each
  source once with its values, a column's first few listed with how many more and their
  range, and may not single out one of several values a source holds: a sentence naming
  one treatment level does not make the other wrong. A value read in a passage is graded
  by its reader's confidence, not by the routing's. A passage giving a list for a field
  that takes one number or date states several values, as a column holding several does.
- **The routing's grade is its `match`**, and the record's `assurance` is the weaker of
  that and the value's `support`. The router called its grade `assurance` too, so a
  field read `high` on the router page and `medium` in the record with nothing to say
  why. `FieldRouting.match` replaces `FieldRouting.assurance`, the plan's coverage
  counts `by_match`, and the app and `route` show a `match` column. A plan saved before
  reads its old `assurance` as the match.
- **A value quoted as written is `high` support**, as a computed one is: the located
  sentence can be re-read from the file at its offsets, as a column can be recomputed.
  An interpreted value — "4 weeks" read as 28 days — stays `low`, since nothing checks
  the conversion.
- **A column's values no longer claim what it means.** Catalog resolution used to
  describe a column of dates as "date or time value" and a coordinate-like one as
  "geographic coordinate", at high and medium confidence. A kind is not a meaning — a
  date may be the collection date or the date of a quality check — so such a column is
  now unresolved unless a codebook, a glossary or the reader describes it, and the
  reader is asked about it. Its `value_label` still says its kind, for the column
  matcher, which now sees it as `value_label` rather than `value_prior`. A column the
  matcher picks with nothing describing it is graded `low` rather than `none`.
- **A sentence listing the values a column holds agrees with it.** A text field took a
  list the documents state as one value, its items joined, so a column holding two
  photoperiods and a sentence naming the same two made three values, and the arbiter
  kept all three. The list now states the values the data holds, when it holds every
  item; sources giving the same several values agree that the field varies, settled in
  code; and a space beside punctuation no longer makes two values (`16L: 8D` is
  `16L:8D`). The Result viewer lists an unsettled field's values once each.
- **The arbiter's *same* covers one thing named differently**: another spelling, an
  abbreviation, a synonym, a scientific and a common name. Asked about two names of one
  species, it had answered *several*.
- **The passage reader reads the value.** While routing, it gives the value a passage
  states along with the sentences it quotes, with the whole passage in view. The plan
  carries each passage's value, and extraction re-reads each quoted sentence from the
  file, checks it is still the one the router quoted, and grades the value `quoted` when
  it is in them as written, `interpreted` when it is not.
- **Values settle in code where they can.** Two values written differently — case,
  spacing, hyphens, a closing full stop, a list's order — are one value. A column
  matched in several tables, and a tool run once per table, are one source: a field
  holding many takes every table's values, and a field holding one varies when its
  tables differ, rather than being in conflict. A tool says how its per-table results
  make one value (`combine`): the union of column names, the earliest start and latest
  end, the joint bounding box.
- **A field left empty says why.** A document field is no longer recorded as "its
  routed source holds no value" when no model read it or the call failed. A passage
  stated without a value, a quote not in its passage as written, and a sentence the file
  no longer holds each say so.
- **A tool's value fills its field whatever the field's type.** A value is written the
  way its field takes it, losing nothing: a count as `"36"` for a text field, a date in
  ISO 8601, a list as its items, a dict as its keys and values, and a lone value as a
  list of one for a list field. A count no longer makes a text field `invalid`.
- **`get_temporal_extent` and `get_spatial_extent` return the value**, `{start, end}`
  and the bounding box, not a report around it, which left every field they answered
  `invalid`. Coordinates out of range raise instead of coming back with a warning.
- A tool that finds nothing (`None`) no longer fills a field with null.
- Without a model, a text field is no longer filled with the whole located sentence.
- **One vocabulary, the artifacts' own.** The module pages and the terminal output name
  every column and label as `catalog.json`, `plan.yaml` and `record.json` name it:
  `link_confidence`, `description` and `link_evidence` for the catalog; `candidates`,
  `judge_values`' `value`, `quotes` and `citations`, `judge_note`, `tool_arguments`
  and `mismatches` for the routing; `status`, `citation`, `reason` and `considered` for
  the record. The router's table gains the value the passage reader read. The Pipeline
  page shows its record as the Result viewer does, in the same names.
- **The app keeps a module's form** while another module is showing, so it still says
  what the result below it was run with; and a run in progress no longer flickers
  between a spinner and a tick.
- **Inspect this run in Modules opens the module forms on the run's inputs.** They
  opened on what they were last left at, so the catalog resolver could show another
  folder, and the field router another standard, beside results run on this one.
- **A file saved from the app is named after its dataset**: `<dataset>_record.json`,
  not `record.json`, on the Pipeline page and the module pages alike, so files from
  several datasets no longer overwrite one another. The bundle pickers lead with the
  folder's name (`<dataset> · data/…`): a long path was cut off before the part
  that tells bundles apart.
- A value read across two sentences cites both; a list is `quoted` when every item is in
  them.

### Removed

- The quote reader: the `quote_reader` role and its model settings (`llm.quote_reader`,
  `LLM_<FIELD>_QUOTE_READER`, `--quote-reader-*`), and
  `thresholds.extract_quote_call_max_chars`. `extract --llm` now runs the arbiter. In Python: `QuoteReader`, `LLMQuoteReader`,
  `VerbatimQuoteReader`, `Quotes`, `build_quote_reader`, and the `reader` and `quotes`
  arguments of `extract_fields`, `extract` and `run`.
- `metasource.router.METHOD_LABELS`: a resolution method is shown as the catalog names
  it, in the terminal and the app alike.
- A routing's `judge_quotes` and `citations`, which repeated its passages' quotes.
  `judge_values` holds each passage's value, quotes and citations, and
  `FieldRouting.quotes()` lists every quote with its citation.
- The record's `routing` (`MetadataRecord.routing`), a copy of the field plan it was
  extracted from. The plan is saved on its own, beside the record in **Download
  results**. A record saved with the copy still reads back, the copy passed over.

### Upgrading

A plan routed before this carries no values and is refused (`PlanWithoutValues`): route
it again with `route --llm`. A settings profile naming `llm.quote_reader` or
`thresholds.extract_quote_call_max_chars` is refused; remove those keys, and name the
arbiter's model as `llm.arbiter` if it should differ. `extract.llm` turns the arbiter on.
The profiles in `settings/` are updated.

## Log in to use the demo

*Pull request [#9](https://github.com/naliATsurf/metadata-from-sources-private/pull/9) from `access-control`, 2026-09-30. Closes [#6](https://github.com/naliATsurf/metadata-from-sources-private/issues/6).*

### Added

- **The demo and its documentation are behind a login.** Authentik runs beside the app
  in `docker-compose.yml`, and Caddy asks it about every request, so the app, its
  websocket and `/docs` need an account. The app's code does not change.
- **Anyone can ask for an account.** It is created inactive; the admins get an email
  naming the person, and activate the account in Authentik's admin page.
- **A password is reset by email**, and never activates an account waiting for
  approval. Logging out ends the session.
- **Logging out, registering and resetting a password end on the app**, not on
  Authentik's page of applications.
- **The app shows the logged-in user**, top right: initials in a coloured circle, the
  name, and a **Log out** link. Run without the login, as `make demo` runs it, the app
  is as before.
- **The setup is in the repository:** a blueprint, `authentik/blueprints/access-control.yaml`,
  and the admins' email, `authentik/templates/`.
- **The deployment guide is a section of its own**, `docs/deployment/`: setup,
  accounts (approving requests and managing users in Authentik), maintenance, and
  a test on your own machine.

### Removed

- The shared `/docs` password: `DOCS_USER` and `DOCS_PASSWORD_HASH` are no longer read.

### Upgrading

**Deploying:** the server's `.env` needs `AUTHENTIK_SECRET_KEY`, `AUTHENTIK_DB_PASSWORD`,
`AUTHENTIK_BOOTSTRAP_EMAIL` and `AUTHENTIK_BOOTSTRAP_PASSWORD`, and the
`AUTHENTIK_EMAIL__*` settings of the account that sends the emails
(`docs/deployment/setup.md`, *Create `.env`*). Authentik needs about 2 GB more memory.

## Extraction, settings profiles, and a model per LLM role

*Pull request [#8](https://github.com/naliATsurf/metadata-from-sources-private/pull/8) from `extraction`, 2026-09-25.*

### Added

- **Extraction.** `metasource extract` reads a routed plan into a record. Every value
  cites its evidence: a tool result, a column read, or a quoted sentence that can be
  re-read from the file. A value is graded by the weaker of its match (is this the right
  source?) and its support (computed, quoted or interpreted). What the evidence does not
  fill stays empty and is listed as a gap: `not_stated`, `varies`, `conflict`,
  `invalid`, and every required field without a value. A routing no model decided is
  refused. Which value is taken when sources disagree is an `Arbiter`, which a caller can
  replace (`examples/extract_with_your_own_arbiter.py`).
- **The app's landing page runs the pipeline:** a folder and a standard in, a record out,
  the stages shown as progress and the evidence one click away. The stage pages are under
  **Modules**, which gains an Extraction page. The settings panel is on the landing page.
- **A run can be stopped.** In the app, a Run button is a Stop button while its run is
  going. In Python, `metasource.cancel.cancel_on` lets a caller stop a run between two
  pieces of work.
- **Settings profiles.** Which model each role runs, each command's switches and budgets,
  and the thresholds go in `settings/<name>.yaml`, chosen with `--settings` or
  `METASOURCE_SETTINGS`. Every profile builds on `settings/default.yaml`. `thorough`,
  `economical` and `llm_all_stages` ship as examples, and `settings/template.yaml` lists
  every setting at its default. `.env` keeps only endpoints and keys.
- **A model per LLM role.** The six roles — prose reader, claim comparer, tool matcher,
  column matcher, passage reader, quote reader — are listed in `metasource/llm_roles.py`,
  and each has a model setting of its own: `llm.<role>` in a profile, `LLM_<FIELD>_<ROLE>`
  in the environment, `--<role>-model`, `--<role>-endpoint` and `--<role>-temperature` on
  the command that runs it, and a row in the app's settings panel.
- **`metasource standard`** lists the standards, or shows one's fields.
- **A sample deposit**, `data/quickstart/dataset`, with its standard,
  `data/standards/quickstart.yaml`. It shows every resolution tier, a conflict and a gap.
- **Command-line examples** in `examples/cli/`, chaining the commands. `route --out`
  names the plan's file.

### Changed

- **Any OpenAI-compatible endpoint.** Models are reached through one protocol. `.env`
  defines each endpoint under a name, and `llm.endpoint` picks one. There is no default
  endpoint and no default model: a run that needs one and has none stops and says so.
- **A standard is a file.** The library holds none. A standard in `data/standards` is
  passed by its name, any other by its path.
- **Each command's model switch is `--llm`**, and `--no-llm` turns it off.
- **Each command saves only its own output**, and every run writes under `data/`.

### Removed

- The provider settings and `--provider`.
- `examples/print_standard.py`, replaced by `metasource standard`.

### Upgrading

Old names are not read. A profile refuses a key it does not know, and lists the keys
there are.

| Was | Now |
|---|---|
| `LLM_PROVIDER`, `--provider`, `LLM_PROVIDER_<MODULE>`, and a provider's key and URL variables | `LLM_ENDPOINT_<NAME>_URL` and `LLM_ENDPOINT_<NAME>_KEY` in `.env`, picked by `llm.endpoint` in a profile or by `LLM_ENDPOINT` |
| `LLM_<FIELD>_CATALOG_RESOLVER` | `LLM_<FIELD>_PROSE_READER` and `LLM_<FIELD>_CLAIM_COMPARER` |
| `LLM_<FIELD>_CANDIDATE_JUDGE` | `LLM_<FIELD>_TOOL_MATCHER`, `LLM_<FIELD>_COLUMN_MATCHER` and `LLM_<FIELD>_PASSAGE_READER` |
| `--llm-reader` on `resolve`, `--llm-candidate-judge` on `route` | `--llm` |
| `--judge-workers`, `--no-judge-batch` | `--llm-workers`, `--no-llm-batch` |
| `--model`, `--temperature` | `--<role>-model`, `--<role>-temperature`, and `--<role>-endpoint` |
| a standard built into the library | a YAML file in `data/standards` |

`LLM_MODEL` and `THRESHOLD_<NAME>` are still read, and win over a profile.

**Deploying:** the server's `.env` needs `LLM_ENDPOINT_<NAME>_URL` and `_KEY` for the
endpoint `settings/default.yaml` names. Without them, a run with a model stops with *No
endpoint is named*.

## The field-driven path in a repository of its own

*Pull request [#1](https://github.com/naliATsurf/metadata-from-sources-private/pull/1) from `remove-legacy-path`, 2026-09-22.*

- The legacy half is removed: the orchestrator, the players and their topologies, the
  terminal UI, the `generate` command, and the step that compiled a routing for them.
  What remains is the field-driven path, `resolve` and `route`.
- The package and the command are `metasource`, at version 0.1.0.
- The metadata standards move out of the library into local YAML files.
- The documentation is reorganised, and served with the demo at `/docs` behind a
  password (`DOCS_USER`, `DOCS_PASSWORD_HASH`).
- `ruff` lints the library, `gitleaks` scans for credentials before each commit and in
  CI, and `.env.template` lists what `.env` holds.

Earlier history is that of the fork this repository started from,
`com3dian/metadata_agent`.
