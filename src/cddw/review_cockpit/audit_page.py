"""T4/P5 - the read-only audit trail page (P5-08).

The page renders the action journal and the per-fact timing rows from the logs
the cockpit was started with. It has no form, no POST path and no mutation
control: the only links leave the page for the existing CSV exports.
"""

from __future__ import annotations

from collections.abc import Iterable
from html import escape
from urllib.parse import urlencode

from .actions import ReviewAction
from .timing import FactTiming

_STYLE = """
:root {
  --ink: #1d232a;
  --muted: #66707b;
  --line: #dfe3e8;
  --bg: #f5f6f8;
  --card: #ffffff;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font: 14px/1.45 "Segoe UI", system-ui, sans-serif;
  color: var(--ink);
  background: var(--bg);
}
header {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 14px;
  padding: 14px 20px;
  background: var(--card);
  border-bottom: 1px solid var(--line);
}
h1 { font-size: 17px; margin: 0; }
nav { margin-left: auto; display: flex; gap: 14px; }
a { color: #0563c1; }
main { padding: 20px; display: grid; gap: 22px; }
section {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 14px 16px;
  overflow-x: auto;
}
h2 { font-size: 15px; margin: 0 0 2px; }
.count { margin: 0 0 12px; color: var(--muted); font-size: 12px; }
table { border-collapse: collapse; width: 100%; }
th, td {
  text-align: left;
  vertical-align: top;
  padding: 7px 9px;
  border-bottom: 1px solid var(--line);
}
th { font-size: 12px; color: var(--muted); white-space: nowrap; }
tbody tr:last-child td { border-bottom: 0; }
td.empty { color: var(--muted); font-style: italic; }
code { font-size: 12px; }
"""


def _text(value: object) -> str:
    return escape(str(value), quote=False)


def _row(cells: tuple[object, ...]) -> str:
    return "<tr>" + "".join(f"<td>{_text(cell)}</td>" for cell in cells) + "</tr>"


def _empty_row(columns: int, message: str) -> str:
    return f'<tr><td class="empty" colspan="{columns}">{_text(message)}</td></tr>'


def _actions_table(actions: tuple[ReviewAction, ...]) -> str:
    headers = (
        "Timestamp",
        "Actor",
        "Action",
        "Reason",
        "Comment",
        "Claim",
        "Evidence facts",
        "Flags",
    )
    rows = "".join(
        _row(
            (
                action.at.isoformat(),
                action.actor,
                action.action.value,
                "—" if action.reason is None else action.reason.value,
                "—" if action.comment is None else action.comment,
                action.claim_id,
                " ".join(str(fact_id) for fact_id in action.evidence_fact_ids) or "—",
                " ".join(str(flag_id) for flag_id in action.flag_ids) or "—",
            )
        )
        for action in actions
    )
    if not actions:
        rows = _empty_row(len(headers), "No actions recorded.")
    return (
        "<table><thead><tr>"
        + "".join(f"<th>{_text(header)}</th>" for header in headers)
        + f"</tr></thead><tbody>{rows}</tbody></table>"
    )


def _timings_table(rows: tuple[FactTiming, ...]) -> str:
    headers = (
        "Fact",
        "Claim",
        "Action",
        "Actor",
        "Opened",
        "Decided",
        "Seconds to action",
    )
    body = "".join(
        _row(
            (
                row.fact_id,
                row.claim_id,
                row.action_type.value,
                row.actor,
                "not opened" if row.fact_opened_at is None else row.fact_opened_at.isoformat(),
                row.fact_action_at.isoformat(),
                "—" if row.seconds_to_action is None else row.seconds_to_action,
            )
        )
        for row in rows
    )
    if not rows:
        body = _empty_row(len(headers), "No timing rows recorded.")
    return (
        "<table><thead><tr>"
        + "".join(f"<th>{_text(header)}</th>" for header in headers)
        + f"</tr></thead><tbody>{body}</tbody></table>"
    )


def render_audit_page(
    actions: Iterable[ReviewAction],
    timings: Iterable[FactTiming],
    *,
    actor: str | None = None,
) -> str:
    """Render the current journal and timing rows as one read-only page."""
    action_rows = tuple(actions)
    timing_rows = tuple(timings)
    suffix = "" if actor is None else "?" + urlencode({"actor": actor})
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Audit trail</title>"
        f"<style>{_STYLE}</style></head><body>"
        "<header><h1>Audit trail</h1><nav>"
        '<a href="/">Review cockpit</a>'
        f'<a href="/actions.csv{suffix}">Actions CSV</a>'
        f'<a href="/timings.csv{suffix}">Timing CSV</a>'
        "</nav></header><main>"
        "<section><h2>Action journal</h2>"
        f'<p class="count">{len(action_rows)} actions</p>'
        f"{_actions_table(action_rows)}</section>"
        "<section><h2>Timing rows</h2>"
        f'<p class="count">{len(timing_rows)} rows</p>'
        f"{_timings_table(timing_rows)}</section>"
        "</main></body></html>"
    )

# Audit page with immutable history
AUDIT_IMMUTABLE_LOG = []
