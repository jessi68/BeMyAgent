"""Reference-quote PDF adapter.

The source PDF is never overwritten. Fillable PDFs use pypdf when installed;
non-fillable visual templates can later use the same field map with a reportlab
overlay backend after coordinates are reviewed from the real template.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from .models import SettlementResult


class PdfBackendUnavailable(RuntimeError):
    """Raised when the optional PDF backend is not installed."""


@dataclass(frozen=True)
class QuoteTemplate:
    source_pdf: Path
    field_map: dict[str, str]
    flatten: bool = False


def quote_values(
    result: SettlementResult,
    *,
    client_name: str = "",
    freelancer_name: str = "",
    quote_number: str = "",
    issue_date: date | None = None,
) -> dict[str, str]:
    """Return stable business values; template-specific names stay in field_map."""
    return {
        "client_name": client_name,
        "freelancer_name": freelancer_name,
        "quote_number": quote_number,
        "issue_date": (issue_date or date.today()).isoformat(),
        "subtotal": str(result.confirmed_subtotal),
        "tax": str(result.tax),
        "total": str(result.confirmed_total),
        "paid": str(result.paid),
        "balance_due": str(result.balance_due),
        "revision_count": str(result.revision_count),
    }


def inspect_reference_pdf(source_pdf: str | Path) -> list[str]:
    """List AcroForm field names, without changing the source file."""
    pypdf = _pypdf()
    reader = pypdf.PdfReader(str(source_pdf))
    return sorted((reader.get_fields() or {}).keys())


def fill_reference_pdf(template: QuoteTemplate, values: dict[str, Any], output_pdf: str | Path) -> Path:
    """Fill a reference form and validate the written fields before returning."""
    pypdf = _pypdf()
    source = Path(template.source_pdf)
    output = Path(output_pdf)
    if source.resolve() == output.resolve():
        raise ValueError("output_pdf must differ from the source PDF")
    reader = pypdf.PdfReader(str(source))
    writer = pypdf.PdfWriter()
    writer.clone_document_from_reader(reader)
    fields = writer.get_fields() or {}
    missing = set(template.field_map.values()) - set(fields)
    if missing:
        raise ValueError(f"template fields not found: {sorted(missing)}")
    mapped = {template.field_map[key]: str(value) for key, value in values.items() if key in template.field_map}
    writer.update_page_form_field_values(None, mapped, auto_regenerate=False, flatten=template.flatten)
    if template.flatten:
        writer.remove_annotations(subtypes="/Widget")
        from pypdf.generic import NameObject
        writer.root_object.pop(NameObject("/AcroForm"), None)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("wb") as stream:
        writer.write(stream)
    _validate_written_pdf(output, mapped, template.flatten)
    return output


def _validate_written_pdf(path: Path, expected: dict[str, str], flattened: bool) -> None:
    pypdf = _pypdf()
    reader = pypdf.PdfReader(str(path))
    if flattened:
        widgets = [a for page in reader.pages for a in (page.get("/Annots") or []) if a.get_object().get("/Subtype") == "/Widget"]
        if widgets or reader.get_fields():
            raise ValueError("flattened PDF still contains form widgets")
        return
    actual = reader.get_fields() or {}
    for name, value in expected.items():
        if str(actual[name].get("/V", "")) != value:
            raise ValueError(f"field validation failed: {name}")


def _pypdf():
    try:
        import pypdf
    except ImportError as exc:
        raise PdfBackendUnavailable("Install pypdf to fill reference PDF forms: python -m pip install pypdf") from exc
    return pypdf

