# Screen reader test script: core workflows

A manual script for testing the staff interface and the public portal with
assistive technology. It complements the automated checks (axe-core in the
component tests, jsx-a11y lint rules); those cannot tell whether a task is
*efficient* for a blind user, and this script can.

## Configurations

Run every workflow in each of these, in this order:

| # | Screen reader | Platform | Browser |
|---|---|---|---|
| A | JAWS (current release) | Windows 11 | Edge |
| B | JAWS (current release) | Windows 11 | Chrome |
| C | VoiceOver | iOS (current) | Safari |
| D | Keyboard only, no screen reader | any | any |

Then, when time allows: NVDA + Firefox/Chrome, Narrator + Edge, VoiceOver on
macOS + Safari, 200% and 400% zoom (reflow at 320 CSS px), and Windows high
contrast / forced colours.

## How to record results

For each workflow and configuration, record:

- **Pass / Fail / Pass with difficulty.** "Pass with difficulty" means the
  task was completed but was slow or confusing. Treat it as a defect.
- **Time taken**, roughly.
- **What was announced** at each numbered check, when it differed from what
  is expected.
- **The WCAG 2.2 success criterion** a failure relates to (for example 1.3.1,
  2.1.1, 2.4.3, 2.4.7, 3.3.1, 4.1.2, 4.1.3), if you can tell.

Use the results table at the end. Results feed the Accessibility Conformance
Reports. Record only what was actually observed, failures included.

Start each workflow signed in as the role shown, at the Collections home
page (the Library workflows: the Library app), with the screen reader's
default verbosity.

---

## Staff interface

### 1. Sign in and reach the main content
Role: any.
1. Open the sign-in page. Check: the page title and the "Email" and "Password" fields are announced with their labels.
2. Submit with the password empty. Check: the error is announced, and focus or the virtual cursor is placed on it.
3. Sign in. Check: the page title changes and is announced; a "Skip to main content" link is the first thing reached by Tab, and it moves focus into the main content.
4. Check: the headings list (JAWS Insert+F6; VoiceOver rotor, Headings) shows one level 1 heading naming the page.

### 2. Create an object record
Role: cataloguer.
1. Go to Objects and choose "New object". Check: the form fields have their labels announced, and required fields say "required".
2. Leave Object number empty and save. Check: the error is announced and is associated with the field (it is read when the field gets focus).
3. Enter a number and a title, and save. Check: the save is announced (status message) without moving you unexpectedly.

### 3. Catalogue with controlled terms
Role: cataloguer.
1. In the object record, open Subjects and add a subject. Check: the autocomplete announces itself as a combo box, says when suggestions are available and how many, and arrow keys move through options that are read aloud.
2. Search "braille" and choose a Library of Congress subject heading. Check: the chosen term and its source are announced, and the saved value shows on the record.
3. If strict vocabulary is switched on for the field, type a term that is not in the vocabulary. Check: you are told why it cannot be added.

### 4. Attach a file and write its alternative text
Role: cataloguer.
1. In the object's Media section, upload an image, a `.brf` braille file and a `.html` file. Check: the file chooser is labelled, and upload progress and completion are announced.
2. Open the image's media record and choose Edit. Check: Title, Description, Alt Text, Caption, Credit, Copyright Notice and Preferred Citation are each announced with their label.
3. Enter alternative text and a preferred citation, and save.
4. Open the `.html` attachment. Check: it downloads rather than opening as a web page.

### 5. Add an external link
Role: cataloguer.
1. In "Citations & References", in edit mode, choose "Add external link". Check: focus moves to "Link 1 web address" and "Link 1 added" is announced.
2. Enter `javascript:alert(1)`. Check: the field is announced as invalid with the reason.
3. Enter a Wikipedia address and a label, then leave edit mode. Check: the link is read as "<label>, opens in a new tab".
4. Remove the link. Check: the Remove button names the link it removes, focus returns to "Add external link", and the removal is announced.

### 6. Set record flags
Role: cataloguer.
1. In the "Record status" region, find Flags. Check: it is announced as a group named "Flags", and each flag is a checkbox with its name and description.
2. Tick "Heavy". Check: "Flags saved: Heavy" is announced.
3. Check: any flag set automatically by a completeness rule is read as text, not offered as a checkbox.

### 7. Submit a record for review (intern)
Role: intern.
1. In "Record status", find "Review: …". Choose "Submit for review" without choosing a reviewer. Check: the Reviewer field is announced as invalid with "Choose who should review this record", and has focus.
2. Choose a reviewer, add a note, and submit. Check: "Submitted for review. <name> has been notified." is announced, and focus moves to the heading "Review: In review".

### 8. Review a record (reviewer)
Role: archivist (the reviewer chosen in 7).
1. Open notifications. Check: there is a notification naming the record, and opening it reaches the record.
2. Also open Work → Approvals. Check: the record is listed as awaiting you.
3. On the record, choose "Request changes" and submit without notes. Check: the notes field is announced as invalid and has focus.
4. Enter notes and submit. Check: the outcome is announced; "Review history" lists the decision, who made it, when, and the notes.
5. As the intern, check that a notification reports the requested changes and that the decision form is not offered to the intern.

### 9. Completeness rules and publishing
Role: administrator, then archivist.
1. Collections settings → Flags & Completeness. Add a rule "Ready to publish" requiring Title, Brief description and Alternative text on every image, marked "Required before a record can be published". Check: each requirement row's controls are named "Requirement 1 field", "Requirement 1 check", and so on.
2. Choose "Re-check all records". Check: the number of records checked is announced.
3. On a record that does not meet the rule, find "Completeness rules". Check: the rule is read as "not met" with the list of what is missing.
4. Turn on "Published to public portal". Check: it is announced as a switch with its on/off state; the attempt fails and the reason is announced.
5. As a user without the publish permission, check that the publication state is read as text ("Public portal: Not published"), not as a control.

### 10. Record a location change
Role: registrar.
1. On an object, record a movement to a new location. Check: the location picker can be operated by keyboard, its options are read, and the result is announced.
2. Check: the new current location is read on the record.

### 11. Inventory: random spot-check list and bulk update
Role: registrar.
1. Open an audit campaign with a target location and the sampling method "Random", sample size 10. Choose "Generate check list". Check: the result count is announced and the table has a caption and column headers that are read with each cell (JAWS Ctrl+Alt+arrows; VoiceOver rotor, Tables).
2. Mark one row "Found", one "Not found" and one "Wrong location". Check: each button names its object, its pressed state is announced, and each change is announced.
3. Select the "Wrong location" rows and run "Update current location to the found location". Check: the selection count is announced; the preview and the result are announced.

### 12. Researcher visit log
Role: registrar.
1. Create a research visit with a researcher, a date and a purpose, and add two objects used. Check: fields are labelled, and adding and removing objects is announced, with focus placed sensibly.
2. On one of those objects, check that the visit is listed under research visits.

### 13. Find a record by faceted search
Role: any staff.
1. Search for a term and apply two facets. Check: the result count is announced after each change; facet checkboxes are labelled with their value and count.
2. Move from the result list to a record and back. Check: the search, facets and position are kept.

### 14. Export a report
Role: any staff.
1. Generate the Object Record Sheet for an object with an image and attachments. Check: "Export format" is a radio group, accessible formats come first, and each option is labelled.
2. Download "Accessible web page (HTML)" and open it. Check: one level 1 heading, sections as level 2, the image's alternative text is read (not "Primary image"), the attachments table has column headers, and "Attachments" lists the file names.
3. Download "Word document" and "Plain text" and open each with the screen reader. Check: Word headings appear in the headings list and table header rows repeat; the text file reads as labelled lines.

### 15. Import a spreadsheet through Bridge
Role: administrator.
1. Bridge → Connectors → "Upload a spreadsheet". Choose a `.xlsx` file. Check: the file input is labelled with the accepted types, and upload progress and the preview result are announced.
2. Check: the preview table has a caption and column headers; the sheet selector and header row field are labelled.
3. Map Object number and Title and create the source.

## Public portal

### 16. Search, breadcrumbs, permalink and export
Role: public visitor (signed out).
1. Search the portal and apply a facet. Check: the result count is announced; the breadcrumb is a navigation landmark named "Breadcrumb" with the current page marked.
2. Use "Copy link to these results", open the copied address in a new tab. Check: the same results and facets appear.
3. Open an object. Check: the breadcrumb leads back to the exact results; the metadata is read as label/value pairs; images have meaningful alternative text; the preferred citation and external links are read.
4. Download the results as CSV. Check: the control says how many results it downloads.

## Library

Start each Library workflow in the Library app (its own navigation), signed in
with the Library role shown. On arriving at each page, check that the page
title read is the page's heading followed by "Library · Madrona"; in the
public catalog, followed by "Library catalog".

### 17. Lend and take back at the desk
Role: Circulation staff.
1. Library → Loans. Check: focus starts in the "Patron's card" field. Type a patron's card number and press Enter. Check: the patron's name and how they stand (what is on loan, overdue, owed) are announced; focus stays in the field, which is now "Copy's barcode". Type a copy's barcode and press Enter. Check: the result (due date, or why the loan was refused) is announced without moving focus, and the field is empty, so the next barcode can be scanned.
2. Check the copy in by its barcode. Check: the result is announced, including a fine charged or a hold the copy is now kept for.
3. In the loans list, renew a loan. Check: each button names its title ("Renew The River at Night"), and the new due date is announced.

### 18. Copy a record from the Library of Congress
Role: Cataloger.
1. Library → Copy a record. Search by ISBN. Check: the search field is labelled; the result count and each result's title, author and date are read.
2. Open the MARC record of a result, then copy it into the catalog. Check: the disclosure ("MARC record") says whether it is expanded; the new record's page is announced by its title.
3. On the record, add a holding and a copy with a barcode. Check: every field is labelled, errors are announced next to their field, and the saved state ("Saved") is announced.

### 19. Search the public catalog and place a hold
Role: patron (signed out, then signed in).
1. Open the library catalog and search for a title. Check: the result count is announced; facets are labelled with their value and count; each result's availability is read with it.
2. Open a record. Check: the copies table has column headers read with each cell; each copy's status is read in words, not by colour.
3. Sign in to the library account and place a hold. Check: the sign-in form is labelled and errors are announced; the hold's confirmation, and later its place in the queue on the account page, are read.

### 20. Take an inventory
Role: Library administrator.
1. Library → Inventory. Start an inventory of a shelving location. Check: the range fields are labelled and their purpose explained.
2. Scan (type) barcodes one after another. Check: each scan's outcome (on the shelf; on loan or another status; shelved in the wrong place; not a known barcode) is announced, and focus stays in the barcode field.
3. Close the inventory and list the copies not seen. Check: the list has a caption and column headers; marking them missing asks for confirmation and announces the result.

### 21. Record a patron's consent to sharing their data
Role: Library administrator.
1. Open a patron, then "Sharing their data". Check: each organization is read with what it gets the data for and whether the patron agreed.
2. Record their agreement on a signed form, with a note, then withdraw it. Check: the form is labelled; each change is announced; "Consents withdrawn" says whether it is expanded.
3. Library → Sharing patron data. Filter the log by organization. Check: the filters are labelled; the entry count is announced; the log table has column headers.
4. Library → Who saw patrons' details. Filter by staff member and by what was seen, then download the log. Check: the filters are labelled; the entry count is announced; each row's staff member is read as its row header; the download is announced. On the patron's page, open "Who saw their details". Check: the table has a caption and column headers.

## Interlibrary loan

Start in Library › Interlibrary loan, signed in with the role shown, with at
least three libraries whose catalogs can be searched. On arriving at each page,
check that the page title read is the page's heading followed by "Interlibrary
loan · Madrona"; on readers' pages, followed by the group's name.

### 22. Search every library and ask for something
Role: Interlibrary loan staff, on the staff of a library that borrows.
1. Search libraries. Search for a title. Check: how many titles were found is announced once the libraries have answered; a catalog that couldn't be searched is named; each "Request" button is described by its title.
2. Narrow the titles down to those in now. Check: each tick box is read with its group and how many it would leave; the new count is announced.
3. Select Request. Check: focus moves to the name under "Who it's for".
4. In "Libraries to ask, in this order", move a library down and take one out. Check: each button names its library; each change is announced.
5. Place the request. Check: that it has been placed is announced, focus is on the link to it, and opening it reads its heading.

### 23. Lend something and scan it in and out
Role: Interlibrary loan staff, on the staff of the libraries borrowing and lending.
1. Requests › Lending. Show those to do. Check: the table has a caption or name and column headers; a table too wide for the window scrolls with the arrow keys.
2. Open a request to answer, and select "We've sent it". Check: focus moves to the form's first field; after saving, where the loan now is is announced and focus isn't lost.
3. Scan in and out. Choose "Things we borrowed have arrived" and type loan numbers one after another, one of them wrong. Check: each result is announced, why the wrong one was refused included, and focus stays in the box.
4. Undo one. Check: the button names its loan, and that it was undone is announced.

### 24. Keep a library's entry and its lender lists
Role: Interlibrary loan administrator.
1. Libraries. Open one and change its entry. Check: every field is labelled, with its hint; "Saved" is announced and focus goes back to the button that opened the form.
2. Under whom it borrows from, add a library to ask first and one never to ask. Check: the lists are read as groups with their names; each change is announced.
3. Add a day the library is closed, and someone to its staff. Check: as in step 1.

### 25. A reader asks, and follows what they asked for
Role: reader (signed out).
1. Open the group's readers' page, choose a library and search. Check: the number of titles is announced; each "Ask for it" is described by its title; a title the reader's own library has in is read as such.
2. Select "Ask for it" and send the form without a name, then filled in. Check: focus moves to the first field; what is missing is announced and focus goes to its field; that it has been asked for is announced, with focus on "See where it is".
3. Open the request. Check: its heading is read; the stages are read as a list with the current one marked.
4. Select "I don't want it any more". Check: the question is read with its buttons; after "Yes, cancel it", "Cancelled" is announced.

---

## Results

| Workflow | A JAWS+Edge | B JAWS+Chrome | C VoiceOver iOS | D Keyboard | Notes / criteria |
|---|---|---|---|---|---|
| 1 Sign in | | | | | |
| 2 Create object | | | | | |
| 3 Controlled terms | | | | | |
| 4 Attach file, alt text | | | | | |
| 5 External link | | | | | |
| 6 Record flags | | | | | |
| 7 Submit for review | | | | | |
| 8 Review a record | | | | | |
| 9 Completeness and publishing | | | | | |
| 10 Location change | | | | | |
| 11 Inventory spot check | | | | | |
| 12 Visit log | | | | | |
| 13 Faceted search | | | | | |
| 14 Export a report | | | | | |
| 15 Spreadsheet import | | | | | |
| 16 Public portal | | | | | |
| 17 Library: desk | | | | Pass | Check-out, refusals, check-in and renewals announced in the status region; focus stays in the barcode field |
| 18 Library: copy cataloguing | | | | Pass with difficulty (fixed) | Every result's buttons had the same name (2.4.6); opening the copied record left focus on the page (2.4.3) |
| 19 Library: public catalog and hold | | | | Pass with difficulty (fixed) | No main landmark on the catalog and record pages (1.3.1); the hold form, a last renewal and cancelling a hold left focus on the page (2.4.3) |
| 20 Library: inventory | | | | Pass with difficulty (fixed) | After marking copies missing, focus was left on the page: the button it returned to was disabled (2.4.3) |
| 21 Library: patron consent | | | | Pass with difficulty (fixed) | "Record their agreement" was named "Record consent: …" (2.5.3); the consent and organization forms left focus on the page when they opened and closed (2.4.3) |
| 22 Interlibrary loan: search and ask | | | | Pass with difficulty (fixed) | Every page was titled "Madrona" (2.4.2); the edges of fields and the focus ring were too faint (1.4.11) |
| 23 Interlibrary loan: lend and scan | | | | Pass with difficulty (fixed) | The form a button opened was below the other buttons and left focus on its own (2.4.3); tables too wide for the window couldn't be scrolled with the keys (2.1.1) |
| 24 Interlibrary loan: a library's entry | | | | Pass | Focus goes into each form and back to its button; "Saved" announced |
| 25 Interlibrary loan: a reader | | | | Pass | The question asked before cancelling wasn't tied to its buttons (1.3.1): fixed, for configurations A to C to check |

Tester: ______  Date: ______  Screen reader versions: ______  Browser versions: ______

Configuration D for workflows 17 to 21 was run on 5 and 6 December 2026, and for 22 to 25 on 8 December
2026, in Chromium, with keys only
(Tab, Shift+Tab, Enter, Space, arrows and letters), checking after each step where focus was, that it
was visible, and what the status and alert regions said. "(fixed)" means the defect was fixed in the
same change and the step passed when run again; configurations A to C are still to run.
