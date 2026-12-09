"""Lead sheet parsing, E.164 Indian phone normalization, and validation."""

import csv
import io
import re
from typing import Any, Dict, List, Optional, Set, Tuple

import pandas as pd
import phonenumbers
from email_validator import EmailNotValidError, validate_email
from pypdf import PdfReader

CANONICAL_FIELDS = ("name", "phone", "email", "company", "position", "location", "summary")

HEADER_ALIASES: Dict[str, str] = {
    # name
    "name": "name",
    "full name": "name",
    "fullname": "name",
    "contact name": "name",
    "lead name": "name",
    "person": "name",
    "candidate": "name",
    # phone
    "phone": "phone",
    "phone number": "phone",
    "phonenumber": "phone",
    "mobile": "phone",
    "mobile number": "phone",
    "contact": "phone",
    "contact number": "phone",
    "number": "phone",
    "tel": "phone",
    "telephone": "phone",
    "whatsapp": "phone",
    # email
    "email": "email",
    "email id": "email",
    "email address": "email",
    "e-mail": "email",
    "mail": "email",
    # company
    "company": "company",
    "company name": "company",
    "organization": "company",
    "organisation": "company",
    "firm": "company",
    "employer": "company",
    "account": "company",
    # position
    "position": "position",
    "role": "position",
    "title": "position",
    "job title": "position",
    "designation": "position",
    # location
    "location": "location",
    "city": "location",
    "place": "location",
    "region": "location",
    "state": "location",
    "address": "location",
    # summary
    "summary": "summary",
    "notes": "summary",
    "note": "summary",
    "context": "summary",
    "description": "summary",
    "remarks": "summary",
    "comment": "summary",
}

EMPTY_TOKENS = {"", "na", "n/a", "none", "null", "nil", "nan", "-", "--", "—"}


def clean_cell(val: Any) -> str:
    """Normalize blank/placeholder cell values to empty string."""
    if val is None:
        return ""
    s = str(val).strip()
    if s.lower() in EMPTY_TOKENS:
        return ""
    return s


def normalize_indian_phone(raw: Any) -> Optional[str]:
    """Normalize a phone string to E.164 format (+91XXXXXXXXXX for Indian numbers).

    Returns None if the number cannot be parsed into a valid phone number.
    """
    text = clean_cell(raw)
    if not text:
        return None
    # Strip spaces/dashes/parens; keep leading +
    digits_only = re.sub(r"[^\d+]", "", text)
    if not digits_only:
        return None
    # Handle 0-prefixed 11-digit Indian numbers (e.g. 09876543210) or bare 10-digit
    if digits_only.startswith("0") and len(digits_only) == 11:
        digits_only = digits_only[1:]
    if not digits_only.startswith("+"):
        if len(digits_only) == 12 and digits_only.startswith("91"):
            digits_only = "+" + digits_only
    try:
        parsed = phonenumbers.parse(digits_only, "IN")
        if not phonenumbers.is_possible_number(parsed) or not phonenumbers.is_valid_number(parsed):
            return None
        return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException:
        return None


def map_headers(headers: List[str]) -> Dict[str, str]:
    """Map raw column headers to canonical lead fields or keep original name for extra."""
    mapping: Dict[str, str] = {}
    used_targets: Set[str] = set()
    for raw in headers:
        norm = re.sub(r"[_\-]+", " ", str(raw).strip().lower())
        norm = re.sub(r"\s+", " ", norm)
        target = HEADER_ALIASES.get(norm)
        if target and target not in used_targets:
            mapping[raw] = target
            used_targets.add(target)
        else:
            mapping[raw] = str(raw).strip()
    return mapping


def _rows_from_dataframe(df: pd.DataFrame) -> List[Dict[str, Any]]:
    """Convert a pandas DataFrame into mapped lead dicts."""
    df = df.dropna(how="all")
    if df.empty:
        return []
    raw_headers = [str(c).strip() for c in df.columns]
    header_map = map_headers(raw_headers)

    rows: List[Dict[str, Any]] = []
    for _, series in df.iterrows():
        item: Dict[str, Any] = {k: "" for k in CANONICAL_FIELDS}
        extra: Dict[str, Any] = {}
        for orig_col in df.columns:
            key = header_map[str(orig_col).strip()]
            val = clean_cell(series[orig_col])
            if key in CANONICAL_FIELDS:
                item[key] = val
            elif val:
                extra[key] = val
        item["extra"] = extra
        rows.append(item)
    return rows


def parse_csv_bytes(data: bytes) -> List[Dict[str, Any]]:
    """Parse CSV bytes with UTF-8/latin-1 fallback."""
    text = None
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("Unable to decode CSV file")
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    return _rows_from_dataframe(df)


def parse_xlsx_bytes(data: bytes) -> List[Dict[str, Any]]:
    """Parse Excel (.xlsx/.xls) bytes."""
    df = pd.read_excel(io.BytesIO(data), dtype=str, keep_default_na=False)
    return _rows_from_dataframe(df)


def parse_pasted_text(text: str) -> List[Dict[str, Any]]:
    """Parse pasted spreadsheet text (TSV from Excel/Google Sheets or CSV)."""
    stripped = text.strip()
    if not stripped:
        return []
    first_line = stripped.splitlines()[0]
    delimiter = "\t" if "\t" in first_line else ","
    reader = csv.reader(io.StringIO(stripped), delimiter=delimiter)
    all_rows = [r for r in reader if any(clean_cell(c) for c in r)]
    if not all_rows:
        return []

    # Check whether the first row looks like a header or raw data
    first_lower = {c.strip().lower() for c in all_rows[0]}
    has_header = any(h in HEADER_ALIASES for h in first_lower)
    if has_header and len(all_rows) >= 1:
        headers = [c.strip() or f"col_{i}" for i, c in enumerate(all_rows[0])]
        data_rows = all_rows[1:]
    else:
        # Default positional order: name, phone, email, company, position, location, summary
        headers = list(CANONICAL_FIELDS[: len(all_rows[0])])
        if len(all_rows[0]) > len(CANONICAL_FIELDS):
            headers += [f"extra_{i}" for i in range(len(all_rows[0]) - len(CANONICAL_FIELDS))]
        data_rows = all_rows

    width = len(headers)
    padded = [r[:width] + [""] * max(0, width - len(r)) for r in data_rows]
    df = pd.DataFrame(padded, columns=headers)
    return _rows_from_dataframe(df)


def parse_pdf_bytes(data: bytes) -> List[Dict[str, Any]]:
    """Extract lead rows from text-based PDFs (delimited tables or line-by-line contacts)."""
    reader = PdfReader(io.BytesIO(data))
    lines: List[str] = []
    for page in reader.pages:
        page_text = page.extract_text() or ""
        for line in page_text.splitlines():
            s = line.strip()
            if s:
                lines.append(s)
    if not lines:
        return []

    # Try delimited table first (pipes, tabs, or multi-space columns)
    pipe_or_tab = [ln for ln in lines if "|" in ln or "\t" in ln or "," in ln]
    if len(pipe_or_tab) >= 2:
        normalized_lines = []
        for ln in pipe_or_tab:
            if "|" in ln:
                parts = [p.strip() for p in ln.strip("|").split("|")]
                normalized_lines.append("\t".join(parts))
            else:
                normalized_lines.append(ln)
        parsed = parse_pasted_text("\n".join(normalized_lines))
        if parsed:
            return parsed

    # Fallback: extract lines containing phone numbers + optional email/name
    phone_re = re.compile(r"(\+?\d[\d\s\-().]{8,16}\d)")
    email_re = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
    rows: List[Dict[str, Any]] = []
    for ln in lines:
        pm = phone_re.search(ln)
        if not pm:
            continue
        raw_phone = pm.group(1)
        em = email_re.search(ln)
        email = em.group(0) if em else ""
        remainder = ln.replace(raw_phone, "").replace(email, "")
        parts = [p.strip(" ,|-") for p in re.split(r"[|,;\t]+", remainder) if p.strip(" ,|-")]
        rows.append(
            {
                "name": parts[0] if len(parts) > 0 else "",
                "phone": raw_phone,
                "email": email,
                "company": parts[1] if len(parts) > 1 else "",
                "position": parts[2] if len(parts) > 2 else "",
                "location": parts[3] if len(parts) > 3 else "",
                "summary": parts[4] if len(parts) > 4 else "",
                "extra": {},
            }
        )
    return rows


def validate_lead_rows(
    rows: List[Dict[str, Any]],
    dnc_numbers: Set[str],
    existing_numbers: Set[str],
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Normalize and validate parsed rows, flagging errors, duplicates, and DNC hits."""
    seen_in_batch: Set[str] = set()
    validated: List[Dict[str, Any]] = []
    counts = {
        "total": len(rows),
        "valid": 0,
        "invalid": 0,
        "duplicates": 0,
        "do_not_call": 0,
    }

    for idx, row in enumerate(rows):
        name = clean_cell(row.get("name"))
        raw_phone = clean_cell(row.get("phone"))
        norm_phone = normalize_indian_phone(raw_phone)
        email = clean_cell(row.get("email"))
        company = clean_cell(row.get("company"))
        position = clean_cell(row.get("position"))
        location = clean_cell(row.get("location"))
        summary = clean_cell(row.get("summary"))
        extra = row.get("extra") if isinstance(row.get("extra"), dict) else {}

        errors: List[str] = []
        warnings: List[str] = []
        is_duplicate = False
        is_dnc = False

        if not name:
            errors.append("Missing name")
        if not raw_phone:
            errors.append("Missing phone number")
        elif not norm_phone:
            errors.append("Invalid phone number (expected Indian 10-digit or E.164)")

        if email:
            try:
                email = validate_email(email, check_deliverability=False).normalized
            except EmailNotValidError:
                errors.append("Invalid email format")

        if norm_phone:
            if norm_phone in dnc_numbers:
                is_dnc = True
                errors.append("Number is on Do Not Call list")
                counts["do_not_call"] += 1
            if norm_phone in seen_in_batch:
                is_duplicate = True
                errors.append("Duplicate phone in this sheet")
                counts["duplicates"] += 1
            else:
                seen_in_batch.add(norm_phone)
                if norm_phone in existing_numbers:
                    is_duplicate = True
                    warnings.append("Phone already exists in previous batches")

        if not company and not summary:
            warnings.append("Thin lead data (missing company and summary)")

        valid = len(errors) == 0
        if valid:
            counts["valid"] += 1
        else:
            counts["invalid"] += 1

        validated.append(
            {
                "row_index": idx,
                "name": name,
                "phone": norm_phone or raw_phone,
                "raw_phone": raw_phone,
                "email": email,
                "company": company,
                "position": position,
                "location": location,
                "summary": summary,
                "extra": extra,
                "valid": valid,
                "is_duplicate": is_duplicate,
                "is_dnc": is_dnc,
                "errors": errors,
                "warnings": warnings,
                "skip": not valid,
            }
        )

    return validated, counts

