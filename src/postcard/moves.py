"""Renamed or moved notes and folders keep their link.

A note carries its page id in its frontmatter (`postcard_id`). A published folder carries it in a hidden file,
`<folder>/.postcard-id`, written on every publish. Both travel with a rename in Obsidian, Finder or git, so
Postcard can find a page's source again and move its records (server registry, .postcard/folders.json,
Airmail, expiry) to the new path.

Folders published before the marker existed are found by their contents instead: the notes inside a renamed
folder keep their own names, so the folder whose notes match best is the likely new home (asked, never assumed).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import airmail
from .config import Config

MARKER = ".postcard-id"
_FM_ID = re.compile(r"^postcard_id:\s*['\"]?([A-Za-z0-9_-]+)", re.M)


# --- the folder marker ------------------------------------------------------------

def write_marker(folder: Path, page_id: str) -> None:
    path = folder / MARKER
    try:
        if not path.exists() or path.read_text().strip() != page_id:
            path.write_text(page_id + "\n")
    except OSError:
        pass  # a read-only folder still publishes; it just can't follow a rename


def read_marker(folder: Path) -> str | None:
    try:
        return (folder / MARKER).read_text().strip() or None
    except OSError:
        return None


def _visible(vault: Path, path: Path) -> bool:
    """Not inside .obsidian, .trash, .postcard or any other hidden folder."""
    return not any(part.startswith(".") for part in path.relative_to(vault).parts[:-1])


# --- finding where something went -------------------------------------------------

def source_exists(vault: Path, entry: dict) -> bool:
    return bool(entry.get("source")) and (vault / entry["source"]).exists()


def find_folder_by_id(vault: Path, page_id: str) -> Path | None:
    for m in vault.rglob(MARKER):
        if _visible(vault, m) and read_marker(m.parent) == page_id:
            return m.parent
    return None


def find_note_by_id(vault: Path, page_id: str) -> Path | None:
    for p in vault.rglob("*.md"):
        if not _visible(vault, p):
            continue
        try:
            with p.open(encoding="utf-8", errors="ignore") as fh:
                head = fh.read(4096)
        except OSError:
            continue
        if head.startswith("---") and (m := _FM_ID.search(head)) and m.group(1) == page_id:
            return p
    return None


def _inner_names(entry: dict) -> set[str]:
    """The folder's notes as paths inside the folder, e.g. {"Intro.md", "Example/Sub note.md"}."""
    prefix = entry["source"].rstrip("/") + "/"
    return {k[len(prefix):] for k in entry.get("pages", {}) if k.startswith(prefix)}


def guess_folder(vault: Path, entry: dict, min_score: float = 0.5) -> list[tuple[Path, float]]:
    """Folders whose notes match a published folder's notes, best first. Score = share of the published notes
    found at the same place inside the candidate."""
    want = _inner_names(entry)
    if not want:
        return []
    have: dict[Path, set[str]] = {}
    for p in vault.rglob("*.md"):
        if not _visible(vault, p):
            continue
        for parent in p.parents:
            if parent == vault:
                break
            have.setdefault(parent, set()).add(p.relative_to(parent).as_posix())
    scored = [(d, len(want & names) / len(want)) for d, names in have.items()]
    return sorted(((d, s) for d, s in scored if s >= min_score), key=lambda ds: (-ds[1], len(ds[0].parts)))


def locate(vault: Path, page_id: str, entry: dict) -> Path | None:
    """Where a page's source lives now, by its id (the marker or the frontmatter). None if it can't be found."""
    if source_exists(vault, entry):
        return vault / entry["source"]
    if entry.get("kind") == "folder":
        return find_folder_by_id(vault, page_id)
    return find_note_by_id(vault, page_id)


def orphans(vault: Path, registry: dict) -> list[tuple[str, dict]]:
    """Live pages whose note or folder isn't at its recorded path any more."""
    return [(pid, e) for pid, e in registry["pages"].items()
            if e.get("status") == "live" and e.get("source") and not source_exists(vault, e)]


# --- moving the records -------------------------------------------------------------

def _rekey(d: dict, old: str, new: str) -> dict:
    prefix = old.rstrip("/") + "/"
    return {(new + "/" + k[len(prefix):] if k.startswith(prefix) else k): v for k, v in d.items()}


def relink(cfg: Config, registry: dict, page_id: str, new_path: Path) -> str:
    """Point a page at its new path everywhere it's recorded. Returns the old path. The caller saves the registry
    to the server. The page itself (and its link) is unchanged."""
    vault = cfg.vault
    entry = registry["pages"][page_id]
    old, new = entry["source"], new_path.relative_to(vault).as_posix()
    entry["source"] = new
    if entry.get("kind") == "folder":
        for key in ("pages", "page_hashes", "page_updated"):
            if key in entry:
                entry[key] = _rekey(entry[key], old, new)
        write_marker(new_path, page_id)
        _relink_folder_state(cfg, old, new)
    _relink_airmail(vault, old, new)
    _relink_expiry(vault, page_id, new)
    return old


def _relink_folder_state(cfg: Config, old: str, new: str) -> None:
    from .folders import local_state_path, read_local_state

    state = read_local_state(cfg)
    if old not in state:
        return
    st = state.pop(old)
    st["pages"] = _rekey(st.get("pages", {}), old, new)
    state[new] = st
    local_state_path(cfg).write_text(json.dumps(state, indent=2, sort_keys=True))


def _relink_airmail(vault: Path, old: str, new: str) -> None:
    data = airmail._read(vault / airmail.STATE_REL)
    its = data.get("items", {})
    if old not in its:
        return
    item = its.pop(old)
    if new in its:  # already put on Airmail under the new name: keep that one
        airmail._write(vault / airmail.STATE_REL, data)
        return
    if item.get("status") == "missing":
        item.update(status="sent" if item.get("last_hash") else "new", message="")
    its[new] = item
    airmail._write(vault / airmail.STATE_REL, data)


def _relink_expiry(vault: Path, page_id: str, new: str) -> None:
    data = airmail._read(vault / airmail.EXPIRY_REL)
    if page_id in data:
        data[page_id]["source"] = new
        airmail._write(vault / airmail.EXPIRY_REL, data)


def follow_folder(cfg: Config, registry: dict, folder: Path) -> str | None:
    """If this folder's marker names a page recorded at another path, it was renamed: relink it.
    Returns the old path, or None. A copied folder (the original still has the same marker) is left alone."""
    page_id = read_marker(folder)
    entry = registry["pages"].get(page_id) if page_id else None
    if not entry or entry.get("kind") != "folder":
        return None
    rel = folder.relative_to(cfg.vault).as_posix()
    if entry["source"] == rel:
        return None
    original = cfg.vault / entry["source"]
    if original.is_dir() and read_marker(original) == page_id:
        return None  # a copy; publishing it gives it its own link and marker
    return relink(cfg, registry, page_id, folder)
