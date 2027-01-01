"""
MCP (Model Context Protocol) server for Madrona public collection data.

Exposes discoverable collection objects, exhibitions, events, and venues
as MCP tools that any MCP-compatible AI client (Claude Desktop, Cursor, etc.)
can query using natural language.

Authentication: X-API-Key header (same keys used for the DAM public API).
Org context is derived from the API key — clients don't need to know the org slug.

Served at /mcp (asgi.py). Clients POST each message there and the answer is
plain JSON; see MCPEndpoint.
"""

import functools
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import UUID

import anyio
import anyio.to_thread
from mcp.server.fastmcp import FastMCP
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from sqlalchemy.orm import Session
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from app.services.api_keys import APIKeyRefused, CheckedKey, check_api_key
from app.services.deaccession_visibility import public_visible_clause
from app.services.rls import set_rls_context_for_session

logger = logging.getLogger(__name__)

# It logs its start and its end, which here is every request.
logging.getLogger("mcp.server.streamable_http_manager").setLevel(logging.WARNING)


# =============================================================================
# Org context (populated by auth middleware, read by tools)
# =============================================================================

@dataclass(frozen=True)
class MCPOrgContext:
    organization_id: UUID
    slug: str


_mcp_org_ctx: ContextVar[MCPOrgContext | None] = ContextVar("_mcp_org_ctx", default=None)


def _get_org_ctx() -> MCPOrgContext:
    """Get the current org context. Raises if not authenticated."""
    ctx = _mcp_org_ctx.get()
    if ctx is None:
        raise RuntimeError("MCP org context not set — authentication middleware did not run")
    return ctx


@contextmanager
def _org_session(org: MCPOrgContext) -> Iterator[Session]:
    """A session scoped to the key's organization. Without that, row-level
    security shows the app's database role no rows at all."""
    from app.database import get_session

    with get_session() as db:
        set_rls_context_for_session(db, str(org.organization_id))
        yield db


# =============================================================================
# MCP Server
# =============================================================================

mcp = FastMCP(
    "Madrona Collections",
    instructions=(
        "Search and explore museum collection data. All tools operate within "
        "the scope of the museum organization associated with your API key."
    ),
)


# Each tool holds one database connection, and the pool keeps ten free for work
# outside ordinary requests (app/database.py).
_threads = anyio.CapacityLimiter(5)


def _on_a_thread(fn: Callable) -> Callable:
    """``fn`` for the MCP library to call. The tools wait on the database and
    on search, and the library calls a plain function on the event loop, where
    every other request would wait with it. An error is logged here: the
    library would send its text to the client."""

    @functools.wraps(fn)
    async def run(**arguments):
        try:
            return await anyio.to_thread.run_sync(functools.partial(fn, **arguments), limiter=_threads)
        except Exception:
            logger.exception("MCP: %s failed", fn.__name__)
            raise RuntimeError("Something went wrong on the server. The error has been logged.") from None

    return run


def _tool(fn: Callable) -> Callable:
    mcp.add_tool(_on_a_thread(fn))
    return fn


# =============================================================================
# Tools
# =============================================================================

@_tool
def search_objects(
    query: str = "",
    classification: str | None = None,
    object_type: str | None = None,
    creator: str | None = None,
    material: str | None = None,
    style_period: str | None = None,
    creation_place: str | None = None,
    on_display: bool | None = None,
    has_image: bool | None = None,
    sort: str = "relevance",
    limit: int = 20,
    offset: int = 0,
) -> dict:
    """Search collection objects by keyword and filters.

    Args:
        query: Search keywords (empty string returns all objects).
        classification: Filter by classification (e.g. "Paintings", "Sculpture").
        object_type: Filter by object type.
        creator: Filter by artist/creator name.
        material: Filter by material.
        style_period: Filter by style or period.
        creation_place: Filter by place of creation.
        on_display: If true, only objects currently on display.
        has_image: If true, only objects with images.
        sort: Sort order — "relevance", "title_asc", "title_desc", "date_asc", "date_desc", "newest".
        limit: Number of results (1-60, default 20).
        offset: Pagination offset.

    Returns:
        Dict with hits (list of objects), total count, facets, and next_offset.
    """
    org = _get_org_ctx()
    limit = max(1, min(60, limit))

    from app.search.collections.service import CollectionsSearchService, get_collections_search_service
    from app.search.collections.schemas import (
        CollectionsSearchRequest,
        CollectionsSearchQuery,
        CollectionsSearchFilters,
        SearchSort,
    )

    if not CollectionsSearchService.is_available():
        return {"hits": [], "total": 0, "facets": [], "next_offset": None}

    from app.search.collections.query_builder import CollectionsQueryBuilder
    from app.services import public_object_fields as pof

    from app.services.deaccession_visibility import hides_deaccessioned

    with _org_session(org) as db:
        public_keys = pof.get_public_field_keys(db, org.organization_id)
        hide_deacc = hides_deaccessioned(db, org.organization_id)

    def _if_public(param: str, value):
        return value if pof.filter_param_public(param, public_keys) else None

    q_str = query.strip() or None

    filters = CollectionsSearchFilters(
        is_discoverable=True,
        classification=_if_public("classification", [classification] if classification else None),
        object_type=_if_public("object_type", [object_type] if object_type else None),
        creator_name=_if_public("creator", creator),
        material=_if_public("material", material),
        style_period=_if_public("style_period", [style_period] if style_period else None),
        creation_place=_if_public("creation_place", creation_place),
        on_display=on_display,
        has_image=has_image,
        exclude_object_status=["deaccessioned"] if hide_deacc else None,
    )
    if sort in ("date_asc", "date_desc") and not pof.is_public("creation_date", public_keys):
        sort = "relevance"

    sort_map = {
        "relevance": SearchSort(field="_score", order="desc"),
        "title_asc": SearchSort(field="title.keyword", order="asc"),
        "title_desc": SearchSort(field="title.keyword", order="desc"),
        "date_asc": SearchSort(field="creation_date", order="asc"),
        "date_desc": SearchSort(field="creation_date", order="desc"),
        "newest": SearchSort(field="created_at", order="desc"),
    }
    sort_obj = sort_map.get(sort, sort_map["relevance"])

    search_request = CollectionsSearchRequest(
        query=CollectionsSearchQuery(
            q=q_str,
            fields=pof.search_fields(CollectionsQueryBuilder.DEFAULT_SEARCH_FIELDS, public_keys),
        ) if q_str else None,
        filters=filters,
        sort=sort_obj if sort != "relevance" or not q_str else None,
        limit=limit,
        offset=offset,
        include_facets=True,
        highlight=False,
    )

    with _org_session(org) as db:
        service = get_collections_search_service()
        response = service.search(search_request, org.organization_id, db_session=db)

        hits = []
        for h in response.hits:
            hits.append(pof.redact({
                "object_id": h.object_id,
                "object_number": h.object_number,
                "title": h.title,
                "brief_description": h.brief_description,
                "creators": [c.get("name") for c in (h.creators or []) if c.get("name")],
                "creation_date_display": h.creation_date.get("display") if h.creation_date else None,
                "classification": h.classification,
                "object_type": h.object_type,
            }, public_keys))

        facets = None
        if response.facets:
            facets = [
                {
                    "field": f.field,
                    "buckets": [{"key": b.key, "count": b.doc_count} for b in f.buckets],
                }
                for f in response.facets
                if pof.facet_public(f.field, public_keys)
            ]

    return {"hits": hits, "total": response.total, "facets": facets, "next_offset": response.next_offset}


@_tool
def get_object(object_id: str) -> dict:
    """Get full details for a collection object.

    Args:
        object_id: Object UUID or accession/object number.

    Returns:
        Object detail including titles, description, creators, dates, materials,
        measurements, inscriptions, provenance, and media URLs.
    """
    org = _get_org_ctx()

    from app.services.discovery_service import (
        resolve_discover_object as _resolve_discover_object,
        get_display_title as _get_display_title,
        extract_creators_list as _extract_creators_list,
        get_primary_classification as _get_primary_classification,
        serialize_classifications as _serialize_classifications,
        build_srcset_for_media as _build_srcset_for_media,
    )
    from app.models import CollectionObjectMedia, Media, Organization

    with _org_session(org) as db:
        org_record = db.query(Organization).filter(
            Organization.organization_id == org.organization_id,
        ).first()
        if not org_record:
            return {"error": "Organization not found"}

        obj = _resolve_discover_object(db, org_record, object_id)
        if not obj:
            return {"error": "Object not found"}

        # Load media
        media_links = (
            db.query(CollectionObjectMedia)
            .join(Media, CollectionObjectMedia.media_id == Media.media_id)
            .filter(
                CollectionObjectMedia.object_id == obj.object_id,
                Media.is_published == True,  # noqa: E712
            )
            .order_by(
                CollectionObjectMedia.is_primary.desc(),
                CollectionObjectMedia.sort_order,
            )
            .all()
        )

        # Same rules as the Discover record page: an image is served as a
        # rendition (never the uploaded master), audio/video/documents as their
        # public playback file, and downloads follow each file's public
        # download level. Minting media.s3_key here handed API clients the
        # full-resolution original regardless of that setting.
        from app.services.discover_media import build_public_media_items

        media_items = [
            {
                "media_id": item["media_id"],
                "url": item["url"],
                "media_type": item["media_type"],
                "alt_text": item["alt_text"],
                "credit": item["credit"],
                "is_primary": item["is_primary"],
                "downloads": item["downloads"],
            }
            for item in build_public_media_items(
                db, org_record, org_record.slug or str(org_record.organization_id), media_links,
            )
        ]

        from app.services import public_object_fields as pof

        return pof.redact({
            "object_id": str(obj.object_id),
            "object_number": obj.object_number,
            "title": _get_display_title(obj.title_links),
            "titles": [
                {"title": t.title, "title_type": t.title_type, "language": t.language, "is_preferred": t.is_preferred}
                for t in (obj.title_links or [])
            ],
            "brief_description": obj.brief_description,
            "full_description": obj.full_description,
            "object_type": obj.object_type,
            "classification": _get_primary_classification(obj),
            "classifications": _serialize_classifications(obj),
            "creators": _extract_creators_list(obj.creators),
            "creation_date_display": obj.creation_date_display,
            "creation_date_earliest": obj.creation_date_earliest.isoformat() if obj.creation_date_earliest else None,
            "creation_date_latest": obj.creation_date_latest.isoformat() if obj.creation_date_latest else None,
            "creation_place": obj.creation_place,
            "materials": obj.materials,
            "techniques": obj.techniques,
            "measurements": [
                {"dimension": m.dimension, "value": float(m.value), "unit": m.unit, "part": m.part}
                for m in (obj.measurement_links or [])
            ],
            "inscriptions": [i.content for i in (obj.inscription_links or [])],
            "style_period": obj.style_period,
            "provenance": obj.provenance,
            "credit_line": obj.credit_line,
            "media": media_items,
        }, pof.get_public_field_keys(db, org.organization_id))


@_tool
def get_related_objects(object_id: str) -> dict:
    """Find objects related to a given object (same artist, period, classification, etc.).

    Args:
        object_id: Object UUID or accession/object number.

    Returns:
        Dict with hits — a list of related objects.
    """
    org = _get_org_ctx()

    from app.services.discovery_service import (
        resolve_discover_object as _resolve_discover_object,
        build_related_should_clauses as _build_related_should_clauses,
    )
    from app.models import Organization
    from app.search.collections.service import CollectionsSearchService, get_collections_search_service
    from app.services.deaccession_visibility import hides_deaccessioned

    if not CollectionsSearchService.is_available():
        return {"hits": []}

    with _org_session(org) as db:
        org_record = db.query(Organization).filter(
            Organization.organization_id == org.organization_id,
        ).first()
        if not org_record:
            return {"hits": []}

        obj = _resolve_discover_object(db, org_record, object_id)
        if not obj:
            return {"hits": []}

        should_clauses = _build_related_should_clauses(obj)
        if not should_clauses:
            return {"hits": []}

        query = {
            "size": 8,
            "_source": ["object_id", "object_number", "title", "creators", "creation_date", "classification"],
            "query": {
                "bool": {
                    "must_not": [{"term": {"object_id": str(obj.object_id)}}] + (
                        [{"term": {"object_status": "deaccessioned"}}]
                        if hides_deaccessioned(db, org.organization_id) else []
                    ),
                    "filter": [
                        {"term": {"is_discoverable": True}},
                        {"term": {"organization_id": str(org.organization_id)}},
                    ],
                    "should": should_clauses,
                    "minimum_should_match": 1,
                }
            }
        }

        service = get_collections_search_service()
        try:
            response = service.index_manager.search(query, str(org.organization_id))
        except Exception as e:
            logger.warning("Related objects search failed: %s", e)
            return {"hits": []}

        from app.services import public_object_fields as pof

        public_keys = pof.get_public_field_keys(db, org.organization_id)
        os_hits = response.get("hits", {}).get("hits", [])
        hits = []
        for h in os_hits:
            src = h["_source"]
            creators_raw = src.get("creators") or []
            hits.append(pof.redact({
                "object_id": src["object_id"],
                "object_number": src.get("object_number"),
                "title": src.get("title"),
                "creators": [c.get("name") for c in creators_raw if isinstance(c, dict) and c.get("name")],
                "creation_date_display": (src.get("creation_date") or {}).get("display"),
                "classification": src.get("classification"),
            }, public_keys))

    return {"hits": hits}


@_tool
def get_featured_objects() -> dict:
    """Get the museum's featured/highlighted collection objects.

    Returns:
        Dict with hits — a list of featured objects.
    """
    org = _get_org_ctx()

    from app.services.discovery_service import (
        get_display_title as _get_display_title,
        extract_creators_list as _extract_creators_list,
        get_primary_classification as _get_primary_classification,
    )
    from app.models import CollectionObject, DiscoverConfig

    with _org_session(org) as db:
        config = db.query(DiscoverConfig).filter(
            DiscoverConfig.organization_id == org.organization_id,
        ).first()

        if not config or not config.featured_object_ids:
            return {"hits": []}

        featured_ids = []
        for fid in config.featured_object_ids:
            try:
                featured_ids.append(UUID(str(fid)))
            except (ValueError, AttributeError):
                continue

        if not featured_ids:
            return {"hits": []}

        objects = db.query(CollectionObject).filter(
            CollectionObject.object_id.in_(featured_ids),
            CollectionObject.organization_id == org.organization_id,
            CollectionObject.is_discoverable == True,  # noqa: E712
            public_visible_clause(db, org.organization_id),
            CollectionObject.is_deleted == False,  # noqa: E712
        ).all()

        from app.services import public_object_fields as pof

        public_keys = pof.get_public_field_keys(db, org.organization_id)
        obj_map = {obj.object_id: obj for obj in objects}
        hits = []
        for fid in featured_ids:
            obj = obj_map.get(fid)
            if not obj:
                continue
            hits.append(pof.redact({
                "object_id": str(obj.object_id),
                "object_number": obj.object_number,
                "title": _get_display_title(obj.title_links),
                "brief_description": obj.brief_description,
                "creators": _extract_creators_list(obj.creators),
                "creation_date_display": obj.creation_date_display,
                "classification": _get_primary_classification(obj),
                "object_type": obj.object_type,
            }, public_keys))

    return {"hits": hits}


@_tool
def list_exhibitions(
    status: str = "",
    venue: str = "",
    limit: int = 20,
    offset: int = 0,
) -> dict:
    """List public exhibitions.

    Args:
        status: Filter by status — "open", "upcoming", or "past". Empty for all.
        venue: Filter by venue slug.
        limit: Number of results (1-50, default 20).
        offset: Pagination offset.

    Returns:
        Dict with data (list of exhibitions) and total count.
    """
    org = _get_org_ctx()
    limit = max(1, min(50, limit))

    from datetime import date
    from app.models import Exhibition, Venue

    with _org_session(org) as db:
        query = db.query(Exhibition).filter(
            Exhibition.organization_id == org.organization_id,
            Exhibition.is_public == True,  # noqa: E712
        )

        if status == "open":
            query = query.filter(Exhibition.status == "open")
        elif status == "upcoming":
            query = query.filter(
                Exhibition.status.in_(["authorized", "in_preparation"]),
                Exhibition.planned_start_date > date.today(),
            )
        elif status == "past":
            query = query.filter(Exhibition.status.in_(["closed", "archived"]))

        if venue:
            query = query.join(Venue, Exhibition.venue_id == Venue.venue_id).filter(Venue.slug == venue)

        total = query.count()
        exhibitions = query.order_by(
            Exhibition.planned_start_date.desc().nullslast(),
        ).offset(offset).limit(limit).all()

        venue_ids = [e.venue_id for e in exhibitions if e.venue_id]
        venue_map = {}
        if venue_ids:
            venues = db.query(Venue).filter(Venue.venue_id.in_(venue_ids)).all()
            venue_map = {str(v.venue_id): v for v in venues}

        results = []
        for exh in exhibitions:
            v = venue_map.get(str(exh.venue_id)) if exh.venue_id else None
            results.append({
                "exhibition_id": str(exh.exhibition_id),
                "title": exh.title,
                "subtitle": exh.subtitle,
                "public_url_slug": exh.public_url_slug,
                "exhibition_type": exh.exhibition_type,
                "status": exh.status,
                "planned_start_date": exh.planned_start_date.isoformat() if exh.planned_start_date else None,
                "planned_end_date": exh.planned_end_date.isoformat() if exh.planned_end_date else None,
                "short_description": exh.short_description,
                "venue_name": v.name if v else None,
                "venue_slug": v.slug if v else None,
                "is_featured": exh.is_featured,
            })

    return {"data": results, "total": total}


@_tool
def get_exhibition(slug: str) -> dict:
    """Get exhibition details including related objects.

    Args:
        slug: The exhibition's public URL slug.

    Returns:
        Exhibition detail with description, dates, venue, and related objects.
    """
    org = _get_org_ctx()

    from app.services.discovery_service import (
        get_display_title as _get_display_title,
        extract_creators_list as _extract_creators_list,
        get_media_url as _get_media_url,
    )
    from app.models import CollectionObject, Exhibition, ExhibitionObject, Venue
    from app.services import public_object_fields as pof

    with _org_session(org) as db:
        exh = db.query(Exhibition).filter(
            Exhibition.organization_id == org.organization_id,
            Exhibition.public_url_slug == slug,
            Exhibition.is_public == True,  # noqa: E712
        ).first()

        if not exh:
            return {"error": "Exhibition not found"}

        v = None
        if exh.venue_id:
            v = db.query(Venue).filter(Venue.venue_id == exh.venue_id).first()

        # Only objects the museum has made public, as on its public site
        # (discover_public.get_public_exhibition): a public exhibition can
        # hold objects that are not.
        rows = (
            db.query(CollectionObject)
            .join(ExhibitionObject, ExhibitionObject.object_id == CollectionObject.object_id)
            .filter(
                ExhibitionObject.exhibition_id == exh.exhibition_id,
                CollectionObject.organization_id == org.organization_id,
                CollectionObject.is_discoverable == True,  # noqa: E712
                public_visible_clause(db, org.organization_id),
                CollectionObject.is_deleted == False,  # noqa: E712
            )
            .order_by(ExhibitionObject.display_order.asc())
            .limit(20)
            .all()
        )
        public_keys = pof.get_public_field_keys(db, org.organization_id)
        related_objects = [
            pof.redact({
                "object_id": str(obj.object_id),
                "object_number": obj.object_number,
                "title": _get_display_title(obj.title_links),
                "creators": _extract_creators_list(obj.creators),
                "creation_date_display": obj.creation_date_display,
            }, public_keys)
            for obj in rows
        ]

        return {
            "exhibition_id": str(exh.exhibition_id),
            "title": exh.title,
            "subtitle": exh.subtitle,
            "public_url_slug": exh.public_url_slug,
            "exhibition_type": exh.exhibition_type,
            "status": exh.status,
            "planned_start_date": exh.planned_start_date.isoformat() if exh.planned_start_date else None,
            "planned_end_date": exh.planned_end_date.isoformat() if exh.planned_end_date else None,
            "description": exh.description,
            "short_description": exh.short_description,
            "credits": exh.credits,
            "visitor_info": exh.visitor_info,
            "venue_name": v.name if v else None,
            "venue_slug": v.slug if v else None,
            "is_featured": exh.is_featured,
            "ticketing_url": exh.ticketing_url,
            "hero_image_url": _get_media_url(exh.hero_media_id, org.organization_id, db),
            "tags": exh.tags,
            "related_objects": related_objects,
        }


@_tool
def list_events(
    event_type: str = "",
    show_past: bool = False,
    limit: int = 10,
) -> dict:
    """List public museum events.

    Args:
        event_type: Filter by type (e.g. "exhibition", "lecture", "workshop"). Empty for all.
        show_past: Include past/completed events (default false — only upcoming).
        limit: Number of results (1-50, default 10).

    Returns:
        Dict with data (list of events) and total count.
    """
    org = _get_org_ctx()
    limit = max(1, min(50, limit))

    from app.services.discovery_service import get_media_url as _get_media_url
    from app.models import Event, Location, Venue

    with _org_session(org) as db:
        query = db.query(Event).filter(
            Event.organization_id == org.organization_id,
            Event.audience == "public",
        )

        if show_past:
            query = query.filter(Event.status.in_(["scheduled", "completed"]))
        else:
            query = query.filter(Event.status == "scheduled")

        if event_type:
            query = query.filter(Event.event_type == event_type)

        query = query.order_by(Event.start_at.asc()).limit(limit)
        events = query.all()

        location_ids = [e.location_id for e in events if e.location_id]
        location_map = {}
        if location_ids:
            locations = db.query(Location).filter(Location.location_id.in_(location_ids)).all()
            location_map = {str(loc.location_id): loc.name for loc in locations}

        venue_ids = [e.venue_id for e in events if e.venue_id]
        venue_map = {}
        if venue_ids:
            venues = db.query(Venue).filter(Venue.venue_id.in_(venue_ids)).all()
            venue_map = {str(v.venue_id): v for v in venues}

        results = []
        for ev in events:
            v = venue_map.get(str(ev.venue_id)) if ev.venue_id else None
            results.append({
                "event_id": str(ev.event_id),
                "title": ev.title,
                "slug": ev.slug,
                "event_type": ev.event_type,
                "status": ev.status,
                "start_at": ev.start_at.isoformat() if ev.start_at else None,
                "end_at": ev.end_at.isoformat() if ev.end_at else None,
                "description": ev.description,
                "short_description": ev.short_description,
                "location_name": location_map.get(str(ev.location_id)) if ev.location_id else None,
                "venue_name": v.name if v else None,
                "venue_slug": v.slug if v else None,
                "capacity": ev.capacity,
                "registration_url": ev.registration_url,
                "price": ev.price,
                "price_member": ev.price_member,
                "is_featured": ev.is_featured,
                "hero_image_url": _get_media_url(ev.hero_media_id, org.organization_id, db),
            })

    return {"data": results, "total": len(results)}


# =============================================================================
# Resources
# =============================================================================

def museum_info() -> dict:
    """Museum identity: name, total discoverable objects, branding, and hours."""
    org = _get_org_ctx()

    from app.services.discovery_service import get_media_url as _get_media_url
    from app.models import CollectionObject, DiscoverConfig, Organization
    from sqlalchemy import func

    with _org_session(org) as db:
        org_record = db.query(Organization).filter(
            Organization.organization_id == org.organization_id,
        ).first()
        if not org_record:
            return {"error": "Organization not found"}

        count = db.query(func.count(CollectionObject.object_id)).filter(
            CollectionObject.organization_id == org.organization_id,
            CollectionObject.is_discoverable == True,  # noqa: E712
            public_visible_clause(db, org.organization_id),
            CollectionObject.is_deleted == False,  # noqa: E712
        ).scalar()

        config = db.query(DiscoverConfig).filter(
            DiscoverConfig.organization_id == org.organization_id,
        ).first()

        return {
            "organization_name": org_record.name,
            "organization_slug": org_record.slug,
            "total_discoverable_objects": count,
            "page_title": config.page_title if config else None,
            "page_subtitle": config.page_subtitle if config else None,
            "footer_text": config.footer_text if config else None,
            "social_links": config.social_links if config else None,
        }


mcp.resource("madrona://museum/info")(_on_a_thread(museum_info))


# =============================================================================
# The /mcp endpoint
# =============================================================================


class MCPEndpoint:
    """Checks the API key, then answers one MCP message.

    Every request stands alone. The API runs as several processes, and a
    session kept in one of them would not be found when the client's next
    request reached another. So the library's session manager lives for a
    single request, which also means the app needs no startup step for it.

    The library's Host check is off. It protects servers on someone's own
    computer from web pages, by allowing only localhost, and here it refused
    every real address. A web page can't call this one: it has no key to send.
    """

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope, receive)
        # GET would open a stream for messages the server sends unasked. This
        # one sends none, and 405 is how the protocol says so.
        if request.method != "POST":
            response = JSONResponse({"error": "Send MCP messages with POST"}, 405, headers={"Allow": "POST"})
            return await response(scope, receive, send)

        raw_key = request.headers.get("x-api-key")
        if not raw_key:
            return await JSONResponse({"error": "X-API-Key header required"}, 401)(scope, receive, send)
        try:
            key = await anyio.to_thread.run_sync(self._check, request.app, raw_key, limiter=_threads)
        except APIKeyRefused as refused:
            return await JSONResponse({"error": refused.message}, refused.status)(scope, receive, send)

        token = _mcp_org_ctx.set(MCPOrgContext(organization_id=key.organization_id, slug=key.organization_slug))
        try:
            manager = StreamableHTTPSessionManager(mcp._mcp_server, json_response=True, stateless=True)
            async with manager.run():
                await manager.handle_request(scope, receive, send)
        finally:
            _mcp_org_ctx.reset(token)

    @staticmethod
    def _check(app, raw_key: str) -> CheckedKey:
        from app.database import brief_admin_session

        with brief_admin_session(app) as owner_db:
            return check_api_key(owner_db, raw_key, "collections.view")


mcp_app = MCPEndpoint()
