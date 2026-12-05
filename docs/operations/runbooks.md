# Runbooks

What to do when something goes wrong with a self-hosted Madrona, how to make
changes, and how to learn from both. Commands run in the checkout's folder.
If you use [continuous archiving](backup-and-restore.md#continuous-archiving),
`.env` sets `COMPOSE_FILE`, so `docker compose` includes the backup overlay.

- [Incidents](#incidents)
  - [The site is down](#the-site-is-down)
  - [Notices aren't sent, or scheduled work isn't done](#notices-arent-sent-or-scheduled-work-isnt-done)
  - [The database disk is filling](#the-database-disk-is-filling)
  - [A backup check failed](#a-backup-check-failed)
  - [Self-check machines or other library systems can't connect](#self-check-machines-or-other-library-systems-cant-connect)
  - [Data was changed or deleted by mistake](#data-was-changed-or-deleted-by-mistake)
  - [Rebuild on a new host](#rebuild-on-a-new-host)
- [Changes](#changes)
- [After an incident](#after-an-incident)

## Incidents

For each incident, write down when it started, what you saw and what you did,
as you go. That record is what [After an incident](#after-an-incident) works
from.

### The site is down

1. **What is running?**

   ```bash
   docker compose ps
   ```

   Every service should be `running`, and `healthy` where it has a
   healthcheck. Note any that are `exited`, `restarting` or `unhealthy`.

2. **Is the API answering?**

   ```bash
   curl -fsS http://localhost/health
   ```

3. **Read the logs of what isn't healthy**, newest last:

   ```bash
   docker compose logs --tail 200 backend
   ```

   After an upgrade, the backend applies migrations before it serves. A long
   migration looks like a site that is down; the log shows it working.

4. **Common causes:**
   - *Disk full*: `df -h`, and `docker system df`. See
     [The database disk is filling](#the-database-disk-is-filling).
   - *Postgres not ready*: `docker compose logs postgres`. The backend waits
     for it.
   - *A changed `.env`*: a wrong `DATABASE_URL`, or a `SECRET_KEY` the app
     refuses in production. The backend log says which setting.
   - *Memory*: `docker stats`. OpenSearch alone reserves 512 MB.

5. **Restart what failed**, not the whole stack:
   `docker compose up -d <service>`.

### Notices aren't sent, or scheduled work isn't done

Library notices, overdue loans declared lost, loan anonymization (with the
deleting of old days from the log of who saw patrons' details), publishing
schedules and the backup check are scheduled tasks. `celery-beat` sends them
when they are due, and `celery-worker` runs them.

1. **Is the scheduler running and sending?**

   ```bash
   docker compose ps celery-beat
   docker compose logs --tail 50 celery-beat | grep "Sending due task"
   ```

   Some tasks are due every minute, so there should be recent lines. Run
   exactly one `celery-beat`: two send every task twice.

2. **Is the worker running them?**

   ```bash
   docker compose logs --tail 100 celery-worker | grep -E "succeeded|failed|ERROR"
   ```

3. **For email:** `EMAIL_ENABLED=true` and the SMTP settings in `.env`. With
   email off nothing is sent: the worker's log has a line for each message
   that would have gone ("Email sending disabled. Would send to …"). Each
   library's notice settings, and its sending hours, also apply.

### The database disk is filling

1. **Where is the space going?**

   ```bash
   docker compose exec postgres du -sh /var/lib/postgresql/data/pg_wal /var/lib/postgresql/data/base
   ```

2. **A large `pg_wal` with continuous archiving on** means archiving is
   failing. Postgres keeps the WAL until it has sent it.

   ```bash
   docker compose exec postgres psql -U madrona -c \
     "SELECT last_archived_wal, last_archived_time, last_failed_wal, last_failed_time FROM pg_stat_archiver"
   docker compose logs --tail 50 postgres | grep -i archive
   ```

   Fix what the log says: usually the bucket's address, its key, or the network
   to it. Postgres then sends the backlog by itself. **Never delete files from
   `pg_wal` by hand**: the database can't start without them.

3. **A large `base`** is the data itself: give the volume more space.

### A backup check failed

The email lists each failed check.

| Says | Do |
|---|---|
| No complete base backups / newest base backup is N days old | Run `docker compose exec -T postgres /backup/base-backup.sh` and read its output. Check the weekly cron job runs; look in its log. |
| The newest archived WAL segment is N segments behind | Archiving is failing or slow: see [The database disk is filling](#the-database-disk-is-filling), step 2. |
| The database failed to archive … | The same, step 2. |
| No WAL segments found in wal/ | Postgres isn't archiving to this bucket. Check `SHOW archive_mode` is `on` (the overlay is in `COMPOSE_FILE`) and that `BACKUP_S3_BUCKET` is the same for Postgres and the worker. |
| Could not read the bucket | The worker can't reach the bucket: its address (`BACKUP_S3_ENDPOINT_URL`), key, or network. |
| Could not ask the database | The worker can't reach Postgres. |

After fixing, run the check again
([The daily check](backup-and-restore.md#the-daily-check)).

### Self-check machines or other library systems can't connect

SIP2 (self-check machines) and Z39.50 (other library systems searching the
catalog) run as their own services, started only when asked for:

```bash
docker compose --profile sip2 up -d sip2
docker compose --profile z3950 up -d z3950
docker compose ps sip2 z3950
```

- **SIP2** listens on `SIP2_PORT` (6001). A machine signs in with an account
  from Library › Self-check. If the account is run by another organization,
  it sees only patrons who agreed to share their data with it. Check the
  machine's host and port, the account's name and password, and, if
  `SIP2_TLS_CERT_FILE` is set, that the machine uses TLS.
- **Z39.50** answers on the host's `Z3950_HOST_PORT` (210). The database name
  is the library's catalog address (its portal slug), and only a public catalog
  answers. A quick test with YAZ:
  `yaz-client tcp:your-host:210/<slug>`, then `find @attr 1=4 river`.
- Library › Settings › Connections shows the addresses to give out.

### Data was changed or deleted by mistake

1. **Find what and when.** A record's or a patron's Change history in the app
   shows who changed what, and when.
2. **One or a few records:** re-enter them through the app, using the history.
   Or restore a backup into a **separate** database to read the old values,
   and leave production running. Use the image your `postgres` service runs
   (`docker compose images postgres`):

   ```bash
   docker run -d --name madrona-scratch -e POSTGRES_PASSWORD=scratch \
     -p 127.0.0.1:5499:5432 <the madrona-postgres image>
   docker exec -i madrona-scratch pg_restore -U postgres -d postgres \
     --no-owner --no-acl --clean --if-exists --single-transaction --exit-on-error \
     < madrona-YYYYMMDD-HHMM.dump
   # ... read what you need with psql on port 5499, then:
   docker rm -f madrona-scratch
   ```

   Copying rows straight back into production by SQL bypasses the app's rules
   and history. Prefer the app.
3. **A large change, such as a batch edit across thousands of records:**
   [restore to a moment](backup-and-restore.md#to-a-moment-continuous-archiving)
   just before it. Everything done after that moment is lost too, so tell staff
   what to redo.

### Rebuild on a new host

When the production host is lost. Rehearse this ([Rehearse](backup-and-restore.md#rehearse)).

1. **A new host** with Docker and Docker Compose.
2. **The same version of Madrona:** check out the tag production ran, or set
   `MADRONA_VERSION` for published images.
3. **Production's `.env`**, from where you keep it. Point `APP_BASE_URL` and
   DNS at the new host when you are ready to switch.
4. **The database:**
   - *With continuous archiving:* replay everything archived:

     ```bash
     docker compose run --rm --no-deps --entrypoint /backup/prepare-recovery.sh postgres
     docker compose up -d postgres
     docker compose logs -f postgres    # until "archive recovery complete"
     ```

   - *From a dump:* `docker compose up -d postgres`, then restore it
     ([From a dump](backup-and-restore.md#from-a-dump)).
5. **Uploaded files:** sync the backup copy into the new store
   ([Uploaded files](backup-and-restore.md#uploaded-files-1)).
6. **Start everything:** `docker compose up -d`. Then reindex search
   ([UPGRADING.md](../../UPGRADING.md#verifying)).
7. **Check** ([Checking a restore](backup-and-restore.md#checking-a-restore)),
   switch DNS, and take a base backup.
8. Start SIP2 and Z39.50 if you use them, and check that self-check machines
   reach the new address.

## Changes

A change is anything that alters what runs: a new version, a setting in
`.env`, the compose files, the host. To make one:

1. **Write down** what will change, why, who does it, when, and how to undo it.
2. **Try it in [staging](environments.md#moving-to-a-new-version)** first,
   where you can.
3. **Back up** just before: a dump, or a base backup with continuous
   archiving. Database migrations can't be undone except by restoring
   ([UPGRADING.md](../../UPGRADING.md#if-something-goes-wrong)).
4. **Make it** at a quiet time. Tell staff when the catalog and the desk will
   be unavailable.
5. **Check** that it worked: [Verifying](../../UPGRADING.md#verifying).
6. **Write down** what happened, including anything that surprised you.

## After an incident

Once things are working, find out why the incident happened, so it doesn't
happen again.

- What happened, and when? Use the notes you took during the incident.
- What was the cause? Keep asking why until you reach something you can change.
- What would have caught it sooner: a check, an alert, a rehearsal?
- What changes now? Make each one a [change](#changes), with someone doing it.

If the cause was a fault in Madrona, report it: a security fault as
[SECURITY.md](../../SECURITY.md) says, anything else as an issue in the
repository.
