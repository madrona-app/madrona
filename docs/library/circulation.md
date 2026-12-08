# Circulation

How the library lends and takes back: circulation rules and loan policies,
the calendar, the loan desk, holds, the reading room, fines and charges, lost
copies, and notices to patrons.

Seeing loans, holds, requests, fines and notices takes
`library.circulation.view`. Working the desk takes `library.circulation.edit`.
Setting policies, rules and the calendar, waiving and refunding, and sending
notices takes `library.circulation.manage`. See [Roles](README.md#roles).

- [Circulation rules and loan policies](#circulation-rules-and-loan-policies)
- [The calendar and closed days](#the-calendar-and-closed-days)
- [Lending, returning and renewing at the desk](#lending-returning-and-renewing-at-the-desk)
- [Holds and the hold shelf](#holds-and-the-hold-shelf)
- [The reading room](#the-reading-room)
- [Fines and charges](#fines-and-charges)
- [Lost copies](#lost-copies)
- [Notices](#notices)

## Circulation rules and loan policies

A **loan policy** says how a copy may be lent: for how long, how often it can
be renewed, how many a patron may have at once, or that copies under it are
for use in the library only. **Circulation rules** choose a policy for each
copy and patron. With no rule that matches, a copy is for use in the library
only: a library that has set no rules lends nothing.

All of this is on **Library › Circulation rules**.

### Add a loan policy

1. Under **Loan policies**, select **Add a policy**.
2. Give the **Name**, and optionally a **Description**.
3. Leave **Copies can be borrowed** ticked for a policy that lends. Untick it
   for copies that are requested and used in the reading room only.
4. Set **Lends for** and the **Unit** (hours, days, weeks or months).
5. Set **Renewals**: how many times a loan can be renewed, 0 to 100.
6. Set **At most at once**: how many copies under this policy a patron may
   have. Leave it empty for no limit.
7. Choose what happens **If due on a day the library is closed**:
   - **Due at the end of the next open day** (the usual);
   - **Due at the end of the open day before**, so long as that is after the
     loan was made; otherwise the next open day;
   - **Due as it falls, even when closed**.
8. Tick **Patrons may place holds** if patrons can hold copies lent under it.
9. Choose a fine policy under **Fines and fees**, or **None: loans under it
   are never charged**.
10. Select **Save policy**.

Loans by the day, week or month are due at 23:59 on their last day, library
time. Loans by the hour are due that many hours later.

### Add a fine policy

A fine policy says what loans under it are fined while overdue, and charged
when declared lost. See [Fines and charges](#fines-and-charges) and
[Lost copies](#lost-copies).

1. Under **Fine policies**, select **Add a fine policy**.
2. Give the **Name**, and optionally a **Description**.
3. For overdue fines, set:
   - **Fine**: the amount, such as 0.25. Leave it empty for no fine for
     being late.
   - **For each**: **Day overdue** or **Hour overdue**.
   - **Grace**: a loan back within it isn't fined; one back later is fined
     for all of it.
   - **At most a loan**: the most one loan is fined. Empty: no limit.
   - **Count days the library is closed**: unticked, closed days and their
     hours aren't fined.
4. Under **Lost copies**, set:
   - **Count as lost after (days)**: a loan still out this many days after
     its due day is declared lost automatically. Empty: only when staff
     declare it lost.
   - **Charge a copy's replacement cost, when it has one**, and the charge
     for a lost copy (or for a copy without a replacement cost).
   - **Processing fee**.
   - **Refund if back within (days)** of being declared lost. Empty: whenever
     it comes back.
   - **Refund the charge for the copy if it comes back**, and **Refund the
     processing fee too**.
5. Select **Save fine policy**.

A fine policy has to do something: a fine for being late, a charge for a lost
copy, or a number of days after which loans count as lost. Changing a policy
changes only fines charged afterwards.

### Add a rule

1. Under **Rules**, select **Add a rule**.
2. Choose any of these, or leave each as **Any**:
   - **Shelving location**: covers copies there and in the locations below
     it.
   - **Patron category**.
   - **Loan type**: a copy's loan type for now, else its own.
   - **Material type**.
3. Choose the **Loan policy**, and optionally add **Notes**.
4. Select **Save rule**.

Of the rules that match a copy and a patron, the one naming the most wins.
Between rules naming as many, one naming a loan type wins, then one naming a
location (the closer to the copy, the stronger), then a patron category, then
a material type. Rules are listed strongest first.

Add a rule naming nothing to lend everything no other rule covers.

Example: Hillside Library lends everything for three weeks, but its Reference
room for use in the library only. It has two rules: one naming nothing, with a
"Three weeks" policy, and one naming the Reference location, with a "Library
use only" policy. A copy shelved in Reference matches both; the Reference rule
names more, so it wins.

Whatever the rule says, a copy flagged **Not for loan** or **Restricted**
isn't lent, and a withdrawn copy is no longer the library's to lend.

### Check which rule applies

1. Under **Which rule applies?**, scan the copy's **Barcode**, and the
   patron's **Card number (optional)**.
2. Select **Check**.

The page says which rule and policy lend the copy, and when a loan made now
would be due.

### Delete a policy or rule

- A loan policy that a rule chooses can't be deleted. Change those rules
  first.
- A fine policy that a loan policy names can't be deleted. Fines it charged
  stay.
- When a rule is deleted, the copies it covered fall to the next strongest
  rule, or to library use only.

Seeing policies and rules takes `library.circulation.view`; changing them
takes `library.circulation.manage`.

## The calendar and closed days

The calendar says which days the library is closed. Closed days move due
dates, aren't counted for fines unless the fine policy counts them, don't
count as days on the hold shelf, and can't be chosen by patrons for a
reading-room visit.

There are no opening hours: a day is open or closed.

### Set the weekdays the library is always closed

1. Go to **Library › Calendar**.
2. Under **Every week**, tick the days under **Closed every**. The library
   must be open on at least one day of the week.
3. Select **Save weekdays**.

### Add a closure

1. Under **Closures**, select **Add a closure**.
2. Give the **Name**, such as "Christmas Day". Patrons see it in the public
   catalog.
3. Set the **First day**, and the **Last day (optional)**. Leave the last day
   empty for one day.
4. Tick **Every year** for a closure on the same dates each year.
5. Select **Save closure**.

**Month by month** shows each day open or closed.

### Move loans due on days now closed

A change to the calendar never moves a loan already out. When open loans fall
due on a day that is now closed, the page says how many.

1. Select **Move to the next open day**.
2. Select **Move them**.

Each is then due at the end of the next open day. A loan is never made due
sooner, and overdue loans stay as they are.

Seeing the calendar takes `library.circulation.view`; changing it, and moving
loans, takes `library.circulation.manage`.

## Lending, returning and renewing at the desk

The loan desk is **Library › Loans**.

### Lend a copy

1. Under **Check out**, scan the **Patron's card**. Without the card, type the
   patron's name and choose them from the list (with `library.patrons.view`).
   The desk shows who they are, what they have on loan, owe and can collect,
   and why they can't borrow if they can't.
2. Scan each copy's **Barcode**. Each one is listed below, newest first, with
   the day it is due or why it wasn't lent. There is no need to wait for one
   before scanning the next.
3. Scan the next patron's card, or select **Next patron**.

A scanner that presses Enter after each barcode needs no mouse or keyboard.
By hand, press Enter or select **Find** or **Check out**.

From a patron's record, **Check out or renew loans** opens the desk for them.

A copy is lent when:

- the patron's registration is current, no block stops them, and they don't
  owe the library its fines limit or more;
- the copy is available on the shelf, or is on the hold shelf for this
  patron's hold;
- the circulation rules choose a policy that lends it, and the copy isn't
  kept in the library (not for loan, restricted or withdrawn);
- the patron has fewer copies out under that policy than it allows.

Lending a copy fills the patron's hold that it could fill. If another copy
was on the hold shelf for that hold, it goes to the next hold.

If no copy has the barcode, the desk says so, and staff with `library.create`
can add a brief record and lend it at once. See [Fast add](cataloging.md#fast-add-at-the-desk-and-the-to-catalog-list).

### Check a copy in

Under **Check in**, scan each copy's **Barcode**, one after another. By hand,
press Enter or select **Check in**.

Checking in is always allowed, whatever the patron's state. Each copy is
listed below, newest first, and the list tells you:

- if the loan was late and its policy fines it: "Fined" and the amount;
- if a hold is waiting for the copy: put it on the hold shelf for that
  patron, to collect by a given day;
- if the copy had been declared lost: what is no longer owed, and what is
  owed back to the patron. See [Lost copies](#lost-copies).

### Renew a loan

In the list of loans, select **Renew** on the loan. Once a patron's card has
been scanned, the list is of their loans.

Renewing asks the rules again, as they are now. The policy must still lend
the copy and allow another renewal, and the patron must still be registered,
not blocked and not owing the limit. A loan isn't renewed while another
patron's hold waits that the copy could fill. The new due date runs from the
renewal, and is never earlier than the one it replaces.

A loan renewed after it was due is fined for the time it was overdue, before
its due date moves.

### The list of loans

Under **Show**, choose **On loan** (due soonest first, overdue first),
**Overdue**, **Checked in**, **Lost** or **All**. **Search loans** finds a
patron's name or card number, a barcode or a title.

An open overdue loan says what it would be fined if it came back now. Nothing
is owed until the fine is charged. A loan whose fine policy declares it lost
automatically says on what day.

Loans made or ended at a self-check machine say so. **Statistics** opens the
circulation statistics: see [Reports](reports.md#circulation-statistics).

Seeing loans takes `library.circulation.view`; lending, renewing, checking in
and declaring lost takes `library.circulation.edit`.

## Holds and the hold shelf

A hold is a patron waiting to borrow a title: the next copy that comes back,
or one copy only (a volume of a set, a particular copy). The holds desk is
**Library › Holds**.

### Place a hold

1. On **Library › Holds**, select **Place a hold**.
2. Scan the patron's **Card number** and the **Barcode of a copy** of the
   title. The hold is on the title: the first copy back fills it.
3. Tick **This copy only** to hold just that copy.
4. Optionally set **Not needed after (optional)**.
5. Select **Place hold**.

You can also place a hold from a patron's record (**Place a hold for this
patron**) or a record's **Holds** section (**Place a hold on this title**).
Patrons can place holds in the public catalog where the library allows it.

For what the library doesn't have, or won't have in for a while, people with
an [interlibrary loan role](../interlibrary-loan/README.md#roles) also see:

- **Borrow from another library**, in **Holds** on a patron's record. It
  searches the other libraries, and fills in the patron's name, card, email and
  phone on what you request.
- **Other libraries that have it**, in **Holds** on a title's record.
- **Search other libraries**, when a search of the catalog finds nothing.

A hold is placed when:

- the patron's registration is current, no block stops them, and they don't
  owe the fines limit or more;
- they have no open hold on the same title or copy, and don't already have
  the copy, or a copy of the title, on loan;
- they have fewer open holds than their category allows (**Holds at once**);
- at least one copy that could fill it is lent to them by the circulation
  rules, under a policy that allows holds.

### How copies go to holds

Holds on a title queue in the order they were placed. A copy that comes back,
checked in or pulled from the shelf, is put aside for the first hold it can
fill: one that isn't suspended, isn't past its not-needed-after day, and
whose patron the rules would lend it to.

The copy then waits on the hold shelf, lent to that patron only, until the
last of the library's next open days set in **Library › Settings › The hold
shelf** (**Days on the hold shelf**, 7 unless you change it, 1 to 60). The day
it is put aside doesn't count, nor do closed days. Copies already on the
shelf keep the day they were given.

If the patron borrows another copy that the hold could be filled by, the hold
is filled, and the copy on the hold shelf goes to the next hold or back to the
shelf.

### Pull copies on the shelf for holds

A hold can be filled by a copy that is on the shelf now.

1. On **Library › Holds**, under **Show**, choose **Copies to pull**. They are
   listed in shelf order.
2. Select **Print the list**, and fetch the copies.
3. Scan each one under **Put a copy aside**, and select **Put aside**.

The page says whom each copy is for and the day to collect it by.

### Suspend, resume or cancel a hold

- **Suspend**: a waiting hold stops until the day in **Starts again on**. It
  keeps its place in the queue.
- **Resume**: it starts again now.
- **Cancel**: with an optional **Reason**. If its copy was on the hold shelf,
  the page says where the copy goes now: to the next hold (give it a new
  slip), or back to the shelf.

### Clear the hold shelf

1. Select **Clear the hold shelf**, and confirm.

Holds not collected by their day expire, and so do waiting holds past their
not-needed-after day. Each copy taken off the shelf goes to the next hold, or
back to the shelf, and the page says which.

### The list of holds

Under **Show**, choose **On the hold shelf**, **Waiting**, **Copies to pull**,
**Closed** or **All**. **Search holds** finds a patron's name or card number,
or a title. A hold is **Waiting**, **On the hold shelf**, **Borrowed**,
**Cancelled** or **Expired**.

Seeing holds takes `library.circulation.view`; placing, changing and
cancelling them, putting copies aside and clearing the shelf takes
`library.circulation.edit`.

## The reading room

Some copies are used only in the reading room. A patron asks for a copy,
staff fetch it, keep it at the desk, hand it out and take it back as often as
the patron needs, then return it to the shelf. The reading-room desk is
**Library › Reading room**.

### Place a request

1. On **Library › Reading room**, scan the patron's **Card number** and the
   copy's **Barcode**.
2. Optionally give **Needed on** (empty: as soon as it can be fetched) and
   **Notes**, such as the box or folder wanted.
3. Select **Place request**. It goes on the paging list.

A request is placed for one copy, for a patron whose registration is current
and who isn't blocked, while the copy is on the shelf. Requests from the
public catalog arrive marked **Requested online**.

### Take a request through its steps

Each request shows its next steps as buttons:

| Step | From | Copy's status after |
| --- | --- | --- |
| **At the desk** | To fetch | Awaiting pickup |
| **Hand out** | To fetch, or at the desk | In use |
| **Take back** | In use | Awaiting pickup |
| **Back to the shelf** | At the desk, or in use | Available |
| **Cancel** | To fetch, or at the desk | Available |

While a request is to be fetched, the copy is **Paged**. When you cancel, you
can give a reason, and tick **It was not on the shelf: mark the copy
missing**.

Each hand-out counts as a checkout in the reading-room statistics, and the
time until it is taken back as its usage time.

Under **Show**, choose **Open**, **To fetch**, **At the desk**, **In use** or
**Finished and cancelled**.

### The paging list

The paging list is what to fetch from the shelves, in the order you walk
them.

1. On **Library › Reading room**, select **Paging list**.
2. Choose the **Location** (and the locations inside it), or **Everywhere**.
3. Set **Needed by**: requests for this day or before, and those for no
   particular day.
4. Select **Print** to print call slips.
5. As you bring each copy back, mark it from the list.

### The sign-in register

Patrons sign in at the desk as they arrive and out as they leave. Going out
for lunch and back is a second visit.

1. On **Library › Reading room**, select **Sign-in register**.
2. Under **Sign a patron in**, scan their **Card number**, and select **Sign
   in**.
3. When they leave, select **Sign out** beside them under **In the reading
   room now**.

A patron signs in only while their registration is current and no block
stops them, and is signed in once at a time.

- **Left earlier…**: for someone who forgot to sign out. Give the time they
  left.
- **Sign everyone out**: at closing, signs out everyone still in, now.
  Someone left over from an earlier day counts only until the end of that
  day.
- **Delete**: only for a sign-in made by mistake, such as the wrong card. It
  isn't counted in the statistics.
- **Day**: shows the register for any day.

Seeing requests and the register takes `library.circulation.view`; placing
requests, every step, and signing in and out takes
`library.circulation.edit`.

## Fines and charges

What patrons owe the library, and what brings it down. Money is in the
library's currency, to the cent.

### Set the currency and the fines limit

1. Go to **Library › Settings** and find **Fines**.
2. Set the **Currency**: its three-letter code, such as USD, GBP, EUR or CAD.
3. Optionally set **Most a patron may owe**. A patron who owes this or more
   can't borrow, renew or place holds until they pay it down. Leave it empty
   for no limit.
4. Select **Save fine settings**.

Returning, and using the reading room, are never stopped by what a patron
owes. Changing these settings takes `library.manage`.

### How overdue fines are charged

A loan policy may name a fine policy. A loan under it that comes back late, or
is renewed late, is charged for the time it was overdue:

- By the day: each day after the due day, up to and including the day it
  came back, counts as one.
- By the hour: each hour, or part of one, after the due time counts as one.
- Closed time isn't counted, unless the policy counts closed days.
- A loan back within the grace period isn't fined at all. One back later is
  fined for all of it.
- One loan's overdue fines come to no more than the policy's most.

A fine is charged when the copy is checked in, or when an overdue loan is
renewed, and never twice for one due date. The fine policy as it is then
counts, and a charge never changes afterwards. A loan whose patron has been
deleted is never fined.

### Take a payment

1. On the patron's record, open **Fines and charges**.
2. Tick the charges the payment is for, or tick none to pay towards all they
   owe.
3. Select **Take a payment**.
4. Give the **Amount paid** and **Paid by** (cash, card, cheque or other), and
   optionally a **Receipt or transaction number** and a **Note**.
5. Select **Record payment**.

A payment covers the charges oldest first, and may be part of what is owed.
It is never more than is owed on the charges it covers: give change. The
ledger keeps no credit.

### Add a charge

For anything else: a lost card, a damaged copy, photocopies.

1. On the patron's record, under **Fines and charges**, select **Add a
   charge**.
2. Give the **Amount** and what it is **For**, and optionally the **Copy's
   barcode** if it is about a copy.
3. Select **Charge**.

### Waive or cancel a charge

- **Waive**: the library forgives some or all of the ticked charges, or of
  all they owe, oldest first. Give the **Amount** (empty: all of it) and
  **Why**, and select **Waive**.
- **Cancel charge**: for a charge made in error. Say **Why it was made in
  error**, and select **Cancel the charge**. A charge partly paid can't be
  cancelled: what was paid stays paid, and you can waive the rest.

### Give money back

When a lost copy comes back, what the patron paid on its refunded charges is
owed back to them until the library gives it back.

1. On the patron's record, under **Fines and charges**, select **Give money
   back**.
2. Give the **Amount given back** (empty: all of it) and **Given back by**,
   and optionally a receipt number and a note.
3. Select **Record giving it back**.

### Set off what is owed back against what they owe

A patron who is owed money back and also owes the library can have one put
towards the other. No money changes hands.

1. Select **Put it towards what they owe**.
2. Give the **Amount**, or leave it empty for as much as can be.
3. Select **Put it towards what they owe**.

What is owed back and what they owe both come down by the same amount, oldest
first on each side. The day's payments and refunds leave a set-off out.

### The Fines page

**Library › Fines** is the ledger of every charge.

- Under **Show**, choose **Owed**, **Settled**, **Owed back to patrons** or
  **All**. Under **Charges**, choose **Overdue fines**, **Lost copies**,
  **Processing fees** or **Other charges**.
- **Find** searches by patron, card number, title or barcode.
- Payments are taken on the patron's page. Each charge links there.
- **Payments and waivers** lists what came in and what was let go between two
  days (**From** and **To**; empty: today): payments by method, for counting
  the till, waivers, cancellations, lost copies back, money given back, and
  money owed back put towards charges.

Seeing charges takes `library.circulation.view`. Taking payments and adding
charges takes `library.circulation.edit`. Waiving, cancelling, giving money
back and setting off takes `library.circulation.manage`.

## Lost copies

### Declare a loan lost

When a copy isn't coming back:

1. On **Library › Loans**, find the loan and select **Declare lost**.
2. The dialog says what the patron will be charged. Select **Declare lost**.

The loan is fined for the time it was overdue until then, as if it had come
back. Then it is charged under its fine policy, as the policy is now:

- for the copy: its replacement cost, if the policy charges replacement costs
  and the copy has one; else the policy's charge for a lost copy, if it has
  one;
- the policy's processing fee, if it has one.

The loan ends. It no longer counts against the patron's limits, is no longer
overdue, and is fined no more. The copy is **Lost**. A loan under no fine
policy, or whose patron has been deleted, is charged nothing.

### Long-overdue loans declared lost automatically

If the fine policy has **Count as lost after (days)**, a loan still out that
many days after its due day is declared lost as if by staff, on the schedule,
within the hour once the day comes. The loan says it was declared lost
**Automatically**. The policy as it is then counts, so changing the days
changes when loans follow.

### When a lost copy comes back

Check it in as any copy: under **Check in**, or with **It came back** on the
loan in the **Lost** list. The copy is on the shelf again, or put aside for a
hold. The page says what happened to the charges:

- If it came back within the policy's refund days of being declared lost (or
  whenever, if there are none), the charge for the copy is refunded when the
  policy says so, and the processing fee when it says so.
- What is still owed on them is no longer owed.
- What was paid on them is owed back to the patron, until you give it back or
  set it off. See [Give money back](#give-money-back).
- What was waived stays waived. Overdue fines stand: the copy was late.
- Back too late for a refund, the charges stand.

A lost copy can't be given another status by hand. It is found by checking it
in, so that the patron's charges are settled. A lost copy checked in at a
self-check machine is found the same way, and money owed back is given back
at the desk.

## Notices

Madrona emails patrons about their loans and holds. There are four kinds,
each off until the library turns it on:

- **Ready to collect**: once, when a copy is put aside for the patron's hold,
  with the last day to collect it.
- **Due soon**: a set number of days before a loan's due day. Not for loans
  counted in hours, nor for a loan made on or after the day the notice would
  go.
- **Overdue**: on up to three days after the due day, one email each. A loan
  already past more than one of them gets only the latest, once. A loan whose
  fine policy declares it lost automatically is told on what day.
- **Lost**: once, when a loan is declared lost, by staff or automatically,
  with what the patron was charged and what is refunded if the copy comes
  back. Only for loans declared lost in the week before, so turning it on
  doesn't tell patrons of copies lost long ago.

### Turn notices on

1. Go to **Library › Settings** and find **Notices to patrons**.
2. Tick **When a copy is ready to collect** for that notice.
3. Set **Days before a loan is due (optional)**, 1 to 14, for the due-soon
   reminder.
4. Set **Overdue notices: days after the due day (optional)**: **First**,
   **Second** and **Third**, each 1 to 365 and different.
5. Tick **When a loan is declared lost** for that notice.
6. Optionally fill in **What every notice ends with**, such as the library's
   opening hours, address and telephone.
7. Select **Save notice settings**.

Changing these takes `library.manage`.

### When notices go

- The schedule makes and sends notices every 15 minutes, between 7 in the
  morning and 9 at night, library time.
- A patron's notices of one kind found together go in one email.
- Each notice goes once: for a hold once, for a loan once per due day and
  stage, so a renewed loan is told of its new due day.
- An email the mail service doesn't take is tried again on later runs, up to
  three times, while it is still true.
- Notices are sent only while email is on for the server. If it is off, the
  **Notices** page says so: ask whoever runs Madrona to turn it on.

### The Notices page

**Library › Notices** lists every notice made, newest first: what it was
about, and whether its email went. Under **Show**, choose **Sent**, **Not
sent**, **No email address** or **Waiting to be sent**, and filter by kind.

**Send now** makes and sends what is due at once, outside the sending hours
too. It takes `library.circulation.manage`.

### Patrons with no email address

A notice for a patron with no email address is listed as **No email
address**, for the desk to tell them another way: by telephone, or by letter.

To print letters:

1. On **Library › Notices**, find **Letters to print**.
2. Choose the **Paper**: **Letter** or **A4**.
3. Select **Print** with the number of letters, such as **Print 3 letters
   (PDF)**.
4. Print the PDF, fold each letter for a window envelope, and post them.

Each letter is for one patron and one kind of notice, says what the email
would have said, and places the patron's name and postal address for a window
envelope. The library's name and address from the organization's letterhead
settings go at the top. Only letters whose notices are still true are listed:
a copy brought back since needs no overdue letter.

Printing marks the letters printed, so they aren't printed twice by mistake.
A letter printed lately can be printed again with **Print again**. Printing
takes `library.circulation.manage`.

### Change the wording of notices

The library can put the subject, opening and closing of each kind of notice in
its own words. Emails and printed letters both use them.

1. Go to **Library › Settings**, find **Notices to patrons**, and then
   **Words**.
2. Choose the **Notice**: **Ready to collect**, **Due soon**, **Overdue: first
   notice**, **Overdue: second notice**, **Overdue: third notice** or
   **Counted as lost**.
3. Change the **Subject**, **Opening** and **Closing**.
4. Select **Preview** to see the notice as it would go, to a made-up patron
   about made-up copies. Nothing is saved or sent.
5. Select **Save words**.

To go back to Madrona's words, select **Use the standard words**.

Each notice greets the patron by name, then says your opening, lists the
copies with their days, links to their library account, then says your
closing and the footer. The greeting, the list, the days, the account link and
the amounts charged stay as Madrona writes them.

- **Subject**: one line, at most 200 characters. It never names the patron,
  because a subject shows on a phone's locked screen. `{library}` is the
  library's name.
- **Opening** and **Closing**: `{name}` is the patron's name, and `{library}`
  the library's. Leave either empty to say nothing there.
- Any other word in braces is refused when you save, so a typo such as
  `{nmae}` never reaches a patron.
- Words saved the same as Madrona's are kept as Madrona's, so they follow any
  change to them.

Example: Hillside Library's first overdue notice opens "A friendly reminder:
these are now a few days overdue." Its third notice opens more firmly, and its
closing asks the patron to call the desk.

Changing the words takes `library.manage`.
