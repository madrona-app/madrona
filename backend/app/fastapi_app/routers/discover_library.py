"""The Library public catalog, in the Discover portal (FastAPI).

  GET /api/discover/{org_slug}/library/search            records and facet counts
  GET /api/discover/{org_slug}/library/records/{id}      one record, with its holdings
  GET|POST /api/discover/{org_slug}/library/oai          OAI-PMH 2.0 (services/library_oai.py)
  GET      /api/discover/{org_slug}/library/sru          SRU 1.1/1.2 with CQL (services/library_sru.py)

Access control
--------------
Like the rest of the portal these routes are anonymous and use
``get_admin_db`` (BYPASSRLS), so the gates are in the code:

  * the organization comes from the slug and must have the portal, the
    Library app and the portal's "library catalog" switch all on
    (discovery_service.get_library_catalog_org); anything else answers as an
    unknown catalog, 404;
  * every query is scoped to that organization;
  * a record hidden from the public catalog is not found, and a hidden
    holding (with its items) is left out of a record; a copy's location is
    where it is shelved and, if elsewhere, where it is for now;
  * only public fields are sent: never barcodes, staff or shelving notes,
    condition notes, MARC, or who changed what. Withdrawn copies are left
    out. A copy's id is sent only where the library takes requests from the
    catalog, so a signed-in patron can ask for it;
  * notes about the library's copy are sent only when they are not private
    and what they are about is shown (services/library_copy_notes);
  * media must be published, owned by the organization and linked to the
    record or to a copy that is shown, and is served as a rendition
    (discover_media.sign_public_image).

Search goes through the Library search index with the public audience, which
filters hidden records and searches only public fields
(search/library/query_builder.py). Without the index, a smaller database
search answers: title and responsibility words, and the same filters.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import exists, func, or_
from sqlalchemy.orm import Session, selectinload

from app.database import get_admin_db
from app.models import (
    BibHolding,
    BibItem,
    BibItemMedia,
    BibRecord,
    BibRecordMedia,
    BibRecordName,
    BibRecordSubject,
    LibraryName,
    LibrarySubject,
    Media,
)
from app.services.api_security import escape_ilike

router = APIRouter(tags=["discover-library"])

_BASE = "/api/discover/{org_slug}/library"
# Long enough to spare the database a burst; short enough that hiding a
# record leaves public pages within a minute.
_CACHE = "public, max-age=60"
_SUMMARY_COLUMNS = (
    "title", "subtitle", "statement_of_responsibility", "record_type", "edition",
    "place", "publisher", "date_display",
)
_DETAIL_COLUMNS = _SUMMARY_COLUMNS + (
    "extent", "series_statement", "language", "isbn", "issn", "lccn", "oclc_number",
    "call_number", "format_notes", "notes",
)


def _catalog_org(db: Session, org_slug: str):
    from app.services.discovery_service import get_library_catalog_org

    org = get_library_catalog_org(db, org_slug)
    if org is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Catalog not found"})
    return org


def _covers(db: Session, org_id: UUID, record_ids: list[UUID]) -> dict[UUID, str]:
    """A thumbnail per record, from its primary (else first) published media."""
    from app.services.discover_media import sign_public_image

    if not record_ids:
        return {}
    rows = (
        db.query(BibRecordMedia.bib_record_id, Media)
        .join(Media, Media.media_id == BibRecordMedia.media_id)
        .filter(
            BibRecordMedia.bib_record_id.in_(record_ids),
            Media.organization_id == org_id,
            Media.is_published == True,  # noqa: E712
        )
        .order_by(BibRecordMedia.bib_record_id, BibRecordMedia.is_primary.desc(), BibRecordMedia.sort_order)
        .all()
    )
    out: dict[UUID, str] = {}
    for rid, media in rows:
        if rid not in out:
            url = sign_public_image(media, db, organization_id=org_id, thumbnail=True)
            if url:
                out[rid] = url
    return out


def _availability(db: Session, org_id: UUID, record_ids: list[UUID]) -> dict[UUID, tuple[int, int]]:
    """(copies, available) per record, counting only holdings shown to the public."""
    if not record_ids:
        return {}
    rows = (
        db.query(
            BibHolding.bib_record_id,
            func.count(BibItem.item_id),
            func.count(BibItem.item_id).filter(BibItem.is_available),
        )
        .join(BibItem, BibItem.holding_id == BibHolding.holding_id)
        .filter(
            BibHolding.bib_record_id.in_(record_ids),
            BibHolding.organization_id == org_id,
            BibHolding.suppressed == False,  # noqa: E712
            BibItem.withdrawn == False,  # noqa: E712
        )
        .group_by(BibHolding.bib_record_id)
        .all()
    )
    return {rid: (copies, available) for rid, copies, available in rows}


def _summaries(db: Session, org_id: UUID, records: list[BibRecord]) -> list[dict]:
    ids = [r.bib_record_id for r in records]
    covers = _covers(db, org_id, ids)
    counts = _availability(db, org_id, ids)
    out = []
    for r in records:
        copies, available = counts.get(r.bib_record_id, (0, 0))
        out.append({
            "bib_record_id": str(r.bib_record_id),
            **{c: getattr(r, c) for c in _SUMMARY_COLUMNS},
            "cover_url": covers.get(r.bib_record_id),
            "copies": copies,
            "available": available,
        })
    return out


def _public_records(db: Session, org_id: UUID):
    return db.query(BibRecord).filter(
        BibRecord.organization_id == org_id,
        BibRecord.suppressed == False,  # noqa: E712
    )


def _shown_holding(org_id: UUID):
    return [BibHolding.bib_record_id == BibRecord.bib_record_id, BibHolding.organization_id == org_id,
            BibHolding.suppressed == False]  # noqa: E712


def _database_search(db: Session, org_id: UUID, params):
    """The public search without the index: fewer fields, the same filters."""
    query = _public_records(db, org_id)
    if params.q:
        term = f"%{escape_ilike(params.q)}%"
        query = query.filter(or_(*(
            getattr(BibRecord, c).ilike(term, escape="\\")
            for c in ("title", "subtitle", "statement_of_responsibility", "publisher", "series_statement")
        )))
    if params.record_type:
        query = query.filter(BibRecord.record_type.in_(params.record_type))
    if params.language:
        query = query.filter(BibRecord.language.in_(params.language))
    if params.subject:
        query = query.filter(exists().where(
            BibRecordSubject.bib_record_id == BibRecord.bib_record_id,
            BibRecordSubject.subject_id == LibrarySubject.subject_id,
            LibrarySubject.heading.in_(params.subject),
        ))
    if params.name:
        query = query.filter(exists().where(
            BibRecordName.bib_record_id == BibRecord.bib_record_id,
            BibRecordName.name_id == LibraryName.name_id,
            LibraryName.heading.in_(params.name),
        ))
    if params.location:
        from app.services import library_holdings as shelving

        query = query.filter(shelving.at_locations(
            org_id, shelving.under_paths(db, org_id, params.location), public=True,
        ))
    if params.year_from is not None:
        query = query.filter(func.coalesce(BibRecord.date_latest, BibRecord.date_earliest) >= params.year_from)
    if params.year_to is not None:
        query = query.filter(func.coalesce(BibRecord.date_earliest, BibRecord.date_latest) <= params.year_to)
    if params.available:
        query = query.filter(exists().where(
            *_shown_holding(org_id), BibItem.holding_id == BibHolding.holding_id, BibItem.is_available,
        ))
    return query


@router.get(_BASE + "/search", response_model=dict, summary="Search the public library catalog")
def search_public_catalog(
    org_slug: str,
    response: Response,
    q: str | None = Query(None, max_length=300),
    record_type: list[str] | None = Query(None),
    language: list[str] | None = Query(None),
    subject: list[str] | None = Query(None),
    name: list[str] | None = Query(None),
    location: list[str] | None = Query(None),
    year_from: int | None = Query(None, ge=-9999, le=9999),
    year_to: int | None = Query(None, ge=-9999, le=9999),
    available: bool = Query(False),
    sort: str = Query("relevance", pattern="^(relevance|title|year_desc|year_asc|added)$"),
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0, le=9_950),
    db: Session = Depends(get_admin_db),
):
    from app.fastapi_app.routers.library import search_params
    from app.search.library import service as library_search

    org = _catalog_org(db, org_slug)
    params = search_params(
        q=q, record_type=record_type, language=language, subject=subject, name=name, location=location,
        year_from=year_from, year_to=year_to, available=available, sort=sort, limit=limit, offset=offset,
    )
    facets = None
    try:
        found = library_search.search(params, org.organization_id, "public")
        by_id = {r.bib_record_id: r for r in _public_records(db, org.organization_id).filter(
            BibRecord.bib_record_id.in_([UUID(i) for i in found["ids"]]),
        )}
        # The database has the last word: a record hidden or deleted a moment
        # ago, still in the index, is not shown.
        records = [by_id[UUID(i)] for i in found["ids"] if UUID(i) in by_id]
        total, facets = found["total"], found["facets"]
    except library_search.LibrarySearchUnavailable:
        query = _database_search(db, org.organization_id, params)
        total = query.count()
        order = {
            "year_desc": [BibRecord.date_earliest.desc().nulls_last(), func.lower(BibRecord.title)],
            "year_asc": [BibRecord.date_earliest.asc().nulls_last(), func.lower(BibRecord.title)],
            "added": [BibRecord.created_at.desc()],
        }.get(sort, [func.lower(BibRecord.title), BibRecord.created_at])
        records = query.order_by(*order).offset(offset).limit(limit).all()
    response.headers["Cache-Control"] = _CACHE
    return {
        "items": _summaries(db, org.organization_id, records),
        "total": total,
        "limit": limit,
        "offset": offset,
        "facets": facets,
    }


@router.get(_BASE + "/records/{record_id}", response_model=dict, summary="A record in the public library catalog")
def get_public_record(
    org_slug: str,
    record_id: UUID,
    response: Response,
    db: Session = Depends(get_admin_db),
):
    from app.services.discover_media import sign_public_image
    from app.services.library_locations import location_paths

    org = _catalog_org(db, org_slug)
    record = (
        _public_records(db, org.organization_id)
        .filter(BibRecord.bib_record_id == record_id)
        .options(
            selectinload(BibRecord.holdings).selectinload(BibHolding.items).selectinload(BibItem.material_type),
            selectinload(BibRecord.name_links).selectinload(BibRecordName.name),
            selectinload(BibRecord.subject_links).selectinload(BibRecordSubject.subject),
            selectinload(BibRecord.copy_notes),
        )
        .first()
    )
    if record is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Record not found"})

    from app.services import library_holdings as shelving
    from app.services.library_copy_notes import public_payload
    from app.services.library_items import public_status

    def image(link, media) -> dict | None:
        url = sign_public_image(media, db, organization_id=org.organization_id)
        if not url:
            return None
        return {
            "url": url,
            "thumbnail_url": sign_public_image(media, db, organization_id=org.organization_id, thumbnail=True),
            "caption": link.caption_override or media.title or None,
            "alt_text": media.alt_text or None,
            "usage_type": link.usage_type,
        }

    from app.services.library_settings import catalog_accounts

    # Copies can be requested, and titles held, from the catalog only where
    # the library lets patrons do so there (routers/discover_library_patron.py);
    # then each shown copy carries its id, and, for requests, whether it is
    # on the shelf to request.
    patrons_may = catalog_accounts(db, org.organization_id)
    requests_on, holds_on = patrons_may.requests, patrons_may.holds
    paths = location_paths(db, org.organization_id)
    shown_items = [
        i.item_id for h in record.holdings if not h.suppressed for i in h.items if not i.withdrawn
    ]
    item_images: dict = {}
    if shown_items:
        for link, media in (
            db.query(BibItemMedia, Media)
            .join(Media, Media.media_id == BibItemMedia.media_id)
            .filter(
                BibItemMedia.item_id.in_(shown_items),
                Media.organization_id == org.organization_id,
                Media.is_published == True,  # noqa: E712
            )
            .order_by(BibItemMedia.is_primary.desc(), BibItemMedia.sort_order)
            .all()
        ):
            found = image(link, media)
            if found:
                item_images.setdefault(link.item_id, []).append(found)

    def path(location_id) -> str | None:
        where = paths.get(location_id) if location_id else None
        return where.path if where is not None else None

    holdings = []
    for h in sorted(record.holdings, key=lambda x: (x.call_number or "", x.created_at)):
        if h.suppressed:
            continue
        items = [
            {
                "copy_number": i.copy_number,
                "enumeration": i.enumeration,
                "chronology": i.chronology,
                # Where the copy is shelved, and where it is for now, if
                # elsewhere: on display, at the bindery.
                "location": path(shelving.permanent_location_id(i, h)),
                "temporary_location": path(i.temporary_location_id),
                "call_number": shelving.effective_call_number(i, h) or record.call_number,
                # What the copy is (an audio CD, a braille volume). Its loan
                # type is for circulation, not shown yet.
                "material_type": i.material_type.name if i.material_type is not None else None,
                **public_status(i),
                "images": item_images.get(i.item_id, []),
                **({"item_id": str(i.item_id)} if requests_on or holds_on else {}),
                **({"requestable": i.status == "available"} if requests_on else {}),
            }
            for i in sorted(h.items, key=lambda x: (x.enumeration or "", x.copy_number or "", x.created_at))
            if not i.withdrawn
        ]
        holdings.append({
            "location": path(h.location_id),
            "call_number": h.call_number or record.call_number,
            "holdings_statement": h.holdings_statement,
            "public_note": h.public_note,
            "items": items,
        })

    media_rows = (
        db.query(BibRecordMedia, Media)
        .join(Media, Media.media_id == BibRecordMedia.media_id)
        .filter(
            BibRecordMedia.bib_record_id == record.bib_record_id,
            Media.organization_id == org.organization_id,
            Media.is_published == True,  # noqa: E712
        )
        .order_by(BibRecordMedia.is_primary.desc(), BibRecordMedia.sort_order)
        .all()
    )
    images = [found for found in (image(link, media) for link, media in media_rows) if found]

    response.headers["Cache-Control"] = _CACHE
    return {
        "bib_record_id": str(record.bib_record_id),
        **{c: getattr(record, c) for c in _DETAIL_COLUMNS},
        "names": [
            {"heading": link.name.heading, "role": link.role}
            for link in sorted(record.name_links, key=lambda x: x.display_order) if link.name is not None
        ],
        "subjects": [
            link.subject.heading
            for link in sorted(record.subject_links, key=lambda x: x.display_order) if link.subject is not None
        ],
        "holdings": holdings,
        "copy_notes": public_payload(record, paths),
        "images": images,
        "requests_enabled": requests_on,
        "holds_enabled": holds_on,
    }


@router.api_route(_BASE + "/oai", methods=["GET", "POST"], summary="OAI-PMH repository of the public library catalog")
async def oai_pmh(org_slug: str, request: Request, db: Session = Depends(get_admin_db)):
    """OAI-PMH 2.0: Identify, ListMetadataFormats, ListSets, ListIdentifiers,
    ListRecords, GetRecord; oai_dc and marc21. Arguments in the query string
    (GET) or a form body (POST), as the protocol allows."""
    from urllib.parse import urlsplit

    from app.config import get_settings
    from app.services import library_oai
    from app.services.library_settings import marc_org_code

    org = _catalog_org(db, org_slug)
    if request.method == "POST":
        form = await request.form()
        args = {k: [str(v) for v in form.getlist(k)] for k in form.keys()}
    else:
        args = {k: request.query_params.getlist(k) for k in request.query_params.keys()}
    base = get_settings().app_base_url.rstrip("/")
    repo = library_oai.Repository(
        org=org,
        base_url=f"{base}/api/discover/{org.slug}/library/oai",
        portal_url=f"{base}/c/{org.slug}/library",
        host=urlsplit(base).hostname or "localhost",
        marc_org_code=marc_org_code(db, org.organization_id),
    )
    return Response(content=library_oai.respond(repo, db, args), media_type="text/xml; charset=utf-8",
                    headers={"Cache-Control": _CACHE})


@router.get(_BASE + "/sru", summary="SRU search of the public library catalog")
def sru(org_slug: str, request: Request, db: Session = Depends(get_admin_db)):
    """SRU 1.1 and 1.2: explain, and searchRetrieve with a CQL query, the
    records as MARCXML or Dublin Core, for interlibrary loan systems, union
    catalogs and Z39.50 gateways. The public catalog only."""
    from urllib.parse import urlsplit

    from app.config import get_settings
    from app.services import library_oai, library_sru
    from app.services.library_settings import marc_org_code

    org = _catalog_org(db, org_slug)
    base = get_settings().app_base_url.rstrip("/")
    parts = urlsplit(base)
    repo = library_oai.Repository(
        org=org,
        base_url=f"{base}/api/discover/{org.slug}/library/oai",
        portal_url=f"{base}/c/{org.slug}/library",
        host=parts.hostname or "localhost",
        marc_org_code=marc_org_code(db, org.organization_id),
    )
    server = library_sru.Server(
        title=f"{org.name}: library catalog",
        host=parts.hostname or "localhost",
        port=parts.port or (443 if parts.scheme == "https" else 80),
        database=f"api/discover/{org.slug}/library/sru",
        repo=repo,
    )
    args = {k: v for k, v in request.query_params.items()}
    return Response(
        content=library_sru.respond(db, server, org.organization_id, args),
        media_type="text/xml; charset=utf-8", headers={"Cache-Control": _CACHE},
    )
