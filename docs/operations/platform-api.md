# Platform administration from another system

A platform administrator can create, update and suspend organizations in the
[Installation area](installation-area.md). Another system can do the same through the API: a consortium's
membership system, a script, or whatever you use to run Madrona for several
institutions.

## Make a token

On the server, naming the platform administrator the token acts as:

```bash
docker compose exec backend python -m app.commands.platform_tokens create "membership system" --as admin@example.org
```

It prints the token once. Only a hash is stored, so if you lose it, revoke it
and make another. Give each system its own token and, where you can, its own
administrator account, so the audit log shows which one did what.

```bash
docker compose exec backend python -m app.commands.platform_tokens list
```

```bash
docker compose exec backend python -m app.commands.platform_tokens revoke "membership system"
```

## Use it

Send it as `X-API-Key`, over HTTPS:

```bash
curl https://madrona.example.org/api/platform/applications -H "X-API-Key: $MADRONA_PLATFORM_TOKEN"
```

A token opens `/api/platform/*` and nothing else: no organization's records.
There it can do whatever its administrator can, deleting an organization
included, so keep it as you would keep their password. It stops working at
once when you revoke it, when its administrator is suspended, or when they are
no longer a platform administrator.

Your install lists its whole API at `/api/_docs`. The calls you are most
likely to want:

| To | Call |
|---|---|
| Create an organization and invite its first administrator | `POST /api/platform/provision` |
| See how that is going | `GET /api/platform/provision/{job_id}` |
| Try a failed one again | `PUT /api/platform/provision/{job_id}/retry` |
| Suspend or reactivate one, or set its notice | `PUT /api/platform/organizations/{organization_id}` |
| Limit its storage | `PUT /api/platform/organizations/{organization_id}/storage` |

List the apps the organization should have in `applications`: it starts with
none. Creating one emails its administrator an invitation, unless you send
`"send_welcome_email": false`. Then send them the link yourself:
`/activate?token=` and the `invitation_token` in the job's
`create_admin_user` step. It works for seven days. The job's `admin_status`
turns from `invited` to `active` once they have set a password.

`"with_demo_data": true` fills the organization with sample records and
images, which takes a few minutes: the call answers `202` at once, and the
job's `status` becomes `completed` when they are in.

## Put a notice across the top

Everyone in the organization sees it on every page of the app, until you take
it down:

```json
{"notice": {"text": "Madrona will be unavailable on Sunday from 6 to 8 am.",
            "links": [{"label": "Details", "url": "https://status.example.org"}]}}
```

Text up to 300 characters, and up to three links. Send `{"notice": null}` to
take it down.
