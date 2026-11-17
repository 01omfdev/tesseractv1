"""P5-12 — deterministic PII detection in outbound artefacts.

Six pattern classes only: email, phone, SSN, UK National Insurance, payment card
(Luhn-checked) and IBAN (mod-97 checked). There is no name detection, no
free-text semantic pass and no model: a person's name is written down as
deferred, not guessed at. ``allow`` is a tuple of exact strings the caller
vouches for; there is no default allowlist.

``scan_artefact`` reads XLSX through openpyxl (cells only, hidden sheets
included), DOCX/PPTX through ``zipfile`` and ``ElementTree`` text nodes, and
CSV/JSON/JSONL/MD/TXT as UTF-8 text. Any other extension is refused by name, so
a format the scanner cannot read never passes silently.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from openpyxl import load_workbook
from pydantic import BaseModel, ConfigDict, Field, field_validator

EXCERPT_LIMIT = 40


class PiiKind(StrEnum):
    EMAIL = "email"
    PHONE = "phone"
    SSN = "ssn"
    NATIONAL_INSURANCE = "national_insurance"
    CARD = "card"
    IBAN = "iban"


class PiiFormatError(ValueError):
    """The artefact extension is not one the scanner can read."""


class PiiFinding(BaseModel):
    """One detected value, frozen with a short excerpt."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: PiiKind
    location: str
    excerpt: str = Field(min_length=1, max_length=EXCERPT_LIMIT)

    @field_validator("location")
    @classmethod
    def _location_is_one_line(cls, value: str) -> str:
        if not value.strip() or "\n" in value or "\r" in value:
            raise ValueError("location must be a non-blank single line")
        return value


class PiiBlocked(Exception):
    """The artefact holds at least one finding the caller did not allow."""

    def __init__(self, path: Path, findings: tuple[PiiFinding, ...]) -> None:
        self.path = path
        self.findings = findings
        listed = ", ".join(f"{finding.kind.value} at {finding.location}" for finding in findings)
        super().__init__(f"{path}: {len(findings)} unallowed PII finding(s): {listed}")


_EMAIL = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?![A-Za-z0-9-])"
)
_IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}(?![A-Za-z0-9])")
_CARD = re.compile(r"(?<![0-9A-Za-z-])(?:\d[ -]?){13,19}(?![\d])")
_SSN = re.compile(r"(?<!\d)(\d{3})-(\d{2})-(\d{4})(?!\d)")
_NATIONAL_INSURANCE = re.compile(
    r"(?<![A-Za-z0-9])"
    r"([A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z])"
    r" ?(\d{2}) ?(\d{2}) ?(\d{2}) ?([A-D])"
    r"(?![A-Za-z0-9])"
)
_PHONE = re.compile(r"(?<![\w+-])\+?\d[\d \-().]{8,18}\d(?![\w-])")
_DATE_SPAN = re.compile(r"\d{4}-\d{2}-\d{2}-\d{2,4}(?:-\d{2})*")
_DOTTED_VERSION = re.compile(r"\d+(?:\.\d+){2,}")
_UUID_TOKEN = re.compile(
    r"(?<![0-9A-Za-z])"
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"(?![0-9A-Za-z])"
)

_NI_FORBIDDEN_PREFIXES = frozenset({"BG", "GB", "NK", "KN", "TN", "NT", "ZZ"})

_PATTERNS: tuple[tuple[PiiKind, re.Pattern[str]], ...] = (
    (PiiKind.EMAIL, _EMAIL),
    (PiiKind.IBAN, _IBAN),
    (PiiKind.CARD, _CARD),
    (PiiKind.SSN, _SSN),
    (PiiKind.NATIONAL_INSURANCE, _NATIONAL_INSURANCE),
    (PiiKind.PHONE, _PHONE),
)


def _luhn(digits: str) -> bool:
    total = 0
    for position, character in enumerate(reversed(digits)):
        value = int(character)
        if position % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _iban_ok(value: str) -> bool:
    compact = value.replace(" ", "").upper()
    if not 15 <= len(compact) <= 34:
        return False
    rearranged = compact[4:] + compact[:4]
    digits = "".join(str(int(character, 36)) for character in rearranged)
    return int(digits) % 97 == 1


def _ssn_ok(value: str) -> bool:
    area = int(value[:3])
    return area != 0 and area != 666 and area < 900


def _national_insurance_ok(value: str) -> bool:
    prefix = re.sub(r"\s", "", value)[:2].upper()
    return prefix not in _NI_FORBIDDEN_PREFIXES


def _phone_ok(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    if not 10 <= len(digits) <= 15:
        return False
    if len(set(digits)) == 1:
        return False
    if not (value.startswith("+") or any(character in value for character in " -().")):
        return False
    if value.count("(") != value.count(")"):
        return False
    if not value.startswith("+") and _DATE_SPAN.fullmatch(value):
        return False
    if _DOTTED_VERSION.fullmatch(value):
        groups = value.split(".")
        if len(groups[0]) == 1 or len(groups[-1]) >= 5:
            return False
    return True


_VALIDATORS: dict[PiiKind, Callable[[str], bool]] = {
    PiiKind.IBAN: _iban_ok,
    PiiKind.SSN: _ssn_ok,
    PiiKind.NATIONAL_INSURANCE: _national_insurance_ok,
    PiiKind.PHONE: _phone_ok,
}


def scan_text(text: str, *, location: str, allow: tuple[str, ...] = ()) -> tuple[PiiFinding, ...]:
    """Scan one text block; ``allow`` holds exact strings the caller vouches for."""
    if not location.strip() or "\n" in location or "\r" in location:
        raise ValueError("location must be a non-blank single line")
    found: list[tuple[int, int, PiiFinding]] = []
    taken: list[tuple[int, int]] = []
    uuid_spans = [(item.start(), item.end()) for item in _UUID_TOKEN.finditer(text)]
    for kind, pattern in _PATTERNS:
        for match in pattern.finditer(text):
            value = match.group(0).strip()
            if not value or value in allow:
                continue
            if kind is PiiKind.CARD:
                if any(
                    uuid_start <= match.start() and match.end() <= uuid_end
                    for uuid_start, uuid_end in uuid_spans
                ):
                    continue
                digits = re.sub(r"\D", "", value)
                if not 13 <= len(digits) <= 19 or not digits.strip("0") or not _luhn(digits):
                    continue
            validator = _VALIDATORS.get(kind)
            if validator is not None and not validator(value):
                continue
            start = match.start()
            end = start + len(match.group(0).rstrip())
            if any(start < used_end and used_start < end for used_start, used_end in taken):
                continue
            taken.append((start, end))
            found.append(
                (
                    start,
                    end,
                    PiiFinding(kind=kind, location=location, excerpt=value[:EXCERPT_LIMIT]),
                )
            )
    found.sort(key=lambda item: (item[0], item[2].kind.value))
    return tuple(item[2] for item in found)


def _scan_xlsx(path: Path, allow: tuple[str, ...]) -> tuple[PiiFinding, ...]:
    findings: list[PiiFinding] = []
    workbook = load_workbook(path, read_only=True, data_only=False)
    try:
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows():
                for cell in row:
                    if isinstance(cell.value, str):
                        location = f"{sheet.title}!{cell.coordinate}"
                        findings.extend(scan_text(cell.value, location=location, allow=allow))
    finally:
        workbook.close()
    return tuple(findings)


def _scan_ooxml(path: Path, allow: tuple[str, ...]) -> tuple[PiiFinding, ...]:
    findings: list[PiiFinding] = []
    with ZipFile(path) as archive:
        members = sorted(name for name in archive.namelist() if name.endswith(".xml"))
        for member in members:
            root = ElementTree.fromstring(archive.read(member))
            index = 0
            for node in root.iter():
                if node.text and node.text.strip():
                    findings.extend(
                        scan_text(node.text, location=f"{member}#t{index}", allow=allow)
                    )
                    index += 1
    return tuple(findings)


def _scan_text_file(path: Path, allow: tuple[str, ...]) -> tuple[PiiFinding, ...]:
    findings: list[PiiFinding] = []
    text = path.read_text(encoding="utf-8")
    for number, line in enumerate(text.splitlines(), start=1):
        findings.extend(scan_text(line, location=f"line {number}", allow=allow))
    return tuple(findings)


def scan_artefact(path: Path | str, *, allow: tuple[str, ...] = ()) -> tuple[PiiFinding, ...]:
    """Scan one artefact; an unreadable extension is a refusal, never a pass."""
    artefact = Path(path)
    suffix = artefact.suffix.lower()
    if suffix == ".xlsx":
        return _scan_xlsx(artefact, allow)
    if suffix in {".pptx", ".docx"}:
        return _scan_ooxml(artefact, allow)
    if suffix in {".csv", ".json", ".jsonl", ".md", ".txt"}:
        return _scan_text_file(artefact, allow)
    name = artefact.suffix or "(no extension)"
    raise PiiFormatError(f"unsupported artefact extension {name}; refused by name")


def assert_clean(path: Path | str, *, allow: tuple[str, ...] = ()) -> None:
    """Raise ``PiiBlocked`` unless every finding is an exact allowed string."""
    findings = scan_artefact(path, allow=allow)
    if findings:
        raise PiiBlocked(Path(path), findings)

# PII redaction with pattern matching
PII_PATTERNS = {
    "email": r"\S+@\S+",
    "phone": r"\d{3}-\d{3}-\d{4}",
    "ssn": r"\d{3}-\d{2}-\d{4}"
}
