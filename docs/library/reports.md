# Reports

The library's ready-made reports and how to download them, choosing columns,
sorting and filters, moving periods, saved reports, circulation and
reading-room statistics, and inventories.

- [Ready-made reports](#ready-made-reports)
- [Run a report](#run-a-report)
- [Downloading as CSV, Excel, PDF or web page](#downloading-as-csv-excel-pdf-or-web-page)
- [Columns, sorting and filters](#columns-sorting-and-filters)
- [Moving periods](#moving-periods)
- [Saved reports](#saved-reports)
- [Circulation statistics](#circulation-statistics)
- [Reading-room statistics](#reading-room-statistics)
- [Inventory sessions](#inventory-sessions)

## Ready-made reports

**Library › Reports** lists the reports you may run. Reports about copies and
records take `library.view`. Reports about loans or patrons take
`library.circulation.view`.

| Report | What it shows | Options | Takes |
| --- | --- | --- | --- |
| **Overdue loans** | What is out past its due date now, who has it, how many days overdue, and what it would be fined if it came back now | Location; **Overdue at least (days, optional)** | `library.circulation.view` |
| **Patrons by category** | Patrons in each category: registrations current and ended, blocked now, new in the period, and who borrowed in it | Period | `library.circulation.view` |
| **Missing and lost copies** | Copies marked missing or lost, or damaged or withdrawn, in shelf order, with since when and why | Location; **Copies that are**: **Missing**, **Lost**, **Damaged**, **Withdrawn** | `library.view` |
| **Collection by location** | Records and copies at each location, and what the copies are doing now | Location | `library.view` |
| **Collection by type** | Copies by record type, material type and loan type, and what they are doing now | Location | `library.view` |
| **Copies added** | The copies added in a period | Period; location | `library.view` |
| **Circulation** | The circulation statistics for a period, a row a figure | Period | `library.circulation.view` |

Notes on what they count:

- A copy's location is its own, else its holding's. Choosing a location takes
  in the locations inside it.
- Days are the library's own, in its time zone.
- In **Overdue loans**, days overdue are calendar days since the due day.
  Nothing is owed until a fine is charged.
- In the collection reports, "Held or in use" means on the hold shelf,
  fetched for the reading room, in use there, or in transit. Withdrawn copies
  are counted in the copies, and not as available.
- **Collection by type** counts a copy's own loan type, not a loan type for
  now.
- In **Patrons by category**, borrowers are counted in the category they were
  in when they borrowed. A patron who borrowed in two categories counts in
  each.

The **circulation statistics**, **reading-room statistics** and **payments**
have pages of their own: see below, and [The Fines page](circulation.md#the-fines-page).

## Run a report

1. Go to **Library › Reports** and choose a report.
2. Set its options: the **Period** (and **From** and **To** if you choose the
   dates), the **Location** (or **All locations**), and the others the report
   takes.
3. Select **Show the report**.

The screen shows the first 500 rows, and says how many there are. Downloads
have every row, up to 50,000.

## Downloading as CSV, Excel, PDF or web page

Next to **Show the report**, under **or download it as**, select:

- **CSV**: UTF-8, for spreadsheets, with the header row even when there are
  no rows. A cell a spreadsheet would take for a formula is written with a
  `'` in front.
- **Excel**: the table on its own sheet, its header bold, frozen and
  filtered, and a second sheet saying what the report is.
- **PDF**: landscape, with the title, what the table is and its note, then
  the table across as many pages as it takes, its header on each page.
- **Web page**: an accessible web page with every row.

A download holds what the screen shows, with your columns, sorting and
filters, and every row.

A report whose rows name patrons (such as **Overdue loans**) shows them only
when the patron's name or card number is among its columns. Only then is the
report logged as showing patrons, and its download logged as patron data
downloaded. See [Privacy](privacy.md#the-sharing-and-disclosure-log).

## Columns, sorting and filters

Once a report is shown:

1. Select **Choose columns, sorting and filters**.
2. Under **Columns, first to last**, choose which columns to show and move
   them up or down. With none chosen, you get all of them in the report's
   order.
3. Under **Sort by**, choose a column, or **The report's own order**. Choose
   the **Direction**: **Smallest, earliest or A first** or **Largest, latest
   or Z first**.
4. Under **Only rows where**, select **Add a filter**, and choose the
   **Column**, the **Test** (**contains**, **is**, **is at least** or **is at
   most**) and the **Value**.
5. Select **Show the report** again to see the result.

- A filter can use a column that isn't shown.
- A row must meet every filter. A report takes up to 10 filters.
- Numbers sort and compare as numbers, amounts too, whatever their currency
  sign. Days (YYYY-MM-DD) go in order. Words are compared whatever their case.
  Empty cells go last either way.
- **contains** finds words anywhere in the cell; **is** matches the whole
  cell.

Example: to see Ada Okafor's overdue loans only, run **Overdue loans**, add a
filter where **Card number** **is** her card number, and show it again.

## Moving periods

A report that takes a period offers:

- **This month**, **Last month**, **This year**, **Last year**, **The last 30
  days**, **The last 12 months**, which are worked out on the library's day
  each time the report runs;
- **Choose the dates**, which keeps the dates you give.

A saved report with a moving period covers a new period each time you run it:
**Last month**, saved in March, runs for February in March and for March in
April.

## Saved reports

Save a report with its options, columns, sorting and filters, under a name, to
run again whenever you want.

1. Run the report as you want it.
2. Select **Save this report**.
3. Give the **Name of the saved report**, and select **Save**.

Saved reports are listed under **Saved**, above the ready-made ones. On a
saved report:

- **Save the changes** keeps changes to its options or view.
- **Save as a new report** keeps them under a new name, and leaves this one as
  it was.
- **Delete this saved report** deletes it for everyone. The ready-made report
  stays.

Saved reports are the library's, for everyone who may run them. Seeing,
running, saving, changing and deleting one takes what its report takes. Each
says who last saved it.

## Circulation statistics

What was lent, renewed and returned in a period.

1. Go to **Library › Loans** and select **Statistics**.
2. Choose the **Period**: **This month**, **Last month**, **This year**,
   **Last year**, or **Choose dates** and give **From** and **To**.

Days run midnight to midnight, in the library's time zone. The page shows:

- **Circulation**: loans and renewals together.
- **Loans**: copies lent in the period, renewals left out.
- **Renewals**: at the desk, at a self-check machine, or by the patron in the
  public catalog. Renewals are counted from when Madrona began recording each
  one; earlier renewals aren't in these figures.
- **Returns**, and how many came back after their due date. A loan declared
  lost isn't a return: those **Declared lost** (by staff, or automatically)
  and lost copies found are counted apart.
- **Active borrowers**: each patron who borrowed or renewed, once.
- **Holds placed**, and those filled, cancelled or expired.
- **New registrations**: patrons whose registration started in the period.

Loans, renewals and borrowers are broken down **By month**, **By where** (the
desk, each self-check machine, the catalog), **By record type**, **By
material type**, **By loan type**, **By shelving location** (where the copy is
shelved now) and **By patron category** (the patron's category when they
borrowed). **Most borrowed** lists the ten titles lent most often.

Borrowers are still counted, each once, after loans stop naming them. A
patron with a fined loan, or a loan made for another organization, may count
more than once. See [The borrower code](privacy.md#the-borrower-code-used-by-the-statistics).

Past loans loaded from another system are counted too: see
[Moving from another system](moving-from-another-system.md#step-5-past-loans).

**Download as CSV** writes it all as one table, a row a figure: section,
group, measure, value. The **Circulation** report on the Reports page gives
the same figures.

The statistics take `library.circulation.view`.

## Reading-room statistics

What the reading room was used for in a period, counted from the sign-in
register and the hand-outs of requested copies.

1. Go to **Library › Reading room** and select **Statistics**.
2. Choose the **Period**, as for circulation statistics.

Days run midnight to midnight, in the library's time zone. The page shows:

- **User days**: each patron once on each day they signed in or were handed
  something, however often they came and went.
- **User hours**: the time from signing in to signing out, within the day the
  visit began. Someone still signed in is a user day, but not in the hours.
- **Checkouts**: every hand-out. A copy handed out again after lunch counts
  twice.
- **Usage hours**: the time from each hand-out to its return. A copy still
  out is a checkout, but not in the hours.
- **Unique users**: each patron once in the period, split into internal and
  external by their category's **Its patrons belong to the library or its
  parent organization** setting, and by category. The category is the
  patron's current one.
- **Registered users**: patrons whose registration covers any of the period,
  leaving out those blocked for all of it; with new registrations, and
  returning users (who registered before the period began).
- **Requests placed**, and those finished and cancelled.

They are broken down **By month**, **By patron category** and **Checkouts by
location**, with the **Most used** records.

A deleted patron is no longer known: each of their past requests and visits
counts as its own user.

The statistics take `library.circulation.view`.

## Inventory sessions

An inventory (stocktaking) scans what is on the shelves of a location, and
finds what should be there and isn't, what is shelved in the wrong place or
out of order, and what was never checked in.

### Start an inventory

1. Go to **Library › Inventory** and find **Start an inventory**.
2. Give it a **Name**, such as "Reading Room, spring".
3. Choose the **Shelving location**. The inventory covers every location
   inside it too.
4. To take part of the location, give **From call number** and **To call
   number**, in shelf order. The last includes everything filed under it: to
   QA76 takes in QA76.73.
5. Optionally add **Notes**, and select **Start the inventory**.

### Scan the shelves

1. On the inventory's page, scan each copy's barcode into **Barcode**, along
   the shelf, in order. A scanner types the barcode and presses Enter; or
   select **Scan**.
2. Or select **Load a file of barcodes** for a handheld scanner's file, one
   barcode a line.

Each scan says at once what the copy is doing:

- **On the shelf**: as it should be.
- **On loan: take it to the desk to check it in**: it was never checked in.
- **Not expected on the shelf**: its status puts it elsewhere: paged, in use,
  on the hold shelf, in transit or in processing.
- **Was missing: available again**: it is made available.
- **Declared lost: take it to the desk**: checking it in there settles its
  charges.
- **Withdrawn**: withdrawn from the collection, but still on the shelf.
- **No copy has this barcode**.
- **Scanned already** in this inventory.

A scan also says when a copy is shelved elsewhere, and where it belongs, and
when it is out of shelf order: its call number files before the copy scanned
just before it. Every copy scanned counts as seen.

### The lists

Below the scans, the inventory lists:

- **Not seen**: copies that belong here and are on the shelf by their status,
  but weren't scanned, or handled at the desk, since the inventory began.
- **Shelved elsewhere**: take each where it belongs.
- **Out of shelf order**: reshelve in call number order.
- **On loan**: check them in at the desk.
- **Not expected on the shelf**.
- **Was missing, now found**.
- **Declared lost**: take them back at the desk.
- **Withdrawn**.
- **Unknown barcodes**.

Each list shows its first 500 rows. **Download every list (CSV)** gives every
row of every list in one file.

### Mark copies missing

While the inventory is open:

1. In **Not seen**, tick the copies, and select **Mark missing**.
2. Confirm.

A copy found later is made available again when it is scanned or checked in.

### Close or delete an inventory

- **Close the inventory**: nothing more can be scanned or marked missing. Its
  lists stay.
- **Delete**: only for an inventory that marked nothing missing. Its scans go
  with it. One that marked copies missing can't be deleted, so what it did
  stays on record: close it instead.

Seeing inventories takes `library.view`. Starting one, scanning, marking
missing and closing take `library.edit`. Deleting one takes `library.delete`.
