"""The library's reports as files: CSV, Excel and PDF, every row and column.

The shared exporter (services/report_export.py) shortens what it writes: a
PDF to 500 rows and 8 columns, a workbook to 10,000 rows. A library's report
has every row up to services/library_reports.MAX_ROWS, so these write their
own:

- **CSV**: UTF-8 with a byte-order mark, for spreadsheets; the header even
  when there are no rows; a cell a spreadsheet would take for a formula
  escaped (services/library_csv.py).
- **Excel**: the table on its own sheet, its header bold, frozen and
  filtered, and a second sheet saying what it is.
- **PDF**: landscape, the title, what the table is and the note, then the
  table across as many pages as it takes, its header on each; cells wrap;
  numbers right-aligned; the library, title and page on every page.

The accessible web page comes from services/report_accessible.py, which
keeps every row.
"""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from app.services import library_csv
from app.services.library_reports import Report


def _text(value) -> str:
    return "" if value is None else str(value)


def to_csv(report: Report) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([c["label"] for c in report.columns])
    for row in report.rows:
        writer.writerow([library_csv.escape(_text(row.get(c["field"]))) for c in report.columns])
    return (library_csv.BOM + buffer.getvalue()).encode("utf-8")


def to_xlsx(report: Report, library: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = "Report"
    sheet.append([c["label"] for c in report.columns])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    widths = [len(c["label"]) for c in report.columns]
    for row in report.rows:
        values = []
        for i, c in enumerate(report.columns):
            value = row.get(c["field"])
            if isinstance(value, str):
                # A cell a spreadsheet would take for a formula stays text.
                value = library_csv.escape(value)
            values.append(value)
            widths[i] = max(widths[i], len(_text(value)))
        sheet.append(values)
    for i, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 8), 60)
    sheet.freeze_panes = "A2"
    if report.columns:
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(report.columns))}{len(report.rows) + 1}"
    about = book.create_sheet("About")
    for label, value in (
        ("Library", library), ("Report", report.title), ("What it is", report.subtitle),
        ("Note", report.note or ""), ("Rows", len(report.rows)),
        ("Made", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")),
    ):
        about.append([label, library_csv.escape(value) if isinstance(value, str) else value])
    about.column_dimensions["A"].width = 12
    about.column_dimensions["B"].width = 100
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _numeric(report: Report, field: str) -> bool:
    values = [row.get(field) for row in report.rows if row.get(field) not in (None, "")]
    return bool(values) and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)


def table_data(report: Report) -> list[list[str]]:
    """The table as the PDF lays it out: the header, then every row."""
    return [[c["label"] for c in report.columns]] + [
        [_text(row.get(c["field"])) for c in report.columns] for row in report.rows
    ]


def to_pdf(report: Report, library: str) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    page = landscape(letter)
    margin = 0.5 * inch
    width = page[0] - 2 * margin
    title = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=14, leading=18, spaceAfter=4)
    small = ParagraphStyle("small", fontName="Helvetica", fontSize=9, leading=12, spaceAfter=2)
    note = ParagraphStyle("note", parent=small, textColor=colors.HexColor("#555555"))
    cell = ParagraphStyle("cell", fontName="Helvetica", fontSize=7.5, leading=9.5)
    head = ParagraphStyle("head", parent=cell, fontName="Helvetica-Bold")
    right = ParagraphStyle("right", parent=cell, alignment=2)
    head_right = ParagraphStyle("head_right", parent=head, alignment=2)

    data = table_data(report)
    numeric = [_numeric(report, c["field"]) for c in report.columns]
    # Columns share the width by how much they hold, within limits.
    weights = []
    for i in range(len(report.columns)):
        longest = max((len(row[i]) for row in data[1:51]), default=0)
        weights.append(min(max(len(data[0][i]), longest, 4), 40))
    total = sum(weights) or 1
    col_widths = [width * w / total for w in weights]
    rows = [[Paragraph(escape(text), (head_right if numeric[i] else head) if r == 0 else (right if numeric[i] else cell))
             for i, text in enumerate(row)] for r, row in enumerate(data)]

    made = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#555555"))
        canvas.drawString(margin, 0.3 * inch, f"{library} · {report.title} · made {made}")
        canvas.drawRightString(page[0] - margin, 0.3 * inch, f"Page {doc.page}")
        canvas.restoreState()

    story = [
        Paragraph(escape(f"{library}: {report.title}"), title),
        Paragraph(escape(f"{report.subtitle}. {len(report.rows):,} {'row' if len(report.rows) == 1 else 'rows'}."), small),
    ]
    if report.note:
        story.append(Paragraph(escape(report.note), note))
    story.append(Spacer(1, 8))
    if report.rows:
        table = LongTable(rows, colWidths=col_widths, repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8e4dc")),
            ("LINEBELOW", (0, 0), (-1, 0), 0.75, colors.HexColor("#8a7f6e")),
            ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.HexColor("#d6d0c4")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        story.append(table)
    else:
        story.append(Paragraph("Nothing to report.", small))
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=page, leftMargin=margin, rightMargin=margin, topMargin=margin,
                            bottomMargin=0.6 * inch, title=f"{library}: {report.title}", author=library)
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()
