"""Shared EDGAR loader for the demo scripts: manifest, ingest, page build.

The loader moved into ``cddw.market_pack.run`` so the deck builder shares one
copy; this module keeps the scripts' imports working.
"""

from __future__ import annotations

from cddw.market_pack.run import (
    COMPANIES,
    D2_MANIFEST,
    ROOT,
    TENTH_FACT,
    EdgarCompany,
    EdgarSource,
    demo_ids,
    load_edgar,
    load_intuit,
)

__all__ = [
    "COMPANIES",
    "D2_MANIFEST",
    "ROOT",
    "TENTH_FACT",
    "EdgarCompany",
    "EdgarSource",
    "demo_ids",
    "load_edgar",
    "load_intuit",
]
