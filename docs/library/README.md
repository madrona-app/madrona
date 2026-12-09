# Library staff guide

How to run a library in Madrona's Library app: cataloging, patrons, the loan
and reading-room desks, the public catalog, self-check machines, reports and
patrons' privacy. It is for library staff. Running the server is in
[Runbooks](../operations/runbooks.md).

## What the Library app is

The Library app is the catalog of the library's published works and
everything that happens to them:

- **Records** describe works: books, serials, braille, large print, audio and
  more.
- **Holdings** say what the library has of a record at a shelving location.
- **Copies** (items) are the pieces on the shelf, each with its barcode.
- **Patrons** are the people registered to use the library.
- **Circulation** is lending, renewing and returning, holds, reading-room
  requests, fines and notices.

The app keeps its own names, subjects and shelving locations. It never reads
or changes Collections' records. The public catalog is published through the
organization's Discover portal; see [Public catalog](public-catalog.md).

Every date rule in the app uses the library's own day, in the organization's
time zone: a loan due "on 12 March" is due at 23:59 on 12 March where the
library is. A new organization's time zone is UTC until someone sets it in
the organization's settings; until then **Circulation rules**, **Calendar**
and **Library settings** say so. When it is set, loans already out stay due
at the end of the same day.

## The guides

- [Cataloging](cataloging.md): records, holdings and copies, names and
  subjects, locations and types, MARC, copy cataloging, fast add, batch edits,
  labels and covers.
- [Public catalog](public-catalog.md): turning it on, what patrons see, patron
  accounts, signing in with an outside sign-in service, and other systems
  harvesting and searching it.
- [Patrons](patrons.md): registering, categories, blocks, PINs, loading from a
  file, consent to share data, and the patron record.
- [Circulation](circulation.md): rules and policies, the calendar, the loan
  desk, holds, the reading room, fines and charges, lost copies and notices.
- [Self-check](self-check.md): accounts for self-check machines and other
  systems that connect over SIP2.
- [Reports](reports.md): ready-made reports, downloads, saved reports,
  statistics and inventories.
- [Privacy](privacy.md): loans and holds that stop naming the patron, the log
  of who saw patrons' details, and the log of data shared.
- [Moving from another system](moving-from-another-system.md): bringing
  records, patrons, copies and loans from the system you use now.

## Roles

A Library role is given to a person as their role in the Library app: on
**Admin › Role Management**, in the **Library** tab, or from the person's
**App Roles** on **Admin › Users**. It gives only Library permissions, and
leaves the rest of the organization as the person's main role says. A Library
role can't be someone's main role, nor their role in another app. These are the
Library's; [interlibrary loan has two more](../interlibrary-loan/README.md#roles):

| Role | For | Permissions |
| --- | --- | --- |
| **Library administrator** | Everything in the Library app, its settings included | All the `library.*` permissions below, and `ill.view`, `ill.request`, `ill.manage` |
| **Cataloger** | Records, holdings and copies; no patrons | `library.view`, `library.create`, `library.edit`, `library.delete` |
| **Circulation staff** | Patrons, loans, holds, requests and fines at the desk | `library.view`, `library.patrons.view`, `library.patrons.edit`, `library.circulation.view`, `library.circulation.edit`, `ill.view`, `ill.request` |

Organization roles carry Library permissions too. Organization Administrator
and Registrar have all of them. Curator and Publisher can see, add and change
records (`library.view`, `library.create`, `library.edit`). Viewer can see the
catalog (`library.view`).

## Permissions

| Permission | What it lets you do |
| --- | --- |
| `library.view` | See records, holdings and copies, names, subjects, locations and types; print labels; run reports about the collection; see inventories |
| `library.create` | Add records, by hand, by copy cataloging, by MARC import or by fast add at the desk; load copies from another system |
| `library.edit` | Change records, holdings, copies, names, subjects, locations and types; batch edits; scan in an inventory; look up covers |
| `library.delete` | Delete records and everything under them, and unused names, subjects, locations and types; delete an inventory that marked nothing missing |
| `library.patrons.view` | See patrons and their blocks; see the sharing log |
| `library.patrons.edit` | Register and change patrons, renew and block them, set or unlock PINs, keep the patron categories, record consent, load patrons from a file and download them |
| `library.patrons.delete` | Delete patrons |
| `library.circulation.view` | See loans, holds, reading-room requests, the sign-in register, fines, notices, the circulation rules, the calendar and statistics |
| `library.circulation.edit` | Lend, renew, check in and declare lost; place and change holds; take reading-room requests through their steps; sign patrons in and out; take payments and add charges |
| `library.circulation.manage` | Set loan policies, fine policies, circulation rules and the calendar; waive, cancel and refund charges; send notices now and print letters; self-check accounts; the list of organizations patron data may go to; load open and past loans |
| `library.manage` | Change the library's settings: its MARC code, catalog accounts, notices, fines and privacy; see the log of who saw patrons' details |

Patrons are personal data, so seeing them takes `library.patrons.view`, which
cataloging permissions don't give. The loans, holds, reading-room, sign-in,
fines and notices pages show patrons' names only to staff who may also see
patrons.

## The Library menu

The menu groups the pages of the desk, of interlibrary loan, of cataloging, and
of setting the library up. Select a group's name to open or close it; the group of the page
you are on opens by itself. These guides leave the group out: **Library ›
Settings** is **Settings**, under **Setup**.

| Group | Page | Shown with |
| --- | --- | --- |
|  | **Catalog** | `library.view` |
| **Desk** | **Loans** | `library.circulation.view` |
| **Desk** | **Holds** | `library.circulation.view` |
| **Desk** | **Patrons** | `library.patrons.view` |
| **Desk** | **Reading room** | `library.circulation.view` |
| **Desk** | **Fines** | `library.circulation.view` |
| **Desk** | **Notices** | `library.circulation.view` |
| **Interlibrary loan** | [Its own pages](../interlibrary-loan/README.md#the-menu) | `ill.view` |
| **Cataloging** | **To catalog** | `library.view` |
| **Cataloging** | **Batch edit** | `library.edit` |
| **Cataloging** | **Names** | `library.view` |
| **Cataloging** | **Subjects** | `library.view` |
| **Cataloging** | **Labels** | `library.view` |
| **Cataloging** | **Inventory** | `library.view` |
|  | **Reports** | `library.view` |
| **Setup** | **Settings** | `library.manage` |
| **Setup** | **Circulation rules** | `library.circulation.view` |
| **Setup** | **Calendar** | `library.circulation.view` |
| **Setup** | **Shelving locations** | `library.view` |
| **Setup** | **Material and loan types** | `library.view` |
| **Setup** | **Self-check** | `library.circulation.manage` |
| **Setup** | **Sharing patron data** | `library.patrons.view` |
| **Setup** | **Who saw patrons' details** | `library.manage` |
| **Setup** | **Move from another system** | `library.create` |

People who manage the organization's settings (`org.manage_settings`) can also
change the library's settings, from the same page.
