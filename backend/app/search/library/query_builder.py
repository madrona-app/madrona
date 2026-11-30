"""OpenSearch queries for Library records, for staff or for the public catalog.

The two audiences search different fields. Staff also match item barcodes
and staff notes, and see every record and holding. The public catalog never
sees a record or a holding hidden from it: such records are filtered out,
and locations, call numbers and availability come from the ``public_*``
fields, which leave hidden holdings out.

Facets count the current results (drill-down): choosing a subject narrows
the other facets to the records with that subject.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

Audience = Literal["staff", "public"]
SORTS = ("relevance", "title", "year_desc", "year_asc", "added")

_TEXT_FIELDS = [
    "title^6", "subtitle^2", "statement_of_responsibility^2", "names^4", "subjects^3",
    "series_statement^2", "publisher", "edition", "place", "notes", "format_notes", "date_display",
    # Provenance, binding and other notes about the library's copy: only the
    # public ones are in this field; private ones are in staff_text.
    "copy_notes",
]
FACETS = {
    # facet name: (staff field, public field, size)
    "record_type": ("record_type", "record_type", 20),
    "language": ("language", "language", 30),
    "subject": ("subjects.raw", "subjects.raw", 20),
    "name": ("names.raw", "names.raw", 20),
    "location": ("locations", "public_locations", 30),
}


@dataclass
class LibrarySearchParams:
    q: str | None = None
    record_type: list[str] = field(default_factory=list)
    language: list[str] = field(default_factory=list)
    subject: list[str] = field(default_factory=list)
    name: list[str] = field(default_factory=list)
    location: list[str] = field(default_factory=list)
    year_from: int | None = None
    year_to: int | None = None
    available: bool = False
    sort: str = "relevance"
    limit: int = 25
    offset: int = 0


def _identifier_terms(q: str) -> list[str]:
    from app.services.copy_catalog import isbn_forms

    raw = q.strip().lower()
    compact = re.sub(r"[\s\-]", "", raw)
    terms = {raw, compact}
    if re.fullmatch(r"\d{9}[\dx]|\d{13}", compact):
        terms |= {t.lower() for t in isbn_forms(compact.upper())}
    return sorted(t for t in terms if t)


def build(params: LibrarySearchParams, organization_id: str, audience: Audience) -> dict:
    public = audience == "public"
    call_field = "public_call_numbers" if public else "call_numbers"
    filters: list[dict] = [{"term": {"organization_id": organization_id}}]
    if public:
        filters.append({"term": {"suppressed": False}})

    must: list[dict] = []
    q = (params.q or "").strip()
    if q:
        fields = _TEXT_FIELDS + [f"{call_field}.text"] + ([] if public else ["staff_text"])
        should: list[dict] = [
            {"multi_match": {"query": q, "type": "cross_fields", "operator": "and", "fields": fields}},
            {"multi_match": {"query": q, "type": "phrase", "fields": ["title^6", "names^3"], "boost": 3}},
            {"terms": {"identifiers": _identifier_terms(q), "boost": 20}},
            {"term": {call_field: {"value": q.lower(), "boost": 15}}},
            {"prefix": {call_field: {"value": q.lower(), "boost": 5}}},
        ]
        if not public:
            should.append({"term": {"barcodes": {"value": q.lower(), "boost": 20}}})
        must.append({"bool": {"should": should, "minimum_should_match": 1}})

    for name, values in (("record_type", params.record_type), ("language", params.language),
                         ("subject", params.subject), ("name", params.name), ("location", params.location)):
        if values:
            staff_field, public_field, _ = FACETS[name]
            filters.append({"terms": {public_field if public else staff_field: list(values)}})
    if params.year_from is not None:
        filters.append({"range": {"date_latest": {"gte": params.year_from}}})
    if params.year_to is not None:
        filters.append({"range": {"date_earliest": {"lte": params.year_to}}})
    if params.available:
        filters.append({"range": {"public_available_count" if public else "available_count": {"gt": 0}}})

    title_sort = {"title.sort": {"order": "asc"}}
    sort = {
        "relevance": (["_score", title_sort] if q else [title_sort, {"created_at": {"order": "asc"}}]),
        "title": [title_sort, {"created_at": {"order": "asc"}}],
        "year_desc": [{"date_earliest": {"order": "desc", "missing": "_last"}}, title_sort],
        "year_asc": [{"date_earliest": {"order": "asc", "missing": "_last"}}, title_sort],
        "added": [{"created_at": {"order": "desc"}}],
    }.get(params.sort if params.sort in SORTS else "relevance")

    return {
        "query": {"bool": {"must": must or [{"match_all": {}}], "filter": filters}},
        "sort": sort,
        "from": params.offset,
        "size": params.limit,
        "track_total_hits": True,
        "_source": ["bib_record_id"],
        "aggs": {
            name: {"terms": {"field": public_field if public else staff_field, "size": size}}
            for name, (staff_field, public_field, size) in FACETS.items()
        },
    }


def parse(response: dict) -> dict:
    hits = response.get("hits", {})
    total = hits.get("total", {})
    return {
        "ids": [h["_source"]["bib_record_id"] for h in hits.get("hits", [])],
        "total": total.get("value", 0) if isinstance(total, dict) else int(total or 0),
        "facets": {
            name: [{"value": b["key"], "count": b["doc_count"]} for b in agg.get("buckets", [])]
            for name, agg in (response.get("aggregations") or {}).items()
        },
    }
