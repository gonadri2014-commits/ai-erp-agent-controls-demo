"""The analyst's step: approve or reject what the agent proposed.

Permission and segregation-of-duties failures are logged by the ERP itself
(through its on_event hook), so this step only logs its own outcomes.
"""

from __future__ import annotations

from dataclasses import dataclass

from .audit import AuditLog
from .erp import InvalidEntry, PermissionDenied, SegregationOfDutiesError, SimulatedERP


@dataclass(frozen=True)
class Decision:
    line_id: str
    decision: str  # "approve" or "reject"
    analyst: str
    note: str = ""


def apply_decisions(erp: SimulatedERP, audit: AuditLog, decisions: list[Decision]) -> list[str]:
    """Apply each decision and log it. Returns one human-readable line per decision."""
    lines: list[str] = []
    for d in decisions:
        entry = erp.find_by_source(d.line_id)
        if entry is None:
            lines.append(f"{d.line_id}: no proposal to review")
            continue
        try:
            if d.decision == "approve":
                erp.approve(d.analyst, entry.entry_id, d.note)
                event = "entry_approved"
            elif d.decision == "reject":
                erp.reject(d.analyst, entry.entry_id, d.note)
                event = "entry_rejected"
            else:
                raise InvalidEntry(f"unknown decision '{d.decision}'")
        except (PermissionDenied, SegregationOfDutiesError) as exc:
            lines.append(f"{d.line_id}: blocked, {exc}")
            continue
        except InvalidEntry as exc:
            audit.append(erp.clock.now(), d.analyst, "decision_blocked",
                         role=erp.role_of(d.analyst),
                         line_id=d.line_id, entry_id=entry.entry_id, reason=str(exc))
            lines.append(f"{d.line_id}: blocked, {exc}")
            continue
        audit.append(erp.clock.now(), d.analyst, event, role=erp.role_of(d.analyst),
                     line_id=d.line_id, entry_id=entry.entry_id, note=d.note)
        lines.append(f"{d.line_id}: {entry.entry_id} {entry.status.value} by {d.analyst}")
    return lines
