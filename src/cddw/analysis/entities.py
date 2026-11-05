"""Deterministic entity resolution across sources (P2-10).

This is the "equivalent" to Splink that the build can defend today: strong
identifiers first, then an exact normalised legal name in the same jurisdiction.
No similarity score is computed, so no threshold exists to calibrate or invent.
There are no labelled pairs to calibrate a probabilistic model against.

A canonical entity with a CIK takes ``cddw:entity:cik:<digits>``; otherwise a
Companies House number takes ``cddw:entity:ch:<number>``; otherwise an LEI takes
``cddw:entity:lei:<lei>``. A name-only entity (identifiers are optional on a
mention) takes a provisional ``cddw:entity:name:<jurisdiction>:<name>`` id. The
provisional id changes if a later batch supplies an identifier; resolution is a
batch operation and a persistent register is not built here.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Self
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_CIK = "cik"
_CH = "ch"
_LEI = "lei"
_KIND_LABELS = {_CIK: "CIK", _CH: "Companies House", _LEI: "LEI"}
_KIND_PLURALS = {_CIK: "CIKs", _CH: "Companies House numbers", _LEI: "LEIs"}
_FIELDS = {_CIK: "cik", _CH: "company_number", _LEI: "lei"}
_PREFIXES = {
    _CIK: "cddw:entity:cik:",
    _CH: "cddw:entity:ch:",
    _LEI: "cddw:entity:lei:",
}
_LEGAL_SUFFIXES = {
    "inc": "inc",
    "incorporated": "inc",
    "plc": "plc",
    "ltd": "ltd",
    "limited": "ltd",
    "llc": "llc",
    "corp": "corp",
    "corporation": "corp",
}


class EntityError(ValueError):
    """An entity mention or identifier is refused."""


class IdentifierError(EntityError):
    """A strong identifier is malformed. It is never silently repaired."""


class NameNormalisationError(EntityError):
    """A name is blank after normalisation."""


def normalise_cik(value: int | str) -> str:
    """Return the CIK key: 1-10 ASCII digits without leading zeros."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise IdentifierError("CIK must be digits")
    text = str(value)
    if not 1 <= len(text) <= 10 or not text.isascii() or not text.isdigit():
        raise IdentifierError(f"CIK must be 1-10 ASCII digits, got {text!r}")
    return text.lstrip("0") or "0"


def normalise_company_number(value: str) -> str:
    """Return the 8-character Companies House key, uppercase."""
    if not isinstance(value, str):
        raise IdentifierError("company number must be text; a number loses leading zeros")
    if len(value) != 8 or not value.isascii() or not value.isalnum():
        raise IdentifierError(
            f"Companies House number must be 8 ASCII alphanumerics, got {value!r}"
        )
    return value.upper()


def normalise_lei(value: str) -> str:
    """Return the 20-character LEI key, uppercase."""
    if not isinstance(value, str):
        raise IdentifierError("LEI must be text")
    if len(value) != 20 or not value.isascii() or not value.isalnum():
        raise IdentifierError(f"LEI must be 20 ASCII alphanumerics, got {value!r}")
    return value.upper()


def cik_entity_id(value: int | str) -> UUID:
    """The canonical entity id for a CIK; the join used by the D2 demo ids."""
    return uuid5(NAMESPACE_URL, _PREFIXES[_CIK] + normalise_cik(value))


def normalise_name(name: str) -> str:
    """Casefold, strip punctuation, collapse whitespace, drop a leading The,
    and fold only the final legal suffix to its class."""
    if not isinstance(name, str):
        raise NameNormalisationError("legal name must be text")
    text = "".join(
        character
        for character in name.casefold()
        if not unicodedata.category(character).startswith("P")
    )
    tokens = text.split()
    if tokens and tokens[0] == "the":
        tokens = tokens[1:]
    if not tokens:
        raise NameNormalisationError(f"name {name!r} has no words after normalisation")
    tokens[-1] = _LEGAL_SUFFIXES.get(tokens[-1], tokens[-1])
    return " ".join(tokens)


def _name_order(name: str) -> tuple[str, str]:
    return (name.casefold(), name)


class EntityMention(BaseModel):
    """One printed name and its optional strong identifiers from one document."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    printed_name: str
    jurisdiction: str
    source_doc_id: UUID
    cik: str | None = None
    company_number: str | None = None
    lei: str | None = None

    @field_validator("printed_name")
    @classmethod
    def _printed_name(cls, value: str) -> str:
        normalise_name(value)
        return value

    @field_validator("jurisdiction")
    @classmethod
    def _jurisdiction(cls, value: str) -> str:
        if len(value) != 2 or not value.isascii() or not value.isalpha():
            raise ValueError(f"jurisdiction must be a two-letter ASCII code, got {value!r}")
        return value.upper()

    @field_validator("cik", mode="before")
    @classmethod
    def _cik(cls, value: object) -> str | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise IdentifierError("CIK must be digits")
        return normalise_cik(value)

    @field_validator("company_number", mode="before")
    @classmethod
    def _company_number(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise IdentifierError("company number must be text; a number loses leading zeros")
        return normalise_company_number(value)

    @field_validator("lei", mode="before")
    @classmethod
    def _lei(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise IdentifierError("LEI must be text")
        return normalise_lei(value)

    @property
    def normalised_name(self) -> str:
        return normalise_name(self.printed_name)

    @property
    def identifier_keys(self) -> tuple[tuple[str, str], ...]:
        pairs: list[tuple[str, str]] = []
        if self.cik is not None:
            pairs.append((_CIK, self.cik))
        if self.company_number is not None:
            pairs.append((_CH, self.company_number))
        if self.lei is not None:
            pairs.append((_LEI, self.lei))
        return tuple(pairs)

    @property
    def sort_key(self) -> tuple[str, ...]:
        return (
            self.jurisdiction,
            self.normalised_name,
            self.printed_name,
            self.cik or "",
            self.company_number or "",
            self.lei or "",
            str(self.source_doc_id),
        )


class CanonicalEntity(BaseModel):
    """A resolved entity. ``jurisdictions`` is a tuple because a strong id can
    join mentions from more than one register or source."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    entity_id: UUID
    canonical_name: str
    names: tuple[str, ...] = Field(min_length=1)
    jurisdictions: tuple[str, ...] = Field(min_length=1)
    cik: str | None = None
    company_number: str | None = None
    lei: str | None = None

    @field_validator("cik", mode="before")
    @classmethod
    def _cik(cls, value: object) -> str | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise IdentifierError("CIK must be digits")
        return normalise_cik(value)

    @field_validator("company_number", mode="before")
    @classmethod
    def _company_number(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise IdentifierError("company number must be text; a number loses leading zeros")
        return normalise_company_number(value)

    @field_validator("lei", mode="before")
    @classmethod
    def _lei(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise IdentifierError("LEI must be text")
        return normalise_lei(value)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.canonical_name not in self.names:
            raise ValueError("the canonical name must be one of the aliases")
        if tuple(sorted(set(self.names), key=_name_order)) != self.names:
            raise ValueError("names must be unique and sorted")
        if tuple(sorted(set(self.jurisdictions))) != self.jurisdictions:
            raise ValueError("jurisdictions must be unique and sorted")
        return self


class UnresolvedGroup(BaseModel):
    """Mentions that a conflict forbids merging, with the stated reason."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mentions: tuple[EntityMention, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if tuple(sorted(self.mentions, key=lambda mention: mention.sort_key)) != self.mentions:
            raise ValueError("unresolved mentions must be sorted")
        if len(set(self.mentions)) != len(self.mentions):
            raise ValueError("an unresolved mention repeats")
        return self


class EntityResolution(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    entities: tuple[CanonicalEntity, ...] = ()
    unresolved: tuple[UnresolvedGroup, ...] = ()

    @model_validator(mode="after")
    def _shape(self) -> Self:
        ids = tuple(entity.entity_id for entity in self.entities)
        if len(set(ids)) != len(ids):
            raise ValueError("a canonical entity id repeats")
        if tuple(sorted(self.entities, key=lambda entity: str(entity.entity_id))) != self.entities:
            raise ValueError("entities must be sorted by id")
        if (
            tuple(
                sorted(
                    self.unresolved,
                    key=lambda group: (group.reason, group.mentions[0].sort_key),
                )
            )
            != self.unresolved
        ):
            raise ValueError("unresolved groups must be sorted")
        return self


@dataclass
class _Draft:
    mentions: list[EntityMention] = field(default_factory=list)
    cik: str | None = None
    company_number: str | None = None
    lei: str | None = None


@dataclass
class _Conflict:
    mentions: list[EntityMention] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


def _unique_drafts(drafts: Iterable[_Draft]) -> list[_Draft]:
    unique: list[_Draft] = []
    for draft in drafts:
        if not any(draft is existing for existing in unique):
            unique.append(draft)
    return unique


def _unique_groups(groups: Iterable[_Conflict]) -> list[_Conflict]:
    unique: list[_Conflict] = []
    for group in groups:
        if not any(group is existing for existing in unique):
            unique.append(group)
    return unique


def _add_mention(group: _Conflict, mention: EntityMention) -> None:
    if mention not in group.mentions:
        group.mentions.append(mention)


def _add_reason(group: _Conflict, reason: str) -> None:
    if reason and reason not in group.reasons:
        group.reasons.append(reason)


def _merge_groups(
    base: _Conflict,
    other: _Conflict,
    conflicts: list[_Conflict],
    blocked_identifiers: dict[tuple[str, str], _Conflict],
    blocked_names: dict[tuple[str, str], _Conflict],
) -> None:
    for mention in other.mentions:
        _add_mention(base, mention)
    for reason in other.reasons:
        _add_reason(base, reason)
    for mapping in (blocked_identifiers, blocked_names):
        for key, group in list(mapping.items()):
            if group is other:
                mapping[key] = base
    if other in conflicts:
        conflicts.remove(other)


def _remove_draft(
    draft: _Draft,
    active: list[_Draft],
    by_identifier: dict[tuple[str, str], _Draft],
    by_name: dict[tuple[str, str], _Draft],
) -> None:
    active.remove(draft)
    for key in [key for key, value in by_identifier.items() if value is draft]:
        del by_identifier[key]
    for key in [key for key, value in by_name.items() if value is draft]:
        del by_name[key]


def _block(
    group: _Conflict,
    mention: EntityMention,
    conflicts: list[_Conflict],
    blocked_identifiers: dict[tuple[str, str], _Conflict],
    blocked_names: dict[tuple[str, str], _Conflict],
) -> _Conflict:
    for key in mention.identifier_keys:
        existing = blocked_identifiers.get(key)
        if existing is not None and existing is not group:
            _merge_groups(existing, group, conflicts, blocked_identifiers, blocked_names)
            group = existing
        blocked_identifiers[key] = group
    name_key = (mention.jurisdiction, mention.normalised_name)
    existing = blocked_names.get(name_key)
    if existing is not None and existing is not group:
        _merge_groups(existing, group, conflicts, blocked_identifiers, blocked_names)
        group = existing
    blocked_names[name_key] = group
    return group


def _register(
    draft: _Draft,
    by_identifier: dict[tuple[str, str], _Draft],
    by_name: dict[tuple[str, str], _Draft],
) -> None:
    mention = draft.mentions[0]
    for kind, value in mention.identifier_keys:
        setattr(draft, _FIELDS[kind], value)
        by_identifier[(kind, value)] = draft
    by_name[(mention.jurisdiction, mention.normalised_name)] = draft


def _merge_into(
    draft: _Draft,
    mention: EntityMention,
    by_identifier: dict[tuple[str, str], _Draft],
    by_name: dict[tuple[str, str], _Draft],
) -> None:
    draft.mentions.append(mention)
    for kind, value in mention.identifier_keys:
        setattr(draft, _FIELDS[kind], value)
        by_identifier[(kind, value)] = draft
    by_name[(mention.jurisdiction, mention.normalised_name)] = draft


def _same_kind_mismatch(draft: _Draft, mention: EntityMention, *, by_name: bool) -> str | None:
    for kind in (_CIK, _CH, _LEI):
        new = getattr(mention, _FIELDS[kind])
        old = getattr(draft, _FIELDS[kind])
        if new is None or old is None or new == old:
            continue
        if by_name:
            return (
                f"same normalised name {mention.normalised_name!r} in "
                f"{mention.jurisdiction} carries two different "
                f"{_KIND_PLURALS[kind]}: {old}, {new}"
            )
        return f"{_KIND_LABELS[kind]} {old} and {new} point at one entity; refusing to choose"
    return None


def _bridge_reason(mention: EntityMention, by_identifier: dict[tuple[str, str], _Draft]) -> str:
    labels = [
        f"{_KIND_LABELS[kind]} {value}"
        for kind, value in mention.identifier_keys
        if (kind, value) in by_identifier
    ]
    return f"{', '.join(labels)} point at different registered entities"


def _open_conflict(
    drafts: Iterable[_Draft],
    mention: EntityMention,
    reason: str,
    active: list[_Draft],
    by_identifier: dict[tuple[str, str], _Draft],
    by_name: dict[tuple[str, str], _Draft],
    conflicts: list[_Conflict],
    blocked_identifiers: dict[tuple[str, str], _Conflict],
    blocked_names: dict[tuple[str, str], _Conflict],
) -> None:
    group = _Conflict(mentions=[mention], reasons=[reason])
    for draft in _unique_drafts(drafts):
        _remove_draft(draft, active, by_identifier, by_name)
        for member in draft.mentions:
            _add_mention(group, member)
    conflicts.append(group)
    for member in list(group.mentions):
        group = _block(group, member, conflicts, blocked_identifiers, blocked_names)


def _absorb(
    group: _Conflict,
    drafts: Iterable[_Draft],
    mention: EntityMention,
    reason: str,
    active: list[_Draft],
    by_identifier: dict[tuple[str, str], _Draft],
    by_name: dict[tuple[str, str], _Draft],
    conflicts: list[_Conflict],
    blocked_identifiers: dict[tuple[str, str], _Conflict],
    blocked_names: dict[tuple[str, str], _Conflict],
) -> _Conflict:
    for draft in _unique_drafts(drafts):
        _remove_draft(draft, active, by_identifier, by_name)
        for member in draft.mentions:
            _add_mention(group, member)
    _add_mention(group, mention)
    _add_reason(group, reason)
    for member in list(group.mentions):
        group = _block(group, member, conflicts, blocked_identifiers, blocked_names)
    return group


def _canonical_id(draft: _Draft, canonical: EntityMention) -> UUID:
    for kind in (_CIK, _CH, _LEI):
        value = getattr(draft, _FIELDS[kind])
        if value is not None:
            return uuid5(NAMESPACE_URL, _PREFIXES[kind] + value)
    return uuid5(
        NAMESPACE_URL,
        f"cddw:entity:name:{canonical.jurisdiction}:{canonical.normalised_name}",
    )


def _canonical(draft: _Draft) -> CanonicalEntity:
    ordered = sorted(draft.mentions, key=lambda mention: mention.sort_key)
    canonical = min(
        ordered,
        key=lambda mention: (
            mention.normalised_name,
            mention.printed_name,
            mention.jurisdiction,
            str(mention.source_doc_id),
        ),
    )
    names = tuple(sorted({mention.printed_name for mention in ordered}, key=_name_order))
    jurisdictions = tuple(sorted({mention.jurisdiction for mention in ordered}))
    return CanonicalEntity(
        entity_id=_canonical_id(draft, canonical),
        canonical_name=canonical.printed_name,
        names=names,
        jurisdictions=jurisdictions,
        cik=draft.cik,
        company_number=draft.company_number,
        lei=draft.lei,
    )


def _unresolved(group: _Conflict) -> UnresolvedGroup:
    mentions = sorted(set(group.mentions), key=lambda mention: mention.sort_key)
    reason = "; ".join(sorted(set(group.reasons)))
    return UnresolvedGroup(mentions=tuple(mentions), reason=reason)


def resolve_mentions(mentions: Iterable[EntityMention]) -> EntityResolution:
    """Resolve mentions in a deterministic batch.

    Mentions are processed in a canonical order, so the result is independent of
    the caller's order. A conflict removes the involved entities and blocks
    their identifiers and names, so a later mention cannot revive a contested
    identity. A conflict is never resolved by choosing one side.
    """
    ordered = sorted(mentions, key=lambda mention: mention.sort_key)
    unique: list[EntityMention] = []
    for mention in ordered:
        if not unique or unique[-1] != mention:
            unique.append(mention)

    active: list[_Draft] = []
    by_identifier: dict[tuple[str, str], _Draft] = {}
    by_name: dict[tuple[str, str], _Draft] = {}
    conflicts: list[_Conflict] = []
    blocked_identifiers: dict[tuple[str, str], _Conflict] = {}
    blocked_names: dict[tuple[str, str], _Conflict] = {}

    for mention in unique:
        name_key = (mention.jurisdiction, mention.normalised_name)
        blocked: list[_Conflict] = []
        for key in mention.identifier_keys:
            group = blocked_identifiers.get(key)
            if group is not None:
                blocked.append(group)
        name_group = blocked_names.get(name_key)
        if name_group is not None:
            blocked.append(name_group)
        blocked = _unique_groups(blocked)

        id_hits = _unique_drafts(
            by_identifier[key] for key in mention.identifier_keys if key in by_identifier
        )
        name_hit = by_name.get(name_key)
        name_hits = [name_hit] if name_hit is not None else []

        if blocked:
            group = blocked[0]
            for other in blocked[1:]:
                _merge_groups(group, other, conflicts, blocked_identifiers, blocked_names)
            active_hits = _unique_drafts([*id_hits, *name_hits])
            _absorb(
                group,
                active_hits,
                mention,
                "a later mention ties a contested identifier to another registered entity"
                if active_hits
                else "",
                active,
                by_identifier,
                by_name,
                conflicts,
                blocked_identifiers,
                blocked_names,
            )
            continue

        if not id_hits and not name_hits:
            draft = _Draft(mentions=[mention])
            active.append(draft)
            _register(draft, by_identifier, by_name)
            continue

        if len(id_hits) > 1:
            _open_conflict(
                [*id_hits, *name_hits],
                mention,
                _bridge_reason(mention, by_identifier),
                active,
                by_identifier,
                by_name,
                conflicts,
                blocked_identifiers,
                blocked_names,
            )
            continue

        if id_hits:
            draft = id_hits[0]
            other_names = [hit for hit in name_hits if hit is not draft]
            if other_names:
                identifiers = ", ".join(
                    f"{_KIND_LABELS[kind]} {value}"
                    for kind, value in mention.identifier_keys
                    if (kind, value) in by_identifier
                )
                _open_conflict(
                    [draft, *other_names],
                    mention,
                    f"name {mention.normalised_name!r} in {mention.jurisdiction} "
                    f"points at a different registered entity than {identifiers}",
                    active,
                    by_identifier,
                    by_name,
                    conflicts,
                    blocked_identifiers,
                    blocked_names,
                )
                continue
            mismatch = _same_kind_mismatch(draft, mention, by_name=False)
            if mismatch is not None:
                _open_conflict(
                    [draft],
                    mention,
                    mismatch,
                    active,
                    by_identifier,
                    by_name,
                    conflicts,
                    blocked_identifiers,
                    blocked_names,
                )
                continue
            _merge_into(draft, mention, by_identifier, by_name)
            continue

        draft = name_hits[0]
        mismatch = _same_kind_mismatch(draft, mention, by_name=True)
        if mismatch is not None:
            _open_conflict(
                [draft],
                mention,
                mismatch,
                active,
                by_identifier,
                by_name,
                conflicts,
                blocked_identifiers,
                blocked_names,
            )
            continue
        _merge_into(draft, mention, by_identifier, by_name)

    entities = tuple(
        sorted((_canonical(draft) for draft in active), key=lambda entity: str(entity.entity_id))
    )
    unresolved = tuple(
        sorted(
            (_unresolved(group) for group in conflicts),
            key=lambda group: (group.reason, group.mentions[0].sort_key),
        )
    )
    return EntityResolution(entities=entities, unresolved=unresolved)

# Entity type validation
def validate_entity(entity_type: str) -> bool:
    return entity_type in {"company", "officer", "filing"}
