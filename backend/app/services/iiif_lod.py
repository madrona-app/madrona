"""
IIIF Presentation API 3.0 as Primary LOD Surface.

This service generates IIIF manifests that serve as the primary Linked Open Data
interface for Madrona Collections. Unlike the basic iiif_presentation service,
this version:

1. Uses the object's permanent address as the manifest id (services/uri_persistence)
2. Includes complete CDWA metadata mappings with authority links
3. Links media records back to collection objects
4. Provides LOD-ready seeAlso references to JSON-LD exports

Design Principles:
- IIIF manifests ARE the LOD documents (not a separate export)
- Every address in a manifest opens, on this install
- Authority links (Getty, Wikidata) appear as seeAlso on relevant resources
- Media maintains bidirectional links to parent objects

IIIF Presentation API 3.0: https://iiif.io/api/presentation/3.0/
"""

import logging
from typing import Any, Optional, List, Dict

from app.models import (
    Organization,
    CollectionObject,
    Media,
    CollectionObjectMedia,
)
from app.services.iiif_image import get_iiif_image_service, IIIFImageService
from app.services.uri_persistence import (
    build_uri,
    organization_uri,
    public_object_page,
)

logger = logging.getLogger(__name__)


def _object_session(obj):
    from sqlalchemy.orm import object_session

    return object_session(obj)


def _entry_label(entry: Dict[str, Any]) -> str:
    """The English label of a IIIF metadata entry."""
    labels = (entry.get("label") or {}).get("en") or []
    return labels[0] if labels else ""


# ============================================================================
# CDWA → IIIF METADATA MAPPING
# ============================================================================

# CDWA categories and their IIIF metadata labels
# Reference: CDWA (Categories for the Description of Works of Art)
CDWA_METADATA_MAP = {
    # CDWA 1: Object/Work
    "object_number": ("Object Number", "Identification"),
    "object_name": ("Object Name", "Identification"),
    "object_type": ("Object/Work Type", "Classification"),
    "classifications": ("Classification", "Classification"),
    "catalog_level": ("Catalog Level", "Identification"),

    # CDWA 2: Classification
    "category": ("Category", "Classification"),
    "style_period": ("Style/Period", "Classification"),

    # CDWA 3: Titles/Names
    "titles": ("Title", "Title/Name"),

    # CDWA 4: Creation
    "creators": ("Creator", "Creation"),
    "creation_date_display": ("Date", "Creation"),
    "creation_date_earliest": ("Earliest Date", "Creation"),
    "creation_date_latest": ("Latest Date", "Creation"),
    "creation_place": ("Place of Creation", "Creation"),
    "production_note": ("Production Note", "Creation"),

    # CDWA 5: Styles/Periods/Groups/Movements
    "style_period": ("Style/Period", "Style"),

    # CDWA 6: Measurements
    "measurements": ("Dimensions", "Physical Description"),

    # CDWA 7: Materials and Techniques
    "materials": ("Materials", "Physical Description"),
    "techniques": ("Techniques", "Physical Description"),

    # CDWA 8: Inscriptions/Marks
    "inscriptions": ("Inscriptions", "Physical Description"),

    # CDWA 9: State (prints)
    "state_description": ("State", "Physical Description"),

    # CDWA 10: Edition
    "edition": ("Edition", "Physical Description"),
    "copy_number": ("Copy Number", "Physical Description"),

    # CDWA 11: Facture/Physical Description
    "physical_description": ("Physical Description", "Physical Description"),
    "color": ("Color", "Physical Description"),
    "form": ("Form", "Physical Description"),

    # CDWA 12: Orientation/Arrangement
    "orientation": ("Orientation", "Physical Description"),
    "arrangement": ("Arrangement", "Physical Description"),

    # CDWA 13: Subject Matter
    "subjects": ("Subject", "Subject Matter"),
    "content_description": ("Subject Description", "Subject Matter"),
    "depicted_people": ("Depicted Person", "Subject Matter"),
    "depicted_places": ("Depicted Place", "Subject Matter"),
    "depicted_events": ("Depicted Event", "Subject Matter"),

    # CDWA 23: Ownership/Collecting History
    "provenance": ("Provenance", "Ownership History"),
    "credit_line": ("Credit Line", "Ownership History"),
    "acquisition_method": ("Acquisition Method", "Ownership History"),
    "acquisition_date": ("Acquisition Date", "Ownership History"),

    # CDWA 24: Copyright/Restrictions (field removed; rights managed by ObjectRight model)
    # "copyright_status": ("Copyright", "Rights"),

    # CDWA 28: Related Works
    "related_objects": ("Related Works", "Related Works"),

    # CDWA 29: Current Location
    "current_location": ("Current Location", "Location"),

    # Additional procedure fields
    "distinguishing_features": ("Distinguishing Features", "Physical Description"),
    "age": ("Age", "Physical Description"),
    "department_name": ("Department", "Administration"),
}


class IIIFLODService:
    """
    IIIF Presentation API service optimized for Linked Open Data.

    This service treats IIIF manifests as the primary LOD interface:
    - Permanent addresses (services/uri_persistence)
    - Complete CDWA metadata with authority links
    - seeAlso links to JSON-LD export
    - Homepage links to public UI
    """

    def __init__(self, image_service: IIIFImageService = None):
        self.image_service = image_service or get_iiif_image_service()

    def generate_manifest(
        self,
        obj: CollectionObject,
        media_items: List[CollectionObjectMedia],
        organization: Organization,
        org_slug: str = None,
    ) -> Dict[str, Any]:
        """
        Generate a IIIF Presentation 3.0 manifest as primary LOD document.

        Its id is the object's permanent address, which does not change when
        the object number or title does.

        Args:
            obj: CollectionObject model
            media_items: List of CollectionObjectMedia links (with media loaded)
            organization: Organization model
            org_slug: Organization URL slug (for URI building)

        Returns:
            IIIF Presentation 3.0 manifest with LOD extensions
        """
        org_slug = org_slug or organization.slug or str(organization.organization_id)[:8]

        # Only the organization's public fields (Discover settings > Public
        # fields). Labels outside the field catalog (current location,
        # department, depicted people) are never public.
        from app.services import public_object_fields as pof

        public_keys = pof.get_public_field_keys(
            _object_session(obj), organization.organization_id,
        )

        # Build stable URI for manifest @id
        # The manifest IS the LOD representation of the object
        manifest_uri = self._get_stable_manifest_uri(obj, org_slug)

        manifest = {
            "@context": [
                "http://iiif.io/api/presentation/3/context.json",
                # Add schema.org context for enhanced metadata
                {"schema": "https://schema.org/"}
            ],
            "id": manifest_uri,
            "type": "Manifest",
            "label": self._create_language_map(self._get_display_title(obj)),

            # IIIF 3.0 metadata array with complete CDWA mapping
            "metadata": [
                entry for entry in self._build_cdwa_metadata(obj, org_slug)
                if pof.iiif_label_public(_entry_label(entry), public_keys)
            ],

            # Canvases containing images
            "items": [],

            # LOD Links
            "seeAlso": self._build_see_also(obj, org_slug),
            "homepage": self._build_homepage(obj, org_slug),
        }

        # Summary from description
        if obj.brief_description and pof.is_public("brief_description", public_keys):
            manifest["summary"] = self._create_language_map(obj.brief_description)

        # Rights statement (copyright fields moved to ObjectRight model)
        copyright_status = getattr(obj, 'copyright_status', None)
        if copyright_status:
            manifest["rights"] = self._get_rights_uri(copyright_status)

        # Required statement (attribution)
        if organization.name:
            manifest["requiredStatement"] = {
                "label": self._create_language_map("Attribution"),
                "value": self._create_language_map(
                    f"Provided by {organization.name}"
                )
            }

        # Provider (organization as LOD resource)
        manifest["provider"] = [self._build_provider(organization, org_slug)]

        # Thumbnail from primary image
        primary_media = self._get_primary_media(media_items)
        if primary_media and primary_media.media:
            thumb = self._create_thumbnail(primary_media.media)
            if thumb:
                manifest["thumbnail"] = [thumb]

        # Create canvases for each image
        for idx, link in enumerate(media_items):
            if link.media and link.media.media_type == 'image':
                canvas = self._create_canvas(
                    link.media,
                    idx + 1,
                    link.caption_override,
                    obj,
                    org_slug
                )
                manifest["items"].append(canvas)

        # NavDate for sorting in collections
        if obj.creation_date_earliest and pof.is_public("creation_date", public_keys):
            manifest["navDate"] = obj.creation_date_earliest.isoformat()

        return manifest

    def generate_collection_manifest(
        self,
        collection_id: str,
        objects: List[CollectionObject],
        label: str,
        description: str = None,
        organization: Organization = None,
        org_slug: str = None,
        query: str = "",
    ) -> Dict[str, Any]:
        """
        Generate a IIIF Collection manifest for a group of objects.

        Args:
            collection_id: Unique identifier for the collection, or None for
                the organization's whole public collection
            query: The request's query string. It names the objects, so the
                collection's id is not its address without it.
            objects: List of CollectionObject models
            label: Collection label/title
            description: Optional description
            organization: Organization model
            org_slug: Organization URL slug

        Returns:
            IIIF Presentation 3.0 collection manifest
        """
        org_slug = org_slug or (organization.slug if organization else 'default')

        address = (
            build_uri(org_slug, "collection", collection_id) if collection_id
            else f"{organization_uri(org_slug)}/collection"
        )
        collection = {
            "@context": "http://iiif.io/api/presentation/3/context.json",
            "id": f"{address}?{query}" if query else address,
            "type": "Collection",
            "label": self._create_language_map(label),
            "items": [],
        }

        if description:
            collection["summary"] = self._create_language_map(description)

        if organization:
            collection["provider"] = [self._build_provider(organization, org_slug)]

        # Add references to object manifests with stable URIs
        for obj in objects:
            manifest_uri = self._get_stable_manifest_uri(obj, org_slug)
            collection["items"].append({
                "id": manifest_uri,
                "type": "Manifest",
                "label": self._create_language_map(self._get_display_title(obj)),
            })

        return collection

    # ========================================================================
    # PERMANENT ADDRESSES
    # ========================================================================

    def _object_uri(self, obj: CollectionObject, org_slug: str) -> str:
        return build_uri(org_slug, "collection_object", obj.object_id)

    def _get_stable_manifest_uri(self, obj: CollectionObject, org_slug: str) -> str:
        """The address of an object's manifest."""
        return f"{self._object_uri(obj, org_slug)}/manifest"

    def _get_stable_canvas_uri(self, media: Media, obj: CollectionObject, org_slug: str) -> str:
        """The address of a canvas (an image in the context of an object).

        Named by the file, not by its place in the list: annotations elsewhere
        point at a canvas, and reordering an object's images would move them
        all onto the wrong picture.
        """
        return f"{self._object_uri(obj, org_slug)}/canvas/{media.media_id}"

    def _get_stable_media_uri(self, media: Media, org_slug: str) -> str:
        """The address of a file's own description."""
        return build_uri(org_slug, "media", media.media_id)

    # ========================================================================
    # CDWA METADATA BUILDING
    # ========================================================================

    def _build_cdwa_metadata(
        self,
        obj: CollectionObject,
        org_slug: str
    ) -> List[Dict[str, Any]]:
        """
        Build IIIF metadata array from CDWA-aligned fields.

        Each metadata entry includes:
        - Label (CDWA-aligned display label)
        - Value (formatted field value)

        Authority-backed values include seeAlso links in the value.
        """
        metadata = []

        # Object Number (always first)
        if obj.object_number:
            metadata.append(self._metadata_entry(
                "Object Number", obj.object_number
            ))

        # Titles (CDWA 3)
        title_value = self._get_display_title(obj)
        if title_value and title_value != "Untitled":
            # Include all titles if multiple
            if obj.title_links and len(obj.title_links) > 1:
                titles_list = [t.title for t in obj.title_links if t.title]
                metadata.append(self._metadata_entry(
                    "Title", "; ".join(titles_list)
                ))

        # Object Type and Classification (CDWA 1-2)
        if obj.object_type:
            metadata.append(self._metadata_entry_with_authority(
                "Type", obj.object_type,
                self._extract_type_authority(obj)
            ))

        if hasattr(obj, 'classification_links') and obj.classification_links:
            terms = [cl.lookup_value.label for cl in obj.classification_links if cl.lookup_value and cl.lookup_value.label]
            if terms:
                metadata.append(self._metadata_entry_with_authority(
                    "Classification", "; ".join(terms), []
                ))

        # Creator/Maker (CDWA 4)
        if obj.creators:
            for creator in obj.creators:
                creator_name = creator.get("value") or creator.get("name")
                if creator_name:
                    role = creator.get("role", "creator")
                    attribution = creator.get("attribution", "")

                    # Build display value
                    display = creator_name
                    if attribution:
                        display = f"{attribution} {creator_name}"
                    if role and role != "creator":
                        display = f"{display} ({role})"

                    # Extract authority URIs
                    authorities = creator.get("authorities", [])
                    if not authorities and creator.get("ulan_id"):
                        authorities = [{
                            "uri": f"http://vocab.getty.edu/ulan/{creator['ulan_id']}",
                            "source": "ULAN"
                        }]

                    metadata.append(self._metadata_entry_with_authority(
                        "Creator", display, authorities
                    ))

        # Date (CDWA 4)
        if obj.creation_date_display:
            metadata.append(self._metadata_entry(
                "Date", obj.creation_date_display
            ))
        elif obj.creation_date_earliest:
            date_str = str(obj.creation_date_earliest.year)
            if obj.creation_date_latest and obj.creation_date_latest != obj.creation_date_earliest:
                date_str = f"{obj.creation_date_earliest.year}-{obj.creation_date_latest.year}"
            metadata.append(self._metadata_entry("Date", date_str))

        # Place of Creation (CDWA 4)
        if obj.creation_place:
            authorities = []
            if obj.creation_place_details:
                tgn_id = obj.creation_place_details.get("tgn_id")
                if tgn_id:
                    authorities = [{
                        "uri": f"http://vocab.getty.edu/tgn/{tgn_id}",
                        "source": "TGN"
                    }]
            metadata.append(self._metadata_entry_with_authority(
                "Place of Creation", obj.creation_place, authorities
            ))

        # Materials (CDWA 7)
        if obj.materials:
            materials = []
            all_authorities = []
            for mat in obj.materials:
                term = mat.get("value") or mat.get("term") or mat.get("name")
                if term:
                    materials.append(term)
                    # Collect authorities
                    if mat.get("authorities"):
                        all_authorities.extend(mat["authorities"])
                    elif mat.get("aat_id"):
                        all_authorities.append({
                            "uri": f"http://vocab.getty.edu/aat/{mat['aat_id']}",
                            "source": "AAT"
                        })
            if materials:
                metadata.append(self._metadata_entry_with_authority(
                    "Materials", "; ".join(materials), all_authorities
                ))

        # Techniques (CDWA 7)
        if obj.techniques:
            techniques = []
            all_authorities = []
            for tech in obj.techniques:
                term = tech.get("value") or tech.get("term") or tech.get("name")
                if term:
                    techniques.append(term)
                    if tech.get("authorities"):
                        all_authorities.extend(tech["authorities"])
                    elif tech.get("aat_id"):
                        all_authorities.append({
                            "uri": f"http://vocab.getty.edu/aat/{tech['aat_id']}",
                            "source": "AAT"
                        })
            if techniques:
                metadata.append(self._metadata_entry_with_authority(
                    "Techniques", "; ".join(techniques), all_authorities
                ))

        # Dimensions (CDWA 6)
        dimensions = self._format_dimensions(obj)
        if dimensions:
            metadata.append(self._metadata_entry("Dimensions", dimensions))

        # Physical Description (CDWA 11)
        if obj.physical_description:
            metadata.append(self._metadata_entry(
                "Physical Description", obj.physical_description
            ))

        # Inscriptions (CDWA 8)
        if obj.inscription_links:
            inscriptions_text = self._format_inscriptions(obj.inscription_links)
            if inscriptions_text:
                metadata.append(self._metadata_entry(
                    "Inscriptions", inscriptions_text
                ))

        # Edition (CDWA 10)
        if obj.edition:
            edition_text = obj.edition
            if obj.copy_number:
                edition_text = f"{edition_text}, {obj.copy_number}"
            if obj.edition_size:
                edition_text = f"{edition_text} (edition of {obj.edition_size})"
            metadata.append(self._metadata_entry("Edition", edition_text))

        # State (CDWA 9)
        if obj.state_description:
            state_text = obj.state_description
            if obj.state_number and obj.total_states:
                state_text = f"State {obj.state_number}/{obj.total_states}: {state_text}"
            metadata.append(self._metadata_entry("State", state_text))

        # Style/Period (CDWA 5)
        if obj.style_period:
            metadata.append(self._metadata_entry("Style/Period", obj.style_period))

        # Subject (CDWA 13)
        if obj.subjects:
            subjects = [s for s in obj.subjects if isinstance(s, str)]
            if subjects:
                metadata.append(self._metadata_entry(
                    "Subject", "; ".join(subjects)
                ))

        # Depicted People (CDWA 13)
        if obj.depicted_people:
            people = []
            for person in obj.depicted_people:
                name = person.get("name") or person.get("value")
                if name:
                    people.append(name)
            if people:
                metadata.append(self._metadata_entry(
                    "Depicted Person", "; ".join(people)
                ))

        # Provenance (CDWA 23)
        if obj.provenance:
            # Truncate if very long
            prov = obj.provenance
            if len(prov) > 500:
                prov = prov[:497] + "..."
            metadata.append(self._metadata_entry("Provenance", prov))

        # Credit Line (CDWA 23)
        if obj.credit_line:
            metadata.append(self._metadata_entry("Credit Line", obj.credit_line))

        # Current Location (CDWA 29)
        if obj.current_location:
            metadata.append(self._metadata_entry(
                "Current Location", obj.current_location
            ))

        # Department
        if obj.department_id and hasattr(obj, 'department') and obj.department:
            metadata.append(self._metadata_entry(
                "Department", obj.department.name
            ))

        return metadata

    def _metadata_entry(self, label: str, value: str) -> Dict[str, Any]:
        """Create a simple IIIF metadata entry."""
        return {
            "label": self._create_language_map(label),
            "value": self._create_language_map(str(value))
        }

    def _metadata_entry_with_authority(
        self,
        label: str,
        value: str,
        authorities: List[Dict[str, str]] = None
    ) -> Dict[str, Any]:
        """
        Create a IIIF metadata entry with authority links.

        Authority URIs are included in the value as linked text.
        IIIF viewers that support HTML can render these as links.
        """
        entry = {
            "label": self._create_language_map(label),
            "value": self._create_language_map(str(value))
        }

        # Add seeAlso for authority references
        if authorities:
            # Filter valid URIs
            valid_auths = [a for a in authorities if a.get("uri")]
            if valid_auths:
                # Store as custom extension for LOD-aware clients
                entry["seeAlso"] = [
                    {
                        "id": auth["uri"],
                        "type": "Dataset",
                        "label": self._create_language_map(
                            auth.get("source", "Authority Record")
                        ),
                        "format": "application/ld+json"
                    }
                    for auth in valid_auths
                ]

        return entry

    # ========================================================================
    # SEE ALSO AND HOMEPAGE
    # ========================================================================

    def _build_see_also(
        self,
        obj: CollectionObject,
        org_slug: str
    ) -> List[Dict[str, Any]]:
        """
        Build seeAlso references to related LOD resources.

        Links to:
        - JSON-LD export of the object
        - Schema.org representation
        """
        uri = self._object_uri(obj, org_slug)

        see_also = [
            # JSON-LD export
            {
                "id": f"{uri}.jsonld",
                "type": "Dataset",
                "label": self._create_language_map("JSON-LD (Schema.org)"),
                "format": "application/ld+json",
                "profile": "https://schema.org/"
            },
            # The object's own address
            {
                "id": uri,
                "type": "Dataset",
                "label": self._create_language_map("Linked Data URI"),
                "format": "application/ld+json"
            }
        ]

        return see_also

    def _build_homepage(
        self,
        obj: CollectionObject,
        org_slug: str
    ) -> List[Dict[str, Any]]:
        """Build homepage references to human-readable pages."""
        return [
            {
                "id": public_object_page(org_slug, obj.object_id),
                "type": "Text",
                "label": self._create_language_map("View in Collection"),
                "format": "text/html",
                "language": ["en"]
            }
        ]

    def _build_provider(
        self,
        organization: Organization,
        org_slug: str
    ) -> Dict[str, Any]:
        """Build provider (organization) as LOD resource."""
        provider = {
            "id": organization_uri(org_slug),
            "type": "Agent",
            "label": self._create_language_map(organization.name or org_slug),
        }

        # Add homepage if organization has website
        website = getattr(organization, 'website', None)
        if website:
            provider["homepage"] = [{
                "id": website,
                "type": "Text",
                "format": "text/html"
            }]

        # Add logo if available
        logo = getattr(organization, 'logo_url', None)
        if logo:
            provider["logo"] = [{
                "id": logo,
                "type": "Image",
                "format": "image/png"
            }]

        return provider

    # ========================================================================
    # CANVAS CREATION
    # ========================================================================

    def _image_server_on(self) -> bool:
        return bool(self.image_service and self.image_service.is_available())

    def _public_source(self, media: Media):
        """The rendition the public Image API serves, when an image server
        is configured; None otherwise or when the image has no rendition."""
        if not self._image_server_on():
            return None
        from app.services.iiif_public_image import public_iiif_source

        return public_iiif_source(media)

    def _public_service_id(self, media: Media) -> str:
        from app.services.iiif_public_image import public_service_id

        return public_service_id(media)

    def _static_renditions(self, media: Media) -> list:
        """The stored files the Image API serves when there is no image server."""
        from app.services.iiif_public_image import static_renditions

        return static_renditions(media)

    def _create_canvas(
        self,
        media: Media,
        sequence: int,
        caption: Optional[str],
        obj: CollectionObject,
        org_slug: str,
    ) -> Dict[str, Any]:
        """
        Create a IIIF Canvas for a media item.

        Canvas includes:
        - Stable URI as @id
        - Image annotation with IIIF Image service
        - Link back to parent object via partOf
        """
        canvas_id = self._get_stable_canvas_uri(media, obj, org_slug)

        # These manifests are anonymous. Images come through the public Image
        # API, which serves renditions only, so the canvas uses the
        # rendition's coordinate space. An image with no rendition keeps its
        # canvas (canvas numbers must match get_canvas) but paints nothing.
        image_body = self._create_image_body(media)
        if image_body is not None:
            width, height = self._canvas_size(media)
            painting = [{
                "id": f"{canvas_id}#annotation",
                "type": "Annotation",
                "motivation": "painting",
                "body": image_body,
                "target": canvas_id,
            }]
        else:
            width, height = media.width or 1000, media.height or 1000
            painting = []

        canvas = {
            "id": canvas_id,
            "type": "Canvas",
            "label": self._create_language_map(
                caption or media.title or f"Image {sequence}"
            ),
            "width": width,
            "height": height,
            "items": [
                {
                    # Part of this document, so its address is inside it.
                    "id": f"{canvas_id}#page",
                    "type": "AnnotationPage",
                    "items": painting,
                }
            ],
        }

        # Add thumbnail
        thumb = self._create_thumbnail(media)
        if thumb:
            canvas["thumbnail"] = [thumb]

        # Add metadata about the media itself
        canvas["metadata"] = self._build_media_metadata(media)

        # Link back to parent object
        canvas["partOf"] = [{
            "id": self._get_stable_manifest_uri(obj, org_slug),
            "type": "Manifest"
        }]

        # Add seeAlso to media's own LOD representation
        canvas["seeAlso"] = [{
            "id": self._get_stable_media_uri(media, org_slug),
            "type": "Dataset",
            "format": "application/ld+json"
        }]

        return canvas

    def _canvas_size(self, media: Media) -> tuple[int, int]:
        """The pixel size of the rendition the canvas shows."""
        source = self._public_source(media) or self._static_renditions(media)[-1]
        return source.width, source.height

    def _create_image_body(self, media: Media) -> Optional[Dict[str, Any]]:
        """The image a canvas shows, or None when it has no public rendition.

        Never the image server's own identifier: it resolves to the master.
        """
        from app.services.iiif_public_image import image_body, static_image_body

        if self._image_server_on():
            source = self._public_source(media)
            return image_body(self._public_service_id(media), source) if source else None
        renditions = self._static_renditions(media)
        return static_image_body(self._public_service_id(media), renditions) if renditions else None

    def _build_media_metadata(self, media: Media) -> List[Dict[str, Any]]:
        """Build metadata for a media item."""
        metadata = []

        if media.title:
            metadata.append(self._metadata_entry("Title", media.title))

        if media.description:
            metadata.append(self._metadata_entry("Description", media.description))

        if media.filename:
            metadata.append(self._metadata_entry("Filename", media.filename))

        if media.width and media.height:
            metadata.append(self._metadata_entry(
                "Image Size", f"{media.width} x {media.height} pixels"
            ))

        if media.file_size:
            size_mb = media.file_size / (1024 * 1024)
            metadata.append(self._metadata_entry(
                "File Size", f"{size_mb:.2f} MB"
            ))

        # Photography date if available
        photo_date = getattr(media, 'date_taken', None)
        if photo_date:
            metadata.append(self._metadata_entry("Date Taken", str(photo_date)))

        # Photographer/Creator
        photographer = getattr(media, 'photographer', None)
        if photographer:
            metadata.append(self._metadata_entry("Photographer", photographer))

        return metadata

    def _create_thumbnail(self, media: Media) -> Optional[Dict[str, Any]]:
        """Create a thumbnail object (None when there is no public source)."""
        from app.services.iiif_public_image import static_thumbnail, thumbnail

        if self._image_server_on():
            source = self._public_source(media)
            return thumbnail(self._public_service_id(media), source) if source else None
        renditions = self._static_renditions(media)
        return static_thumbnail(self._public_service_id(media), renditions) if renditions else None

    # ========================================================================
    # HELPER METHODS
    # ========================================================================

    @staticmethod
    def _get_display_title(obj: CollectionObject) -> str:
        """Get the preferred display title from the object's title_links."""
        if obj.title_links:
            preferred = next((t for t in obj.title_links if t.is_preferred), None)
            if preferred:
                return preferred.title or "Untitled"
            if obj.title_links:
                return obj.title_links[0].title or "Untitled"
        return obj.object_name or "Untitled"

    @staticmethod
    def _get_primary_media(
        media_items: List[CollectionObjectMedia]
    ) -> Optional[CollectionObjectMedia]:
        """Get the primary media item."""
        return next(
            (m for m in media_items if m.is_primary and m.media),
            media_items[0] if media_items else None
        )

    @staticmethod
    def _create_language_map(text: str, lang: str = "en") -> Dict[str, List[str]]:
        """Create a IIIF language map from a string."""
        return {lang: [text]}

    def _format_dimensions(self, obj: CollectionObject) -> Optional[str]:
        """Format dimensions from measurements field."""
        measurements = getattr(obj, 'measurements', None)
        if not measurements:
            return None

        if isinstance(measurements, list):
            # Handle array of measurements
            parts = []
            for m in measurements:
                if isinstance(m, dict):
                    dim_type = m.get('type', '')
                    value = m.get('value')
                    unit = m.get('unit', 'cm')
                    if value:
                        parts.append(f"{dim_type}: {value} {unit}")
            return "; ".join(parts) if parts else None

        if isinstance(measurements, dict):
            parts = []
            unit = measurements.get('unit', 'cm')
            for key in ['height', 'width', 'depth', 'diameter', 'weight']:
                value = measurements.get(key)
                if value:
                    parts.append(f"{key}: {value} {unit}")
            return ", ".join(parts) if parts else None

        return None

    def _format_inscriptions(self, inscription_links) -> Optional[str]:
        """Format inscription_links as text."""
        if not inscription_links:
            return None

        parts = []
        for insc in inscription_links:
            text = insc.content
            if text:
                insc_type = insc.inscription_type or ''
                location = insc.location_on_object or ''

                display = text
                if insc_type:
                    display = f"[{insc_type}] {display}"
                if location:
                    display = f"{display} ({location})"

                parts.append(display)

        return "; ".join(parts) if parts else None

    def _extract_type_authority(self, obj: CollectionObject) -> List[Dict[str, str]]:
        """Extract authority URIs for object type."""
        # Object type might have AAT reference
        # This would typically come from a vocabulary lookup
        return []

    def _extract_classification_authorities(
        self,
        classifications: List[Dict]
    ) -> List[Dict[str, str]]:
        """Extract authority URIs from classifications."""
        authorities = []
        for c in classifications:
            if c.get("authorities"):
                authorities.extend(c["authorities"])
            elif c.get("aat_id"):
                authorities.append({
                    "uri": f"http://vocab.getty.edu/aat/{c['aat_id']}",
                    "source": "AAT"
                })
        return authorities

    def _get_rights_uri(self, copyright_status: str) -> str:
        """Get a rights URI from copyright status."""
        rights_map = {
            'public_domain': 'https://creativecommons.org/publicdomain/mark/1.0/',
            'cc0': 'https://creativecommons.org/publicdomain/zero/1.0/',
            'cc_by': 'https://creativecommons.org/licenses/by/4.0/',
            'cc_by_sa': 'https://creativecommons.org/licenses/by-sa/4.0/',
            'cc_by_nc': 'https://creativecommons.org/licenses/by-nc/4.0/',
            'cc_by_nc_sa': 'https://creativecommons.org/licenses/by-nc-sa/4.0/',
            'cc_by_nc_nd': 'https://creativecommons.org/licenses/by-nc-nd/4.0/',
            'in_copyright': 'https://rightsstatements.org/vocab/InC/1.0/',
            'rights_reserved': 'https://rightsstatements.org/vocab/InC/1.0/',
            'copyright_undetermined': 'https://rightsstatements.org/vocab/UND/1.0/',
            'orphan_work': 'https://rightsstatements.org/vocab/InC-OW-EU/1.0/',
            'no_known_copyright': 'https://rightsstatements.org/vocab/NKC/1.0/',
        }
        return rights_map.get(copyright_status, 'https://rightsstatements.org/vocab/CNE/1.0/')


def get_iiif_lod_service() -> IIIFLODService:
    """An IIIF LOD service."""
    return IIIFLODService()
