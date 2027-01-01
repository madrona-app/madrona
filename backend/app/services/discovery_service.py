"""
Shared discovery/public-facing helper functions.

Extracted from discover_public router so that mcp_server and other
consumers can use them without cross-router private imports.
"""
from __future__ import annotations

import logging
from urllib.parse import quote
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import (
    Application,
    CollectionObject,
    Media,
    MediaDerivative,
    Organization,
    OrganizationApplication,
)
from app.services.uploads import get_org_media_url

logger = logging.getLogger(__name__)


# Apps whose switch takes a public surface on or off: Discover (the portal,
# IIIF and linked data), Content (the site's pages and blog), Library (its
# public catalog, in the portal, and interlibrary loan's pages for readers,
# which the portal links to). Their public responses share the
# organization's slug-keyed cache.
PUBLIC_SURFACE_APPS = frozenset({"discover", "content", "library"})


def portal_app_changed(organization_id, org_slug: str | None, app_key: str) -> None:
    """Call after an organization's app switch is committed.

    Public responses are cached (services/public_cache) and the cache is read
    before the route looks up its organization, so switching Discover or
    Content off would leave cached pages up until they expire. Clearing the
    organization's public cache (Redis, then CDN) makes the switch immediate.
    """
    if app_key not in PUBLIC_SURFACE_APPS or not org_slug:
        return
    from app.services.cdn_purge import purge_cdn_for_org
    from app.services.public_cache import invalidate_org_cache

    invalidate_org_cache(org_slug)
    purge_cdn_for_org(organization_id)  # best-effort; logs and returns False on failure


def _public_org_query(db: Session, app_key: str):
    """Active organizations that have ``app_key`` switched on."""
    return (
        db.query(Organization)
        .join(OrganizationApplication, OrganizationApplication.organization_id == Organization.organization_id)
        .join(Application, Application.application_id == OrganizationApplication.application_id)
        .filter(
            Organization.status == "active",
            Application.key == app_key,
            OrganizationApplication.enabled.is_(True),
        )
    )


def get_public_org(db: Session, slug: str, app_key: str) -> Organization | None:
    """The active organization behind a public slug, if it has ``app_key`` on.

    None reads as an unknown organization, so a switched-off app's public
    routes answer exactly as for a slug that does not exist.
    """
    return _public_org_query(db, app_key).filter(Organization.slug == slug).first()


def public_app_on(db: Session, organization_id, app_key: str) -> bool:
    """Whether an active organization has ``app_key`` switched on."""
    return db.query(
        _public_org_query(db, app_key)
        .filter(Organization.organization_id == organization_id)
        .exists()
    ).scalar()


def get_portal_org(db: Session, slug: str) -> Organization | None:
    """The organization behind a public Discover portal slug, or None.

    The portal is the public surface that record apps (Collections today,
    Library later) publish into, and Discover is the app that turns it on.
    Returns None, so callers answer exactly as for an unknown portal, unless
    the organization is active AND has the Discover app enabled. Turning
    Discover off takes the portal offline, not just its settings screens.

    Every anonymous route that publishes an organization's records resolves
    the organization through here or :func:`get_portal_org_by_id`: the
    portal (discover_public, discover_ssr, discover_members), IIIF
    (media_iiif) and linked data (lod_exports).
    """
    return get_public_org(db, slug, "discover")


def get_portal_org_by_id(db: Session, organization_id) -> Organization | None:
    """:func:`get_portal_org` for routes that name a record, not a slug.

    The anonymous IIIF routes take an object or media id; the record's
    organization must have the portal on, or the record is not public.
    """
    if organization_id is None:
        return None
    return (
        _public_org_query(db, "discover")
        .filter(Organization.organization_id == organization_id)
        .first()
    )


def get_library_catalog_org(db: Session, slug: str) -> Organization | None:
    """The organization behind a portal slug whose Library catalog is public, or None.

    Three switches must all be on: the portal (Discover), the Library app, and
    the portal's "library catalog" setting, which is off until the
    organization turns it on. Every public Library route resolves its
    organization through here.
    """
    from app.models import DiscoverConfig

    org = get_portal_org(db, slug)
    if org is None or not public_app_on(db, org.organization_id, "library"):
        return None
    enabled = db.query(DiscoverConfig.library_catalog_enabled).filter(
        DiscoverConfig.organization_id == org.organization_id,
    ).scalar()
    return org if enabled else None


def get_visitor_org(db: Session, slug: str):
    """Resolve an active org by public slug for anonymous visitor requests.

    Used by the Guide visitor routes (agent, crm), which run on the request
    session and set an RLS context only once they know the organization.

    Must run BEFORE any RLS context exists, and the organizations table is
    RLS-protected — the app role sees zero rows without a context (the
    chicken-and-egg of anonymous slug resolution). Try the request session
    first (covers tests and session-unified setups), then fall back to a
    short-lived owner session, mirroring how the public discover router
    resolves orgs (it uses get_admin_db throughout).
    """
    org = db.query(Organization).filter(
        Organization.slug == slug,
        Organization.status == "active",
    ).first()
    if org:
        return org

    import types
    from app.tasks.rls_helpers import admin_db_session
    try:
        with admin_db_session() as admin_db:
            row = admin_db.query(
                Organization.organization_id,
                Organization.slug,
                Organization.status,
            ).filter(
                Organization.slug == slug,
                Organization.status == "active",
            ).first()
    except Exception:
        logger.exception("Owner-session org lookup failed for slug %s", slug)
        return None
    if not row:
        return None
    # Detached, read-only view — visitor endpoints only use organization_id
    return types.SimpleNamespace(
        organization_id=row.organization_id,
        slug=row.slug,
        status=row.status,
    )


def get_media_url(media_id, organization_id: UUID, db: Session, *, logo: bool = False) -> str | None:
    """Signed URL for a published image of the organization (logos, heroes).

    With ``logo=True`` (the header/footer logo slots only), a published image
    with no rendition is served as uploaded (discover_media.sign_public_logo).

    A rendition, never the uploaded master unless that file's public download
    level allows originals (discover_media.public_image_key). The media must
    belong to ``organization_id``: this is served anonymously.
    """
    if not media_id:
        return None
    media = db.query(Media).filter(
        Media.media_id == media_id,
        Media.organization_id == organization_id,
        Media.is_published == True,  # noqa: E712
    ).first()
    if not media:
        return None
    from app.services.discover_media import sign_public_image

    if logo:
        from app.services.discover_media import sign_public_logo

        return sign_public_logo(media, db, organization_id=organization_id)
    return sign_public_image(media, db, organization_id=organization_id)


def build_srcset_for_media(media_id: UUID, organization_id: UUID, db: Session) -> dict | None:
    """Build a srcset dict of derivative URLs for responsive images."""
    derivatives = (
        db.query(MediaDerivative)
        .filter(
            MediaDerivative.media_id == media_id,
            MediaDerivative.derivative_type.in_(["thumbnail", "small", "medium", "large"]),
            MediaDerivative.format.in_(["webp", "jpeg"]),
        )
        .order_by(MediaDerivative.width.asc())
        .all()
    )
    if not derivatives:
        return None

    result: dict[str, list[dict]] = {}
    org_id_str = str(organization_id)
    for d in derivatives:
        try:
            url = get_org_media_url(d.s3_key, organization_id=org_id_str, db_session=db, expiry_seconds=3600)
            result.setdefault(d.format, []).append({"url": url, "width": d.width, "height": d.height})
        except Exception:
            pass
    return result if result else None


def build_display_key_for_media(media, db: Session) -> str | None:
    """The key Discover should serve an image from — a rendition, never the master.

    Discover used to mint `Media.s3_key` directly. That is the uploaded
    original, so a public object page handed every visitor a full-resolution
    download of every image, regardless of the asset's rights or the
    organization's download settings — the same leak `_display_key_for_image`
    was introduced to close for the authenticated media routes. It also put
    multi-megabyte files into thumbnail-sized slots.

    Returns None when the media has no rendition at all, and callers then omit
    the image rather than substituting the master.
    """
    from app.serializers.media import _display_key_for_image

    return _display_key_for_image(media, db)


def get_display_title(title_links) -> str | None:
    """Extract the preferred display title from a list of title links."""
    if not title_links:
        return None
    preferred = next((t for t in title_links if t.is_preferred), None)
    if preferred:
        return preferred.title
    return title_links[0].title if title_links else None


def extract_creators_list(creators) -> list[str]:
    """Extract a flat list of creator name strings."""
    if not creators:
        return []
    result = []
    for c in creators:
        if isinstance(c, dict):
            name = c.get("value") or c.get("name")
            if name:
                result.append(name)
        elif isinstance(c, str) and c.strip():
            result.append(c.strip())
    return result


def get_primary_classification(obj) -> str | None:
    """Get the primary classification label for a collection object."""
    if hasattr(obj, 'classification_links') and obj.classification_links:
        first = obj.classification_links[0]
        if first.lookup_value:
            return first.lookup_value.label
    return None


def serialize_classifications(obj) -> list[dict]:
    """Serialize all classification links to a list of term dicts."""
    if not hasattr(obj, 'classification_links') or not obj.classification_links:
        return []
    return [
        {"term": cl.lookup_value.label if cl.lookup_value else None}
        for cl in obj.classification_links
    ]


def public_object_path(org_slug: str, object_number: str | None, object_id) -> str:
    """The path of an object's public page: by its number, or by its id where
    it has none or the number holds a slash, as 1985/12 does. A slash, even
    written %2F, ends that part of an address, so the page was never found."""
    by_number = object_number and "/" not in object_number
    name = quote(object_number, safe="") if by_number else str(object_id)
    return f"/c/{org_slug}/objects/{name}"


def resolve_discover_object(db: Session, org: Organization, identifier: str) -> CollectionObject | None:
    """Look up a discoverable object by UUID or object_number.

    Deaccessioned objects are not found while the organization hides them
    from search (services/deaccession_visibility.py).
    """
    from app.services.deaccession_visibility import public_visible_clause as _public_visible

    try:
        obj_uuid = UUID(identifier)
        obj = db.query(CollectionObject).filter(
            CollectionObject.object_id == obj_uuid,
            CollectionObject.organization_id == org.organization_id,
            CollectionObject.is_discoverable == True,  # noqa: E712
            _public_visible(db, org.organization_id),
        CollectionObject.is_deleted == False,  # noqa: E712
        ).first()
        if obj:
            return obj
    except ValueError:
        pass

    return db.query(CollectionObject).filter(
        CollectionObject.organization_id == org.organization_id,
        CollectionObject.object_number == identifier,
        CollectionObject.is_discoverable == True,  # noqa: E712
        _public_visible(db, org.organization_id),
        CollectionObject.is_deleted == False,  # noqa: E712
    ).first()


def build_related_should_clauses(obj, relationship_type: str = "all") -> list[dict]:
    """Build OpenSearch 'should' clauses for related object queries."""
    should_clauses = []

    if relationship_type in ("all", "same_artist"):
        creator_names = extract_creators_list(obj.creators)
        for name in creator_names[:3]:
            should_clauses.append({
                "nested": {
                    "path": "creators",
                    "query": {
                        "term": {"creators.name.keyword": {"value": name, "boost": 3.0}}
                    }
                }
            })

    if relationship_type in ("all", "same_period") and obj.style_period:
        should_clauses.append({
            "term": {"style_period": {"value": obj.style_period, "boost": 2.5}}
        })

    if relationship_type in ("all",):
        primary_classification = get_primary_classification(obj)
        if primary_classification:
            should_clauses.append({
                "term": {"classification": {"value": primary_classification, "boost": 2.0}}
            })

    if relationship_type in ("all", "same_place") and obj.creation_place:
        should_clauses.append({
            "term": {"creation_place.keyword": {"value": obj.creation_place, "boost": 1.5}}
        })

    if relationship_type in ("all", "same_materials") and obj.materials:
        for mat in obj.materials[:3]:
            mat_name = mat.get("value") or mat.get("name") if isinstance(mat, dict) else str(mat)
            if mat_name:
                should_clauses.append({
                    "nested": {
                        "path": "materials",
                        "query": {
                            "term": {"materials.name.keyword": {"value": mat_name, "boost": 1.0}}
                        }
                    }
                })

    if relationship_type in ("all",) and obj.object_type:
        should_clauses.append({
            "term": {"object_type": {"value": obj.object_type, "boost": 1.0}}
        })

    return should_clauses

def get_object_card_thumbnails(
    object_ids: list, organization_id, db: Session,
) -> dict[str, str]:
    """One small public thumbnail URL per object (published media only).

    Lean variant of the Discover srcset helper for chat object cards:
    prefers a small/thumbnail derivative, falls back to the base rendition.
    Returns {object_id_str: url}; objects without published media are absent.
    """
    from app.models import CollectionObjectMedia, Media, MediaDerivative

    if not object_ids:
        return {}

    rows = (
        db.query(
            CollectionObjectMedia.object_id,
            Media.media_id,
            Media.s3_key,
        )
        .join(Media, CollectionObjectMedia.media_id == Media.media_id)
        .filter(
            CollectionObjectMedia.object_id.in_(object_ids),
            Media.is_published == True,  # noqa: E712
        )
        .order_by(
            CollectionObjectMedia.is_primary.desc(),
            CollectionObjectMedia.sort_order,
        )
        .all()
    )

    primary: dict[str, tuple] = {}
    for row in rows:
        oid = str(row.object_id)
        if oid not in primary and row.s3_key:
            primary[oid] = (row.media_id, row.s3_key)
    if not primary:
        return {}

    derivs = (
        db.query(MediaDerivative)
        .filter(
            MediaDerivative.media_id.in_([mid for mid, _ in primary.values()]),
            MediaDerivative.derivative_type.in_(["small", "thumbnail"]),
            MediaDerivative.format.in_(["webp", "jpeg"]),
        )
        .order_by(MediaDerivative.width.desc())  # prefer 'small' over tiny thumbs
        .all()
    )
    best_deriv: dict = {}
    for d in derivs:
        best_deriv.setdefault(d.media_id, d.s3_key)

    org_str = str(organization_id)
    urls: dict[str, str] = {}
    for oid, (media_id, _master_key) in primary.items():
        # A rendition only. Falling back to the master (as this did) put the
        # full-resolution original behind a chat card thumbnail.
        key = best_deriv.get(media_id)
        if not key:
            continue
        try:
            urls[oid] = get_org_media_url(
                key, organization_id=org_str, db_session=db, expiry_seconds=3600,
            )
        except Exception:
            continue
    return urls

