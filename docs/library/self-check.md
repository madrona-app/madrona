# Self-check

Self-check machines, payment kiosks and proxy servers connect to the library
over SIP2. Each signs in with its own account, and does only what its account
may. This page is about those accounts. Starting the SIP2 server, its port and
its certificate are for whoever runs Madrona: see
[Runbooks](../operations/runbooks.md#self-check-machines-or-other-library-systems-cant-connect).

Everything on this page is on **Library › Self-check**, and takes
`library.circulation.manage`.

- [Where machines connect](#where-machines-connect)
- [Add a machine](#add-a-machine)
- [The one-time password](#the-one-time-password)
- [What each account may do](#what-each-account-may-do)
- [Allowed networks](#allowed-networks)
- [PINs at the machine](#pins-at-the-machine)
- [Accounts run by another organization](#accounts-run-by-another-organization)
- [Change, take out of use or remove an account](#change-take-out-of-use-or-remove-an-account)

## Where machines connect

**Connecting** says the address and port machines connect to, and whether the
connection uses TLS. Machines speak SIP2, version 2.00.

Without TLS, SIP2 sends machines' passwords and patrons' PINs as they are.
Keep the port on a private network, or ask whoever runs Madrona to give the
SIP2 server a certificate.

## Add a machine

1. Under **Machines**, select **Add a machine**.
2. Give it a **Name**, such as "Self-check by the door". The name can't
   contain `|`.
3. Choose the **Character set** the machine's maker gives: **UTF-8**, **IBM
   850** or **Latin-1 (ISO 8859-1)**. It matters for accented letters in
   titles and names.
4. Under **What it may do** and **Patrons**, tick what this machine needs. See
   [What each account may do](#what-each-account-may-do).
5. Under **Run by**, leave **This library**, or choose another organization.
   See [Accounts run by another organization](#accounts-run-by-another-organization).
6. Optionally fill in **Signs in only from**. See [Allowed networks](#allowed-networks).
7. Optionally fill in **Name the library is given**: the institution ID, if
   the machine expects one. Empty: the library's MARC organization code, if it
   has one.
8. Select **Add machine**.

A new account can lend and renew, and take returns, and needs the patron's
PIN. It can't take payments, and isn't told patrons' contact details, until
you tick those.

## The one-time password

When you add a machine, the page shows **Type these into the machine now**:
its **Login** and **Password**.

1. Type both into the machine, or give them to whoever sets it up.
2. Select **I've copied them**.

The password is shown only this once, and kept only as a hash. Madrona makes
both: the login is "sc" and ten letters and digits, and the password is 24
random characters.

If the password is lost, give the machine a new one:

1. Beside the machine, select **New password**.
2. Select **Make a new password**.
3. Type the new password into the machine.

The old password stops working at once: the machine can't sign in again
until it has the new one.

## What each account may do

Under **What it may do**:

- **Lend and renew**: check copies out and renew them, by the circulation
  rules. It may also keep a card, which blocks the patron until staff see
  them. See [Blocks from self-check machines](patrons.md#blocks-from-self-check-machines).
- **Take returns**: check copies in. A late copy is fined. A copy someone is
  waiting for is set aside for the desk, to go on the hold shelf.
- **Take payments**: payments towards what patrons owe, oldest first,
  recorded as paid at this machine.

With none of these ticked, the account can only check patrons.

Under **Patrons**:

- **Needs the patron’s PIN**: see [PINs at the machine](#pins-at-the-machine).
- **May be told the patron’s address, email and telephone**: off unless the
  machine needs them.

Every account can always ask about a patron's standing and about an item.
Item information never says who has a copy. No account can place holds,
change a copy's status, or lift a block: staff do those.

Everything a machine does follows the library's circulation rules, as at the
desk: see [Circulation](circulation.md#lending-returning-and-renewing-at-the-desk).
Patrons are told why in their own words, never another patron's name, a
policy's name, or a block's staff reason.

- A copy declared lost that is checked in at a machine has been found. Its
  charges are refunded as its fine policy says, and money owed back is given
  back at the desk.
- Loans made or ended at a machine name it, and the circulation statistics
  count each machine apart.

## Allowed networks

**Signs in only from (optional)** limits where the machine may sign in from:
addresses or networks, one a line, such as `192.0.2.10` or `192.0.2.0/24`.
Leave it empty to allow anywhere.

A change to the networks counts from the machine's next sign-in.

Signing in checks the password, that the account is **In use**, that the
machine is in one of its allowed networks, and that the organization is
active with the Library app on. Too many failed sign-ins from one address are
refused for a while, without the password being checked.

## PINs at the machine

Where an account has **Needs the patron’s PIN** ticked:

- lending, renewing and payments need the patron's PIN;
- the machine is told the patron's details only with it;
- wrong PINs count towards locking the PIN, as in the public catalog. Five
  in a row lock it for 15 minutes.

A patron needs a PIN to use such a machine. Set one on their record, or let
them choose it in the public catalog. See [PINs](patrons.md#pins).

Proxy servers use this to check a patron's card and PIN.

## Accounts run by another organization

An interlibrary loan system checking patrons, or another organization's
machine, can have its own account.

1. First add the organization under **Library › Sharing patron data**. See
   [Consent and sharing](patrons.md#consent-and-sharing-patron-data-with-other-organizations).
2. On the account, set **Run by** to that organization.

Such an account is told nothing about a patron who hasn't agreed to their
data going to that organization, not even that their card is valid. It is
answered as for an unknown card, and can't act for them.

Messages about a patron who has agreed are logged as disclosures: the
organization, the account, the patron, what, and the library's day, once a day
for each kind. See [The sharing and disclosure log](privacy.md#the-sharing-and-disclosure-log).

The list of machines shows "Run by" the organization, "told only of patrons
who agreed".

## Change, take out of use or remove an account

The list of machines shows what each may do, whether it needs the PIN, where
it signs in from, and when and from where it last signed in.

- **Change**: what it may do, its name, character set, networks and who runs
  it. Select **Save changes**.
- **In use**: untick it to take the account out of use. It can't sign in,
  and a machine signed in already is disconnected at its next message.
- **Remove**: the account can't sign in again, and a machine signed in is
  disconnected. Loans made at it stay, without its name.

A machine signed in is also disconnected if the Library app is turned off for
the organization.
