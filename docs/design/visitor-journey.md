# From visitor to member: the guide, the collection and the people who come

Design, December 2026. Part of it is built (see [What exists today](#what-exists-today)); the rest is proposed, in the order of the [build plan](#build-plan).

- [The idea](#the-idea)
- [A visit, start to finish](#a-visit-start-to-finish)
- [Who the visitor is](#who-the-visitor-is)
- [Interests, in the catalog's own terms](#interests-in-the-catalogs-own-terms)
- [Reaching them](#reaching-them)
- [Rules](#rules)
- [What exists today](#what-exists-today)
- [Build plan](#build-plan)
- [Decisions to make](#decisions-to-make)
- [How we'll know it works](#how-well-know-it-works)

## The idea

Most people who walk through a museum are strangers to it. One person in a family buys the tickets, often through another company's website, and at a free museum nobody buys anything at all. The museum can't thank them, invite them back or ask them to join.

The guide changes that. In the gallery, a visitor scans a label and asks about what is in front of them, and the guide answers from the museum's own catalog. For the first time, the museum has a one-to-one conversation with that person, about its collection.

Madrona holds both halves: the catalog and the guide. So it can record a visitor's interest in the museum's own terms (this painter, that period, those textiles) rather than as a purchase. A ticketing system knows someone bought two adult tickets on a Saturday. Madrona can know they spent twenty minutes with the river paintings and asked who taught the painter. That is something to write to them about, and what turns a visitor into a member.

## A visit, start to finish

1. **At the door.** A ticket confirmation email, or a member card, carries a link to the guide. A free museum puts a QR code at the entrance and on labels. There's no app and no account.
2. **In the gallery.** The visitor scans a label. The guide already knows the object and answers from the catalog: who made it, where it came from, what is related, on view or in storage. Each object they open and each question they ask is tied to a catalog record.
3. **Leaving.** The guide asks one question: *email you what you saw?* The summary has the objects, with images, the visitor's questions with their answers, related works, and what's coming up that matches. The visitor gives an email because they get something for it.
4. **Afterwards.** If they agreed, the museum writes when something in the collection matches what they cared about: a new acquisition by an artist they asked about, a talk on that period, a favourite object going on loan. The membership offer comes in the same email: today's admission counts toward membership if they join within a set number of days.
5. **Next time.** A member's card opens the guide already signed in. It remembers what they liked and points them to what they haven't seen.

## Who the visitor is

A visitor moves from one state to the next only by doing something themselves.

| State | How Madrona recognizes them | What the museum can do |
|---|---|---|
| **Anonymous** | A session in the browser, from a label scan or the museum's site | Answer their questions; count interests across all visitors |
| **Ticket holder** | The guide link in their ticket email, which carries the order reference | Tie the visit to the purchase. Buying a ticket isn't consent to marketing. |
| **Opted in** | The email they gave, with the consent they chose | Send the visit summary; if they agreed, write about their interests and offer membership |
| **Member** | Their member card or sign-in | Recognize and remember them; member places and prices at events |

A *portal account* (`backend/app/models/portal_members.py`) is not a membership. It is a free sign-in for saving collections on the public site. A member is someone with a membership record: a level, dates, and what they paid.

## Interests, in the catalog's own terms

An interest is a link from a visitor to a catalog record, with how it came about and when:

- **from an object:** its creators, periods or styles, places, subjects, materials and exhibitions;
- **how:** scanned its label, opened it on the site, asked the guide about it, saved it, came to an event about it;
- **weight:** asking counts for more than opening; recent counts for more than old.

Interests are what staff see and what messages are matched on. They are links to records the museum already keeps, not words pulled out of a chat. So they mean the same to the museum as its catalog does, they stay correct when a record is corrected, and a visitor can read them back.

Library patrons are never part of this. Their loans are not interests, and Library data doesn't join visitor data (see [Library privacy](../library/privacy.md)).

## Reaching them

Everything here goes only to visitors who agreed to it, and every message has a one-step way to stop.

- **The visit summary.** It's sent once, after the visit, to the email the visitor gave for it. On its own it is not consent to anything more.
- **The membership offer.** It's in the summary, if the museum has memberships. The museum sets the admission credit and how long it lasts.
- **Messages when the collection changes.** These go to visitors whose interests match:
  - an acquisition published;
  - an exhibition opening;
  - an event created;
  - an object going out on loan or coming back.

  Staff choose which kinds of message go out automatically and which they approve first. Each visitor gets at most one message a week (a museum setting).
- **Lists for staff.** These are plain rules anyone can read. Examples: "opted-in visitors who came three or more times this year and aren't members", or "opted-in visitors interested in this exhibition's artists". Staff can download a list, send to it, or sync it to the museum's own email service (Mailchimp first). A list includes only people who agreed to hear from the museum.

## Rules

These hold for every part of the build.

1. **Anonymous by default.** Nothing is tied to a person until they act: scan a ticket link, give an email, sign in.
2. **Two separate consents, neither ticked in advance:**
   - *send me a summary of this visit*;
   - *keep me posted about things I'm interested in*.

   A ticket purchase counts as neither.
3. **Chats don't last; interests last only as long as wanted.**
   - Guide conversations are deleted after `AGENT_VISITOR_RETENTION_DAYS` (90 by default).
   - Interests are kept while the visitor stays opted in, and are deleted after a set time with no visits (a museum setting).
4. **Visitors can see and erase everything.** A visitor can read their interests and their visits. Erasing removes their visitor record, visits, interactions, interests, conversations and email.
5. **No machine scoring of people.** Lists are rules that staff can read and change. The guide answers questions; it doesn't rate visitors.
6. **Visitor data stays with the museum.** It goes out only to a service the museum connects, and only for people who agreed: for example, a Mailchimp audience.
7. **The cost is fixed.** Free museums are the ones that know their visitors least. For them the guide has to cost a fixed amount, not a charge per question. Visitor conversations run on a model provider with a fixed cost.

## What exists today

On `main`:

| Piece | Where |
|---|---|
| The guide knows the object being looked at, and answers from the catalog | `frontend/src/pages/discover/components/VisitorChatWidget.tsx`, `frontend/src/hooks/useVisitorChat.ts`, `backend/app/services/agent_service.py` |
| Label QR codes, single and as a PDF sheet of labels | `frontend/src/pages/guide/GuideQrKitPage.tsx` |
| Visitors, visits and what they did; `Visit.ticket_id` set aside for tickets; source `ticket` allowed but unused | `backend/app/models/visitor.py`, `backend/app/fastapi_app/routers/crm.py` |
| Label scans and guide conversations recorded as interactions | `frontend/src/pages/discover/DiscoverObjectPage.tsx`, `backend/app/fastapi_app/routers/agent.py` |
| The visit summary email, sent when a visit has been idle for two hours | `backend/app/services/visit_recap_service.py`, `backend/app/tasks/visitor.py` |
| What visitors are curious about, for staff | `backend/app/services/visitor_insights.py`, `frontend/src/pages/guide/GuideVisitorInsightsPage.tsx` |
| Guide conversations deleted after 90 days; a visitor can delete theirs | `backend/app/services/agent_retention.py`, `DELETE /api/guide/{org_slug}/visitor-data` |
| Events with capacity, price, member price and age range, on public pages | `backend/app/models/events.py`, `/c/:orgSlug/events` |

Gaps found while writing this:

- **No visitor can get the visit summary.**
  - The prompt that asks for an email (`frontend/src/pages/discover/components/VisitRecapPrompt.tsx`) isn't shown on any page.
  - The endpoint it calls, `POST /api/guide/{org_slug}/visitor/identify`, drops the email unless the visitor has consented.
  - No endpoint records consent: `VisitorService.set_email_consent` is never called.
  - If the prompt were shown, it would thank the visitor, and nothing would be sent.
- **Erasing removes only conversations.** The visitor-data deletion leaves the visitor record, visits, interactions and email.
- **Opening an object on the site isn't recorded.** Only label scans and guide conversations are; `object_view` is allowed but nothing sends it.

## Build plan

Each step is useful on its own and ships as its own pull request.

| # | Step | Size | Needs | Done when |
|---|---|---|---|---|
| 0 | **Make the visit summary work.** Record the two consents; show the prompt in the guide after the first answer and on a "Send me my visit" button; record object views; make erasing remove everything. | Small | — | A visitor who scans a label, asks a question and gives an email gets the summary, and erasing leaves nothing behind |
| 1 | **Interests.** Build them from interactions as links to catalog records; show them to staff, and to the visitor alongside their profile | Small | 0 | Staff can see what one opted-in visitor cares about, in catalog terms, and the visitor can read the same |
| 2 | **Members.** Membership levels and terms; members with dates, dues, gifts and pledges recorded (no payments taken); renewal reminders and thank-you letters; a member card with a QR code that signs into the guide. Members link to the people records in Collections, so one person who gives an object and pays dues is one record. | Medium | — | A museum can run its membership in Madrona, and a member's card opens the guide signed in |
| 3 | **A summary that converts.** Add the membership offer with admission credit, and coming events that match their interests | Small to medium | 0, 1, 2 | A visitor can join from their summary, and the join is credited to that visit |
| 4 | **Ticket link, not ticketing.** A signed guide link that any ticketing system can put in its confirmation email; orders imported by CSV or webhook, so `Visit.ticket_id` holds the order reference | Medium | 0 | A visit started from a ticket email is tied to its order, with no marketing consent implied |
| 5 | **Event sign-up.** Free places on public event pages, with a waitlist, confirmations, a roster and check-in; member-only places | Medium | 2 for member places | A visitor can sign up for an event in Madrona, and staff can check them in |
| 6 | **Messages and lists.** Messages when the collection changes, matched on interests; staff lists; Mailchimp sync of people who agreed | Medium | 1 | A new acquisition by an artist reaches opted-in visitors who asked about that artist, at most once a week each |

Later:
- **Paid places and paid membership**, through a hosted checkout, so card details never touch Madrona.
- **Knowing where a visitor is in the gallery without a scan**, using small Bluetooth tags on labels and a device lent at the door. Label scans are enough to start.

Madrona won't sell tickets, run a shop till or take payments itself. Museums buy those elsewhere, and the ticket link in step 4 works with whatever they use.

## Decisions to make

- **Where members live.** The proposal is a **Members** app of its own, working with Discover (sign-in, public pages), Guide (the card that signs in) and Collections (people records).
- **Which ticketing systems get a ready-made link first.** The signed link and the CSV import work with any of them.
- **Who sends the messages.** Madrona's own email or the museum's Mailchimp; the proposal is both, with Mailchimp sync first for museums that already use it.
- **Defaults:**
  - the admission credit and how long it lasts;
  - the most messages a visitor gets a week (proposed: one);
  - how long interests last with no visits (proposed: two years).

## How we'll know it works

- The share of guide visitors who ask for their summary.
- The share of summaries that lead to a membership within the offer's time.
- The number of visitors who come back, and how soon.
- Unsubscribes and erasures. If they rise, messages are too frequent or don't match.
