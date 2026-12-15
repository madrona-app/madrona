# Interlibrary loan

Madrona runs interlibrary loan for a group of libraries: a state, a
consortium, or a library and its branches. Each library keeps its own library
system. Staff and readers search every library's catalog at once, see who has
something in, and ask for it. Madrona asks one library after another until
one says yes, and everyone involved can see where it is until it is back on
its own shelf.

It is part of the [Library app](../library/README.md). A library whose own
catalog isn't in Madrona can take part all the same.

## The guides

- [Borrowing and lending](borrowing-and-lending.md), for library staff:
  searching, asking, answering, scanning, printing, messages, renewals and
  reports.
- [Running interlibrary loan](running-it.md), for whoever runs it for the
  group: connecting libraries' systems, the directory, the shared catalog,
  settings, readers' pages, and passing loans to and from other systems.

## How a loan goes

1. A library, or one of its readers, finds something and asks for it.
2. Madrona puts the libraries that have it in order and asks the first. One
   that can't lend it, or doesn't answer in time, is passed over for the next.
3. The lending library finds it, puts a strap round it and sends it.
4. The borrowing library scans it in. Its reader is emailed that it has come.
5. The reader brings it back; the library scans it out and sends it home.
6. The lending library scans it in, and the loan is finished.

Either library can send the other messages, and undo a step taken by mistake.
The lending library is never told who the reader is.

## Words

| Word | What it means |
| --- | --- |
| **Group** | The libraries that lend to one another. Each has an entry in the directory. |
| **Outside the group** | A library loans are passed to and from, that doesn't use Madrona. |
| **Library system** | The software a library's catalog is in, such as Koha or Alma. |
| **Shared catalog** | A copy of the libraries' catalogs, so that searching needn't wait for them. |
| **Reader** | Whoever a loan is for: a library's patron. |

## Roles

A person's interlibrary loan role is their role in the Library app. Give it on
**Admin › Role Management**, in the **Library** tab, or from the person's
**App Roles** on **Admin › Users**.

| Role | For | Permissions |
| --- | --- | --- |
| **Interlibrary loan administrator** | Running it for every library | `ill.view`, `ill.request`, `ill.manage` |
| **Interlibrary loan staff** | Asking for and lending things, for their own libraries | `ill.view`, `ill.request` |

Those two are for people who do only this: they don't open the rest of the
Library app. Of the [Library's own roles](../library/README.md#roles), **Library
administrator** has all three permissions, and **Circulation staff** has
`ill.view` and `ill.request`. Organization Administrator and Registrar have all
three.

A role isn't enough for staff: they also have to be **on the staff of a
library** (see [People](running-it.md#people)). They see and do only what is
for the libraries they work for. A library's **manager** also keeps its entry
in the directory.

Administrators see every library's requests, and can do what either library
can. They don't see who a request is for, unless they are also on the staff of
the library borrowing it (see [Readers' privacy](borrowing-and-lending.md#readers-privacy)).

| Permission | What it lets you do |
| --- | --- |
| `ill.view` | Search the libraries and see the directory; see your libraries' requests and reports, and print them |
| `ill.request` | Ask for things, answer requests and scan things in and out, for your libraries |
| `ill.manage` | Everything, for every library: the directory, its staff, the connections and the settings |

## The menu

Under **Library › Interlibrary loan**:

| Menu entry | Shown with |
| --- | --- |
| **Requests** | `ill.view` |
| **Search libraries** | `ill.view` |
| **Scan in and out** | `ill.request` |
| **Print** | `ill.view` |
| **Interlibrary reports** | `ill.view` |
| **Libraries** | `ill.view` |
| **Connections** | `ill.manage` |
| **Interlibrary settings** | `ill.manage` |

For those with an interlibrary loan role alone, the Library app opens on
**Requests**.
