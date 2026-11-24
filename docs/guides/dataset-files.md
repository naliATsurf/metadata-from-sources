# Dataset files

A dataset is a folder: its data tables, and the files that describe them. Nothing in it
has to be named or declared. Each file is read by its content, and given one of three
roles:

- a **data table**, whose columns the pipeline resolves;
- a **codebook**, a table that says what the columns mean: a column of the dataset's
  column names, beside their descriptions and units;
- a **document**, text that may answer a field: a README, a manuscript, notes.

This page says which files are read, and how. To see how a folder of your own was read,
open it in the app's **Data explorer** ([Demo app](demo.md)).

## What is read

| File | Read as |
|---|---|
| `.csv`, `.tsv` | a table |
| `.txt` | a table when its lines are delimited columns, else a document |
| `.xlsx`, `.xls` | each sheet split into the tables, codebooks and notes it holds |
| `.md`, `.txt` | a document |
| `.pdf` | a document: its text, without its reference list |

A table is a codebook rather than data when one of its columns lists the dataset's column
names. Other files — an R data file, a script, a JSON record — are listed by the Data
explorer as not used. Folders inside the dataset's folder are not read.

## Tables in text files

A `.txt` file is a table when its first lines split into the same number of columns on
one delimiter, tried in this order: tab, comma, semicolon, pipe. Text R writes with
`write.table` — single spaces between quoted text, and no heading over the row names —
is a table too. A semicolon table whose numbers have decimal commas stays a semicolon
table. Text aligned with runs of spaces, `Name: description` lines, a licence or a README
stays a document.

A file that is not UTF-8 is read in the encoding it is in: Windows' Western encoding,
then Latin-1. A `°` saved on Windows reads as `°`.

## Workbooks

A workbook is not one table. A sheet may hold a table under a title, a legend beside the
table, units in a row under its header, two tables side by side, or a README of prose.
So each sheet is split into **regions**, and each region is read as what it is.

### Regions

A region is a rectangle of cells with empty rows or empty columns around it. The sheet is
cut along every row that is empty across the whole sheet, then each piece along every
empty column, and so on until nothing more can be cut. A merged cell counts as filling
the whole area it covers.

```
   A      B      C        D   E      F
1  temp   mass   site         temp   Rearing temperature, in °C
2  20     1.5    north        mass   Body mass, in grams
3  25     1.7    south        site   Where the fish were caught
4  30     1.9    north
5
6  Measured in the second trial.
```

Column D is empty beside the data, and row 5 empty below it, so this sheet holds three
regions: **A1:C4**, **E1:F3** and **A6**.

### What a region is read as

**A table.** A region is a table when it has columns of numbers — or dates — with names
over them. Which columns hold numbers is judged from the first row that holds one: a
column is of numbers when four in five of its filled cells are. The rows above that
first row, at most four, are the header, and the header must put a word over at least one
column of numbers. A1:C4 is a table: `temp` and `mass` over numbers.

Within the header, a row is read by where it is:

| Header row | Read as |
|---|---|
| the fullest row | the column names |
| the top row, one cell, not merged or merged over every column | the table's label, which names it: `Fish` |
| above it, any other cell | a group label for the columns it is merged over |
| below it: text in brackets | units: `(g)`, `(mL/min)` |
| below it: other text | the rest of a name: `sand` over `type` is `sand type` |

```
1         Water ─────────────        ← a group label, merged over B:C
2  Temp   Temp        Oxygen         ← the names: the fullest row
3         (°C)        (mg/L)         ← units, in brackets
4  20     19.5        8.1            ← the first numbers: the data starts here
```

Two columns of one name are told apart by their group: `Temp` and `Temp (Water)`. The
labels and units are kept as a codebook of the table's columns, so the catalog reads
`Oxygen` as measured in `mg/L`, and cites the sheet for it. Where a legend in the same
workbook describes those columns, the units are added to the legend instead, so a
column's meaning and its units come from one entry.

**A codebook.** A region of two or three columns with no numbers is a codebook when its
first column lists the workbook's column names: at least three of them, or two that are
half of its entries. E1:F3
lists `temp`, `mass` and `site` beside what they mean, so it is the table's legend. A
heading of its own above the list (`metadata`, `Variable`) is not read as an entry.

**A table of words.** A region with no numbers is a table when its first row reads as
column names — short, distinct — over at least three rows, and every cell under it is
short: a list of species and their families, say.

**Notes.** Anything else: a title, a citation, a README, a line like `NA: not measured`.
A6 is notes. Notes are read as a document, so their text is still searched and quoted.

**A region is never guessed into a table.** Values with no names over them, numbers that
start further down than a header reaches, or text that is neither a legend nor a table of
words are notes.

### How the pieces are named and kept

Each table, codebook and sheet of notes is written once to a file of its own under
`.cache/workbooks`, never beside the workbook, and the pipeline reads it like any CSV or
text file. A piece is named after its workbook and sheet, `results [trial]`, with the
table's label or its cells when a sheet holds more than one: `results [trial] Fish`,
`results [trial] codebook`, `results [trial] notes`, and `results [trial] header` for
the labels and units a table's header states. These names are the resources a
catalog, a field plan and a record cite. The folder is safe to delete: a workbook is
split again when its pieces are not there.

Cells are written as the sheet shows them: a date without a midnight time; `12:12`, not
the time of day a sheet stored a photoperiod as; a number to 12 significant digits, not
the binary noise a file may store with it (`0.1349000000000018`).

### When a sheet is read wrongly

The rules rely on two habits: the parts of a sheet are kept apart by an empty row or
column, and names are put over numbers. A sheet that breaks them is read wrongly:

- a title or a note touching the table, with no empty row between;
- a note inside the table, or a row of totals under it, with no empty row between;
- a table turned on its side, its variables in rows;
- a header that is itself a number, a year: it reads as data;
- a meaning carried by colour, or by a comment on a cell.

Open the workbook in the Data explorer: **As written** colours each region over the
sheet — a table green, a codebook blue, notes orange — and **How it was read** says why.
Where a sheet is read wrongly, the fix is in the sheet: add the empty row or column
that keeps a note apart, or export the table to a CSV file and put it in the dataset's
folder.

## Documents

A Markdown or text file is read as it is. A PDF is read as the text of its own text
layer, never a model's reading of it: column by column, without running headers and
footers, page and line numbers, or its reference list, and a quote from it is cited with
its page. A scanned PDF has no text layer and is not read; the Data explorer says so.

Every other section of a manuscript is kept: the title and authors, the abstract, the
introduction, the methods, the results, the discussion and conclusions, the figure and
table captions, and the back matter — funding, data availability, author contributions.
The reference list runs from its heading to the next section journals print after it
(acknowledgements, funding, an appendix). A heading is a line set apart in bold, larger
or in capitals, or a line that is nothing but a section's name (`2. Materials and
methods`). The Data explorer lists what each PDF leaves out, with its pages.
