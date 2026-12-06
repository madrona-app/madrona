# Accessibility Conformance Report: Library

**DRAFT. Not a conformance claim.** Based on VPAT® 2.5 (WCAG edition), WCAG 2.2 Level A and AA.
Every "Conformance Level" below is **Not evaluated** until the manual test pass
(docs/accessibility/screen-reader-test-script.md, workflows 17 to 21) has been run with JAWS on
Windows (Edge, Chrome), VoiceOver on iOS (Safari), keyboard only, and at 200%/400% zoom.
Fill each level only from recorded results, and record failures as failures.

- **Product:** Madrona Library: the staff Library app, the public library catalog, and patrons' library accounts
- **Version:** (record the exact commit tested)
- **Report date:** (date of the manual evaluation)
- **Contact:** (accessibility contact)
- **Evaluation methods:** automated checks (eslint-plugin-jsx-a11y recommended rules as build errors;
  axe-core via vitest-axe on rendered components; axe-core in a browser on every Library page, below);
  manual testing: the keyboard-only configuration of the test script's Library workflows (17 to 21) has
  been run, and what it found fixed (see Remarks); the screen reader configurations are pending.

## Terms
Supports; Partially Supports; Does Not Support; Not Applicable; Not Evaluated (VPAT 2.5 definitions).

## Table 1: Success Criteria, Level A and AA

| Criteria | Level | Conformance Level | Remarks and Explanations |
|---|---|---|---|
| 1.1.1 Non-text Content | A | Not evaluated | Known gap: spine-label and notice-letter PDFs are made for printing and are not tagged PDFs |
| 1.2.1 Audio-only and Video-only (Prerecorded) | A | Not evaluated |  |
| 1.2.2 Captions (Prerecorded) | A | Not evaluated |  |
| 1.2.3 Audio Description or Media Alternative (Prerecorded) | A | Not evaluated |  |
| 1.2.4 Captions (Live) | AA | Not evaluated |  |
| 1.2.5 Audio Description (Prerecorded) | AA | Not evaluated |  |
| 1.3.1 Info and Relationships | A | Not evaluated | Automated: a record's heading read its title and its type or number run together ("The River at NightBook"); fixed in the shared record header (also used by Collections). Keyboard pass: the public catalog and record pages had no main landmark; they have one now |
| 1.3.2 Meaningful Sequence | A | Not evaluated |  |
| 1.3.3 Sensory Characteristics | A | Not evaluated |  |
| 1.3.4 Orientation | AA | Not evaluated |  |
| 1.3.5 Identify Input Purpose | AA | Not evaluated |  |
| 1.4.1 Use of Color | A | Not evaluated |  |
| 1.4.2 Audio Control | A | Not evaluated |  |
| 1.4.3 Contrast (Minimum) | AA | Not evaluated | Automated: axe found the terracotta text colour #B0533A at 4.33:1 on the page background (#F0EDE6); Library text now uses #8A4329 (6.16:1 there, 6.56:1 on cards); icons keep #B0533A (non-text, 3:1). No axe contrast findings since |
| 1.4.4 Resize Text | AA | Not evaluated |  |
| 1.4.5 Images of Text | AA | Not evaluated |  |
| 1.4.10 Reflow | AA | Not evaluated | Automated: no page-level horizontal scrolling at 320 CSS px on any of the 38 Library pages checked; wide tables scroll inside focusable regions |
| 1.4.11 Non-text Contrast | AA | Not evaluated |  |
| 1.4.12 Text Spacing | AA | Not evaluated |  |
| 1.4.13 Content on Hover or Focus | AA | Not evaluated |  |
| 2.1.1 Keyboard | A | Not evaluated | Automated: the circulation statistics tables scroll horizontally and are now focusable regions, so they scroll by keyboard |
| 2.1.2 No Keyboard Trap | A | Not evaluated |  |
| 2.1.4 Character Key Shortcuts | A | Not evaluated |  |
| 2.2.1 Timing Adjustable | A | Not evaluated |  |
| 2.2.2 Pause, Stop, Hide | A | Not evaluated |  |
| 2.3.1 Three Flashes or Below Threshold | A | Not evaluated |  |
| 2.4.1 Bypass Blocks | A | Not evaluated |  |
| 2.4.2 Page Titled | A | Not evaluated | Every Library page is titled by its main heading: "Loans · Library · Madrona", "The River at Night · Library catalog" |
| 2.4.3 Focus Order | A | Not evaluated | Keyboard pass: focus was left on the page when a control that had it went away: opening a page from a form, in-place forms opening and closing, a last renewal, a cancelled hold or request, a confirmation closing onto a disabled button. Each now puts focus on the form's first field, back on its button, or on what happened; a changed page puts it on the page's heading (or says the page's title, where focus is still on a menu link), and anything else leaves it on its section's heading |
| 2.4.4 Link Purpose (In Context) | A | Not evaluated |  |
| 2.4.5 Multiple Ways | AA | Not evaluated |  |
| 2.4.6 Headings and Labels | AA | Not evaluated | Keyboard pass: on Copy a record, every result's "Add to the catalog" button and "MARC record" disclosure had the same name; each now names its record |
| 2.4.7 Focus Visible | AA | Not evaluated |  |
| 2.4.11 Focus Not Obscured (Minimum) | AA | Not evaluated |  |
| 2.5.1 Pointer Gestures | A | Not evaluated |  |
| 2.5.2 Pointer Cancellation | A | Not evaluated |  |
| 2.5.3 Label in Name | A | Not evaluated | Automated: the shelving-location "Add inside" buttons were named "Add a location inside …"; their names now begin with the visible text. Keyboard pass: "Record their agreement" was named "Record consent: …"; it now begins with its visible text |
| 2.5.4 Motion Actuation | A | Not evaluated |  |
| 2.5.7 Dragging Movements | AA | Not evaluated |  |
| 2.5.8 Target Size (Minimum) | AA | Not evaluated |  |
| 3.1.1 Language of Page | A | Not evaluated |  |
| 3.1.2 Language of Parts | AA | Not evaluated |  |
| 3.2.1 On Focus | A | Not evaluated |  |
| 3.2.2 On Input | A | Not evaluated |  |
| 3.2.3 Consistent Navigation | AA | Not evaluated |  |
| 3.2.4 Consistent Identification | AA | Not evaluated |  |
| 3.2.6 Consistent Help | A | Not evaluated |  |
| 3.3.1 Error Identification | A | Not evaluated |  |
| 3.3.2 Labels or Instructions | A | Not evaluated |  |
| 3.3.3 Error Suggestion | AA | Not evaluated |  |
| 3.3.4 Error Prevention (Legal, Financial, Data) | AA | Not evaluated |  |
| 3.3.7 Redundant Entry | A | Not evaluated |  |
| 3.3.8 Accessible Authentication (Minimum) | AA | Not evaluated |  |
| 4.1.2 Name, Role, Value | A | Not evaluated |  |
| 4.1.3 Status Messages | AA | Not evaluated |  |

Note: WCAG 2.2 removed 4.1.1 Parsing; it is not reported.

## Automated evidence at the time of drafting

- **axe-core 4.14.1 in a browser**, run against the running app (Chromium, the local preview with a sample library), with the WCAG 2.0, 2.1 and 2.2 A and AA rules:
  - every Library staff page: 35 routes, among them a record, a patron and an inventory;
  - the public library catalog: the search page, a search, a record, and the account sign-in.

  At 1280 CSS px wide, the first run found colour contrast on 9 pages, "label in name" on one, and wide tables not reachable by keyboard on one. Each was fixed (see Remarks), and a second run found no violations on any of them. Nine of the pages were also checked at 320 CSS px wide: no violations.
- **Reflow:** at 320 CSS px wide, none of the 38 pages (35 staff, 3 public) scrolls sideways as a page.
- **Component tests:** Library components and pages call axe-core (checkA11y) in their tests, which run in CI.
- **jsx-a11y:** 0 errors across the frontend (rules enforced as errors). Exceptions are per line with a reason.

Automated checks cover only part of WCAG. They do not tell whether a task is efficient with a screen reader, whether focus lands sensibly after an action, or whether announcements make sense: the manual pass does.

## Known issues (to confirm or close in manual testing)
See the Remarks column. These are recorded so the evaluation starts from them, not as final results.
