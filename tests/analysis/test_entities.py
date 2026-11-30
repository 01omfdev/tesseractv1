from __future__ import annotations

import json
import runpy
from itertools import permutations
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest
from pydantic import ValidationError

from cddw.analysis.entities import (
    EntityMention,
    EntityResolution,
    IdentifierError,
    NameNormalisationError,
    normalise_cik,
    normalise_company_number,
    normalise_lei,
    normalise_name,
    resolve_mentions,
)

ROOT = Path(__file__).resolve().parents[2]
demo_ids = runpy.run_path(str(ROOT / "scripts" / "intuit_source.py"))["demo_ids"]
D2 = json.loads((ROOT / "eval" / "source_ledger" / "d2" / "manifest.json").read_text("utf-8"))
INTUIT = next(entry for entry in D2["edgar"] if entry["company"] == "INTUIT")
WORKDAY = next(entry for entry in D2["edgar"] if entry["company"] == "WORKDAY")
SAGE = D2["companies_house"]
LEI = "529900T8BM49AURSDO55"


def doc(number: int) -> UUID:
    return UUID(int=number)


def mention(
    name: str,
    jurisdiction: str = "US",
    *,
    cik: int | str | None = None,
    company_number: str | None = None,
    lei: str | None = None,
    document: UUID | None = None,
) -> EntityMention:
    return EntityMention(
        printed_name=name,
        jurisdiction=jurisdiction,
        source_doc_id=document or doc(1),
        cik=cik,
        company_number=company_number,
        lei=lei,
    )


def ids(resolution: EntityResolution) -> tuple[UUID, ...]:
    return tuple(entity.entity_id for entity in resolution.entities)


def test_cik_key_drops_leading_zeros() -> None:
    assert normalise_cik(896878) == "896878"
    assert normalise_cik("896878") == "896878"
    assert normalise_cik("0000896878") == "896878"


@pytest.mark.parametrize("value", ["89a878", "12345678901", "", " 896878", "+896878"])
def test_malformed_cik_is_refused(value: str) -> None:
    with pytest.raises(IdentifierError):
        normalise_cik(value)


def test_a_boolean_is_not_a_cik() -> None:
    with pytest.raises(IdentifierError):
        normalise_cik(True)


def test_company_number_is_uppercased() -> None:
    assert normalise_company_number("sc123456") == "SC123456"


@pytest.mark.parametrize("value", ["1234567", "123456789", "0223-1246", ""])
def test_malformed_company_number_is_refused(value: str) -> None:
    with pytest.raises(IdentifierError):
        normalise_company_number(value)


def test_a_numeric_company_number_is_refused() -> None:
    with pytest.raises(IdentifierError, match="text"):
        normalise_company_number(2231246)  # type: ignore[arg-type]


def test_lei_is_uppercased() -> None:
    assert normalise_lei(LEI.casefold()) == LEI


@pytest.mark.parametrize("value", ["A" * 19, "A" * 21, "A" * 19 + "-"])
def test_malformed_lei_is_refused(value: str) -> None:
    with pytest.raises(IdentifierError):
        normalise_lei(value)


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("Intuit Inc", "Intuit Incorporated"),
        ("Intuit, Inc.", "INTUIT INC."),
        ("Sage Group plc", "SAGE GROUP PLC"),
        ("Sage Group Ltd", "Sage Group Limited"),
        ("Acme LLC", "Acme, L.L.C."),
        ("Acme Corp.", "Acme Corporation"),
    ],
)
def test_legal_suffix_classes_fold(left: str, right: str) -> None:
    assert normalise_name(left) == normalise_name(right)


def test_leading_the_and_whitespace_are_normalised() -> None:
    assert normalise_name("  The   Sage,  Group. plc ") == "sage group plc"


def test_other_words_are_not_dropped() -> None:
    assert normalise_name("Sage Group Holdings plc") != normalise_name("Sage Group plc")


@pytest.mark.parametrize("name", ["", "   ", "The", "..."])
def test_a_name_without_words_is_refused(name: str) -> None:
    with pytest.raises(NameNormalisationError):
        normalise_name(name)
    with pytest.raises(ValidationError):
        mention(name)


@pytest.mark.parametrize("value", ["USA", "U", "1A", ""])
def test_a_malformed_jurisdiction_is_refused(value: str) -> None:
    with pytest.raises(ValidationError):
        EntityMention(printed_name="Acme Inc", jurisdiction=value, source_doc_id=doc(1))


@pytest.mark.parametrize(
    ("field", "value", "jurisdiction", "message"),
    [
        ("cik", "89a878", "US", "CIK"),
        ("cik", "12345678901", "US", "CIK"),
        ("company_number", "1234567", "GB", "8 ASCII"),
        ("lei", "A" * 19, "US", "20 ASCII"),
    ],
)
def test_malformed_identifiers_are_refused(
    field: str, value: str, jurisdiction: str, message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        EntityMention(
            printed_name="Acme Inc",
            jurisdiction=jurisdiction,
            source_doc_id=doc(1),
            **{field: value},
        )


def test_identifiers_are_stored_in_canonical_form() -> None:
    entity = mention(
        "Acme Inc",
        "us",
        cik="0000896878",
        company_number="sc123456",
        lei=LEI.casefold(),
    )
    assert entity.jurisdiction == "US"
    assert entity.cik == "896878"
    assert entity.company_number == "SC123456"
    assert entity.lei == LEI


def test_tagged_and_page_mentions_merge_by_cik() -> None:
    resolution = resolve_mentions(
        [
            mention(INTUIT["entity_name"], cik=INTUIT["cik"], document=doc(1)),
            mention("Intuit, Inc.", cik="0000896878", document=doc(2)),
        ]
    )
    assert len(resolution.entities) == 1
    entity = resolution.entities[0]
    assert entity.entity_id == demo_ids(INTUIT)[2]
    assert entity.cik == "896878"
    assert entity.company_number is None
    assert set(entity.names) == {INTUIT["entity_name"], "Intuit, Inc."}
    assert entity.jurisdictions == ("US",)
    assert resolution.unresolved == ()


def test_cik_display_and_raw_forms_merge_even_when_names_differ() -> None:
    resolution = resolve_mentions(
        [
            mention("Intuit Inc.", cik="0000896878", document=doc(1)),
            mention("Intuit Technologies Corp.", cik="896878", document=doc(2)),
        ]
    )
    assert len(resolution.entities) == 1
    assert resolution.entities[0].entity_id == demo_ids(INTUIT)[2]
    assert len(resolution.entities[0].names) == 2


def test_sage_variants_merge_on_company_number() -> None:
    resolution = resolve_mentions(
        [
            mention("The Sage Group plc", "GB", company_number=SAGE["company_number"]),
            mention("Sage Group plc", "GB", company_number="02231246", document=doc(2)),
            mention("SAGE GROUP PLC", "GB", company_number="02231246", document=doc(3)),
        ]
    )
    assert len(resolution.entities) == 1
    entity = resolution.entities[0]
    assert entity.entity_id == uuid5(NAMESPACE_URL, "cddw:entity:ch:02231246")
    assert str(entity.entity_id) == "470f6bb2-9c8a-5d43-9990-0993e205aac9"
    assert len(entity.names) == 3
    assert resolution.unresolved == ()


def test_exact_normalised_names_merge_without_identifiers() -> None:
    resolution = resolve_mentions(
        [
            mention("The Sage Group plc", "GB", document=doc(1)),
            mention("SAGE GROUP PLC", "GB", document=doc(2)),
        ]
    )
    assert len(resolution.entities) == 1
    entity = resolution.entities[0]
    assert entity.entity_id == uuid5(NAMESPACE_URL, "cddw:entity:name:GB:sage group plc")
    assert entity.cik is None
    assert entity.company_number is None
    assert resolution.unresolved == ()


def test_intuit_name_variants_merge_in_the_same_jurisdiction() -> None:
    resolution = resolve_mentions(
        [
            mention("INTUIT INC.", document=doc(1)),
            mention("Intuit, Inc.", document=doc(2)),
        ]
    )
    assert len(resolution.entities) == 1
    assert set(resolution.entities[0].names) == {"INTUIT INC.", "Intuit, Inc."}


def test_names_do_not_merge_across_jurisdictions() -> None:
    resolution = resolve_mentions(
        [
            mention("Intuit Inc.", "US", document=doc(1)),
            mention("Intuit Inc.", "GB", document=doc(2)),
        ]
    )
    assert len(resolution.entities) == 2
    assert {entity.jurisdictions for entity in resolution.entities} == {("US",), ("GB",)}
    assert len(set(ids(resolution))) == 2
    assert resolution.unresolved == ()


def test_intuit_does_not_merge_with_intuit_technologies() -> None:
    resolution = resolve_mentions(
        [
            mention("Intuit Inc.", document=doc(1)),
            mention("Intuit Technologies Ltd", document=doc(2)),
        ]
    )
    assert len(resolution.entities) == 2
    assert resolution.unresolved == ()


def test_a_near_miss_name_does_not_merge() -> None:
    assert normalise_name("Intuit Incorporation") != normalise_name("Intuit Inc.")
    resolution = resolve_mentions(
        [
            mention("Intuit Inc.", document=doc(1)),
            mention("Intuit Incorporation", document=doc(2)),
        ]
    )
    assert len(resolution.entities) == 2


def test_same_name_with_two_ciks_is_unresolved() -> None:
    resolution = resolve_mentions(
        [
            mention("Intuit Inc.", cik="896878", document=doc(1)),
            mention("Intuit Inc.", cik="1327811", document=doc(2)),
        ]
    )
    assert resolution.entities == ()
    assert len(resolution.unresolved) == 1
    group = resolution.unresolved[0]
    assert len(group.mentions) == 2
    assert "two different CIKs" in group.reason
    assert "896878" in group.reason
    assert "1327811" in group.reason


def test_a_later_mention_cannot_revive_a_contested_identifier() -> None:
    resolution = resolve_mentions(
        [
            mention("Intuit Inc.", cik="896878", document=doc(1)),
            mention("Intuit Inc.", cik="1327811", document=doc(2)),
            mention("INTUIT INC.", cik="896878", document=doc(3)),
        ]
    )
    assert resolution.entities == ()
    assert len(resolution.unresolved) == 1
    assert len(resolution.unresolved[0].mentions) == 3


def test_identifiers_pointing_at_different_entities_are_unresolved() -> None:
    resolution = resolve_mentions(
        [
            mention("Alpha Inc.", cik="896878", document=doc(1)),
            mention("Beta Ltd", "GB", company_number="02231246", document=doc(2)),
            mention(
                "Gamma Corp.",
                cik="896878",
                company_number="02231246",
                document=doc(3),
            ),
        ]
    )
    assert resolution.entities == ()
    assert len(resolution.unresolved) == 1
    group = resolution.unresolved[0]
    assert len(group.mentions) == 3
    assert "different registered entities" in group.reason
    assert "CIK 896878" in group.reason
    assert "Companies House 02231246" in group.reason


def test_a_cik_outranks_a_company_number_for_the_canonical_id() -> None:
    entity = resolve_mentions(
        [
            mention(
                "Intuit Inc.",
                cik="896878",
                company_number="02231246",
                document=doc(1),
            )
        ]
    ).entities[0]
    assert entity.entity_id == demo_ids(INTUIT)[2]
    assert entity.cik == "896878"
    assert entity.company_number == "02231246"


def test_an_lei_only_entity_takes_the_lei_id() -> None:
    entity = resolve_mentions([mention("Acme SA", "FR", lei=LEI, document=doc(1))]).entities[0]
    assert entity.entity_id == uuid5(NAMESPACE_URL, f"cddw:entity:lei:{LEI}")


def test_a_name_only_entity_gets_a_stable_provisional_id() -> None:
    first = resolve_mentions([mention("The Sage Group plc", "GB", document=doc(1))])
    second = resolve_mentions([mention("SAGE GROUP PLC", "GB", document=doc(2))])
    expected = uuid5(NAMESPACE_URL, "cddw:entity:name:GB:sage group plc")
    assert first.entities[0].entity_id == expected
    assert second.entities[0].entity_id == expected


def test_a_name_only_mention_joins_an_identified_entity() -> None:
    resolution = resolve_mentions(
        [
            mention("Intuit Inc.", cik="896878", document=doc(1)),
            mention("INTUIT INC.", document=doc(2)),
        ]
    )
    assert len(resolution.entities) == 1
    entity = resolution.entities[0]
    assert entity.entity_id == demo_ids(INTUIT)[2]
    assert entity.cik == "896878"
    assert len(entity.names) == 2


def test_an_identifier_upgrades_a_provisional_entity() -> None:
    resolution = resolve_mentions(
        [
            mention("Intuit, Inc.", document=doc(1)),
            mention("intuit inc.", cik="896878", document=doc(2)),
        ]
    )
    assert len(resolution.entities) == 1
    entity = resolution.entities[0]
    assert entity.entity_id == demo_ids(INTUIT)[2]
    assert entity.cik == "896878"


def test_an_exact_name_merges_two_identifier_kinds() -> None:
    resolution = resolve_mentions(
        [
            mention("Acme Inc.", cik="896878", document=doc(1)),
            mention("Acme, Inc.", company_number="02231246", document=doc(2)),
        ]
    )
    assert len(resolution.entities) == 1
    entity = resolution.entities[0]
    assert entity.entity_id == demo_ids(INTUIT)[2]
    assert entity.cik == "896878"
    assert entity.company_number == "02231246"


def test_duplicate_mentions_are_idempotent() -> None:
    one = mention("Intuit Inc.", cik="896878", document=doc(1))
    resolution = resolve_mentions([one, one])
    assert len(resolution.entities) == 1
    assert resolution.entities[0].names == ("Intuit Inc.",)


def test_no_mentions_resolve_to_nothing() -> None:
    resolution = resolve_mentions([])
    assert resolution.entities == ()
    assert resolution.unresolved == ()


def test_resolution_is_order_independent() -> None:
    mentions = [
        mention(INTUIT["entity_name"], cik=INTUIT["cik"], document=doc(1)),
        mention("Intuit Inc.", cik="1327811", document=doc(2)),
        mention(SAGE["company"], "GB", company_number=SAGE["company_number"], document=doc(3)),
        mention(WORKDAY["entity_name"], cik=WORKDAY["cik"], document=doc(4)),
    ]
    expected = resolve_mentions(mentions)
    for order in permutations(mentions):
        assert resolve_mentions(list(order)) == expected


def test_resolution_is_idempotent() -> None:
    mentions = [
        mention("The Sage Group plc", "GB", company_number="02231246", document=doc(1)),
        mention("Sage Group plc", "GB", company_number="02231246", document=doc(2)),
    ]
    assert resolve_mentions(mentions) == resolve_mentions(mentions)


def test_intuit_join_reproduces_the_demo_entity_id() -> None:
    entity = resolve_mentions(
        [mention(INTUIT["entity_name"], cik=INTUIT["cik"], document=doc(1))]
    ).entities[0]
    assert entity.entity_id == demo_ids(INTUIT)[2]
    assert str(entity.entity_id) == "9f9eb1f6-28ac-5b23-af10-990398ee5d7f"


def test_workday_join_reproduces_the_demo_entity_id() -> None:
    entity = resolve_mentions(
        [mention(WORKDAY["entity_name"], cik=WORKDAY["cik"], document=doc(1))]
    ).entities[0]
    assert entity.entity_id == demo_ids(WORKDAY)[2]


def test_sage_company_number_join_is_stable() -> None:
    entity = resolve_mentions(
        [
            mention(
                SAGE["company"],
                "GB",
                company_number=SAGE["company_number"],
                document=doc(1),
            )
        ]
    ).entities[0]
    assert entity.entity_id == uuid5(NAMESPACE_URL, "cddw:entity:ch:02231246")
    assert str(entity.entity_id) == "470f6bb2-9c8a-5d43-9990-0993e205aac9"
