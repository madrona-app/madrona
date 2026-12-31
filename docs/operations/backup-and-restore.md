# Backup and restore

How to back up a self-hosted Madrona, restore it, and check that the backups
work. It assumes the Docker Compose install in the [README](../../README.md).

Every command here was run against a Madrona install while writing this guide.
The timings in [How long things take](#how-long-things-take) come from those
runs.

## What to back up

| What | Where it lives | Back it up? |
|---|---|---|
| **The database** | the `postgres` service, volume `<project>_postgres_data` | Yes. Every record, patron, loan, setting and account is here. |
| **Uploaded files** | object storage: the bundled `seaweedfs` service (volume `<project>_seaweedfs_data`), or your own S3 bucket | Yes. Images, documents, media and their derivatives. |
| **Secrets** | your `.env` | Yes, apart from the data. See [Secrets](#secrets). |
| Search index | the `opensearch` service | No. It is rebuilt from the database ([reindex](../../UPGRADING.md#verifying)). |
| Task queue and cache | the `redis` service | No. Tasks queued at the moment of a loss are lost. Scheduled ones run again at their next time. |

`<project>` is the Compose project name, which is the checkout's folder name
unless you set one (`docker volume ls` lists them).

## Two ways to back up the database

| | Nightly dump | Continuous archiving |
|---|---|---|
| How | `pg_dump` once a day, by cron | Postgres sends its write-ahead log (WAL) to a bucket as it writes; plus a weekly base backup |
| Restores to | the moment of the dump | any moment between the oldest base backup kept and the last archived WAL |
| Most you can lose | up to a day | up to `archive_timeout`: 5 minutes |
| Setup | one cron line | `docker-compose.backup.yml`, a bucket, one cron line |
| Checked daily by Madrona | no | yes ([The daily check](#the-daily-check)) |

A small library can start with the nightly dump. Use continuous archiving when
losing a day's loans, returns and cataloguing would matter. You can run both:
the dump is also a convenient copy to load somewhere else.

### Nightly dump

```bash
docker compose exec -T postgres \
  pg_dump -U "${POSTGRES_USER:-madrona}" -Fc "${POSTGRES_DB:-madrona}" \
  > madrona-$(date +%Y%m%d-%H%M).dump
```

Run it from cron in the checkout's folder. Then copy the file to another
machine or provider: a dump on the same disk as the database is lost with it.
Keep as many days as your retention policy says ([Retention](#retention)).

### Continuous archiving

`docker-compose.backup.yml` turns it on. Postgres sends each finished WAL
segment to `s3://$BACKUP_S3_BUCKET/wal/`, at least every five minutes while
anything is written. Base backups go to `basebackup/<YYYYMMDD_HHMMSS>/`. The
Madrona Postgres image has the AWS CLI for this, and the overlay mounts two
scripts from `docker/postgres/backup/`.

1. **Make a bucket** on S3 or any S3-compatible store (Backblaze B2, Wasabi,
   MinIO, Cloudflare R2, SeaweedFS), in another place than the server. Give it
   a key that may list, read and write the bucket.

2. **Set it in `.env`:**

   ```bash
   BACKUP_S3_BUCKET=library-backups
   BACKUP_S3_ACCESS_KEY_ID=...
   BACKUP_S3_SECRET_ACCESS_KEY=...
   # Only for a store other than AWS:
   BACKUP_S3_ENDPOINT_URL=https://s3.example.org
   # Who hears when a backup check fails (comma-separated):
   BACKUP_ALERT_EMAILS=it@library.example.org
   # So every docker compose command includes the overlay:
   COMPOSE_FILE=docker-compose.yml:docker-compose.backup.yml
   ```

   `COMPOSE_FILE` matters. A later `docker compose up` without the overlay
   restarts Postgres with archiving off. If you run published images, list
   all three files:
   `COMPOSE_FILE=docker-compose.yml:docker-compose.release.yml:docker-compose.backup.yml`.

3. **Restart Postgres** with archiving on:

   ```bash
   docker compose up -d postgres
   docker compose exec postgres psql -U madrona -c "SHOW archive_mode"   # on
   ```

4. **Take the first base backup:**

   ```bash
   docker compose exec -T postgres /backup/base-backup.sh
   ```

   It streams `pg_basebackup` to `basebackup/<time>/base.tar.gz`. It writes
   `basebackup/<time>/COMPLETE` only once the whole backup has arrived. A
   backup without `COMPLETE` is ignored by the restore script and by the daily
   check.

5. **Schedule it weekly** (cron, in the checkout's folder):

   ```cron
   0 2 * * 0  cd /srv/madrona && docker compose exec -T postgres /backup/base-backup.sh >> /var/log/madrona-base-backup.log 2>&1
   ```

   Restoring replays all the WAL since the base backup, so a more frequent base
   backup makes a restore faster. Daily is reasonable for a busy library.

6. **Check it** the next day, or at once: see [The daily check](#the-daily-check).

**One cluster per bucket.** WAL file names restart in a new database cluster.
Point a new cluster at a new bucket: one made by initdb, such as a fresh
install or a cluster you loaded from a dump. Otherwise its WAL overwrites the
old cluster's. A cluster restored from these backups is the same cluster, on a
new timeline, and carries on in the same bucket.

**If archiving fails,** Postgres keeps the WAL it couldn't send in its own
volume and retries. It loses nothing, but the disk fills while the failure
lasts. The daily check reports it, and the
[runbooks](runbooks.md#the-database-disk-is-filling) say what to do.

## Uploaded files

**Your own S3 bucket:** use the provider's versioning and replication to
another region. With versioning on, a deleted or overwritten file can be
brought back.

**The bundled SeaweedFS:** copy its buckets to the backup store with any S3
tool. With the AWS CLI:

```bash
aws --endpoint-url http://localhost:8333 s3 sync s3://madrona-media    ./media-backup/madrona-media
aws --endpoint-url http://localhost:8333 s3 sync s3://madrona-platform ./media-backup/madrona-platform
```

(Port 8333 is published on the host's loopback. The keys are
`AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` from `.env`.) Then sync
`media-backup/` to your backup bucket. `sync` copies only what changed, so it
can run nightly or hourly.

Alternatively, archive the volume, **with SeaweedFS stopped**. An archive of a
store that is being written can be inconsistent.

```bash
docker compose stop seaweedfs
docker run --rm -v <project>_seaweedfs_data:/data -v "$PWD":/backup alpine \
  tar czf /backup/madrona-media-$(date +%Y%m%d-%H%M).tar.gz -C /data .
docker compose start seaweedfs
```

Uploads fail while it is stopped.

## Secrets

A restored database needs the same `.env` values it was made with. Keep a copy
of `.env` in a password manager or vault, not in the backup bucket.

| Setting | Without the original value |
|---|---|
| `SECRET_KEY` | Everyone is signed out. **Every API key stops working**: keys are stored as an HMAC under this key, so integrations need new ones. Password-reset and email-verification links already sent stop working. Client secrets for sign-in services (staff single sign-on, and a library's catalog sign-in service) can't be read and have to be entered again. |
| `STORAGE_CREDENTIALS_ENCRYPTION_KEY`, if your deployment sets it | Credentials stored encrypted can't be read: an organization's own storage bucket, CDN signing keys. They have to be entered again. |
| `POSTGRES_PASSWORD`, `DB_APP_PASSWORD` | A restored volume keeps its roles' passwords; `.env` must match them. A dump restored into a new volume uses the passwords in `.env`. |
| `BACKUP_S3_*` | Needed to reach the backups at all. Keep them where you can reach them when the server is gone. |

## The daily check

When `BACKUP_S3_BUCKET` is set, a worker checks the backups at 05:00 UTC every
day (`backend/app/tasks/backup.py`). Failures are emailed to
`BACKUP_ALERT_EMAILS`. It checks two things:

- the newest complete base backup is less than 8 days old;
- the WAL archive has caught up with the database. Its newest segment is at
  most two behind the one the database is writing, and archiving hasn't been
  failing.

A quiet database writes no WAL, so the check asks the database where it is,
rather than looking at how old the newest file is. A library closed overnight
doesn't get a false alarm.

It needs the `celery-beat` service, which sends scheduled tasks, and the
`celery-worker` service; both start with the stack. To run it now, without
waiting until 05:00:

```bash
docker compose exec celery-worker python -c "
from app.tasks.backup import verify_backups; print(verify_backups.run())"
```

## Restoring

Restore into a stack that is stopped, apart from the database. Keep what you
are replacing until the restore is checked.

### From a dump

With continuous archiving on, the restored database is a new cluster. Before
starting it, point `BACKUP_S3_BUCKET` at a new bucket
([One cluster per bucket](#continuous-archiving)), and take a base backup once
it is up.

```bash
docker compose stop                 # everything
docker run --rm -v <project>_postgres_data:/data -v "$PWD":/backup alpine \
  tar czf /backup/before-restore.tar.gz -C /data .      # keep what was there
docker compose rm -f postgres
docker volume rm <project>_postgres_data
docker compose up -d postgres       # a new, empty database, with its roles
docker compose exec -T postgres \
  pg_restore -U "${POSTGRES_USER:-madrona}" -d "${POSTGRES_DB:-madrona}" \
    --clean --if-exists --single-transaction --exit-on-error \
  < madrona-YYYYMMDD-HHMM.dump
docker compose up -d
```

With these options the restore prints nothing when it succeeds. If anything
fails, it stops at the first error and leaves nothing half-restored.
(`--clean` without `--if-exists` prints an error for every object it tries
to drop from the new, empty database: almost 3,000 for the sample library.
That hides any real problem.)

### To a moment (continuous archiving)

For example, to the moment before a batch edit that went wrong, or before a
disk failed.

1. **Find the moment**, in UTC, just before the damage: from the app's audit
   history, or the time someone noticed. Postgres stops replaying at the last
   transaction that committed before it.

2. **Stop everything, keep the damaged volume, empty it:**

   ```bash
   docker compose stop
   docker run --rm -v <project>_postgres_data:/data -v "$PWD":/backup alpine \
     tar czf /backup/before-recovery.tar.gz -C /data .
   docker compose rm -f postgres
   docker volume rm <project>_postgres_data
   ```

3. **Prepare the recovery** into the new, empty volume:

   ```bash
   docker compose run --rm --no-deps --entrypoint /backup/prepare-recovery.sh \
     postgres '2026-12-04 16:49:48+00'
   ```

   This takes the newest complete base backup started before that moment, and
   tells Postgres to replay the archived WAL up to it. Name a base backup as
   the second argument to use another one. With no moment, it replays
   everything archived: use that after losing the server or its disk.

4. **Start Postgres and watch it recover:**

   ```bash
   docker compose up -d postgres
   docker compose logs -f postgres
   ```

   `recovery stopping before commit of transaction …` and
   `archive recovery complete` mean it is done. It opens on a new timeline.

   If the bucket can't be reached, Postgres stops with `could not restore file
   … from archive` instead of opening without the rest of the changes. Start it
   again when the bucket answers, and it carries on.

5. **Check the data**, then start the rest and take a new base backup:

   ```bash
   docker compose up -d
   docker compose exec -T postgres /backup/base-backup.sh
   ```

6. **Reindex search** ([UPGRADING.md](../../UPGRADING.md#verifying)): the
   index still holds what was there before.

### Uploaded files

Sync the copy back (`aws s3 sync ./media-backup/madrona-media s3://madrona-media`,
and the same for `madrona-platform`). Or, for a volume archive, stop SeaweedFS
and extract the archive into an empty volume. Files uploaded after the
database's restore point stay in storage, but no record points to them.

### Checking a restore

- `docker compose exec backend python -m alembic current` shows the newest
  revision (`(head)`).
- Sign in, and open a record, a patron and an image.
- Search, after reindexing.
- If the restore was to a moment: the change you meant to undo is gone, and
  what came just before it is there.

## Rehearse

A backup that has never been restored is not yet known to work. At least
twice a year, restore onto another machine, check it as above, and write down
how long it took. That time is your real recovery time. The
[runbooks](runbooks.md#rebuild-on-a-new-host) have the steps for a new host.

## How long things take

Measured while writing this guide, on a sample library: a 41 MB database
(63 MB cluster), on Docker Desktop on an Apple M4 Mac mini.

| Step | Time | Size |
|---|---|---|
| `pg_dump -Fc` | 5 s | 1.9 MB dump |
| Restore the dump into a new database | 12–13 s | |
| Base backup (`base-backup.sh`) | 6 s | 6.8 MB compressed |
| The same with Postgres's default checkpoint | 4 min 35 s | (`--checkpoint=fast` avoids it) |
| Recover to a moment: prepare, replay, open | 11–18 s | |
| Archive the object store's volume | 28 s | 27 MB |

These grow with the size of the database and, for recovery, with the WAL
written since the base backup. Time your own rehearsal; don't plan on these.

## Retention

Keep backups as long as your policies need, and no longer. Most providers let
a lifecycle rule expire objects by prefix and age.

- Keep the WAL back to the oldest base backup you keep. WAL older than that
  can't be used.
- **Backups hold patrons' personal data,** including loans as they were on the
  day of the backup. Anonymizing loans in the Library settings changes the
  database. Older backups keep the loans until those backups expire. Set the
  backups' lifetime with that in mind, and restrict who can read the bucket.
- Encrypt the bucket at rest; most providers do by default. Object lock or
  versioning stops an attacker who reaches the server from also deleting its
  backups.
