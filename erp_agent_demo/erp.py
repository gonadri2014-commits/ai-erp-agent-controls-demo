"""A small in-memory ERP with roles, segregation of duties and idempotent writes.

It stands in for a real ERP reached through an MCP server or an API. The point
is not the ledger itself but the controls around the agent's access to it.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from typing import Any, Callable

from .clock import SimClock
from .models import EntryStatus, JournalEntry, Proposal

READ_ACCOUNTS = "accounts.read"
PROPOSE_ENTRY = "journal.propose"
APPROVE_ENTRY = "journal.approve"
MANAGE_USERS = "users.manage"

ROLES: dict[str, frozenset[str]] = {
    # Preparer. The agent can read the chart of accounts and propose entries. Nothing else.
    "ai_agent": frozenset({READ_ACCOUNTS, PROPOSE_ENTRY}),
    # Approver. The analyst reviews and decides. They do not create entries from bank lines.
    "gl_analyst": frozenset({READ_ACCOUNTS, APPROVE_ENTRY}),
    # Manages who has which role. Cannot touch entries or change their own access.
    "admin": frozenset({MANAGE_USERS}),
    # Read only, for internal or external auditors.
    "auditor": frozenset({READ_ACCOUNTS}),
    # A broad role, used in the tests to show that SoD still applies to it.
    "controller": frozenset({READ_ACCOUNTS, PROPOSE_ENTRY, APPROVE_ENTRY}),
}

# Called as on_event(user, role, event, **details) for access changes and blocked attempts.
EventHook = Callable[..., Any]


class PermissionDenied(Exception):
    """The user's role does not include the permission."""


class SegregationOfDutiesError(Exception):
    """The same user tried to propose and approve the same entry."""


class InvalidEntry(Exception):
    """The entry breaks a basic accounting rule."""


class ExecutionLog:
    """The ERP's own log of agent actions, with limited retention.

    Vendor connectors keep this kind of log for a short time (for example 21
    days in production). The demo mimics that so the gap is visible.
    """

    def __init__(self, clock: SimClock, retention_days: int = 21) -> None:
        self._clock = clock
        self.retention_days = retention_days
        self._records: list[dict] = []

    def record(self, user: str, action: str, entry_id: str) -> None:
        self._records.append(
            {"at": self._clock.now(), "user": user, "action": action, "entry_id": entry_id}
        )

    def purge_expired(self) -> int:
        """Drop records older than the retention window. Returns how many were dropped."""
        cutoff = self._clock.now() - timedelta(days=self.retention_days)
        before = len(self._records)
        self._records = [r for r in self._records if r["at"] >= cutoff]
        return before - len(self._records)

    def __len__(self) -> int:
        return len(self._records)


class SimulatedERP:
    def __init__(
        self,
        chart_of_accounts: dict[str, str],
        users: dict[str, str],
        clock: SimClock,
        log_retention_days: int = 21,
        on_event: EventHook | None = None,
    ) -> None:
        unknown = {role for role in users.values() if role not in ROLES}
        if unknown:
            raise ValueError(f"Unknown roles: {sorted(unknown)}")
        self.chart_of_accounts = dict(chart_of_accounts)
        self.users = dict(users)
        self.clock = clock
        self.execution_log = ExecutionLog(clock, log_retention_days)
        self._entries: dict[str, JournalEntry] = {}
        self._by_key: dict[str, str] = {}
        self._on_event = on_event

    # -- access control ---------------------------------------------------

    def _emit(self, user: str, event: str, **details: Any) -> None:
        if self._on_event is not None:
            self._on_event(user, self.users.get(user), event, **details)

    def _require(self, user: str, permission: str, **context: Any) -> None:
        role = self.users.get(user)
        if role is None or permission not in ROLES[role]:
            message = f"{user} ({role}) lacks {permission}"
            self._emit(user, "access_denied", permission=permission, reason=message, **context)
            raise PermissionDenied(message)

    def role_of(self, user: str) -> str | None:
        return self.users.get(user)

    def set_role(self, admin: str, user: str, role: str) -> str | None:
        """Give `user` a role. Returns the previous role (None for a new user)."""
        self._require(admin, MANAGE_USERS)
        if role not in ROLES:
            raise ValueError(f"Unknown role: {role}")
        if admin == user:
            message = f"{admin} cannot change their own access"
            self._emit(admin, "sod_blocked", target_user=user, requested_role=role, reason=message)
            raise SegregationOfDutiesError(message)
        previous = self.users.get(user)
        self.users[user] = role
        self._emit(admin, "role_changed", target_user=user, old_role=previous, new_role=role)
        self.execution_log.record(admin, "set_role", user)
        return previous

    def accounts(self, user: str) -> dict[str, str]:
        self._require(user, READ_ACCOUNTS)
        return dict(self.chart_of_accounts)

    # -- writes -------------------------------------------------------------

    def propose_entry(
        self, user: str, proposal: Proposal, idempotency_key: str
    ) -> tuple[JournalEntry, bool]:
        """Create a proposed entry. Returns (entry, created).

        If the key was already used, the existing entry comes back with
        created=False and nothing new is written.
        """
        self._require(user, PROPOSE_ENTRY, line_id=proposal.source_ref)
        if idempotency_key in self._by_key:
            return self._entries[self._by_key[idempotency_key]], False

        for account in (proposal.debit_account, proposal.credit_account):
            if account not in self.chart_of_accounts:
                raise InvalidEntry(f"Account {account} is not in the chart of accounts")
        if proposal.debit_account == proposal.credit_account:
            raise InvalidEntry("Debit and credit accounts must differ")
        if proposal.amount <= 0:
            raise InvalidEntry("Amount must be positive")

        entry_id = f"JE-{len(self._entries) + 1:04d}"
        now = self.clock.now()
        entry = JournalEntry(
            entry_id=entry_id,
            source_ref=proposal.source_ref,
            idempotency_key=idempotency_key,
            debit_account=proposal.debit_account,
            credit_account=proposal.credit_account,
            amount=proposal.amount,
            memo=proposal.memo,
            proposed_by=user,
            proposed_at=now,
        )
        entry.history.append(f"{now.isoformat()} proposed by {user}")
        self._entries[entry_id] = entry
        self._by_key[idempotency_key] = entry_id
        self.execution_log.record(user, "propose", entry_id)
        return entry, True

    def approve(self, user: str, entry_id: str, note: str = "") -> JournalEntry:
        self._require(user, APPROVE_ENTRY, entry_id=entry_id)
        entry = self._get_open(entry_id)
        if entry.proposed_by == user:
            message = f"{user} cannot approve an entry they proposed"
            self._emit(user, "sod_blocked", entry_id=entry_id, reason=message)
            raise SegregationOfDutiesError(message)
        self._decide(entry, user, EntryStatus.POSTED, note)
        self.execution_log.record(user, "approve", entry_id)
        return entry

    def reject(self, user: str, entry_id: str, reason: str) -> JournalEntry:
        self._require(user, APPROVE_ENTRY, entry_id=entry_id)
        if not reason.strip():
            raise InvalidEntry("A rejection needs a reason")
        entry = self._get_open(entry_id)
        self._decide(entry, user, EntryStatus.REJECTED, reason)
        self.execution_log.record(user, "reject", entry_id)
        return entry

    def _get_open(self, entry_id: str) -> JournalEntry:
        entry = self._entries.get(entry_id)
        if entry is None:
            raise KeyError(entry_id)
        if entry.status is not EntryStatus.PROPOSED:
            raise InvalidEntry(f"{entry_id} is already {entry.status.value}")
        return entry

    def _decide(self, entry: JournalEntry, user: str, status: EntryStatus, note: str) -> None:
        now = self.clock.now()
        entry.status = status
        entry.decided_by = user
        entry.decided_at = now
        entry.decision_note = note
        entry.history.append(f"{now.isoformat()} {status.value} by {user}")

    # -- reads --------------------------------------------------------------

    def entries(self) -> list[JournalEntry]:
        return list(self._entries.values())

    def find_by_source(self, source_ref: str) -> JournalEntry | None:
        return next((e for e in self._entries.values() if e.source_ref == source_ref), None)

    def balances(self) -> dict[str, Decimal]:
        """Balance per account from posted entries only (debit positive)."""
        totals: dict[str, Decimal] = defaultdict(Decimal)
        for e in self._entries.values():
            if e.status is EntryStatus.POSTED:
                totals[e.debit_account] += e.amount
                totals[e.credit_account] -= e.amount
        return dict(totals)
