"""
Media IIIF API endpoints (FastAPI).

  - IIIF Image API: public manifest, collection manifest, media info.json and
    images, authenticated manifest
  - Permanent addresses: an object (/object/{id}), its manifest, JSON-LD and
    canvases, and a file (/media/{id}); an organization (/org/{slug}), its
    collection and activity stream. /org/{slug}/object/... opens an object by
    its number too. They are built in services/uri_persistence.py;
    frontend/nginx.conf proxies them here.

Migrated from app/api/iiif.py and app/api/iiif_lod.py.
"""

import logging
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session, selectinload

from app.database import get_admin_db, get_db
from app.fastapi_app.dependencies.auth import AuthContext, require_permission
from app.models import (
    CollectionObject,
    CollectionObjectMedia,
    Media,
    Organization,
    URIRegistry,
)
from app.permissions import Permission
from app.services.api_security import escape_ilike
from app.services.uri_persistence import (
    URIStatus,
    find_object_by_address,
    find_objects_by_address,
    organization_uri,
    public_object_page,
    record_uri,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["media-iiif"])


# ============================================================================
# CONTENT TYPE CONSTANTS
# ============================================================================

IIIF_PRESENTATION_CT = 'application/ld+json;profile="http://iiif.io/api/presentation/3/context.json"'
IIIF_IMAGE_CT = 'application/ld+json;profile="http://iiif.io/api/image/3/context.json"'
JSONLD_CONTENT_TYPE = "application/ld+json"


# ============================================================================
# HELPERS
# ============================================================================


def _get_preferred_format(request: Request) -> str:
    """Determine preferred response format from Accept header."""
    accept = request.headers.get("accept", "")
    if "application/ld+json" in accept:
        return "jsonld"
    if "application/json" in accept:
        return "json"
    if "text/html" in accept:
        return "html"
    return "jsonld"


def _load_media_links(db: Session, object_id: UUID, *, published_only: bool = False) -> list:
    """Load ordered media links with their media objects.

    `published_only=True` is the guard for the anonymous public IIIF routes:
    it includes only `is_published` media, so the BYPASSRLS session those
    routes use can never surface internal/unpublished media. Links whose media
    is unpublished are dropped entirely.
    """
    media_links = (
        db.query(CollectionObjectMedia)
        .filter(CollectionObjectMedia.object_id == object_id)
        .order_by(
            CollectionObjectMedia.is_primary.desc(),
            CollectionObjectMedia.sort_order,
        )
        .all()
    )
    # Eager-load derivatives so the manifest builder can pick a display
    # source (access_master) without N+1 queries.
    result = []
    for link in media_links:
        media_query = db.query(Media).options(selectinload(Media.derivatives)).filter(
            Media.media_id == link.media_id
        )
        if published_only:
            # Published, and owned by the object's organization: a link row
            # must not carry another organization's file onto a public page.
            media_query = media_query.filter(
                Media.is_published.is_(True),
                Media.organization_id == CollectionObject.organization_id,
                CollectionObject.object_id == object_id,
            )
        media = media_query.first()
        if published_only and media is None:
            # Unpublished media never appears in a public manifest. Skip the
            # link WITHOUT assigning to link.media — setting the relationship to
            # None on a persistent row makes autoflush try to null its FK
            # (media_id is part of the PK) and raises.
            continue
        link.media = media
        result.append(link)
    return result


def _iiif_json_response(data: dict, content_type: str = IIIF_PRESENTATION_CT, cache_max_age: int = 300) -> JSONResponse:
    """Create a JSONResponse with IIIF headers."""
    return JSONResponse(
        content=data,
        headers={
            "Content-Type": content_type,
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": f"public, max-age={cache_max_age}",
        },
    )


# ============================================================================
# IIIF IMAGE API ROUTES (from iiif.py)
# ============================================================================


@router.get("/iiif/3/{object_id}/manifest.json", summary="Get object manifest")
def get_object_manifest(
    object_id: UUID,
    db: Session = Depends(get_admin_db),
):
    """Public IIIF Presentation 3.0 manifest for a collection object.

    Anonymous and cross-org by design (IIIF interoperability), so it runs on
    the BYPASSRLS session — which makes the publish-to-expose guards the ONLY
    access control. Both are mandatory:
      * the object must be `is_discoverable` (the institution's deliberate
        publish act) — otherwise 404, indistinguishable from nonexistent;
      * only `is_published` media are included, and a discoverable object with
        no published media is a 404 (no empty public manifest).
    The manifest itself currently exposes only the object title + published
    images; any future descriptive metadata MUST go through a public-safe
    field whitelist before being added here.
    """
    obj = (
        db.query(CollectionObject)
        .filter(CollectionObject.object_id == object_id)
        .first()
    )
    # Discoverable, not deleted, not hidden as deaccessioned (Discover gates).
    if not _lod_object_is_public(db, obj):
        raise HTTPException(status_code=404, detail="Object not found")

    media_links = _load_media_links(db, object_id, published_only=True)
    if not media_links:
        raise HTTPException(status_code=404, detail="No published media for this object")

    # Get organization name for attribution
    org_name = None
    if obj.organization_id:
        org = (
            db.query(Organization)
            .filter(Organization.organization_id == obj.organization_id)
            .first()
        )
        if org:
            org_name = org.name

    from app.services.iiif_presentation import IIIFPresentationService

    # Public mode on a fresh instance: renditions only, the master only when
    # the file's public download level allows originals. Mutating the shared
    # singleton (as this did) also leaked one request's session into the next.
    service = IIIFPresentationService(db_session=db, public=True)
    manifest = service.generate_manifest(obj, media_links, org_name)

    return _iiif_json_response(manifest, IIIF_PRESENTATION_CT, cache_max_age=300)


@router.get("/iiif/3/collection/{collection_id}/manifest.json", summary="Get collection manifest")
def get_collection_manifest(
    collection_id: str,
    request: Request,
    label: str = Query("Collection"),
    description: str = Query(None),
    object_ids: str = Query(None),
    db: Session = Depends(get_admin_db),
):
    """Public IIIF Collection manifest for a group of objects.

    Anonymous + BYPASSRLS like the object manifest, so the discoverable gate is
    mandatory: only `is_discoverable` objects are listed; non-discoverable IDs
    are silently dropped rather than leaked.
    """
    objects = []
    if object_ids:
        parsed_ids = [UUID(oid.strip()) for oid in object_ids.split(",")]
        objects = [
            obj
            for obj in db.query(CollectionObject)
            .filter(
                CollectionObject.object_id.in_(parsed_ids),
                CollectionObject.is_discoverable.is_(True),
                CollectionObject.is_deleted.is_(False),
            )
            .all()
            if _lod_object_is_public(db, obj)
        ]

    from app.services.iiif_presentation import get_iiif_presentation_service

    service = get_iiif_presentation_service()
    manifest = service.generate_collection_manifest(
        collection_id, objects, label, description, query=request.url.query,
    )

    return _iiif_json_response(manifest, IIIF_PRESENTATION_CT, cache_max_age=300)


def _public_iiif_media(db: Session, media_id: UUID) -> Media:
    """The image the anonymous Image API may serve, or 404.

    The Discover gates: published, linked to a public object of its own
    organization, and that organization has the Discover app on.
    Unpublished, unlinked, hidden-object, switched-off and nonexistent media
    are one indistinguishable 404. Callers answer 404 for a published image
    with no rendition as well: it has no public source (never the master).
    """
    from app.services.discover_media import get_public_media
    from app.services.discovery_service import get_portal_org_by_id

    media = (
        db.query(Media)
        .filter(Media.media_id == media_id, Media.is_published.is_(True))
        .first()
    )
    org = None
    if media is not None:
        org = get_portal_org_by_id(db, media.organization_id)
    if media is None or org is None or get_public_media(db, org, media_id) is None:
        raise HTTPException(status_code=404, detail="Media not found")

    if media.media_type != "image":
        raise HTTPException(status_code=400, detail="Only images support IIIF")
    return media


_NO_RENDITION = "No public image rendition for this media"


@router.get("/iiif/3/media/{media_id}", summary="Get media image service")
def get_media_image_service(media_id: UUID, db: Session = Depends(get_admin_db)):
    """The image service's own address, which manifests name: its info.json, as
    the Image API recommends (section 2)."""
    from app.services.iiif_public_image import public_service_id

    media = _public_iiif_media(db, media_id)
    return RedirectResponse(
        url=f"{public_service_id(media)}/info.json",
        status_code=303,
        headers={"Access-Control-Allow-Origin": "*"},
    )


@router.get("/iiif/3/media/{media_id}/info.json", summary="Get media info")
def get_media_info(
    media_id: UUID,
    db: Session = Depends(get_admin_db),
):
    """Public IIIF Image API 3.0 info.json for a media item.

    Anonymous + BYPASSRLS, so the Discover gates are the access control (see
    _public_iiif_media). The service describes the published rendition, never
    the master: width/height are the rendition's, and maxWidth/maxHeight
    advertise the public size cap (services/iiif_public_image.py). Image
    requests against this service id are answered by get_media_image below.
    It used to redirect to the image server's info.json for the master.
    """
    from app.services.iiif_image import IIIFImageService
    from app.services import iiif_public_image as pub

    media = _public_iiif_media(db, media_id)
    service_id = pub.public_service_id(media)
    if IIIFImageService.is_available():
        source = pub.public_iiif_source(media)
        info = pub.info_json(service_id, source) if source else None
    else:
        # No image server, so no region or tile requests can be answered:
        # the stored sizes only.
        renditions = pub.static_renditions(media)
        info = pub.static_info_json(service_id, renditions) if renditions else None
    if info is None:
        raise HTTPException(status_code=404, detail=_NO_RENDITION)

    return _iiif_json_response(info, IIIF_IMAGE_CT, cache_max_age=3600)


@router.get(
    "/iiif/3/media/{media_id}/{region}/{size}/{rotation}/{quality}.{fmt}",
    summary="Get public media image",
)
def get_media_image(
    media_id: UUID,
    region: str,
    size: str,
    rotation: str,
    quality: str,
    fmt: str,
    db: Session = Depends(get_admin_db),
):
    """Public IIIF Image API 3.0 image request, served from the rendition.

    The request is validated against the rendition and the public size cap
    before anything reaches the image server: ``max`` returns the capped
    image; any other size beyond maxWidth/maxHeight is a 400. Cantaloupe is
    asked for the rendition by its storage key with an explicit pixel region
    and size, so neither the master nor an uncapped size can come back.

    With no image server, the whole image at a stored size is answered by
    redirecting to the stored file (compliance level 0).
    """
    from app.services.iiif_image import IIIFImageService, get_iiif_image_service
    from app.services import iiif_public_image as pub

    media = _public_iiif_media(db, media_id)

    if not IIIFImageService.is_available():
        return _stored_image_response(db, media, region, size, rotation, quality, fmt)

    source = pub.public_iiif_source(media)
    if source is None:
        raise HTTPException(status_code=404, detail=_NO_RENDITION)

    try:
        plan = pub.plan_request(source, region, size, rotation, quality, fmt)
    except pub.IIIFRequestError as e:
        raise HTTPException(status_code=400, detail=str(e))

    url = pub.upstream_url(get_iiif_image_service().server_url, source, plan)
    try:
        status, content, content_type = pub.fetch_upstream(url)
    except Exception as e:  # noqa: BLE001 - an unreachable image server is a gateway error
        logger.warning("IIIF image server request failed for %s: %s", media_id, e)
        raise HTTPException(status_code=502, detail="Image server unavailable")
    if status != 200:
        logger.warning("IIIF image server returned %s for media %s", status, media_id)
        raise HTTPException(status_code=502, detail="Image server error")

    return Response(
        content=content,
        media_type=content_type or plan.content_type,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "public, max-age=3600",
        },
    )


def _stored_image_response(
    db: Session, media: Media, region: str, size: str, rotation: str, quality: str, fmt: str,
) -> Response:
    """Answer an image request from the files already in storage."""
    from app.services import iiif_public_image as pub
    from app.services.uploads import get_org_media_url

    renditions = pub.static_renditions(media)
    if not renditions:
        raise HTTPException(status_code=404, detail=_NO_RENDITION)
    try:
        chosen = pub.pick_static(renditions, region, size, rotation, quality, fmt)
    except pub.IIIFRequestError as e:
        raise HTTPException(status_code=400, detail=str(e))

    url = get_org_media_url(
        chosen.s3_key,
        organization_id=str(media.organization_id),
        db_session=db,
        expiry_seconds=3600,
    )
    if not url:
        raise HTTPException(status_code=502, detail="Image storage unavailable")
    return RedirectResponse(
        url=url,
        status_code=302,
        headers={
            "Access-Control-Allow-Origin": "*",
            # Well inside the signature's hour, so a cached redirect never
            # leads to an expired one.
            "Cache-Control": "public, max-age=300",
        },
    )


@router.get("/api/organizations/{org_id}/iiif/objects/{object_id}/manifest.json", summary="Get authenticated manifest")
def get_authenticated_manifest(
    org_id: UUID,
    object_id: UUID,
    auth: AuthContext = Depends(require_permission(Permission.MEDIA_VIEW)),
    db: Session = Depends(get_db),
):
    """Get IIIF manifest with authentication (for internal use)."""
    obj = (
        db.query(CollectionObject)
        .filter(
            CollectionObject.object_id == object_id,
            CollectionObject.organization_id == org_id,
        )
        .first()
    )
    if not obj:
        raise HTTPException(status_code=404, detail="Object not found")

    media_links = _load_media_links(db, object_id)

    org = (
        db.query(Organization)
        .filter(Organization.organization_id == org_id)
        .first()
    )
    org_name = org.name if org else None

    from app.services.iiif_presentation import IIIFPresentationService

    service = IIIFPresentationService(db_session=db)
    manifest = service.generate_manifest(obj, media_links, org_name)

    return JSONResponse(
        content=manifest,
        headers={"Content-Type": IIIF_PRESENTATION_CT},
    )


# ============================================================================
# IIIF LOD ROUTES (from iiif_lod.py)
# ============================================================================


# Database session for the anonymous LOD routes.
#
# These routes used to take `get_db`: the app role (NOBYPASSRLS) with no org
# context, because an anonymous request has no user and therefore no org.
# Every org-scoped read — the organization lookup by slug included — came
# back empty, so in production they 404'd for public records too; only the
# superuser test connection made them look working. They now use the owner
# session like the other anonymous surfaces (Discover, the /iiif/3/ routes),
# which makes the code-level gates the access control:
#   * the organization comes from the URL slug (active orgs with the Discover
#     app on), and every query below is scoped to it — nothing resolves
#     across organizations;
#   * objects must pass the Discover gates (_lod_object_is_public);
#   * media must be published and linked to a public object of the org.
# tests/test_lod_routes_app_role.py runs these routes under the production
# roles.
_lod_db = get_admin_db


def _lod_org(db: Session, org_slug: str) -> Organization:
    """The organization a stable URI names, if it publishes through Discover.

    With Discover off the portal is offline, and so is everything these
    routes describe: they answer exactly as for an unknown organization.
    """
    from app.services.discovery_service import get_portal_org

    org = get_portal_org(db, org_slug)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return org


def _lod_object_is_public(db: Session, obj: CollectionObject | None) -> bool:
    """The Discover gates for an object reached by id or stable URI.

    Discoverable, not deleted, not hidden as deaccessioned, and its
    organization has the Discover app on. The /iiif/3/ routes take a bare
    object id, so the last check is the only thing that closes them when an
    organization switches Discover off.
    """
    from app.services.deaccession_visibility import public_object_visible
    from app.services.discovery_service import get_portal_org_by_id

    return bool(
        obj is not None
        and obj.is_discoverable
        and not obj.is_deleted
        and public_object_visible(obj, db)
        and get_portal_org_by_id(db, obj.organization_id) is not None
    )


def _moved_or_gone(record: URIRegistry, suffix: str) -> Response | None:
    """The answer for a record that was merged into another (redirect) or
    deleted (410), or None."""
    if record.status == URIStatus.REDIRECT.value:
        return RedirectResponse(url=f"{record.redirect_to}{suffix}", status_code=301)
    if record.status == URIStatus.TOMBSTONE.value:
        return JSONResponse(
            status_code=410,
            content={
                "error": "Gone",
                "message": "This resource has been deleted",
                "reason": record.tombstone_reason,
            },
        )
    return None


# What an address names: (organization, public object, None), or
# (None, None, response) for one whose record was merged or deleted. Anything
# else is a 404, an object that is not public included.
_Found = tuple[Organization | None, CollectionObject | None, Response | None]


def _object_by_id(db: Session, object_id: str, suffix: str = "") -> _Found:
    """What /object/{id} names. The record says whose it is."""
    from app.services.discovery_service import get_portal_org_by_id

    try:
        record_id = UUID(object_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Object not found")

    obj = db.query(CollectionObject).filter(CollectionObject.object_id == record_id).first()
    names = db.query(URIRegistry).filter(
        URIRegistry.entity_type == "collection_object",
        URIRegistry.entity_id == record_id,
    )
    if obj is not None:
        names = names.filter(URIRegistry.organization_id == obj.organization_id)
    records = names.order_by(URIRegistry.updated_at.desc()).all()
    if records and all(r.status != URIStatus.ACTIVE.value for r in records):
        elsewhere = _moved_or_gone(records[0], suffix)
        if elsewhere and get_portal_org_by_id(db, records[0].organization_id):
            return None, None, elsewhere

    if not _lod_object_is_public(db, obj):
        raise HTTPException(status_code=404, detail="Object not found")
    return get_portal_org_by_id(db, obj.organization_id), obj, None


def _object_by_name(db: Session, org_slug: str, public_id: str, suffix: str = "") -> _Found:
    """What /org/{slug}/object/{public_id} names: an object of that
    organization, by a name from the registry, its id or its number."""
    org = _lod_org(db, org_slug)
    record = (
        db.query(URIRegistry)
        .filter(
            URIRegistry.organization_id == org.organization_id,
            URIRegistry.entity_type == "collection_object",
            URIRegistry.public_id == public_id,
        )
        .first()
    )
    if record:
        elsewhere = _moved_or_gone(record, suffix)
        if elsewhere:
            return None, None, elsewhere
        obj = (
            db.query(CollectionObject)
            .filter(
                CollectionObject.object_id == record.entity_id,
                CollectionObject.organization_id == org.organization_id,
            )
            .first()
        )
    else:
        obj = find_object_by_address(db, org.organization_id, public_id)
    if not _lod_object_is_public(db, obj):
        raise HTTPException(status_code=404, detail="Object not found")
    return org, obj, None


def _see_page(url: str) -> RedirectResponse:
    """303 from what an address names to a page about it, for a browser."""
    return RedirectResponse(url=url, status_code=303, headers={"Vary": "Accept"})


def _manifest_response(db: Session, org: Organization, obj: CollectionObject) -> JSONResponse:
    """A public object's IIIF manifest, published media only."""
    media_links = _load_media_links(db, obj.object_id, published_only=True)

    from app.services.iiif_lod import get_iiif_lod_service

    service = get_iiif_lod_service()
    manifest = service.generate_manifest(
        obj=obj,
        media_items=media_links,
        organization=org,
        org_slug=org.slug,
    )

    # Five minutes, as for the /iiif/3/ manifests: an address that names a
    # record and not the organization is out of reach of services/cdn_purge.py,
    # so this is how long a record made private can be served from a cache.
    response = _iiif_json_response(manifest, IIIF_PRESENTATION_CT, cache_max_age=300)
    # The object's own address answers a browser differently.
    response.headers["Vary"] = "Accept"
    return response


@router.head("/org/{org_slug}", include_in_schema=False)
@router.get("/org/{org_slug}", summary="Resolve organization uri")
def resolve_organization_uri(
    org_slug: str,
    request: Request,
    db: Session = Depends(_lod_db),
):
    """The organization: its public site for a browser, JSON-LD otherwise."""
    from app.config import get_settings

    org = _lod_org(db, org_slug)
    site = f"{get_settings().app_base_url.rstrip('/')}/c/{org.slug}"
    if _get_preferred_format(request) == "html":
        return _see_page(site)
    return JSONResponse(
        content={
            "@context": "https://schema.org/",
            "@type": "Organization",
            "@id": organization_uri(org.slug),
            "name": org.name,
            "url": site,
        },
        headers={
            "Content-Type": JSONLD_CONTENT_TYPE,
            "Access-Control-Allow-Origin": "*",
            "Vary": "Accept",
        },
    )


# An object, at its permanent address and by name under its organization.
#
# Plain `def`, not `async def`: these call blocking DB code, which FastAPI
# runs in its threadpool only for non-async endpoints.
#
# The .jsonld routes come before the plain ones, which would otherwise take
# "<id>.jsonld" as an id.


@router.head("/object/{object_id}/manifest", include_in_schema=False)
@router.get("/object/{object_id}/manifest", summary="Get object manifest")
def get_record_manifest(object_id: str, db: Session = Depends(_lod_db)):
    """An object's IIIF Presentation 3.0 manifest."""
    org, obj, elsewhere = _object_by_id(db, object_id, "/manifest")
    return elsewhere or _manifest_response(db, org, obj)


@router.head("/org/{org_slug}/object/{public_id}/manifest", include_in_schema=False)
@router.get("/org/{org_slug}/object/{public_id}/manifest", summary="Get object manifest lod")
@router.get("/org/{org_slug}/object/{public_id}/manifest.json", summary="Get object manifest lod json")
def get_object_manifest_lod(org_slug: str, public_id: str, db: Session = Depends(_lod_db)):
    """An object's IIIF Presentation 3.0 manifest, by the object's number."""
    org, obj, elsewhere = _object_by_name(db, org_slug, public_id, "/manifest")
    return elsewhere or _manifest_response(db, org, obj)


def _object_jsonld_response(db: Session, found: _Found) -> Response:
    from app.fastapi_app.routers.lod_exports import public_object_jsonld_response

    org, obj, elsewhere = found
    return elsewhere or public_object_jsonld_response(db, org, obj)


@router.head("/object/{object_id}.jsonld", include_in_schema=False)
@router.get("/object/{object_id}.jsonld", summary="Get object jsonld")
def get_record_jsonld(object_id: str, db: Session = Depends(_lod_db)):
    """An object as Schema.org JSON-LD."""
    return _object_jsonld_response(db, _object_by_id(db, object_id, ".jsonld"))


@router.head("/org/{org_slug}/object/{public_id}.jsonld", include_in_schema=False)
@router.get("/org/{org_slug}/object/{public_id}.jsonld", summary="Get object jsonld lod")
def get_object_jsonld_lod(org_slug: str, public_id: str, db: Session = Depends(_lod_db)):
    """An object as Schema.org JSON-LD, by the object's number."""
    return _object_jsonld_response(db, _object_by_name(db, org_slug, public_id, ".jsonld"))


def _object_response(db: Session, request: Request, found: _Found) -> Response:
    """An object's own address: its public page for a browser, its IIIF
    manifest otherwise."""
    org, obj, elsewhere = found
    if elsewhere:
        return elsewhere
    if _get_preferred_format(request) == "html":
        return _see_page(public_object_page(org.slug, obj.object_id))
    return _manifest_response(db, org, obj)


@router.head("/object/{object_id}", include_in_schema=False)
@router.get("/object/{object_id}", summary="Resolve object address")
def resolve_record_uri(object_id: str, request: Request, db: Session = Depends(_lod_db)):
    """An object's permanent address: its public page for a browser, its IIIF
    manifest otherwise."""
    return _object_response(db, request, _object_by_id(db, object_id))


@router.head("/org/{org_slug}/object/{public_id}", include_in_schema=False)
@router.get("/org/{org_slug}/object/{public_id}", summary="Resolve object uri")
def resolve_object_uri(
    org_slug: str, public_id: str, request: Request, db: Session = Depends(_lod_db),
):
    """An object by its number: its public page for a browser, its IIIF
    manifest otherwise."""
    return _object_response(db, request, _object_by_name(db, org_slug, public_id))


def _canvas_response(db: Session, canvas: str, found: _Found) -> Response:
    """One canvas. ``canvas`` is the id of the file it shows, or its place in
    the manifest counting from 1."""
    _, obj, elsewhere = found
    if elsewhere:
        return elsewhere

    # Same published-only list as the manifest, so canvas numbers match it.
    media_links = _load_media_links(db, obj.object_id, published_only=True)
    position, link = next(
        (
            (n, link) for n, link in enumerate(media_links, 1)
            if link.media and canvas.lower() in (str(n), str(link.media_id))
        ),
        (None, None),
    )
    if link is None:
        raise HTTPException(status_code=404, detail="Canvas not found")

    from app.services.iiif_lod import get_iiif_lod_service

    return JSONResponse(
        content=get_iiif_lod_service()._create_canvas(
            link.media, position, link.caption_override, obj,
        ),
        headers={
            "Content-Type": IIIF_PRESENTATION_CT,
            "Access-Control-Allow-Origin": "*",
        },
    )


@router.get("/object/{object_id}/canvas/{canvas}", summary="Get object canvas")
def get_record_canvas(object_id: str, canvas: str, db: Session = Depends(_lod_db)):
    """One canvas of an object's manifest."""
    return _canvas_response(db, canvas, _object_by_id(db, object_id, f"/canvas/{canvas}"))


@router.get("/org/{org_slug}/object/{public_id}/canvas/{canvas}", summary="Get canvas")
def get_canvas(org_slug: str, public_id: str, canvas: str, db: Session = Depends(_lod_db)):
    """One canvas of an object's manifest, by the object's number."""
    return _canvas_response(db, canvas, _object_by_name(db, org_slug, public_id, f"/canvas/{canvas}"))


@router.get("/org/{org_slug}/collection", summary="Get lod public collection")
def get_lod_public_collection(
    org_slug: str,
    request: Request,
    limit: int = Query(100, le=1000),
    db: Session = Depends(_lod_db),
):
    """The organization's public collection: its site for a browser, a IIIF
    Collection of its objects otherwise."""
    from app.config import get_settings

    org = _lod_org(db, org_slug)
    if _get_preferred_format(request) == "html":
        return _see_page(f"{get_settings().app_base_url.rstrip('/')}/c/{org.slug}")
    return get_lod_collection_manifest(
        org_slug, None, request, label=org.name or "Collection", description=None,
        object_ids=None, classification=None, limit=limit, db=db,
    )


@router.get("/org/{org_slug}/collection/{collection_id}", summary="Get lod collection manifest")
def get_lod_collection_manifest(
    org_slug: str,
    collection_id: str,
    request: Request,
    label: str = Query("Collection"),
    description: str = Query(None),
    object_ids: str = Query(None),
    classification: str = Query(None),
    limit: int = Query(100, le=1000),
    db: Session = Depends(_lod_db),
):
    """Get a IIIF Collection manifest (public LOD)."""
    org = _lod_org(db, org_slug)

    if object_ids:
        public_ids = [pid.strip() for pid in object_ids.split(",")]
        found = find_objects_by_address(db, org.organization_id, public_ids)
        objects = [
            found[pid] for pid in public_ids
            # Named IDs get the same gates as the listing below.
            if pid in found and _lod_object_is_public(db, found[pid])
        ]
    else:
        from app.models import ObjectClassification, LookupValue

        from app.services.discover_media import public_object_clauses

        query = db.query(CollectionObject).filter(
            CollectionObject.organization_id == org.organization_id,
            *public_object_clauses(db, org.organization_id),
        )

        if classification:
            query = query.filter(
                CollectionObject.object_id.in_(
                    db.query(ObjectClassification.object_id)
                    .join(
                        LookupValue,
                        ObjectClassification.value_id == LookupValue.value_id,
                    )
                    .filter(LookupValue.label.ilike(f"%{escape_ilike(classification)}%", escape="\\"))
                )
            )

        objects = (
            query.order_by(CollectionObject.object_number).limit(limit).all()
        )

    from app.services.iiif_lod import get_iiif_lod_service

    service = get_iiif_lod_service()
    manifest = service.generate_collection_manifest(
        collection_id=collection_id,
        objects=objects,
        label=label,
        description=description,
        organization=org,
        org_slug=org.slug,
        query=request.url.query,
    )

    return JSONResponse(
        content=manifest,
        headers={
            "Content-Type": IIIF_PRESENTATION_CT,
            "Access-Control-Allow-Origin": "*",
            "Vary": "Accept",
        },
    )


@router.get("/org/{org_slug}/activity", summary="Get activity stream")
def get_activity_stream(
    org_slug: str,
    since: str = Query(None),
    limit: int = Query(100, le=1000),
    db: Session = Depends(_lod_db),
):
    """Get IIIF Change Discovery activity stream (public LOD)."""
    org = _lod_org(db, org_slug)

    from app.services.discover_media import public_object_clauses

    query = (
        db.query(CollectionObject)
        .filter(
            CollectionObject.organization_id == org.organization_id,
            *public_object_clauses(db, org.organization_id),
        )
        .order_by(CollectionObject.updated_at.desc())
    )

    if since:
        since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
        query = query.filter(CollectionObject.updated_at > since_dt)

    objects = query.limit(limit).all()

    activities = []
    for obj in objects:
        manifest_uri = f"{record_uri('collection_object', obj.object_id)}/manifest"
        activities.append(
            {
                "type": "Update",
                "object": {"id": manifest_uri, "type": "Manifest"},
                "endTime": obj.updated_at.isoformat() if obj.updated_at else None,
            }
        )

    stream = {
        "@context": "http://iiif.io/api/discovery/1/context.json",
        "id": f"{organization_uri(org.slug)}/activity",
        "type": "OrderedCollection",
        "totalItems": len(activities),
        "orderedItems": activities,
    }

    return JSONResponse(
        content=stream,
        headers={
            "Content-Type": JSONLD_CONTENT_TYPE,
            "Access-Control-Allow-Origin": "*",
        },
    )


@router.head("/media/{media_id}", include_in_schema=False)
@router.get("/media/{media_id}", summary="Get media record")
def get_media_record(media_id: str, db: Session = Depends(_lod_db)):
    """A published file's permanent address: its description as JSON-LD."""
    from app.services.discovery_service import get_portal_org_by_id

    try:
        record_id = UUID(media_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Media not found")
    # The record says whose it is.
    org = get_portal_org_by_id(
        db, db.query(Media.organization_id).filter(Media.media_id == record_id).scalar(),
    )
    if not org:
        raise HTTPException(status_code=404, detail="Media not found")
    return _media_response(db, org, record_id)


@router.head("/org/{org_slug}/media/{public_id}", include_in_schema=False)
@router.get("/org/{org_slug}/media/{public_id}", summary="Get media lod")
def get_media_lod(org_slug: str, public_id: str, db: Session = Depends(_lod_db)):
    """A published file of the organization, as JSON-LD."""
    org = _lod_org(db, org_slug)
    try:
        record_id = UUID(public_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Media not found")
    return _media_response(db, org, record_id)


def _media_response(db: Session, org: Organization, media_id: UUID) -> JSONResponse:
    """A file as JSON-LD, if it passes the Discover gates: published, and
    linked to a public object of ``org``.

    This runs on the owner session (see _lod_db), so these checks are the
    access control: the id matches in full, never by prefix, and only within
    the organization.
    """
    from app.services.discover_media import get_public_media

    media = get_public_media(db, org, media_id)
    if not media:
        raise HTTPException(status_code=404, detail="Media not found")

    # Get parent objects
    links = (
        db.query(CollectionObjectMedia)
        .filter(CollectionObjectMedia.media_id == media.media_id)
        .all()
    )

    parent_objects = []
    for link in links:
        obj = (
            db.query(CollectionObject)
            .filter(
                CollectionObject.object_id == link.object_id,
                CollectionObject.organization_id == org.organization_id,
            )
            .first()
        )
        # A published file can be linked to a private record; name only the
        # public ones.
        if _lod_object_is_public(db, obj):
            parent_objects.append(
                {
                    "@id": record_uri("collection_object", obj.object_id),
                    "@type": "VisualArtwork",
                    "name": obj.title_links[0].title
                    if obj.title_links
                    else obj.object_name,
                }
            )

    jsonld = {
        "@context": "https://schema.org/",
        "@type": "ImageObject",
        "@id": record_uri("media", media.media_id),
        "name": media.title or media.filename,
        "description": media.description,
        "encodingFormat": media.mime_type,
        "width": {
            "@type": "QuantitativeValue",
            "value": media.width,
            "unitCode": "E37",
        },
        "height": {
            "@type": "QuantitativeValue",
            "value": media.height,
            "unitCode": "E37",
        },
    }

    if parent_objects:
        jsonld["isPartOf"] = parent_objects

    # The public Image API (rendition, capped), never the master.
    from app.services.iiif_image import IIIFImageService
    from app.services.iiif_public_image import public_iiif_source, public_service_id, static_renditions

    served = public_iiif_source if IIIFImageService.is_available() else static_renditions
    if served(media):
        service_id = public_service_id(media)
        jsonld["url"] = f"{service_id}/info.json"
        jsonld["contentUrl"] = f"{service_id}/full/max/0/default.jpg"

    return JSONResponse(
        content=jsonld,
        headers={
            "Content-Type": JSONLD_CONTENT_TYPE,
            "Access-Control-Allow-Origin": "*",
        },
    )
