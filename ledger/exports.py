"""Phone-number export pipeline for bulk SMS campaigns.

Architecture:
- ``collect_contacts`` resolves the dataset (owner scoping, date filtering,
  normalization, dedup) — the single source of truth shared by every format.
- ``Exporter`` subclasses implement one output format each (Strategy pattern).
- The registry (``register_exporter`` / ``get_exporter`` / ``available_formats``)
  lets new formats be plugged in without modifying existing code.
"""

import csv
import io
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass

from ledger.jalali import to_en_digits
from ledger.models import Entry

UNKNOWN_NAME = "بی‌نام"


def normalize_phone(raw: str) -> str:
    """Return a canonical ``09xxxxxxxxx`` mobile number, or ``""`` if unusable.

    Accepts Persian/Arabic digits, separators, and ``+98``/``98``/``9`` prefixes;
    rejects anything that cannot receive SMS (e.g. landlines).
    """
    digits = "".join(ch for ch in to_en_digits(raw or "") if ch.isdigit())
    if digits.startswith("0098"):
        digits = digits[4:]
    if digits.startswith("98") and len(digits) == 12:
        digits = "0" + digits[2:]
    elif digits.startswith("9") and len(digits) == 10:
        digits = "0" + digits
    if len(digits) == 11 and digits.startswith("09"):
        return digits
    return ""


@dataclass(frozen=True, slots=True)
class Contact:
    """One exportable phone number with the best name known for it."""

    phone: str
    name: str

    @property
    def display_name(self) -> str:
        return self.name or UNKNOWN_NAME


def collect_contacts(
    owner,
    *,
    date_range: tuple | None = None,
    dedupe: bool = True,
) -> list[Contact]:
    """Gather SMS-ready contacts owned by *owner*.

    *date_range* is an optional ``(start, end)`` pair of gregorian dates.
    With *dedupe* each number appears once, keeping the most recent non-empty
    name seen for it; otherwise every matching entry yields a contact.
    """
    queryset = Entry.objects.filter(owner=owner).exclude(customer_phone="")
    if date_range is not None:
        start, end = date_range
        queryset = queryset.filter(date__gte=start, date__lte=end)

    contacts: list[Contact] = []
    positions: dict[str, int] = {}
    for entry in queryset.order_by("-created_at", "-pk"):
        phone = normalize_phone(entry.customer_phone)
        if not phone:
            continue
        name = (entry.customer_name or "").strip()
        position = positions.get(phone) if dedupe else None
        if position is None:
            positions[phone] = len(contacts)
            contacts.append(Contact(phone, name))
        elif not contacts[position].name and name:
            contacts[position] = Contact(phone, name)
    return contacts


class Exporter(ABC):
    """Strategy interface: turn contacts into a downloadable file payload."""

    key: str = ""
    label: str = ""
    content_type: str = "application/octet-stream"
    extension: str = "bin"
    supports_names: bool = False

    @abstractmethod
    def render(self, contacts: list[Contact], *, include_names: bool = True) -> bytes:
        """Serialize *contacts*; *include_names* controls name output."""

    def filename(self, scope_token: str) -> str:
        return f"kerasteh-phones-{scope_token}.{self.extension}"


_EXPORTERS: dict[str, type[Exporter]] = {}


def register_exporter(cls: type[Exporter]) -> type[Exporter]:
    """Class decorator that adds an exporter to the format registry."""
    _EXPORTERS[cls.key] = cls
    return cls


def get_exporter(key: str) -> Exporter:
    try:
        return _EXPORTERS[key]()
    except KeyError:
        raise ValueError(f"Unknown export format: {key!r}") from None


def available_formats() -> list[dict[str, object]]:
    return [
        {"key": cls.key, "label": cls.label, "supports_names": cls.supports_names}
        for cls in _EXPORTERS.values()
    ]


@register_exporter
class TxtExporter(Exporter):
    """One number per line — the paste-ready format for SMS panels."""

    key = "txt"
    label = "فقط شماره‌ها (txt)"
    content_type = "text/plain; charset=utf-8"
    extension = "txt"

    def render(self, contacts: list[Contact], *, include_names: bool = True) -> bytes:
        return "".join(f"{contact.phone}\n" for contact in contacts).encode("utf-8")


@register_exporter
class CsvExporter(Exporter):
    """UTF-8 with BOM so Excel opens Persian names correctly."""

    key = "csv"
    label = "اکسل / csv"
    content_type = "text/csv; charset=utf-8"
    extension = "csv"
    supports_names = True

    def render(self, contacts: list[Contact], *, include_names: bool = True) -> bytes:
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow(["phone", "name"] if include_names else ["phone"])
        for contact in contacts:
            row = [contact.phone]
            if include_names:
                row.append(contact.display_name)
            writer.writerow(row)
        return buffer.getvalue().encode("utf-8-sig")


@register_exporter
class JsonExporter(Exporter):
    key = "json"
    label = "جیسون (json)"
    content_type = "application/json; charset=utf-8"
    extension = "json"
    supports_names = True

    def render(self, contacts: list[Contact], *, include_names: bool = True) -> bytes:
        if include_names:
            payload = [
                {"phone": contact.phone, "name": contact.display_name}
                for contact in contacts
            ]
        else:
            payload = [{"phone": contact.phone} for contact in contacts]
        return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


@register_exporter
class VcfExporter(Exporter):
    """vCard 3.0 — importable as phone contacts."""

    key = "vcf"
    label = "مخاطبین (vcf)"
    content_type = "text/vcard; charset=utf-8"
    extension = "vcf"
    supports_names = True

    def render(self, contacts: list[Contact], *, include_names: bool = True) -> bytes:
        lines = []
        for contact in contacts:
            display = contact.display_name if include_names else contact.phone
            lines += [
                "BEGIN:VCARD",
                "VERSION:3.0",
                f"FN:{display}",
                f"TEL;TYPE=CELL:{contact.phone}",
                "END:VCARD",
            ]
        return "".join(f"{line}\n" for line in lines).encode("utf-8")
