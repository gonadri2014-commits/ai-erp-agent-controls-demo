"""Idempotency keys: the same source document always produces the same key."""

from __future__ import annotations

import hashlib


def make_key(source_system: str, source_ref: str, action: str) -> str:
    """Build a stable key for one write.

    A retry of the same action on the same document gets the same key,
    so the ERP can recognise it and return the entry it already created.
    """
    raw = f"{source_system}|{source_ref}|{action}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]
