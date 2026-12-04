# Environments

How to run Madrona as more than one environment: production, a staging copy
to try changes on, development, and a way back after a disaster.

## The four environments

| Environment | What it is for | How it runs |
|---|---|---|
| **Production** | The library's real work | Published images of a pinned version (`docker-compose.release.yml`), with [backups](backup-and-restore.md) |
| **Staging** | Trying an upgrade, a setting or an import on real data before production | Like production, on its own host, with a copy of production's data |
| **Development** | Changing Madrona's code | From source: [README](../../README.md) and [CONTRIBUTING](../../CONTRIBUTING.md) |
| **Recovery** | Running again after losing the production host | A host you can bring up from the backups: [Rebuild on a new host](runbooks.md#rebuild-on-a-new-host) |

## One environment per Docker host

`docker-compose.yml` names its containers (`madrona-postgres`,
`madrona-backend` and so on), so two copies of the stack can't run on one
Docker host: the second fails to create containers whose names are taken.
Give each environment its own host, or virtual machine. That also keeps a
mistake in staging away from production's data.

## What differs between them

Each environment has its own `.env`. Differences that matter:

| Setting | Production | Staging |
|---|---|---|
| `APP_ENV` | `production` | `production` too: it is reachable from the internet, so it runs hardened. There is no `staging` value. |
| `SECRET_KEY` | its own | **different from production's.** Production's API keys and sessions then don't work in staging. |
| `STORAGE_CREDENTIALS_ENCRYPTION_KEY` | its own, if set | **different, or unset.** Otherwise staging can read production's stored storage credentials, and write to an organization's own bucket. |
| `APP_BASE_URL`, `PUBLIC_APP_URL` | the library's address | staging's own address |
| `EMAIL_ENABLED` | `true` | **`false`.** Staging's scheduler sends Library notices like production's. With email on, patrons get notices from a copy. |
| Object storage | production's bucket | staging's own bucket, never production's |
| SIP2 and Z39.50 | as needed | off, unless you are testing them; self-check machines must not reach staging |
| `BACKUP_S3_BUCKET` | production's backups | unset, or a bucket of staging's own |
| `MADRONA_VERSION` | the version in use | the version you are about to move to |

`docker-compose.staging.yml` adds stricter checking of the data integrations
send (`CANONICAL_VALIDATION_MODE=error`).

## Moving to a new version

1. Read the release notes ([UPGRADING.md](../../UPGRADING.md)).
2. Refresh staging from a recent production backup (below).
3. Upgrade staging: set `MADRONA_VERSION`, `pull`, `up -d`. Watch the
   migrations and time them; production's take about as long.
4. Check staging: sign in, circulate a copy, search, open records, run a
   report.
5. Back up production (a dump, or a base backup with continuous archiving), and
   upgrade it the same way.

## Refreshing staging from production

1. Restore production's latest dump into staging's database: see
   [From a dump](backup-and-restore.md#from-a-dump). With continuous archiving,
   a restored base backup works too.
2. Copy production's uploaded files into staging's bucket, if you need them.
3. Check staging's `.env` against the table above **before** starting
   `celery-beat` and the workers. Notices due in the copy are sent on the
   scheduler's next run.
4. Reindex search.

The copy holds patrons' personal data: names, addresses, loans. Give staging
the same access controls as production. Madrona has no tool yet to scrub
patrons from a copy.

## Development

`docker-compose.dev.yml` mounts the source into the backend for reloading;
`dev-servers.sh` runs the servers outside Docker. Neither is for a deployment.
The dev overlay mounts `./backend`, which brings a local `backend/.env` into
the container. Develop against sample data, not a copy of production.

## Recovery

A recovery environment needs:

- a host with Docker, and the Madrona version production runs;
- production's `.env`, from the password manager or vault where you keep it;
- read access to the backup bucket;
- someone who has rehearsed [Rebuild on a new host](runbooks.md#rebuild-on-a-new-host).

It can be a machine kept ready, or one created when needed; the second takes
longer. Keeping a standby database in step with production by streaming
replication is outside this guide.
