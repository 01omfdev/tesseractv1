from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class IxbrlFormatError(ValueError):
    """An iXBRL document is malformed or uses a shape this reader refuses."""


_XHTML_ENTITIES = {
    b"nbsp": b"&#160;",
    b"pound": b"&#163;",
    b"euro": b"&#8364;",
    b"copy": b"&#169;",
    b"reg": b"&#174;",
    b"trade": b"&#8482;",
    b"mdash": b"&#8212;",
    b"ndash": b"&#8211;",
    b"hellip": b"&#8230;",
    b"lsquo": b"&#8216;",
    b"rsquo": b"&#8217;",
    b"ldquo": b"&#8220;",
    b"rdquo": b"&#8221;",
    b"middot": b"&#183;",
    b"bull": b"&#8226;",
}
_NAMED_ENTITY = re.compile(rb"&([a-zA-Z][a-zA-Z0-9]*);")
_THOUSANDS = re.compile(r"\d{1,3}(,\d{3})+")
_PLAIN_NUMBER = re.compile(r"\d+(\.\d+)?")
_SPACE = re.compile(r"[\s\u00a0\u2007\u202f]+")
_CURRENCY_MARKS = str.maketrans("", "", "£$€¥")
_DASHES = frozenset({"\u2014", "\u2013", "\u2212", "-"})
_WORD_UNITS = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
_WORD_TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}


@dataclass(frozen=True)
class _Context:
    identifier: str | None
    period_start: date | None
    period_end: date | None
    instant: date | None
    dimensions: tuple[tuple[str, str], ...]

    @property
    def key(self) -> str:
        if self.instant is not None:
            base = f"i-{self.instant}"
        else:
            base = f"d-{self.period_start}-{self.period_end}"
        for dimension, member in self.dimensions:
            base += f"|{dimension}={member}"
        return base


class IxbrlFact(BaseModel):
    """One numeric fact from an iXBRL document, in base units."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    concept: str = Field(min_length=1)
    context_ref: str = Field(min_length=1)
    context_key: str = Field(min_length=1)
    unit_ref: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    value: Decimal = Field(allow_inf_nan=False)
    period_start: date | None = None
    period_end: date | None = None
    instant: date | None = None
    entity_identifier: str = Field(min_length=1)
    dimensions: tuple[tuple[str, str], ...] = ()
    decimals: str | None = None
    scale: int | None = None
    occurrence: int = Field(ge=1)

    @model_validator(mode="after")
    def _period(self) -> Self:
        if self.instant is not None:
            if self.period_start is not None or self.period_end is not None:
                raise ValueError("a fact has either an instant or a period, never both")
            return self
        if self.period_start is None or self.period_end is None:
            raise ValueError("a duration fact needs both endpoints")
        if self.period_start > self.period_end:
            raise ValueError("period_start must not be after period_end")
        return self

    @property
    def locator(self) -> str:
        return f"ixbrl:{self.concept}|{self.context_key}|{self.unit}|{self.occurrence}"


class IxbrlDocument(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    facts: tuple[IxbrlFact, ...]
    entity_identifiers: tuple[str, ...] = ()
    non_numeric_count: int = Field(default=0, ge=0)
    nil_count: int = Field(default=0, ge=0)
    duplicate_count: int = Field(default=0, ge=0)

    def resolve(self, locator: str) -> bool:
        """Answer whether this document holds the fact a locator names."""
        return any(fact.locator == locator for fact in self.facts)


def _local(tag: str) -> str:
    return tag.rpartition("}")[2]


def _attr(element: ET.Element, name: str) -> str | None:
    wanted = name.casefold()
    for key, value in element.attrib.items():
        if _local(key).casefold() == wanted:
            return value
    return None


def _text(element: ET.Element) -> str:
    return "".join(element.itertext()).strip()


def _is_nil(element: ET.Element) -> bool:
    return (_attr(element, "nil") or "").strip().lower() in {"true", "1"}


def _date(element: ET.Element, name: str, where: str) -> date:
    children = [child for child in element if _local(child.tag).casefold() == name.casefold()]
    if not children:
        raise IxbrlFormatError(f"{where}: missing {name}")
    raw = _text(children[0])
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise IxbrlFormatError(f"{where}: {name} is not an ISO date: {raw!r}") from exc


def _context(element: ET.Element) -> _Context:
    context_id = _attr(element, "id")
    if context_id is None or context_id.strip() == "":
        raise IxbrlFormatError("a context has no id")
    identifiers = [child for child in element.iter() if _local(child.tag) == "identifier"]
    identifier = _text(identifiers[0]) if identifiers else None
    periods = [child for child in element if _local(child.tag) == "period"]
    period_start = period_end = instant = None
    if periods:
        period = periods[0]
        instants = [child for child in period if _local(child.tag) == "instant"]
        if instants:
            instant = _date(period, "instant", f"context {context_id}")
        else:
            period_start = _date(period, "startDate", f"context {context_id}")
            period_end = _date(period, "endDate", f"context {context_id}")
            if period_start > period_end:
                raise IxbrlFormatError(f"context {context_id}: startDate is after endDate")
    dimensions: list[tuple[str, str]] = []
    for child in element.iter():
        local = _local(child.tag)
        if local not in ("explicitMember", "typedMember"):
            continue
        dimension = _attr(child, "dimension")
        if dimension is None or dimension.strip() == "":
            raise IxbrlFormatError(f"context {context_id}: a member has no dimension")
        dimensions.append((dimension, _text(child)))
    return _Context(
        identifier=identifier,
        period_start=period_start,
        period_end=period_end,
        instant=instant,
        dimensions=tuple(sorted(dimensions)),
    )


def _unit(element: ET.Element) -> str:
    unit_id = _attr(element, "id")
    if unit_id is None or unit_id.strip() == "":
        raise IxbrlFormatError("a unit has no id")
    divides = [child for child in element if _local(child.tag) == "divide"]
    if divides:
        numerator = _measures(divides[0], "unitNumerator", unit_id)
        denominator = _measures(divides[0], "unitDenominator", unit_id)
        if len(numerator) != 1 or len(denominator) != 1:
            raise IxbrlFormatError(f"unit {unit_id}: compound measures are not supported")
        return f"{numerator[0]}/{denominator[0]}"
    measures = _measures(element, None, unit_id)
    if len(measures) != 1:
        raise IxbrlFormatError(f"unit {unit_id}: expected exactly one measure")
    return measures[0]


def _measures(element: ET.Element, container: str | None, unit_id: str) -> list[str]:
    scope = element
    if container is not None:
        groups = [child for child in element if _local(child.tag) == container]
        if not groups:
            raise IxbrlFormatError(f"unit {unit_id}: missing {container}")
        scope = groups[0]
    found: list[str] = []
    for child in scope.iter():
        if _local(child.tag) == "measure":
            measure = _text(child)
            if measure == "":
                raise IxbrlFormatError(f"unit {unit_id}: a measure is blank")
            found.append(measure.rpartition(":")[2])
    return found


def _number(text: str, *, sign: str | None, scale: int | None, where: str) -> Decimal:
    if sign not in (None, "", "-"):
        raise IxbrlFormatError(f"{where}: unsupported sign {sign!r}")
    cleaned = _SPACE.sub("", text).translate(_CURRENCY_MARKS)
    negative = sign == "-"
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative = True
        cleaned = cleaned[1:-1]
    if cleaned.startswith("-"):
        negative = True
        cleaned = cleaned[1:]
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        if not _THOUSANDS.fullmatch(cleaned):
            raise IxbrlFormatError(f"{where}: ambiguous comma in {text!r}")
        cleaned = cleaned.replace(",", "")
    if not _PLAIN_NUMBER.fullmatch(cleaned):
        raise IxbrlFormatError(f"{where}: not a number: {text!r}")
    value = Decimal(cleaned)
    if scale is not None:
        if not -20 <= scale <= 20:
            raise IxbrlFormatError(f"{where}: scale {scale} is out of range")
        value = value.scaleb(scale)
    return -value if negative else value


def _words(text: str, where: str) -> int:
    tokens = [
        token for token in text.strip().casefold().replace("-", " ").split() if token != "and"
    ]
    if not tokens:
        raise IxbrlFormatError(f"{where}: empty number words")
    total = 0
    current = 0
    for token in tokens:
        if token in _WORD_UNITS:
            current += _WORD_UNITS[token]
        elif token in _WORD_TENS:
            current += _WORD_TENS[token]
        elif token == "hundred":
            current = (current or 1) * 100
        elif token == "thousand":
            total += (current or 1) * 1000
            current = 0
        else:
            raise IxbrlFormatError(f"{where}: unknown number word {token!r}")
    return total + current


def _formatted_text(element: ET.Element, where: str) -> str:
    """Apply the iXBRL `format` transform to the displayed text.

    SEC filings use `ixt:fixed-zero` (a dash or "no" still means zero),
    `ixt-sec:numwordsen` ("two" means 2) and the two decimal notations. An
    unrecognised transform is refused by name rather than guessed at.
    """
    text = _text(element)
    raw = (_attr(element, "format") or "").strip()
    if raw == "":
        return text
    name = raw.rpartition(":")[2].casefold()
    if name in {"fixed-zero", "fixedzero"}:
        return "0"
    if name in {"num-dot-decimal", "numdotdecimal"}:
        return text
    if name in {"num-comma-decimal", "numcommadecimal"}:
        return text.replace(".", "").replace(",", ".")
    if name == "zerodash":
        return "0" if text in _DASHES else text
    if name == "numwordsen":
        return str(_words(text, where))
    raise IxbrlFormatError(f"{where}: unsupported format {raw!r}")


def _scale(element: ET.Element, where: str) -> int | None:
    raw = _attr(element, "scale")
    if raw is None or raw.strip() == "":
        return None
    try:
        return int(raw)
    except ValueError as exc:
        raise IxbrlFormatError(f"{where}: scale is not an integer: {raw!r}") from exc


def _fact(
    element: ET.Element,
    contexts: dict[str, _Context],
    units: dict[str, str],
) -> IxbrlFact:
    concept = (_attr(element, "name") or "").strip()
    if concept == "":
        raise IxbrlFormatError("a nonFraction element has no name")
    where = f"fact {concept}"
    context_ref = (_attr(element, "contextRef") or "").strip()
    if context_ref == "":
        raise IxbrlFormatError(f"{where}: missing contextRef")
    context = contexts.get(context_ref)
    if context is None:
        raise IxbrlFormatError(f"{where}: unknown context {context_ref!r}")
    if context.identifier is None:
        raise IxbrlFormatError(f"{where}: context {context_ref!r} has no entity identifier")
    unit_ref = (_attr(element, "unitRef") or "").strip()
    if unit_ref == "":
        raise IxbrlFormatError(f"{where}: missing unitRef")
    unit = units.get(unit_ref)
    if unit is None:
        raise IxbrlFormatError(f"{where}: unknown unit {unit_ref!r}")
    scale = _scale(element, where)
    value = _number(
        _formatted_text(element, where), sign=_attr(element, "sign"), scale=scale, where=where
    )
    if context.instant is not None:
        period_start = period_end = None
        instant = context.instant
    else:
        if context.period_start is None or context.period_end is None:
            raise IxbrlFormatError(f"{where}: context {context_ref!r} has no period")
        period_start, period_end, instant = context.period_start, context.period_end, None
    return IxbrlFact(
        concept=concept,
        context_ref=context_ref,
        context_key=context.key,
        unit_ref=unit_ref,
        unit=unit,
        value=value,
        period_start=period_start,
        period_end=period_end,
        instant=instant,
        entity_identifier=context.identifier,
        dimensions=context.dimensions,
        decimals=_attr(element, "decimals"),
        scale=scale,
        occurrence=1,
    )


def _prepare(data: bytes) -> bytes:
    if b"<!ENTITY" in data.upper():
        raise IxbrlFormatError("documents with entity declarations are refused")
    return _NAMED_ENTITY.sub(
        lambda match: _XHTML_ENTITIES.get(match.group(1), match.group(0)), data
    )


def parse_ixbrl(data: bytes) -> IxbrlDocument:
    """Read the numeric facts of one iXBRL (XHTML) document."""
    try:
        root = ET.fromstring(_prepare(data))
    except ET.ParseError as exc:
        raise IxbrlFormatError(f"not well-formed XML: {exc}") from exc

    contexts: dict[str, _Context] = {}
    units: dict[str, str] = {}
    for element in root.iter():
        local = _local(element.tag)
        if local == "context":
            context_id = _attr(element, "id")
            if context_id is None or context_id.strip() == "":
                raise IxbrlFormatError("a context has no id")
            if context_id in contexts:
                raise IxbrlFormatError(f"duplicate context id {context_id!r}")
            contexts[context_id] = _context(element)
        elif local == "unit":
            unit_id = _attr(element, "id")
            if unit_id is None or unit_id.strip() == "":
                raise IxbrlFormatError("a unit has no id")
            if unit_id in units:
                raise IxbrlFormatError(f"duplicate unit id {unit_id!r}")
            units[unit_id] = _unit(element)

    facts: list[IxbrlFact] = []
    seen: set[tuple[object, ...]] = set()
    occurrences: dict[tuple[str, str, str], int] = {}
    non_numeric = 0
    nil = 0
    duplicates = 0
    for element in root.iter():
        local = _local(element.tag).casefold()
        if local == "nonnumeric":
            non_numeric += 1
            continue
        if local != "nonfraction":
            continue
        if _is_nil(element):
            nil += 1
            continue
        fact = _fact(element, contexts, units)
        key = (
            fact.concept,
            fact.context_key,
            fact.unit,
            fact.value,
            fact.entity_identifier,
        )
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        base = (fact.concept, fact.context_key, fact.unit)
        occurrence = occurrences.get(base, 0) + 1
        occurrences[base] = occurrence
        facts.append(fact.model_copy(update={"occurrence": occurrence}))

    ordered = tuple(
        sorted(facts, key=lambda fact: (fact.concept, fact.context_key, fact.unit, fact.occurrence))
    )
    identifiers = tuple(sorted({fact.entity_identifier for fact in ordered}))
    return IxbrlDocument(
        facts=ordered,
        entity_identifiers=identifiers,
        non_numeric_count=non_numeric,
        nil_count=nil,
        duplicate_count=duplicates,
    )


def load_ixbrl(path: Path) -> IxbrlDocument:
    return parse_ixbrl(path.read_bytes())


DEFAULT_MAX_MEMBER_BYTES = 50 * 1024 * 1024
_DEFAULT_SUFFIXES = (".xhtml", ".html", ".htm", ".xml")


class ParsedIxbrlFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source: str = Field(min_length=1)
    document: IxbrlDocument


class UnparsedFile(BaseModel):
    """One filing that could not be read, with the reason recorded (B-I4)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class IxbrlBatch(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    files: tuple[ParsedIxbrlFile, ...]
    unparsed: tuple[UnparsedFile, ...]

    @property
    def fact_count(self) -> int:
        return sum(len(entry.document.facts) for entry in self.files)


def _wanted(name: str, suffixes: tuple[str, ...]) -> bool:
    lowered = name.casefold()
    return any(lowered.endswith(suffix.casefold()) for suffix in suffixes)


def _check_suffixes(suffixes: tuple[str, ...]) -> None:
    if not suffixes:
        raise ValueError("suffixes must not be empty")


def _read_file(path: Path) -> ParsedIxbrlFile | UnparsedFile:
    source = str(path)
    if not path.is_file():
        return UnparsedFile(source=source, reason="not a regular file")
    try:
        return ParsedIxbrlFile(source=source, document=load_ixbrl(path))
    except IxbrlFormatError as exc:
        return UnparsedFile(source=source, reason=str(exc))
    except OSError as exc:
        return UnparsedFile(source=source, reason=f"cannot read: {exc}")


def parse_ixbrl_files(paths: Iterable[Path]) -> IxbrlBatch:
    """Parse explicitly named filings; every failure is returned, never raised."""
    files: list[ParsedIxbrlFile] = []
    unparsed: list[UnparsedFile] = []
    for path in sorted(set(paths), key=str):
        entry = _read_file(path)
        if isinstance(entry, ParsedIxbrlFile):
            files.append(entry)
        else:
            unparsed.append(entry)
    return IxbrlBatch(files=tuple(files), unparsed=tuple(unparsed))


def parse_ixbrl_directory(
    root: Path,
    *,
    recursive: bool = False,
    suffixes: tuple[str, ...] = _DEFAULT_SUFFIXES,
) -> IxbrlBatch:
    """Parse every iXBRL file under ``root``; symlinked files are skipped."""
    _check_suffixes(suffixes)
    if not root.is_dir():
        raise ValueError(f"{root} is not a directory")
    walk = root.rglob("*") if recursive else root.glob("*")
    wanted = [
        entry
        for entry in walk
        if entry.is_file() and not entry.is_symlink() and _wanted(entry.name, suffixes)
    ]
    return parse_ixbrl_files(wanted)


def parse_ixbrl_archive(
    path: Path,
    *,
    suffixes: tuple[str, ...] = _DEFAULT_SUFFIXES,
    max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
) -> IxbrlBatch:
    """Parse iXBRL members of a zip archive without extracting it to disk."""
    _check_suffixes(suffixes)
    if max_member_bytes < 1:
        raise ValueError("max_member_bytes must be positive")
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise IxbrlFormatError(f"{path.name}: not a readable zip archive") from exc

    files: list[ParsedIxbrlFile] = []
    unparsed: list[UnparsedFile] = []
    with archive:
        members = sorted(
            (
                info
                for info in archive.infolist()
                if not info.is_dir() and _wanted(info.filename, suffixes)
            ),
            key=lambda info: info.filename,
        )
        for info in members:
            source = f"{path.name}!{info.filename}"
            if info.file_size > max_member_bytes:
                unparsed.append(
                    UnparsedFile(
                        source=source,
                        reason=(
                            f"member is {info.file_size} bytes, over the "
                            f"{max_member_bytes}-byte limit"
                        ),
                    )
                )
                continue
            try:
                with archive.open(info) as member:
                    data = member.read(max_member_bytes + 1)
            except (RuntimeError, zipfile.BadZipFile, OSError) as exc:
                unparsed.append(UnparsedFile(source=source, reason=f"cannot read member: {exc}"))
                continue
            if len(data) > max_member_bytes:
                unparsed.append(
                    UnparsedFile(
                        source=source,
                        reason=f"member exceeds the {max_member_bytes}-byte limit",
                    )
                )
                continue
            try:
                files.append(ParsedIxbrlFile(source=source, document=parse_ixbrl(data)))
            except IxbrlFormatError as exc:
                unparsed.append(UnparsedFile(source=source, reason=str(exc)))
    return IxbrlBatch(files=tuple(files), unparsed=tuple(unparsed))

# XBRL namespace resolution with fallback prefix mapping
XBRL_NAMESPACE_FALLBACKS = True
