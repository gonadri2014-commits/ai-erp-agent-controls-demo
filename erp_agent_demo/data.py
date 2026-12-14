"""Load the sample CSV files."""

from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

from .models import BankLine
from .review import Decision


def _rows(path: Path) -> list[dict[str, str]]:
    with Path(path).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def load_accounts(path: Path) -> dict[str, str]:
    return {r["account"]: r["name"] for r in _rows(path)}


def load_users(path: Path) -> dict[str, str]:
    return {r["user"]: r["role"] for r in _rows(path)}


def load_bank_lines(path: Path) -> list[BankLine]:
    return [
        BankLine(
            line_id=r["line_id"],
            value_date=date.fromisoformat(r["date"]),
            description=r["description"],
            amount=Decimal(r["amount"]),
            currency=r["currency"],
        )
        for r in _rows(path)
    ]


def load_decisions(path: Path) -> list[Decision]:
    return [Decision(r["line_id"], r["decision"], r["analyst"], r["note"]) for r in _rows(path)]
