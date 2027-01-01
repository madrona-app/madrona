# Changelog

Notable changes to Madrona. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Breaking changes land only in a major version and are called out under
**Breaking**; [UPGRADING.md](UPGRADING.md#version-policy) says exactly which
surfaces that promise covers.

Upgrading an existing install: see [UPGRADING.md](UPGRADING.md). Back up your
database first; migrations run on boot and are not reversible.

## [Unreleased]

### Before you upgrade
- **Check the times of events still to come.** A time typed for an event was
  stored as if it had been typed in Greenwich, so visitors were shown it hours
  off. Times typed from this version on are right. One typed before is shown to
  staff as visitors see it: open each coming event and correct it. The same
  goes for pages waiting to be published at a set time.

### Fixed
- **The public API and MCP can be reached, and accept API keys.** The web
  server passed neither `/public/v1` nor `/mcp` to the backend, so a program
  asking for data was sent the app's web page. Behind that, the backend looked
  an API key up in a way that never found one, so every key was refused. MCP
  (for AI tools) also answered only at `/mcp/mcp`, failed there, and refused
  every host name but localhost. Both now work with a key made under Admin,
  API Keys. A key stops working while its organization is suspended.
- **Shared media collections open.** The page behind a share link asked for the
  collection at an address that did not exist, so every link said it was not
  found.
- MCP's `get_exhibition` listed every object in a public exhibition, including
  ones the museum has not made public. It now lists only those that are, with
  only the fields the museum shows, as the public site does.
- **An exhibition's downloads work.** Every one under Exports was refused: the
  page left out the token the backend asks for, five asked at addresses that
  did not exist, and the reason was shown as "[object Object]". The object
  lists and the installation checklist would also have been empty, since they
  listed only objects placed on a wall; they now list every object in the
  exhibition. The shipment summary names each carrier and tracking number, and
  includes shipments with no direction set. A title in any script, or with a
  "<" in it, downloads and names the file. Downloading needs permission to
  view exhibitions, and leaves out lenders for a role that may not see them.
- **Each page of a museum's public site has its own title, description and
  image** when its link is shared, and for search engines. Every one of them
  arrived as the same page, called "Madrona": the web server never asked the
  backend, which has the record. If the backend can't answer, the page opens
  as it did before.
- **Public event and venue pages open.** Each said the event or venue was not
  found. So did the venue card in Content, and links to a venue led nowhere.
- **An object whose number has a slash in it, such as 1985/12, has a public
  page.** Its address was made from the number, which a slash breaks in two.
  It is now made from the object's id. Labels already printed lead there too.
- An object whose number ends like a file name, such as `12.jpg`, opens.
- An event that is still a draft could be read on the public site by someone
  who guessed its address. It is now not found, as it was never listed.
- **Buttons that did nothing.** Every call the app makes was compared with what
  the server answers, and those that did not match are fixed: an address the
  server doesn't have, the wrong method, or a missing security token. Among
  them, starting and completing collection reviews and documentation plans,
  activating an emergency plan, denying a use request, undoing a run, data
  profiles, the deletion settings of pipelines and destinations, signed consent
  forms, and the thumbnails in media pickers. A test now makes the same
  comparison on every change.
- **Forms that said "Saved" and kept only part of what was typed.** Use
  requests, reproduction requests, emergency plans, incidents, condition
  reports, exhibitions, people, and the other names of places, subjects and
  styles now keep every field. A condition report with a sentence under
  hazards, and a style period with dates, could not be saved at all. Each of 26
  record forms is now saved and read back, field by field, in a test.
- **A field emptied in a form stays empty.** In about fifteen smaller forms,
  among them media rights and consent, touring stops, object parts,
  departments and label templates, the old value came back.
- **Public object pages** name each measurement, show the credit of the image,
  and no longer leave a bare ":" in their place. "Preview on Discover" opens
  for an object that has a maker.
- **Screens that showed nothing, or an error, for a good answer.** Saving an
  exhibition reported an error; a new API key was never shown; the Labels tab,
  relationships and AI tag mappings stayed empty; media jobs still waiting were
  shown as failed; and names were missing beside checklist tasks, reproduction
  requests, touring venues and an incident's objects. Objects with a title but
  no object name were "Untitled" in pickers; every line of the rights list was
  "Untitled" and "Unknown"; a file's archive packages could not be listed;
  barcode labels showed no name; and an object's headings never counted its
  places, styles, related objects, citations or events.
- Whoever asks for an acquisition or a deaccession can change it while it waits
  for approval, as with loans. The app could not tell who had asked.
- Saving the organization's name or time zone no longer reports an error.
- **Dates are the day that was typed.** West of Greenwich, many were shown a
  day early, and something due today counted as overdue.
- A movement is recorded on the date typed, not always today. Moving an object
  that came from an import now changes its location.
- Previewing an action on selected media lists those, not the whole workspace.
- A database connection in Bridge can be tested, browsed and previewed. Each
  failed however good the connection was. (No connector kind for databases
  comes with Madrona; this is for installations that added one.)

### Added
- **Readiness**, at the top of Planning on an exhibition's page: tasks,
  shipments, loans and budget at a glance, each opening its section.

### Removed
- The Delete button on acquisitions, loans, object entries and exits,
  conservation treatments, deaccessions, incidents, use requests, indemnity
  arrangements and collection reviews. The server keeps these records, so the
  button never worked.
- "Test run (10 records)" when starting a pipeline, which always imported
  everything.
- The checkbox for thumbnails in the object checklist, which did nothing.
  Elevation drawings and installation specifications are offered only for an
  exhibition with objects placed on walls.
- Addresses under `/organizations/` without `/api`, which the web server never
  passed to the backend: the exhibition downloads and summary, now under
  `/api/organizations/`, and an older copy of the three wall documents with a
  list of past exports.

### Changed
- The limit on requests from one address covers `/public/`, `/mcp` and the
  public site's pages too. Over it, those pages still open, without their own
  title and image.

If you run your own web server in front of the backend instead of the one in
this repository, pass `/public/` and `/mcp` to the backend as well. To give
public pages their own titles and images, pass `/c/` too, and set
`APP_SHELL_URL` to an address where the backend can fetch the app's
`index.html`. Without that setting `/c/` answers 503, so leave it with the app.

## [1.3.0] — 2026-12-30

The area for whoever runs an installation, at `/admin`, is rebuilt and is now
called **Installation**. There is one new migration. No endpoint of 1.2's REST
API is removed.

### Before you upgrade
- **Storage limits count more.** The nightly job that adds an organization's
  records and search index to its used storage now works (see Fixed). An
  organization close to its limit may not be able to upload after the first
  01:30 UTC following the upgrade, until the limit is raised or something is
  deleted. For a small organization it is a few megabytes.
- **If you ever took a permission from a built-in role**, it has come back
  since. Take it away again after upgrading, under Installation, Permissions.
  It now stays away.

### Added
- **Installation is in the menu under your name**, for platform administrators.
  Before, you had to know the address. See
  [The Installation area](docs/operations/installation-area.md).
- An overview that says what needs attention: a service that isn't working,
  an organization that wasn't set up to the end, storage nearly full, people
  email no longer reaches.
- The people in any organization, with who has yet to accept an invitation
  (`GET /api/platform/organizations/{id}/users`).
- A notice for an organization's people can be put up and taken down there. It
  could only be done through the API.
- **Access Log**, under an organization's Admin menu, for anyone who may see its
  audit logs: who signed in, and who was given or lost access.
- Library search can be rebuilt from the Server page, as Collections and Media
  could.

### Changed
- The same things are on fewer pages: Overview, Organizations, Activity,
  Errors, Guide, Permissions and Server. Old addresses lead to the new ones.
- The platform pages that were repeated in every organization's Admin menu
  have gone from it.
- Guide usage shows tokens, and no longer an estimated cost, which used one
  provider's old prices whichever you had.
- Audit log entries in the API carry the email addresses of the people in them.
  `organization_id` and `acting_user_id` can be `null`: neither is known when
  someone fails to sign in.

### Removed
- Contract dates, onboarding and account manager fields, from the pages. They
  stay in the API and nothing stored is deleted.
- The "SSO Configuration" page. What was saved there was never used to sign
  anyone in. Single sign-on is set up in the organization, under Admin,
  Single Sign-On.

### Fixed
- **Counts, storage, activity and Guide usage cover every organization.** They
  showed only the one the administrator was signed in to.
- **A permission taken from a built-in role stays taken.** It came back at the
  next restart.
- The Permissions page shows what a role has from another. Unticking the
  role's own did nothing where another gave it the same permission.
- Rebuilding search for an organization the administrator wasn't signed in to
  read no records and said it had worked.
- Clearing the cache also emptied the queue of background jobs, so the ones
  that were waiting never ran. It now clears cached answers only.
- The organization that holds Madrona's defaults isn't listed among yours, and
  can't be deleted.
- Checking the server's state always took six seconds or more. It takes about
  one when background jobs are running.
- The nightly job that measures how much of the database and the search index
  each organization uses failed every night on every install, so storage limits
  counted media only. It also passed over most tables, all of the Library
  app's among them, and the Library search index. It now asks the database
  which tables hold an organization's rows.

## [1.2.1] — 2026-12-29

Fixes to signing in and to switching organization. There are no new
migrations.

### Before you upgrade
- **If people sign in through Amazon Cognito**, give the server's AWS role
  `cognito-idp:DescribeUserPool` on the user pool, so that Madrona can read
  the pool's password rule and show it. Without it Madrona assumes Cognito's
  default rule and logs a warning. Passwords still work either way.

### Added
- `MFA_EMAIL_ENABLED`, for installs that sign in through Cognito: set it to
  `false` to stop offering sign-in codes by email. Cognito sends those itself,
  through Amazon SES, so where it can't, someone who chose them was locked out
  at their next sign-in. Anyone who already has them can turn them off, or use
  the "Lost your authenticator?" link. It is on by default, as before.

### Fixed
- **A new password that breaks the rule is refused with the reason.** With
  Cognito sign-in, resetting, activating or changing a password failed with
  "Failed to reset password. Please try again." when the user pool wanted a
  stronger one. The pages now show the rule under the field, and a refusal
  says what the password lacks. A refused reset leaves its link usable. The
  rule is also at `GET /api/auth/password-rules`.
- **Switching organization waits for the switch.** A platform administrator
  who switched could see, for a moment, "The library app is not enabled for
  this organization" where it was enabled, or empty lists. The page asked for
  the new organization's records while the previous one was still current.

### Changed
- Updated dependencies, among them FastAPI, Uvicorn, axios and DOMPurify.

## [1.2.0] — 2026-12-20

The gallery guide remembers a visit: it can email the visitor a summary, and
shows staff what people who asked to hear more are interested in. The guide can
now be turned on in a Docker install, and live updates work behind HTTPS. No
endpoint of 1.1.0's REST API is removed. Published records have permanent
addresses on your own site, and they open.

### Before you upgrade
- **Visit history older than two years is deleted** at the first 02:45 UTC
  after upgrading. To keep it, choose a longer time for each organization
  before then, under Guide → Widget & Embed (see Added).
- **Storage limits take effect.** Stored media is counted when the new version
  first starts, so an organization already over its limit can't upload until
  the limit is raised or something is deleted. With no limit set it is 10 TB.
- **Update the compose files along with the images**
  ([UPGRADING.md](UPGRADING.md#upgrading)). If you keep your own copy, take the
  settings both the API and the workers now share, and the workers' folder of
  sample images, without which an organization created with sample data has no
  images.
- **Settings in `.env` that did nothing now work** (see Fixed). Look for these
  before you start:
  - `COGNITO_USER_POOL_ID`: if it is set and `AUTH_PROVIDER` is `auto`, people
    sign in through Cognito from now on, not with their Madrona passwords. Set
    `AUTH_PROVIDER=local` to keep things as they are.
  - `AGENT_ENABLED`, `WHISPER_ENABLED`, `CLIP_ENABLED`, `OCR_ENABLED`: what
    they turn on now shows in the app.
- If you set `CORS_ALLOWED_ORIGINS` to the app's own address to get live
  updates behind HTTPS, you no longer need to.
- **Set `APP_BASE_URL` to your public address, if it isn't already.** The
  permanent addresses of published records now start with it (see Changed).
- **If you run your own web server configuration** in place of the one in the
  frontend image, pass `/object/`, `/media/`, `/org/` and `/iiif/` to the API
  as `frontend/nginx.conf` now does.

### Added
- **Visit summaries from the gallery guide.** After the guide's first answer,
  and at any time from "Email me this visit", a visitor can ask for a summary
  of their visit by email: the public objects they looked at, linked, and
  lines from what the guide told them, sent when the visit ends. "Keep me
  posted about things I'm interested in" is a separate box, never pre-ticked.
  The address is kept for that visit only and forgotten once the summary is
  sent, unless the visitor ticks the box. Every summary links to a page where
  the visitor can stop emails or delete everything, from any device. In all
  six of the guide's languages.
- Object pages record what a visitor looked at while the guide is on, not
  only QR scans, so the summary can list it.
- **Visitor interests.** What a visitor scanned, opened or asked the guide
  about becomes a list of the artists, periods, places, subjects, materials
  and exhibitions in your catalogue, each with the objects it came from. Staff
  see it under Guide → Visitor Insights, only for visitors who ticked "Keep me
  posted"; the guide now says so beside the box. Visitors can read the same
  list about themselves from "See my data" in the guide or from a summary
  email, and stop emails or delete everything there. Interests are worked out
  from public records each time they are shown, so correcting a record
  corrects them, and making an object private removes it. Nothing a visitor
  writes to the guide is used, and Library patrons and loans are never part
  of it.
- **A limit on how long visit history is kept.** What a visitor looked at is
  deleted two years after their last visit. Each museum can choose from six
  months to five years under Guide → Widget & Embed.
- **API tokens for platform administration.** Another system can create,
  update and suspend organizations through `/api/platform/*` with an
  `X-API-Key` token, made on the server with
  `python -m app.commands.platform_tokens`. A token opens those routes only,
  acts as one platform administrator, and stops when it is revoked or that
  person loses the role. See
  [Platform administration from another system](docs/operations/platform-api.md).
- **A notice across the top of an organization**, with up to three links, set
  by a platform administrator: planned maintenance, or where to get help.
- `send_welcome_email: false` when creating an organization, for a system that
  welcomes its administrator itself.
- `MADRONA_TRUSTED_PROXIES` in `.env`, for an install behind a proxy. Without
  it every visitor seems to come from the proxy's address, and they share one
  rate limit.

### Changed
- **The permanent addresses of published records are your own, and they open.**
  Linked data and IIIF manifests named every record under a domain that isn't
  yours, and in a standard install the addresses led nowhere. An object is now
  at `/object/<ID>` on your own site (`APP_BASE_URL`), and a file at
  `/media/<ID>`. The record's ID stays the same when an object number is
  corrected or the organization's short name changes. Opened in a browser, an
  object's address goes to its public page; a program gets the IIIF manifest,
  or JSON-LD at `.jsonld`. `/org/<organization>/object/<object number>` still
  opens the object. If your site moves, `LOD_BASE_URI` keeps the addresses you
  have already given out.

  **The identifiers in JSON-LD exports and IIIF manifests therefore change
  once, with this version.** A system that stored the old ones has to read the
  records again.
- **"Delete my data" in the guide deletes everything** kept about the
  visitor: their visits and what they looked at, their conversations, the
  questions recorded for guide metrics, and their email address. It used to
  delete conversations only. It works with the guide switched off, and no
  longer needs the guide's browser cookie, which expires after a day. The
  response adds `deleted_visitors`.
- A new object is created with the Create button, as every other record is. It
  used to be created on leaving its number, and the page then moved on and
  lost what was being typed next.
- The members of an organization that is out of service see one page that says
  so, with its notice and the links in it, instead of the app with an error on
  every part of it.

### Fixed
- **The guide can be turned on in a Docker install.** The setting for it,
  `AGENT_ENABLED`, was not passed to the containers, nor documented. Nor were
  the AWS Cognito settings, the key for an organization's own storage bucket,
  or `CORS_ALLOWED_ORIGINS` passed, and the API wasn't told that transcription,
  image search or text recognition was on. See "The guide" in `.env.example`.
- **Live updates work behind HTTPS.** Behind a proxy that serves HTTPS, the
  server refused every live connection as coming from another site, so
  notifications and the progress of jobs didn't appear as they happened.
- The Server page for platform administrators said it was version 1.0.0,
  whichever it was.
- **IIIF images work without an image server.** Manifests pointed at image
  files that didn't exist. They now use the sizes Madrona has already made,
  and each image says which sizes it has.
- IIIF canvases are named by their image, not by its position, so annotations
  stay with the right picture when images are reordered.
- `HEAD` on a permanent address answers as `GET` does, for link checkers.
- A permanent address opened in a browser went to a page that needs an
  account, and did so for records that aren't public too.
- The storage settings linked to help pages that don't exist.
- **Choosing another organization in the menu opens it.** The menu changed to
  the new name, but the page stayed on the records of the previous one, where
  anything added would have gone. And opening a link to a page of another of
  your organizations makes it the current one.
- **The storage limit of an organization now holds.** The media it stores was
  never counted, so its used storage read 0 and no upload was ever refused.
  What is already stored is counted when the new version first starts. An
  organization with no limit set has 10 TB, as before. An upload that is
  refused says how much is used.
- The visit summary was never sent. Nothing in the guide asked for it, it
  failed on any visit that included an object, its links were relative, and
  the task that sends it read the visitor tables with no organization set, so
  under the production database roles it found no visits.
- A first-time visitor's QR scan of a label wasn't recorded.
- The guide failed with "Failed to create conversation" on object pages opened
  by object number, which is how the public site links to every numbered
  object. It now opens on the right object, starts a new conversation when the
  visitor moves to another one, and keeps the conversation over a reload.
- `/c/{slug}/guide`, where the site QR code leads, answered 404 while showing
  the guide.
- Signing in opens the organization you last used. With more than one it
  opened any of them, even one out of service, which left you looking at
  errors. Organizations out of service are no longer offered in the menu.
- Accepting an invitation opens the organization it was for.
- Ending a platform administrator's membership now ends their access to the
  platform routes.
- An organization created with sample data works: its images show, more than
  one can be created on a server, and one that fails on a database error is
  marked as failed, so that it can be tried again, where it was left running
  for ever. The worker could not load the samples at all.
- A picture added straight onto an object sometimes never got its thumbnail,
  and the page did not show it until it was reloaded.
- A picture could not be added to an item of an object entry: every file was
  refused.
- A record saved before the search indexes were set up could leave search
  broken until they were rebuilt by hand. It now waits for them.
- The menu of applications marks one that is off as "Off", not "Upgrade".

## [1.1.0] — 2026-12-17

The Library release. Madrona now runs a library as well as a collection: its
own catalog, loan desk and public catalog, and interlibrary loan for a group of
libraries. No endpoint of 1.0.0's REST API is removed.

### Before you upgrade
- **A new service, `celery-beat`, starts with the others.** It sends the
  scheduled jobs (Library notices, overdue loans, publishing schedules, backup
  checks, clean-up and the rest) to the workers. 1.0.0 defined those jobs but
  had nothing to send them, so none of them ran. If you run your own compose
  file or override, add it as `docker-compose.yml` does. Run exactly one: a
  second sends every job twice.
- **PostgreSQL is started with 400 connections** (see Fixed). If you run your
  own, raise its `max_connections`, or lower `DB_POOL_SIZE` and
  `DB_MAX_OVERFLOW`.
- **On AWS S3, the media bucket's CORS rules** must allow PUT from the app's
  origin and expose ETag, for uploads over 24 MB (see Fixed).
- **Public pages now close with their app.** The portal, IIIF and the linked
  data need Discover on; its pages, posts and feed need Content as well;
  shared media links need Media. Persistent `/org/{slug}/` identifiers keep
  resolving. If a public page is gone after the upgrade, turn on its app.

### Added
- **Library**, a new app with its own records, names, subjects and shelving
  locations, apart from Collections. See [docs/library](docs/library/README.md).
  - Cataloging: records, holdings and copies; MARC 21 and MARCXML in and out;
    copy cataloging from the Library of Congress and Open Library; fast add at
    the desk; batch editing; spine and barcode labels; covers.
  - The desk: lending, renewing and returning under the library's own rules and
    calendar; holds and the hold shelf; a reading room; fines and charges;
    notices by email or letter, in the library's own words; lost copies;
    inventories.
  - A public catalog in the Discover portal, with patron accounts, PINs, and
    sign-in through the library's own sign-in service.
  - Self-check machines over SIP2; searches from other systems over Z39.50 and
    SRU; harvesting over OAI-PMH.
  - Reports to run, change, save and download; loans and holds that stop naming
    the patron when the library says; logs of who saw a patron's details and of
    what was shared.
  - Moving in from another system: records, patrons, copies, open loans and
    past loans.
- **Interlibrary loan**, in the Library app, for a group of libraries that each keep
  their own library system. Staff and readers search every catalog at once over
  Z39.50 (or a shared catalog copied nightly), see who has something in, ask
  for it, and follow it there and back; with a directory, preferred and blocked
  lenders, straps and labels, reports, and loans passed to and from other
  systems (ISO 18626, ILLiad, OpenURL). A library whose system can't be searched
  from outside joins by having its catalog copied. The Library's catalogs and
  patrons link to it. See
  [docs/interlibrary-loan](docs/interlibrary-loan/README.md).
- **Sample data for the Library app**: a small library in use, and a group of
  eight libraries that lend to each other, with their catalogs and loans at
  every stage. It comes with the demo collection, for an organization that has
  Library.
- **Single sign-on for staff.** An organization can let its people sign in with
  its own OpenID Connect service. Someone new is recognized by an email address
  on a domain the organization has shown is its own.
- **Continuous archiving of the database** (`docker-compose.backup.yml`), so it
  can be restored to any moment, with a daily check by Madrona that the backups
  are recent and keeping up. New guides for whoever runs an install:
  [backup and restore](docs/operations/backup-and-restore.md) (nightly dumps
  too), [environments](docs/operations/environments.md) and
  [runbooks](docs/operations/runbooks.md).
- **An error log of its own.** Every error in the server, the background jobs
  and people's browsers is kept in Madrona's database, with its message and
  stack, and listed by kind on a new Errors page for platform admins. Errors are
  deleted after 30 days (`ERROR_LOG_RETENTION_DAYS`). Set `ERROR_ALERT_EMAILS`
  to be emailed the first time a kind of error happens in an hour; the email
  says what kind and where in the code, never its message or values. No other
  service is needed, and nothing about an error leaves the server but that
  email.

### Fixed
- **Madrona starts with error reporting turned on.** With `SENTRY_DSN` set,
  neither the backend nor its workers started: the Sentry library they install
  (3.x) refuses a setting they passed. In a Docker install, compose now passes
  `SENTRY_DSN`, `SENTRY_ENVIRONMENT` and `SENTRY_TRACES_SAMPLE_RATE` to the
  backend and its workers; before, setting them did nothing.
- **Many people at once no longer stop the server.** When more than 50 requests
  reached one of the backend's workers at the same time, it did nothing for 30
  seconds and then failed some of them. Those beyond 40 now wait their turn, and
  one that has waited 30 seconds gets a 503 that says to try again. Public pages
  reuse their database connections instead of opening one each.
- PostgreSQL in compose now allows 400 connections (`POSTGRES_MAX_CONNECTIONS`),
  which is what the backend's workers may use between them; its default of 100
  was too few. It also has more shared memory, which searching a large catalog
  needs. If you run your own PostgreSQL, set its `max_connections` to match, or
  lower `DB_POOL_SIZE` and `DB_MAX_OVERFLOW`.
- **Keyboard focus can be seen.** The ring round whatever has focus was too faint
  to make out, throughout the app.
- **Large media uploads work in a Docker install.** The bundled nginx refused
  every request body over 1 MB, so any larger upload (most media files, EAD
  imports) failed with a 413 before reaching the backend. The API now
  takes up to 32 MB, and files over 24 MB go in parts straight to object
  storage (S3 multipart): authenticated, checked against the storage quota on
  the declared and the stored size, checked for type by their first bytes,
  and retried part by part. Up to 1 TB per file. Abandoned uploads are
  cleaned up nightly. On AWS S3, the media bucket's CORS rules must allow PUT
  from the app's origin and expose ETag.

### Changed
- **Error reports carry no patron data**, whoever receives them. A report says
  what went wrong and where: the kind of error, the stack trace, the route, the
  request's method and status, the signed-in staff member's id and
  organization. It carries no values: no request bodies, addresses, query
  strings or cookies, no variables, no log text, and no error message unless
  the message is about the code itself. Breadcrumbs say only what kind of step
  each was, and traces keep each step's timing with database statements as
  written, placeholders and all. The full error stays in the server's own log.
  The browser follows the same rule and no longer sends what it logs to the
  console. Reports go to any service that takes Sentry's: Sentry, or
  GlitchTip, which is open source and runs on a small server of your own.
- **Only the borrowing library's staff see who an interlibrary loan is for.**
  Interlibrary loan administrators still see and act on every request, but not
  its reader's name, card, email, phone or the staff note, unless they are on
  that library's staff: they can't find a request by its reader, change the
  reader, or have a strap name the reader.
- **Library and interlibrary loan pages look and read alike**: the same header,
  width and main button on each, shorter text, and tables that fit a phone.
  Library settings has a list of its sections. In the public catalog, results
  start on a phone's first screen, and a record says first whether a copy is in.
  What's on the shelf is a copy everywhere, no longer sometimes an item.
- The frontend no longer reads `VITE_TUS_ENDPOINT`, and compose no longer
  passes it. Setting it had no working effect: the tus path never completed
  an upload as shipped (see Deprecated).

- `reports` is no longer an application key. No organization could turn it
  on; the role labels and overrides stored under it, which changed nobody's
  access, are deleted.

### Deprecated
- **tus uploads**: the `tusd` compose service and its volume,
  `/api/hooks/tus*`, `TUS_ENABLED`, `TUS_ENDPOINT`, `TUS_WEBHOOK_SECRET` and
  `TUSD_HOST_PORT`. Unused by the app and never working as shipped; removed in
  2.0.

## [1.0.0] — 2026-09-25

First public release. Madrona has been in use for some time; this is the point
it becomes software other people can run, and the version says so — 1.0 is a
statement about the product, not about how long the repository has been open.

The entries below record the work done in the run-up to opening the source.
Nobody is upgrading *from* anything, so read them as provenance rather than as
changes you need to act on.

### Added
- Published container images and a release workflow, so an install can run a
  version rather than a working tree (`docker-compose.release.yml`).
- `UPGRADING.md`, and this changelog.

### Changed
- **Every paginated list endpoint returns the same envelope.** All 82 of them
  now answer with `items` and `total`; before, the list arrived under 49
  different key names (`runs`, `objects`, `events`, `condition_reports`,
  `place_authorities`, …) and the count was variously `total`, `total_count` or
  absent. Seven endpoints returned the same list *twice* — once as `items` and
  once under a legacy name their own source called deprecated.

  This is the kind of change that is only free once. The REST API is the first
  thing UPGRADING.md's compatibility promise covers, so after 1.0.0 is
  published, renaming a response key is a major version. It was done now
  because now is the last moment it costs nothing.

  Endpoints that paginate by cursor keep `next_cursor`/`has_more` and have no
  `total`; page-based endpoints keep `page`. Only the names of the list and the
  count were unified, not each endpoint's pagination mechanism.
- A redundant `count` field (the length of the returned page, already available
  as `items.length`) was dropped from the nine endpoints that sent it.
- `GET /organizations/{id}/sla/events` took `limit` and `offset` but never
  reported a total, so a caller could page through it without knowing how far
  it went. It now returns `total` like every sibling.
- **Maps use OpenFreeMap by default.** Basemaps came from CARTO, which no
  longer serves its Positron and Dark Matter tiles anonymously — an install
  without a CARTO key got tiles with "API KEY REQUIRED" printed across them.
  The first replacement was OpenStreetMap's own `tile.openstreetmap.org`, which
  was the wrong answer twice over: the OSMF tile usage policy asks each
  application to identify itself with a `User-Agent` that a browser cannot set,
  those servers are donation-funded infrastructure for osm.org itself, and the
  tiles are light-only, so the dark map theme silently rendered light.

  OpenFreeMap needs no account or key, sets no usage limits, permits commercial
  use, and has a genuine dark style — so the dark theme renders dark for the
  first time. CARTO is still used when `VITE_CARTO_API_KEY` is set.

  Any theme can be repointed with `VITE_MAP_STYLE_LIGHT`, `VITE_MAP_STYLE_DARK`
  or `VITE_MAP_STYLE_STANDARD` — at a self-hosted OpenFreeMap instance, a
  Protomaps PMTiles file, or anything else that serves a MapLibre style
  document. An institution whose network may not reach a third party needs
  configuration for that, not a fork. These are compiled into the frontend
  bundle, so docker-compose passes them to the frontend image as build args and
  changing one needs that image rebuilt.

### Fixed
- **Six backend settings documented in `.env.example` never reached the API
  container.** compose declares no `env_file`, so every setting is listed per
  service, and a name that is not listed is inert with no error to say so.
  `AWS_REGION` was set for the workers and not the API, so the two signed S3
  URLs for different regions, which real S3 rejects. `MEDIA_CDN_URL` and `SMITHSONIAN_API_KEY` were in no service
  at all, so a configured CDN was ignored on the public discover pages.
  `MEDIACONVERT_ROLE_ARN` was worker-only, so the API reported video
  transcoding unavailable on a stack configured to do it. `SECURITY_CONTACT`
  and `AI_TAGGING_ENABLED` were likewise unreachable.
- **The agent nav catalog was missing from every container.** It lived at
  repository-root `shared/nav_catalog.json` and was resolved four directories
  up from its own module — the repository root in a checkout, but `/` in the
  image. The backend build context is `./backend`, so the file was never copied
  in and `load_nav_catalog()` raised `FileNotFoundError` for every agent
  navigation and playbook call in any Docker deployment, published image
  included. It now lives in the backend package beside the module that reads
  it, so the same path resolves in a checkout and in the image, and it ships
  without a bind mount. It is still generated from the frontend's
  `navigationConfig.ts` by the same snapshot test, which now writes it there.
- `WORKER_POLL_INTERVAL` and `WORKER_MAX_RETRIES` were documented and read by
  nothing: the poll interval was a literal at the only call site and the retry
  policy is a fixed exponential backoff. They are removed, and the surviving
  `WORKER_POLL_INTERVAL_SECONDS` is now actually read by the worker.
- The pipeline worker mounted the whole `backend/` directory over `/app`,
  shadowing the image with host source and pulling any `backend/.env` into the
  container — the hazard the backend service's own volume comment warns about.
- `/.well-known/security.txt` carried a hardcoded `Expires` of 2027-02-07,
  after which RFC 9116 says a consumer should ignore the file. It is computed a
  year ahead of the request.
- **Frontend configuration set in `.env` had no effect on a container
  deployment.** Vite compiles `VITE_*` values into the bundle, `.dockerignore`
  keeps `.env` out of the image, and the frontend Dockerfile declared no build
  args — so `VITE_API_BASE_URL`, `VITE_TUS_ENDPOINT` and the Sentry settings
  were documented knobs wired to nothing, failing silently because each one has
  a working default. All ten names the frontend reads now pass through as build
  args, and a test asserts the chain — source reads it, Dockerfile declares and
  exports it, compose passes it — so a new variable cannot be half-wired again.
  Changing any of them needs `docker compose build frontend`.
- Exhibition exports (elevation PDF, installation spec, object checklist)
  returned 500 for every exhibition. The shared loader queried a column that
  does not exist; floor plans reach an exhibition through a join table.
- Public discover search returned 500 instead of an empty page when the
  collections index had never been provisioned.
- Reindexing before provisioning let OpenSearch auto-create an index named
  after the write alias, which permanently broke alias creation and every
  subsequent search.
- Audio uploads: the module raised `NameError` on import wherever the optional
  `mutagen` dependency was absent, which is every default install.
- The dev API, the Vite proxy and the websocket URL disagreed about which port
  the backend listens on; all now use 8000.

### Removed
- The reports module — saved report definitions, schedules and their email
  delivery. It was routed but unreachable: no navigation entry and no link
  anywhere in the application. On-demand reports and document generation are
  unaffected.
- Three database schemas that never held a table (`dam`, `exhibit`,
  `reporting`). Existing databases keep them, empty; new ones do not get them.
