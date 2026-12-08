# Cataloging

How to describe the library's works and copies: records, holdings and copies,
the name and subject lists, shelving locations and types, MARC, copy
cataloging, brief records from the desk, batch edits, labels and covers.

Seeing the catalog takes `library.view`. Adding records takes
`library.create`, changing them `library.edit` and deleting them
`library.delete`. The **Cataloger** role has all four. See [Roles](README.md#roles).

- [Records, holdings and copies](#records-holdings-and-copies)
- [Names and subjects](#names-and-subjects)
- [Shelving locations](#shelving-locations)
- [Material and loan types](#material-and-loan-types)
- [Notes about the library's copies](#notes-about-the-librarys-copies)
- [MARC import and export](#marc-import-and-export)
- [Copy cataloging](#copy-cataloging)
- [Fast add at the desk and the To catalog list](#fast-add-at-the-desk-and-the-to-catalog-list)
- [Batch editing](#batch-editing)
- [Spine and barcode labels](#spine-and-barcode-labels)
- [Covers](#covers)

## Records, holdings and copies

A **record** describes a work. A **holding** says what the library has of it
at one shelving location. A **copy** (an item) is one piece on the shelf, with
its barcode. A record can have many holdings, and a holding many copies.

### Find a record

1. Go to **Library › Catalog**.
2. Type in **Search library records**: words in the title, names, subjects,
   publisher, series or notes, or an ISBN, LCCN, call number or item barcode.
3. Narrow it with **Record type**, **Year**, **Only records with a copy
   available**, or the **Filters** by language, subject, name and shelving
   location. The filter counts appear when the search index is running.
4. Change the order with **Sort by**: **Best match**, **Newest first**,
   **Oldest first** or **Recently added**.

If search results look out of date, staff with `library.edit` can use
**Rebuild search index**.

### Add a record by hand

1. On **Library › Catalog**, select **New library record**.
2. Fill in the sections. **Record type** and **Title** come first, under
   **Title and responsibility**.
3. Select **Create record**.

Once the record exists, each change is saved as you edit. The record's
sections are:

- **Holdings and items**, which comes first, **Holds**, **About the library’s copies** and
  **Covers and pages**.
- **Title and responsibility**: **Record type**, **Title**, **Subtitle**,
  **Statement of responsibility**.
- **Publication**: **Edition**, **Place of publication**, **Publisher**,
  **Date** (as it should be shown, such as "c1957"), **Earliest year** and
  **Latest year** (for sorting and searching).
- **Description**: **Extent**, **Language**, **Series**, **Format notes**
  (braille grade, print size, playback format).
- **Identifiers and classification**: **ISBN**, **ISSN**, **LC control number
  (LCCN)**, **OCLC number**, **Call number**.
- **Notes**.
- **Public catalog**: tick **Hide this record from the public catalog** to
  keep it off the public catalog and out of harvesting.
- **Names** and **Subjects**: see [Names and subjects](#names-and-subjects).
- **Change history**: who changed what, and when.

Without `library.edit`, the record reads as text.

### Add a holding

1. On the record, open **Holdings and items** and select **Add a holding**.
2. Choose the **Shelving location**, and give the **Local call number** if
   the copies here have one.
3. Optionally fill in **Holdings statement** (what is held, such as
   "v.1–12, 1956–1968"), **Shelving notes**, **Public note** and **Staff
   note**.
4. Tick **Hide this holding from the public catalog** if this holding and its
   copies shouldn't show. The record stays in the catalog.
5. Select **Add holding**.

### Add a copy

1. Under the holding, select **Add an item to** the holding.
2. Fill in:
   - **Barcode**: unique in the library. Leave it empty if the copy isn't
     barcoded yet.
   - **Copy number**, **Enumeration** (such as "v. 3") and **Chronology**
     (such as "1957").
   - **Shelved at**: only for a copy shelved apart from the rest of its
     holding.
   - **Call number**: leave it empty to use the holding's.
   - **Temporary location**: where the copy is for now, such as on display or
     at the bindery. Clear it when the copy is back.
   - **Material type**, **Loan type**, and **Loan type for now** (such as a
     reserve-shelf loan). Clear the loan type for now when it ends.
   - **Status**, **Condition note** and **Replacement cost (optional)**. The
     replacement cost is charged if a loan of the copy is declared lost and
     the fine policy charges replacement costs.
3. Select **Add item**.

A copy is where its holding is unless it says otherwise. Where it is now is
its temporary location, else where it is shelved. Its call number is its own,
else its holding's.

### Statuses and flags

You set four statuses by hand: **Available**, **In processing**, **Missing**
and **Lost**. Circulation sets the others (**Checked out**, **In use**,
**Paged**, **Awaiting pickup**, **In transit**) as it lends and requests
copies.

- While an open loan, hold or reading-room request holds a copy, the copy
  keeps the status they give it, and you can't withdraw it.
- A copy declared lost stays **Lost** until it is checked in at the desk,
  where its charges are settled. See [Lost copies](circulation.md#lost-copies).
- While an open reading-room request holds a copy, you can't delete the copy,
  its holding or its record.

**Flags** hold whatever the status is. Each has a date and a reason for staff:

- **Withdrawn**: no longer part of the collection. Kept with its history, but
  left out of the public catalog and harvesting.
- **Damaged**: needs attention. Shown to staff only.
- **Not for loan**: used in the library, never lent. The public catalog says
  "Library use only".
- **Restricted**: seen only with permission. The public catalog says
  "Restricted access".

Setting a flag dates it today unless you give a date. You can leave the date
unknown. Clearing a flag clears its date and reason.

### Delete a record

On the record, select **Delete record**. This takes `library.delete`. The
record, its holdings and items, and its name, subject and media links are
deleted. The name and subject headings and the media files themselves stay.

## Names and subjects

The library keeps its own name and subject lists (authority files). They are
not Collections' people or subjects.

### Names

1. Go to **Library › Names** and select **New name**.
2. Give the **Heading** in its authorized form, surname first for a person:
   "Okafor, Ada, 1950-".
3. Choose the **Type**: **Person**, **Organization**, **Meeting or
   conference** or **Family**.
4. Optionally add **Dates**, **Other forms of the name** (one a line;
   searching finds the name by any of them), **LC name authority ID** (such as
   n79005614), **VIAF ID** and **Notes**.
5. Select **Add name**.

### Subjects

1. Go to **Library › Subjects** and select **New subject**.
2. Give the **Heading** with its subdivisions, such as "Blind -- Education --
   History".
3. Choose the **Type** (**Topic**, **Place**, **Genre or form**, **Period**,
   **Name as subject**, **Title as subject**) and the **Vocabulary**
   (**LCSH**, **LCGFT**, **MeSH**, **FAST**, **Local** or **Other**).
4. Optionally give the **Authority ID** (such as sh85014897) and **Notes**.
5. Select **Add subject**.

### Put names and subjects on a record

1. On the record, open **Names** and select **Add a name**.
2. Find the heading, choose its **Role**, and add it. If it isn't in the
   list, use **Not in the list? Add a new name**.
3. Do the same under **Subjects** with **Add a subject**.

Roles include the people who made the work (**Author**, **Editor**,
**Translator**, **Narrator** and others) and people connected with the
library's own copy (**Former owner**, **Donor**, **Bookseller**, **Binder**
and others), so readers can search for them too.

You can't delete a name or subject while a record uses it. Remove it from the
records first.

## Shelving locations

Shelving locations are the library's own, nested inside one another: branch,
room, range. A location is shown with the ones it is in, such as "Hillside
Library, Reading Room, Range 3".

1. Go to **Library › Shelving locations** and select **New location**, or
   **Add inside** on the location the new one belongs in.
2. Give the **Name**, and a **Code** (a short form for labels, unique in the
   library).
3. Set **Order** (lower comes first among locations in the same place) and
   **Inside**.
4. Leave **In use** ticked so it is offered when shelving a holding or a copy.
5. Select **Add location**.

A location with holdings or copies, or with locations inside it, can't be
deleted. Move them first, or untick **In use**. **Show locations no longer in
use** lists those too.

Choosing a location in a search, a report, a batch edit or an inventory takes
in the locations inside it.

## Material and loan types

Two lists the library keeps for itself, on **Library › Material and loan
types**:

- **Material types** say what a copy is: book, braille volume, audio CD.
- **Loan types** say how it lends: standard loan, short loan, reading room
  only.

Each copy takes one of each, and may have a loan type for now. Circulation
rules match on both. See [Circulation rules](circulation.md#circulation-rules-and-loan-policies).

1. Select **New material type** or **New loan type**.
2. Give the **Name**, and optionally a **Code**, **Order** and
   **Description**.
3. Save it.

Names and codes are unique in the library, whatever their case. A type that a
copy or a circulation rule has can't be deleted; untick **In use** to stop it
being offered. Adding types takes `library.create`, changing them
`library.edit`, deleting them `library.delete`.

## Notes about the library's copies

Some notes are about the library's own copy, not the edition: where it came
from, who owned it, how it is bound, what marks it, and work done on it.

1. On the record, open **About the library’s copies** and select **Add a note
   about a copy**.
2. Choose the **Kind of note**:
   - **Provenance**: former owners, bookplates, inscriptions (MARC 561).
   - **Binding** (MARC 563).
   - **Copy identification**: marks that tell this copy from others (MARC
     562).
   - **Source of acquisition**: where the library got it, how, when and for
     how much (MARC 541). Staff only unless you say otherwise.
   - **Action**: conservation, reformatting, review (MARC 583). Staff only
     unless you say otherwise.
3. Choose what it is **About**: the library's copy of the record, one holding,
   or one item.
4. Write the **Note**, and optionally **Which part** (such as "Copy 2, v. 3"
   or "Front pastedown").
5. Tick or untick **Staff only**. A staff-only note is kept out of the public
   catalog, its search, and records sent to other catalogs.
6. Select **Add note**.

A note is public when it isn't staff only and what it is about is public. A
note about a hidden holding, or about an item in one, or about a withdrawn
item, stays hidden with it. Staff see every note.

Changing notes takes `library.edit`.

## MARC import and export

### Import MARC records

1. On **Library › Catalog**, select **Import MARC**.
2. Choose the **MARC file**: MARC 21 (.mrc, in UTF-8 or MARC-8) or MARCXML,
   up to 5,000 records and 30 MB.
3. Under **Records the library may already have**, choose **Leave them out**
   or **Import them anyway**.
4. Select **Preview import**. Nothing is created yet.
5. Read the preview: the records by type, the possible duplicates, **Records
   that could not be read**, **Location codes with no matching shelving
   location (kept in the holding's shelving notes)**, and **Warnings**.
6. Select **Import** with the number of records (such as **Import 120
   records**) to add them.

A possible duplicate has the same ISBN, LCCN or OCLC number as a record here,
or this library's own record number from an earlier export, or repeats one
earlier in the file.

What an import does:

- Names match the library's names by Library of Congress identifier, then by
  heading. Subjects match by vocabulary and identifier, then by heading. The
  rest are added to the lists.
- Holdings are shelved at the location whose code (852 $b) or name (852 $c)
  matches. A code that matches nothing is kept in the holding's shelving
  notes, and no location is made.
- An item whose barcode the library already uses is left out, with a warning.
- Notes about the copy (541, 561, 562, 563, 583) become notes about the
  library's copies, staff only where the field says so. A note whose $5 names
  another library is left out when the library has a MARC organization code;
  without one, it is kept and the import says so.

Importing takes `library.create`.

### Export MARC records

1. On **Library › Catalog**, search or filter for the records you want, or
   leave the search empty for all of them.
2. Select **Export as MARC**.
3. Choose the **Export format**: **MARCXML (.xml)** or **MARC 21 (.mrc)**.
4. Select **Export** with the number of matching records, or **Export all**
   with the number of records when nothing is filtered.

One export holds at most 10,000 records. A field you aren't allowed to see is
left out of the file. Exporting takes `library.view`.

### The library's MARC organization code

The **MARC organization code** in **Library › Settings** names the library in
the MARC it exports and in what harvesters collect: as the holder of each copy
and of the notes about its copies, as the owner of the record number, and as
the library that cataloged or changed the record. Use the library's code from
the MARC Code List for Organizations, or its ISIL. Leave it empty if the
library has none.

Changing the code changes every one of those records, so harvesters collect
them all again. Changing it takes `library.manage`.

## Copy cataloging

Find a book's record in another catalog by ISBN or LCCN, and copy it.

1. On **Library › Catalog**, select **Copy a record**.
2. Under **Find the book**, choose **By ISBN** or **By LCCN**, and type it.
   An ISBN is 10 or 13 digits, with or without hyphens.
3. Select **Search**. Each catalog the server searches shows its records in
   its own list, so a fast one doesn't wait for a slow one. By default these
   are the Library of Congress, then Open Library.
4. Check the record. Open **MARC record** under it to see every field.
5. Select **Add to the catalog**. The new record opens.
6. Add your holdings and items.

If the library may already have the book (the same ISBN, LCCN or OCLC
number), the page says "The library may already have this:" and links to it.
Select **Add it anyway** only if you mean to.

What is copied:

- Records from the Library of Congress are full MARC 21 records.
- Open Library's data isn't MARC, so a short record is made from it. Its
  author names are kept as uncontrolled names, and its subjects as
  uncontrolled index terms, not matched to the library's lists.
- The other library's holdings, items and local fields are left out.
- Every record offered carries the ISBN or LCCN you searched for.

Names and subjects in a copied record are matched to the library's own, as on
import. If the book isn't found, use **Catalog it by hand**.

If the page says copy cataloging is turned off on this server, no catalogs to
copy from are set up. Whoever runs Madrona can set them up.

Copy cataloging takes `library.create`.

## Fast add at the desk and the To catalog list

A copy sometimes turns up at the loan desk with a barcode no copy has: a
donation, a book processed but never cataloged, an interlibrary loan. Fast add
makes a brief record so the desk can lend it now.

### At the loan desk

1. On **Library › Loans**, scan the patron's card and the copy's barcode.
2. If no copy has the barcode, and you have `library.create`, the desk offers
   to add it quickly. Check that the barcode was read correctly, then select
   the button.
3. Give the **Title** as on the title page or cover. Optionally add the
   **Author**, **Kind**, **Call number**, **Shelving location**, **Material
   type** and **Loan type**.
4. Select **Add it and lend it**.

The record, its holding and the copy are made, and the copy is lent. If the
loan is refused, the copy stays added and the desk is told why. The record is
hidden from the public catalog and waits under **To catalog**.

### Finish a brief record

1. Go to **Library › To catalog**. Brief records are listed oldest first.
2. Open a record and complete it.
3. In the box **A brief record from the loan desk**, leave **Show it in the
   public catalog** ticked, or untick it to keep it hidden.
4. Select **Mark catalogued**.

Seeing the list takes `library.view`; marking a record catalogued takes
`library.edit`.

## Batch editing

Change many copies at once: their location, temporary location, types,
status and flags, or add a note to each.

1. Go to **Library › Batch edit**.
2. Under **Which copies**, choose:
   - **These barcodes**: scan or paste them into **Barcodes**, one a line; or
   - **By location, type or status**: **At location**, **Material type**,
     **From call number** and **To call number**, **With status**. A location
     takes in those inside it, and copies kept there for now.
3. Under **What to change**, set only what should change. Leave the rest at
   **Leave as it is**. You can change **Location** (or set it back to **As its
   holding**), **Temporary location**, **Material type**, **Loan type**,
   **Temporary loan type**, **Status**, and each flag (such as **Mark
   withdrawn** or **Back in the collection**, with a reason).
4. To add a note to each copy, tick **Add a note to each copy**, choose the
   **Kind of note**, write the **Note**, and choose whether it is **Staff only
   (kept from the public catalog)**.
5. Select **Preview**. It shows, copy by copy, what would change and what
   can't, and how many are already as asked.
6. Select **Apply**, and confirm.

The same rules apply as when you edit one copy: a copy on loan, on hold or
requested keeps its status, and a copy declared lost stays lost. Copies that
can't be changed are left as they are. Each change is recorded in the copy's
history. The page lists the first 500 copies; the counts are of all of them.

Batch editing takes `library.edit`.

## Spine and barcode labels

Print spine labels and barcode labels on sheets of labels, as a PDF.

1. Go to **Library › Labels**.
2. Under **What to print**, choose **Spine labels** or **Barcode labels**.
   - A spine label carries the call number broken into lines as spines are
     lettered. Tick **The shelving location's code above it** or **Volume,
     year and copy below the call number** to add those.
   - A barcode label carries the barcode, drawn and written, with the
     library's name, the call number and the title. Choose the **Barcode**
     type: **Code 128**, **Code 39** or **Codabar**.
3. Under **Which copies**, choose **These barcodes** (one a line; the labels
   come in this order) or **Copies added** in a period (**Added from**, **To**,
   and a **Shelving location** or **Anywhere**). Copies added come in shelf
   order, and withdrawn copies are left out.
4. Under **The sheet**, choose the **Label sheet**: Avery 5160, 5161 or 5167
   and alike on Letter paper, Avery L7160 or L7651 and alike on A4, or
   **Another sheet: measure it** and give its **Paper** and measurements in
   millimetres.
5. Set **Start at label** to use a sheet that is partly used, and **Labels a
   copy** (1 to 10).
6. To check the layout, tick **Draw each label's outline, to check the sheet
   on plain paper**, and print on plain paper first.
7. Select **Preview** to see what each label will say and how many sheets it
   takes.
8. Select **Download the labels (PDF)** and print it.

Printing labels changes nothing. It takes `library.view`.

## Covers

A record with an ISBN can get its cover from Open Library. The server fetches
the image once and keeps it with the record's media, published, so the staff
and public catalogs show it from the library's own storage. Only the ISBN is
sent. No reader's browser asks Open Library for anything.

### One record

1. On the record, open **Covers and pages**.
2. Select **Find a cover by ISBN**. The page says whether it found one.

You can also select **Link media to this record** to choose a cover, title
page or other image from the media library.

### Every record still without one

1. Go to **Library › Settings** and find **Covers**. It says how many records
   have a cover, how many have an ISBN, and how many are still to look up.
2. Select **Look up covers**. The work runs in the background. Come back later
   to see how far it has got.

Each run looks up at most 300 records, a few seconds apart. A record with no
cover to be found is asked about again after 90 days.

If the page says covers by ISBN are turned off on this server, add covers from
the media library instead.

Looking up covers takes `library.edit`.
