# Privacy

What a patron borrows is theirs to keep private. This page covers loans and
holds that stop naming the patron, the log of who saw patrons' details, the
log of patron data shared, and the borrower code the statistics use.

- [Loans and holds that stop naming the patron](#loans-and-holds-that-stop-naming-the-patron)
- [The log of who saw patrons' details](#the-log-of-who-saw-patrons-details)
- [The sharing and disclosure log](#the-sharing-and-disclosure-log)
- [The borrower code used by the statistics](#the-borrower-code-used-by-the-statistics)

## Loans and holds that stop naming the patron

A loan that has ended, and a hold that has closed, stop naming the patron
after a time the library sets. This is anonymization.

### Set when

1. Go to **Library › Settings** and find **Privacy**.
2. Under **When a loan or hold stops naming the patron**, choose:
   - **Within the hour after it ends** (the default);
   - **A number of days after it ends**, and give the **Days after it ends**
     (1 to 3650);
   - **Never: keep each patron’s history**.
3. Select **Save privacy setting**.

Changing it takes `library.manage`.

### What happens

The privacy run happens every hour, for every library, whether or not the
Library app is on.

- The loan's patron is cleared. The same for a hold.
- The notices sent about them stop naming the patron too.
- The loan keeps what the statistics count: what was lent, when and where,
  the patron's category when it was lent, and the borrower code. See
  [The borrower code](#the-borrower-code-used-by-the-statistics).

Lists then show such a loan or hold without a patron.

### What waits

- A loan with a charge still owed, or money still owed back to the patron,
  keeps naming the patron until it is settled. The next run after that takes
  it.
- A loan declared lost whose copy hasn't been found keeps naming the patron:
  it is the record of who has the copy.

### What is kept as it is

- **Charges** keep naming the patron, and what each was for. They are the
  library's accounts, so a loan that was fined can still be found from its
  charge.
- **Reading-room requests** and the **sign-in register** are left as they
  are, as special collections keep records of use for the security of their
  collections.
- Lending or renewing for another organization at its self-check account is
  in the data-sharing log, by the day. See [The sharing and disclosure log](#the-sharing-and-disclosure-log).

Past loans loaded from another system come in already anonymized. See
[Moving from another system](moving-from-another-system.md#step-5-past-loans).

## The log of who saw patrons' details

Each time a member of staff is shown a patron's details, the log says who,
whose, what and on what day.

### What is logged

- **Who**: the member of staff.
- **Whose**: the patron.
- **What**: **Their record**, **The list of patrons**, **Their loans**,
  **Their holds**, **Their reading-room requests**, **What they owe**,
  **Notices to them**, **The sign-in register**, **Their blocks**, **Their
  consents and data shared**, **Changes to their record**, **A report**, or
  **This log**.
- **The day**, in the library's time zone, with how many times that day. A
  day, not a time: a time could be matched to a loan made then, and tell whose
  it was after the loan stops naming them.

"Shown" means sent to the staff member's screen. Every patron named on a page
of a list counts, not only one opened: a list of loans names its patrons as
much as a patron's record does. A report counts only when it shows the
patron's name or card number.

If a showing can't be logged, it isn't shown.

### What isn't logged

- Staff acting for a patron: lending, taking back, renewing, placing a hold,
  taking a payment. The loan or the charge records what was done.
- The patron reading their own account in the public catalog.
- Self-check machines. Machines another organization runs are in the
  [sharing and disclosure log](#the-sharing-and-disclosure-log).
- What was searched for. A search by name names someone who may not be a
  patron at all.

### See the log

1. Go to **Library › Who saw patrons' details**.
2. Narrow it with **Staff member**, **What**, **From** and **To the end of**.
3. Select **Download (CSV)** for a file.

The log is newest day first, with the **Day**, the staff member, the
**Patron**, **What**, and **Times that day**. A patron's record has its own
**Who saw their details** section, with a link to all of it.

Seeing the log is logged too, as **This log**. Downloading it is also logged
as patron data downloaded.

The log is for the library's administrators: it takes `library.manage`.

### How long it is kept

1. Go to **Library › Settings** and find **Privacy**.
2. Under **How long the log of who saw patrons' details keeps**, choose **For
   a number of days** and give the **Days** (1 to 3650), or **For good**.
3. Select **Save how long the log keeps**.

The default is 365 days. Days older than that are deleted by the hourly
privacy run. Changing it takes `library.manage`.

## The sharing and disclosure log

Patron data goes to another organization only with the patron's consent, and
every time is logged. Downloads of patron data for the library's own use are
logged too. To list the organizations and record consent, see
[Consent and sharing](patrons.md#consent-and-sharing-patron-data-with-other-organizations).

### What is logged

- **Over SIP2**: each time a self-check account another organization runs is
  told about a patron, or acts for them. The log says the organization, the
  account, the patron, what, and the library's day: once a day for each kind
  of message. The day, not the moment, for the same reason as above.
- **Downloads by staff**: who, what, and how many patrons:
  - a file of patrons for an organization (**Who agrees (CSV)**) holds only
    the patrons who agreed to it, and is logged once for each of them, so
    each patron's record says it went there;
  - a file of patrons for the library's own use (**Download as CSV** on the
    **Patrons** page) is logged once;
  - a report naming patrons, downloaded, is logged as for the library's own
    use;
  - a download of the log of who saw patrons' details is logged too.

An account another organization runs is told nothing about a patron who
hasn't agreed, not even that their card is valid, so there is nothing to log
for them.

### What isn't a disclosure

Staff, or the patron, reading the patron's record in Madrona. Staff shown it
are in the [log of who saw patrons' details](#the-log-of-who-saw-patrons-details),
and changes to it are in its change history.

### See the log

1. Go to **Library › Sharing patron data**, and find **What went where**.
2. Narrow it with **To** (an organization, or **The library's own use**),
   **How** (**Told over SIP2** or **Downloaded**), **From** and **To the end
   of**.

It is newest first. A patron's record shows their part of it under
**Sharing their data**, in **What of their data went where**.

Seeing the log takes `library.patrons.view`.

## The borrower code used by the statistics

The circulation statistics count active borrowers: each patron once. After a
loan stops naming its patron, a code tells one borrower from another without
saying who.

- The code is worked out from the organization and the patron, with a secret
  that is not in the database. It can't be turned back into the patron.
- All of one patron's loans share it, so the statistics count them once.
- A loan gets its code only when it stops naming the patron. No loan that
  names a patron holds their code, so their open loans don't lead to the
  ones that no longer name them.
- A loan with a charge on it, which the accounts tie to the patron anyway,
  gets a second code of the patron's, used only for fined loans.
- A loan made or renewed for another organization at its self-check account,
  and not fined, gets no code, and counts as a borrower of its own.

So a patron with fined loans in a period counts as two borrowers in it, and
once more for each loan made for another organization.

If whoever runs Madrona changes the server's secret key, new codes start: a
patron who borrowed on both sides of the change counts twice in a period that
spans it.

Past loans loaded from another system get the code of the patron with the
same card number here, so they count once with that patron's later loans. The
card number itself isn't kept.
