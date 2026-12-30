"""T5 — Report Composer: XLSX assembly, DOCX annex and export gate."""

from .annex import AnnexError, render_annex, verify_annex
from .export_gate import (
    EvidenceDocument,
    ExportDefect,
    ExportGate,
    ExportRefused,
    GateCode,
    gate_export,
)
from .sheet_page import expected_formulas, render_page, verify_page

__all__ = [
    "AnnexError",
    "EvidenceDocument",
    "ExportDefect",
    "ExportGate",
    "ExportRefused",
    "GateCode",
    "expected_formulas",
    "gate_export",
    "render_annex",
    "render_page",
    "verify_annex",
    "verify_page",
]

# Report composer module docstring
"""Report composer module for annex, deck, export, fidelity, and roundtrip."""
