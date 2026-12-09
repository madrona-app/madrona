# Public catalog

The library's public catalog: turning it on, what patrons see, patron
accounts, signing in with an outside sign-in service, and other library
systems harvesting and searching it.

- [Turn the public catalog on](#turn-the-public-catalog-on)
- [What patrons see](#what-patrons-see)
- [Patron accounts](#patron-accounts)
- [Signing in with an outside sign-in service](#signing-in-with-an-outside-sign-in-service)
- [Harvesting and searching by other systems](#harvesting-and-searching-by-other-systems)

## Turn the public catalog on

The public catalog is a page of the organization's Discover portal. It
answers only while three things are on:

1. The organization has the Discover app, which runs its public site.
2. The organization has the Library app.
3. The library catalog switch is on. It is off until someone turns it on.

To turn the switch on, open **Library › Settings** and, under **The public
catalog**, tick **Show the library catalog on the public site**. It is saved
at once. This needs the `discover.publish` permission. If the Discover app is
off, the section says so and links to **Admin › Applications**.

Organizations with Collections have the same switch in **Collections ›
Configuration › Discover**.

The catalog is then at `/c/<your-site>/library`, where `<your-site>` is the
portal's address name. Add the page to your site menu to link to it.
**Library › Settings › Connections** shows the full address, with a button to
copy it.

While the catalog is off, nothing on it answers: not the pages, not patron
accounts, not harvesting or searching by other systems.

## What patrons see

### The search page

Patrons search by title, author, subject, ISBN and other words. They can
narrow the results with **Available now**, the format, and **Subject**,
**Author or contributor**, **Language** and **Location**, and sort by **Best
match**, **Title**, **Newest first** or **Oldest first**. On a phone, select
**Filters** to narrow them. Each result says whether a copy is available, or how
many of them are.

Where the organization has [pages for readers to borrow from other
libraries](../interlibrary-loan/running-it.md#readers-pages), **Search other
libraries** looks there for the same words: when the catalog has nothing, after
its results, and on the page of a title with no copy in.

Where patron accounts are on, the search page and every record's page have
**Sign in to your account** at the top. Once a patron is signed in, it says
who is, with a link to **My account**.

### A record's page

A record's page says first whether a copy is available, and where. Under
**Where to find it** are the copies, where each is and whether it is available;
after those, its description, its names and subjects (each a search of the
catalog), the public notes about the library's copies, and its published images
and cover.

A copy's place is where it is shelved and, if it is somewhere else for now,
where it is now. A copy flagged **Not for loan** shows as "Library use only";
one flagged **Restricted** as "Restricted access".

### What patrons never see

- Records hidden from the public catalog. They aren't found.
- Hidden holdings and their copies.
- Withdrawn copies.
- Barcodes, staff notes, shelving notes, condition notes, staff-only notes
  about copies, MARC, and who changed what.
- Images that aren't published, or aren't linked to the record or to a copy
  that shows.

To hide a record or holding, see [Records, holdings and copies](cataloging.md#records-holdings-and-copies).

## Patron accounts

Registered patrons can sign in to the public catalog to see what they have
from the library and, if you allow it, to renew, place holds and request
copies.

### Turn patron accounts on

1. Go to **Library › Settings** and find **Patron accounts in the public
   catalog**.
2. Tick **Registered patrons can sign in to the public catalog**. Patrons then
   sign in with a link emailed to the address on their patron record, and see
   their loans and when they are due, their holds, their reading-room requests
   and what they owe.
3. Under **What they can do there**, tick what you allow:
   - **Sign in with their card number and PIN**: as well as by emailed link.
     Patrons can choose their own PIN once signed in, and staff can set one on
     the patron's record.
   - **Renew their loans**: by the circulation rules, as at the desk, and
     never while another patron's hold waits for the title.
   - **Place and cancel holds**: on titles the catalog shows. A copy on the
     shelf joins the list of copies to pull.
   - **Request copies to use in the reading room**: copies on the shelf that
     the catalog shows. Requests reach the reading-room desk marked as
     requested online.
4. Optionally fill in **What patrons are told when they request**, such as
   when requested copies are fetched and how long they are kept at the desk.
5. Select **Save catalog account settings**.

Each switch is off until you turn it on. Changing them takes `library.manage`.
The public catalog itself must be on too: see [Turn the public catalog on](#turn-the-public-catalog-on).

### Who can do what

The catalog follows the desk's rules:

- Only patrons whose registration is current and who aren't blocked can
  renew, place holds or request.
- A patron who owes the library its fines limit or more can't renew or place
  holds. See [Fines and charges](circulation.md#fines-and-charges).
- A patron can't ask for a copy on a day the library is closed. The request
  form says which days those are. See [The calendar](circulation.md#the-calendar-and-closed-days).

When a patron can't do something, their account says why: their registration
has ended, a block stops them (with the block's message to the patron), or
they owe too much.

### Signing in

Patrons select **Sign in to your account** on any page of the catalog.
Signing in with a PIN or an emailed link, they can go straight back to the
search or record they were looking at.

The sign-in page offers what the library allows:

- **With your card and PIN**: **Library card number** and **PIN**. Five wrong
  PINs in a row lock the PIN for 15 minutes, wherever they were typed. A
  wrong card number and a wrong PIN are refused alike.
- **With a link sent to your email**: the patron gives their email address
  and selects **Email me a sign-in link**. The link goes only to the email on
  their patron record, and only when one patron has that address. It works
  once, and expires after 15 minutes. The page answers the same whether or not
  the address is a patron's.
- **Sign in with** the library's outside sign-in service, for patrons who have
  linked their account there. See [Signing in with an outside sign-in service](#signing-in-with-an-outside-sign-in-service).

Too many tries from one place are refused for 15 minutes.

A patron who isn't registered can't sign in. Register them at the desk first:
see [Patrons](patrons.md#register-a-patron).

### What a signed-in patron sees

Their **My account** page shows:

- **On loan**: each copy and when it is due, with **Renew** where you allow
  it.
- **Holds**: their place in the queue, or the day to collect a copy put aside
  for them, with **Cancel** where you allow holds.
- **Reading-room requests**: where each stands, with **Cancel** on one the
  library hasn't fetched yet.
- **What you owe**: their charges. Patrons pay at the library, not online.
  Money the library owes back to them is also shown, to collect at the
  library.
- **Your PIN**: to choose or change it, where PINs are on.
- **Signing in with** the outside sign-in service, where one is on.
- **Sign out**.

On a record's page, a signed-in patron selects **Place a hold** for the
title, or **Hold** beside one volume of a set, optionally gives **Not needed
after (optional)**, and selects **Place hold**. To request a copy on the
shelf, they select **Request** beside it, optionally give **The day you will
come (optional)** and **A note for the desk (optional)**, and select **Send
request**. A patron who isn't signed in sees **Sign in to request** instead.

### Things that sign a patron out

- Staff setting or removing their PIN.
- A new email address on their record, at the desk or from a loaded file.
- Staff unlinking their outside sign-in account.

## Signing in with an outside sign-in service

Patrons can sign in to the public catalog with an outside sign-in service
that speaks OpenID Connect, such as one a public body runs for its residents.

Who a person is at the service says nothing about which patron they are, so
the service never decides that. Each patron links their own account, once,
after signing in another way.

### Set it up

You need patron accounts on first: see [Turn patron accounts on](#turn-patron-accounts-on).

1. Go to **Library › Settings** and find **Signing in with another service**.
2. Copy the address under **Give the service this redirect address:** and
   register it with the service as the library's redirect address. It ends in
   `/library/patron/oidc/callback`.
3. From the service, get the library's client ID and, if it gives one, a
   client secret.
4. Fill in:
   - **Name patrons know it by**: shown on the sign-in button.
   - **Its issuer address**: starts with `https://`, like
     `https://login.example.gov/oauth2/default`.
   - **Client ID**.
   - **Client secret (optional)**.
5. Tick **Patrons may sign in with it**.
6. Select **Save the sign-in service**.

The secret is kept encrypted and never shown again. The form says "One is
kept, encrypted." Enter a new one to replace it, or select **Remove the kept
secret**. If the server's secret key is ever changed, enter the client secret
again.

Changing these settings takes `library.manage`.

### How a patron links their account

1. The patron signs in with their card and PIN, or with an emailed link.
2. On **My account**, under **Signing in with** the service, they select
   **Link my** service **account**.
3. They sign in at the service, which sends them back to the catalog.
4. The account page says they are linked. From then on, **Sign in with** the
   service signs them in as that patron.

An account at the service links to one patron, and a patron to one account
there. The link keeps the service's lasting identifier for the person, never
their email. If something goes wrong, the patron is told why: the account
isn't linked yet, it is linked to another library card, their card is linked
to another account, or the service can't be reached.

Signing out of the catalog after signing in with the service also signs the
patron out of the service, where the service offers that.

### Unlink an account

- **The patron**: on **My account**, select **Unlink my** service
  **account**.
- **Staff**: on the patron's record, in the **PIN** section, select **Unlink
  the sign-in service**. This takes `library.patrons.edit`. It unlinks the
  account and signs the patron out of the online catalog.

The **PIN** section shows whether a patron has linked an account, when, and
when they last used it.

## Harvesting and searching by other systems

Interlibrary loan systems, union catalogs, discovery layers and cataloging
clients can collect the catalog's records and search it. They see only what
the public catalog shows.

### Where they connect

**Library › Settings › Connections** lists the addresses to give them, each
with a button to copy it:

- **The public catalog**: its page.
- **OAI-PMH, for harvesting records**: records as MARC 21 (`marc21`) or
  Dublin Core (`oai_dc`).
- **SRU, for searching**: versions 1.1 and 1.2, with CQL; records as MARCXML
  or Dublin Core.
- **Z39.50, for searching**: **Host and port**, and **Database**. Bib-1
  searches; records as MARC 21 (UTF-8), MARCXML or SUTRS, or as OPAC records,
  which say whether each copy is in and, if it isn't, when it's due back.

While the public catalog is off, the section says so, and none of them
answers. The Z39.50 server runs apart from the rest of Madrona; whoever runs
Madrona starts it. If a system can't connect, see
[Runbooks](../operations/runbooks.md#self-check-machines-or-other-library-systems-cant-connect).

### What they get

- Only records not hidden from the public catalog.
- Each record's MARC with the holdings the public sees, without barcodes or
  staff notes, with only the public notes about copies, and without the
  fields MARC marks private (541, 561 and 583 with first indicator 0) or local
  fields (9XX).
- Records named with the library's MARC organization code, if it has one. See
  [The library's MARC organization code](cataloging.md#the-librarys-marc-organization-code).

### OAI-PMH

- Sets are record types.
- A record deleted, or hidden, after it was public is reported as deleted, so
  union catalogs stop showing it. A record that was never public isn't
  reported.
- Changing the library's MARC organization code changes every record, so
  harvesters collect them all again.

### SRU and Z39.50

- A search with no index named looks in the title, names, subjects,
  publisher, series, notes and identifiers.
- Searches by title, author or name, subject, publisher, ISBN, ISSN, LCCN,
  OCLC number, record id and year work too.
- SRU sends at most 100 records at a time, in title order.
- For Z39.50, the database name is the library's catalog address name (the
  portal's), as **Connections** shows it. Z39.50 here is a read-only search:
  no passwords cross it.
