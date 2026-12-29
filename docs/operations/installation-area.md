# The Installation area

Whoever runs a Madrona install has an area of their own at `/admin`, apart
from the organizations on it. It's in the menu under your name, as
**Installation**, for platform administrators only.

To make an account one, on the server:

```bash
docker compose exec backend python -m seeds.bootstrap_admin --email you@example.org --password 'choose-a-strong-one' --platform-admin
```

An organization's own administrators don't need any of this. They invite
people, set roles and turn on single sign-on in their organization, under
Admin.

| Page | What it's for |
|---|---|
| Overview | What needs attention, whether the server is well, and what people did lately |
| Organizations | Create one, change its name, address, time zone, apps and storage limit, suspend or delete it, put a notice up for its people, and add people from a file |
| Activity | Who signed in and who was given or lost access, in every organization; what was done to the organizations themselves; and email that didn't arrive |
| Errors | Every error in the server, its background jobs and people's browsers |
| Guide | How much each organization asks Guide, and what Guide is told before every conversation |
| Permissions | What each of Madrona's own roles may do, in every organization |
| Server | Whether each service works, and two things to try when a page looks wrong |

## Adding many people at once

Open an organization, then **People**, then **Add many from a file**. The file
is a CSV with a heading and a line for each person:

```csv
email,name,role
ana@example.org,Ana Silva,member
sam@example.org,Sam Lee,admin
```

`member` can look but not change anything; `admin` runs the organization. For
any other role, add them as a member and change it in the organization
afterwards. A file can hold 500 people. Lines that can't be used are named
before anything is added, and people who are already there are left as they are.

## Permissions

A change applies to everyone with the role, in every organization, from their
next request. A greyed tick is a permission the role has from another one:
Curator has everything Viewer has, for example, so take it from Viewer to take
it from both. What you take away stays away when Madrona restarts or is
upgraded. A new version can still give a role permissions that are new.

To change what people may do in one organization only, make a role there, under
Admin, Role Management.

## When a page looks wrong

- **A list or search is missing records that are there:** Server, Rebuild
  search. It reads one organization's records again, one app at a time. Nothing
  in the records changes and people can keep working.
- **The public site shows something old:** Server, Clear cached answers.
  Background jobs and sign-ins are left alone.

The same things can be done from another system:
[Platform administration from another system](platform-api.md).
