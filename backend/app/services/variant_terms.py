"""Alternate names of people, places, styles and subjects, kept in the shared variant_terms table."""


def replace_variant_terms(db, organization_id, entity_type: str, entity_id, variants: list | None) -> None:
    """Set a record's variant terms (update semantics: the submitted list
    is the new complete set; None/[] clears them). Accepts dicts keyed by
    "name" or "term" (matching the create payload shapes) or plain strings.

    Rows are reconciled in place, so the authority's history records the
    terms actually added, removed or changed, and an unchanged save records
    nothing.
    """
    from app.models import VariantTerm
    from app.services.child_rows import reconcile_rows

    desired = []
    for vt in variants or []:
        if isinstance(vt, dict):
            term = str(vt.get("name") or vt.get("term") or "").strip()
            item = {"term": term, "term_type": vt.get("type"), "language": vt.get("language")}
        else:
            item = {"term": str(vt or "").strip(), "term_type": None, "language": None}
        if item["term"]:
            desired.append(item)
    existing = (
        db.query(VariantTerm)
        .filter(
            VariantTerm.organization_id == organization_id,
            VariantTerm.entity_type == entity_type,
            VariantTerm.entity_id == entity_id,
        )
        .order_by(VariantTerm.display_order, VariantTerm.created_at)
        .all()
    )
    reconcile_rows(
        db, existing, desired, ("term", "term_type", "language"),
        lambda i, item: VariantTerm(
            organization_id=organization_id, entity_type=entity_type, entity_id=entity_id,
            display_order=i, **item,
        ),
        key_fields=("term",),
    )
