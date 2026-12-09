# Patrons

How to register the people who use the library, and keep their records:
categories and registration periods, blocks, PINs, loading patrons from a
file, consent to share their data, and the patron record.

Patrons are personal data. Seeing them takes `library.patrons.view`;
registering and changing them takes `library.patrons.edit`; deleting them
takes `library.patrons.delete`. Cataloging permissions don't give any of
these. Each time you are shown a patron's details, it is logged: see
[Privacy](privacy.md#the-log-of-who-saw-patrons-details).

- [Find a patron](#find-a-patron)
- [Register a patron](#register-a-patron)
- [Categories and registration periods](#categories-and-registration-periods)
- [Blocks](#blocks)
- [PINs](#pins)
- [Load patrons from a CSV file](#load-patrons-from-a-csv-file)
- [Download patrons](#download-patrons)
- [Consent and sharing patron data with other organizations](#consent-and-sharing-patron-data-with-other-organizations)
- [The patron record](#the-patron-record)
- [Delete a patron](#delete-a-patron)

## Find a patron

1. Go to **Library › Patrons**.
2. Type in **Search patrons**: a name in either order, part of a card number,
   or an email address.
3. Narrow the list with **Category**, or **Status**: **Registration
   current**, **Registration ended** or **Blocked**.

The list shows enough to find someone, not their address. Open a patron to
see the rest.

## Register a patron

1. On **Library › Patrons**, select **Register patron**.
2. Under **Who they are**, give the **Family name** (needed), **Given names**
   and **Card number**. A card number is unique in the library, whatever its
   case.
3. Under **How to reach them**, give their **Email**, **Phone** and
   **Address**. The email is where notices and catalog sign-in links go.
4. Under **Their research**, optionally give their **Affiliation** and
   **Research topic**.
5. Under **Registration**, choose the **Category**, and check **Registered
   on** and **Registration ends**. Fill in **Identity checked on** (the day
   you saw proof of who they are; the document itself isn't kept) and
   **Agreed to the rules on**, if you record them.
6. Optionally add **Staff notes**. They are never shown to the patron.
7. Select **Register patron**.

Example: Ada Okafor joins Hillside Library as a visiting researcher. You type
her name and card number, choose the category "Visiting researcher", and the
end date fills itself in from the category's registration period.

### Registration dates

- A registration runs from **Registered on** to **Registration ends**. With no
  end date, it doesn't end.
- It has ended once its end date is before today. On its last day it is still
  current.
- In a category with a registration period, a new registration ends that many
  months after it starts, unless you set the end date yourself.
- Dates are the library's own, in its time zone.

### Renew a registration

On the patron's record, under **Registration**, select **Renew for** the
category's period (such as **Renew for 1 year**). Renewing adds the period to
the end date, or to today if the end date has passed.

A patron whose registration has ended can't borrow, renew, place holds or
reading-room requests, or sign in to the reading room. They can always return
what they have.

## Categories and registration periods

Patron categories are the library's own kinds of patron: visiting researcher,
staff, student, reader by post. Circulation rules can match on them.

1. On **Library › Patrons**, select **Patron categories**.
2. Select **New patron category**.
3. Give the **Name**, and optionally a **Code**, **Order** and
   **Description**.
4. Set **Registration lasts (months)**: a new registration ends this many
   months after it starts, and renewing adds it again. Leave it empty for
   registrations that don't end. A change applies from now on; end dates
   already set don't move.
5. Tick **Its patrons belong to the library or its parent organization** for
   staff, students or members. Reading-room statistics count them as internal
   users, and everyone else as external.
6. Set **Holds at once**: how many holds its patrons may have open at once.
   Leave it empty for no limit.
7. Save it.

Names and codes are unique in the library, whatever their case. A category
that patrons or circulation rules have can't be deleted; untick **In use** to
stop it being offered. **Show categories no longer in use** lists those too.

Keeping categories takes `library.patrons.edit`.

## Blocks

A block stops a patron while it is in force: from its first day to its last,
or until it is lifted.

### What a block stops

While a block is in force, the patron can't:

- borrow or renew;
- place holds;
- place reading-room requests, or be handed anything in the reading room;
- sign in to the reading room.

They can always return what they have. The same applies at self-check
machines and in the public catalog.

### Block a patron

1. On the patron's record, open **Blocks** and select **Block patron**.
2. Give the **Reason**. It is for staff only.
3. Optionally give a **Message to the patron**: what they are told. The desk
   sees it when the block stops something, and the patron sees it in the
   public catalog.
4. Set the **First day**, and the **Last day** if there is one. Leave the last
   day empty for a block that lasts until it is lifted.
5. Save it.

### Lift, call off or delete a block

- **Lift**: ends a block now. It stays on the patron's record as lifted. You
  can say why.
- **Call off**: for a block that hasn't started yet. It won't start, and stays
  on the record as lifted.
- **Change**: changes its reason, message or days.
- **Delete**: for a block put on by mistake.

Blocks show as **In force**, **To come**, **Ended** or **Lifted**.

### Blocks from self-check machines

A self-check machine that may lend can block a patron when it keeps or
refuses their card. The block's reason names the machine, and its message
asks the patron to see the library staff about their card. Lift it when
you've seen them. See [Self-check](self-check.md).

Seeing blocks takes `library.patrons.view`; adding, changing, lifting and
deleting them takes `library.patrons.edit`.

## PINs

A PIN is what a patron types with their card number to sign in to the public
catalog, where the library allows it, and at self-check machines that ask for
one. The patron chooses it. Staff never see it.

### Set or change a PIN

1. On the patron's record, open **PIN** and select **Set a PIN** (or **Change
   PIN**).
2. Let the patron type it in **New PIN** and **The PIN again**: 4 to 32
   letters, digits or punctuation, with no spaces, accented letters or `|`.
3. Select **Save PIN**.

### Remove or unlock a PIN

- **Remove PIN**: the patron has no PIN until a new one is set.
- **Unlock PIN**: five wrong PINs in a row, wherever they were typed, lock
  the PIN for 15 minutes. While it is locked, even the right PIN is refused.
  Unlocking starts the count again. The **PIN** section says when a PIN is
  locked.

Setting or removing a PIN signs the patron out of the online catalog.

Where the library lets patrons sign in to the catalog with a PIN, a patron
signed in there can choose their own. See [Patron accounts](public-catalog.md#patron-accounts).

Setting, removing and unlocking PINs takes `library.patrons.edit`.

## Load patrons from a CSV file

Register many patrons at once, or change those already registered: a library
moving from another system, or a school loading its students each term.

1. On **Library › Patrons**, select **Load from a file**.
2. Save the file from your spreadsheet as "CSV UTF-8": a first line naming the
   columns, then a line for each patron. Cells can be separated by commas,
   semicolons or tabs. One file holds up to 20,000 patrons and 10 MB.
3. Choose it under **CSV file**.
4. Under **Patrons already registered with the same card number**, choose
   **Change them by the cells filled in (empty cells leave them as they are)**
   or **Leave them as they are**.
5. Select **Preview**. It says how many patrons it would register, change, or
   leave as they are, and lists every line that is wrong.
6. If there are problems, put them right in the file and preview it again. If
   any line is wrong, nothing is loaded.
7. Select **Load** with the number of patrons.

### Columns

Columns are named in the first line, in any order, whatever their case:

| Column | Notes |
| --- | --- |
| **Card number** | Needed on every line. Patrons are matched by it, whatever its case. |
| **Family name** | Needed for a new patron. |
| **Given names**, **Email**, **Phone**, **Address**, **Affiliation**, **Research topic** | |
| **Category** | The patron category's code or name. |
| **Registered on**, **Expires on**, **Identity checked on**, **Rules accepted on** | Dates as YYYY-MM-DD. |
| **Notes** | Staff notes. |

A patron file from Koha loads as it is: Koha's address parts are put together
into the address, and its mobile number is used as the phone where there is
no phone. A file downloaded from the **Patrons** page loads too. Other columns
are ignored, and the preview says which.

### What a load does

- A card number no patron has registers a new patron, as at the desk: from
  the day given, or today, until the end date given, or for as long as the
  category says.
- A card number a patron has changes that patron by the cells filled in, or
  leaves them alone, as you chose.
- A card number on two lines is refused.
- Each line is checked as the patron form checks it: lengths, the email
  address, dates, a registration that doesn't end before it starts, and the
  category.
- Loading the same file again changes nothing.
- A new email address signs the patron out of the public catalog.

Loading patrons takes `library.patrons.edit`.

## Download patrons

1. On **Library › Patrons**, search or filter for the patrons you want, or
   leave the list unfiltered.
2. Select **Download these as CSV** for the matching patrons, or **Download as
   CSV** for every patron.

The file has every detail, in the columns the loader reads. A cell a
spreadsheet would take for a formula is written with a `'` in front, which
the loader takes off again. Each download is logged as patron data
downloaded for the library's own use: see [The sharing and disclosure log](privacy.md#the-sharing-and-disclosure-log).

Downloading patrons takes `library.patrons.edit`, not only
`library.patrons.view`.

## Consent and sharing patron data with other organizations

A library may give patron data to another organization: an interlibrary loan
system checking its patrons over SIP2, a consortium, a service that posts its
notices. Patron data goes to an organization only for the patrons who agreed,
and each time is logged.

### List the organizations

1. Go to **Library › Sharing patron data**.
2. Under **Organizations**, select **Add an organization**.
3. Give the **Organization**, **Who answers for it there (optional)**, and
   **What it gets patron data for**, in the words patrons are told when asked
   to agree, such as "To check your card when you borrow through interlibrary
   loan".
4. Save it.

For each organization you can then:

- **Who agrees (CSV)**: download a file of the patrons who agreed to it. It
  holds only them, and is logged once for each patron in it. This takes
  `library.patrons.edit`.
- **Change** its details.
- **Take out of use**: nothing goes to it, whatever patrons agreed. **Put back
  in use** undoes it.
- **Remove** it, only if no patron has agreed to it and nothing has gone to
  it.

Changing the list takes `library.circulation.manage`.

### Record a patron's consent

1. On the patron's record, open **Sharing their data**.
2. Beside the organization, select **Record their agreement**.
3. Choose **How they agreed**: **At the desk**, **On a signed form**, **By
   email** or **By telephone**.
4. Optionally add a **Note**, such as where the signed form is kept.
5. Select **Record consent**.

### Withdraw consent

1. Beside the organization, select **Withdraw**.
2. Choose **How they withdrew**, and select **Withdraw consent**.

A withdrawn consent is kept, and agreeing again makes a new one, so the
record says what was agreed when. **Consents withdrawn** lists the earlier
ones. **What of their data went where** lists what of the patron's data went
to each organization.

### Where data goes

- A self-check (SIP2) account another organization runs is told nothing about
  a patron who hasn't agreed to that organization, not even that their card
  is valid. It is answered as for an unknown card. See [Accounts run by
  another organization](self-check.md#accounts-run-by-another-organization).
- A file for an organization holds only the patrons who agreed to it.

Recording and withdrawing consent takes `library.patrons.edit`.

## The patron record

A patron's record is a workspace, saved as you edit it. At its top, with
`library.circulation.view`, it says how they stand: how much they have on
loan and overdue, what they owe, what they can collect, and why they can't
borrow if they can't. **Check out or renew loans** opens the loan desk for
them, and **Renew registration** renews one that has ended. Its sections:

**Circulation** (with `library.circulation.view`; **Blocks** without it too)

- **On loan**: their loans, due soonest first.
- **Holds**: copies on the hold shelf for them, then their place in each
  queue, with **Place a hold for this patron**.
- **Fines and charges**: what they owe, and taking payments. See [Fines and
  charges](circulation.md#fines-and-charges).
- **Blocks**: see [Blocks](#blocks).
- **Reading-room requests**: newest first, with **Place a request**.
- **Notices**: the notices sent to them, and whether each email went.

**Patron**

- **Who they are**: family name, given names and card number.
- **How to reach them**: email, phone and address.
- **Their research**: affiliation and research topic.
- **Registration**: category, registration dates, identity checked and rules
  agreed, and **Renew for**.
- **PIN**: whether they have one and whether it is locked; whether they have
  linked an outside sign-in account. See [PINs](#pins).
- **Staff notes**: never shown to the patron.

**Admin**

- **Sharing their data**: their consents, and what went where.
- **Who saw their details**: for staff with `library.manage`. See [Privacy](privacy.md#the-log-of-who-saw-patrons-details).
- **Change history**: who changed the record, and when.

When a block is in force, the top of the record says so. Without
`library.patrons.edit`, the record reads as text.

## Delete a patron

1. On the patron's record, select **Delete patron**.
2. Confirm.

Everything kept about the patron is deleted. Their change history keeps only
that they were registered and changed, by whom and when. Their past
reading-room requests stay, without them, for the statistics. A patron with
open requests, holds or loans can't be deleted until those are closed.

Deleting a patron takes `library.patrons.delete`.
