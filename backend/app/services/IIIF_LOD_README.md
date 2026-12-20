# Permanent addresses, linked data and IIIF

How Madrona names published records for the outside world, and what each
address answers. IIIF Presentation API 3.0 manifests are the primary Linked
Open Data document; JSON-LD is offered beside them.

## Addresses

```
{LOD_BASE_URI, else APP_BASE_URL}/org/{org_slug}/{kind}/{id}

https://collections.example.org/org/city-museum/object/6f0c3c1e-...
https://collections.example.org/org/city-museum/object/6f0c3c1e-.../manifest
https://collections.example.org/org/city-museum/media/91ab77d0-...
```

They are built in one place, `uri_persistence.py`. Use `build_uri()` rather
than writing one out, so that a record has the same address in every document.

- **The host is the install's own.** `LOD_BASE_URI` is for a museum whose site
  has moved and whose old addresses must stay as they were. The old name still
  has to reach this server.
- **The id is the record's id.** Object numbers are corrected, reused and
  written in other scripts, and "1941.4" and "1941/4" reduce to the same
  hyphenated form. An address ending in an object number (`1941.4.1`, or
  `1941-4-1`) still opens the object, unless two objects share that form. It is
  not given out.
- **A canvas is named by its file**, not by its place in the manifest, so
  reordering an object's images doesn't move other people's annotations to the
  wrong picture. `/canvas/1` still works.
- **Changing an organization's slug changes its addresses.** Nothing redirects
  the old ones.

Every address in a manifest or a JSON-LD document must open.
`tests/test_permanent_addresses.py` follows them all.

## What each one answers

All are anonymous. They answer only for an organization with Discover on, and
only for records that pass the Discover gates: an object that is discoverable,
not deleted and not hidden as deaccessioned; a file that is published and
linked to such an object. Anything else is a 404.

| Address | A browser | Anything else |
|---------|-----------|---------------|
| `/org/{slug}` | 303 to the public site | JSON-LD `Organization` |
| `/org/{slug}/object/{id}` | 303 to the object's public page | IIIF manifest |
| `/org/{slug}/object/{id}/manifest` | IIIF manifest | IIIF manifest |
| `/org/{slug}/object/{id}.jsonld` | Schema.org JSON-LD | Schema.org JSON-LD |
| `/org/{slug}/object/{id}/canvas/{media_id}` | IIIF canvas | IIIF canvas |
| `/org/{slug}/media/{id}` | JSON-LD | JSON-LD |
| `/org/{slug}/collection` | 303 to the public site | IIIF collection of public objects |
| `/org/{slug}/collection/{name}?object_ids=` | IIIF collection | IIIF collection |
| `/org/{slug}/activity` | IIIF Change Discovery stream | the same |

`frontend/nginx.conf` proxies `/org/` and `/iiif/` to the API. A proxy of your
own in front of it needs nothing extra.

## Images

Canvases use the public Image API at `/iiif/3/media/{id}`, which serves
renditions and never the uploaded master (`iiif_public_image.py`).

- With an image server (`IIIF_IMAGE_SERVER_ENABLED`), any region and size up to
  the cap.
- Without one, compliance level 0: the whole image at the sizes already in
  storage, which `info.json` lists. Each request redirects to a freshly signed
  file, so the address itself never expires.

An image with no rendition keeps its canvas and shows nothing on it.

Viewers on other sites draw these images from the stored file, so on AWS S3 the
media bucket's CORS rules have to allow GET from any origin for them to work
there. The bundled object storage already does.

## The registry

`uri_registry` (`models/uri.py`) can hold addresses assigned by name, and can
answer for records that were merged (redirect) or deleted (410 Gone).
`URIPersistenceService` and `EntityMergeService` write it. **Nothing in the
application calls them yet**, so today every address is resolved from the
records themselves, and a deleted object's address is a 404.

People and other authorities have addresses only through the registry, and are
served only when they are the creator of a public object.

## Manifest metadata

CDWA (Categories for the Description of Works of Art) fields become IIIF
metadata, limited to the fields the organization shows publicly
(`public_object_fields.py`). Authority links go in each entry's `seeAlso`.

| IIIF label | Authorities |
|------------|-------------|
| Creator | ULAN, and others recorded on the creator |
| Place of Creation | TGN |
| Materials, Techniques | AAT |
| Type, Classification, Date, Dimensions, Subject, Provenance | none |

## Files

| File | Purpose |
|------|---------|
| `services/uri_persistence.py` | Builds and looks up addresses; the registry |
| `services/iiif_lod.py` | Manifests and collections at `/org/...` |
| `services/iiif_public_image.py` | The public Image API |
| `services/jsonld_export.py` | Schema.org JSON-LD |
| `fastapi_app/routers/media_iiif.py` | Routes for objects, media, collections, images |
| `fastapi_app/routers/lod_exports.py` | JSON-LD exports; routes for other record types |
