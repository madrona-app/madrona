# Moving from another system

How to bring a library's catalog, patrons, copies and loans from the system it
uses now. The steps are on **Library › Move from another system**, in the
order to do them:

1. [Records](#step-1-records), as MARC.
2. [Patrons](#step-2-patrons), as a CSV file.
3. [Copies](#step-3-copies), as a CSV file.
4. [Open loans](#step-4-open-loans), as a CSV file.
5. [Past loans](#step-5-past-loans), as a CSV file, if you want the statistics to
   reach back before the move.

The menu entry shows with `library.create`. Each step says what it takes.

- [How every step works](#how-every-step-works)
- [Before you start](#before-you-start)
- [The CSV files](#the-csv-files)
- [Loading in parts](#loading-in-parts)
- [Reloading safely](#reloading-safely)

## How every step works

- **Preview first.** Each file is previewed before anything changes. The
  preview says what loading it would do, and lists every line that is wrong,
  by line number.
- **All or nothing.** If any line is wrong, nothing is loaded. Put the lines
  right in the file and preview it again.
- **Counts to check.** Each preview counts what it would load. Set the counts
  beside the old system's own.
- **Loading again is safe.** Loading a file again leaves what is here already
  as it is. You can rehearse with part of an export, and finish a load that
  was cut short. See [Reloading safely](#reloading-safely).

## Before you start

1. Set up the **Shelving locations**, with the old system's codes. See
   [Shelving locations](cataloging.md#shelving-locations).
2. Set up the **Material and loan types**, with the old system's codes. See
   [Material and loan types](cataloging.md#material-and-loan-types).
3. Set up the **Patron categories**, with the old system's codes. See
   [Categories](patrons.md#categories-and-registration-periods).
4. Set up the circulation rules, loan policies and fine policies, since each
   open loan takes the policy the rules give. See
   [Circulation rules](circulation.md#circulation-rules-and-loan-policies).

## Step 1: Records

1. Export the catalog from the old system as MARC.
2. On **Move from another system**, follow **import the records**, or go to
   **Library › Catalog** and select **Import MARC**.
3. Import the file, up to 5,000 records and 30 MB at a time. See
   [Import MARC records](cataloging.md#import-marc-records).

Each record keeps the fields it came with. So the old system's record number
finds the record again when the copies load: its 001, else Koha's 999 $c,
else a 035.

Importing takes `library.create`.

## Step 2: Patrons

1. Export the patrons from the old system as CSV.
2. On **Move from another system**, follow **Load the patrons**.
3. Load the file, matched by card number. See
   [Load patrons from a CSV file](patrons.md#load-patrons-from-a-csv-file).

A file holds up to 20,000 patrons and 10 MB. A Koha patron file loads as it
is.

Loading patrons takes `library.patrons.edit`.

## Step 3: Copies

A CSV file of the old system's items, a line for each copy.

1. Under **3. Copies**, choose the file under **CSV file of copies**.
2. Select **Preview**.
3. Check the counts by location, by status, and by how each copy's record was
   found, and the problems.
4. Select **Load** with the number of copies.

A file holds up to 150,000 copies and 30 MB. Loading copies takes
`library.create`.

### Columns

| Column | What it takes |
| --- | --- |
| **Barcode** | Needed on every line. Matched whatever its case. |
| **Record** | This library's own record id. |
| **Record number** | The old system's number for the record: the number in the record's 001, else in a 999 $c, else in a 035 (the number after the "(code)"). |
| **ISBN** | 10 or 13 digits, either form. |
| **LCCN**, **OCLC number** | |
| **Location** | A shelving location's code, name or path ("Hillside Library, Reference"). |
| **Branch** | Which location is meant when several have that code or name: the one inside this branch. |
| **Call number**, **Copy number**, **Enumeration**, **Chronology** | |
| **Material type**, **Loan type** | By code or name. |
| **Status** | Available (the default), in processing, missing or lost. |
| **Withdrawn**, **Damaged**, **Not for loan**, **Restricted**, **Lost** | Yes or no, 1 or 0, or any number as Koha writes them, nonzero for yes. |
| **Replacement cost** | 0 is none. |
| **Added on**, **Last seen on** | YYYY-MM-DD, with a time or not. |
| **Condition** | A condition note. |

### How each copy finds its record

Each copy belongs to a record already in the library. It is found by the
first of **Record**, **Record number**, **ISBN**, **LCCN** and **OCLC number**
that the line has and that finds one record.

- An identifier that more than one record has can't say which: that line is
  a problem.
- An identifier that no record has goes on to the next one.
- A line that no record matches is a problem.

### Where each copy goes

- A copy goes into its record's holding at its location, or a new holding
  there, with the copy's call number.
- A copy with no location goes into the record's first holding, or a new one.
- A copy keeps a call number of its own only when it differs from its
  holding's.

### Statuses and flags

- A copy on loan in the old system loads as available. Step 4 lends it.
- Koha's lost column makes a copy lost, unless a status says otherwise.

## Step 4: Open loans

A CSV file of the loans still out.

1. Load the patrons and copies first.
2. Under **4. Open loans**, choose the file under **CSV file of loans**.
3. Select **Preview**.
4. Check the counts, including how many are overdue already and the loans by
   loan policy, and read the warnings.
5. Select **Load** with the number of loans.

A file holds up to 50,000 loans and 10 MB. Loading loans takes
`library.circulation.manage`.

### Columns

| Column | What it takes |
| --- | --- |
| **Card number** | The patron's. Matched whatever its case. |
| **Barcode** | The copy's. Matched whatever its case. |
| **Lent on** | YYYY-MM-DD, with a time or not. |
| **Due** | YYYY-MM-DD, with a time or not. A due date with no time is due at 23:59 that day, library time, as loans made here are. |
| **Renewals** | How often it was renewed (optional). |
| **Last renewed** | When it was last renewed (optional). |

### What a loan load does

- The copy must be on the shelf here, and becomes checked out.
- A copy already on loan here to the same patron is left alone.
- A copy on loan to someone else, or whose status says it can't be out
  (missing, lost), is a problem. So is a barcode that matches two copies
  differing only in case.
- The loan takes the policy the circulation rules give for that copy and
  patron, as a loan made at the desk does.
- Where the rules don't lend the copy to the patron (no rule covers it, the
  copy is withdrawn or for use in the library, or the policy lends nothing),
  the loan still loads, without a policy, and the preview warns why. Such a
  loan isn't fined or declared lost automatically.
- The patron's registration, blocks, charges and loan limits aren't checked:
  these loans exist already.
- A loan already overdue loads as it is. Notices, fines and declaring
  long-overdue loans lost then treat it as any loan.

## Step 5: Past loans

A CSV file of the loans that had already ended in the old system, so that the
circulation statistics and reports reach back before the move. This step is
optional.

1. Load the copies first.
2. Under **5. Past loans (if you want them)**, choose the file under **CSV
   file of past loans**.
3. Select **Preview**.
4. Check the counts by year lent and by category, and the rows skipped for
   copies not here.
5. Select **Load** with the number of past loans.

A file holds up to 200,000 past loans and 20 MB. Loading past loans takes
`library.circulation.manage`.

### Columns

| Column | What it takes |
| --- | --- |
| **Barcode** | Needed. Matched whatever its case. |
| **Lent on** | Needed. YYYY-MM-DD, with a time or not. A day alone is its first minute, in the library's time zone. |
| **Returned on** | Needed. On or after it was lent, and not after now. |
| **Due** | Optional. A day alone is due at 23:59. With none, it is due when it came back, so it counts as back on time. |
| **Card number** | Optional. See below. |
| **Category** | Optional. The patron category the loan counts under, by its name or code here. Without one, the category of the patron with the card number, if any. |
| **Renewals** | Optional. How many times it was renewed. |

### What a past-loan load does

- Past loans come in already anonymized: they are never given a patron. See
  [Privacy](privacy.md#loans-and-holds-that-stop-naming-the-patron).
- A past loan keeps what the statistics count: the copy, when it was lent,
  due and returned, how often it was renewed, the patron's category, and the
  borrower code.
- The card number is used only to work out the category and the borrower
  code, so the statistics count that patron once with their later loans. It
  isn't kept. A card no patron here has still loads, as a borrower of its
  own, and the preview warns.
- A category that isn't here is a problem: make it, or change the file.
- A copy that isn't here (withdrawn before the move, and not brought) is
  skipped. The preview counts and lists those rows.
- Copies are left as they are: their status and when they were last seen are
  today's, not the old system's.
- The same loan twice in the file is a problem.

## The CSV files

Every CSV file here follows the same rules:

- UTF-8 text, as spreadsheets save "CSV UTF-8", with or without a byte-order
  mark.
- A first line naming the columns, then a line for each row.
- Cells separated by commas, semicolons or tabs: whichever the first line has
  most of.
- Columns in any order. Column names are matched whatever their case, spaces,
  underscores, hyphens and points.
- Columns may use Madrona's names (as in the tables above) or those of a
  Koha export and other common ones. Columns neither knows are ignored, and
  the preview says which.
- Dates are YYYY-MM-DD, with a time of day or without.

### Koha exports

These load as they are:

| Step | Koha export | Some of the column names read |
| --- | --- | --- |
| Patrons | Patron import file | `cardnumber`, `surname`, `firstname`, `email`, `phone`, `categorycode`, `dateenrolled`, `dateexpiry`, `borrowernotes`, and the address parts |
| Copies | Items export | `barcode`, `biblionumber`, `homebranch`, `location`, `itemcallnumber`, `copynumber`, `enumchron`, `itype`, `notforloan`, `itemlost`, `withdrawn`, `damaged`, `replacementprice`, `dateaccessioned`, `datelastseen` |
| Open loans | Checkouts export | `cardnumber`, `barcode`, `issuedate`, `date_due`, `renewals`, `lastreneweddate` |
| Past loans | Old-issues export | `barcode`, `issuedate`, `returndate`, `date_due`, `cardnumber`, `categorycode`, `renewals` |

For patrons, Koha's address parts are put together into the address, and its
mobile number is used as the phone where there is no phone.

## Loading in parts

Copies, open loans and past loans are previewed whole, then loaded in parts:
5,000 rows at a time for copies and open loans, 20,000 for past loans. The
page does this for you, one part after another, and says "Loading part" and
which.

If a part can't be loaded, the page says which part, from which line, and
why. The parts before it are loaded. Load the file again to finish: what is
here already is left as it is.

Each part is all or nothing on its own: a part that fails loads none of its
rows.

## Reloading safely

Loading a file again never makes a second copy of anything:

| Step | Matched by | Loaded again |
| --- | --- | --- |
| Records | The same ISBN, LCCN or OCLC number as a record here, or a repeat in the file | Choose **Leave them out** under **Records the library may already have** to skip records that look like ones already here. A record with none of those numbers can't be told apart, so check the preview's count of possible duplicates before you import a file again. |
| Patrons | Card number, whatever its case | The same file again changes nothing. A changed file changes patrons by the cells filled in, or leaves them alone, as you choose. |
| Copies | Barcode, whatever its case | A barcode a copy here already has is left alone. |
| Open loans | Card number and barcode | A copy already on loan to the same patron is left alone. |
| Past loans | Barcode and the moment it was lent | A loan of the same copy lent at the same moment as one here already is skipped. |

Within one file:

- a card number on two lines of a patron file is refused;
- a barcode on two lines of a copy file is refused;
- the same past loan twice is a problem.

So you can load a small part of each export to rehearse, check it, and then
load the whole export over it.
