"""CSV and PDF export helpers for Batch Sheet and Master Leads Sheet."""

import csv
import io
from typing import Any, Dict, List
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def generate_csv_bytes(headers: List[str], rows: List[List[Any]]) -> bytes:
    """Serialize tabular data to UTF-8 CSV bytes."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(["" if v is None else str(v) for v in row])
    return buf.getvalue().encode("utf-8-sig")


def generate_pdf_bytes(title: str, headers: List[str], rows: List[List[Any]]) -> bytes:
    """Render a clean landscape A4 PDF table using ReportLab."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=24,
        rightMargin=24,
        topMargin=24,
        bottomMargin=24,
    )
    styles = getSampleStyleSheet()
    cell_style = styles["BodyText"]
    cell_style.fontSize = 8
    cell_style.leading = 10

    header_style = styles["BodyText"]
    header_style.fontSize = 8.5
    header_style.leading = 10

    elements: List[Any] = [
        Paragraph(f"<b>{escape(title)}</b>", styles["Title"]),
        Spacer(1, 10),
    ]

    table_data: List[List[Any]] = [
        [Paragraph(f"<b>{escape(str(h))}</b>", header_style) for h in headers]
    ]
    for row in rows:
        table_data.append(
            [Paragraph(escape("" if v is None else str(v)), cell_style) for v in row]
        )

    avail_width = landscape(A4)[0] - 48
    col_width = avail_width / max(1, len(headers))
    table = Table(table_data, colWidths=[col_width] * len(headers), repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#18181b")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d4d4d8")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f4f5")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elements.append(table)
    doc.build(elements)
    return buf.getvalue()

