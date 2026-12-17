# Running interlibrary loan

For whoever runs interlibrary loan for the group. It takes `ill.manage`. For
what library staff do, see [Borrowing and lending](borrowing-and-lending.md).

- [Set it up](#set-it-up)
- [Connect a library's system](#connect-a-librarys-system)
- [Check readers' cards](#check-readers-cards)
- [The directory](#the-directory)
- [The directory as a spreadsheet](#the-directory-as-a-spreadsheet)
- [People](#people)
- [The shared catalog](#the-shared-catalog)
- [Settings](#settings)
- [Readers' pages](#readers-pages)
- [Libraries outside the group](#libraries-outside-the-group)
- [Holidays](#holidays)
- [What Madrona does by itself](#what-madrona-does-by-itself)
- [What the server needs](#what-the-server-needs)
- [When something is wrong](#when-something-is-wrong)

## Set it up

1. [Connect each library's system](#connect-a-librarys-system). Libraries that
   share a system share a connection.
2. [Add the libraries](#the-directory), one at a time or
   [from a spreadsheet](#the-directory-as-a-spreadsheet).
3. [Put people on each library's staff](#people).
4. Look through the [settings](#settings).
5. Search for something every library has, and see that they all answer.
6. Turn on the [readers' pages](#readers-pages), when you are ready.

A library can join, be searched and lend before the rest are ready.

## Connect a library's system

A system is searched over Z39.50, which nearly every library system has. Ask
whoever runs the library's system for its Z39.50 address, port and database,
and to let Madrona's server in.

1. Open **Library › Interlibrary loan › Connections**, and select **Connect a
   library**.
2. Give it a **Name**: the library's, or that of the group that shares it.
3. Choose the **Library system**. Madrona fills in what is usual for it: Koha,
   Ex Libris Alma, Biblionix Apollo, Follett Destiny, Evergreen, LibraryWorld,
   Madrona Library, OPALS, Polaris, Sierra, SirsiDynix Symphony and
   Auto-Graphics VERSO, or **Another system**.
4. Fill in the **Z39.50 address**, **Port** and **Database**, and a user name
   and password if it asks for them.
5. Try it, with something the library has. Madrona shows how many titles it
   found, some of them, and the **Library codes on their copies**. You will
   need those if libraries share the system.
6. Save.

### If it can't be searched from outside

Some small systems have no Z39.50 server, or can't open it to anyone else.
Untick **Its system can be searched from outside**, and choose
[how its catalog is copied](#the-shared-catalog) instead, such as from files
exported from it and uploaded here. Its library is then found, asked and lent
to like any other, and needs no address.

Its copies show as in or out **as of** the day its catalog was last copied, so
the more often it is copied, the better.

### Where it says which copies are in

| Choice | For |
| --- | --- |
| **Koha's copies (952)** | Koha: each copy, and whether it is out, lost, or not for loan |
| **Alma's availability (AVA)** | Alma: how many are in at each library. Alma has to be told to add it to its Z39.50 records |
| **OPAC records** | Systems that send holdings with their records, Madrona Library among them |
| **MARC holdings (852)** | Says who has it, not whether it is in |
| **A field of its own** | Any other: name the MARC field and what is in each of its subfields |
| **It doesn't say** | The library has what is in its catalog, and looks on the shelf when asked |

If searches find too much or nothing, try another **How it is asked for
several words**. **Searches at once** keeps a small system from being overrun:
further searches wait their turn.

## Check readers' cards

If a library's system has a SIP2 server, its readers can sign in on the
[readers' pages](#readers-pages) with their card and PIN. Fill in the **SIP2
address** and port on its connection. Use TLS if you can: without it, PINs
cross the network as they are typed.

Madrona asks whether the card is good and the PIN right. It doesn't keep the
PIN, and changes nothing in the library's system.

## The directory

**Libraries** is the directory, for every library in the group to see. To add
one, select **Add a library**. It needs a name and a short code; the rest is
described under
[Your library's entry](borrowing-and-lending.md#your-librarys-entry). Only you
can change these:

- **Catalog**: the connection it is searched through.
- **Codes on its copies**: if it shares a catalog, the codes its system marks
  its copies with. A copy with a code that no library has isn't shown.
- **In the group**: untick it for a library that has left. It is kept, with
  its past loans, but isn't searched or asked.
- **Note**: only those who run interlibrary loan see it.

A library with no connection is still in the directory. It can borrow, and it
can be asked by name.

## The directory as a spreadsheet

For many libraries at once, including whom each borrows from and who works
for it:

1. On **Libraries**, select **Use a spreadsheet**, then **Download the
   libraries**. With none yet, the file has the columns to fill in.
2. Change it in any spreadsheet program, and save it as CSV.
3. Choose it under **Load**, and select **Check the file**. Nothing is changed
   yet: the page says what would be, or what is wrong, line by line.
4. Select **Load it**.

- Each row is a library, found by its code. A code that is new adds a library.
- Only the columns in the file are changed. An empty cell empties what it is
  for, except where something is always needed.
- Nothing is removed. A library that isn't in the file stays as it is.
- If anything is wrong, nothing in the file is loaded.

**Asks first** and **Never asks** take library codes. **Staff** and
**Managers** take the email addresses of people already in your organization;
any others are listed, and left out. **Catalog** takes a connection's name.

## People

1. Invite each person to the organization on **Admin › Users**, and give them
   the **Interlibrary loan staff** role in the Library app. See
   [Roles](README.md#roles).
2. Open the library in **Libraries**. Under **Staff**, change it, find them by
   name or email, and add them. Tick **Manager** for whoever keeps its entry.

Someone can be on the staff of several libraries.

Whoever runs interlibrary loan sees every library's requests without being on
a staff, but not who they are for. To see that at a library, they have to be
on its staff too.

## The shared catalog

Without it, every search waits for every library's system. With it, a search
finds what the libraries have at once, then asks their systems only whether
copies are in. A library whose system is down is still found.

Choose **How it's copied** on a library's connection:

| Choice | What it does |
| --- | --- |
| **It isn't** | Its system is searched each time. Not a choice for one that [can't be](#if-it-cant-be-searched-from-outside) |
| **From its OAI-PMH server** | Copies what has changed every night, and all of it once a month; or all of it every night, if the server doesn't say what has been deleted |
| **From a file at a web address** | Copies the file every night: all its records, as MARC or MARCXML |
| **From files uploaded here** | Copies a file you upload on **Connections**, all of the catalog or part of it |

Nightly copies run between one and five in the morning, by the organization's
clock. **Connections** shows each library's: whether its system works (tried once
a day), how many titles are in the shared catalog, when they were copied, and
what went wrong. Copy one now with the button beside it; tick **Only those
with a problem** to see what needs you.

If a new copy has less than half of what the last one had, Madrona takes it to
be broken, and keeps what it has.

## Settings

**Interlibrary settings** are the same for every library. A library's entry can say
otherwise about those marked with an asterisk.

| Setting | To begin with |
| --- | --- |
| **Show each edition by itself** | Off: the same title, author and format are shown together |
| **Days to answer** | 3 days the library is open |
| **Days to answer, outside the group** | 10 |
| **Libraries to ask at most** | 10 |
| **Spread requests evenly** | On: of the libraries that could lend it, those asked least recently come first |
| **Days a loan lasts*** | 28, from when it is sent |
| **Times a loan can be renewed*** | 1 |
| **Days a renewal adds*** | 14 |
| **Pages for readers** | Off |
| **May readers ask for things themselves?*** | Yes, and their library looks at each first |
| **Things a reader can ask for at once*** | 10 |
| **Email readers*** | On |
| **Days until the reader is forgotten** | 30, after the request is closed |

## Readers' pages

Pages where anyone can search every library, ask for things and see where they
are, with no account in Madrona. Turn on **Pages for readers** in
**Interlibrary settings**: the address is shown there, to link to from libraries' websites.
If the organization has a [public catalog](../library/public-catalog.md), the
two link to each other.

**May readers ask for things themselves?** has three answers:

- **No: they ask at their library.** The pages are for searching.
- **Yes, and their library looks at each first.** Staff approve each request.
- **Yes, and other libraries are asked at once.** Only for readers whose
  library's system knows their card and PIN (see
  [Check readers' cards](#check-readers-cards)). Anyone else's waits for their
  library.

A reader sees what they have asked for by signing in with their card, if their
library's cards can be checked, or from a link in the email they are sent when
they ask. They can cancel it before it is sent, and ask to keep it for
longer.

They are emailed when they ask, when it comes, when it can't be had, about
keeping it longer, three days before it is due, and once when it is overdue.

## Libraries outside the group

A loan can be passed to a library that doesn't use Madrona, or come from one,
and be followed like any other. Tick **Outside the group** in its entry. It
isn't searched, and is asked after those in the group.

If it uses another interlibrary loan system, connect that: on **Connections**,
select **Connect a loan system**. Then choose it as **Reached through** in the
library's entry. Once loans have been passed to a system it can't be removed,
only turned off.

| How it is reached | What happens |
| --- | --- |
| **ISO 18626** | Requests go both ways, and each side hears what the other does |
| **ILLiad** | What you ask for becomes a borrowing request in ILLiad; its status there is shown here |
| **A request form (OpenURL)** | For WorldShare, Tipasa and others: a link opens the form, filled in |
| **Nothing** | It is asked by hand, and you say here what it answers |

For ISO 18626, whoever runs the other system needs the address under **Where
it sends messages to you**. Anyone who has it can send you requests, so give
it to nobody else. Each library reached that way needs its **Symbol**, such as
ISIL:US-MB.

No other system is told who a loan is for.

If another system can't be told something, Madrona tries again every hour for
a day. The request then says so, with **Try again now** and **We've told
them**.

## Holidays

**When every library is closed**, at the foot of **Libraries**, is for
holidays and days the courier doesn't run. A library's own days are in its
entry. Those days don't count towards the time it has to answer.

## What Madrona does by itself

Every hour, it:

- asks the next library, where one hasn't answered in time or has opened;
- emails the libraries that like to be told once a day, in the morning of a
  day they are open;
- reminds readers of what is due soon or overdue;
- forgets whom closed requests were for, once their time is up;
- passes on what other systems haven't been told, and asks ILLiad how its
  requests are getting on.

Every night it copies catalogs, and once a day it tries every library's
connection.

## What the server needs

For whoever runs Madrona:

- **`celery-worker` and `celery-beat` running.** All the above depends on
  them. See [Runbooks](../operations/runbooks.md).
- **A way out** to each library system's Z39.50 port, and its SIP2 port and
  web address where those are used. These are often unusual ports, and
  libraries often let in only addresses they know.
- **Email set up**, for libraries and readers to be told anything.
- **A public HTTPS address**, for readers' pages and for ISO 18626.

## When something is wrong

| What you see | What to look at |
| --- | --- |
| A library is never in the results | Its entry: is it **In the group**, with a **Catalog**? If it shares one, do its **Codes on its copies** match those the connection finds? Try the connection again |
| **Doesn't work**, on **Connections** | The reason is beside it. Usually the library's system is down, or no longer lets Madrona's server in |
| Titles "can't be found", on **Connections** | The records don't say which library has them: check **Where it says which copies are in** |
| Everything **May be in** | The system isn't saying whether copies are in: the same setting |
| Something shown as in is out, **As of** some days ago | That library's system isn't asked: what was last copied is shown. Copy its catalog again |
| Someone sees no requests | They aren't on a library's staff: see [People](#people) |
| Whoever runs it can't see who a request is for | Only the borrowing library's staff see that: see [People](#people) |
| Requests stay with a library that hasn't answered | `celery-beat` or `celery-worker` isn't running |
| Nobody gets email | The library's **Email** and how it is told; then the server's email settings |
