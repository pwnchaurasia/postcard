"""Accepted risks: "yes, publish this note even though it has this phone number".

Stored in `.postcard/accepted.json` (in the vault, so it syncs). Each finding is stored as a hash of
(note path, finding), so the file doesn't hold the phone numbers themselves, and a different value in the
same note is flagged again.

Only warnings can be accepted. Errors (private keys, real API tokens, #private) always block.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

REL = Path(".postcard") / "accepted.json"


def _key(note_rel: str, finding: str) -> str:
    return hashlib.sha256(f"{note_rel}\0{finding}".encode()).hexdigest()[:20]


def _load(vault: Path) -> dict[str, list[str]]:
    try:
        data = json.loads((vault / REL).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def pending(vault: Path, note_rel: str, findings: dict[str, list[str]]) -> list[str]:
    """Warnings with at least one finding that hasn't been accepted for this note."""
    accepted = set(_load(vault).get(note_rel, []))
    return [w for w, fs in findings.items() if any(_key(note_rel, f) not in accepted for f in fs)]


def accept(vault: Path, note_rel: str, findings: dict[str, list[str]]) -> None:
    if not findings:
        return
    data = _load(vault)
    keys = set(data.get(note_rel, []))
    keys |= {_key(note_rel, f) for fs in findings.values() for f in fs}
    data[note_rel] = sorted(keys)
    path = vault / REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True))
