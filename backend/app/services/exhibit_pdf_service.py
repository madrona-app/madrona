"""
Exhibit PDF Export Service

The PDFs of an exhibition's execution pack: task checklist, shipment summary
and object list.
"""
import io
from datetime import datetime
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

_CELL = ParagraphStyle("Cell", parent=getSampleStyleSheet()["Normal"], fontSize=8, leading=10)


def table_cell(*lines: str | None) -> Paragraph:
    """Text for a table: it wraps, and a < in a title is a character."""
    text = "\n".join(line for line in lines if line) or "-"
    return Paragraph(escape(text).replace("\n", "<br/>"), _CELL)


# ============================================================================
# EXECUTION PACK - Checklist PDF Generator
# ============================================================================

class ChecklistPDFGenerator:
    """Generate checklist PDF grouped by phase with status and due dates."""

    DISCLAIMER = (
        "Note: This checklist reflects planning status as of the export date. "
        "Task status and due dates are subject to change."
    )

    def __init__(
        self,
        exhibition: dict[str, Any],
        items: list[dict[str, Any]],
        phase_filter: str | None = None,
    ):
        self.exhibition = exhibition
        self.items = items
        self.phase_filter = phase_filter

    def generate(self) -> bytes:
        """Generate the checklist PDF and return as bytes."""
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4)
        styles = getSampleStyleSheet()
        story = []

        # Title
        title_style = ParagraphStyle(
            "Title",
            parent=styles["Title"],
            fontSize=16,
            spaceAfter=10,
            textColor=colors.Color(0.12, 0.23, 0.18),  # Forest green
        )
        story.append(
            Paragraph(
                f"Exhibition Checklist<br/>{escape(self.exhibition.get('title') or 'Exhibition')}",
                title_style,
            )
        )

        # Metadata
        info_style = ParagraphStyle(
            "Info",
            parent=styles["Normal"],
            fontSize=9,
            spaceAfter=5,
            textColor=colors.gray,
        )
        filter_text = f"Phase: {self.phase_filter.replace('_', ' ').title()}" if self.phase_filter else "All Phases"
        story.append(
            Paragraph(
                f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')} | {filter_text} | Total items: {len(self.items)}",
                info_style,
            )
        )

        # Disclaimer
        disclaimer_style = ParagraphStyle(
            "Disclaimer",
            parent=styles["Normal"],
            fontSize=8,
            spaceAfter=15,
            textColor=colors.gray,
            fontStyle="italic",
        )
        story.append(Paragraph(f"<i>{self.DISCLAIMER}</i>", disclaimer_style))

        story.append(Spacer(1, 10))

        if not self.items:
            story.append(Paragraph("No checklist items found.", styles["Normal"]))
            doc.build(story)
            buffer.seek(0)
            return buffer.getvalue()

        # Group items by phase
        phases: dict[str, list[dict]] = {}
        for item in self.items:
            phase = item["phase"]
            if phase not in phases:
                phases[phase] = []
            phases[phase].append(item)

        # Phase order
        phase_order = ["planning", "pre_install", "install", "open", "close", "deinstall", "travel"]

        for phase in phase_order:
            if phase not in phases:
                continue

            phase_items = phases[phase]
            phase_label = phase_items[0]["phase_label"] if phase_items else phase.replace("_", " ").title()

            # Phase header
            story.append(Paragraph(phase_label, styles["Heading2"]))
            story.append(Spacer(1, 5))

            # Table for this phase
            table_data = [["Task", "Status", "Due Date", "Assigned"]]
            for item in phase_items:
                table_data.append([
                    table_cell(item["title"]),
                    item["status_label"],
                    item["due_date"] if item["due_date"] else "-",
                    table_cell(item["assigned_user_name"] or item["responsible_role"]),
                ])

            table = Table(table_data, colWidths=[250, 70, 80, 100])
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.12, 0.23, 0.18)),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 9),
                ("FONTSIZE", (0, 1), (-1, -1), 8),
                ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.Color(0.85, 0.82, 0.78)),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.Color(0.96, 0.95, 0.92)]),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
            ]))
            story.append(table)
            story.append(Spacer(1, 15))

        doc.build(story)
        buffer.seek(0)
        return buffer.getvalue()


# ============================================================================
# EXECUTION PACK - Shipment Summary PDF Generator
# ============================================================================

class ShipmentSummaryPDFGenerator:
    """Generate shipment summary PDF grouped by direction."""

    DISCLAIMER = (
        "Note: Tracking information reflects status at export time. "
        "Verify with carriers for real-time updates."
    )

    def __init__(
        self,
        exhibition: dict[str, Any],
        shipments: list[dict[str, Any]],
    ):
        self.exhibition = exhibition
        self.shipments = shipments

    def generate(self) -> bytes:
        """Generate the shipment summary PDF and return as bytes."""
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4)
        styles = getSampleStyleSheet()
        story = []

        # Title
        title_style = ParagraphStyle(
            "Title",
            parent=styles["Title"],
            fontSize=16,
            spaceAfter=10,
            textColor=colors.Color(0.12, 0.23, 0.18),
        )
        story.append(
            Paragraph(
                f"Shipment Summary<br/>{escape(self.exhibition.get('title') or 'Exhibition')}",
                title_style,
            )
        )

        # Metadata
        info_style = ParagraphStyle(
            "Info",
            parent=styles["Normal"],
            fontSize=9,
            spaceAfter=5,
            textColor=colors.gray,
        )
        story.append(
            Paragraph(
                f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')} | Total shipments: {len(self.shipments)}",
                info_style,
            )
        )

        # Disclaimer
        disclaimer_style = ParagraphStyle(
            "Disclaimer",
            parent=styles["Normal"],
            fontSize=8,
            spaceAfter=15,
            textColor=colors.gray,
        )
        story.append(Paragraph(f"<i>{self.DISCLAIMER}</i>", disclaimer_style))

        story.append(Spacer(1, 10))

        if not self.shipments:
            story.append(Paragraph("No shipments found.", styles["Normal"]))
            doc.build(story)
            buffer.seek(0)
            return buffer.getvalue()

        # Group by direction. It is optional, and a shipment without one
        # still belongs in the summary.
        for direction, direction_label in (("inbound", "Inbound"), ("outbound", "Outbound"), ("", "Direction not set")):
            shipment_list = [s for s in self.shipments if s["direction"] == direction]
            if not shipment_list:
                continue

            story.append(Paragraph(direction_label, styles["Heading2"]))
            story.append(Spacer(1, 5))

            # Table
            table_data = [["#", "Carrier", "Tracking #", "Ship Date", "Expected", "Actual", "Status"]]
            for s in shipment_list:
                table_data.append([
                    table_cell(s["shipment_number"]),
                    table_cell(s["carrier"]),
                    table_cell(s["tracking_number"]),
                    s["ship_date"] or "-",
                    s["expected_arrival"] or "-",
                    s["actual_arrival"] or "-",
                    s["status_label"],
                ])

            table = Table(table_data, colWidths=[74, 84, 100, 56, 56, 52, 58])
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.12, 0.23, 0.18)),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 8),
                ("FONTSIZE", (0, 1), (-1, -1), 8),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.Color(0.85, 0.82, 0.78)),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.Color(0.96, 0.95, 0.92)]),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
            ]))
            story.append(table)
            story.append(Spacer(1, 15))

        doc.build(story)
        buffer.seek(0)
        return buffer.getvalue()


# ============================================================================
# EXECUTION PACK - Object List PDF Generator
# ============================================================================

class ObjectListPDFGenerator:
    """Generate object list PDF in landscape format."""

    DISCLAIMER = (
        "Note: Placement status reflects planning decisions. "
        "Draft/proposed placements are not final installation positions."
    )

    def __init__(
        self,
        exhibition: dict[str, Any],
        objects: list[dict[str, Any]],
    ):
        self.exhibition = exhibition
        self.objects = objects

    def generate(self) -> bytes:
        """Generate the object list PDF and return as bytes."""
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=landscape(A4))
        styles = getSampleStyleSheet()
        story = []

        # Title
        title_style = ParagraphStyle(
            "Title",
            parent=styles["Title"],
            fontSize=16,
            spaceAfter=10,
            textColor=colors.Color(0.12, 0.23, 0.18),
        )
        story.append(
            Paragraph(
                f"Object List<br/>{escape(self.exhibition.get('title') or 'Exhibition')}",
                title_style,
            )
        )

        # Metadata
        info_style = ParagraphStyle(
            "Info",
            parent=styles["Normal"],
            fontSize=9,
            spaceAfter=5,
            textColor=colors.gray,
        )
        story.append(
            Paragraph(
                f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')} | Total objects: {len(self.objects)}",
                info_style,
            )
        )

        placed = any(obj["placement_status"] for obj in self.objects)
        if placed:
            disclaimer_style = ParagraphStyle(
                "Disclaimer",
                parent=styles["Normal"],
                fontSize=8,
                spaceAfter=15,
                textColor=colors.gray,
            )
            story.append(Paragraph(f"<i>{self.DISCLAIMER}</i>", disclaimer_style))

        story.append(Spacer(1, 10))

        if not self.objects:
            story.append(Paragraph("No objects have been added to this exhibition yet.", styles["Normal"]))
            doc.build(story)
            buffer.seek(0)
            return buffer.getvalue()

        table_data = [["Object #", "Title / Artist", "Lender", "Packing Notes", "Status"]]
        for obj in self.objects:
            placement = obj["placement_status_label"]
            table_data.append([
                table_cell(obj["object_number"]),
                table_cell(obj["display_title"], obj["display_artist"]),
                table_cell(obj["lender_name"]),
                table_cell(obj["packing_notes"]),
                table_cell(obj["status_label"], f"Placement: {placement}" if placement else ""),
            ])

        table = Table(table_data, colWidths=[90, 200, 120, 170, 100], repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.12, 0.23, 0.18)),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 9),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.Color(0.85, 0.82, 0.78)),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.Color(0.96, 0.95, 0.92)]),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(table)

        doc.build(story)
        buffer.seek(0)
        return buffer.getvalue()
