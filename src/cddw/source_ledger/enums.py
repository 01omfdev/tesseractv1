from enum import StrEnum


class Basis(StrEnum):
    REPORTED = "reported"
    ADJUSTED = "adjusted"
    ESTIMATE = "estimate"


class Unit(StrEnum):
    CURRENCY = "currency"
    COUNT = "count"
    PERCENT = "percent"
    RATIO = "ratio"
    DAYS = "days"


class ExtractionMethod(StrEnum):
    XBRL = "xbrl"
    TABLE = "table"
    TEXT = "text"
    VLM = "vlm"
    MANUAL = "manual"


class FactStatus(StrEnum):
    PROPOSED = "proposed"
    VERIFIED = "verified"
    APPROVED = "approved"
    OVERRIDDEN = "overridden"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"

# Enum value validation with duplicate detection
ENUMS_VALIDATE_UNIQUENESS = True
