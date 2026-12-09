"""Tests for lead parsing, E.164 normalization, DNC/duplicate flagging, and CSV/PDF export."""

from app.services.exporter import generate_csv_bytes, generate_pdf_bytes
from app.services.lead_parser import (
    normalize_indian_phone,
    parse_csv_bytes,
    parse_pasted_text,
    validate_lead_rows,
)


def test_normalize_indian_phone():
    assert normalize_indian_phone("9876543210") == "+919876543210"
    assert normalize_indian_phone("09876543210") == "+919876543210"
    assert normalize_indian_phone("+91 98765-43210") == "+919876543210"
    assert normalize_indian_phone("12345") is None


def test_parse_pasted_tsv_and_extra_columns():
    tsv = (
        "Name\tMobile\tEmail\tCompany\tRole\tCity\tSummary\tLinkedIn\n"
        "Aarav Mehta\t9876543210\taarav@acme.in\tAcme\tHR Head\tMumbai\tHiring engineers\thttps://li/aarav\n"
    )
    rows = parse_pasted_text(tsv)
    assert len(rows) == 1
    assert rows[0]["name"] == "Aarav Mehta"
    assert rows[0]["position"] == "HR Head"
    assert rows[0]["location"] == "Mumbai"
    assert rows[0]["extra"] == {"LinkedIn": "https://li/aarav"}


def test_validate_flags_missing_duplicates_and_dnc():
    csv_data = (
        b"name,phone,email,company\n"
        b"Priya Sharma,9876543210,priya@one.in,One Corp\n"
        b"Priya Dup,9876543210,priya@two.in,Two Corp\n"
        b"Blocked Person,9988776655,bad@dnc.in,DNC Corp\n"
        b",invalid-num,bad-email,No Name\n"
    )
    rows = parse_csv_bytes(csv_data)
    validated, counts = validate_lead_rows(
        rows,
        dnc_numbers={"+919988776655"},
        existing_numbers=set(),
    )
    assert counts["total"] == 4
    assert counts["valid"] == 1
    assert counts["duplicates"] == 1
    assert counts["do_not_call"] == 1
    assert validated[0]["valid"] is True
    assert validated[1]["is_duplicate"] is True
    assert validated[2]["is_dnc"] is True
    assert validated[3]["valid"] is False


def test_export_csv_and_pdf():
    headers = ["Name", "Phone", "Status"]
    rows = [["Aarav", "+919876543210", "Interested"]]
    csv_bytes = generate_csv_bytes(headers, rows)
    pdf_bytes = generate_pdf_bytes("Zodiac Leads", headers, rows)
    assert b"Aarav,+919876543210,Interested" in csv_bytes
    assert pdf_bytes.startswith(b"%PDF")

