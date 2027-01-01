"""
Each public page's own title, description, image and address, in the HTML.

The public site (/c/*) is the app, and the app's page is the same few lines
for every record until its JavaScript runs. Link previews (Slack, iMessage,
Facebook) and many search and AI crawlers never run it. So nginx passes /c/*
here, and this router adds the record's tags to the app's page and serves it.

The app's page
--------------
It is part of the frontend's build and names that build's files, so a copy
from any other build opens to nothing. It is therefore asked of the web server
that has it (APP_SHELL_URL) for every page, and never kept. If it can't be
had, these routes answer 503, and nginx then serves the plain page itself: a
public page always opens, at worst without its tags.

Access control note
-------------------
Routes here use ``get_admin_db`` (BYPASSRLS), like discover_public, which
serves the same records as JSON. They used ``get_db``: the app role with no
organization context, because an anonymous visitor has none. Under it the
organizations table returns no rows, so every page answered the 404 shell
with ``noindex`` and no preview tags, and only the superuser test connection
made them look working. The code-level gates are the access control:

  * the organization comes from the URL slug, active with the Discover app
    on (discovery_service.get_portal_org), plus the Content app for CMS pages
    and blog posts, and every query below is scoped to it;
  * objects pass the Discover record gates (resolve_discover_object), media
    must be published, and pages, venues, exhibitions and events must be
    public, and no longer drafts.

tests/test_anonymous_routes_app_role.py runs these routes under the
production roles.
"""

import logging
import os
import re
from html import escape
from urllib.parse import quote
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_admin_db
from app.models import (
    CollectionObject,
    CollectionObjectMedia,
    DiscoverConfig,
    Event,
    Exhibition,
    Media,
    Organization,
    Page,
    Redirect,
    Venue,
)
from app.services.discover_media import sign_public_image
from app.services.discovery_service import get_media_url, public_object_path

logger = logging.getLogger(__name__)

router = APIRouter(tags=["discover-ssr"])


# No kept-alive connections: the web server may be replaced between two pages.
# trust_env off: it is on the install's own network, not through its proxy.
_shell_client = httpx.Client(
    timeout=2.0, trust_env=False, limits=httpx.Limits(max_keepalive_connections=0),
)


def _read_index_html() -> str | None:
    """The app's page from the web server, or, where no address for it is set,
    from a build on this machine. None if there is none to be had."""
    url = get_settings().app_shell_url
    try:
        if url:
            response = _shell_client.get(url)
            response.raise_for_status()
            html = response.content.decode("utf-8")
        else:
            path = os.environ.get("FRONTEND_DIST_PATH") or os.path.join(
                os.path.dirname(__file__), "..", "..", "..", "frontend", "dist", "index.html",
            )
            with open(path, encoding="utf-8") as f:
                html = f.read()
    except (httpx.HTTPError, httpx.InvalidURL, OSError, UnicodeDecodeError) as e:
        logger.warning("No app page for the public site's tags (APP_SHELL_URL=%r): %s", url, e)
        return None
    if "</head>" not in html:
        logger.warning("What APP_SHELL_URL=%r answers is not the app's page", url)
        return None
    return html


def _html(content: str, status_code: int = 200) -> HTMLResponse:
    # Never cached, as nginx serves the app's page: see its `location = /index.html`.
    return HTMLResponse(content, status_code=status_code,
                        headers={"Cache-Control": "no-cache, must-revalidate"})


def _no_shell() -> Response:
    """nginx answers a 503 from here with the plain page."""
    return Response("The app's page is not available", status_code=503)


# What is added is marked, so that the app can take it out when the visitor
# goes on to another page without loading it (components/ServerHead.tsx).
_MARK = "data-page-head"


def _add_to_head(html: str, lines: list[str]) -> str:
    return html.replace("</head>", "    " + "\n    ".join(lines) + "\n  </head>", 1)


def _noindex(html: str, status_code: int = 200) -> HTMLResponse:
    """The app, kept out of search engines."""
    return _html(_add_to_head(html, [f'<meta {_MARK} name="robots" content="noindex" />']), status_code)


def _serve_404(html: str | None) -> Response:
    return _noindex(html, 404) if html else _no_shell()


def _inject_og_tags(html: str, tags: dict[str, str]) -> str:
    """Put a page's title, description, image and address into <head>."""
    title = tags.get("title", "")
    description = tags.get("description", "")
    image = tags.get("image", "")
    url = tags.get("url", "")
    site_name = tags.get("site_name", "")
    org_slug = tags.get("org_slug", "")
    lines: list[str] = []

    def meta(kind: str, name: str, content: str) -> None:
        if content:
            lines.append(f'<meta {_MARK} {kind}="{name}" content="{escape(content)}" />')

    def link(rel: str, href: str, more: str = "") -> None:
        lines.append(f'<link {_MARK} rel="{rel}" {more}href="{escape(href)}" />')

    if title:
        # A function, not a string: a backslash in a title is not a group.
        html = re.sub(r"<title>[^<]*</title>", lambda _: f"<title>{escape(title)}</title>", html, count=1)
    meta("property", "og:title", title)
    meta("name", "twitter:title", title)
    meta("property", "og:description", description)
    meta("name", "twitter:description", description)
    meta("name", "description", description)
    meta("property", "og:image", image)
    meta("name", "twitter:image", image)
    meta("name", "twitter:card", "summary_large_image" if image else "summary")
    meta("property", "og:url", url)
    meta("property", "og:type", tags.get("type", "website"))
    meta("property", "og:site_name", site_name)
    if url:
        link("canonical", url)
        if org_slug:
            feeds = f"{url.rsplit('/c/', 1)[0]}/api/content/{org_slug}"
            if tags.get("feed"):
                link("alternate", f"{feeds}/feed.xml",
                     f'type="application/rss+xml" title="{escape(site_name or org_slug)} Blog" ')
            link("sitemap", f"{feeds}/sitemap.xml", 'type="application/xml" ')
    return _add_to_head(html, lines)


def _get_org_by_slug(db: Session, slug: str, *, content: bool = False) -> Organization | None:
    """Active organization with the Discover app on; None reads as an unknown portal.

    ``content``: the page is Content's (a CMS page or blog post), so the
    Content app must be on too.
    """
    from app.services.discovery_service import get_portal_org, public_app_on

    org = get_portal_org(db, slug)
    if org is not None and content and not public_app_on(db, org.organization_id, "content"):
        return None
    return org


def _get_primary_image_url(db: Session, object_id: UUID, organization_id: UUID) -> str | None:
    """og:image for a record: the first published image's rendition.

    Never the uploaded master (unless that file's public download level
    allows originals): these tags are served to anyone who asks.
    """
    media_rows = (
        db.query(Media)
        .join(CollectionObjectMedia, CollectionObjectMedia.media_id == Media.media_id)
        .filter(
            CollectionObjectMedia.object_id == object_id,
            Media.organization_id == organization_id,
            Media.is_published == True,
        )
        .order_by(
            CollectionObjectMedia.is_primary.desc(),
            CollectionObjectMedia.sort_order,
        )
        .limit(10)
        .all()
    )
    for media in media_rows:
        url = sign_public_image(media, db, organization_id=organization_id)
        if url:
            return url
    return None


def _get_display_title(title_links):
    if not title_links:
        return None
    preferred = next((t for t in title_links if t.is_preferred), None)
    if preferred:
        return preferred.title
    return title_links[0].title if title_links else None


def _extract_creators_list(creators):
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


def _resolve_object(db: Session, org: Organization, identifier: str) -> CollectionObject | None:
    # The Discover record lookup: discoverable, not deleted, not hidden as
    # deaccessioned.
    from app.services.discovery_service import resolve_discover_object

    return resolve_discover_object(db, org, identifier)


def _check_redirect(db: Session, path: str):
    """Check for URL redirects."""
    match = re.match(r"^/c/([^/]+)(/.+)$", path)
    if not match:
        return None

    org_slug = match.group(1)
    relative_path = match.group(2)

    org = _get_org_by_slug(db, org_slug)
    if not org:
        return None

    redirect_rule = db.query(Redirect).filter(
        Redirect.organization_id == org.organization_id,
        Redirect.source_path == relative_path,
        Redirect.is_active == True,
    ).first()

    if redirect_rule:
        target_url = f"/c/{org_slug}{redirect_rule.target_path}"
        return RedirectResponse(url=target_url, status_code=redirect_rule.redirect_type)

    return None


# ============================================================================
# Routes
# ============================================================================


@router.get("/c/{org_slug}", summary="Discover collection page")
def discover_collection_page(
    org_slug: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """Serve collection landing page with OG tags."""
    redirect = _check_redirect(db, request.url.path)
    if redirect:
        return redirect

    html = _read_index_html()
    if not html:
        return _no_shell()

    settings = get_settings()
    base_url = settings.app_base_url.rstrip("/")

    org = _get_org_by_slug(db, org_slug)
    if not org:
        return _serve_404(html)

    config = db.query(DiscoverConfig).filter(
        DiscoverConfig.organization_id == org.organization_id,
    ).first()

    # A home page built in Content names the site, as it does once loaded.
    home = None
    if config and config.homepage_page_id and _get_org_by_slug(db, org_slug, content=True):
        home = db.query(Page).filter(
            Page.page_id == config.homepage_page_id,
            Page.organization_id == org.organization_id,
            Page.status == "published",
        ).first()
    title = (home and (home.meta_title or home.title)) or (config and config.page_title) or org.name
    description = (
        (home and (home.meta_description or home.excerpt))
        or (config and config.page_subtitle)
        or f"Browse the collection of {org.name}"
    )

    image_url = get_media_url(config.hero_media_id, org.organization_id, db) if config else None

    tags = {
        "title": title,
        "description": description,
        "url": f"{base_url}/c/{org_slug}",
        "site_name": org.name,
        "org_slug": org_slug,
    }
    if image_url:
        tags["image"] = image_url

    return _html(_inject_og_tags(html, tags))


@router.get("/c/{org_slug}/objects/{object_id}", summary="Discover object page")
def discover_object_page(
    org_slug: str,
    object_id: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """Serve object detail page with OG tags."""
    redirect = _check_redirect(db, request.url.path)
    if redirect:
        return redirect

    html = _read_index_html()
    if not html:
        return _no_shell()

    settings = get_settings()
    base_url = settings.app_base_url.rstrip("/")

    org = _get_org_by_slug(db, org_slug)
    if not org:
        return _serve_404(html)

    obj = _resolve_object(db, org, object_id)
    if not obj:
        return _serve_404(html)

    from app.services import public_object_fields as pof

    public_keys = pof.get_public_field_keys(db, org.organization_id)
    obj_title = _get_display_title(obj.title_links) or "Untitled"
    creators = _extract_creators_list(obj.creators) if pof.is_public("creators", public_keys) else []
    creator_str = ", ".join(creators) if creators else ""

    title_parts = [obj_title]
    if creator_str:
        title_parts.append(creator_str)
    title_parts.append(org.name)
    title = " | ".join(title_parts)

    desc_parts = []
    if creator_str:
        desc_parts.append(creator_str)
    if obj.creation_date_display and pof.is_public("creation_date", public_keys):
        desc_parts.append(obj.creation_date_display)
    if obj.brief_description and pof.is_public("brief_description", public_keys):
        desc_parts.append(obj.brief_description)
    description = " — ".join(desc_parts)[:200] if desc_parts else f"View this object from {org.name}"

    canonical_url = base_url + public_object_path(org_slug, obj.object_number, obj.object_id)

    image_url = _get_primary_image_url(db, obj.object_id, org.organization_id)

    tags = {
        "title": title,
        "description": description,
        "url": canonical_url,
        "site_name": org.name,
        "org_slug": org_slug,
    }
    if image_url:
        tags["image"] = image_url

    return _html(_inject_og_tags(html, tags))


@router.get("/c/{org_slug}/pages/{page_slug}", summary="Discover cms page")
def discover_cms_page(
    org_slug: str,
    page_slug: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """Serve CMS page with OG tags."""
    redirect = _check_redirect(db, request.url.path)
    if redirect:
        return redirect

    html = _read_index_html()
    if not html:
        return _no_shell()

    settings = get_settings()
    base_url = settings.app_base_url.rstrip("/")

    org = _get_org_by_slug(db, org_slug, content=True)
    if not org:
        return _serve_404(html)

    page = db.query(Page).filter(
        Page.organization_id == org.organization_id,
        Page.slug == page_slug,
        Page.page_type == "page",
        Page.status == "published",
    ).first()

    if not page:
        return _serve_404(html)

    title = page.meta_title or page.title
    description = page.meta_description or page.excerpt or ""

    image_url = get_media_url(page.featured_image_media_id, org.organization_id, db)

    tags = {
        "title": f"{title} | {org.name}",
        "description": description,
        "url": f"{base_url}/c/{org_slug}/pages/{page_slug}",
        "site_name": org.name,
        "org_slug": org_slug,
    }
    if image_url:
        tags["image"] = image_url

    return _html(_inject_og_tags(html, tags))


@router.get("/c/{org_slug}/blog", summary="Discover blog")
def discover_blog_list(
    org_slug: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """Serve the list of blog posts with OG tags."""
    redirect = _check_redirect(db, request.url.path)
    if redirect:
        return redirect

    html = _read_index_html()
    if not html:
        return _no_shell()

    org = _get_org_by_slug(db, org_slug, content=True)
    if not org:
        return _serve_404(html)

    base_url = get_settings().app_base_url.rstrip("/")
    return _html(_inject_og_tags(html, {
        "title": f"Blog | {org.name}",
        "description": f"Latest news and articles from {org.name}.",
        "url": f"{base_url}/c/{org_slug}/blog",
        "site_name": org.name,
        "org_slug": org_slug,
        "feed": "1",
    }))


@router.get("/c/{org_slug}/blog/{post_slug}", summary="Discover blog post")
def discover_blog_post(
    org_slug: str,
    post_slug: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """Serve blog post with OG tags."""
    redirect = _check_redirect(db, request.url.path)
    if redirect:
        return redirect

    html = _read_index_html()
    if not html:
        return _no_shell()

    settings = get_settings()
    base_url = settings.app_base_url.rstrip("/")

    org = _get_org_by_slug(db, org_slug, content=True)
    if not org:
        return _serve_404(html)

    post = db.query(Page).filter(
        Page.organization_id == org.organization_id,
        Page.slug == post_slug,
        Page.page_type == "post",
        Page.status == "published",
    ).first()

    if not post:
        return _serve_404(html)

    title = post.meta_title or post.title
    description = post.meta_description or post.excerpt or ""

    image_url = get_media_url(post.featured_image_media_id, org.organization_id, db)

    tags = {
        "title": f"{title} | {org.name}",
        "description": description,
        "url": f"{base_url}/c/{org_slug}/blog/{post_slug}",
        "type": "article",
        "feed": "1",
        "site_name": org.name,
        "org_slug": org_slug,
    }
    if image_url:
        tags["image"] = image_url

    return _html(_inject_og_tags(html, tags))


@router.get("/c/{org_slug}/visit", summary="Discover venue list")
def discover_venue_list(
    org_slug: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """Serve venue list page with OG tags."""
    redirect = _check_redirect(db, request.url.path)
    if redirect:
        return redirect

    html = _read_index_html()
    if not html:
        return _no_shell()

    settings = get_settings()
    base_url = settings.app_base_url.rstrip("/")

    org = _get_org_by_slug(db, org_slug)
    if not org:
        return _serve_404(html)

    tags = {
        "title": f"Plan Your Visit | {org.name}",
        "description": f"Plan your visit to {org.name}. View locations, hours, and admission information.",
        "url": f"{base_url}/c/{org_slug}/visit",
        "site_name": org.name,
        "org_slug": org_slug,
    }

    return _html(_inject_og_tags(html, tags))


@router.get("/c/{org_slug}/visit/{venue_slug}", summary="Discover venue detail")
def discover_venue_detail(
    org_slug: str,
    venue_slug: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """Serve venue detail page with OG tags."""
    redirect = _check_redirect(db, request.url.path)
    if redirect:
        return redirect

    html = _read_index_html()
    if not html:
        return _no_shell()

    settings = get_settings()
    base_url = settings.app_base_url.rstrip("/")

    org = _get_org_by_slug(db, org_slug)
    if not org:
        return _serve_404(html)

    venue = db.query(Venue).filter(
        Venue.organization_id == org.organization_id,
        Venue.slug == venue_slug,
        Venue.is_public == True,
    ).first()

    if not venue:
        return _serve_404(html)

    image_url = get_media_url(venue.hero_media_id, org.organization_id, db)

    tags = {
        "title": f"{venue.name} | {org.name}",
        "description": venue.description[:200] if venue.description else f"Visit {venue.name}",
        "url": f"{base_url}/c/{org_slug}/visit/{venue_slug}",
        "site_name": org.name,
        "org_slug": org_slug,
    }
    if image_url:
        tags["image"] = image_url

    return _html(_inject_og_tags(html, tags))


@router.get("/c/{org_slug}/exhibitions", summary="Discover exhibition list")
def discover_exhibition_list(
    org_slug: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """Serve exhibition list page with OG tags."""
    redirect = _check_redirect(db, request.url.path)
    if redirect:
        return redirect

    html = _read_index_html()
    if not html:
        return _no_shell()

    settings = get_settings()
    base_url = settings.app_base_url.rstrip("/")

    org = _get_org_by_slug(db, org_slug)
    if not org:
        return _serve_404(html)

    tags = {
        "title": f"Exhibitions | {org.name}",
        "description": f"Explore current, upcoming, and past exhibitions at {org.name}.",
        "url": f"{base_url}/c/{org_slug}/exhibitions",
        "site_name": org.name,
        "org_slug": org_slug,
    }

    return _html(_inject_og_tags(html, tags))


@router.get("/c/{org_slug}/exhibitions/{slug}", summary="Discover exhibition detail")
def discover_exhibition_detail(
    org_slug: str,
    slug: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """Serve exhibition detail page with OG tags."""
    redirect = _check_redirect(db, request.url.path)
    if redirect:
        return redirect

    html = _read_index_html()
    if not html:
        return _no_shell()

    settings = get_settings()
    base_url = settings.app_base_url.rstrip("/")

    org = _get_org_by_slug(db, org_slug)
    if not org:
        return _serve_404(html)

    # Same gate as the Discover exhibition API: only public exhibitions get
    # a title and description in the preview tags.
    exhibition = db.query(Exhibition).filter(
        Exhibition.organization_id == org.organization_id,
        Exhibition.public_url_slug == slug,
        Exhibition.is_public == True,
    ).first()

    if not exhibition:
        return _serve_404(html)

    image_url = get_media_url(exhibition.hero_media_id or exhibition.thumbnail_media_id, org.organization_id, db)

    desc = exhibition.short_description or exhibition.description or ""
    tags = {
        "title": f"{exhibition.title} | {org.name}",
        "description": desc[:200] if desc else f"Exhibition at {org.name}",
        "url": f"{base_url}/c/{org_slug}/exhibitions/{slug}",
        "site_name": org.name,
        "org_slug": org_slug,
    }
    if image_url:
        tags["image"] = image_url

    return _html(_inject_og_tags(html, tags))


@router.get("/c/{org_slug}/events", summary="Discover event list")
def discover_event_list(
    org_slug: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """Serve event list page with OG tags."""
    redirect = _check_redirect(db, request.url.path)
    if redirect:
        return redirect

    html = _read_index_html()
    if not html:
        return _no_shell()

    settings = get_settings()
    base_url = settings.app_base_url.rstrip("/")

    org = _get_org_by_slug(db, org_slug)
    if not org:
        return _serve_404(html)

    tags = {
        "title": f"Events | {org.name}",
        "description": f"Upcoming events at {org.name}. Programs, lectures, workshops, and more.",
        "url": f"{base_url}/c/{org_slug}/events",
        "site_name": org.name,
        "org_slug": org_slug,
    }

    return _html(_inject_og_tags(html, tags))


@router.get("/c/{org_slug}/events/{slug}", summary="Discover event detail")
def discover_event_detail(
    org_slug: str,
    slug: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """Serve event detail page with OG tags."""
    redirect = _check_redirect(db, request.url.path)
    if redirect:
        return redirect

    html = _read_index_html()
    if not html:
        return _no_shell()

    settings = get_settings()
    base_url = settings.app_base_url.rstrip("/")

    org = _get_org_by_slug(db, org_slug)
    if not org:
        return _serve_404(html)

    event = db.query(Event).filter(
        Event.organization_id == org.organization_id,
        Event.slug == slug,
        Event.audience == "public",
        Event.status != "draft",
    ).first()

    if not event:
        return _serve_404(html)

    image_url = get_media_url(event.hero_media_id, org.organization_id, db)

    desc = event.short_description or event.description or ""
    tags = {
        "title": f"{event.title} | {org.name}",
        "description": desc[:200] if desc else f"Event at {org.name}",
        "url": f"{base_url}/c/{org_slug}/events/{slug}",
        "site_name": org.name,
        "org_slug": org_slug,
    }
    if image_url:
        tags["image"] = image_url

    return _html(_inject_og_tags(html, tags))


# ============================================================================
# Library public catalog
# ============================================================================

_SCHEMA_TYPES = {
    "book": "Book", "pamphlet": "Book", "braille": "Book", "large_print": "Book",
    "serial": "Periodical", "audio": "AudioObject", "video": "VideoObject", "manuscript": "Manuscript",
}


def _inject_json_ld(html: str, data: dict) -> str:
    """A schema.org JSON-LD block in <head>. ``</`` is escaped so no value can
    close the script element."""
    import json

    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return _add_to_head(html, [f'<script {_MARK} type="application/ld+json">{payload}</script>'])


def _record_json_ld(db: Session, record, url: str, image: str | None) -> dict:
    from app.models import PROVENANCE_ROLES, BibRecordName, BibRecordSubject, LibraryName, LibrarySubject

    names = (
        db.query(LibraryName.heading, BibRecordName.role)
        .join(BibRecordName, BibRecordName.name_id == LibraryName.name_id)
        .filter(BibRecordName.bib_record_id == record.bib_record_id)
        .order_by(BibRecordName.display_order).all()
    )
    subjects = [h for (h,) in (
        db.query(LibrarySubject.heading)
        .join(BibRecordSubject, BibRecordSubject.subject_id == LibrarySubject.subject_id)
        .filter(BibRecordSubject.bib_record_id == record.bib_record_id)
        .order_by(BibRecordSubject.display_order).all()
    )]
    data = {
        "@context": "https://schema.org",
        "@type": _SCHEMA_TYPES.get(record.record_type, "CreativeWork"),
        "name": f"{record.title}: {record.subtitle}" if record.subtitle else record.title,
        "url": url,
    }
    authors = [{"@type": "Person", "name": n} for n, role in names if role == "author"]
    # Former owners, binders and the like are the library copy's history, not
    # contributors to the work.
    others = [{"@type": "Person", "name": n} for n, role in names
              if role != "author" and role not in PROVENANCE_ROLES]
    optional = {
        "author": authors, "contributor": others, "about": subjects,
        "datePublished": record.date_display or (str(record.date_earliest) if record.date_earliest else None),
        "publisher": {"@type": "Organization", "name": record.publisher} if record.publisher else None,
        "isbn": record.isbn, "issn": record.issn, "inLanguage": record.language,
        "bookEdition": record.edition, "image": image,
    }
    data.update({k: v for k, v in optional.items() if v})
    return data


@router.get("/c/{org_slug}/library", summary="Discover library catalog")
def discover_library_catalog_page(
    org_slug: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """The Library catalog's search page, when the catalog is public."""
    from app.services.discovery_service import get_library_catalog_org

    redirect = _check_redirect(db, request.url.path)
    if redirect:
        return redirect
    html = _read_index_html()
    if not html:
        return _no_shell()
    org = get_library_catalog_org(db, org_slug)
    if not org:
        return _serve_404(html)
    base_url = get_settings().app_base_url.rstrip("/")
    return _html(_inject_og_tags(html, {
        "title": f"Library catalog | {org.name}",
        "description": f"Search the library of {org.name}.",
        "url": f"{base_url}/c/{org_slug}/library",
        "site_name": org.name,
        "org_slug": org_slug,
    }))


@router.get("/c/{org_slug}/library/patron/{page}", summary="Discover library patron page")
def discover_library_patron_page(
    org_slug: str,
    page: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """The patron's pages in the public library catalog (sign in, the link
    from the email, their account): the app, kept out of search engines,
    while the library lets patrons sign in to the catalog; otherwise 404."""
    from app.services.discovery_service import get_library_catalog_org
    from app.services.library_settings import catalog_accounts

    html = _read_index_html()
    org = get_library_catalog_org(db, org_slug)
    enabled = (
        org is not None
        and page in ("sign-in", "welcome", "account", "requests")
        and catalog_accounts(db, org.organization_id).accounts
    )
    if not html or not enabled:
        return _serve_404(html)
    return _noindex(html)


@router.get("/c/{org_slug}/library/{record_id}", summary="Discover library record")
def discover_library_record_page(
    org_slug: str,
    record_id: str,
    request: Request,
    db: Session = Depends(get_admin_db),
):
    """A record in the public Library catalog; hidden records answer 404."""
    from app.models import BibRecord, BibRecordMedia
    from app.services.discovery_service import get_library_catalog_org

    redirect = _check_redirect(db, request.url.path)
    if redirect:
        return redirect
    html = _read_index_html()
    if not html:
        return _no_shell()
    org = get_library_catalog_org(db, org_slug)
    try:
        rid = UUID(record_id)
    except ValueError:
        return _serve_404(html)
    record = db.query(BibRecord).filter(
        BibRecord.organization_id == org.organization_id,
        BibRecord.bib_record_id == rid,
        BibRecord.suppressed == False,  # noqa: E712
    ).first() if org else None
    if not record:
        return _serve_404(html)

    cover = (
        db.query(Media)
        .join(BibRecordMedia, BibRecordMedia.media_id == Media.media_id)
        .filter(
            BibRecordMedia.bib_record_id == record.bib_record_id,
            Media.organization_id == org.organization_id,
            Media.is_published == True,  # noqa: E712
        )
        .order_by(BibRecordMedia.is_primary.desc(), BibRecordMedia.sort_order)
        .first()
    )
    base_url = get_settings().app_base_url.rstrip("/")
    by = record.statement_of_responsibility
    imprint = ", ".join(p for p in (record.publisher, record.date_display) if p)
    tags = {
        "title": f"{record.title} | {org.name}",
        "description": " · ".join(p for p in (by, imprint) if p) or f"In the library of {org.name}.",
        "url": f"{base_url}/c/{org_slug}/library/{record.bib_record_id}",
        "site_name": org.name,
        "org_slug": org_slug,
    }
    image = sign_public_image(cover, db, organization_id=org.organization_id) if cover else None
    if image:
        tags["image"] = image
    page = _inject_og_tags(html, tags)
    return _html(_inject_json_ld(page, _record_json_ld(db, record, tags["url"], image)))


# ============================================================================
# Pages for one visitor, kept out of search engines
# ============================================================================


@router.get("/c/{org_slug}/member/{page:path}", summary="Discover member page")
def discover_member_page(org_slug: str, page: str, db: Session = Depends(get_admin_db)):
    """Saved collections: signing in, the link from the email, and the
    member's own, while the museum offers them."""
    from app.services.discovery_service import get_portal_org

    html = _read_index_html()
    org = get_portal_org(db, org_slug)
    known = page in ("sign-in", "welcome", "collections") or re.fullmatch(r"collections/[^/]+", page)
    offered = org is not None and db.query(DiscoverConfig.member_collections_enabled).filter(
        DiscoverConfig.organization_id == org.organization_id,
    ).scalar()
    if not html or not known or not offered:
        return _serve_404(html)
    return _noindex(html)


@router.get("/c/{org_slug}/guide", summary="Discover gallery guide page")
def discover_guide_page(org_slug: str, db: Session = Depends(get_admin_db)):
    """The full-page gallery guide, where the site QR code leads: the app,
    kept out of search engines, while the museum has the guide on."""
    from app.services.discovery_service import get_portal_org
    from app.services.guide_usage import get_widget_access

    html = _read_index_html()
    org = get_portal_org(db, org_slug)
    if not html or org is None or not get_widget_access(org.organization_id, db).enabled:
        return _serve_404(html)
    return _noindex(html)


@router.get("/c/{org_slug}/guide/your-data", summary="Discover visitor data page")
def discover_guide_your_data(org_slug: str, db: Session = Depends(get_admin_db)):
    """Where the link in a visit summary leads, to stop emails or erase. Served
    for any active organization, even with the guide or the site off, so a
    visitor can always take their data back."""
    from app.services.discovery_service import get_visitor_org

    html = _read_index_html()
    if not html or get_visitor_org(db, org_slug) is None:
        return _serve_404(html)
    return _noindex(html)


# ============================================================================
# Everything else under /c/
# ============================================================================


@router.get("/c/", include_in_schema=False)
@router.get("/c/{org_slug}/{rest:path}", summary="Discover catch all")
def discover_catch_all(
    request: Request,
    org_slug: str = "",
    rest: str = "",
    db: Session = Depends(get_admin_db),
):
    """An address with a slash at the end goes to the one without, and one
    made from an object number with a slash in it, which printed labels carry,
    to the object's page. Any other is not a page of the public site: 404."""
    asked = request.scope["path"]
    path = asked.rstrip("/")
    if org_slug and path != asked:
        query = f"?{request.url.query}" if request.url.query else ""
        return RedirectResponse(url=quote(path) + query, status_code=301)
    if rest.startswith("objects/"):
        org = _get_org_by_slug(db, org_slug)
        obj = org and _resolve_object(db, org, rest.removeprefix("objects/"))
        if obj:
            return RedirectResponse(public_object_path(org_slug, obj.object_number, obj.object_id), status_code=302)
    return _serve_404(_read_index_html())
